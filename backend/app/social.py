"""Signed-in social platforms.

X goes through twitter-cli's cookie client (the Agent Reach small account). Instagram,
Facebook and TikTok are read by a headless Chrome that reuses the dedicated profile in
data/browser-profile, where the user signed in by hand (login-pulseradar.bat). The
platforms' own web apps make the API calls; we only keep the JSON they return.
Parsers are pure functions over those bodies so they can be tested from fixtures.
"""
import asyncio
import base64
import html
import json
import os
import shutil
import re
import subprocess
from datetime import datetime, timedelta, timezone
from itertools import zip_longest
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit

from .settings import DATA

PROFILE = DATA / 'browser-profile'
def find_chrome():
    """PULSERADAR_CHROME, else Chrome from PATH or its usual per-machine / per-user install folders."""
    parts = Path('Google/Chrome/Application/chrome.exe')
    roots = [os.environ.get(name) for name in ('PROGRAMFILES', 'PROGRAMFILES(X86)', 'LOCALAPPDATA')]
    for candidate in (os.environ.get('PULSERADAR_CHROME'), shutil.which('chrome'), *(root and Path(root) / parts for root in roots)):
        if candidate and Path(candidate).is_file():
            return Path(candidate)
    return Path(os.environ.get('PULSERADAR_CHROME') or parts)


CHROME = find_chrome()
_browser_lock = asyncio.Lock()  # One Chrome per profile directory at a time.


