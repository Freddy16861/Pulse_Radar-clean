"""Feed reading around the edges: conditional requests (ETag / Last-Modified)."""
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from pathlib import Path
from types import SimpleNamespace
import httpx
from sqlalchemy import select
from app import sources
from app.db import Session
from app.models import FeedState, FetchRun, Source, Task
from app.sources import fetch
from app.tasks import create_scan, execute_scan

FIXTURES = Path(__file__).parent / 'fixtures'
REAL_CLIENT = httpx.AsyncClient
# Validators as the real feeds sent them (2026-10-19): DeepMind a strong ETag, Hugging Face a weak one.
DEEPMIND_ETAG = '"FkT1fg"'
HF_ETAG = 'W/"3f6f6-Ef/AItza4NWqyHSy8jzb0/DQhEU"'

def recent_rss():
    """The real DeepMind feed sample, re-dated into the last two days so the 7-day window keeps it."""
    xml = (FIXTURES / 'rss.xml').read_text(encoding='utf-8')
    now = datetime.now(timezone.utc)
    xml = xml.replace('Thu, 15 Oct 2026 16:08:03 +0000', format_datetime(now - timedelta(hours=3)))
    return xml.replace('Wed, 14 Oct 2026 02:00:14 +0000', format_datetime(now - timedelta(hours=30)))

def mock(monkeypatch, handler):
    monkeypatch.setattr(sources.httpx, 'AsyncClient', lambda **kw: REAL_CLIENT(transport=httpx.MockTransport(handler), **kw))

def rss_source(*urls):
    return SimpleNamespace(id='rss_feeds', board='feeds', platform='rss', url='', tier='T2', config_json={'feeds': [{'url': u, 'name': ''} for u in urls]})

def server(etag, seen):
    """A feed server that honours If-None-Match like deepmind.google did when tested."""
    rss = recent_rss()
    def handler(request):
        seen.append(request.headers.get('if-none-match'))
        if request.headers.get('if-none-match') == etag:
            return httpx.Response(304, headers={'etag': etag})
        return httpx.Response(200, text=rss, headers={'etag': etag, 'content-type': 'application/rss+xml'})
    return handler

async def test_304_at_the_same_url_is_success_with_nothing_new(monkeypatch):
    seen = []
    mock(monkeypatch, server(DEEPMIND_ETAG, seen))
    source = rss_source('https://deepmind.google/blog/rss.xml')
    first = await fetch(source, 30, 168)
    validator = first.validators['https://deepmind.google/blog/rss.xml']
    assert first.status == 'success' and len(first.items) == 2 and validator['etag'] == DEEPMIND_ETAG
    assert validator['response_url'] == 'https://deepmind.google/blog/rss.xml' and validator['changed']
    second = await fetch(source, 30, 168, validators={'https://deepmind.google/blog/rss.xml': validator})
    assert seen == [None, DEEPMIND_ETAG]
    # Not a failure, and not a board that parsed to nothing (source_layout_changed).
    assert second.status == 'success' and second.error_code is None and second.items == [] and second.unchanged == 1
    assert second.validators['https://deepmind.google/blog/rss.xml']['etag'] == DEEPMIND_ETAG

async def test_last_modified_is_sent_back_and_validators_need_the_same_settings(monkeypatch):
    stamp = 'Mon, 19 Oct 2026 01:00:00 GMT'
    seen = []
    def handler(request):
        seen.append(dict(request.headers))
        if request.headers.get('if-modified-since') == stamp:
            return httpx.Response(304)
        return httpx.Response(200, text=recent_rss(), headers={'last-modified': stamp})
    mock(monkeypatch, handler)
    url = 'https://feed.example/rss'
    first = await fetch(rss_source(url), 30, 168)
    assert first.validators[url]['last_modified'] == stamp and first.validators[url]['etag'] is None
    second = await fetch(rss_source(url), 30, 168, validators=first.validators)
    assert second.unchanged == 1 and 'if-none-match' not in seen[1]
    # Validators saved under other parsing settings (a web list's selectors) are not sent.
    async with REAL_CLIENT(transport=httpx.MockTransport(handler)) as client:
        response, validator = await sources.conditional_get(client, url, {**first.validators[url], 'config_hash': 'old'}, 'new')
    assert response is not None and 'if-modified-since' not in seen[-1] and validator['config_hash'] == 'new'

