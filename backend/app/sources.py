"""Deterministic readers for public, login-free sources.

Adapters: HTML boards through Agent Reach's documented Jina backend, public JSON
APIs fetched directly, RSS/Atom feeds, and signed-in social platforms (see social.py). Source failures never masquerade
as empty success.
"""
import asyncio
import functools
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import html
import ipaddress
from itertools import zip_longest
import re
import time
from urllib.parse import parse_qsl, quote, urlencode, urljoin, urlsplit, urlunsplit
from xml.etree import ElementTree
# Feeds and OPML files come from the network or the user: parse without DTDs or entity expansion.
from defusedxml import ElementTree as SafeElementTree
from bs4 import BeautifulSoup
import hashlib
import httpx
import json
from soupsieve import SelectorSyntaxError
from . import social
from .social import SocialError
from .cadence import output_days
from .tiers import feed_tier

PARSER_VERSION = 'jina-markdown-v1'
TRACKING = {'fbclid', 'gclid', 'msclkid', 'ref_src', 'ref_url'}

def canonical_url(url: str) -> str:
    parts = urlsplit(html.unescape(url.strip()))
    if parts.scheme not in ('http', 'https') or not parts.hostname or parts.username or parts.password:
        raise ValueError('invalid_source_url')
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if not k.lower().startswith('utm_') and k.lower() not in TRACKING]
    # Preserve scheme, path case, meaningful query parameters and query order.
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path or '/', urlencode(query), ''))

def public_host(host: str) -> None:
    """Feeds and lists are fetched by this machine: refuse loopback, private and local-only names. Raises ValueError."""
    host = (host or '').strip('[]').split('%')[0].lower()
    try:
        if not ipaddress.ip_address(host).is_global:
            raise ValueError('feed_url_not_public')
    except ValueError as exc:
        if str(exc) == 'feed_url_not_public' or host == 'localhost' or host.endswith(('.localhost', '.local', '.internal')) or '.' not in host:
            raise ValueError('feed_url_not_public')

def public_url(url: str) -> str:
    """A user-supplied feed or list address, canonical, on a public host. Raises ValueError (feed_url_not_public / invalid_feed_url)."""
    public_host(urlsplit(url).hostname or '')
    try:
        return canonical_url(url)
    except ValueError:
        raise ValueError('invalid_feed_url')

async def resolve(host: str, port: int) -> list[str]:
    return [info[4][0] for info in await asyncio.get_running_loop().getaddrinfo(host, port)]

async def resolved_public(request) -> None:
    """httpx request hook for user-supplied addresses: every hop, redirects included, must resolve to public addresses only."""
    try:
        public_host(request.url.host)
        if any(not ipaddress.ip_address(address.split('%')[0]).is_global for address in await resolve(request.url.host, request.url.port or 443)):
            raise ValueError('feed_url_not_public')
    except ValueError:
        raise UpstreamError('feed_url_not_public')
    except OSError:
        raise UpstreamError('source_unavailable')  # the name does not resolve

@dataclass
class Item:
    external_id: str
    url: str
    title: str
    rank: int
    metrics: dict
    published_at: str | None = None
    summary: str | None = None   # Source-provided description or excerpt, never model-written.
    byline: str | None = None    # Author, channel, node or site that published it.
    tier: str | None = None      # Feed/account tier when a multi-feed source tiers its entries (tiers.py).

@dataclass
class Batch:
    source_id: str
    board: str
    fetched_at: str
    items: list[Item]
    status: str
    error_code: str | None
    raw_count: int
    parser_version: str
    duration_ms: int
    upstream_fetched_at: str | None = None
    warning: str | None = None
    validators: dict = field(default_factory=dict)  # feed URL -> validator to save with the ingest
    unchanged: int = 0  # feeds that answered 304 Not Modified

def clean_text(text: str | None, limit: int = 400) -> str | None:
    """Plain text from HTML/Markdown snippets, cut at a sentence boundary when possible."""
    if not text:
        return None
    text = re.sub(r'<[^>]+>', ' ', text)
    text = re.sub(r'!\[[^\]]*\]\([^)]*\)', ' ', text)
    text = re.sub(r'\[([^\]]*)\]\([^)]*\)', r'\1', text)
    text = re.sub(r'\s+', ' ', html.unescape(text).replace('​', '')).strip(' -–—|')
    if not text or text in ('-', '…'):
        return None
    if len(text) <= limit:
        return text
    cut = text[:limit]
    stop = max(cut.rfind(mark) for mark in '。！？.!?')
    return cut[:stop + 1] if stop > limit * 0.5 else cut.rstrip() + '…'

def segments(pattern: str, text: str, flags=0):
    """Each record match with the text up to the next record (its details)."""
    matches = list(re.finditer(pattern, text, flags))
    for i, match in enumerate(matches):
        yield match, text[match.end():matches[i + 1].start() if i + 1 < len(matches) else len(text)]

def number(text: str) -> int:
    return int(text.replace(',', ''))

