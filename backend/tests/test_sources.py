from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
import json
import httpx
import pytest
from app import social, sources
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
    assert saved.json()['config_json']['feeds'] == [{'url': 'https://example.com/feed', 'name': 'Ex', 'tier': 'T2'}]
    # Official hosts default to T1; an explicit tier wins.
    saved = client.patch('/api/sources/rss_feeds', json={'feeds': [{'url': 'https://openai.com/news/rss.xml'}, {'url': 'https://www.qbitai.com/feed', 'tier': 'T1_5'}]})
    assert [f['tier'] for f in saved.json()['config_json']['feeds']] == ['T1', 'T1_5']
    assert client.patch('/api/sources/hn_top', json={'tier': 'T1'}).json()['tier'] == 'T1'
    assert client.patch('/api/sources/hn_top', json={'tier': 'T3'}).status_code == 422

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

def test_reddit_feed_keeps_hot_order_and_links_out():
    posts = parse_feed('reddit', (FIXTURES / 'reddit.xml').read_text(encoding='utf-8'))
    assert [p.external_id for p in posts] == ['t3_1x95491', 't3_1x8s73i', 't3_1x9anjp']  # feed order, not date order
    linked, self_post, image = posts
    # Link posts point at the linked article so they merge with the same URL from other platforms.
    assert linked.url == 'https://huggingface.co/unsloth/DeepSeek-V4.1-Flash-1017-GGUF' and linked.summary.startswith('no document')
    assert linked.byline == 'r/LocalLLaMA · u/MundanePercentage674' and linked.metrics == {}
    assert self_post.url.startswith('https://www.reddit.com/r/LocalLLaMA/comments/') and self_post.summary and '<' not in self_post.summary
    assert image.url.startswith('https://www.reddit.com/r/mildlyinteresting/comments/') and image.summary is None  # not the i.redd.it file

async def test_reddit_interleaves_subreddits_and_dedupes(monkeypatch):
    from datetime import datetime, timezone
    now_ts = int(datetime.now(timezone.utc).timestamp())
    def listing(posts):
        return json.dumps({'kind': 'Listing', 'data': {'children': [{'kind': 't3', 'data': p} for p in posts]}})
    pop = listing([
        {'name': 't3_1x95491', 'title': 'DeepSeek-V4.1-Flash released', 'permalink': '/r/LocalLLaMA/comments/1x95491/x/',
         'url_overridden_by_dest': 'https://huggingface.co/unsloth/DeepSeek-V4.1-Flash-1017-GGUF', 'is_self': False,
         'subreddit_name_prefixed': 'r/LocalLLaMA', 'author': 'MundanePercentage674', 'score': 420, 'num_comments': 38, 'created_utc': now_ts - 600},
        {'name': 't3_1x8s73i', 'title': 'Self post', 'permalink': '/r/LocalLLaMA/comments/1x8s73i/self/',
         'url': 'https://www.reddit.com/r/LocalLLaMA/comments/1x8s73i/self/', 'is_self': True, 'selftext': 'Body paragraph here.',
         'subreddit_name_prefixed': 'r/LocalLLaMA', 'author': 'alice', 'score': 15, 'num_comments': 4, 'created_utc': now_ts - 1200},
        {'name': 't3_1x9anjp', 'title': 'Image post', 'permalink': '/r/mildlyinteresting/comments/1x9anjp/img/',
         'url_overridden_by_dest': 'https://i.redd.it/example.jpg', 'is_self': False,
         'subreddit_name_prefixed': 'r/mildlyinteresting', 'author': 'bob', 'score': 90, 'num_comments': 7, 'created_utc': now_ts - 1800},
    ])
    other = listing([
        {'name': 't3_other1', 'title': 'Other 1', 'permalink': '/r/singularity/comments/other1/o1/',
         'url': 'https://www.reddit.com/r/singularity/comments/other1/o1/', 'is_self': True,
         'subreddit_name_prefixed': 'r/singularity', 'author': 'carol', 'score': 55, 'num_comments': 9, 'created_utc': now_ts - 900},
        {'name': 't3_1x8s73i', 'title': 'Self post', 'permalink': '/r/LocalLLaMA/comments/1x8s73i/self/',
         'url': 'https://www.reddit.com/r/LocalLLaMA/comments/1x8s73i/self/', 'is_self': True,
         'subreddit_name_prefixed': 'r/LocalLLaMA', 'author': 'alice', 'score': 15, 'num_comments': 4, 'created_utc': now_ts - 1200},
    ])
    seen = []
    async def fake_capture(paths):
        seen.append(paths)
        return [(200, pop if 'popular' in p else other) for p in paths]
    monkeypatch.setattr(social, 'capture_reddit', fake_capture)
    source = SimpleNamespace(id='reddit_hot', board='hot', platform='reddit', url='', config_json={'subreddits': [{'name': 'LocalLLaMA'}, {'name': 'Popular'}, {'name': 'singularity'}]})
    batch = await fetch(source, 30, 48)
    assert seen == [['/r/popular.json?limit=50&raw_json=1', '/r/LocalLLaMA+singularity/.json?limit=50&raw_json=1']]
    assert [i.external_id for i in batch.items] == ['t3_1x95491', 't3_other1', 't3_1x8s73i', 't3_1x9anjp']
    assert [i.rank for i in batch.items] == [1, 2, 3, 4] and batch.status == 'success'
    assert batch.items[0].url == 'https://huggingface.co/unsloth/DeepSeek-V4.1-Flash-1017-GGUF'
    assert batch.items[0].metrics == {'points': 420, 'comments': 38}
    assert batch.items[3].url == 'https://www.reddit.com/r/mildlyinteresting/comments/1x9anjp/img/'
    async def rate_limited(paths):
        return [(429, '') for _ in paths]
    monkeypatch.setattr(social, 'capture_reddit', rate_limited)
    assert (await fetch(source, 30, 48)).error_code == 'rate_limited'
    async def unauth(paths):
        return [(403, '') for _ in paths]
    monkeypatch.setattr(social, 'capture_reddit', unauth)
    assert (await fetch(source, 30, 48)).error_code == 'auth_required'

