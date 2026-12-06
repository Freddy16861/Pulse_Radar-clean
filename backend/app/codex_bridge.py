"""Official Codex CLI (codex) backend: one non-interactive `codex exec` run per call.

Matches the pi_bridge.run contract so digest, cluster, brief, translate, research, and creative work
unchanged while authenticating via the user's local ChatGPT/Codex CLI sign-in.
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
from .settings import CONFIG, DATA, ROOT

APP = ROOT / 'backend/app'
WORKSPACES = DATA / 'codex'
RESEARCH_LOCK = asyncio.Lock()
ALLOWED_ITEM_TYPES = {'agent_message', 'reasoning'}


def executable():
    configured = os.environ.get('PULSERADAR_CODEX')
    appdata = Path(os.environ.get('APPDATA', Path.home() / 'AppData/Roaming'))
    candidates = [
        configured,
        shutil.which('codex'),
        shutil.which('codex.cmd'),
        shutil.which('codex.exe'),
        appdata / 'npm/codex.cmd',
    ]
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return str(candidate)
    # Codex Windows Desktop bundles codex.exe inside Program Files\WindowsApps\OpenAI.Codex_*.
    # WindowsApps denies directory listing, so resolve PackageRootFolder via winreg first.
    for root in _appx_roots():
        exe = root / 'app/resources/codex.exe'
        if exe.is_file():
            return str(exe)
    program_files = Path(os.environ.get('ProgramFiles', 'C:/Program Files'))
    winapps = program_files / 'WindowsApps'
    if winapps.is_dir():
        try:
            matches = sorted(winapps.glob('OpenAI.Codex_*/app/resources/codex.exe'), reverse=True)
        except OSError:
            matches = []
        for match in matches:
            if match.is_file():
                return str(match)
    return None


def _appx_roots():
    roots = []
    try:
        import winreg
        key_path = r'Software\Classes\Local Settings\Software\Microsoft\Windows\CurrentVersion\AppModel\Repository\Packages'
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
            idx = 0
            while True:
                try:
                    name = winreg.EnumKey(key, idx)
                    idx += 1
                except OSError:
                    break
                if name.startswith('OpenAI.Codex_'):
                    try:
                        with winreg.OpenKey(key, name) as sub:
                            roots.append(Path(winreg.QueryValueEx(sub, 'PackageRootFolder')[0]))
                    except OSError:
                        pass
    except (ImportError, OSError):
        pass
    return sorted(roots, reverse=True)


def runtime_command():
    codex = executable()
    if not codex:
        raise PiError('codex_unavailable')
    return [codex]


def settings():
    return CONFIG.get('ai', {})


def workspace(mode):
    folder = WORKSPACES / mode
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _toml_str(value):
    text = str(value).replace('\\', '/').replace("'", "''")
    return f"'{text}'"


def _mcp_config(read_log):
    py = _toml_str(sys.executable)
    script = _toml_str(APP / 'agy_tools.py')
    log = _toml_str(read_log)
    max_calls = _toml_str(CONFIG['pi']['max_tool_calls'])
    return (
        'mcp_servers.pulseradar={'
        f'command={py},'
        f"args=['-I',{script}],"
        f'env={{PULSERADAR_READ_LOG={log},PULSERADAR_MAX_CALLS={max_calls}}},'
        "tools={pulseradar_read={approval_mode='approve'}}"
        '}'
    )


def command(mode, model, reasoning_effort, read_log=None):
    folder = workspace(mode)
    args = runtime_command() + [
        'exec',
        '--json',
        '--ephemeral',
        '--ignore-user-config',
        '--ignore-rules',
        '--skip-git-repo-check',
        '-s', 'read-only',
        '-m', model,
        '-c', f'model_reasoning_effort="{reasoning_effort}"',
        '-c', 'features.shell_tool=false',
        '-c', 'web_search="disabled"',
        '-C', str(folder),
    ]
    if mode == 'research' and read_log is not None:
        args += ['-c', _mcp_config(read_log)]
    args.append('-')
    return args


def authorized(mode, item):
    return (
        mode == 'research'
        and item.get('type') == 'mcp_tool_call'
        and item.get('server') == 'pulseradar'
        and item.get('tool') == 'pulseradar_read'
    )


def error_code(message):
    text = (message or '').lower()
    if any(mark in text for mark in ('429', 'resource_exhausted', 'rate limit', 'quota', 'usage limit', 'too many requests')):
        return 'rate_limited'
    if any(mark in text for mark in ('not logged', 'unauthenticated', 'unauthorized', 'login', 'sign in', 'auth')):
        return 'codex_not_logged_in'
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
    if proc.returncode is None:
        subprocess.run(
            ['taskkill', '/PID', str(proc.pid), '/T', '/F'],
            capture_output=True,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )


async def run(prompt, on_event, cancelled, tools=True):
    if tools:
        async with RESEARCH_LOCK:
            return await _run(prompt, on_event, cancelled, 'research')
    return await _run(prompt, on_event, cancelled, 'closed')


async def _run(prompt, on_event, cancelled, mode):
    ai = settings()
    if mode == 'research':
        model = ai.get('codex_research_model') or ai.get('codex_model', 'gpt-6-luna')
        effort = ai.get('codex_research_reasoning_effort', 'medium')
        log = WORKSPACES / mode / f'reads-{uuid.uuid4().hex}.jsonl'
    else:
        model = ai.get('codex_model', 'gpt-6-luna')
        effort = ai.get('codex_reasoning_effort', 'low')
        log = None

    proc = await asyncio.create_subprocess_exec(
        *command(mode, model, effort, log),
        cwd=workspace(mode),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        limit=8_000_000,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
    )

    stderr_chunks = []

    async def drain_stderr():
        while True:
            chunk = await proc.stderr.read(4096)
            if not chunk:
                break
            if sum(len(c) for c in stderr_chunks) < 16384:
                stderr_chunks.append(chunk)

    drain = asyncio.create_task(drain_stderr())
    proc.stdin.write(prompt.encode('utf-8'))
    await proc.stdin.drain()
    proc.stdin.close()

    answer = ''
    calls = 0
    started = time.monotonic()
    finished = False
    try:
        while True:
            if cancelled():
                raise PiError('cancelled')
            if time.monotonic() - started > CONFIG['pi']['max_runtime_seconds'] + 15:
                raise PiError('task_timeout')
            try:
                line = await asyncio.wait_for(proc.stdout.readline(), timeout=0.5)
            except asyncio.TimeoutError:
                continue
            if not line:
                err_text = b''.join(stderr_chunks).decode('utf-8', 'replace')
                mapped = error_code(err_text)
                raise PiError(mapped if mapped != 'model_error' else 'codex_crashed')
            try:
                record = json.loads(line)
            except ValueError:
                continue

            kind = record.get('type')
            if kind == 'item.started':
                item = record.get('item') or {}
                item_type = item.get('type')
                if item_type in ALLOWED_ITEM_TYPES:
                    continue
                if not authorized(mode, item):
                    raise PiError('tool_not_blocked')
                calls += 1
                if calls > CONFIG['pi']['max_tool_calls'] * 4:
                    raise PiError('tool_budget_exceeded')
                on_event('tool_started', {'tool': '公开来源读取', 'call': calls})
            elif kind == 'item.completed':
                item = record.get('item') or {}
                item_type = item.get('type')
                if item_type == 'agent_message':
                    text = item.get('text') or ''
                    if text.strip():
                        answer = text
                elif item_type == 'reasoning':
                    continue
                elif item_type == 'mcp_tool_call':
                    if not authorized(mode, item):
                        raise PiError('tool_not_blocked')
                    args = item.get('arguments') or {}
                    url = args.get('url') if isinstance(args, dict) else None
                    ok = item.get('status') == 'completed' and not item.get('error')
                    on_event('tool_finished', {'tool': '公开来源读取', 'success': ok, 'url': url})
                else:
                    raise PiError('tool_not_blocked')
            elif kind in ('error', 'turn.failed'):
                msg = record.get('message') or (record.get('error') or {}).get('message') or ''
                raise PiError(error_code(msg))
            elif kind == 'turn.completed':
                if not answer.strip():
                    raise PiError('model_error')
                urls = read_urls(log) if log else set()
                finished = True
                return PiResult(answer.strip(), f'codex/{model}', urls, len(urls) if log else 0)
    finally:
        if not finished:
            kill_tree(proc)
        try:
            await asyncio.wait_for(proc.wait(), timeout=5)
        except asyncio.TimeoutError:
            kill_tree(proc)
            await proc.wait()
        drain.cancel()
        await asyncio.gather(drain, return_exceptions=True)
        if log:
            log.unlink(missing_ok=True)
