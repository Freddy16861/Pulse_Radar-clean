from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
import json
import httpx
import pytest
from app import sources
from app.db import Session
from app.models import Source
from app.sources import parse_json, parse_feed, fetch

FIXTURES = Path(__file__).parent / 'fixtures'

def load(name):
    return json.loads((FIXTURES / name).read_text(encoding='utf-8'))

def test_json_boards_keep_real_metrics_and_times():
    bili = parse_json('bilibili_popular', load('bilibili.json'))
    assert len(bili) == 2 and bili[0].url.startswith('https://www.bilibili.com/video/BV') and bili[0].metrics['view'] > 0
    assert bili[0].published_at.endswith('+00:00') and [i.rank for i in bili] == [1, 2]
    v2ex = parse_json('v2ex_hot', load('v2ex.json'))
    assert len(v2ex) == 2 and v2ex[0].url.startswith('https://www.v2ex.com/t/') and 'replies' in v2ex[0].metrics
    zhihu = parse_json('zhihu_hot', load('zhihu.json'))
    assert len(zhihu) == 2 and zhihu[0].url.startswith('https://www.zhihu.com/question/') and zhihu[0].metrics['heat'] == 8_950_000
    with pytest.raises(sources.UpstreamError, match='rate_limited'):
        parse_json('bilibili_popular', {'code': -352, 'message': '-352'})
    with pytest.raises(KeyError):
        parse_json('v2ex_hot', [{'title': 'no id'}])

def test_feeds_parse_atom_and_rss_newest_first():
    videos = parse_feed('youtube', (FIXTURES / 'youtube.xml').read_text(encoding='utf-8'))
    assert len(videos) == 2 and all(len(v.external_id) == 11 for v in videos)
    assert videos[0].url.startswith('https://www.youtube.com/watch?v=') and videos[0].published_at >= videos[1].published_at
    posts = parse_feed('rss', (FIXTURES / 'rss.xml').read_text(encoding='utf-8'))
    assert len(posts) == 2 and posts[0].published_at == '2026-10-15T16:08:03+00:00' and posts[0].url.startswith('https://deepmind.google/')

REAL_CLIENT = httpx.AsyncClient

def mock_transport(monkeypatch, handler):
    monkeypatch.setattr(sources.httpx, 'AsyncClient', lambda **kw: REAL_CLIENT(transport=httpx.MockTransport(handler), **kw))

def feed_source(platform='rss', feeds=2):
    config = {'feeds': [{'url': f'https://feed{i}.example/rss', 'name': str(i)} for i in range(feeds)]}
    return SimpleNamespace(id='rss_feeds', board='feeds', platform=platform, url='', config_json=config)

async def test_one_broken_feed_is_partial_not_failure(monkeypatch):
    rss = (FIXTURES / 'rss.xml').read_text(encoding='utf-8')
    mock_transport(monkeypatch, lambda request: httpx.Response(200, text=rss) if request.url.host == 'feed0.example' else httpx.Response(500))
    batch = await fetch(feed_source(), 30, 24 * 365 * 10)
    assert batch.status == 'partial' and batch.error_code is None and batch.warning == 'some_feeds_failed' and len(batch.items) == 2
    mock_transport(monkeypatch, lambda request: httpx.Response(500))
    batch = await fetch(feed_source(), 30, 48)
    assert batch.status == 'failed' and batch.error_code == 'source_unavailable' and batch.items == []

async def test_quiet_feed_is_success_but_garbage_is_not(monkeypatch):
    rss = (FIXTURES / 'rss.xml').read_text(encoding='utf-8')
    mock_transport(monkeypatch, lambda request: httpx.Response(200, text=rss))
    # Nothing new in the window is a valid empty result, unlike a board that parsed to nothing.
    batch = await fetch(feed_source(feeds=1), 30, 0)
    assert batch.status == 'success' and batch.items == [] and batch.raw_count == 2
    mock_transport(monkeypatch, lambda request: httpx.Response(200, text='<html>blocked</html>'))
    batch = await fetch(feed_source(feeds=1), 30, 48)
    assert batch.error_code == 'source_layout_changed'

async def test_bilibili_risk_control_is_retryable_rate_limit(monkeypatch):
    mock_transport(monkeypatch, lambda request: httpx.Response(200, json={'code': -352, 'message': '-352'}))
    source = SimpleNamespace(id='bilibili_popular', board='popular', platform='bilibili', url='https://api.bilibili.com/x/web-interface/popular', config_json={})
    assert (await fetch(source)).error_code == 'rate_limited'

def test_new_sources_are_seeded_with_feed_config():
    with Session() as s:
        assert {'bilibili_popular', 'v2ex_hot', 'zhihu_hot', 'youtube_channels', 'rss_feeds'} <= {src.id for src in s.query(Source)}
        assert len(s.get(Source, 'youtube_channels').config_json['channels']) == 4
        assert s.get(Source, 'hn_top').config_json == {}

