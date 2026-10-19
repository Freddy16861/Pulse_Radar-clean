"""网页列表 (web_list): the seeded Anthropic News settings against a sample trimmed from the real page."""
from pathlib import Path
from types import SimpleNamespace
import httpx
from app import sources
from app.sources import fetch

FIXTURES = Path(__file__).parent / 'fixtures'
REAL_CLIENT = httpx.AsyncClient
ANTHROPIC = {'url': 'https://www.anthropic.com/news', 'name': 'Anthropic News', 'tier': 'T1',
             'itemSelector': 'a[class*="PublicationList"][class*="listItem"]', 'titleSelector': '[class*="__title"]',
             'publishedAtSelector': 'time', 'allowUrlPrefixes': ['https://www.anthropic.com/news/']}

def anthropic_html():
    return (FIXTURES / 'anthropic_news.html').read_text(encoding='utf-8')

def mock(monkeypatch, handler):
    monkeypatch.setattr(sources.httpx, 'AsyncClient', lambda **kw: REAL_CLIENT(transport=httpx.MockTransport(handler), **kw))

def public_dns(monkeypatch):
    async def resolve(host, port):
        return ['93.184.215.14']
    monkeypatch.setattr(sources, 'resolve', resolve)

def web_source(*entries):
    return SimpleNamespace(id='web_lists', board='lists', platform='web', url='', tier='T2', config_json={'lists': list(entries)})

def test_web_list_reads_titles_links_and_dates_from_the_real_page():
    items = sources.parse_web_list(anthropic_html(), 'https://www.anthropic.com/news', ANTHROPIC)
    assert len(items) == 10
    first = items[0]
    assert first.title == 'Investing in the public benefit' and first.url == 'https://www.anthropic.com/news/public-benefit-fund'
    assert first.published_at == '2026-10-18T00:00:00+00:00' and first.byline == 'Anthropic News' and first.external_id == first.url
    assert all(i.published_at for i in items) and len({i.url for i in items}) == 10
    # The title selector keeps the date and category ("Oct 14, 2026 Policy") out of the title.
    assert not any(i.title[:3] in ('Oct', 'Sep') for i in items)

def test_web_list_selector_rules():
    page = anthropic_html()
    # Selecting the list container instead of each entry gives one entry (AIHOT's own warning).
    assert len(sources.parse_web_list(page, 'https://www.anthropic.com/news', {**ANTHROPIC, 'itemSelector': 'ul'})) == 1
    # Every link on the page: the list page itself is skipped, the featured card and its list entry merge.
    loose = sources.parse_web_list(page, 'https://www.anthropic.com/news', {'itemSelector': 'a[href]', 'allowUrlPrefixes': ['https://www.anthropic.com/news/']})
    urls = [i.url for i in loose]
    assert 'https://www.anthropic.com/news' not in urls and len(urls) == len(set(urls)) == 11
    assert 'https://www.anthropic.com/news/announcing-our-updated-responsible-scaling-policy' in urls
    denied = sources.parse_web_list(page, 'https://www.anthropic.com/news', {**ANTHROPIC, 'denyUrlPrefixes': ['http://www.anthropic.com/news/2026-']})
    assert len(denied) == 8  # deny rules ignore the scheme, as allow rules do
    assert sources.parse_web_list(page, 'https://www.anthropic.com/news', {**ANTHROPIC, 'allowUrlPrefixes': ['https://claude.com/']}) == []

def test_list_dates_accept_real_formats_only():
    assert sources.list_date('Oct 14, 2026') == '2026-10-14T00:00:00+00:00'
    assert sources.list_date('2026年10月1日') == '2026-10-01T00:00:00+00:00'
    assert sources.list_date('2026-10-01T09:00:00') == '2026-10-01T01:00:00+00:00'  # no zone: +08:00 by default
    assert sources.list_date('2026-10-01T09:00:00', '+00:00') == '2026-10-01T09:00:00+00:00'
    assert sources.list_date('2026-10-01T09:00:00+08:00') == '2026-10-01T01:00:00+00:00'
    for text in ('v1.2.3', 'October 2026', 'Feb 30, 2026', '3 days ago', ''):
        assert sources.list_date(text) is None, text

