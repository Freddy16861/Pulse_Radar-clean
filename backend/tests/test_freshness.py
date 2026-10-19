"""旧文不刷屏: undated or old article entries stay stored but out of the brief and the default list."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from app import sources
from app.brief import candidates
from app.db import Session
from app.models import Event, EventSignal, FetchRun, Signal, Snapshot, Source, Task
from app.sources import Batch, Item, date_items, item_time
from app.tasks import ingest

FIXTURES = Path(__file__).parent / 'fixtures'
NOW = datetime.now(timezone.utc)

def make(platform, source_id, key, published=None, first_seen=NOW, event=None):
    """One signal (and its event unless `event` is given) seen by `source_id`; returns the event id."""
    with Session.begin() as s:
        task = Task(task_type='scan'); s.add(task); s.flush()
        run = FetchRun(source_id=source_id, task_id=task.id); s.add(run); s.flush()
        url = f'https://example.com/{key}'
        if event is None:
            row = Event(title=key, canonical_url=url, first_seen_at=first_seen.isoformat(),
                        insight_json={'title_zh': key, 'what': key, 'category': 'AI 模型', 'relevance': 80, 'tags': [], 'basis': 'summary'})
            s.add(row); s.flush()
            event = row.id
        signal = Signal(platform=platform, external_id=key, canonical_url=url, title=key, first_seen_at=first_seen.isoformat(),
                        published_at=published.isoformat() if published else None)
        s.add(signal); s.flush()
        s.add(EventSignal(event_id=event, signal_id=signal.id))
        s.add(Snapshot(source_id=source_id, signal_id=signal.id, fetch_run_id=run.id, rank=1, metrics_json={}))
    return event

def test_item_time_from_real_api_responses():
    hn = json.loads((FIXTURES / 'hn_item.json').read_text(encoding='utf-8'))
    repo = json.loads((FIXTURES / 'github_repo.json').read_text(encoding='utf-8'))
    assert item_time('hackernews', hn) == '2026-10-14T17:00:31+00:00'
    assert item_time('github', repo) == '2026-01-18T21:13:39+00:00'
    assert item_time('hackernews', None) is None and item_time('github', {}) is None

async def test_date_items_fills_only_undated(monkeypatch):
    hn = json.loads((FIXTURES / 'hn_item.json').read_text(encoding='utf-8'))
    asked = []
    class Response:
        def json(self):
            return hn
    async def fake_get(client, url, headers=None):
        asked.append(url)
        if url.endswith('/2.json'):
            raise sources.UpstreamError('source_unavailable')
        return Response()
    monkeypatch.setattr(sources, 'get', fake_get)
    items = [Item('1', 'https://a.example/', 'a', 1, {}), Item('2', 'https://b.example/', 'b', 2, {}),
             Item('3', 'https://c.example/', 'c', 3, {}, published_at='2026-10-01T00:00:00+00:00')]
    assert await date_items('hackernews', items) == 1
    assert [i.published_at for i in items] == ['2026-10-14T17:00:31+00:00', None, '2026-10-01T00:00:00+00:00']
    assert len(asked) == 2  # the dated item is not looked up again

def test_listing_rules_and_api(client):
    undated = make('hackernews', 'hn_top', 'hn-undated')
    dated = make('hackernews', 'hn_top', 'hn-dated', published=NOW - timedelta(hours=3))
    old = make('rss', 'rss_feeds', 'rss-old', published=NOW - timedelta(days=30))
    repo = make('github', 'github_trending', 'ComfyUI', published=datetime(2023, 1, 17, tzinfo=timezone.utc))
    hot = make('weibo', 'weibo_hot', 'weibo-hot')  # hot lists have no publication time and are exempt
    merged = make('hackernews', 'hn_top', 'hn-merged')
    make('rss', 'rss_feeds', 'rss-merged', published=NOW - timedelta(hours=5), event=merged)
    listed = {e['id']: e for e in client.get('/api/events?limit=100').json()['items']}
    assert set(listed) == {dated, repo, hot, merged}
    everything = {e['id']: e for e in client.get('/api/events?limit=100&held=true').json()['items']}
    assert set(everything) == {undated, dated, old, repo, hot, merged}
    assert everything[undated]['held_back'] == 'undated' and everything[old]['held_back'] == 'archived'
    assert everything[hot]['held_back'] is None and everything[merged]['held_back'] is None
    with Session() as s:
        assert {c['event_id'] for c in candidates(s)} == {dated, repo, hot, merged}
    counts = {c['category']: c['count'] for c in client.get('/api/categories').json()}
    assert counts['AI 模型'] == 4
    assert {c['category']: c['count'] for c in client.get('/api/categories?held=true').json()}['AI 模型'] == 6

def test_ingest_fills_date_found_later_but_keeps_known_date():
    with Session.begin() as s:
        source = s.get(Source, 'hf_trending')
        task = Task(task_type='scan'); s.add(task); s.flush()
        stamp = NOW.isoformat()
        for published in (None, '2026-10-16T12:42:32+00:00', '2026-10-17T00:00:00+00:00'):
            run = FetchRun(source_id=source.id, task_id=task.id); s.add(run); s.flush()
            ingest(s, source, run, Batch(source.id, source.board, stamp, [Item('Comfy-Org/MOSS-Image', 'https://huggingface.co/Comfy-Org/MOSS-Image', 'MOSS', 1, {}, published_at=published)],
                                         'success', None, 1, 'json-api-v1', 1))
        signal = s.query(Signal).filter_by(external_id='Comfy-Org/MOSS-Image').one()
        assert signal.published_at == '2026-10-16T12:42:32+00:00'
