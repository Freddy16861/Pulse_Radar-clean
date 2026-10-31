import asyncio
import json
from app import translate
from app.pi_bridge import PiResult, PiError

def fake_run(reply):
    async def run(prompt, on_event, cancelled, tools=True):
        payload = json.loads(prompt.splitlines()[-1])
        return PiResult(text=json.dumps({'items': {k: reply(v) for k, v in payload['items'].items()}}), model='m', read_urls=set(), tool_calls=0)
    return run

def test_translate_caches_and_reuses(monkeypatch):
    monkeypatch.setattr(translate, 'run', fake_run(lambda text: 'EN:' + text))
    texts = ['你好', '世界']
    async def go():
        translate.queued.clear(); translate.failed.clear()
        translate.enqueue('en', texts)
        await translate.worker_task
    asyncio.run(go())
    found = translate.lookup('en', texts + ['其他'])
    assert found == {'你好': 'EN:你好', '世界': 'EN:世界', '其他': None}
    assert translate.lookup('de', ['你好']) == {'你好': None}

def test_failed_batch_is_not_retried_at_once(monkeypatch):
    async def broken(prompt, on_event, cancelled, tools=True):
        raise PiError('rate_limited')
    monkeypatch.setattr(translate, 'run', broken)
    async def go():
        translate.queued.clear(); translate.failed.clear()
        translate.enqueue('en', ['坏'])
        await translate.worker_task
        return translate.enqueue('en', ['坏'])
    assert asyncio.run(go()) == 0
    assert translate.lookup('en', ['坏']) == {'坏': None}

def test_translate_endpoint(client, monkeypatch):
    from app import pi_bridge
    monkeypatch.setattr(pi_bridge, 'runtime_command', lambda: 'x')
    monkeypatch.setattr(translate, 'run', fake_run(lambda text: 'DE:' + text))
    assert client.post('/api/translate', json={'lang': 'zh-CN', 'texts': ['a']}).status_code == 400
    first = client.post('/api/translate', json={'lang': 'de', 'texts': ['你好', '  ']}).json()
    assert first['translations'] == {} and first['pending'] is True
