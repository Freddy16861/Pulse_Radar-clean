import asyncio
import sys

import pytest

from app import codex_bridge, pi_bridge, tasks
from app.models import Task
from app.db import Session
from app.pi_bridge import PiError


FAKE = r'''
import json, sys, time
sys.stdin.buffer.read()
scenario = sys.argv[1]
def out(record): print(json.dumps(record), flush=True)

if scenario == 'ok':
    out({'type': 'thread.started', 'thread_id': 't1'})
    out({'type': 'turn.started'})
    out({'type': 'item.started', 'item': {'id': 'i0', 'type': 'mcp_tool_call', 'server': 'pulseradar', 'tool': 'pulseradar_read', 'arguments': {'url': 'https://github.com/a'}, 'status': 'in_progress'}})
    out({'type': 'item.completed', 'item': {'id': 'i0', 'type': 'mcp_tool_call', 'server': 'pulseradar', 'tool': 'pulseradar_read', 'arguments': {'url': 'https://github.com/a'}, 'status': 'completed', 'error': None}})
    out({'type': 'item.completed', 'item': {'id': 'i1', 'type': 'agent_message', 'text': '{"a": 1}'}})
    out({'type': 'turn.completed', 'usage': {'input_tokens': 10, 'output_tokens': 5}})
elif scenario == 'escaped':
    out({'type': 'item.started', 'item': {'id': 'i0', 'type': 'command_execution', 'command': 'dir'}})
    time.sleep(30)
elif scenario == 'closed_mcp':
    out({'type': 'item.started', 'item': {'id': 'i0', 'type': 'mcp_tool_call', 'server': 'pulseradar', 'tool': 'pulseradar_read', 'arguments': {'url': 'https://github.com/a'}}})
    time.sleep(30)
elif scenario == 'limited':
    out({'type': 'error', 'message': '429 usage limit exceeded'})
elif scenario == 'auth':
    sys.stderr.write('401 Unauthorized: please run codex login\n')
    sys.stderr.flush()
    sys.exit(1)
elif scenario == 'hang':
    time.sleep(30)
'''


@pytest.fixture
def fake_codex(tmp_path, monkeypatch):
    script = tmp_path / 'fake_codex.py'
    script.write_text(FAKE, encoding='utf-8')
    monkeypatch.setattr(codex_bridge, 'WORKSPACES', tmp_path / 'ws')

    def use(scenario):
        monkeypatch.setattr(codex_bridge, 'command', lambda mode, model, effort, log=None: [sys.executable, str(script), scenario])

    return use


def test_command_isolates_closed_and_mounts_mcp_only_for_research(tmp_path, monkeypatch):
    monkeypatch.setattr(codex_bridge, 'WORKSPACES', tmp_path)
    monkeypatch.setattr(codex_bridge, 'runtime_command', lambda: ['codex.exe'])

    closed_cmd = codex_bridge.command('closed', 'gpt-6-luna', 'low')
    assert 'features.shell_tool=false' in closed_cmd
    assert 'web_search="disabled"' in closed_cmd
    assert 'model_reasoning_effort="low"' in closed_cmd
    assert '--ephemeral' in closed_cmd
    assert '--ignore-user-config' in closed_cmd
    assert not any('mcp_servers.pulseradar' in arg for arg in closed_cmd)

    research_cmd = codex_bridge.command('research', 'gpt-6-luna', 'medium', tmp_path / 'reads.jsonl')
    assert 'model_reasoning_effort="medium"' in research_cmd
    mcp_args = [arg for arg in research_cmd if 'mcp_servers.pulseradar=' in arg]
    assert len(mcp_args) == 1
    assert "approval_mode='approve'" in mcp_args[0]


async def test_bridge_returns_answer_and_read_urls(fake_codex, monkeypatch):
    fake_codex('ok')
    monkeypatch.setattr(codex_bridge, 'read_urls', lambda log: {'https://github.com/a'})
    events = []
    result = await codex_bridge.run('prompt', lambda kind, data: events.append((kind, data)), lambda: False, tools=True)
    assert result.text == '{"a": 1}'
    assert result.model == 'codex/gpt-6-luna'
    assert result.read_urls == {'https://github.com/a'}
    assert [kind for kind, _ in events] == ['tool_started', 'tool_finished']
    assert events[1][1]['url'] == 'https://github.com/a'


async def test_bridge_blocks_unexpected_tools(fake_codex):
    fake_codex('escaped')
    with pytest.raises(PiError) as err:
        await asyncio.wait_for(codex_bridge.run('p', lambda *a: None, lambda: False, tools=False), timeout=20)
    assert err.value.code == 'tool_not_blocked'

    fake_codex('closed_mcp')
    with pytest.raises(PiError) as err2:
        await asyncio.wait_for(codex_bridge.run('p', lambda *a: None, lambda: False, tools=False), timeout=20)
    assert err2.value.code == 'tool_not_blocked'


async def test_bridge_maps_errors_and_cancel(fake_codex):
    fake_codex('limited')
    with pytest.raises(PiError) as err:
        await codex_bridge.run('p', lambda *a: None, lambda: False, tools=False)
    assert err.value.code == 'rate_limited'

    fake_codex('auth')
    with pytest.raises(PiError) as err_auth:
        await codex_bridge.run('p', lambda *a: None, lambda: False, tools=False)
    assert err_auth.value.code == 'codex_not_logged_in'

    fake_codex('hang')
    with pytest.raises(PiError) as err_cancel:
        await asyncio.wait_for(codex_bridge.run('p', lambda *a: None, lambda: True, tools=False), timeout=20)
    assert err_cancel.value.code == 'cancelled'


def test_codex_parallel_batches(monkeypatch):
    monkeypatch.setitem(pi_bridge.CONFIG, 'ai', {'backend': 'codex', 'codex_parallel_batches': 3})
    assert pi_bridge.parallel_batches() == 3


async def test_codex_research_starts_while_background_task_runs(monkeypatch):
    monkeypatch.setitem(pi_bridge.CONFIG, 'ai', {'backend': 'codex'})
    started, release = {}, asyncio.Event()

    async def execute(task_id, kind):
        started[kind] = asyncio.get_running_loop().time()
        if kind == 'digest':
            await release.wait()
        with Session.begin() as s:
            s.get(Task, task_id).status = 'succeeded'

    monkeypatch.setattr(tasks, 'execute', execute)
    with Session.begin() as s:
        s.add(Task(task_type='digest', priority=40))
    worker = asyncio.create_task(tasks.worker())
    try:
        for _ in range(100):
            if 'digest' in started:
                break
            await asyncio.sleep(0.02)
        with Session.begin() as s:
            s.add(Task(task_type='event_research', priority=10))
        tasks.wake()
        for _ in range(100):
            if 'event_research' in started:
                break
            await asyncio.sleep(0.02)
        assert 'event_research' in started
    finally:
        release.set()
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)
