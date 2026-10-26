"""Persistent event clustering on events cut from the live database (2026-10-19)."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
import pytest
from app import cluster
from app.db import Session
from app.models import Event, EventCluster, EventRelation, EventSignal, FetchRun, Signal, Snapshot, Task
from app.pi_bridge import PiError, PiResult

FIXTURE = json.loads((Path(__file__).parent / 'fixtures' / 'cluster_events.json').read_text(encoding='utf-8'))
TITLES = {e['key']: e['insight']['title_zh'] for e in FIXTURE}
SOURCE = {'x': 'x_explore', 'reddit': 'reddit_hot', 'hackernews': 'hn_top', 'rss': 'rss_feeds', 'instagram': 'instagram_accounts', 'github': 'github_trending'}

def load(keys=None):
    """Insert fixture events, shifted so the newest was seen a minute ago; returns key -> event id."""
    latest = max(datetime.fromisoformat(e['first_seen_at']) for e in FIXTURE)
    shift = datetime.now(timezone.utc) - timedelta(minutes=1) - latest
    ids = {}
    with Session.begin() as s:
        task = Task(task_type='scan'); s.add(task); s.flush()
        for e in FIXTURE:
            if keys and e['key'] not in keys:
                continue
            seen = (datetime.fromisoformat(e['first_seen_at']) + shift).isoformat()
            event = Event(title=e['title'], canonical_url=e['signals'][0]['url'], first_seen_at=seen, insight_json={**e['insight'], 'tags': []})
            s.add(event); s.flush()
            for sig in e['signals']:
                run = FetchRun(source_id=SOURCE[sig['platform']], task_id=task.id); s.add(run); s.flush()
                signal = Signal(platform=sig['platform'], external_id=sig['external_id'], canonical_url=sig['url'], title=e['title'], byline=sig['byline'],
                                tier=sig['tier'], first_seen_at=seen,
                                # Shift publication too, or the fixture ages into 旧文不刷屏 and drops out of the list.
                                published_at=(datetime.fromisoformat(sig['published_at']) + shift).isoformat() if sig['published_at'] else seen)
                s.add(signal); s.flush()
                s.add(EventSignal(event_id=event.id, signal_id=signal.id))
                s.add(Snapshot(source_id=SOURCE[sig['platform']], signal_id=signal.id, fetch_run_id=run.id, rank=1, metrics_json={}))
            ids[e['key']] = event.id
    return ids

def key_of(title):
    return next(k for k, t in TITLES.items() if t == title)

# Ground truth for the fake model, by fixture key (unordered pairs).
TRUTH = {frozenset({'e0', 'e1'}): ('SAME_OCCURRENCE', .95),          # Anthropic public-benefit fund: X vs Reddit/HN
         frozenset({'e15', 'e16'}): ('SAME_OCCURRENCE', .9),         # Volvo × NVIDIA autonomous driving
         frozenset({'e3', 'e6'}): ('SAME_STORY', .8),                # Gemini 4 Argon for robotics → Apollo demo
         frozenset({'e11', 'e12'}): ('SAME_OCCURRENCE', .85)}        # Jensen Huang in Paris

def fake_model(calls, fail=()):
    async def fake_run(prompt, on_event, cancelled, tools=True):
        calls.append(prompt)
        assert tools is False
        if len(calls) in fail:
            raise PiError('model_error')
        results = []
        for block in prompt.split('【新报道 ')[1:]:
            q = block.split('】', 1)[0]
            query = key_of(re.search(r'标题：(.+)', block).group(1))
            decisions = []
            for c, title in re.findall(r'【' + q + r' 的候选 (C\d+)】.*\n标题：(.+)', block):
                relation, confidence = TRUTH.get(frozenset({query, key_of(title)}), ('UNRELATED', .9))
                decisions.append({'c': c, 'relation': relation, 'confidence': confidence, 'note': ''})
            results.append({'q': q, 'decisions': decisions})
        return PiResult(json.dumps({'results': results}, ensure_ascii=False), 'test/model', set(), 0)
    return fake_run

def running_cluster(**payload):
    with Session.begin() as s:
        task = Task(task_type='cluster', status='running', payload_json={'trigger': 'manual', **payload}); s.add(task); s.flush()
        return task.id

def stories():
    with Session() as s:
        return {row.event_id: row for row in s.scalars(__import__('sqlalchemy').select(EventCluster))}

def test_text_overlap_recalls_cross_platform_reports():
    with Session() as s:
        load()
        events = {e.title: e for e in s.query(Event)}
    tok = {e['key']: cluster.event_tokens(events[e['title']]) for e in FIXTURE}
    sim = cluster.Similarity(list(tok.values()))
    # The same happening, Chinese digest of an English X story vs a Reddit/HN thread, is recalled.
    assert sim(tok['e0'], tok['e1']) >= cluster.RECALL_MIN
    assert sim(tok['e15'], tok['e16']) >= cluster.RECALL_MIN
    # A designer using Gemini is not recalled for Anthropic's fund.
    assert sim(tok['e0'], tok['e7']) < cluster.RECALL_MIN
    assert 'e:anthropic' in tok['e0'] and 'gemini' in tok['e3']

async def test_execute_cluster_joins_stories_and_keeps_relations(monkeypatch):
    ids = load()
    calls = []
    monkeypatch.setattr(cluster, 'run', fake_model(calls))
    task_id = running_cluster()
    await cluster.execute_cluster(task_id)
    rows = stories()
    with Session() as s:
        task = s.get(Task, task_id)
        relations = s.query(EventRelation).all()
    assert task.status == 'succeeded' and calls
    assert all(rows[i].status == 'done' for i in ids.values())
    assert rows[ids['e0']].story_id == rows[ids['e1']].story_id and rows[ids['e0']].occurrence_id == rows[ids['e1']].occurrence_id
    assert {rows[ids['e0']].role, rows[ids['e1']].role} == {'root', 'occurrence'}
    assert rows[ids['e15']].story_id == rows[ids['e16']].story_id
    # A development joins the story but is its own occurrence.
    assert rows[ids['e3']].story_id == rows[ids['e6']].story_id and rows[ids['e3']].occurrence_id != rows[ids['e6']].occurrence_id
    assert rows[ids['e6']].role == 'development' or rows[ids['e3']].role == 'development'
    # Same company, different repositories: unrelated, two stories.
    assert rows[ids['e13']].story_id != rows[ids['e14']].story_id
    assert relations and {r.prompt_version for r in relations} == {cluster.PROMPT_VERSION} and all(r.model == 'test/model' for r in relations)

async def test_locked_membership_is_never_overwritten(monkeypatch):
    ids = load({'e0', 'e1'})
    with Session.begin() as s:
        cluster.manual_detach(s, ids['e0'])
        locked_story = s.get(EventCluster, ids['e0']).story_id
    calls = []
    monkeypatch.setattr(cluster, 'run', fake_model(calls))
    await cluster.execute_cluster(running_cluster())
    rows = stories()
    assert rows[ids['e0']].story_id == locked_story and rows[ids['e0']].locked and rows[ids['e0']].method == 'manual'
    # Nothing left to judge against: e1 has only the locked event as a candidate and the model says they are one happening.
    assert rows[ids['e1']].status == 'done'

async def test_failed_batches_do_not_block_others_and_give_up_after_three_tries(monkeypatch):
    ids = load()
    calls = []
    monkeypatch.setattr(cluster, 'run', fake_model(calls, fail={1}))
    monkeypatch.setattr(cluster, 'TOP_CANDIDATES', 5)
    monkeypatch.setitem(cluster.CONFIG['pi'], 'cluster_batch_size', 1)
    task_id = running_cluster()
    await cluster.execute_cluster(task_id)
    rows = stories()
    with Session() as s:
        task = s.get(Task, task_id)
    pending = [r for r in rows.values() if r.status == 'pending']
    assert task.status == 'partial' and len(pending) == 1 and pending[0].attempts == 1
    assert sum(r.status == 'done' and r.method == 'pi' for r in rows.values()) >= 1  # later batches still decided
    # Rate limited every time: after MAX_ATTEMPTS the event stops waiting and starts its own story.
    async def always_fail(*args, **kwargs):
        raise PiError('model_error')
    monkeypatch.setattr(cluster, 'run', always_fail)
    for _ in range(cluster.MAX_ATTEMPTS - 1):
        await cluster.execute_cluster(running_cluster())
    row = stories()[pending[0].event_id]
    assert row.status == 'done' and row.method == 'unjudged' and row.role == 'root'

async def test_two_failed_batches_in_a_row_stop_the_run(monkeypatch):
    load()
    calls = []
    monkeypatch.setattr(cluster, 'run', fake_model(calls, fail={1, 2, 3, 4, 5, 6}))
    monkeypatch.setitem(cluster.CONFIG['pi'], 'cluster_batch_size', 1)
    task_id = running_cluster()
    await cluster.execute_cluster(task_id)
    with Session() as s:
        assert s.get(Task, task_id).status == 'failed' and s.get(Task, task_id).error_code == 'model_error'
    assert len(calls) == cluster.MAX_FAILED_BATCHES_IN_ROW

def test_parse_result_requires_every_candidate():
    good = {'q': 'Q1', 'decisions': [{'c': 'C1', 'relation': 'UNRELATED', 'confidence': .9}, {'c': 'C2', 'relation': 'SAME_STORY', 'confidence': .8}]}
    short = {'q': 'Q2', 'decisions': [{'c': 'C1', 'relation': 'UNRELATED', 'confidence': .9}]}
    out = cluster.parse_result(json.dumps({'results': [good, short]}), {'Q1': 2, 'Q2': 2})
    assert list(out) == ['Q1']
    with pytest.raises(PiError):
        cluster.parse_result(json.dumps({'results': [short]}), {'Q2': 2})
    with pytest.raises(PiError):
        cluster.parse_result('{"results": [{"q": "Q1", "decisions": [{"c": "C1", "relation": "MAYBE", "confidence": 1}]}]}', {'Q1': 1})

def test_parse_result_reads_back_titles_echoed_as_labels():
    # Shape of a real Pi answer (2026-10-19): the model wrote titles where the labels belong.
    text = '```json\n' + json.dumps({'results': [
        {'q': 'OpenMOSS-Team/MOSS-Image-Base', 'decisions': [{'c': 'OpenMOSS-Team/MOSS-Image-SFT', 'relation': 'SAME_OCCURRENCE', 'confidence': 0.95}]},
        {'q': 'Qwen 发布 Qwen3.8-Flash-Next', 'decisions': [{'c': 'Qwen/Qwen3.8-27B', 'relation': 'UNRELATED', 'confidence': 0.6},
                                                           {'c': 'datalab-to 发布 indra-ocr', 'relation': 'UNRELATED', 'confidence': 0.99}]},
    ]}, ensure_ascii=False) + '\n```'
    labels = {'Q1': ('OpenMOSS-Team/MOSS-Image-Base', ['OpenMOSS-Team/MOSS-Image-SFT']),
              'Q2': ('Qwen 发布 Qwen3.8-Flash-Next', ['Qwen/Qwen3.8-27B', 'datalab-to 发布 indra-ocr'])}
    out = cluster.parse_result(text, labels)
    assert [d.c for d in out['Q1']] == ['C1'] and out['Q1'][0].relation == 'SAME_OCCURRENCE'
    assert [(d.c, d.confidence) for d in out['Q2']] == [('C1', 0.6), ('C2', 0.99)]

async def test_api_folds_stories_and_manual_corrections(monkeypatch, client):
    ids = load({'e0', 'e1', 'e7'})
    monkeypatch.setattr(cluster, 'run', fake_model([]))
    await cluster.execute_cluster(running_cluster())
    page = client.get('/api/events?limit=50').json()
    assert page['total'] == 2
    folded = next(item for item in page['items'] if item['cluster']['size'] == 2)
    assert folded['id'] in (ids['e0'], ids['e1']) and folded['cluster']['members'][0]['id'] in (ids['e0'], ids['e1'])
    # The Reddit+HN report has more platforms, so it speaks for the story in the latest view.
    assert folded['id'] == ids['e1'] and folded['cluster']['members'][0]['platforms'] == ['x']
    assert client.get('/api/events?limit=50&fold=false').json()['total'] == 3
    detail = client.get(f"/api/events/{ids['e0']}").json()
    assert detail['cluster']['size'] == 2 and detail['relations'][0]['relation'] == 'SAME_OCCURRENCE'
    # Detach by hand: two cards again, and the next run leaves it alone.
    assert client.post(f"/api/events/{ids['e0']}/cluster", json={'action': 'detach'}).json()['locked'] is True
    assert client.get('/api/events?limit=50').json()['total'] == 3
    assert client.post(f"/api/events/{ids['e7']}/cluster", json={'action': 'join', 'target_event_id': ids['e1']}).status_code == 200
    assert client.get('/api/events?limit=50').json()['total'] == 2
    assert client.post(f"/api/events/{ids['e7']}/cluster", json={'action': 'join', 'target_event_id': ids['e7']}).status_code == 400

def test_chain_goes_on_to_brief_when_nothing_to_cluster(monkeypatch):
    briefed = []
    monkeypatch.setattr(cluster, 'runtime_command', lambda: [])
    import app.brief
    monkeypatch.setattr(app.brief, 'create_brief', lambda source, if_older_than_hours=None: briefed.append((source, if_older_than_hours)) or (None, 'nothing'))
    assert cluster.create_cluster(source='scan', brief_if_older=6) == (None, False)
    assert briefed == [('scan', 6)]
    load({'e0'})
    task_id, created = cluster.create_cluster(source='digest')
    assert created and briefed == [('scan', 6)]
    with Session() as s:
        assert s.get(Task, task_id).task_type == 'cluster' and s.get(Task, task_id).priority == 42
