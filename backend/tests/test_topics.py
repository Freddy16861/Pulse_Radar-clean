from datetime import datetime, timezone
import json
import re
import pytest
from app import topics
from app.db import Session
from app.models import Event, EventSignal, Signal, Snapshot, Task, FetchRun, TopicReport, TopicScore
from app.pi_bridge import PiError, PiResult

def make_events(specs):
    """specs: [(title_zh, category, points)] -> event ids."""
    stamp = datetime.now(timezone.utc).isoformat()
    ids = []
    with Session.begin() as s:
        task = Task(task_type='scan'); s.add(task); s.flush()
        run = FetchRun(source_id='hn_top', task_id=task.id); s.add(run); s.flush()
        for i, (title, category, points) in enumerate(specs):
            event = Event(title=f'Item {i}', canonical_url=f'https://example.com/{i}', first_seen_at=stamp,
                          insight_json={'title_zh': title, 'what': f'说明{i}', 'category': category, 'relevance': 70, 'tags': [], 'basis': 'summary'})
            signal = Signal(platform='hackernews', external_id=str(i), canonical_url=f'https://example.com/{i}', title=f'Item {i}', published_at=stamp)
            s.add_all([event, signal]); s.flush()
            s.add(EventSignal(event_id=event.id, signal_id=signal.id))
            s.add(Snapshot(source_id='hn_top', signal_id=signal.id, fetch_run_id=run.id, rank=i + 1, metrics_json={'points': points}))
            ids.append(event.id)
    return ids

def running():
    with Session.begin() as s:
        task = Task(task_type='topic_radar', status='running'); s.add(task); s.flush()
        return task.id

def fake_model(calls, details, screens):
    """A model that answers each of the three prompts by the titles it is given."""
    async def run(prompt, on_event, cancelled, tools=True):
        rows = re.findall(r'^(\d+)\. ([^｜\n]+)', prompt, re.M)
        if '给每条打 0-10 分' in prompt:
            calls.append(('screen', [t.strip() for _, t in rows]))
            return PiResult(json.dumps({n: screens[t.strip()] for n, t in rows}), 'fake', set(), 0)
        if 'breakthrough（突破性）' in prompt:
            calls.append(('detail', [t.strip() for _, t in rows]))
            return PiResult(json.dumps({n: details[t.strip()] for n, t in rows}), 'fake', set(), 0)
        blocks = json.loads(prompt[prompt.index('[{'):])
        calls.append(('cards', [b['id'] for b in blocks]))
        picks = [{'title': b['line'].split(' ｜')[0], 'what': '这是什么', 'breakthrough': '新在哪', 'principles': ['原理一', '原理二', '原理三'],
                  'format': '科技热点拆解', 'caveat': '', 'event_ids': [b['id'], 'unknown-id']} for b in blocks]
        return PiResult(json.dumps({'picks': picks}), 'fake', set(), 0)
    return run

DETAILS = {
    '1GB 权重里跑任天堂': {'breakthrough': 90, 'demo': 95, 'explainable': 85, 'ai': 90, 'kind': 'demo'},
    'AI 证明数学猜想': {'breakthrough': 95, 'demo': 20, 'explainable': 80, 'ai': 90, 'kind': 'proof'},
}
SCREENS = {'1GB 权重里跑任天堂': 9, 'AI 证明数学猜想': 8, '某公司融资': 1, '明星结婚': 0}

@pytest.mark.asyncio
async def test_radar_scores_once_ranks_demos_over_proofs_and_respects_verdicts(monkeypatch):
    ids = make_events([('1GB 权重里跑任天堂', '开源项目', 200), ('AI 证明数学猜想', '研究论文', 300), ('某公司融资', '行业动态', 50),
                       ('明星结婚', '大众热点', 999)])
    calls = []
    monkeypatch.setattr(topics, 'run', fake_model(calls, DETAILS, SCREENS))
    await topics.execute_topics(running())
    # 大众热点 without a tech word never reaches the model; only screened >= 5 get a detailed score.
    assert sorted(calls[0][1]) == sorted(['1GB 权重里跑任天堂', 'AI 证明数学猜想', '某公司融资'])
    assert sorted(calls[1][1]) == sorted(['1GB 权重里跑任天堂', 'AI 证明数学猜想'])
    assert calls[2] == ('cards', [ids[0], ids[1]])  # the demo outranks the proof despite less heat
    with Session() as s:
        report = s.scalar(select_latest())
        picks = report.content_json['picks']
        assert [p['lead_event_id'] for p in picks] == [ids[0], ids[1]] and picks[0]['event_ids'] == [ids[0]]
        assert picks[0]['scores']['kind'] == 'demo' and picks[0]['final'] > picks[1]['final']
        assert s.get(TopicScore, ids[2]).screen == 1 and s.get(TopicScore, ids[2]).detail_json is None
    # Second run: nothing is scored again; a skipped pick is not offered again.
    with Session.begin() as s:
        s.get(TopicScore, ids[1]).verdict = 'skip'
    calls.clear()
    await topics.execute_topics(running())
    assert calls == [('cards', [ids[0]])]

