"""Official Antigravity CLI (agy) backend: one print-mode run per call, same contract as pi_bridge.run.

agy loads its whole toolset and offers no switch to turn it off, so every run starts in a PulseRadar
workspace under DATA/agy whose PreToolUse hook (agy_hook.py) is the boundary: 'closed' denies every
tool, 'research' allows only pulseradar_read (agy_tools.py, a plugin MCP server of that workspace) on
allowlisted hosts. Research also passes --dangerously-skip-permissions, because headless agy cannot ask
for the MCP grant and has no per-project grants; the hook still hard-blocks everything else. As a
second line, a tool step that completes without having been authorized ends the run.
"""
import asyncio
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import uuid
from .pi_bridge import PiError, PiResult
from .settings import ROOT, CONFIG, DATA

APP = ROOT / 'backend/app'
WORKSPACES = DATA / 'agy'
SERVER = 'pulseradar_pulseradar'  # agy namespaces a plugin's MCP server as <plugin>_<server>
RESEARCH_LOCK = asyncio.Lock()  # one research workspace: its read log belongs to one run at a time

def executable():
    configured = os.environ.get('PULSERADAR_AGY')
    local = Path(os.environ.get('LOCALAPPDATA', Path.home() / 'AppData/Local'))
    for candidate in (configured, shutil.which('agy'), local / 'agy/bin/agy.exe',
                      local / 'antigravity/staging/agy.exe', local / 'antigravity/bin/agy.exe',
                      ROOT / '.local-server/tools/agy.exe'):
        if candidate and Path(candidate).is_file():
            return str(candidate)
    return None

def runtime_command():
    agy = executable()
    if not agy:
        raise PiError('agy_unavailable')
    return [agy]

def settings():
    return CONFIG.get('ai', {})

def workspace(mode, read_log=None):
    """Write the workspace for one mode. Files are rewritten every run so paths follow the install."""
    folder = WORKSPACES / mode
    agents = folder / '.agents'
    agents.mkdir(parents=True, exist_ok=True)
    hook = agents / 'hook.cmd'
    hook.write_text(f'@"{sys.executable}" -I "{APP / "agy_hook.py"}" {mode}\r\n', encoding='utf-8')
    # hooks.json resolves a relative command against a different directory than documented: use the absolute path.
    (agents / 'hooks.json').write_text(json.dumps({'pulseradar-guard': {'PreToolUse': [
        {'matcher': '*', 'hooks': [{'type': 'command', 'command': hook.as_posix(), 'timeout': 15}]}]}}), encoding='utf-8')
    plugin = agents / 'plugins/pulseradar'
    if mode == 'research':
        plugin.mkdir(parents=True, exist_ok=True)
        (plugin / 'plugin.json').write_text(json.dumps({'name': 'pulseradar'}), encoding='utf-8')
        (plugin / 'mcp_config.json').write_text(json.dumps({'mcpServers': {'pulseradar': {
            'command': sys.executable, 'args': ['-I', str(APP / 'agy_tools.py')],
            'env': {'PULSERADAR_READ_LOG': str(read_log), 'PULSERADAR_MAX_CALLS': str(CONFIG['pi']['max_tool_calls'])}}}}), encoding='utf-8')
    elif plugin.exists():
        shutil.rmtree(plugin)
    return folder

def command(mode, model):
    args = runtime_command() + ['--model', model, '--input-format', 'stream-json', '--output-format', 'stream-json',
                                '--disable-slash-commands', '--print-timeout', f"{CONFIG['pi']['max_runtime_seconds']}s"]
    if mode == 'research':
        args.append('--dangerously-skip-permissions')
    return args

def authorized(mode, tool):
    """True when a tool step agy reports as completed was one the hook may allow."""
    params = tool.get('tool_info', {}).get('parameters') or {}
    return mode == 'research' and tool.get('tool_name') == 'call_mcp_tool' and params.get('ServerName') == SERVER and params.get('ToolName') == 'pulseradar_read'

def error_code(message):
    text = (message or '').lower()
    if any(mark in text for mark in ('429', 'resource_exhausted', 'rate limit', 'quota')):
        return 'rate_limited'
    if 'not logged' in text or 'unauthenticated' in text:
        return 'agy_not_logged_in'
    return 'model_error'

