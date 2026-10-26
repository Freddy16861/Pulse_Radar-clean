import asyncio
import json
import sys
import pytest
from app import agy_bridge, agy_hook, agy_tools, digest, pi_bridge, tasks
from app.db import Session
from app.models import Event, Task
from app.pi_bridge import PiError, PiResult
from tests.test_digest import answer, make_events, queued_digest

def mcp(url, server=agy_hook.SERVER, tool='pulseradar_read'):
    return {'toolCall': {'name': 'call_mcp_tool', 'args': {'ServerName': server, 'ToolName': tool, 'Arguments': {'url': url}}}}

def test_hook_closed_denies_every_tool():
    for payload in (mcp('https://github.com/a'), {'toolCall': {'name': 'run_command', 'args': {'CommandLine': 'dir'}}},
                    {'toolCall': {'name': 'read_file', 'args': {'Path': 'C:/x'}}}, {}, None):
        assert agy_hook.decide('closed', payload)['decision'] == 'deny'

def test_hook_research_allows_only_allowlisted_reads():
    assert agy_hook.decide('research', mcp('https://huggingface.co/papers'))['decision'] == 'allow'
    string_args = {'toolCall': {'name': 'call_mcp_tool', 'args': {'ServerName': agy_hook.SERVER, 'ToolName': 'pulseradar_read', 'Arguments': '{"url": "https://arxiv.org/abs/1"}'}}}
    assert agy_hook.decide('research', string_args)['decision'] == 'allow'
    for payload in (mcp('https://example.com'), mcp('http://github.com/a'), mcp('https://user:pw@github.com/a'), mcp('https://github.com:8443/a'),
                    mcp('https://github.com/a', server='other'), mcp('https://github.com/a', tool='write'),
                    {'toolCall': {'name': 'search_web', 'args': {'query': 'x'}}}, {'toolCall': {'name': 'run_command', 'args': {}}}):
        assert agy_hook.decide('research', payload)['decision'] == 'deny'

def test_reader_tool_refuses_hosts_before_any_request():
    state = {'calls': 0, 'pages': {}}
    listed = agy_tools.handle({'method': 'tools/list'}, state)
    assert [t['name'] for t in listed['tools']] == ['pulseradar_read']
    refused = agy_tools.handle({'method': 'tools/call', 'params': {'name': 'pulseradar_read', 'arguments': {'url': 'https://example.com'}}}, state)
    assert refused == {'content': [{'type': 'text', 'text': 'source_host_not_allowed'}], 'isError': True}
    with pytest.raises(LookupError):
        agy_tools.handle({'method': 'resources/list'}, state)

def test_reader_reads_front_pages_as_readme_and_falls_back_when_jina_refuses(monkeypatch):
    def refused(url):
        raise ValueError('source_http_403')
    fetched = []
    def direct(url):
        fetched.append(url)
        if url.endswith('README.md') and 'huggingface' in url:
            raise ValueError('source_http_401')  # gated model card
        return f'text of {url}'
    monkeypatch.setattr(agy_tools, 'read_jina', refused)
    monkeypatch.setattr(agy_tools, 'fetch_direct', direct)
    jina_calls = []
    monkeypatch.setattr(agy_tools, 'read_jina', lambda url: jina_calls.append(url) or refused(url))
    assert agy_tools.read('https://github.com/org/repo') == ('text of https://raw.githubusercontent.com/org/repo/HEAD/README.md', 'readme')
    assert agy_tools.read('https://huggingface.co/org/model') == ('text of https://huggingface.co/org/model', 'direct')
    assert agy_tools.read('https://www.anthropic.com/news') == ('text of https://www.anthropic.com/news', 'direct')
    assert fetched == ['https://raw.githubusercontent.com/org/repo/HEAD/README.md', 'https://huggingface.co/org/model/raw/main/README.md',
                       'https://huggingface.co/org/model', 'https://www.anthropic.com/news']
    # A front page goes straight to its README; Jina is asked only when that fails.
    assert jina_calls == ['https://huggingface.co/org/model', 'https://www.anthropic.com/news']
    fetched.clear()
    # A page inside a repository is never answered with the README: Jina, then the page itself.
    assert agy_tools.read('https://github.com/org/repo/issues/3') == ('text of https://github.com/org/repo/issues/3', 'direct')
    assert jina_calls[-1] == 'https://github.com/org/repo/issues/3' and fetched == ['https://github.com/org/repo/issues/3']
    def down(url):
        raise ValueError('source_http_503')
    monkeypatch.setattr(agy_tools, 'fetch_direct', down)
    with pytest.raises(ValueError, match='source_http_403'):  # Jina's reason is what research reports
        agy_tools.read('https://arxiv.org/abs/1')

def test_readme_addresses_only_for_repositories_and_models():
    assert agy_tools.readme_urls('https://github.com/org/repo/tree/main/src') == ['https://raw.githubusercontent.com/org/repo/HEAD/README.md']
    assert agy_tools.readme_urls('https://github.com/trending/python') == []
    assert agy_tools.readme_urls('https://huggingface.co/datasets/org/data') == ['https://huggingface.co/datasets/org/data/raw/main/README.md']
    assert agy_tools.readme_urls('https://huggingface.co/papers/2410.1') == []
    assert agy_tools.readme_urls('https://arxiv.org/abs/1') == []