def parse_board(source_id: str, text: str) -> list[Item]:
    items = []
    if source_id == 'github_trending':
        for match, rest in segments(r'^## \[([^\]]+)\]\((https://github\.com/[^/\s)]+/[^/\s)?]+)\)', text, re.M):
            title, url = match.groups()
            description, language, metrics = None, None, {}
            for line in (l.strip() for l in rest.split('\n') if l.strip()):
                if '/stargazers)' in line:
                    language = re.match(r'([^\[]*)', line).group(1).strip() or None
                    break
                if description is None and not line.startswith(('[', '!')):
                    description = line
            for key, pattern in (('stars', r'\[([\d,]+)\]\(https://github\.com/[^)]+/stargazers\)'), ('forks', r'\[([\d,]+)\]\(https://github\.com/[^)]+/forks\)'), ('stars_today', r'([\d,]+) stars today')):
                found = re.search(pattern, rest)
                if found:
                    metrics[key] = number(found.group(1))
            items.append(Item(external_id=urlsplit(url).path.strip('/'), url=canonical_url(url), title=html.unescape(title.strip()), rank=len(items)+1,
                              metrics=metrics, summary=clean_text(description), byline=language))
    elif source_id == 'hn_top':
        for match, rest in segments(r'(\d+)\.\[\]\([^)]*vote\?id=(\d+)[^)]*\)\[([^\]]+)\]\((https?://[^\s)]+)\)', text):
            rank, external_id, title, url = match.groups()
            metrics = {}
            points = re.search(r'(\d+) points? by', rest)
            comments = re.search(r'\[(\d+)\s+comments?\]', rest)
            if points:
                metrics['points'] = int(points.group(1))
            if comments:
                metrics['comments'] = int(comments.group(1))
            site = re.search(r'\(\[([^\]]+)\]\(https://news\.ycombinator\.com/from', rest[:300])
            items.append(Item(external_id=external_id, url=canonical_url(url), title=html.unescape(title.strip()), rank=int(rank), metrics=metrics, byline=site.group(1) if site else None))
    else:
        raise ValueError('unknown_adapter')
    return items

def parse_github_trending_html(text: str) -> list[Item]:
    """Direct HTML parser for https://github.com/trending (avoids Jina Reader 403)."""
    soup = BeautifulSoup(text, 'html.parser')
    items = []
    for row in soup.select('article.Box-row'):
        link = row.select_one('h2 a[href]')
        if link is None:
            continue
        href = (link.get('href') or '').strip()
        parts = [p for p in href.split('/') if p]
        if len(parts) != 2:
            continue
        external_id = '/'.join(parts)
        url = canonical_url(f'https://github.com/{external_id}')
        title = re.sub(r'\s+', ' ', link.get_text(' ', strip=True)).strip() or external_id
        desc = row.select_one('p')
        lang = row.select_one('[itemprop="programmingLanguage"]')
        metrics = {}
        stars = row.select_one('a[href$="/stargazers"]')
        forks = row.select_one('a[href$="/forks"]')
        today = row.select_one('span.d-inline-block.float-sm-right')
        if stars:
            m = re.search(r'([\d,]+)', stars.get_text())
            if m:
                metrics['stars'] = number(m.group(1))
        if forks:
            m = re.search(r'([\d,]+)', forks.get_text())
            if m:
                metrics['forks'] = number(m.group(1))
        if today:
            m = re.search(r'([\d,]+)\s+stars?\s+today', today.get_text(), re.I)
            if m:
                metrics['stars_today'] = number(m.group(1))
        items.append(Item(
            external_id=external_id,
            url=url,
            title=html.unescape(title),
            rank=len(items) + 1,
            metrics=metrics,
            summary=clean_text(desc.get_text(' ', strip=True)) if desc else None,
            byline=lang.get_text(' ', strip=True) or None if lang else None,
        ))
    return items

def article_excerpt(markdown: str, limit: int = 400) -> str | None:
    """Leading prose paragraphs of a Jina-rendered page, skipping navigation, headings and link lists."""
    body = markdown.split('Markdown Content:', 1)[-1]
    picked = []
    for block in re.split(r'\n\s*\n', body):
        block = block.strip()
        if not block or block.startswith(('#', '!', '|', '*', '-', '>', '```', '[', '=')):
            continue
        plain = clean_text(block, 10_000) or ''
        links = len(re.findall(r'\]\(', block))
        if len(plain) < 60 or links * 40 > len(plain):
            continue
        picked.append(plain)
        if sum(map(len, picked)) >= limit:
            break
    return clean_text(' '.join(picked), limit) if picked else None

def readme_excerpt(readme: str, limit: int = 400) -> str | None:
    if readme.startswith('---'):
        readme = readme.split('---', 2)[-1]  # YAML front matter
    readme = re.sub(r'<[^>]+>', '\n', readme)
    return article_excerpt(readme, limit)

ENRICHED_PLATFORMS = {'hackernews', 'huggingface', 'rss', 'reddit', 'web'}

def reddit_hosted(url: str) -> bool:
    host = urlsplit(url).hostname or ''
    return host in ('reddit.com', 'redd.it') or host.endswith(('.reddit.com', '.redd.it'))

# Consecutive Jina failures after which the rest of this pass reads article pages directly (rate limit: at once).
JINA_TRIP = 3

def html_excerpt(page: str, limit: int = 400) -> str | None:
    """Leading prose of an article page read directly (no Jina): paragraphs of the article body, else its meta description."""
    soup = BeautifulSoup(page, 'html.parser')
    for tag in soup(['script', 'style', 'noscript', 'nav', 'header', 'footer', 'aside', 'form']):
        tag.decompose()
    picked = []
    for p in (soup.find('article') or soup.find('main') or soup.body or soup).find_all('p'):
        plain = clean_text(p.get_text(' ', strip=True), 10_000) or ''
        if len(plain) < 60:
            continue
        picked.append(plain)
        if sum(map(len, picked)) >= limit:
            break
    if picked:
        return clean_text(' '.join(picked), limit)
    meta = soup.find('meta', attrs={'property': 'og:description'}) or soup.find('meta', attrs={'name': 'description'})
    return clean_text(meta.get('content'), limit) if meta and meta.get('content') else None