async def test_304_after_a_redirect_elsewhere_reads_the_feed_again(monkeypatch):
    seen = []
    rss = recent_rss()
    def handler(request):
        seen.append((request.url.host, request.headers.get('if-none-match')))
        if request.url.host == 'huggingface.co':
            return httpx.Response(301, headers={'location': 'https://moved.example/feed.xml'})
        if request.headers.get('if-none-match'):
            return httpx.Response(304, headers={'etag': HF_ETAG})
        return httpx.Response(200, text=rss, headers={'etag': HF_ETAG})
    mock(monkeypatch, handler)
    url = 'https://huggingface.co/blog/feed.xml'
    previous = {'etag': HF_ETAG, 'last_modified': None, 'response_url': url, 'config_hash': ''}
    batch = await fetch(rss_source(url), 30, 168, validators={url: previous})
    # The 304 came from another document: read in full, without validators, and remember the new final URL.
    assert seen == [('huggingface.co', HF_ETAG), ('moved.example', HF_ETAG), ('huggingface.co', None), ('moved.example', None)]
    assert batch.unchanged == 0 and len(batch.items) == 2 and batch.validators[url]['response_url'] == 'https://moved.example/feed.xml'

async def test_unchanged_and_failed_feeds_mix_into_partial(monkeypatch):
    def handler(request):
        if request.url.host == 'ok.example':
            return httpx.Response(304, headers={'etag': DEEPMIND_ETAG})
        return httpx.Response(500)
    mock(monkeypatch, handler)
    validators = {'https://ok.example/rss': {'etag': DEEPMIND_ETAG, 'response_url': 'https://ok.example/rss'}}
    batch = await fetch(rss_source('https://ok.example/rss', 'https://down.example/rss'), 30, 168, validators=validators)
    assert batch.status == 'partial' and batch.warning == 'some_feeds_failed' and batch.unchanged == 1
    assert list(batch.validators) == ['https://ok.example/rss']  # a failed feed keeps its old validator untouched
    # A 304 without any validator sent is not "unchanged": it is an odd answer, treated as unavailable.
    mock(monkeypatch, lambda request: httpx.Response(304))
    assert (await fetch(rss_source('https://ok.example/rss'), 30, 168)).error_code == 'source_unavailable'

async def test_scan_saves_validators_with_the_ingest_and_304_keeps_the_source_healthy(monkeypatch):
    seen = []
    mock(monkeypatch, server(DEEPMIND_ETAG, seen))
    with Session.begin() as s:
        s.get(Source, 'rss_feeds').config_json = {'feeds': [{'url': 'https://deepmind.google/blog/rss.xml', 'name': 'Google DeepMind', 'tier': 'T1'}]}
    task_id, _ = create_scan(['rss_feeds'])
    await execute_scan(task_id)
    with Session() as s:
        state = s.get(FeedState, ('rss_feeds', 'https://deepmind.google/blog/rss.xml'))
        assert state.etag == DEEPMIND_ETAG and state.changed_at == state.checked_at
        first_changed = state.changed_at
    with Session.begin() as s:
        s.get(Source, 'rss_feeds').last_attempt_at = None  # skip the scan interval
    task_id, _ = create_scan(['rss_feeds'])
    await execute_scan(task_id)
    assert seen == [None, DEEPMIND_ETAG]
    with Session() as s:
        run = s.scalar(select(FetchRun).where(FetchRun.task_id == task_id))
        source = s.get(Source, 'rss_feeds')
        state = s.get(FeedState, ('rss_feeds', 'https://deepmind.google/blog/rss.xml'))
        assert s.get(Task, task_id).status == 'succeeded' and run.status == 'success' and run.count == 0
        assert source.last_error is None and source.consecutive_failures == 0
        assert state.checked_at > first_changed and state.changed_at == first_changed