class SocialError(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def _iso(epoch) -> str | None:
    return datetime.fromtimestamp(int(epoch), timezone.utc).isoformat() if epoch else None


def short_count(text) -> int | None:
    """'15K posts', '1.2M', '281' -> int; unknown formats stay unknown."""
    match = re.search(r'([\d.,]+)\s*([KMB])?', str(text or ''), re.I)
    if not match:
        return None
    value = float(match.group(1).replace(',', ''))
    return round(value * {'K': 1e3, 'M': 1e6, 'B': 1e9}.get((match.group(2) or '').upper(), 1))


def headline(text: str, limit: int = 120) -> str:
    line = next((l.strip() for l in (text or '').replace('\u200b', '').splitlines() if l.strip()), '')
    return line if len(line) <= limit else line[:limit].rstrip() + '…'


def _walk(node, visit):
    if isinstance(node, dict):
        if visit(node) is not False:
            for value in node.values():
                _walk(value, visit)
    elif isinstance(node, list):
        for value in node:
            _walk(value, visit)


def _json_chunks(body: str):
    """Response bodies may hold several JSON documents, one per line (Facebook) or one per body."""
    try:
        yield json.loads(body)
        return
    except ValueError:
        pass
    for line in body.splitlines():
        line = line.strip()
        if line.startswith(('{', '[')):
            try:
                yield json.loads(line)
            except ValueError:
                pass


# ---------- X (twitter-cli, small account) ----------

def x_web_url(deep_link: str | None, name: str) -> str:
    """twitter:// deep links in trend items -> public x.com pages."""
    parts = urlsplit(deep_link or '')
    if parts.scheme == 'twitter' and parts.netloc == 'trending' and parts.path.strip('/').isdigit():
        return f'https://x.com/i/trending/{parts.path.strip("/")}'
    query = parse_qs(parts.query).get('query', [name])[0]
    return 'https://x.com/search?q=' + quote(query)


def parse_x_explore(data) -> list[dict]:
    rows = []
    def visit(node):
        if node.get('__typename') != 'TimelineTrend' or not node.get('name'):
            return
        context = (node.get('social_context') or {}).get('text') or (node.get('trend_metadata') or {}).get('domain_context') or ''
        link = ((node.get('trend_url') or {}).get('url')) or ((node.get('trend_metadata') or {}).get('url') or {}).get('url')
        story = re.match(r'twitter://trending/(\d+)', link or '')
        metrics = {}
        posts = re.search(r'([\d.,]+[KMB]?)\s+posts', context, re.I)
        if posts:
            metrics['posts'] = short_count(posts.group(1))
        label = [part.strip() for part in context.split('·') if part.strip() and 'posts' not in part and not re.search(r'\bago\b|Trending now', part)]
        rows.append({'external_id': f'story:{story.group(1)}' if story else node['name'].strip().lower(), 'url': x_web_url(link, node['name']),
                     'title': node['name'].strip(), 'metrics': metrics, 'byline': ' · '.join(['X 探索'] + label[:1])})
        return False
    _walk(data, visit)
    return rows


def parse_x_trends(data) -> list[dict]:
    block = data[0]
    place = ((block.get('locations') or [{}])[0]).get('name')
    rows = []
    for trend in block['trends']:
        if trend.get('promoted_content'):
            continue
        metrics = {'tweets': trend['tweet_volume']} if trend.get('tweet_volume') else {}
        query = parse_qs(urlsplit(trend.get('url') or '').query).get('q', [trend['name']])[0]
        rows.append({'external_id': trend['name'].strip().lower(), 'url': 'https://x.com/search?q=' + quote(query),
                     'title': trend['name'].strip(), 'metrics': metrics, 'byline': f'X 热门 · {place}' if place else 'X 热门'})
    return rows


def x_tweet_rows(tweets, screen_name: str, cutoff: str, per_account: int = 6) -> list[dict]:
    """An account's own recent posts (no retweets, no one-word replies), most liked first.
    A quoted post's text is kept with it: launches are often announced by quoting the product account."""
    rows = []
    for tweet in tweets:
        if tweet.is_retweet or (tweet.author and tweet.author.screen_name.lower() != screen_name.lower()):
            continue
        try:
            published = datetime.strptime(tweet.created_at, '%a %b %d %H:%M:%S %z %Y').astimezone(timezone.utc).isoformat()
        except (TypeError, ValueError):
            continue
        text = re.sub(r'https://t\.co/\w+', '', tweet.text or '').strip()
        quoted = re.sub(r'https://t\.co/\w+', '', (tweet.quoted_tweet.text if tweet.quoted_tweet else '') or '').strip()
        if published < cutoff or (len(text) < 25 and not tweet.media and not quoted):
            continue
        m = tweet.metrics
        metrics = {k: v for k, v in (('likes', m.likes), ('views', m.views), ('retweets', m.retweets), ('replies', m.replies)) if v}
        rows.append({'external_id': f'tweet:{tweet.id}', 'url': f'https://x.com/{screen_name}/status/{tweet.id}',
                     'title': headline(f'{text}：{quoted}' if quoted and len(text) < 25 else text or quoted), 'summary': (text + ('\n> ' + quoted if quoted else ''))[:600] or None,
                     'metrics': metrics, 'published_at': published, 'byline': f'@{screen_name}'})
    rows.sort(key=lambda row: row['metrics'].get('likes', 0), reverse=True)
    return rows[:per_account]


_x_user_ids: dict[str, str] = {}


def _x_accounts(client, config: dict, max_age_hours: int):
    accounts = [a for a in (config or {}).get('accounts', []) if a.get('name')]
    if not accounts:
        raise SocialError('no_feeds_configured')
    from twitter_cli.exceptions import AuthenticationError, RateLimitError, TwitterAPIError, TwitterError
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=max_age_hours)).isoformat()
    lists, failed = [], 0
    for i, account in enumerate(accounts):
        name = account['name'].lstrip('@')
        try:
            uid = _x_user_ids.get(name.lower()) or client.resolve_user_id(name)
            _x_user_ids[name.lower()] = uid  # screen name -> id is stable; saves one call per account on later scans
            lists.append(x_tweet_rows(client.fetch_user_tweets(uid, count=20), name, cutoff, int(config.get('per_account', 6))))
        except (AuthenticationError, RateLimitError) as exc:
            if lists and isinstance(exc, RateLimitError):
                failed += len(accounts) - i
                break
            raise
        except TwitterAPIError as exc:
            # A 429 holds for every later account too (one budget per 15 minutes): keep what was read, ask no more.
            if getattr(exc, 'status_code', None) != 429:
                failed += 1
                continue
            if not lists:
                raise
            failed += len(accounts) - i
            break
        except TwitterError:
            failed += 1
    if failed == len(accounts):
        raise SocialError('source_unavailable')
    # Interleave accounts so one prolific poster can't fill the board.
    return [row for group in zip_longest(*lists) for row in group if row], failed