async def enrich(platform: str, items: list[Item], cap: int = 30, reader: str = 'jina') -> int:
    """Fill summaries for boards that list titles only. Best effort: a failed read keeps the item title-only.

    reader: 'jina' (Jina Reader, falling back to a direct read when it is limited or down), 'direct' (never sends
    article addresses to a third party) or 'off'. Direct reads go to addresses that came from the network, so
    every hop must stay on public hosts (resolved_public).
    """
    if reader == 'off':
        return 0
    # Anonymous Jina reads of reddit.com are blocked; only articles that Reddit posts link to are worth a try.
    targets = [item for item in items if not item.summary and not (platform == 'reddit' and reddit_hosted(item.url))][:cap]
    semaphore = asyncio.Semaphore(3)
    jina = {'on': reader == 'jina', 'failures': 0}
    async def article(client, direct, url):
        if jina['on']:
            try:
                text = (await get(client, 'https://r.jina.ai/' + url)).text
                jina['failures'] = 0
                return article_excerpt(text)
            except (UpstreamError, httpx.HTTPError) as exc:
                jina['failures'] += 1
                if jina['failures'] >= JINA_TRIP or (isinstance(exc, UpstreamError) and exc.code == 'rate_limited'):
                    jina['on'] = False
        response = await get(direct, url)
        if 'html' not in response.headers.get('content-type', 'text/html'):
            return None
        return html_excerpt(response.text)
    async def one(client, direct, item):
        async with semaphore:
            try:
                if platform == 'huggingface':
                    item.summary = readme_excerpt((await get(client, f'https://huggingface.co/{item.external_id}/raw/main/README.md')).text)
                else:
                    item.summary = await article(client, direct, item.url)
            except (UpstreamError, httpx.HTTPError, ValueError):
                pass
    async with httpx.AsyncClient(timeout=30, follow_redirects=True, headers=BROWSER_HEADERS) as client, \
            httpx.AsyncClient(timeout=20, follow_redirects=True, headers=BROWSER_HEADERS, event_hooks={'request': [resolved_public]}) as direct:
        await asyncio.gather(*(one(client, direct, item) for item in targets))
    return sum(1 for item in targets if item.summary)

# Boards that list no publication time; each entry's own API has it (HN submission time, GitHub repo creation time).
DATED_PLATFORMS = {'hackernews', 'github'}
ITEM_APIS = {'hackernews': 'https://hacker-news.firebaseio.com/v0/item/{}.json', 'github': 'https://api.github.com/repos/{}'}

def item_time(platform: str, data) -> str | None:
    """Trusted publication time from an item's own API response; None when it has none."""
    if not isinstance(data, dict):
        return None
    if platform == 'hackernews':
        return epoch_iso(data.get('time'))
    if platform == 'github':
        return feed_time(data.get('created_at'))
    return None

async def date_items(platform: str, items: list[Item], cap: int = 30) -> int:
    """Fill published_at for undated items (旧文不刷屏). Best effort: a failed read leaves the item undated."""
    targets = [item for item in items if not item.published_at][:cap]
    semaphore = asyncio.Semaphore(3)
    async def one(client, item):
        async with semaphore:
            try:
                item.published_at = item_time(platform, (await get(client, ITEM_APIS[platform].format(item.external_id))).json())
            except (UpstreamError, httpx.HTTPError, ValueError, TypeError):
                pass
    async with httpx.AsyncClient(timeout=20, follow_redirects=True, headers=BROWSER_HEADERS) as client:
        await asyncio.gather(*(one(client, item) for item in targets))
    return sum(1 for item in targets if item.published_at)

def epoch_iso(value) -> str | None:
    return datetime.fromtimestamp(int(value), timezone.utc).isoformat() if value else None

def chinese_number(text: str) -> int | None:
    # Zhihu heat strings such as "895 万热度"; unknown formats stay unknown.
    match = re.search(r'([\d.]+)\s*(万|亿)?', text or '')
    if not match:
        return None
    return round(float(match.group(1)) * {'万': 10_000, '亿': 100_000_000}.get(match.group(2), 1))

def bili_rows(data) -> list[dict]:
    """Bilibili video lists (popular, rankings) share one item shape."""
    if data['code'] in (-352, -412):
        raise UpstreamError('rate_limited')  # Bilibili risk control
    if data['code'] != 0:
        raise UpstreamError('source_unavailable')
    return [dict(external_id=v['bvid'], url=f"https://www.bilibili.com/video/{v['bvid']}", title=v['title'].strip(),
                 metrics={k: v['stat'][k] for k in ('view', 'like', 'reply', 'danmaku', 'coin', 'favorite', 'share') if k in v['stat']}, published_at=epoch_iso(v.get('pubdate')),
                 summary=clean_text(v.get('desc')), byline=' · '.join(filter(None, [v.get('owner', {}).get('name'), v.get('tname')])) or None)
            for v in data['data']['list']]

_WBI_MIXIN_TAB = (
    46, 47, 18, 2, 53, 8, 23, 32, 15, 50, 10, 31, 58, 3, 45, 35,
    27, 43, 5, 49, 33, 9, 42, 19, 29, 28, 14, 39, 12, 38, 41, 13,
    37, 48, 7, 16, 24, 55, 40, 61, 26, 17, 0, 1, 52, 59, 25, 46,
    30, 60, 51, 34, 4, 21, 56, 16, 6, 22, 57, 11, 44, 20, 36, 54,
)

def wbi_sign(params: dict, img_key: str, sub_key: str, now_ts: int | None = None) -> dict:
    """Sign query parameters with Bilibili's WBI img/sub keys (anonymous public API)."""
    orig = img_key + sub_key
    mixin = functools.reduce(lambda s, i: s + orig[i], _WBI_MIXIN_TAB, '')[:32]
    signed = {k: v for k, v in params.items()}
    signed['wts'] = int(time.time()) if now_ts is None else int(now_ts)
    query = urlencode(sorted((k, re.sub(r"[!'()*]", '', str(v))) for k, v in signed.items()))
    signed['w_rid'] = hashlib.md5((query + mixin).encode('utf-8')).hexdigest()
    return signed

