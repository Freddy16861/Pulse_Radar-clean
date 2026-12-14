"""Rule-based daily report on events cut from the live database (2026-10-19)."""
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
from app import daily
from app.db import Session
from app.models import DailyReport, Event, EventCluster, EventSignal, FetchRun, Signal, Snapshot, Story, Task

FIXTURE = {e['key']: e for e in json.loads((Path(__file__).parent / 'fixtures' / 'cluster_events.json').read_text(encoding='utf-8'))}
EDITION = date(2026, 10, 19)
START, END = daily.window(EDITION)

def report(key, at, source_id, tier, relevance=None, byline=None, suffix=''):
    """A fixture event first seen (and digested) at `at`, carried by `source_id` at that time."""
    e = FIXTURE[key]
    insight = {**e['insight'], 'tags': [], 'processed_at': at.isoformat()}
    if relevance is not None:
        insight['relevance'] = relevance
    platform = e['signals'][0]['platform']
    with Session.begin() as s:
        event = Event(title=e['title'] + suffix, canonical_url=e['signals'][0]['url'] + suffix, first_seen_at=at.isoformat(), insight_json=insight)
        s.add(event); s.flush()
        signal = Signal(platform=platform, external_id=key + suffix, canonical_url=event.canonical_url, title=event.title, tier=tier,
                        byline=byline or e['signals'][0]['byline'], published_at=at.isoformat(), first_seen_at=at.isoformat())
        s.add(signal); s.flush()
        s.add(EventSignal(event_id=event.id, signal_id=signal.id))
        task = Task(task_type='scan'); s.add(task); s.flush()
        run = FetchRun(source_id=source_id, task_id=task.id); s.add(run); s.flush()
        s.add(Snapshot(source_id=source_id, signal_id=signal.id, fetch_run_id=run.id, observed_at=at.isoformat(), rank=1, metrics_json={}))
        return event.id

def also_seen(event_id, source_id, at):
    with Session.begin() as s:
        signal_id = s.query(EventSignal).filter_by(event_id=event_id).first().signal_id
        task = Task(task_type='scan'); s.add(task); s.flush()
        run = FetchRun(source_id=source_id, task_id=task.id); s.add(run); s.flush()
        s.add(Snapshot(source_id=source_id, signal_id=signal_id, fetch_run_id=run.id, observed_at=at.isoformat(), rank=1, metrics_json={}))

def story(*ids, developments=()):
    with Session.begin() as s:
        row = Story(); s.add(row); s.flush()
        for i, event_id in enumerate(ids):
            s.add(EventCluster(event_id=event_id, status='done', story_id=row.id, occurrence_id='dev' if event_id in developments else 'main',
                               role='root' if i == 0 else 'development' if event_id in developments else 'occurrence', method='pi'))
        return row.id

def build(edition=EDITION):
    with Session() as s:
        return daily.build(s, edition)

def test_edition_window_in_local_time():
    # Asia/Shanghai (the tests' timezone, see conftest) is UTC+8: the 2026-10-19 edition covers 10-18 08:00 to 10-19 08:00 local.
    assert (START.isoformat(), END.isoformat()) == ('2026-10-18T00:00:00+00:00', '2026-10-19T00:00:00+00:00')
    assert daily.current_edition(datetime(2026, 10, 18, 23, 59, tzinfo=timezone.utc)) == date(2026, 10, 18)
    assert daily.current_edition(datetime(2026, 10, 19, 0, 0, tzinfo=timezone.utc)) == EDITION

def test_one_entry_per_story_with_its_most_first_hand_report():
    at = START + timedelta(hours=5)
    thread = report('e1', at, 'hn_top', 'T2', relevance=85)
    x = report('e0', at + timedelta(hours=1), 'x_explore', 'HOT', relevance=80)
    blog = report('e2', at, 'rss_feeds', 'T1', relevance=70, byline='Google DeepMind News')
    robot = report('e6', at + timedelta(hours=2), 'instagram_accounts', 'T1', relevance=75, byline='@googledeepmind')
    story(thread, x)
    story(blog, robot, developments=(robot,))
    content = build()
    items = {i['event_id']: i for i in content['items']}
    assert set(items) == {thread, blog}
    assert [d['event_id'] for d in items[thread]['developments']] == [x] and items[thread]['sources'] == 2
    assert items[blog]['official'] and [d['event_id'] for d in items[blog]['developments']] == [robot]
    assert content['headline']['event_id'] == content['items'][0]['event_id']