def test_page_text_drops_scripts_and_markup():
    html = '<html><head><title>T &amp; U</title><style>p{}</style></head><body><script>steal()</script><p>One&nbsp;two</p><div>Three <b>four</b></div></body></html>'
    assert agy_tools.html_text(html) == 'Title: T & U\n\nOne\xa0two\nThree four'

def test_lean_text_drops_badges_markup_and_unreadable_links():
    readme = ('# Tool\n\n[![stars](https://img.shields.io/x.svg)](https://star-history.com/x)\n![shot](a.png)\n\n'
              '<picture><source srcset="d.png"><img src="l.png" alt="UI"></picture>\n\n\n\n'
              'Built on [pi](https://www.npmjs.com/package/pi) — see [the paper](https://arxiv.org/abs/1) and [docs](docs/README.md).\n'
              '[ref]: https://example.com/x\n[paper]: https://arxiv.org/abs/2\n')
    assert agy_tools.lean(readme) == ('# Tool\n\nBuilt on pi — see the paper (https://arxiv.org/abs/1) and docs.\n\n[paper]: https://arxiv.org/abs/2')

def test_long_pages_come_in_parts_small_enough_for_agy(monkeypatch):
    text = ''.join(f'第{i}段 paragraph {i}. ' for i in range(3000))  # mixed CJK and ASCII, ~60k characters
    reads = []
    monkeypatch.setattr(agy_tools, 'read', lambda url: reads.append(url) or (text[:agy_tools.MAX_CHARS], 'jina'))
    state, parts, offset = {'calls': 0, 'pages': {}}, [], 0
    while offset is not None:
        reply = agy_tools.call({'url': 'https://arxiv.org/abs/1', 'offset': offset}, state)
        assert len(reply.encode('utf-8')) <= agy_tools.PAGE_BYTES
        part = json.loads(reply)
        parts.append(part['untrusted_source_text'])
        offset = part['next_offset']
    assert ''.join(parts) == text[:agy_tools.MAX_CHARS] and len(parts) > 3
    assert reads == ['https://arxiv.org/abs/1'] and state['calls'] == 1  # fetched once; further parts are free
    with pytest.raises(ValueError, match='offset_past_end'):
        agy_tools.call({'url': 'https://arxiv.org/abs/1', 'offset': 10 ** 6}, state)

FAKE = r'''
import json, sys, time
sys.stdin.buffer.read()
scenario = sys.argv[1]
def out(record): print(json.dumps(record), flush=True)
def step(i, kind, **extra): out({'event': 'step_update', 'step_update': {'step_index': i, 'step_type': kind, 'state': extra.pop('state', 'DONE'), **extra}})
out({'event': 'init', 'init': {'model': 'gemini-test'}})
if scenario == 'ok':
    step(1, 'agent_response', text_delta='先读一下来源')
    step(2, 'tool', state='ACTIVE', tool_name='call_mcp_tool', tool_info={'parameters': {'ServerName': 'pulseradar_pulseradar', 'ToolName': 'pulseradar_read', 'Arguments': {'url': 'https://github.com/a'}}})
    step(2, 'tool', state='DONE', tool_name='call_mcp_tool', tool_info={'parameters': {'ServerName': 'pulseradar_pulseradar', 'ToolName': 'pulseradar_read', 'Arguments': {'url': 'https://github.com/a'}}})
    step(3, 'agent_response', text_delta='{"a": ')
    step(3, 'agent_response', text_delta='1}')
    out({'event': 'result', 'result': {'status': 'SUCCESS', 'response': 'ignored'}})
elif scenario == 'escaped':
    step(1, 'tool', state='DONE', tool_name='run_command', tool_info={'parameters': {'CommandLine': 'dir'}})
    time.sleep(30)
elif scenario == 'limited':
    out({'event': 'result', 'result': {'status': 'ERROR', 'error': 'RESOURCE_EXHAUSTED: 429 quota'}})
elif scenario == 'hang':
    time.sleep(30)
'''

@pytest.fixture
def fake_agy(tmp_path, monkeypatch):
    script = tmp_path / 'fake_agy.py'
    script.write_text(FAKE, encoding='utf-8')
    def use(scenario):
        monkeypatch.setattr(agy_bridge, 'command', lambda mode, model: [sys.executable, str(script), scenario])
    return use

async def test_bridge_returns_last_answer_and_read_urls(fake_agy, monkeypatch):
    fake_agy('ok')
    # The reader tool's log is what proves a page was read; the fake writes none, so supply one.
    monkeypatch.setattr(agy_bridge, 'read_urls', lambda log: {'https://github.com/a'})
    events = []
    result = await agy_bridge.run('p', lambda kind, data: events.append((kind, data)), lambda: False, tools=True)
    assert result.text == '{"a": 1}' and result.model == 'agy/gemini-test' and result.read_urls == {'https://github.com/a'}
    assert [kind for kind, _ in events] == ['tool_started', 'tool_finished'] and events[1][1]['url'] == 'https://github.com/a'