async def fetch_bili_wbi_ranking(client, rid: int = 36) -> list[Item]:
    nav = (await get(client, 'https://api.bilibili.com/x/web-interface/nav', headers={'Referer': 'https://www.bilibili.com/'})).json()
    wbi = (nav.get('data') or {}).get('wbi_img') or {}
    img_key = wbi['img_url'].rsplit('/', 1)[-1].split('.', 1)[0]
    sub_key = wbi['sub_url'].rsplit('/', 1)[-1].split('.', 1)[0]
    params = wbi_sign({'rid': rid, 'type': 'all'}, img_key, sub_key)
    resp = checked(await client.get('https://api.bilibili.com/x/web-interface/ranking/v2', params=params,
                                    headers={'Referer': 'https://www.bilibili.com/v/popular/rank/knowledge'}))
    return [Item(rank=i + 1, **row) for i, row in enumerate(bili_rows(resp.json()))]

def parse_json(source_id: str, data) -> list[Item]:
    """Raises KeyError/TypeError/ValueError on an unexpected shape (reported as parse_failed)."""
    if source_id == 'bilibili_popular':
        return [Item(rank=i + 1, **row) for i, row in enumerate(bili_rows(data))]
    if source_id == 'bilibili_hotword':
        return [Item(external_id=w['keyword'], url='https://search.bilibili.com/all?keyword=' + quote(w['keyword']), title=(w.get('show_name') or w['keyword']).strip(),
                     rank=i + 1, metrics={'heat': w['heat_score']} if w.get('heat_score') else {}, byline='B站热搜')
                for i, w in enumerate(data['list'])]
    if source_id == 'douyin_hot':
        return [Item(external_id=str(w.get('sentence_id') or w['word']), url=f"https://www.douyin.com/hot/{w['sentence_id']}" if w.get('sentence_id') else 'https://www.douyin.com/search/' + quote(w['word']),
                     title=w['word'].strip(), rank=i + 1, metrics={k: w[k] for k in ('hot_value', 'video_count') if isinstance(w.get(k), int)}, byline='抖音热榜')
                for i, w in enumerate(data['data']['word_list'])]
    if source_id == 'toutiao_hot':
        return [Item(external_id=t['ClusterIdStr'], url=f"https://www.toutiao.com/trending/{t['ClusterIdStr']}/", title=t['Title'].strip(), rank=i + 1,
                     metrics={'heat': int(t['HotValue'])} if str(t.get('HotValue', '')).isdigit() else {}, byline='今日头条热榜')
                for i, t in enumerate(data['data'])]
    if source_id == 'baidu_hot':
        rows = [row for row in data['data']['cards'][0]['content'][0]['content'] if not row.get('isTop')]  # the pinned row is not ranked by heat
        return [Item(external_id=row['word'], url=canonical_url(row['url']), title=row['word'].strip(), rank=i + 1, metrics={}, byline='百度热搜')
                for i, row in enumerate(rows)]
    if source_id == 'juejin_hot':
        items = []
        for row in data['data']:
            content, counter = row['content'], row.get('content_counter') or {}
            items.append(Item(external_id=content['content_id'], url=f"https://juejin.cn/post/{content['content_id']}", title=content['title'].strip(), rank=len(items) + 1,
                              metrics={k: counter[k] for k in ('view', 'like', 'collect', 'comment_count') if isinstance(counter.get(k), int)},
                              summary=clean_text(content.get('brief')), byline=(row.get('author') or {}).get('name')))
        return items
    if source_id == 'hf_trending':
        items = []
        for model in data:
            size = (model.get('safetensors') or {}).get('total')
            size_label = f'{size / 1e9:.0f}B' if size and size >= 1e9 else f'{size / 1e6:.0f}M' if size else None
            items.append(Item(external_id=model['id'], url=f"https://huggingface.co/{model['id']}", title=model['id'], rank=len(items)+1,
                              metrics={k: model[k] for k in ('likes', 'downloads', 'trendingScore') if k in model}, published_at=feed_time(model.get('createdAt')),
                              byline=' · '.join(filter(None, [model.get('pipeline_tag'), size_label])) or None))
        return items
    if source_id == 'hf_papers':
        # Daily papers lists the last few days' picks; the community's upvotes rank them.
        rows = sorted(data, key=lambda row: int(row['paper'].get('upvotes') or 0), reverse=True)[:30]
        return [Item(external_id=row['paper']['id'], url=f"https://huggingface.co/papers/{row['paper']['id']}", title=(row.get('title') or row['paper']['title']).strip(),
                     rank=i + 1, metrics={'upvotes': int(row['paper'].get('upvotes') or 0), 'comments': int(row.get('numComments') or 0)},
                     published_at=feed_time(row['paper'].get('submittedOnDailyAt') or row.get('publishedAt')),
                     summary=clean_text(row['paper'].get('summary') or row.get('summary')), byline='HF 每日论文')
                for i, row in enumerate(rows)]
    if source_id == 'v2ex_hot':
        return [Item(external_id=str(t['id']), url=canonical_url(t['url']), title=t['title'].strip(), rank=i+1,
                     metrics={'replies': t['replies']}, published_at=epoch_iso(t.get('created')),
                     summary=clean_text(t.get('content')), byline=(t.get('node') or {}).get('title'))
                for i, t in enumerate(data)]
    if source_id == 'zhihu_hot':
        items = []
        for row in data['data']:
            target = row['target']
            if target.get('type') != 'question':
                continue  # Ads and non-question cards have no stable public page.
            heat = chinese_number(row.get('detail_text', ''))
            metrics = {'answers': target.get('answer_count'), 'followers': target.get('follower_count')}
            if heat is not None:
                metrics['heat'] = heat
            items.append(Item(external_id=str(target['id']), url=f"https://www.zhihu.com/question/{target['id']}", title=target['title'].strip(), rank=len(items)+1,
                              metrics=metrics, published_at=epoch_iso(target.get('created')), summary=clean_text(target.get('excerpt'))))
        return items
    raise ValueError('unknown_adapter')

ATOM = '{http://www.w3.org/2005/Atom}'
YT = '{http://www.youtube.com/xml/schemas/2015}'
MEDIA = '{http://search.yahoo.com/mrss/}'