def test_feed_config_is_validated(client):
    good = client.patch('/api/sources/youtube_channels', json={'channels': [{'id': 'UCbfYPyITQ-7l4upoX8nvctg', 'name': 'Two Minute Papers'}]})
    assert good.status_code == 200 and good.json()['config_json']['channels'][0]['name'] == 'Two Minute Papers'
    assert client.patch('/api/sources/youtube_channels', json={'channels': [{'id': 'not-a-channel'}]}).status_code == 422
    assert client.patch('/api/sources/hn_top', json={'channels': []}).status_code == 400
    for url in ('https://localhost/rss', 'https://127.0.0.1/rss', 'https://intranet/rss', 'http://example.com/rss'):
        assert client.patch('/api/sources/rss_feeds', json={'feeds': [{'url': url}]}).status_code in (400, 422), url
    saved = client.patch('/api/sources/rss_feeds', json={'feeds': [{'url': 'https://example.com/feed?utm_source=x', 'name': 'Ex'}]})
    assert saved.json()['config_json']['feeds'] == [{'url': 'https://example.com/feed', 'name': 'Ex'}]

def test_boards_capture_descriptions_and_real_counts():
    from app.sources import parse_board
    repos = parse_board('github_trending', (FIXTURES / 'github.md').read_text(encoding='utf-8'))
    assert repos[0].summary.startswith('Official, Anthropic-managed directory') and repos[0].byline == 'Python'
    assert repos[0].metrics == {'stars': 42237, 'forks': 4500, 'stars_today': 1187}
    stories = parse_board('hn_top', (FIXTURES / 'hn.md').read_text(encoding='utf-8'))
    assert stories[0].metrics == {'points': 146, 'comments': 45} and stories[0].byline == 'sphinx-six-theta.vercel.app'
    assert stories[0].summary is None  # HN lists titles only; enrichment fills it
    models = parse_json('hf_trending', load('hf.json'))
    assert models[0].byline == 'image-text-to-text · 763B' and models[0].metrics['likes'] > 0 and models[0].published_at.startswith('2026-10-17')
    assert models[1].byline and 'B' not in models[1].byline.split(' · ')[-1][-1:]  # no size when safetensors is absent

def test_api_and_feed_summaries_are_plain_text():
    bili = parse_json('bilibili_popular', load('bilibili.json'))
    assert bili[0].byline and ' · ' in bili[0].byline
    zhihu = parse_json('zhihu_hot', load('zhihu.json'))
    assert zhihu[0].summary and '<' not in zhihu[0].summary
    posts = parse_feed('rss', (FIXTURES / 'rss.xml').read_text(encoding='utf-8'))
    assert posts[0].byline == 'Google DeepMind News' and posts[0].summary and '<' not in posts[0].summary
    videos = parse_feed('youtube', (FIXTURES / 'youtube.xml').read_text(encoding='utf-8'))
    assert videos[0].byline == 'Two Minute Papers' and videos[0].summary

def test_text_helpers():
    from app.sources import clean_text, article_excerpt, readme_excerpt
    assert clean_text('<p>Hello <b>world</b> [link](https://x.y) ![i](https://x.y/a.png)</p>') == 'Hello world link'
    assert clean_text('-') is None and clean_text('') is None
    long = '这是第一句话，内容很长。' * 60
    assert clean_text(long, 100).endswith('。') and len(clean_text(long, 100)) <= 100
    page = 'Title: X\nMarkdown Content:\n[Home](/) [About](/a)\n\n# Heading\n\n' + 'A real paragraph explaining what this project does and why it matters to people. ' * 2 + '\n\n![img](x.png)'
    assert article_excerpt(page).startswith('A real paragraph')
    assert article_excerpt('Markdown Content:\n[a](b) [c](d)\n\nshort') is None
    readme = '---\nlicense: mit\n---\n<div align="center"><img src="x"/></div>\n\n# Model\n\nThis model is a 7B instruction-tuned language model trained for long-context reasoning tasks.\n'
    assert readme_excerpt(readme).startswith('This model is a 7B')

async def test_enrich_fills_title_only_items_best_effort(monkeypatch):
    from app.sources import Item, enrich
    def handler(request):
        if request.url.host == 'huggingface.co' and 'good' in request.url.path:
            return httpx.Response(200, text='# Card\n\nA compact multilingual embedding model for retrieval across thirty languages and long documents.\n')
        return httpx.Response(404)
    mock_transport(monkeypatch, handler)
    items = [Item('org/good', 'https://huggingface.co/org/good', 'org/good', 1, {}), Item('org/missing', 'https://huggingface.co/org/missing', 'org/missing', 2, {})]
    assert await enrich('huggingface', items) == 1
    assert items[0].summary.startswith('A compact multilingual') and items[1].summary is None

def test_ingest_keeps_existing_summary_when_new_pass_has_none():
    from app.models import FetchRun, Signal, Task
    from app.sources import Batch, Item
    from app.tasks import ingest
    with Session.begin() as s:
        task = Task(task_type='scan'); s.add(task); s.flush()
        source = s.get(Source, 'hn_top')
        for summary in ('An article excerpt.', None):
            run = FetchRun(source_id='hn_top', task_id=task.id); s.add(run); s.flush()
            ingest(s, source, run, Batch('hn_top', 'top', datetime.now(timezone.utc).isoformat(), [Item('1', 'https://example.com/a', 'A', 1, {}, summary=summary, byline='example.com')], 'success', None, 1, 'test', 1))
        signal = s.query(Signal).one()
        assert signal.summary == 'An article excerpt.' and signal.byline == 'example.com'