def _twitter_credentials():
    token, ct0 = os.environ.get('TWITTER_AUTH_TOKEN'), os.environ.get('TWITTER_CT0')
    if token and ct0:
        return token, ct0
    path = Path(os.environ.get('PULSERADAR_TWITTER_CONFIG', Path.home() / '.agent-reach' / 'config.yaml'))
    try:
        import yaml
        conf = yaml.safe_load(path.read_text(encoding='utf-8')) or {}
    except (OSError, ValueError):
        conf = {}
    if not conf.get('twitter_auth_token') or not conf.get('twitter_ct0'):
        raise SocialError('auth_required')
    return conf['twitter_auth_token'], conf['twitter_ct0']


def _x_call(source_id: str, woeid: int, config: dict | None = None, max_age_hours: int = 48):
    import logging
    from twitter_cli.client import TwitterClient
    from twitter_cli.exceptions import AuthenticationError, NetworkError, QueryIdError, RateLimitError, TwitterAPIError, TwitterError
    logging.getLogger('twitter_cli').setLevel(logging.ERROR)  # Its debug logs include request headers.
    try:
        client = TwitterClient(*_twitter_credentials(), rate_limit_config={'requestDelay': 1, 'maxRetries': 1})
        if source_id == 'x_accounts':
            return _x_accounts(client, config or {}, max_age_hours)
        if source_id == 'x_explore':
            return parse_x_explore(client._graphql_get('ExplorePage', {'cursor': ''}, {}))
        return parse_x_trends(client._api_get(f'https://x.com/i/api/1.1/trends/place.json?id={int(woeid)}'))
    except AuthenticationError:
        raise SocialError('auth_required')
    except RateLimitError:
        raise SocialError('rate_limited')
    except TwitterAPIError as exc:
        status = getattr(exc, 'status_code', None)
        raise SocialError('auth_required' if status in (401, 403) else 'rate_limited' if status == 429 else 'source_unavailable')
    except QueryIdError:
        raise SocialError('source_layout_changed')
    except NetworkError:
        raise SocialError('network_timeout')
    except TwitterError:
        raise SocialError('source_unavailable')


async def read_x(source, max_age_hours: int = 48) -> tuple[list[dict], str | None]:
    """Returns (rows, warning)."""
    config = source.config_json or {}
    result = await asyncio.to_thread(_x_call, source.id, config.get('woeid', 23424977), config, max_age_hours)  # woeid: United States
    if source.id == 'x_accounts':
        rows, failed = result
        return rows, 'some_accounts_failed' if failed else None
    return result, None


# ---------- Instagram / Facebook / TikTok (headless Chrome) ----------

def parse_instagram(bodies: list[str]) -> list[dict]:
    rows, seen = [], set()
    def visit(node):
        code = node.get('code') or node.get('shortcode')
        if not code or not ({'like_count', 'comment_count', 'play_count'} & set(node)) or not isinstance(node.get('user') or node.get('owner'), dict):
            return
        if code in seen:
            return False
        seen.add(code)
        caption = node.get('caption')
        text = (caption.get('text') if isinstance(caption, dict) else caption) or ''
        user = node.get('user') or node.get('owner') or {}
        reel = node.get('product_type') == 'clips' or node.get('media_type') == 2
        metrics = {k: node[k] for k in ('like_count', 'comment_count') if isinstance(node.get(k), int) and node[k] >= 0}
        plays = node.get('play_count') or node.get('ig_play_count') or node.get('view_count')
        if isinstance(plays, int):
            metrics['play_count'] = plays
        rows.append({'external_id': code, 'url': f"https://www.instagram.com/{'reel' if reel else 'p'}/{code}/",
                     'title': headline(text) or f"@{user.get('username')} 的{'短视频' if reel else '帖子'}", 'summary': text if len(text) > len(headline(text)) else None,
                     'metrics': metrics, 'published_at': _iso(node.get('taken_at')), 'byline': f"@{user['username']}" if user.get('username') else None})
        return False
    for body in bodies:
        for doc in _json_chunks(body):
            _walk(doc, visit)
    return rows


