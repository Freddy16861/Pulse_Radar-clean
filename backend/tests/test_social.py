import json
from pathlib import Path
from types import SimpleNamespace
from app import social
from app.sources import fetch

FIXTURES = Path(__file__).parent / 'fixtures'

def text(name):
    return (FIXTURES / name).read_text(encoding='utf-8')

def source(source_id, platform, config=None):
    return SimpleNamespace(id=source_id, board='b', platform=platform, url='', config_json=config or {})

def test_x_explore_and_trends_parse_to_public_links():
    stories = social.parse_x_explore(json.loads(text('x_explore.json')))
    assert len(stories) == 4
    first = stories[0]
    assert first['title'].startswith('Claude Opus 5.5') and first['url'] == 'https://x.com/i/trending/2111352473734558151'
    assert first['external_id'] == 'story:2111352473734558151' and first['metrics'] == {'posts': 15000} and first['byline'] == 'X 探索 · News'
    topic = stories[-1]  # a plain trend: search link, category from domain_context
    assert topic['url'].startswith('https://x.com/search?q=') and topic['byline'].startswith('X 探索 · ') and 'posts' not in topic['metrics']
    trends = social.parse_x_trends(json.loads(text('x_trends.json')))
    assert [t['title'] for t in trends] == ['Browns', 'Steelers', 'Colts']
    assert trends[0]['url'] == 'https://x.com/search?q=Browns' and trends[0]['byline'] == 'X 热门 · United States'

def test_instagram_media_dedupes_and_keeps_real_counts():
    rows = social.parse_instagram(json.loads(text('instagram.json')))
    assert len(rows) == 2  # the repeated reel counts once
    post, reel = rows
    assert post['url'].startswith('https://www.instagram.com/p/') and reel['url'].startswith('https://www.instagram.com/reel/')
    assert post['metrics']['like_count'] > 0 and 'comment_count' in post['metrics'] and post['byline'].startswith('@')
    assert post['published_at'].endswith('+00:00') and post['title'] and '\n' not in post['title']

def test_facebook_reels_join_story_and_split_feedback():
    rows = social.parse_facebook(text('facebook.ndjson').split('\n'))
    assert len(rows) == 2
    reel = rows[0]
    assert reel['url'] == f"https://www.facebook.com/reel/{reel['external_id']}" and reel['byline'] and reel['byline'] == reel['byline'].strip()
    assert set(reel['metrics']) == {'comments', 'shares', 'reactions'} and all(v >= 0 for v in reel['metrics'].values())
    assert reel['published_at'].endswith('+00:00')

def test_tiktok_items_skip_ads():
    rows = social.parse_tiktok([text('tiktok.json')])
    assert len(rows) == 3 and all(r['external_id'] != '1' for r in rows)
    assert rows[0]['url'].startswith('https://www.tiktok.com/@') and '/video/' in rows[0]['url']
    assert set(rows[0]['metrics']) == {'playCount', 'diggCount', 'commentCount', 'shareCount'}

def test_short_counts():
    assert social.short_count('15K posts') == 15000 and social.short_count('1.2M') == 1_200_000 and social.short_count('281') == 281
    assert social.short_count('') is None and social.short_count(None) is None

async def test_browser_sources_go_through_fetch(monkeypatch):
    opened = []
    async def fake_capture(urls, markers, login_marker=None, scrolls=4, **kw):
        assert login_marker is None
        opened.append((urls, scrolls))
        return [text('tiktok.json')]
    monkeypatch.setattr(social, 'capture', fake_capture)
    batch = await fetch(source('tiktok_explore', 'tiktok'))
    assert batch.status == 'success' and [i.rank for i in batch.items] == [1, 2, 3] and batch.parser_version == 'headless-chrome-v1'
    # For You uses the same item format from the recommend API, scrolled further.
    assert len((await fetch(source('tiktok_foryou', 'tiktok'))).items) == 3
    assert opened == [(['https://www.tiktok.com/explore'], 4), (['https://www.tiktok.com/foryou'], 10)]
    async def busy(*a, **kw):
        raise social.SocialError('browser_busy')
    monkeypatch.setattr(social, 'capture', busy)
    batch = await fetch(source('instagram_explore', 'instagram'))
    assert batch.status == 'failed' and batch.error_code == 'browser_busy' and batch.items == []
    async def nothing(*a, **kw):
        return []
    monkeypatch.setattr(social, 'capture', nothing)
    assert (await fetch(source('facebook_reels', 'facebook'))).error_code == 'source_layout_changed'