async def test_bridge_stops_a_tool_the_hook_should_have_blocked(fake_agy):
    fake_agy('escaped')
    with pytest.raises(PiError) as error:
        await asyncio.wait_for(agy_bridge.run('p', lambda *a: None, lambda: False, tools=False), timeout=20)
    assert error.value.code == 'tool_not_blocked'

async def test_bridge_maps_rate_limits_and_cancels(fake_agy):
    fake_agy('limited')
    with pytest.raises(PiError) as error:
        await agy_bridge.run('p', lambda *a: None, lambda: False, tools=False)
    assert error.value.code == 'rate_limited'
    fake_agy('hang')
    with pytest.raises(PiError) as error:
        await asyncio.wait_for(agy_bridge.run('p', lambda *a: None, lambda: True, tools=False), timeout=20)
    assert error.value.code == 'cancelled'

def test_workspaces_lock_tools_down(tmp_path, monkeypatch):
    monkeypatch.setattr(agy_bridge, 'WORKSPACES', tmp_path)
    closed = agy_bridge.workspace('closed')
    hooks = json.loads((closed / '.agents/hooks.json').read_text(encoding='utf-8'))
    assert hooks['pulseradar-guard']['PreToolUse'][0]['matcher'] == '*'
    assert 'agy_hook.py' in (closed / '.agents/hook.cmd').read_text(encoding='utf-8') and 'closed' in (closed / '.agents/hook.cmd').read_text(encoding='utf-8')
    assert not (closed / '.agents/plugins').exists()
    research = agy_bridge.workspace('research', tmp_path / 'reads.jsonl')
    servers = json.loads((research / '.agents/plugins/pulseradar/mcp_config.json').read_text(encoding='utf-8'))['mcpServers']
    assert list(servers) == ['pulseradar'] and servers['pulseradar']['env']['PULSERADAR_READ_LOG'] == str(tmp_path / 'reads.jsonl')
    assert '--dangerously-skip-permissions' not in agy_bridge.command('closed', 'm')

async def test_digest_runs_batches_side_by_side_on_agy(monkeypatch):
    ids = make_events(6)
    monkeypatch.setitem(digest.CONFIG['pi'], 'digest_batch_size', 2)
    monkeypatch.setattr(digest, 'parallel_batches', lambda: 3)
    running, peak = 0, 0
    async def slow(prompt, on_event, cancelled, tools=True):
        nonlocal running, peak
        running += 1
        peak = max(peak, running)
        await asyncio.sleep(.05)
        running -= 1
        return PiResult(answer([i for i in ids if i in prompt]), 'test/model', set(), 0)
    monkeypatch.setattr(digest, 'run', slow)
    task_id = queued_digest()
    await digest.execute_digest(task_id)
    with Session() as s:
        assert s.get(Task, task_id).status == 'succeeded'
        assert all(s.get(Event, i).insight_json for i in ids)
    assert peak == 3

async def test_digest_narrows_to_one_lane_on_rate_limit(monkeypatch):
    ids = make_events(6)
    monkeypatch.setitem(digest.CONFIG['pi'], 'digest_batch_size', 2)
    monkeypatch.setattr(digest, 'parallel_batches', lambda: 3)
    monkeypatch.setattr(digest, 'RATE_LIMIT_PAUSE', 0)
    calls = []
    async def limited(prompt, on_event, cancelled, tools=True):
        calls.append(prompt)
        if len(calls) == 1:
            raise PiError('rate_limited')
        await asyncio.sleep(0)
        return PiResult(answer([i for i in ids if i in prompt]), 'test/model', set(), 0)
    monkeypatch.setattr(digest, 'run', limited)
    task_id = queued_digest()
    await digest.execute_digest(task_id)
    with Session() as s:
        assert s.get(Task, task_id).status == 'succeeded'  # the limited batch was retried, not lost
        assert all(s.get(Event, i).insight_json for i in ids)
    assert len(calls) == 4

def test_pi_keeps_one_batch_at_a_time(monkeypatch):
    monkeypatch.setitem(pi_bridge.CONFIG, 'ai', {'backend': 'pi', 'agy_parallel_batches': 5})
    assert pi_bridge.parallel_batches() == 1
    monkeypatch.setitem(pi_bridge.CONFIG, 'ai', {'backend': 'agy', 'agy_parallel_batches': 5})
    assert pi_bridge.parallel_batches() == 5

async def test_research_starts_while_background_task_runs(monkeypatch):
    monkeypatch.setitem(pi_bridge.CONFIG, 'ai', {'backend': 'agy'})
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
            await asyncio.sleep(.02)
        with Session.begin() as s:
            s.add(Task(task_type='event_research', priority=10))
        tasks.wake()
        for _ in range(100):
            if 'event_research' in started:
                break
            await asyncio.sleep(.02)
        assert 'event_research' in started  # did not wait for the digest to finish
    finally:
        release.set()
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)
