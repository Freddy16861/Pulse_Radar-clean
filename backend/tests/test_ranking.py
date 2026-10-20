"""Priority and heat sorts score in bulk; the order must match scoring each event on its own (event_data)."""
from datetime import datetime, timedelta, timezone
from sqlalchemy import select
from app.db import Session
from app.routes_events import RANK_WINDOW_DAYS, event_data, ranked
from app.models import Event, EventSignal, FetchRun, Signal, Snapshot, Task

NOW = datetime.now(timezone.utc)

def seed():
    """Events with different relevance, tiers, board ranks, platforms and ages; returns the id of one too old to rank."""
    with Session.begin() as s:
        task = Task(task_type='scan'); s.add(task); s.flush()
        old = None
        for i in range(12):
            hours = 400 if i == 11 else i * 5
            event = Event(title=f'Story {i}', canonical_url=f'https://example.com/{i}', first_seen_at=(NOW - timedelta(hours=hours)).isoformat(),
                          insight_json={'relevance': 40 + (i * 7) % 50} if i % 3 else None)
            s.add(event); s.flush()
            for j, (platform, source, tier) in enumerate([('hackernews', 'hn_top', 'T2'), ('rss', 'rss_feeds', 'T1')][:1 + i % 2]):
                signal = Signal(platform=platform, external_id=f'{platform}-{i}-{j}', canonical_url=f'https://example.com/{i}/{j}', title=f'Story {i}', tier=tier)
                s.add(signal); s.flush()
                s.add(EventSignal(event_id=event.id, signal_id=signal.id))
                for k, back in enumerate((hours + 30, hours + 1)):  # an older and a latest observation: only the latest rank counts
                    run = FetchRun(source_id=source, task_id=task.id); s.add(run); s.flush()
                    s.add(Snapshot(source_id=source, signal_id=signal.id, fetch_run_id=run.id, rank=1 + (i + k * 9) % 20,
                                   observed_at=(NOW - timedelta(hours=back)).isoformat(), metrics_json={}))
            if i == 11:
                old = event.id
    return old

def test_bulk_ranking_matches_scoring_each_event():
    old = seed()
    for sort in ('priority', 'heat'):
        with Session() as s:
            order = ranked(s, select(Event), sort)
        with Session() as s:
            since = (NOW - timedelta(days=RANK_WINDOW_DAYS)).isoformat()
            each = sorted((event_data(s, e) for e in s.scalars(select(Event).where(Event.first_seen_at >= since))),
                          key=lambda e: (e['score_json'][sort], e['score_json']['priority'], e['first_seen_at']), reverse=True)
        assert order == [e['id'] for e in each] and len(order) == 11 and old not in order

def test_priority_sort_ranks_the_window_and_latest_still_lists_old_entries(client):
    old = seed()
    ids = lambda sort: [e['id'] for e in client.get(f'/api/events?sort={sort}&held=true&limit=100').json()['items']]
    assert old not in ids('priority') and old in ids('latest')