def parse_facebook(bodies: list[str]) -> list[dict]:
    """Reels feed: stories carry caption, author, time and video id; counts arrive as separate feedback objects."""
    stories, counts = {}, {}
    def visit(node):
        if node.get('post_id') and isinstance(node.get('attachments'), list):
            media = next((a.get('media') for a in node['attachments'] if isinstance(a, dict) and isinstance(a.get('media'), dict)), None) or {}
            story = stories.setdefault(str(node['post_id']), {})
            story.update({k: v for k, v in {'video_id': media.get('id'), 'text': ((node.get('message') or {}).get('text')),
                                            'author': next((a['name'].strip() for a in node.get('actors') or [] if a.get('name')), None),
                                            'created': node.get('creation_time')}.items() if v})
        fid = node.get('id')
        if isinstance(fid, str) and ({'total_comment_count', 'unified_reactors', 'share_count_reduced'} & set(node)):
            try:
                post_id = base64.b64decode(fid + '==').decode().split('feedback:', 1)[1]
            except (ValueError, IndexError, UnicodeDecodeError):
                return
            entry = counts.setdefault(post_id, {})
            if isinstance(node.get('total_comment_count'), int):
                entry['comments'] = node['total_comment_count']
            if isinstance(node.get('unified_reactors'), dict) and isinstance(node['unified_reactors'].get('count'), int):
                entry['reactions'] = node['unified_reactors']['count']
            if node.get('share_count_reduced') is not None and short_count(node['share_count_reduced']) is not None:
                entry['shares'] = short_count(node['share_count_reduced'])
    for body in bodies:
        for doc in _json_chunks(body):
            _walk(doc, visit)
    rows = []
    for post_id, story in stories.items():
        if not story.get('video_id'):
            continue
        text = story.get('text') or ''
        rows.append({'external_id': story['video_id'], 'url': f"https://www.facebook.com/reel/{story['video_id']}",
                     'title': headline(text) or f"{story.get('author') or '未知作者'} 的短视频", 'summary': text if len(text) > len(headline(text)) else None,
                     'metrics': counts.get(post_id, {}), 'published_at': _iso(story.get('created')), 'byline': story.get('author')})
    return rows


def parse_tiktok(bodies: list[str]) -> list[dict]:
    rows, seen = [], set()
    for body in bodies:
        for doc in _json_chunks(body):
            for item in (doc.get('itemList') or []) if isinstance(doc, dict) else []:
                author = (item.get('author') or {}).get('uniqueId')
                if not item.get('id') or not author or item['id'] in seen or item.get('isAd'):
                    continue
                seen.add(item['id'])
                stats = item.get('stats') or {}
                metrics = {k: stats[k] for k in ('playCount', 'diggCount', 'commentCount', 'shareCount') if isinstance(stats.get(k), int)}
                text = item.get('desc') or ''
                rows.append({'external_id': item['id'], 'url': f'https://www.tiktok.com/@{author}/video/{item["id"]}',
                             'title': headline(text) or f'@{author} 的短视频', 'summary': text if len(text) > len(headline(text)) else None,
                             'metrics': metrics, 'published_at': _iso(item.get('createTime')), 'byline': f'@{author}'})
    return rows


def parse_weibo_hot(pages: list[str]) -> list[dict]:
    """s.weibo.com hot-search table (server-rendered once the visitor check passes). Unranked rows (pinned, ads) are skipped."""
    rows = []
    for page in pages:
        board = '微博科技热搜' if 'cate=tech" title="科技" class="cur"' in page else '微博热搜'
        for row in re.findall(r'<tr[^>]*>\s*<td class="td-01[^"]*">(.*?)</td>\s*<td class="td-02">(.*?)</td>\s*<td class="td-03">(.*?)</td>', page, re.S):
            rank, cell, flag = row
            link = re.search(r'<a href="([^"]+)"[^>]*>([^<]+)</a>', cell)
            if not rank.strip().isdigit() or not link:
                continue
            query = parse_qs(urlsplit(link.group(1).replace('&amp;', '&')).query).get('q', [link.group(2)])[0]
            heat = re.findall(r'(\d+)', re.sub(r'<a .*?</a>', '', cell, flags=re.S))
            label = re.search(r'>([新热沸爆荐])<', flag)
            title = link.group(2).strip()
            rows.append({'external_id': title.strip('#'), 'url': 'https://s.weibo.com/weibo?q=' + quote(query), 'title': title.strip('#'),
                         'metrics': {'heat': int(heat[-1])} if heat else {}, 'byline': ' · '.join([board] + ([label.group(1)] if label else []))})
    return rows


def parse_bilibili_rank(bodies: list[str]) -> list[dict]:
    from .sources import bili_rows
    for body in reversed(bodies):  # the last ranking call is the one for the open tab
        rows = bili_rows(json.loads(body))
        if rows:
            return rows
    return []


# ---------- Reddit (signed-in Chrome, same-origin .json) ----------