def read_urls(log):
    urls = set()
    try:
        for line in log.read_text(encoding='utf-8').splitlines():
            try:
                urls.add(json.loads(line)['url'])
            except (ValueError, KeyError):
                pass
    except OSError:
        pass
    return urls

def kill_tree(proc):
    # agy starts a language server and MCP servers below it; end the whole tree.
    if proc.returncode is None:
        subprocess.run(['taskkill', '/PID', str(proc.pid), '/T', '/F'], capture_output=True, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))

async def run(prompt, on_event, cancelled, tools=True):
    if tools:
        async with RESEARCH_LOCK:
            return await _run(prompt, on_event, cancelled, 'research')
    return await _run(prompt, on_event, cancelled, 'closed')

async def _run(prompt, on_event, cancelled, mode):
    model = settings().get('agy_research_model' if mode == 'research' else 'agy_model', 'gemini-3.8-flash-low')
    log = WORKSPACES / mode / f'reads-{uuid.uuid4().hex}.jsonl' if mode == 'research' else None
    folder = workspace(mode, log)
    proc = await asyncio.create_subprocess_exec(*command(mode, model), cwd=folder, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                                                stderr=asyncio.subprocess.PIPE, limit=8_000_000, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    async def drain_stderr():
        # Discard provider messages; expose safe error codes only.
        while await proc.stderr.read(4096):
            pass
    drain = asyncio.create_task(drain_stderr())
    message = {'event': 'user', 'message': {'role': 'user', 'content': prompt}}
    proc.stdin.write(json.dumps(message, ensure_ascii=False).encode('utf-8') + b'\n')
    await proc.stdin.drain()
    proc.stdin.close()
    texts, calls, started, finished = {}, 0, time.monotonic(), False
    try:
        while True:
            if cancelled():
                raise PiError('cancelled')
            if time.monotonic() - started > CONFIG['pi']['max_runtime_seconds'] + 15:
                raise PiError('task_timeout')
            try:
                line = await asyncio.wait_for(proc.stdout.readline(), timeout=.5)
            except asyncio.TimeoutError:
                continue
            if not line:
                raise PiError('agy_crashed')
            try:
                record = json.loads(line)
            except ValueError:
                continue  # agy prints plain warnings on stdout too
            kind = record.get('event')
            if kind == 'init':
                model = record.get('init', {}).get('model') or model
            elif kind == 'step_update':
                step = record.get('step_update') or {}
                if step.get('step_type') == 'agent_response' and step.get('text_delta'):
                    texts[step.get('step_index')] = texts.get(step.get('step_index'), '') + step['text_delta']
                elif step.get('step_type') == 'tool':
                    state, reader = step.get('state'), authorized(mode, step)
                    arguments = (step.get('tool_info', {}).get('parameters') or {}).get('Arguments')
                    url = arguments.get('url') if reader and isinstance(arguments, dict) else None
                    if state == 'ACTIVE':
                        # Denied attempts and further parts of a long page count too; a model that keeps reaching for blocked tools is stopped.
                        calls += 1
                        if calls > CONFIG['pi']['max_tool_calls'] * 4:
                            raise PiError('tool_budget_exceeded')
                        if reader:
                            on_event('tool_started', {'tool': '公开来源读取', 'call': calls})
                    elif state == 'DONE':
                        if not reader:
                            raise PiError('tool_not_blocked')
                        on_event('tool_finished', {'tool': '公开来源读取', 'success': True, 'url': url})
                    elif state == 'ERROR' and reader:
                        on_event('tool_finished', {'tool': '公开来源读取', 'success': False, 'url': url})
            elif kind == 'result':
                result = record.get('result') or {}
                if result.get('status') != 'SUCCESS':
                    raise PiError(error_code(result.get('error')))
                answer = next((texts[i] for i in sorted(texts, reverse=True) if texts[i].strip()), '') or result.get('response', '')
                if not answer.strip():
                    raise PiError('model_error')
                urls = read_urls(log) if log else set()
                finished = True
                return PiResult(answer.strip(), 'agy/' + str(model), urls, len(urls) if log else 0)
    finally:
        if not finished:
            kill_tree(proc)  # cancelled, timed out or stopped by a guard: don't let it run on
        try:
            await asyncio.wait_for(proc.wait(), timeout=5)
        except asyncio.TimeoutError:
            kill_tree(proc)
            await proc.wait()
        drain.cancel()
        await asyncio.gather(drain, return_exceptions=True)
        if log:
            log.unlink(missing_ok=True)