def feed_time(text: str | None) -> str | None:
    if not text:
        return None
    text = text.strip()
    try:
        moment = datetime.fromisoformat(text.replace('Z', '+00:00'))
    except ValueError:
        moment = parsedate_to_datetime(text)  # RSS 2.0 RFC 822 dates
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc).isoformat()

def parse_feed(platform: str, text: str) -> list[Item]:
    """RSS 2.0 or Atom entries, newest first. Ranks are recency order, not popularity."""
    root = SafeElementTree.fromstring(text)
    feed_title = (root.findtext(ATOM + 'title') or root.findtext('channel/title') or '').strip() or None
    items = []
    for entry in root.iter(ATOM + 'entry'):
        link = next((l.get('href') for l in entry.findall(ATOM + 'link') if l.get('rel', 'alternate') == 'alternate'), None)
        if not link:
            continue
        if platform == 'reddit':
            items.append(reddit_entry(entry, link))
            continue
        video = entry.findtext(YT + 'videoId')
        stats = entry.find(f'{MEDIA}group/{MEDIA}community/{MEDIA}statistics')
        items.append(Item(external_id=video or entry.findtext(ATOM + 'id') or link, url=canonical_url(link), title=(entry.findtext(ATOM + 'title') or '').strip(), rank=0,
                          metrics={'views': int(stats.get('views'))} if stats is not None and stats.get('views') else {},
                          published_at=feed_time(entry.findtext(ATOM + 'published') or entry.findtext(ATOM + 'updated')),
                          summary=clean_text(entry.findtext(f'{MEDIA}group/{MEDIA}description') or entry.findtext(ATOM + 'summary') or entry.findtext(ATOM + 'content')),
                          byline=(entry.findtext(f'{ATOM}author/{ATOM}name') or feed_title)))
    for entry in root.iter('item'):
        link = (entry.findtext('link') or '').strip()
        if not link:
            continue
        items.append(Item(external_id=(entry.findtext('guid') or link).strip(), url=canonical_url(link), title=html.unescape((entry.findtext('title') or '').strip()), rank=0,
                          metrics={}, published_at=feed_time(entry.findtext('pubDate')),
                          summary=clean_text(entry.findtext('description') or entry.findtext('{http://purl.org/rss/1.0/modules/content/}encoded')), byline=feed_title))
    items = [item for item in items if item.title and item.external_id]
    if platform != 'reddit':  # Reddit feeds are already in "hot" order, which is the signal.
        items.sort(key=lambda item: item.published_at or '', reverse=True)
    return items

def reddit_entry(entry, permalink: str) -> Item:
    """A Reddit RSS post: self text as summary; link posts point at the linked article so they merge with other platforms."""
    content = entry.findtext(ATOM + 'content') or ''
    body = re.search(r'<div class="md">(.*?)</div>\s*<!-- SC_ON -->', content, re.S)
    linked = re.search(r'<a href="([^"]+)">\[link\]</a>', content)
    url = html.unescape(linked.group(1)) if linked else permalink
    if reddit_hosted(url) or urlsplit(url).scheme != 'https':
        url = permalink  # Images, videos and galleries hosted by Reddit: the discussion is the resource.
    category = entry.find(ATOM + 'category')
    author = (entry.findtext(f'{ATOM}author/{ATOM}name') or '').strip().lstrip('/') or None
    return Item(external_id=(entry.findtext(ATOM + 'id') or permalink).strip(), url=canonical_url(url), title=html.unescape((entry.findtext(ATOM + 'title') or '').strip()), rank=0,
                metrics={}, published_at=feed_time(entry.findtext(ATOM + 'published') or entry.findtext(ATOM + 'updated')),
                summary=clean_text(body.group(1)) if body else None,
                byline=' · '.join(filter(None, [category.get('label') if category is not None else None, author])) or None)

# 网页列表 (web_list): sites without a feed, read straight from their list page with CSS selectors.
# Settings follow KKKKhazix/AIHOT docs/sources.md "web_list" (MIT License, Copyright (c) 2026 数字生命卡兹克):
# itemSelector picks each entry, link/title/date selectors look inside it (or match the entry itself),
# dates are read from datetime, content, title and then the text, URL prefixes filter what is kept.
# Plain HTML only: no JavaScript and no Jina, so content a page renders in the browser is not there.
WEB_LIST_KEYS = ('itemSelector', 'linkSelector', 'titleSelector', 'publishedAtSelector', 'summarySelector',
                 'allowUrlPrefixes', 'denyUrlPrefixes', 'baseUrl', 'publishedAtUtcOffset')
MONTH_FORMATS = ('%b %d, %Y', '%B %d, %Y', '%d %b %Y', '%d %B %Y', '%b %d %Y', '%B %d %Y', '%b. %d, %Y')

def list_hash(entry: dict) -> str:
    """Digest of the settings that change what a list page parses to (not its name or tier)."""
    return hashlib.sha256(json.dumps({k: entry.get(k) for k in WEB_LIST_KEYS}, sort_keys=True).encode()).hexdigest()[:16]

def list_date(text: str | None, utc_offset: str | None = None) -> str | None:
    """A publication date from a list page: ISO or RFC 822 times, 'Oct 14, 2026', '2026年10月14日', '2026-10-14'.

    A bare date reads as UTC midnight; a time without a zone uses utc_offset (default +08:00, as AIHOT).
    Anything else (version numbers, a month without a day, impossible days) is no date.
    """
    text = re.sub(r'\s+', ' ', (text or '').strip())
    if not text or len(text) > 80:
        return None
    offset = timezone.utc
    zone = re.fullmatch(r'([+-])(\d{2}):?(\d{2})', utc_offset or '+08:00')
    if zone:
        offset = timezone((1 if zone.group(1) == '+' else -1) * timedelta(hours=int(zone.group(2)), minutes=int(zone.group(3))))
    moment = None
    bare = re.fullmatch(r'(\d{4})[-/.年](\d{1,2})[-/.月](\d{1,2})日?', text)
    try:
        if bare:
            moment = datetime(*map(int, bare.groups()), tzinfo=timezone.utc)
        elif re.match(r'\d{4}-\d{2}-\d{2}[T ]\d', text):
            moment = datetime.fromisoformat(text.replace('Z', '+00:00'))
            moment = moment if moment.tzinfo else moment.replace(tzinfo=offset)
        elif re.search(r'\d{1,2}:\d{2}(:\d{2})? ([+-]\d{4}|GMT|UTC)$', text):
            moment = parsedate_to_datetime(text)
        else:
            for pattern in MONTH_FORMATS:
                try:
                    moment = datetime.strptime(text.replace('Sept', 'Sep'), pattern).replace(tzinfo=timezone.utc)
                    break
                except ValueError:
                    continue
    except (ValueError, TypeError, IndexError):
        return None
    return moment.astimezone(timezone.utc).isoformat() if moment else None