async def test_x_maps_client_errors_and_needs_credentials(monkeypatch, tmp_path):
    from twitter_cli import client as tc
    from twitter_cli.exceptions import AuthenticationError
    monkeypatch.setenv('TWITTER_AUTH_TOKEN', 'test-token')
    monkeypatch.setenv('TWITTER_CT0', 'test-ct0')
    calls = []
    class FakeClient:
        def __init__(self, token, ct0, rate_limit_config=None):
            calls.append((token, ct0))
        def _api_get(self, url):
            assert 'trends/place.json?id=23424977' in url
            return json.loads(text('x_trends.json'))
        def _graphql_get(self, operation, variables, features):
            raise AuthenticationError('expired')
    monkeypatch.setattr(tc, 'TwitterClient', FakeClient)
    batch = await fetch(source('x_trends', 'x', {'woeid': 23424977}))
    assert batch.status == 'success' and len(batch.items) == 3 and calls == [('test-token', 'test-ct0')]
    assert (await fetch(source('x_explore', 'x'))).error_code == 'auth_required'
    monkeypatch.delenv('TWITTER_AUTH_TOKEN')
    monkeypatch.setenv('PULSERADAR_TWITTER_CONFIG', str(tmp_path / 'missing.yaml'))
    assert (await fetch(source('x_trends', 'x'))).error_code == 'auth_required'

async def test_instagram_accounts_keep_recent_profile_posts(monkeypatch):
    from datetime import datetime, timezone
    profile = text('instagram_profile.json')
    calls = []
    async def fake_capture(urls, markers, login_marker=None, scrolls=4, per_page=False, **kw):
        calls.append((urls, markers, per_page))
        return {urls[0]: [profile]}  # the second account returned nothing (typo or private)
    monkeypatch.setattr(social, 'capture', fake_capture)
    src = source('instagram_accounts', 'instagram', {'accounts': [{'name': 'openai'}, {'name': 'not.an.account'}]})
    # Window wide enough for every fixture post: newest first, deduped, warning for the empty account.
    batch = await fetch(src, 30, 24 * 365 * 10)
    assert calls[0] == (['https://www.instagram.com/openai/', 'https://www.instagram.com/not.an.account/'], ('PolarisProfilePosts',), True)
    assert batch.status == 'partial' and batch.warning == 'some_accounts_failed' and len(batch.items) == 4
    times = [i.published_at for i in batch.items]
    assert times == sorted(times, reverse=True) and {i.byline for i in batch.items} == {'@openai', '@chatgpt'}
    # Only posts inside the window are news; an account with nothing new is a valid empty result.
    newest = datetime.fromisoformat(times[0])
    hours = (datetime.now(timezone.utc) - newest).total_seconds() / 3600
    batch = await fetch(src, 30, int(hours) + 1)
    assert [i.published_at for i in batch.items] == times[:1]
    batch = await fetch(src, 30, 0)
    assert batch.items == [] and batch.raw_count == 4 and batch.error_code is None
    async def nothing(*a, **kw):
        return {}
    monkeypatch.setattr(social, 'capture', nothing)
    assert (await fetch(src)).error_code == 'source_layout_changed'
    assert (await fetch(source('instagram_accounts', 'instagram', {'accounts': []}))).error_code == 'no_feeds_configured'

def test_instagram_accounts_are_seeded_and_validated(client):
    from app.db import Session
    from app.models import Source
    with Session() as s:
        assert [a['name'] for a in s.get(Source, 'instagram_accounts').config_json['accounts']][:2] == ['openai', 'chatgpt']
    saved = client.patch('/api/sources/instagram_accounts', json={'accounts': [{'name': 'OpenAI'}, {'name': 'perplexity.ai', 'tier': 'T1_5'}]})
    assert saved.status_code == 200 and saved.json()['config_json']['accounts'] == [{'name': 'openai', 'tier': 'T1'}, {'name': 'perplexity.ai', 'tier': 'T1_5'}]
    assert client.patch('/api/sources/instagram_accounts', json={'accounts': [{'name': 'x', 'tier': 'HOT'}]}).status_code == 422
    assert client.patch('/api/sources/instagram_accounts', json={'accounts': [{'name': '../x'}]}).status_code == 422
    assert client.patch('/api/sources/instagram_accounts', json={'accounts': [{'name': f'a{i}'} for i in range(11)]}).status_code == 422
    assert client.patch('/api/sources/instagram_explore', json={'accounts': []}).status_code == 400

