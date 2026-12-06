"""Bounded JSONL RPC client; only explicitly loaded, reviewed tools are enabled.

Also the one entry point for the AI layer: run() and runtime_command() go to Pi or, with
`ai.backend: agy` in config/app.yaml, to the official Antigravity CLI (agy_bridge.py).
"""
import asyncio
from dataclasses import dataclass
import json
import os
from pathlib import Path
import shutil
import time
from .settings import ROOT, CONFIG

class PiError(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__(code)

@dataclass
class PiResult:
    text: str
    model: str
    read_urls: set[str]
    tool_calls: int

def backend():
    return CONFIG.get('ai', {}).get('backend', 'pi')

def runtime_command():
    if backend() == 'agy':
        from . import agy_bridge
        return agy_bridge.runtime_command()
    if backend() == 'codex':
        from . import codex_bridge
        return codex_bridge.runtime_command()
    return pi_runtime_command()

async def run(prompt, on_event, cancelled, tools=True):
    if backend() == 'agy':
        from . import agy_bridge
        return await agy_bridge.run(prompt, on_event, cancelled, tools)
    if backend() == 'codex':
        from . import codex_bridge
        return await codex_bridge.run(prompt, on_event, cancelled, tools)
    return await run_pi(prompt, on_event, cancelled, tools)

def parallel_batches():
    """How many digest batches may run side by side: Pi always one, agy/codex as configured."""
    ai = CONFIG.get('ai', {})
    if backend() == 'agy':
        return max(1, int(ai.get('agy_parallel_batches', 1)))
    if backend() == 'codex':
        return max(1, int(ai.get('codex_parallel_batches', 1)))
    return 1

def pi_runtime_command():
    configured = os.environ.get('PULSERADAR_PI_ENTRY')
    wrapper = shutil.which('pi.cmd') or shutil.which('pi')
    entry = Path(configured) if configured else Path(wrapper).parent / 'node_modules/@earendil-works/pi-coding-agent/dist/bundle/cli.js' if wrapper else None
    node = shutil.which('node')
    if not node or not entry or not entry.is_file():
        raise PiError('pi_unavailable')
    args = [node, str(entry), '--mode', 'rpc', '--no-session', '--no-builtin-tools', '--no-extensions', '--no-mcp', '--no-skills', '--no-context-files', '--no-prompt-templates', '--no-themes', '--offline', '--tools', 'pulseradar_read', '-e', str(ROOT / 'config/pi-tools.ts')]
    settings_path = Path.home() / '.pi/agent/settings.json'
    try:
        settings = json.loads(settings_path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        settings = {}
    # Reuse configured provider without changing its model or global settings.
    if settings.get('defaultProvider') == 'antigravity':
        provider = Path.home() / '.pi/agent/npm/node_modules/pi-antigravity/src/index.ts'
        if not provider.is_file():
            raise PiError('pi_provider_unavailable')
        args += ['-e', str(provider)]
    return args

async def run_pi(prompt, on_event, cancelled, tools=True):
    args = pi_runtime_command()
    env = dict(os.environ)
    env['PULSERADAR_MAX_CALLS'] = str(CONFIG['pi']['max_tool_calls'])
    env['PULSERADAR_ENABLE_READ'] = '1' if tools else '0'
    proc = await asyncio.create_subprocess_exec(*args, cwd=ROOT, env=env, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, limit=2_000_000)
    async def drain_stderr():
        # Discard potentially sensitive provider messages; expose safe error codes only.
        while await proc.stderr.read(4096):
            pass
    drain = asyncio.create_task(drain_stderr())
    async def send(data):
        proc.stdin.write(json.dumps(data, ensure_ascii=False).encode('utf-8') + b'\n')
        await proc.stdin.drain()
    answer, model, calls = '', 'unknown', 0
    urls = set()
    failed_message = False
    started = time.monotonic()
    active_calls = {}
    prompt_sent = False
    try:
        await send({'id':'state','type':'get_state'})
        while True:
            if cancelled():
                await send({'id':'cancel','type':'abort'})
                raise PiError('cancelled')
            if time.monotonic()-started > CONFIG['pi']['max_runtime_seconds']:
                await send({'id':'timeout','type':'abort'})
                raise PiError('task_timeout')
            try:
                line = await asyncio.wait_for(proc.stdout.readline(), timeout=.5)
            except asyncio.TimeoutError:
                continue
            if not line:
                raise PiError('pi_crashed')
            try:
                record = json.loads(line)
            except ValueError:
                raise PiError('invalid_pi_protocol')
            kind = record.get('type')
            if kind == 'response':
                if not record.get('success'):
                    raise PiError('model_error' if prompt_sent else 'pi_unavailable')
                if record.get('id') == 'state':
                    m = record.get('data',{}).get('model') or {}
                    model = str(m.get('provider','unknown')) + '/' + str(m.get('id','unknown'))
                    await send({'id':'prompt','type':'prompt','message':prompt})
                    prompt_sent = True
                if record.get('id') == 'prompt' and record.get('data',{}).get('disposition') == 'handled':
                    raise PiError('prompt_not_executed')
            elif kind == 'tool_execution_start':
                calls += 1
                if calls > CONFIG['pi']['max_tool_calls'] or record.get('toolName') != 'pulseradar_read':
                    raise PiError('tool_budget_exceeded')
                active_calls[record.get('toolCallId')] = record.get('args', {}).get('url')
                on_event('tool_started', {'tool':'公开来源读取','call':calls})
            elif kind == 'tool_execution_end':
                details = record.get('result', {}).get('details') or {}
                url = details.get('url')
                if not record.get('isError') and url:
                    urls.add(url)
                on_event('tool_finished', {'tool':'公开来源读取','success':not record.get('isError'), 'url':url})
            elif kind == 'message_end':
                message = record.get('message',{})
                if message.get('role') == 'assistant':
                    if message.get('stopReason') in ('error','aborted'):
                        failed_message = True
                    text = ''.join(part.get('text','') for part in message.get('content',[]) if part.get('type') == 'text')
                    if text:
                        answer = text
            elif kind == 'agent_settled':
                if failed_message or not answer:
                    raise PiError('model_error')
                return PiResult(answer, model, urls, calls)
    finally:
        try:
            proc.stdin.close()
            await asyncio.wait_for(proc.wait(), timeout=5)
        except (asyncio.TimeoutError, OSError):
            try:
                proc.kill()
            except ProcessLookupError:
                pass
            await proc.wait()
        drain.cancel()
        await asyncio.gather(drain, return_exceptions=True)