@pytest.mark.asyncio
async def test_radar_failure_keeps_previous_report(monkeypatch):
    make_events([('1GB 权重里跑任天堂', '开源项目', 200)])
    async def broken(*args, **kwargs):
        raise PiError('rate_limited')
    monkeypatch.setattr(topics, 'run', broken)
    task_id = running()
    await topics.execute_topics(task_id)
    with Session() as s:
        task = s.get(Task, task_id)
        # The screen batch failed, so nothing passed: no report, a clear reason.
        assert task.status == 'failed' and task.error_code == 'nothing_to_pick' and not s.scalar(select_latest())

def test_on_radar_keeps_tech_hot_list_items():
    def event(category, title, relevance=40):
        return Event(title=title, canonical_url='u', insight_json={'title_zh': title, 'category': category, 'relevance': relevance} if category else None)
    assert topics.on_radar(event('AI 模型', '任何标题'))
    assert topics.on_radar(event('大众热点', '特斯拉 FSD 入华'))
    assert not topics.on_radar(event('大众热点', '特斯拉 FSD 入华', relevance=10))
    assert not topics.on_radar(event('大众热点', '明星结婚'))
    assert topics.on_radar(event(None, '华为发布新芯片')) and not topics.on_radar(event(None, '今日天气'))

def test_final_score_weights_and_kind_factor():
    full = {'breakthrough': 100, 'demo': 100, 'explainable': 100, 'ai': 100}
    assert topics.final_score({**full, 'kind': 'demo'}, 100) == 100
    assert topics.final_score({**full, 'kind': 'proof'}, 100) == 60

def test_topics_api_latest_and_verdict(client):
    ids = make_events([('1GB 权重里跑任天堂', '开源项目', 200)])
    assert client.get('/api/topics/latest').status_code == 404
    with Session.begin() as s:
        task = Task(task_type='topic_radar', status='succeeded'); s.add(task); s.flush()
        s.add(TopicReport(task_id=task.id, model_name='m', content_json={'candidate_count': 1, 'picks': [
            {'title': 't', 'what': 'w', 'breakthrough': 'b', 'principles': ['p'], 'format': '科技热点拆解', 'caveat': '', 'event_ids': [ids[0], 'gone'],
             'lead_event_id': ids[0], 'final': 80, 'scores': {'heat': 50}}]}))
    assert client.post(f'/api/topics/{ids[0]}/verdict', json={'verdict': 'want'}).json() == {'status': 'ok'}
    data = client.get('/api/topics/latest').json()
    assert data['candidate_count'] == 1 and data['picks'][0]['verdict'] == 'want' and [e['id'] for e in data['picks'][0]['events']] == [ids[0]]
    assert client.post(f'/api/topics/{ids[0]}/verdict', json={'verdict': 'reset'}).status_code == 200
    assert client.get('/api/topics/latest').json()['picks'][0]['verdict'] is None
    assert client.post('/api/topics/nope/verdict', json={'verdict': 'want'}).status_code == 404
    assert client.post(f'/api/topics/{ids[0]}/verdict', json={'verdict': 'maybe'}).status_code == 422

def select_latest():
    from sqlalchemy import select
    return select(TopicReport).order_by(TopicReport.created_at.desc()).limit(1)

def test_metric_ranks_each_kind_against_its_own():
    assert topics.metric('x', {'tweets': 5000}) == ('x:tweets', 5000)
    assert topics.metric('x', {'likes': 900, 'views': 1}) == ('x:likes', 900)
    assert topics.metric('huggingface', {'upvotes': 77}) == ('huggingface:upvotes', 77)
    assert topics.metric('reddit', {'comments': 3}) == (None, None)