async def test_duplicate_x_trend_does_not_fail_scan(monkeypatch):
    # X listed "Cowboys" twice in one trends response; the second snapshot hit the
    # (fetch_run_id, signal_id) unique constraint and failed the whole scan as internal_error.
    from sqlalchemy import select
    from twitter_cli import client as tc
    from app.db import Session
    from app.models import Signal, Snapshot, Task
    from app.tasks import create_scan, execute_scan
    monkeypatch.setenv('TWITTER_AUTH_TOKEN', 'test-token')
    monkeypatch.setenv('TWITTER_CT0', 'test-ct0')
    trend = {'name': 'Cowboys', 'url': 'http://twitter.com/search?q=Cowboys', 'promoted_content': None, 'tweet_volume': None}
    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass
        def _api_get(self, url):
            return [{'trends': [trend, dict(trend), {**trend, 'name': 'Dak Prescott'}], 'locations': [{'name': 'United States'}]}]
    monkeypatch.setattr(tc, 'TwitterClient', FakeClient)
    batch = await fetch(source('x_trends', 'x'))
    assert [item.title for item in batch.items] == ['Cowboys', 'Dak Prescott'] and batch.raw_count == 3
    task_id, _ = create_scan(['x_trends'])
    await execute_scan(task_id)
    with Session() as s:
        assert s.get(Task, task_id).status == 'succeeded'
        signals = s.scalars(select(Signal).where(Signal.platform == 'x')).all()
        assert sorted(signal.title for signal in signals) == ['Cowboys', 'Dak Prescott']
        assert len(s.scalars(select(Snapshot).where(Snapshot.source_id == 'x_trends')).all()) == 2


async def test_reddit_browser_listing_handles_partial_failure_and_window(monkeypatch):
    from datetime import datetime, timezone
    now_ts = int(datetime.now(timezone.utc).timestamp())
    payload = json.dumps({'kind': 'Listing', 'data': {'children': [
        {'kind': 't3', 'data': {'name': 't3_promoted', 'title': 'Ad', 'permalink': '/r/LocalLLaMA/comments/ad/', 'promoted': True, 'created_utc': now_ts}},
        {'kind': 't3', 'data': {'name': 't3_fresh', 'title': 'Fresh &amp; New', 'permalink': '/r/LocalLLaMA/comments/fresh/',
                                'url_overridden_by_dest': 'https://example.com/paper', 'is_self': False,
                                'subreddit_name_prefixed': 'r/LocalLLaMA', 'author': 'researcher', 'score': 88, 'num_comments': 12, 'created_utc': now_ts - 300}},
        {'kind': 't3', 'data': {'name': 't3_old', 'title': 'Old Post', 'permalink': '/r/LocalLLaMA/comments/old/',
                                'is_self': True, 'selftext': 'Old body', 'subreddit': 'LocalLLaMA', 'author': '[deleted]',
                                'score': 5, 'num_comments': 1, 'created_utc': now_ts - 10 * 86400}},
    ]}})
    rows = social.parse_reddit_listing(payload)
    assert [r['external_id'] for r in rows] == ['t3_fresh', 't3_old']
    assert rows[0]['title'] == 'Fresh & New' and rows[0]['byline'] == 'r/LocalLLaMA · u/researcher'
    assert rows[1]['byline'] == 'r/LocalLLaMA' and rows[1]['summary'] == 'Old body'

    async def partial(paths):
        return [(200, payload), (500, '')]
    monkeypatch.setattr(social, 'capture_reddit', partial)
    src = source('reddit_hot', 'reddit', {'subreddits': [{'name': 'popular'}, {'name': 'LocalLLaMA'}]})
    batch = await fetch(src, 30, 48)
    assert batch.status == 'partial' and batch.warning == 'some_feeds_failed'
    assert [i.external_id for i in batch.items] == ['t3_fresh'] and batch.raw_count == 2

    batch_empty = await fetch(src, 30, 0)
    assert batch_empty.items == [] and batch_empty.raw_count == 2 and batch_empty.error_code is None
    assert (await fetch(source('reddit_hot', 'reddit', {'subreddits': []}))).error_code == 'no_feeds_configured'