def reddit_paths(config: dict) -> list[str]:
    """Same-origin JSON paths for a Reddit source: popular/all alone, remaining subreddits combined."""
    names = [sub['name'] for sub in (config or {}).get('subreddits', []) if sub.get('name')]
    if not names:
        raise SocialError('no_feeds_configured')
    picked = [name for name in names if name.lower() not in ('popular', 'all')]
    paths = [f'/r/{name.lower()}.json?limit=50&raw_json=1' for name in names if name.lower() in ('popular', 'all')][:1]
    # Default sort is hot; Reddit answers /r/x/hot.json with 403 for browser sessions, /r/x/.json with 200.
    # Groups of 6: one combined listing holds 50 posts, and big subreddits would crowd small ones out of a longer list.
    return paths + [f"/r/{'+'.join(picked[i:i + 6])}/.json?limit=50&raw_json=1" for i in range(0, len(picked), 6)]


def parse_reddit_listing(body: str) -> list[dict]:
    """Parse a Reddit Listing JSON payload into normalised row dicts."""
    from .sources import clean_text, reddit_hosted
    doc = json.loads(body)
    rows = []
    for child in ((doc.get('data') or {}).get('children') or []):
        if not isinstance(child, dict) or child.get('kind') != 't3':
            continue
        d = child.get('data') or {}
        if d.get('promoted'):
            continue
        external_id = d.get('name') or (f"t3_{d['id']}" if d.get('id') else None)
        title = html.unescape((d.get('title') or '').strip())
        raw_permalink = (d.get('permalink') or '').strip()
        permalink = f'https://www.reddit.com{raw_permalink}' if raw_permalink.startswith('/') else raw_permalink
        raw_url = (d.get('url_overridden_by_dest') or d.get('url') or permalink).strip()
        if d.get('is_self') or reddit_hosted(raw_url) or urlsplit(raw_url).scheme != 'https':
            url = permalink
        else:
            url = raw_url
        if not external_id or not title or not url:
            continue
        metrics = {}
        if isinstance(d.get('score'), int):
            metrics['points'] = d['score']
        if isinstance(d.get('num_comments'), int):
            metrics['comments'] = d['num_comments']
        sub = d.get('subreddit_name_prefixed') or (f"r/{d['subreddit']}" if d.get('subreddit') else None)
        author = (d.get('author') or '').strip().lstrip('/')
        author_label = None if not author or author == '[deleted]' else (author if author.startswith('u/') else f'u/{author}')
        rows.append({
            'external_id': external_id,
            'url': url,
            'title': title,
            'summary': clean_text(d.get('selftext')),
            'metrics': metrics,
            'published_at': _iso(d.get('created_utc')),
            'byline': ' · '.join(filter(None, [sub, author_label])) or None,
        })
    return rows


async def capture_reddit(paths: list[str]) -> list[tuple[int, str]]:
    """Open reddit.com in the signed-in headless Chrome profile and fetch same-origin JSON listings."""
    if not CHROME.exists():
        raise SocialError('browser_unavailable')
    from playwright.async_api import async_playwright, Error as PlaywrightError
    async with _browser_lock:
        PROFILE.mkdir(parents=True, exist_ok=True)
        agent = f'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{await asyncio.to_thread(_chrome_version)} Safari/537.36'
        async with async_playwright() as p:
            try:
                context = await p.chromium.launch_persistent_context(
                    str(PROFILE), executable_path=str(CHROME), headless=True, user_agent=agent,
                    ignore_default_args=['--enable-automation'], viewport={'width': 1366, 'height': 900}, locale='en-US',
                )
            except PlaywrightError:
                raise SocialError('browser_busy')
            try:
                cookies = await context.cookies('https://www.reddit.com')
                if not any(c.get('name') in ('reddit_session', 'token_v2') and c.get('value') for c in cookies):
                    raise SocialError('auth_required')
                page = context.pages[0] if context.pages else await context.new_page()
                await page.goto('https://www.reddit.com/', wait_until='domcontentloaded', timeout=60_000)
                await asyncio.sleep(2)
                if '/login' in page.url:
                    raise SocialError('auth_required')
                me = await page.evaluate("""async () => {
                    const res = await fetch('/api/me.json', { credentials: 'include', headers: { 'Accept': 'application/json' } });
                    if (res.status === 401 || res.status === 403) return { status: res.status };
                    if (!res.ok) return { status: res.status };
                    const body = await res.json().catch(() => null);
                    return { status: res.status, name: body && body.data && body.data.name ? String(body.data.name) : null };
                }""")
                if me.get('status') in (401, 403) or (me.get('status') == 200 and not me.get('name')):
                    raise SocialError('auth_required')
                if me.get('status') == 429:
                    raise SocialError('rate_limited')
                results = []
                for idx, path in enumerate(paths):
                    if idx:
                        await asyncio.sleep(1.5)
                    reply = await page.evaluate("""async (url) => {
                        const res = await fetch(url, { credentials: 'include', headers: { 'Accept': 'application/json' } });
                        return { status: res.status, text: await res.text() };
                    }""", path)
                    results.append((int(reply.get('status') or 0), reply.get('text') or ''))
                return results
            except PlaywrightError:
                raise SocialError('network_timeout')
            finally:
                await context.close()