def _within(node, selector):
    """First match of a selector inside an entry, or the entry itself when it matches."""
    if not selector:
        return None
    return node if node.css.match(selector) else node.select_one(selector)

def _allowed(url: str, entry: dict) -> bool:
    """URL prefix rules; the scheme is ignored, as in AIHOT."""
    https = lambda u: re.sub(r'^http://', 'https://', u, flags=re.I)
    target = https(url)
    if any(target.startswith(https(p)) for p in entry.get('denyUrlPrefixes') or []):
        return False
    allow = entry.get('allowUrlPrefixes') or []
    return not allow or any(target.startswith(https(p)) for p in allow)

def parse_web_list(text: str, final_url: str, entry: dict) -> list[Item]:
    """Entries of a list page in page order (read_feeds sorts the dated ones newest first)."""
    soup = BeautifulSoup(text, 'html.parser')
    base = entry.get('baseUrl') or final_url
    listing = urlsplit(final_url)
    items, seen = [], set()
    for node in soup.select(entry['itemSelector']):
        link = _within(node, entry.get('linkSelector')) or (node if node.name == 'a' else node.find('a', href=True))
        href = link.get('href') if link else None
        if not href:
            continue
        url = urljoin(base, href.strip())
        parts = urlsplit(url)
        if parts.scheme not in ('http', 'https') or (parts.netloc, parts.path.rstrip('/')) == (listing.netloc, listing.path.rstrip('/')):
            continue  # not a web page, or a link back to the list itself
        if parts.scheme == 'http' and listing.scheme == 'https' and parts.netloc == listing.netloc:
            url = 'https' + url[4:]
        if not _allowed(url, entry):
            continue
        url = canonical_url(url)
        if url in seen:
            continue
        title_node = _within(node, entry.get('titleSelector')) or link
        title = re.sub(r'\s+', ' ', title_node.get_text(' ', strip=True)).strip() or (link.get('title') or '').strip()
        if not title:
            continue
        published = None
        date_node = _within(node, entry.get('publishedAtSelector'))
        if date_node is not None:
            for value in (date_node.get('datetime'), date_node.get('content'), date_node.get('title'), date_node.get_text(' ', strip=True)):
                published = list_date(value, entry.get('publishedAtUtcOffset'))
                if published:
                    break
        summary_node = _within(node, entry.get('summarySelector'))
        seen.add(url)
        items.append(Item(external_id=url, url=url, title=title[:300], rank=0, metrics={}, published_at=published,
                          summary=clean_text(summary_node.get_text(' ', strip=True)) if summary_node is not None else None,
                          byline=entry.get('name') or listing.netloc))
    return items