def test_reddit_and_x_are_seeded_and_subreddits_validated(client):
    with Session() as s:
        assert len(s.get(Source, 'reddit_hot').config_json['subreddits']) == 6 and s.get(Source, 'x_trends').platform == 'x'
        assert {'x_explore', 'instagram_explore', 'facebook_reels', 'tiktok_explore', 'tiktok_foryou'} <= {src.id for src in s.query(Source)}
    saved = client.patch('/api/sources/reddit_hot', json={'subreddits': [{'name': 'LocalLLaMA'}]})
    assert saved.status_code == 200 and saved.json()['config_json']['subreddits'] == [{'name': 'LocalLLaMA'}]
    assert client.patch('/api/sources/reddit_hot', json={'subreddits': [{'name': '../etc'}]}).status_code == 422
    assert client.patch('/api/sources/reddit_hot', json={'subreddits': [{'name': f's{i}x'} for i in range(25)]}).status_code == 422
    assert client.patch('/api/sources/rss_feeds', json={'subreddits': []}).status_code == 400

async def test_enrich_skips_reddit_hosted_posts(monkeypatch):
    from app.sources import Item, enrich
    requested = []
    def handler(request):
        requested.append(str(request.url))
        return httpx.Response(200, text='Markdown Content:\n\n' + 'An article paragraph long enough to count as a real summary of the page content. ' * 2)
    mock_transport(monkeypatch, handler)
    items = [Item('t3_a', 'https://www.reddit.com/r/x/comments/a/', 'A', 1, {}), Item('t3_b', 'https://example.com/post', 'B', 2, {})]
    assert await enrich('reddit', items) == 1
    assert requested == ['https://r.jina.ai/https://example.com/post'] and items[0].summary is None

ARTICLE = '<html><head><meta name="description" content="Meta only."></head><body><nav><p>Home · About · A navigation line that is long enough to look like prose text</p></nav><article><p>The lab released a new open model that runs on a laptop and matches last year\'s frontier systems.</p></article></body></html>'