async def read_reddit(source, max_age_hours: int = 48) -> tuple[list[dict], int, str | None]:
    """Read configured subreddits via signed-in browser session, interleaving hot order and deduping."""
    paths = reddit_paths(source.config_json or {})
    replies = await capture_reddit(paths)
    parsed_lists, statuses, http_failed, failed = [], [], 0, 0
    for status, body in replies:
        statuses.append(status)
        if status in (401, 403):
            raise SocialError('auth_required')
        if status != 200:
            http_failed += 1
            failed += 1
            parsed_lists.append([])
            continue
        try:
            rows = parse_reddit_listing(body)
        except ValueError:
            http_failed += 1
            failed += 1
            parsed_lists.append([])
            continue
        if not rows:
            failed += 1
        parsed_lists.append(rows)
    if http_failed == len(paths):
        raise SocialError('rate_limited' if 429 in statuses else 'source_unavailable')
    total_parsed = sum(len(rows) for rows in parsed_lists)
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=max_age_hours)).isoformat()
    seen, recent = set(), []
    for row in zip_longest(*parsed_lists):
        for item in row:
            if item and item.get('published_at') and item['published_at'] >= cutoff and item['external_id'] not in seen:
                seen.add(item['external_id'])
                recent.append(item)
    return recent, total_parsed, 'some_feeds_failed' if failed and total_parsed else None


# Per source: pages to open, API responses to keep (URL or GraphQL operation name), login redirect,
# scroll steps, and whether to parse the rendered HTML instead of API responses.
def _browser(urls, markers, parse, login=None, scrolls=4, html=False):
    return {'urls': urls, 'markers': markers, 'parse': parse, 'login': login, 'scrolls': scrolls, 'html': html}

BROWSER_SOURCES = {
    'instagram_explore': _browser(['https://www.instagram.com/explore/', 'https://www.instagram.com/reels/'], ('instagram.com/graphql', 'instagram.com/api/'), parse_instagram, 'instagram.com/accounts/login'),
    'facebook_reels': _browser(['https://www.facebook.com/reel/'], ('facebook.com/api/graphql',), parse_facebook, 'facebook.com/login'),
    'tiktok_explore': _browser(['https://www.tiktok.com/explore'], ('/api/explore/item_list', '/api/prefetch/explore/item_list', '/api/recommend/item_list'), parse_tiktok),
    # For You follows the signed-in account's interests (explore follows the IP's region); one video per ArrowDown.
    'tiktok_foryou': _browser(['https://www.tiktok.com/foryou'], ('/api/recommend/item_list', '/api/preload/item_list'), parse_tiktok, scrolls=10),
    # No login needed: a real browser passes Sina's visitor check and Bilibili's risk control.
    'weibo_tech': _browser(['https://s.weibo.com/top/summary?cate=tech'], (), parse_weibo_hot, scrolls=0, html=True),
    'weibo_hot': _browser(['https://s.weibo.com/top/summary?cate=realtimehot'], (), parse_weibo_hot, scrolls=0, html=True),
    'bilibili_rank': _browser(['https://www.bilibili.com/v/popular/rank/knowledge'], ('/x/web-interface/ranking/v2',), parse_bilibili_rank, scrolls=1),
}


def _chrome_version() -> str:
    try:
        out = subprocess.run(['powershell', '-NoProfile', '-Command', f"(Get-Item '{CHROME}').VersionInfo.ProductVersion"],
                             capture_output=True, text=True, timeout=20).stdout.strip()
        return out or '130.0.0.0'
    except (OSError, subprocess.SubprocessError):
        return '130.0.0.0'