class UpstreamError(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__(code)

ADAPTERS = {'hackernews': 'jina', 'github': 'html', 'huggingface': 'json', 'bilibili': 'json', 'v2ex': 'json', 'zhihu': 'json', 'youtube': 'feed', 'rss': 'feed', 'reddit': 'browser', 'web': 'feed',
            'x': 'xapi', 'instagram': 'browser', 'facebook': 'browser', 'tiktok': 'browser',
            'weibo': 'browser', 'douyin': 'json', 'toutiao': 'json', 'baidu': 'json', 'juejin': 'json'}
# Per-source exceptions: Bilibili rankings use WBI-signed public JSON (no headless browser needed).
SOURCE_ADAPTERS = {'bilibili_rank': 'bili_wbi'}
JSON_HEADERS = {'douyin_hot': {'Referer': 'https://www.douyin.com/'}}
PARSER_VERSIONS = {'jina': PARSER_VERSION, 'html': 'html-v1', 'json': 'json-api-v1', 'bili_wbi': 'bili-wbi-v1', 'feed': 'feed-v1', 'xapi': 'twitter-cli-v1', 'browser': 'headless-chrome-v1'}
REDDIT_GAP_SECONDS = 61  # Anonymous Reddit feeds allow one request per minute (x-ratelimit-reset), then 429.
BROWSER_HEADERS = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36 PulseRadar/0.1'}

def feed_urls(source) -> list[str]:
    config = source.config_json or {}
    if source.platform == 'youtube':
        return [f"https://www.youtube.com/feeds/videos.xml?channel_id={channel['id']}" for channel in config.get('channels', [])]
    if source.platform == 'reddit':
        # One combined "r/a+b+c" feed (hot order across them) keeps the request count at one or two.
        names = [sub['name'] for sub in config.get('subreddits', [])]
        picked = [name for name in names if name.lower() not in ('popular', 'all')]
        urls = [f'https://www.reddit.com/r/{name.lower()}/.rss' for name in names if name.lower() in ('popular', 'all')][:1]
        return urls + ([f"https://www.reddit.com/r/{'+'.join(picked)}/.rss?limit=50"] if picked else [])
    if source.platform == 'web':
        return [entry['url'] for entry in config.get('lists', [])]
    return [feed['url'] for feed in config.get('feeds', [])]

def feed_tiers(source) -> dict[str, str]:
    """Feed URL -> tier for sources that tier each feed (RSS feeds, YouTube channels)."""
    config = source.config_json or {}
    source_tier = getattr(source, 'tier', None) or 'T2'
    if source.platform == 'youtube':
        return {f"https://www.youtube.com/feeds/videos.xml?channel_id={c['id']}": feed_tier(c, source_tier) for c in config.get('channels', [])}
    if source.platform == 'rss':
        return {f['url']: feed_tier(f, source_tier) for f in config.get('feeds', [])}
    if source.platform == 'web':
        return {entry['url']: feed_tier(entry, source_tier) for entry in config.get('lists', [])}
    return {}

async def get(client, url, headers=None):
    return checked(await client.get(url, headers=headers))

def checked(response):
    if response.status_code == 429:
        raise UpstreamError('rate_limited')
    if response.status_code in (401, 403):
        raise UpstreamError('auth_required')
    if response.status_code != 200:
        raise UpstreamError('source_unavailable')
    if len(response.content) > 4_000_000:
        raise UpstreamError('payload_too_large')
    return response

async def conditional_get(client, url, previous=None, config_hash=''):
    """GET a feed with the validators of its last read (conditional request, after AIHOT sources/rss.ts).

    Returns (response, validator). response is None when the feed is unchanged: a 304 that landed on the
    same final URL as last time. A 304 after a redirect to somewhere else says nothing about this feed
    (ETags belong to one document), so the feed is read again without validators. Validators taken
    under other parsing settings (config_hash) are not sent.
    """
    if not previous or previous.get('config_hash', '') != config_hash:
        previous = None
    headers = {}
    if previous and previous.get('etag'):
        headers['If-None-Match'] = previous['etag']
    if previous and previous.get('last_modified'):
        headers['If-Modified-Since'] = previous['last_modified']
    response = await client.get(url, headers=headers or None)
    if response.status_code == 304 and headers:
        if str(response.url) == previous.get('response_url'):
            return None, {**previous, 'etag': response.headers.get('etag') or previous.get('etag'),
                          'last_modified': response.headers.get('last-modified') or previous.get('last_modified')}
        response = await client.get(url)
    checked(response)
    return response, {'etag': response.headers.get('etag'), 'last_modified': response.headers.get('last-modified'),
                      'response_url': str(response.url), 'config_hash': config_hash, 'changed': True}

@dataclass
class FeedRead:
    items: list[Item]       # recent entries, ranked
    raw_count: int          # entries parsed from feeds that returned content
    failed: int             # feeds that errored
    unchanged: int          # feeds that answered 304 (nothing new; neither a failure nor an empty board)
    validators: dict        # feed URL -> validator of this read, saved with the ingest (tasks.execute_scan)

async def read_feeds(client, source, max_age_hours, validators=None) -> FeedRead:
    """Reads every feed of a source. One broken feed doesn't sink the others."""
    urls = feed_urls(source)
    if not urls:
        raise UpstreamError('no_feeds_configured')
    reddit = source.platform == 'reddit'
    tiers = feed_tiers(source)
    validators = validators or {}
    fresh_validators = {}
    lists = {entry['url']: entry for entry in (source.config_json or {}).get('lists', [])} if source.platform == 'web' else {}
    semaphore = asyncio.Semaphore(1 if reddit else 4)
    async def one(url):
        async with semaphore:
            if reddit and url != urls[0]:
                await asyncio.sleep(REDDIT_GAP_SECONDS)
            try:
                settings = list_hash(lists[url]) if url in lists else ''
                try:
                    response, validator = await conditional_get(client, url, validators.get(url), settings)
                except UpstreamError as exc:
                    if not (reddit and exc.code == 'rate_limited'):
                        raise
                    await asyncio.sleep(REDDIT_GAP_SECONDS)  # The per-minute budget resets; one more try.
                    response, validator = await conditional_get(client, url, validators.get(url), settings)
                if response is None:
                    fresh_validators[url] = validator
                    return [], 'not_modified'
                parsed = parse_web_list(response.text, str(response.url), lists[url]) if url in lists else parse_feed(source.platform, response.text)
                for item in parsed:
                    item.tier = tiers.get(url)
                if parsed:
                    # The dated history the feed lists, for judging its own rhythm (cadence.py).
                    dated = [item.published_at[:10] for item in parsed if item.published_at]
                    fresh_validators[url] = {**validator, 'days': output_days(parsed), 'latest': max(dated) if dated else None}
                return parsed, None if parsed else 'source_layout_changed'
            except UpstreamError as exc:
                return [], exc.code
            except httpx.TimeoutException:
                return [], 'network_timeout'
            except httpx.HTTPError:
                return [], 'source_unavailable'
            except (ValueError, ElementTree.ParseError, SelectorSyntaxError):
                return [], 'parse_failed'
    results = await asyncio.gather(*(one(url) for url in urls))
    unchanged = sum(1 for _, error in results if error == 'not_modified')
    errors = [error for _, error in results if error and error != 'not_modified']
    entries = [item for parsed, _ in results for item in parsed]
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=max_age_hours)).isoformat()
    # Feeds list old posts too; only recent ones are news. An empty recent window is a valid result.
    fresh = lambda item: item.published_at and item.published_at >= cutoff
    if reddit:
        # Interleave subreddits by hot position so no single subreddit fills the board; a post seen twice keeps its first slot.
        seen, recent = set(), []
        for row in zip_longest(*(parsed for parsed, _ in results)):
            for item in row:
                if item and fresh(item) and item.external_id not in seen:
                    seen.add(item.external_id)
                    recent.append(item)
    else:
        recent = sorted(filter(fresh, entries), key=lambda item: item.published_at, reverse=True)
    for i, item in enumerate(recent):
        item.rank = i + 1
    if errors and len(errors) == len(urls):
        raise UpstreamError(errors[0])
    return FeedRead(recent, len(entries), len(errors), unchanged, fresh_validators)

