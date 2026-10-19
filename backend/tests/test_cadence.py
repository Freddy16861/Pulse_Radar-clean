"""按节奏判断断更, with the publication days real feeds listed on 2026-10-19."""
from datetime import date, datetime, timedelta, timezone
from email.utils import format_datetime
from types import SimpleNamespace
import httpx
from app import cadence, sources
from app.db import Session
from app.models import FeedState, Source
from app.tasks import create_scan, execute_scan

TODAY = date(2026, 10, 19)
SIMON = ['2026-10-07', '2026-10-08', '2026-10-09', '2026-10-10', '2026-10-11', '2026-10-12', '2026-10-13', '2026-10-14', '2026-10-15', '2026-10-16', '2026-10-17', '2026-10-18']
DWARKESH = ['2026-07-29', '2026-08-03', '2026-08-07', '2026-08-11', '2026-08-25', '2026-08-29', '2026-08-31', '2026-09-01', '2026-09-08', '2026-09-11', '2026-09-17', '2026-10-01']
DYNOMIGHT = ['2026-07-22', '2026-07-28', '2026-07-30', '2026-08-02', '2026-08-11', '2026-09-24']
QBITAI = ['2026-10-16', '2026-10-17']

def test_daily_blog_is_on_rhythm():
    verdict = cadence.judge(SIMON, TODAY)
    assert verdict == {'status': 'ok', 'reason': None, 'days': 12, 'last_day': '2026-10-18', 'silent_days': 1, 'median_gap_days': 1}

def test_quiet_for_more_than_four_gaps_is_possibly_stale():
    # Usually every 4 days, nothing for 18: 18 > 4 × 4.
    assert cadence.judge(DWARKESH, TODAY) == {'status': 'stale', 'reason': None, 'days': 12, 'last_day': '2026-10-01', 'silent_days': 18, 'median_gap_days': 4.0}
    # Every 6 days or so (gaps 6, 2, 3, 9, 44 → median 6), silent 25 days.
    assert cadence.judge(DYNOMIGHT, TODAY)['status'] == 'stale' and cadence.judge(DYNOMIGHT, TODAY)['median_gap_days'] == 6
    # The same history judged on 2026-10-10, nine days after its last post (< 16): still on rhythm.
    assert cadence.judge(DWARKESH, date(2026, 10, 10))['status'] == 'ok'

def test_no_rhythm_is_unknown_never_a_failure():
    # A news feed that lists only its last two days: fewer than 4 days, no rhythm yet.
    assert cadence.judge(QBITAI, TODAY) == {'status': 'unknown', 'reason': 'too_few_days', 'days': 2, 'last_day': '2026-10-17', 'silent_days': 2, 'median_gap_days': None}
    # Read fine, but its newest entries are older than the 90-day window (susam.net, last post in May).
    assert cadence.judge([], TODAY)['reason'] == 'none_in_window'
    assert cadence.judge(None, TODAY)['reason'] == 'not_read'
    # Days that fell out of the window no longer count.
    assert cadence.judge(['2026-06-01', '2026-06-08', '2026-06-15', '2026-07-01'], TODAY)['reason'] == 'none_in_window'

def test_days_are_deduplicated_windowed_and_merged():
    items = [SimpleNamespace(published_at=p) for p in ('2026-10-18T23:43:09+00:00', '2026-10-18T01:00:00+00:00', '2026-05-24T00:00:00+00:00', None, '2026-10-20T00:00:00+00:00')]
    assert cadence.output_days(items, TODAY) == ['2026-10-18']  # same day once, outside the window and future days dropped
    assert cadence.merge(['2026-07-01', '2026-10-01'], ['2026-10-18'], TODAY) == ['2026-10-01', '2026-10-18']

RSS = '''<?xml version="1.0"?><rss version="2.0"><channel><title>Dwarkesh</title>{}</channel></rss>'''
ITEM = '<item><title>Post {0}</title><link>https://www.dwarkesh.com/p/{0}</link><pubDate>{1}</pubDate></item>'

async def test_scan_records_the_days_a_feed_lists_and_reads_it_in_full_first(monkeypatch):
    xml = RSS.format(''.join(ITEM.format(d, format_datetime(datetime.fromisoformat(d + 'T12:00:00+00:00'))) for d in DWARKESH))
    seen = []
    def handler(request):
        seen.append(request.headers.get('if-none-match'))
        return httpx.Response(304) if request.headers.get('if-none-match') else httpx.Response(200, text=xml, headers={'etag': '"d1"'})
    real = httpx.AsyncClient
    monkeypatch.setattr(sources.httpx, 'AsyncClient', lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    url = 'https://www.dwarkeshpatel.com/feed'
    with Session.begin() as s:
        s.get(Source, 'rss_feeds').config_json = {'feeds': [{'url': url, 'name': 'Dwarkesh', 'tier': 'T2'}]}
        # A validator saved before days were recorded: the feed must be read in full once.
        s.add(FeedState(source_id='rss_feeds', url=url, etag='"d1"', response_url=url, checked_at='2026-10-18T00:00:00+00:00'))
    task_id, _ = create_scan(['rss_feeds'])
    await execute_scan(task_id)
    with Session() as s:
        state = s.get(FeedState, ('rss_feeds', url))
        recorded = [d for d in DWARKESH if d >= (cadence.today() - timedelta(days=90)).isoformat()]
        assert seen == [None] and state.output_days == recorded and state.last_entry_day == '2026-10-01'
    with Session.begin() as s:
        s.get(Source, 'rss_feeds').last_attempt_at = None
    task_id, _ = create_scan(['rss_feeds'])
    await execute_scan(task_id)
    with Session() as s:
        assert seen == [None, '"d1"'] and s.get(FeedState, ('rss_feeds', url)).output_days == recorded  # a 304 keeps the days

def test_sources_api_reports_each_feeds_rhythm(client):
    with Session.begin() as s:
        s.get(Source, 'rss_feeds').config_json = {'feeds': [{'url': 'https://www.dwarkeshpatel.com/feed', 'name': 'Dwarkesh', 'tier': 'T2'},
                                                            {'url': 'https://www.qbitai.com/feed', 'name': '量子位', 'tier': 'T2'}]}
        s.add(FeedState(source_id='rss_feeds', url='https://www.qbitai.com/feed', output_days=QBITAI, last_entry_day='2026-10-17', checked_at='2026-10-19T00:00:00+00:00'))
    rss = next(s for s in client.get('/api/sources').json() if s['id'] == 'rss_feeds')
    first, second = rss['feed_health']
    assert first['name'] == 'Dwarkesh' and first['status'] == 'unknown' and first['reason'] == 'not_read'
    assert second['name'] == '量子位' and second['reason'] == 'too_few_days' and second['last_entry_day'] == '2026-10-17'
    youtube = next(s for s in client.get('/api/sources').json() if s['id'] == 'youtube_channels')
    assert [f['name'] for f in youtube['feed_health']] == ['Two Minute Papers', 'AI Explained', 'Yannic Kilcher', 'Andrej Karpathy']
    assert 'feed_health' not in next(s for s in client.get('/api/sources').json() if s['id'] == 'hn_top')