async def test_enrich_reads_pages_directly_when_jina_is_limited(monkeypatch):
    from app.sources import Item, enrich
    seen = []
    def handler(request):
        seen.append(request.url.host)
        if request.url.host == 'r.jina.ai':
            return httpx.Response(429)
        return httpx.Response(200, text=ARTICLE, headers={'content-type': 'text/html; charset=utf-8'})
    mock_transport(monkeypatch, handler)
    items = [Item(f'p{i}', f'https://blog.example/p{i}', 'Post', i, {}) for i in range(5)]
    assert await enrich('hackernews', items) == 5
    assert items[0].summary.startswith('The lab released') and 'navigation' not in items[0].summary
    assert seen.count('r.jina.ai') <= 3  # the breaker trips on the first rate limit; only in-flight reads still hit Jina

async def test_enrich_direct_reader_never_calls_jina_and_off_reads_nothing(monkeypatch):
    from app.sources import Item, enrich
    seen = []
    def handler(request):
        seen.append(request.url.host)
        return httpx.Response(200, text='<html><head><meta property="og:description" content="Only a description."></head><body></body></html>', headers={'content-type': 'text/html'})
    mock_transport(monkeypatch, handler)
    items = [Item('p', 'https://blog.example/p', 'Post', 1, {})]
    assert await enrich('rss', items, reader='direct') == 1 and items[0].summary == 'Only a description.' and seen == ['blog.example']
    assert await enrich('rss', [Item('q', 'https://blog.example/q', 'Post', 1, {})], reader='off') == 0 and seen == ['blog.example']


async def test_github_trending_html_direct_fetch(monkeypatch):
    html_body = '''
    <html><body>
      <article class="Box-row">
        <h2><a href="/openai/codex"> openai / codex </a></h2>
        <p>Lightweight coding agent that runs in your terminal.</p>
        <span itemprop="programmingLanguage">Rust</span>
        <a href="/openai/codex/stargazers">12,345</a>
        <a href="/openai/codex/forks">1,200</a>
        <span class="d-inline-block float-sm-right">456 stars today</span>
      </article>
    </body></html>
    '''
    seen = []
    def handler(request):
        seen.append(str(request.url))
        return httpx.Response(200, text=html_body)
    mock_transport(monkeypatch, handler)
    batch = await fetch(SimpleNamespace(id='github_trending', board='daily', platform='github', url='https://github.com/trending?since=daily', config_json={}))
    assert batch.status == 'success' and batch.parser_version == 'html-v1'
    assert seen == ['https://github.com/trending?since=daily']
    assert len(batch.items) == 1
    repo = batch.items[0]
    assert repo.external_id == 'openai/codex' and repo.byline == 'Rust'
    assert repo.metrics == {'stars': 12345, 'forks': 1200, 'stars_today': 456}
    assert repo.summary.startswith('Lightweight coding agent')

def test_hf_daily_papers_rank_by_upvotes():
    from app.sources import parse_json
    rows = [{'title': 'Low', 'numComments': 0, 'paper': {'id': '2612.00001', 'title': 'Low', 'upvotes': 3, 'summary': 'a', 'submittedOnDailyAt': '2026-12-04T00:00:00.000Z'}},
            {'title': 'High', 'numComments': 4, 'paper': {'id': '2612.00002', 'title': 'High', 'upvotes': 77, 'summary': 'b', 'submittedOnDailyAt': '2026-12-05T00:00:00.000Z'}}]
    items = parse_json('hf_papers', rows)
    assert [i.title for i in items] == ['High', 'Low'] and items[0].url == 'https://huggingface.co/papers/2612.00002'
    assert items[0].metrics == {'upvotes': 77, 'comments': 4} and items[0].published_at.startswith('2026-12-05')

async def test_source_max_items_overrides_the_default_cap(monkeypatch):
    from types import SimpleNamespace
    from app import sources
    rows = [{'title': f'P{i}', 'numComments': 0, 'paper': {'id': f'2612.{i:05}', 'title': f'P{i}', 'upvotes': i}} for i in range(30)]
    class Response:
        status_code = 200
        content = b'x'
        def json(self):
            return rows
    async def fake_get(client, url, headers=None):
        return Response()
    monkeypatch.setattr(sources, 'get', fake_get)
    src = SimpleNamespace(id='hf_papers', board='papers', platform='huggingface', url='https://huggingface.co/api/daily_papers', config_json={})
    assert len((await sources.fetch(src, 10)).items) == 10
    src.config_json = {'max_items': 25}
    assert len((await sources.fetch(src, 10)).items) == 25