async def fetch(source, limit=30, max_age_hours=48, validators=None) -> Batch:
    """validators: feed URL -> the last saved validator (feed sources only), for conditional requests."""
    start = time.monotonic()
    stamp = datetime.now(timezone.utc).isoformat()
    adapter = SOURCE_ADAPTERS.get(source.id) or ADAPTERS.get(source.platform)
    items, error, warning, raw_count = [], None, None, 0
    read = None
    try:
        # Feed and list addresses are user-supplied: every hop of a scan, redirects included, must stay on public hosts (as in preview).
        hooks = {'request': [resolved_public]} if adapter == 'feed' else {}
        async with httpx.AsyncClient(timeout=45, follow_redirects=adapter != 'jina', headers=BROWSER_HEADERS, event_hooks=hooks) as client:
            if adapter == 'jina':
                response = await get(client, 'https://r.jina.ai/' + source.url)
                # Jina's Published Time may be a document publication date, not a
                # retrieval time. Do not treat it as evidence of cache freshness.
                items = parse_board(source.id, response.text)
                raw_count = len(items)
            elif adapter == 'html':
                response = await get(client, source.url)
                items = parse_github_trending_html(response.text) if source.id == 'github_trending' else parse_board(source.id, response.text)
                raw_count = len(items)
            elif adapter == 'bili_wbi':
                items = await fetch_bili_wbi_ranking(client, rid=36)
                raw_count = len(items)
            elif adapter == 'json':
                items = parse_json(source.id, (await get(client, source.url, JSON_HEADERS.get(source.id))).json())
                raw_count = len(items)
            elif adapter == 'feed':
                read = await read_feeds(client, source, max_age_hours, validators)
                items, raw_count = read.items, read.raw_count
                if read.failed:
                    warning = 'some_feeds_failed'
            elif adapter in ('xapi', 'browser'):
                if adapter == 'xapi':
                    rows, warning = await social.read_x(source, max_age_hours)
                    raw_count = len(rows)
                else:
                    rows, raw_count, warning = await social.read_browser(source, max_age_hours)
                items = [Item(rank=i + 1, **{**row, 'url': canonical_url(row['url'])}) for i, row in enumerate(rows)]
                if source.id in ('instagram_accounts', 'x_accounts'):
                    accounts = {'@' + a['name'].lstrip('@').lower(): feed_tier(a, getattr(source, 'tier', None) or 'T2') for a in (source.config_json or {}).get('accounts', [])}
                    for item in items:
                        item.tier = accounts.get((item.byline or '').lower())
            else:
                raise ValueError('unknown_adapter')
        # Upstreams can list one entry twice (X trends did); one fetch run keeps one snapshot per signal.
        seen = set()
        items = [item for item in items if not (item.external_id in seen or seen.add(item.external_id))]
        # Feeds that answered 304 are "nothing new", not a page that parsed to nothing.
        if not raw_count and not (read and read.unchanged):
            error = 'source_layout_changed'
    except (UpstreamError, SocialError) as exc:
        error = exc.code
    except httpx.TimeoutException:
        error = 'network_timeout'
    except httpx.HTTPError:
        error = 'source_unavailable'
    except (ValueError, KeyError, TypeError, ElementTree.ParseError):
        error = 'parse_failed'
    status = 'failed' if error else 'partial' if warning else 'success'
    # A source that merges many feeds or accounts may keep more than the per-source default (config_json.max_items).
    limit = int((getattr(source, 'config_json', None) or {}).get('max_items') or limit)
    return Batch(source.id, source.board, stamp, items[:limit] if not error else [], status, error, raw_count, PARSER_VERSIONS.get(adapter, PARSER_VERSION), round((time.monotonic()-start)*1000), None, warning,
                 validators=read.validators if read and not error else {}, unchanged=read.unchanged if read else 0)

PREVIEW_ITEMS = 20

def feed_title(text: str) -> str | None:
    root = SafeElementTree.fromstring(text)
    return (root.findtext(ATOM + 'title') or root.findtext('channel/title') or '').strip() or None

async def preview(kind: str, url: str, max_age_hours: int, entry: dict | None = None) -> dict:
    """Read one feed or web list (entry: its settings) once, store nothing: what a scan would get (先预览再添加, after AIHOT).

    The address is user-supplied, so every hop must resolve to public addresses (resolved_public).
    Raises UpstreamError with the same codes a scan reports.
    """
    try:
        async with httpx.AsyncClient(timeout=25, follow_redirects=True, headers=BROWSER_HEADERS, event_hooks={'request': [resolved_public]}) as client:
            response = await get(client, url)
            if kind == 'web_list':
                entries = parse_web_list(response.text, str(response.url), entry)
                page = BeautifulSoup(response.text, 'html.parser').title
                title = page.get_text(strip=True) if page else None
                dated = [item for item in entries if item.published_at]
                entries = sorted(dated, key=lambda item: item.published_at, reverse=True) + [item for item in entries if not item.published_at]
            else:
                entries, title = parse_feed('rss', response.text), feed_title(response.text)
    except httpx.TimeoutException:
        raise UpstreamError('network_timeout')
    except httpx.HTTPError:
        raise UpstreamError('source_unavailable')
    except (ValueError, ElementTree.ParseError, SelectorSyntaxError):
        raise UpstreamError('parse_failed')
    if not entries:
        raise UpstreamError('source_layout_changed')
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=max_age_hours)).isoformat()
    in_window = lambda item: bool(item.published_at and item.published_at >= cutoff)
    return {'kind': kind, 'url': url, 'final_url': str(response.url), 'title': title, 'total': len(entries),
            'recent': sum(1 for item in entries if in_window(item)), 'window_hours': max_age_hours,
            'items': [{'title': item.title, 'url': item.url, 'published_at': item.published_at, 'summary': item.summary,
                       'byline': item.byline, 'in_window': in_window(item)} for item in entries[:PREVIEW_ITEMS]]}
