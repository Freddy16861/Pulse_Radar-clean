from datetime import datetime, timedelta, timezone
import json
import pytest
from app import brief
from app.db import Session
from app.models import Brief, Event, EventSignal, Feedback, Signal, Snapshot, Task, FetchRun
from app.pi_bridge import PiError, PiResult

def digested(n=3, category='AI 模型'):
    stamp = datetime.now(timezone.utc).isoformat()
    ids = []
    with Session.begin() as s:
        task = Task(task_type='scan'); s.add(task); s.flush()
        run = FetchRun(source_id='hn_top', task_id=task.id); s.add(run); s.flush()
        for i in range(n):
            event = Event(title=f'Item {i}', canonical_url=f'https://example.com/{i}', first_seen_at=stamp,
                          insight_json={'title_zh': f'条目{i}', 'what': f'说明{i}', 'why': '', 'category': category, 'relevance': 70 + i, 'tags': [], 'basis': 'summary'})
            signal = Signal(platform='hackernews', external_id=str(i), canonical_url=f'https://example.com/{i}', title=f'Item {i}', byline='example.com', published_at=stamp)
            s.add_all([event, signal]); s.flush()
            s.add(EventSignal(event_id=event.id, signal_id=signal.id))
            s.add(Snapshot(source_id='hn_top', signal_id=signal.id, fetch_run_id=run.id, rank=i + 1, metrics_json={'points': 100 - i}))
            ids.append(event.id)
    return ids

def topic(ids, **overrides):
    return {'title': '某模型发布', 'summary': '多个平台在讨论同一模型。', 'why': '开源进展', 'signals_note': 'HN 100 分', 'angles': ['实测'],
            'value': '高', 'score': 90, 'category': 'AI 模型', 'event_ids': ids, **overrides}

def running_brief():
    with Session.begin() as s:
        task = Task(task_type='brief', status='running'); s.add(task); s.flush()
        return task.id

def test_candidates_skip_ignored_old_and_undigested():
    ids = digested(3)
    with Session.begin() as s:
        s.add(Feedback(event_id=ids[0], action='ignored'))
        s.get(Event, ids[1]).first_seen_at = (datetime.now(timezone.utc) - timedelta(days=5)).isoformat()
        s.add(Event(title='raw', canonical_url='https://example.com/raw'))
    with Session() as s:
        items = brief.candidates(s)
    assert [i['event_id'] for i in items] == [ids[2]] and items[0]['sources'][0]['metrics'] == {'points': 98}

def test_parse_brief_dedupes_ids_and_drops_unknown():
    ids = {'a', 'b', 'c'}
    text = json.dumps({'headline': '今日要点', 'topics': [topic(['a', 'b', 'a']), topic(['b', 'zzz']), topic(['c'], value='低', score=10)]}, ensure_ascii=False)
    headline, topics = brief.parse_brief(text, ids, 12)
    assert headline == '今日要点' and [t.event_ids for t in topics] == [['a', 'b'], ['c']]
    with pytest.raises(PiError):
        brief.parse_brief(json.dumps({'topics': [topic(['zzz'])]}), ids, 12)
    with pytest.raises(PiError):
        brief.parse_brief(json.dumps({'topics': [topic(['a'], value='很高')]}, ensure_ascii=False), ids, 12)
    assert len(brief.parse_brief(json.dumps({'topics': [topic([i]) for i in 'abc']}, ensure_ascii=False), ids, 2)[1]) == 2

async def test_execute_brief_stores_snapshot_with_lead_event(monkeypatch):
    ids = digested(3)
    async def fake_run(prompt, on_event, cancelled, tools=True):
        assert tools is False and '条目2' in prompt
        return PiResult(json.dumps({'headline': '今日要点', 'topics': [topic(ids[:2]), topic([ids[2]], title='另一话题')]}, ensure_ascii=False), 'test/model', set(), 0)
    monkeypatch.setattr(brief, 'run', fake_run)
    task_id = running_brief()
    await brief.execute_brief(task_id)
    with Session() as s:
        task = s.get(Task, task_id)
        saved = s.get(Brief, task.result_ref)
    assert task.status == 'succeeded' and saved.model_name == 'test/model'
    assert saved.content_json['topics'][0]['lead_event_id'] == ids[1]  # higher relevance of the two
    assert saved.content_json['candidate_count'] == 3

async def test_execute_brief_failure_keeps_previous_brief(monkeypatch):
    digested(1)
    async def broken(*args, **kwargs):
        return PiResult('not json', 'test/model', set(), 0)
    monkeypatch.setattr(brief, 'run', broken)
    task_id = running_brief()
    await brief.execute_brief(task_id)
    with Session() as s:
        assert s.get(Task, task_id).status == 'failed' and s.get(Task, task_id).error_code == 'invalid_schema'
        assert s.query(Brief).count() == 0

def test_create_brief_dedupes_and_respects_freshness(monkeypatch):
    monkeypatch.setattr(brief, 'runtime_command', lambda: [])
    assert brief.create_brief() == (None, 'nothing_to_brief')
    ids = digested(1)
    first, reason = brief.create_brief()
    assert first and reason is None and brief.create_brief()[0] == first
    with Session.begin() as s:
        s.get(Task, first).status = 'succeeded'
        s.add(Brief(task_id=first, model_name='m', content_json={'topics': []}))
    assert brief.create_brief(if_older_than_hours=6) == (None, 'fresh')

def test_brief_api_expands_topics_and_others(client):
    ids = digested(3)
    with Session.begin() as s:
        task = Task(task_type='brief', status='succeeded'); s.add(task); s.flush()
        s.add(Brief(task_id=task.id, model_name='m', content_json={'headline': 'h', 'candidate_ids': ids, 'candidate_count': 3, 'platforms': ['hackernews'],
                                                                     'topics': [{**topic([ids[0], 'deleted']), 'lead_event_id': ids[0]}]}))
    data = client.get('/api/briefs/latest').json()
    assert data['headline'] == 'h' and [e['id'] for e in data['topics'][0]['events']] == [ids[0]]
    assert {e['id'] for e in data['others']} == set(ids[1:]) and data['topics'][0]['events'][0]['signals'][0]['metrics'] == {'points': 100}
    assert client.get('/api/briefs').json()[0]['topic_count'] == 1
    assert client.get('/api/briefs/nope').status_code == 404