async def test_x_accounts_keep_own_recent_posts_and_tier_each_account(monkeypatch):
    from datetime import datetime, timedelta, timezone
    from twitter_cli import client as tc
    from twitter_cli.exceptions import NotFoundError
    from twitter_cli.models import Author, Metrics, Tweet
    monkeypatch.setenv('TWITTER_AUTH_TOKEN', 'test-token')
    monkeypatch.setenv('TWITTER_CT0', 'test-ct0')
    monkeypatch.setattr(social, '_x_user_ids', {})
    stamp = lambda hours: (datetime.now(timezone.utc) - timedelta(hours=hours)).strftime('%a %b %d %H:%M:%S +0000 %Y')
    def tweet(id, text, who='Tesla', hours=1, likes=10, retweet=False, quoted=None):
        return Tweet(id=id, text=text, author=Author(id='1', name=who, screen_name=who), metrics=Metrics(likes=likes, views=likes * 50),
                     created_at=stamp(hours), is_retweet=retweet, quoted_tweet=quoted)
    timelines = {'u1': [tweet('1', 'FSD v15 rolls out with end-to-end reasoning https://t.co/abc', likes=500),
                        tweet('2', 'Someone else said this', who='fan', retweet=True),  # a retweet is not the account's own post
                        tweet('3', 'ok'),  # too short to be news
                        tweet('4', 'True', likes=900, quoted=tweet('9', 'Optimus folds laundry at 2x speed', who='Tesla_Optimus')),
                        tweet('5', 'An old announcement from last month', hours=24 * 30)]}
    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass
        def resolve_user_id(self, name):
            if name == 'gone':
                raise NotFoundError('User @gone not found')
            return 'u1'
        def fetch_user_tweets(self, uid, count=20):
            return timelines[uid]
    monkeypatch.setattr(tc, 'TwitterClient', FakeClient)
    src = source('x_accounts', 'x', {'accounts': [{'name': 'Tesla', 'tier': 'T1'}, {'name': 'gone'}]})
    src.tier = 'T2'
    batch = await fetch(src, 30, 48)
    assert batch.status == 'partial' and batch.warning == 'some_accounts_failed'
    assert [i.external_id for i in batch.items] == ['tweet:4', 'tweet:1']  # most liked first
    quote, own = batch.items
    assert quote.title == 'True：Optimus folds laundry at 2x speed' and quote.url == 'https://x.com/Tesla/status/4'
    assert own.title == 'FSD v15 rolls out with end-to-end reasoning' and own.metrics == {'likes': 500, 'views': 25000}
    assert own.tier == 'T1' and own.byline == '@Tesla'
    monkeypatch.setattr(FakeClient, 'resolve_user_id', lambda self, name: (_ for _ in ()).throw(NotFoundError('x')))
    monkeypatch.setattr(social, '_x_user_ids', {})
    assert (await fetch(src, 30, 48)).error_code == 'source_unavailable'
    assert (await fetch(source('x_accounts', 'x', {'accounts': []}))).error_code == 'no_feeds_configured'
    # A 429 stops the round: what was read is kept and nothing more is asked; a 429 before anything is read is rate_limited.
    from twitter_cli.exceptions import TwitterAPIError
    asked = []
    def limited(self, name):
        asked.append(name)
        if name != 'Tesla':
            raise TwitterAPIError(429, 'Rate limit exceeded')
        return 'u1'
    monkeypatch.setattr(FakeClient, 'resolve_user_id', limited)
    monkeypatch.setattr(social, '_x_user_ids', {})
    three = source('x_accounts', 'x', {'accounts': [{'name': 'Tesla'}, {'name': 'SpaceX'}, {'name': 'nvidia'}]})
    batch = await fetch(three, 30, 48)
    assert asked == ['Tesla', 'SpaceX'] and len(batch.items) == 2 and batch.warning == 'some_accounts_failed'
    monkeypatch.setattr(social, '_x_user_ids', {})
    assert (await fetch(source('x_accounts', 'x', {'accounts': [{'name': 'SpaceX'}]}), 30, 48)).error_code == 'rate_limited'

def test_reddit_paths_group_six_subreddits_per_listing():
    names = [{'name': 'popular'}] + [{'name': f'sub{i}'} for i in range(8)]
    assert social.reddit_paths({'subreddits': names}) == ['/r/popular.json?limit=50&raw_json=1',
                                                          '/r/sub0+sub1+sub2+sub3+sub4+sub5/.json?limit=50&raw_json=1',
                                                          '/r/sub6+sub7/.json?limit=50&raw_json=1']

def test_x_accounts_are_seeded_and_editable(client):
    from app.db import Session
    from app.models import Source
    with Session() as s:
        assert 'elonmusk' in [a['name'] for a in s.get(Source, 'x_accounts').config_json['accounts']]
        assert s.get(Source, 'reddit_tech').config_json['max_items'] == 80
    saved = client.patch('/api/sources/x_accounts', json={'accounts': [{'name': 'Tesla'}, {'name': 'karpathy', 'tier': 'T2'}]})
    # X screen names keep their case (links use them as written); the per-account cap is 20 here, 10 on Instagram.
    assert saved.status_code == 200 and saved.json()['config_json']['accounts'] == [{'name': 'Tesla', 'tier': 'T1'}, {'name': 'karpathy', 'tier': 'T2'}]
    assert saved.json()['config_json']['per_account'] == 6
    assert client.patch('/api/sources/x_accounts', json={'accounts': [{'name': f'a{i}'} for i in range(20)]}).status_code == 200
    assert client.patch('/api/sources/x_accounts', json={'accounts': [{'name': f'a{i}'} for i in range(21)]}).status_code == 422
