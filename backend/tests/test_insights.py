from datetime import datetime, timedelta, timezone
from app import insights
from app.db import Session
from app.models import Brief, Event, EventSignal, Feedback, FetchRun, Idea, Report, Signal, Snapshot, Task

NOW = datetime.now(timezone.utc)

def seed(spec):
    """spec: list of (platform, entities, [(hours_ago, metrics), ...]) -> event ids"""
    ids = []
    with Session.begin() as s:
        task = Task(task_type='scan'); s.add(task); s.flush()
        run = FetchRun(source_id='hn_top', task_id=task.id); s.add(run); s.flush()
        for i, (platform, entities, points) in enumerate(spec):
            first = (NOW - timedelta(hours=max(h for h, _ in points))).isoformat()
            event = Event(title=f'Item {i}', canonical_url=f'https://example.com/{i}', first_seen_at=first,
                          insight_json={'title_zh': f'条目{i}', 'what': 'x', 'category': 'AI 模型', 'relevance': 70 + i, 'entities': entities})
            signal = Signal(platform=platform, external_id=f'{platform}-{i}', canonical_url=f'https://example.com/{i}', title=f'Item {i}', published_at=datetime.now(timezone.utc).isoformat())
            s.add_all([event, signal]); s.flush()
            s.add(EventSignal(event_id=event.id, signal_id=signal.id))
            for hours, metrics in points:
                run = FetchRun(source_id='hn_top', task_id=task.id); s.add(run); s.flush()
                s.add(Snapshot(source_id='hn_top', signal_id=signal.id, fetch_run_id=run.id, rank=1, observed_at=(NOW - timedelta(hours=hours)).isoformat(), metrics_json=metrics))
            ids.append(event.id)
    return ids

def build():
    with Session() as s:
        return insights.build(s, 7)

def test_rising_entities_compare_latest_day_with_prior_days():
    seed([('hackernews', ['DeepSeek'], [(0.1, {'points': 10})]),
          ('huggingface', ['deepseek', 'Hugging Face'], [(0.1, {'likes': 5})]),
          ('github', ['Deep Seek'], [(0.1, {'stars': 5})]),
          ('github', ['DeepSeek'], [(50, {'stars': 1})]),
          ('hackernews', ['Qwen3.8'], [(0.1, {'points': 1})]),
          ('v2ex', ['Qwen 3.8'], [(0.2, {'replies': 1})])])
    data = build()
    rising = {r['key']: r for r in data['rising']}
    assert 'huggingface' not in rising  # platform names are not trends
    assert rising['deepseek']['count'] == 3 and rising['deepseek']['platforms'] == ['github', 'hackernews', 'huggingface']
    assert rising['qwen38']['is_new'] and rising['qwen38']['name'] in ('Qwen3.8', 'Qwen 3.8')
    assert data['history_days'] >= 2 and data['resonance']['entities'][0]['key'] in ('deepseek', 'qwen38')

def test_momentum_ranks_against_each_platforms_typical_pace():
    seed([('hackernews', [], [(4, {'points': 10}), (2, {'points': 210})]),
          ('hackernews', [], [(4, {'points': 10}), (2, {'points': 20})]),
          ('hackernews', [], [(4, {'points': 10}), (2, {'points': 30})]),
          ('bilibili', [], [(4, {'view': 1000}), (2, {'view': 900000})]),
          ('bilibili', [], [(4, {'view': 1000}), (2, {'view': 3000})]),
          ('github', [], [(4, {'stars': 5}), (2, {'stars': 5})])])
    momentum = build()['momentum']
    assert {m['platform'] for m in momentum} == {'hackernews', 'bilibili'}  # flat GitHub item excluded
    top = momentum[0]
    assert top['rate'] > 0 and top['hours'] == 2.0 and top['unit'] in ('points', 'plays')
    hn = [m for m in momentum if m['platform'] == 'hackernews']
    assert hn[0]['delta'] == 200 and hn[0]['rate'] == 100.0