async def test_web_list_scan_keeps_recent_dated_entries_and_settings_changes_drop_validators(monkeypatch):
    seen = []
    def handler(request):
        seen.append(request.headers.get('if-none-match'))
        return httpx.Response(304) if request.headers.get('if-none-match') else httpx.Response(200, text=anthropic_html(), headers={'etag': '"v1"'})
    mock(monkeypatch, handler)
    batch = await fetch(web_source(ANTHROPIC), 30, 24 * 365 * 10)
    assert batch.status == 'success' and len(batch.items) == 10 and batch.items[0].tier == 'T1' and [i.rank for i in batch.items][:2] == [1, 2]
    assert batch.items[0].published_at >= batch.items[-1].published_at
    url = 'https://www.anthropic.com/news'
    again = await fetch(web_source(ANTHROPIC), 30, 24 * 365 * 10, validators=batch.validators)
    assert again.unchanged == 1 and again.status == 'success'
    # New selectors parse the same bytes differently: the old ETag is not sent.
    changed = await fetch(web_source({**ANTHROPIC, 'titleSelector': 'span'}), 30, 24 * 365 * 10, validators=batch.validators)
    assert seen == [None, '"v1"', None] and changed.unchanged == 0 and changed.validators[url]['config_hash'] != batch.validators[url]['config_hash']
    # Only the last seven days are news, as for feeds; a page with entries but none recent is a quiet success.
    quiet = await fetch(web_source(ANTHROPIC), 30, 0)
    assert quiet.status == 'success' and quiet.items == [] and quiet.raw_count == 10
    # A page where the selectors find nothing is a layout change, not an empty board.
    mock(monkeypatch, lambda request: httpx.Response(200, text='<html><body><p>redesigned</p></body></html>'))
    assert (await fetch(web_source(ANTHROPIC), 30, 168)).error_code == 'source_layout_changed'

def test_web_lists_are_seeded_and_validated(client, monkeypatch):
    seeded = next(s for s in client.get('/api/sources').json() if s['id'] == 'web_lists')
    assert seeded['platform'] == 'web' and seeded['config_json']['lists'][0]['url'] == 'https://www.anthropic.com/news'
    entry = {**ANTHROPIC, 'name': 'Anthropic', 'linkSelector': '', 'denyUrlPrefixes': ['  ']}
    saved = client.patch('/api/sources/web_lists', json={'lists': [entry]}).json()['config_json']['lists'][0]
    assert 'linkSelector' not in saved and 'denyUrlPrefixes' not in saved and saved['tier'] == 'T1' and saved['name'] == 'Anthropic'
    untiered = client.patch('/api/sources/web_lists', json={'lists': [{**entry, 'tier': None, 'url': 'https://example.com/blog'}]}).json()
    assert untiered['config_json']['lists'][0]['tier'] == 'T2'
    bad = [({**entry, 'itemSelector': 'a[class*='}, 400), ({**entry, 'url': 'https://192.168.1.1/news'}, 400),
           ({**entry, 'itemSelectr': 'a'}, 422), ({**entry, 'url': 'http://example.com/'}, 422), ({**entry, 'itemSelector': ''}, 422)]
    for body, status in bad:
        assert client.patch('/api/sources/web_lists', json={'lists': [body]}).status_code == status, body
    assert client.patch('/api/sources/rss_feeds', json={'lists': [entry]}).json()['error_code'] == 'lists_not_supported'
    public_dns(monkeypatch)
    mock(monkeypatch, lambda request: httpx.Response(200, text=anthropic_html()))
    data = client.post('/api/sources/preview', json={'kind': 'web_list', 'list': ANTHROPIC}).json()
    assert data['total'] == 10 and data['items'][0]['title'] == 'Investing in the public benefit' and 'Anthropic' in data['title']
