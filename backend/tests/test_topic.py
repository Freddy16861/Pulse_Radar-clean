"""Tech and AI only (topic.py): what the dashboard leaves out is left out everywhere."""
from datetime import datetime, timedelta, timezone
from app import brief, digest, outfeeds
from app.db import Session
from app.models import Event, EventSignal, Feedback, FetchRun, Signal, Snapshot, Task
from app.topic import min_relevance

NOW = datetime.now(timezone.utc)

def add(title, source_id, platform, insight, hours=2):
    with Session.begin() as s:
        event = Event(title=title, canonical_url=f'https://example.com/{title}', first_seen_at=(NOW - timedelta(hours=hours)).isoformat(),
                      insight_json={'title_zh': title, 'what': 'x', 'why': '', 'tags': [], **insight} if insight else None)
        signal = Signal(platform=platform, external_id=title, canonical_url=event.canonical_url, title=title,
                        published_at=(NOW - timedelta(hours=hours)).isoformat(), first_seen_at=(NOW - timedelta(hours=hours)).isoformat())
        s.add_all([event, signal]); s.flush()
        s.add(EventSignal(event_id=event.id, signal_id=signal.id))
        task = Task(task_type='scan'); s.add(task); s.flush()
        run = FetchRun(source_id=source_id, task_id=task.id); s.add(run); s.flush()
        s.add(Snapshot(source_id=source_id, signal_id=signal.id, fetch_run_id=run.id, observed_at=(NOW - timedelta(hours=hours)).isoformat(), rank=1, metrics_json={}))
        return event.id

def seed():
    tech = add('tech', 'hn_top', 'hackernews', {'category': 'AI 模型', 'relevance': 90})
    off = [add('gossip', 'weibo_hot', 'weibo', {'category': '大众热点', 'relevance': 90}),
           add('chatter', 'weibo_hot', 'weibo', {'category': '科技其他', 'relevance': min_relevance() - 1}),
           add('raw', 'douyin_hot', 'douyin', None)]
    return tech, off

def test_off_topic_events_appear_nowhere(client):
    tech, off = seed()
    with Session.begin() as s:
        s.add_all([Feedback(event_id=tech, action='saved'), Feedback(event_id=off[0], action='saved')])
    for params in ({}, {'sort': 'priority'}, {'sort': 'heat'}, {'held': True}, {'fold': False}, {'feedback': 'saved'}, {'q': 'gossip'}):
        assert [e['id'] for e in client.get('/api/events', params=params).json()['items']] in ([tech], []), params
    assert '大众热点' not in {c['category'] for c in client.get('/api/categories').json()}
    with Session() as s:
        assert [c['event_id'] for c in brief.candidates(s)] == [tech]
        assert {r['event'].id for r in outfeeds.selected(s)} <= {tech}

def test_digest_reads_tech_and_official_sources_before_hot_lists():
    hot = add('hot', 'weibo_hot', 'weibo', None, hours=1)        # newest, but a hot list
    social = add('social', 'instagram_explore', 'instagram', None, hours=2)
    article = add('article', 'hn_top', 'hackernews', None, hours=3)
    with Session() as s:
        assert [item['event_id'] for item, _ in digest.pending_events(s, 10)] == [article, social, hot]