def test_long_running_resonance_topics_and_pipeline():
    ids = seed([('hackernews', [], [(60, {'points': 1}), (30, {'points': 2}), (1, {'points': 3})]),
                ('huggingface', [], [(1, {'likes': 1})]),
                ('github', [], [(1, {'stars': 1})])])
    with Session.begin() as s:
        task = Task(task_type='brief', status='succeeded'); s.add(task); s.flush()
        s.add(Brief(task_id=task.id, model_name='m', content_json={'topics': [{'title': '共振话题', 'event_ids': ids[:2], 'lead_event_id': ids[0]}, {'title': '单平台', 'event_ids': [ids[2]]}]}))
        rtask = Task(task_type='event_research', status='succeeded'); s.add(rtask); s.flush()
        report = Report(event_id=ids[1], task_id=rtask.id, report_json={'claims': []}, model_name='m'); s.add(report); s.flush()
        s.add(Feedback(event_id=ids[0], action='saved'))
        s.add(Idea(event_id=ids[2], profile_id='default', source_research_id=report.id, content_json={}))
        s.add(Feedback(event_id=ids[2], action='produced'))
    data = build()
    assert data['long_running'][0]['id'] == ids[0] and data['long_running'][0]['days'] >= 2
    assert [t['title'] for t in data['resonance']['topics']] == ['共振话题']
    stages = {p['key']: p for p in data['pipeline']}
    assert stages['saved_unresearched']['count'] == 1 and stages['researched_no_idea']['events'][0]['id'] == ids[1]
    assert stages['idea_not_produced']['count'] == 0 and stages['produced_week']['count'] == 1
    assert data['status']['sources_enabled'] >= 1

def test_empty_database_is_well_formed(client):
    data = client.get('/api/insights').json()
    assert data['rising'] == [] and data['momentum'] == [] and data['history_days'] == 0 and len(data['pipeline']) == 4

def test_events_filter_by_entity(client):
    ids = seed([('hackernews', ['DeepSeek'], [(1, {'points': 1})]), ('github', ['Qwen'], [(1, {'stars': 1})])])
    found = client.get('/api/events', params={'entity': 'deep seek'}).json()['items']
    assert [e['id'] for e in found] == [ids[0]]

def test_publisher_naming_itself_is_not_a_trend():
    ids = seed([('rss', ['OpenAI', 'Codex'], [(0.1, {})]), ('rss', ['OpenAI', 'Codex'], [(0.1, {})])])
    with Session.begin() as s:
        for signal in s.query(Signal).all():
            signal.byline = 'OpenAI News'
    rising = {r['key'] for r in build()['rising']}
    assert 'openai' not in rising and 'codex' in rising


def test_dashboard_series_volume_matrix_and_presence():
    ids = seed([('hackernews', ['DeepSeek'], [(30, {'points': 1}), (1, {'points': 2})]),
                ('github', ['DeepSeek'], [(1, {'stars': 1})]),
                ('github', ['Qwen'], [(30, {'stars': 1})])])
    data = build()
    assert len(data['day_labels']) == len(data['data_days']) == 2 and all(len(l) == 5 for l in data['day_labels'])
    volume = {v['platform']: v for v in data['volume']}
    assert volume['hackernews']['counts'] == [1, 1] and volume['github']['counts'] == [1, 1] and volume['github']['total'] == 2
    assert data['daily_events'] == [2, 2] and data['status']['events_prev_window'] == 0
    matrix = data['resonance']['matrix']
    assert matrix['platforms'] == ['github', 'hackernews'] and matrix['rows'][0]['key'] == 'deepseek' and matrix['rows'][0]['counts'] == [1, 1]
    assert data['long_running'][0]['id'] == ids[0] and data['long_running'][0]['presence'] == [1, 1]
    assert {e['id'] for e in data['latest']} == set(ids) and data['latest'][0]['platforms']

def test_dashboard_leaves_out_gossip_and_counts_only_tech_and_ai():
    # One tech story plus hot-list chatter: 大众热点, low relevance, not digested yet. Two platforms each so heat could list them.
    keep, low, popular, raw = seed([('weibo', ['DeepSeek'], [(0.1, {'heat': 1})])] * 4)
    with Session.begin() as s:
        s.get(Event, low).insight_json = {**s.get(Event, low).insight_json, 'relevance': insights.min_relevance() - 1, 'entities': ['小天才']}
        s.get(Event, popular).insight_json = {**s.get(Event, popular).insight_json, 'category': '大众热点', 'relevance': 90, 'entities': ['韩路']}
        s.get(Event, raw).insight_json = None  # not digested yet
    data = build()
    assert [e['id'] for e in data['latest']] == [keep]
    assert {e['id'] for e in data['long_running'] + data['momentum']} <= {keep}
    assert data['volume'][0]['total'] == 1 and data['status']['events_in_window'] == 1
    assert data['status']['collected_in_window'] == 4 and data['status']['filtered_out'] == 3
    assert not {'小天才', '韩路'} & {k for r in data['rising'] for k in (r['key'], r['name'])}