def test_bars_by_tier_and_official_with_three_sources():
    at = START + timedelta(hours=3)
    official_low = report('e3', at, 'rss_feeds', 'T1', relevance=61, byline='Google DeepMind News')   # clears the T1 bar (60)
    media_low = report('e13', at, 'github_trending', 'T2', relevance=70)                            # misses the T2 bar (76)
    quiet_official = report('e15', at, 'instagram_accounts', 'T1', relevance=20, byline='@nvidia')    # below every bar, and off topic (topic.py):
    for source in ('hn_top', 'reddit_hot'):
        also_seen(quiet_official, source, at + timedelta(hours=1))                                    # three sources carrying it don't bring it back
    late = report('e4', END - timedelta(minutes=5), 'rss_feeds', 'T1', relevance=90, byline='Google DeepMind News')
    with Session.begin() as s:  # digested after the cut-off: belongs to the next edition
        event = s.get(Event, late)
        event.insight_json = {**event.insight_json, 'processed_at': (END + timedelta(minutes=10)).isoformat()}
    ids = {i['event_id'] for i in build()['items']}
    assert ids == {official_low}
    assert late in {i['event_id'] for i in build(EDITION + timedelta(days=1))['items']}

def test_follow_ups_need_a_new_move_or_four_sources():
    previous_at = START - timedelta(hours=10)
    first = report('e1', previous_at, 'hn_top', 'T2', relevance=90)
    s_id = story(first)
    with Session.begin() as s:
        s.add(DailyReport(edition_date=(EDITION - timedelta(days=1)).isoformat(), window_start='', window_end='', rule_version='daily-v1',
                          content_json={'items': [{'story_id': s_id, 'event_id': first, 'developments': []}], 'flash': []}))
    at = START + timedelta(hours=2)
    echo = report('e0', at, 'x_explore', 'HOT', relevance=85)
    with Session.begin() as s:
        s.add(EventCluster(event_id=echo, status='done', story_id=s_id, occurrence_id='main', role='occurrence', method='pi'))
    content = build()
    assert not content['items'] and content['flash'][0]['event_id'] == echo and content['flash'][0]['reason'] == 'follow_up'
    # Four independent sources make it news again.
    for source in ('reddit_hot', 'weibo_tech', 'zhihu_hot'):
        also_seen(echo, source, at + timedelta(hours=1))
    content = build()
    assert content['items'][0]['event_id'] == echo and content['items'][0]['follow_up'] and content['items'][0]['sources'] == 4

def test_two_per_source_twelve_items_ten_flashes():
    at = START + timedelta(hours=1)
    for n in range(30):
        report(['e2', 'e3', 'e4', 'e5'][n % 4], at + timedelta(minutes=n), 'rss_feeds', 'T1', relevance=90 - n % 7,
               byline=f'Feed {n % 8}', suffix=f'-{n}')
    content = build()
    assert len(content['items']) == daily.MAIN_LIMIT and len(content['flash']) == daily.FLASH_LIMIT
    per_source = {}
    for item in content['items']:
        per_source[item['source_key']] = per_source.get(item['source_key'], 0) + 1
    assert max(per_source.values()) <= daily.PER_SOURCE
    assert {f['reason'] for f in content['flash']} <= {'source_cap', 'overflow'}

def test_ensure_writes_each_edition_once_and_catches_up(client):
    report('e1', START - timedelta(days=2), 'hn_top', 'T2', relevance=90)
    report('e0', START + timedelta(hours=2), 'x_explore', 'HOT', relevance=90)
    now = END + timedelta(hours=1)
    written = daily.ensure(now)
    # Data starts with the window of the edition two days back: it and the ones since are written, oldest first; none before the data.
    assert written == [(EDITION - timedelta(days=d)).isoformat() for d in (2, 1, 0)]
    assert daily.ensure(now) == []
    latest = client.get('/api/daily/latest').json()
    assert latest['edition_date'] == EDITION.isoformat() and latest['items'][0]['title'] == FIXTURE['e0']['insight']['title_zh']
    assert [d['edition_date'] for d in client.get('/api/daily').json()] == [(EDITION - timedelta(days=d)).isoformat() for d in (0, 1, 2)]
    assert client.get('/api/daily/2026-10-17').json()['items'][0]['event_id'] != latest['items'][0]['event_id']
    assert client.get('/api/daily/2020-01-01').status_code == 404
