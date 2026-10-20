from datetime import datetime, timezone
import json
import pytest
from app import digest
from app.db import Session
from app.models import Event, EventSignal, Signal, Task
from app.pi_bridge import PiError, PiResult

def make_events(n=3, summary=True):
    stamp = datetime.now(timezone.utc).isoformat()
    ids = []
    with Session.begin() as s:
        for i in range(n):
            event = Event(title=f'Model {i} released', canonical_url=f'https://example.com/{i}', first_seen_at=stamp)
            signal = Signal(platform='github', external_id=f'org/{i}', canonical_url=f'https://example.com/{i}', title=f'Model {i} released',
                            summary='An open model for long context.' if summary and i else None, byline='Python', published_at='2026-01-18T21:13:39+00:00')
            s.add_all([event, signal]); s.flush()
            s.add(EventSignal(event_id=event.id, signal_id=signal.id))
            ids.append(event.id)
    return ids

def answer(ids, **overrides):
    return json.dumps({'items': [{'event_id': i, 'title_zh': '某模型发布', 'what': '一个开源长上下文模型。', 'why': '开源模型新进展。',
                                  'category': 'AI 模型', 'relevance': 80, 'tags': ['开源'], **overrides} for i in ids]}, ensure_ascii=False)

def queued_digest():
    with Session.begin() as s:
        task = Task(task_type='digest', status='running'); s.add(task); s.flush()
        return task.id

async def test_digest_writes_insights_and_marks_title_only(monkeypatch):
    ids = make_events()
    prompts = []
    async def fake_run(prompt, on_event, cancelled, tools=True):
        assert tools is False
        prompts.append(prompt)
        return PiResult(answer(ids + ['not-in-batch']), 'test/model', set(), 0)
    monkeypatch.setattr(digest, 'run', fake_run)
    task_id = queued_digest()
    await digest.execute_digest(task_id)
    with Session() as s:
        assert s.get(Task, task_id).status == 'succeeded'
        insights = {i: s.get(Event, i).insight_json for i in ids}
    assert all(x['category'] == 'AI 模型' and x['model'] == 'test/model' for x in insights.values())
    assert insights[ids[0]]['basis'] == 'title_only' and insights[ids[1]]['basis'] == 'summary'
    assert '仅凭标题' in prompts[0] and 'An open model for long context.' in prompts[0]
    # Unchanged inputs are not digested again.
    with Session() as s:
        assert digest.pending_events(s, 10) == []

async def test_digest_batches_fail_independently(monkeypatch):
    ids = make_events(4)
    monkeypatch.setitem(digest.CONFIG['pi'], 'digest_batch_size', 2)
    calls = []
    async def flaky(prompt, on_event, cancelled, tools=True):
        calls.append(prompt)
        if len(calls) == 1:
            raise PiError('model_error')
        batch = [i for i in ids if i in prompt]
        return PiResult(answer(batch), 'test/model', set(), 0)
    monkeypatch.setattr(digest, 'run', flaky)
    task_id = queued_digest()
    await digest.execute_digest(task_id)
    with Session() as s:
        task = s.get(Task, task_id)
        assert task.status == 'partial' and task.error_code == 'model_error'
        assert sum(1 for i in ids if s.get(Event, i).insight_json) == 2

def test_digest_output_is_validated():
    with pytest.raises(PiError):
        digest.parse_digest('not json', {'a'})
    with pytest.raises(PiError):
        digest.parse_digest(answer(['a'], category='八卦'), {'a'})
    with pytest.raises(PiError):
        digest.parse_digest(answer(['a'], relevance=150), {'a'})
    with pytest.raises(PiError):
        digest.parse_digest(answer(['zzz']), {'a'})
    fenced = '```json\n' + answer(['a', 'a']) + '\n```'
    assert [x.event_id for x in digest.parse_digest(fenced, {'a'})] == ['a']

def test_create_digest_dedupes_and_skips_when_idle(monkeypatch):
    monkeypatch.setattr(digest, 'runtime_command', lambda: [])
    assert digest.create_digest() == (None, False)
    make_events(1)
    first, created = digest.create_digest()
    again, created2 = digest.create_digest()
    assert created and not created2 and first == again
    monkeypatch.setattr(digest, 'runtime_command', lambda: (_ for _ in ()).throw(PiError('pi_unavailable')))
    with Session.begin() as s:
        s.get(Task, first).status = 'succeeded'
    assert digest.create_digest() == (None, False)

def test_category_filter_and_ranking_use_insight(client):
    ids = make_events(2)
    with Session.begin() as s:
        s.get(Event, ids[0]).insight_json = {'category': 'AI 模型', 'relevance': 90, 'title_zh': 'x', 'what': 'y'}
        s.get(Event, ids[1]).insight_json = {'category': '大众热点', 'relevance': 5, 'title_zh': 'x', 'what': 'y'}
    data = client.get('/api/events', params={'category': 'AI 模型'}).json()
    assert [e['id'] for e in data['items']] == [ids[0]] and data['items'][0]['score_json']['creator_fit'] == 90
    ranked = client.get('/api/events', params={'sort': 'priority'}).json()['items']
    assert ranked[0]['id'] == ids[0]
    counts = {c['category']: c['count'] for c in client.get('/api/categories').json()}
    assert counts['AI 模型'] == 1 and '大众热点' not in counts and counts['开发工具'] == 0
    assert [e['id'] for e in client.get('/api/events', params={'held': True}).json()['items']] == [ids[0]]  # 大众热点 is never listed