async def capture(urls, markers, login_marker=None, scrolls=4, settle=8, per_page=False, html=False):
    """Open pages in the signed-in headless profile and return the matching API response bodies.

    A marker matches the response URL or the GraphQL operation name (x-fb-friendly-name), since
    Instagram sends every query to the same /api/graphql URL. per_page=True groups bodies by page URL;
    html=True also keeps each page's rendered HTML (for server-rendered boards).
    """
    if not CHROME.exists():
        raise SocialError('browser_unavailable')
    from playwright.async_api import async_playwright, Error as PlaywrightError
    pages, pending, state = {}, [], {'page': None}
    async def keep(response, page_url):
        operation = response.request.headers.get('x-fb-friendly-name', '')
        if any(marker in response.url or marker in operation for marker in markers):
            try:
                pages.setdefault(page_url, []).append(await response.text())
            except PlaywrightError:
                pass
    async with _browser_lock:
        PROFILE.mkdir(parents=True, exist_ok=True)
        # A plain UA: X and others refuse "HeadlessChrome" outright.
        agent = f'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{await asyncio.to_thread(_chrome_version)} Safari/537.36'
        async with async_playwright() as p:
            try:
                context = await p.chromium.launch_persistent_context(str(PROFILE), executable_path=str(CHROME), headless=True, user_agent=agent,
                                                                     ignore_default_args=['--enable-automation'], viewport={'width': 1366, 'height': 900}, locale='en-US')
            except PlaywrightError:
                raise SocialError('browser_busy')  # The profile is open in a login window (or Chrome failed to start).
            try:
                page = context.pages[0] if context.pages else await context.new_page()
                page.on('response', lambda response: pending.append(asyncio.ensure_future(keep(response, state['page']))))
                for url in urls:
                    state['page'] = url
                    await page.goto(url, wait_until='domcontentloaded', timeout=60_000)
                    await asyncio.sleep(settle)
                    if login_marker and login_marker in page.url:
                        raise SocialError('auth_required')
                    if re.search(r'/(challenge|checkpoint)/', page.url):
                        raise SocialError('auth_required')
                    for _ in range(scrolls):
                        await page.mouse.wheel(0, 2500)
                        await page.keyboard.press('ArrowDown')
                        await asyncio.sleep(2.5)
                    if html:
                        pages.setdefault(url, []).append(await page.content())
                if pending:
                    await asyncio.gather(*pending, return_exceptions=True)
            except PlaywrightError:
                raise SocialError('network_timeout')
            finally:
                await context.close()
    return pages if per_page else [body for url in urls for body in pages.get(url, [])]


async def read_instagram_accounts(source, max_age_hours):
    """Latest posts of the accounts in config_json.accounts. Like feeds, only posts inside the window count as news."""
    urls = [f"https://www.instagram.com/{account['name']}/" for account in (source.config_json or {}).get('accounts', [])]
    if not urls:
        raise SocialError('no_feeds_configured')
    # The profile grid arrives as PolarisProfilePosts* queries; suggested posts on the same page come from other queries.
    pages = await capture(urls, ('PolarisProfilePosts',), 'instagram.com/accounts/login', scrolls=1, per_page=True)
    rows, seen, empty = [], set(), 0
    for url in urls:
        found = parse_instagram(pages.get(url, []))
        empty += not found
        for row in found:
            if row['external_id'] not in seen:
                seen.add(row['external_id'])
                rows.append(row)
    if not rows:
        raise SocialError('source_layout_changed')
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=max_age_hours)).isoformat()
    # Nothing new inside the window is a valid empty result, as with feeds.
    recent = sorted((row for row in rows if row.get('published_at') and row['published_at'] >= cutoff), key=lambda row: row['published_at'], reverse=True)
    return recent, len(rows), 'some_accounts_failed' if empty else None


async def read_browser(source, max_age_hours=168):
    """Returns (rows, parsed_count, warning)."""
    if source.platform == 'reddit':
        return await read_reddit(source, max_age_hours)
    if source.id == 'instagram_accounts':
        return await read_instagram_accounts(source, max_age_hours)
    spec = BROWSER_SOURCES[source.id]
    rows = spec['parse'](await capture(spec['urls'], spec['markers'], spec['login'], scrolls=spec['scrolls'], html=spec['html']))
    return rows, len(rows), None
