"""Sources and their settings: health, output rate, feed/list/account editing, preview, OPML."""
from datetime import datetime, timezone, timedelta
from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, func
from .db import Session
from .models import asdict, Source, Snapshot
from .settings import CONFIG

router = APIRouter()

FEED_PLATFORMS = ('rss', 'youtube', 'web')

def feed_health(s, source):
    """Each configured feed of a feed source with its update rhythm (cadence.py): ok, stale (可能断更) or unknown."""
    from .cadence import judge
    from .models import FeedState
    from .sources import feed_urls
    config = source.config_json or {}
    names = {f['url']: f.get('name') for f in config.get('feeds', []) + config.get('lists', [])}
    names.update({f"https://www.youtube.com/feeds/videos.xml?channel_id={c['id']}": c.get('name') for c in config.get('channels', [])})
    states = {row.url: row for row in s.scalars(select(FeedState).where(FeedState.source_id == source.id))}
    rows = []
    for url in feed_urls(source):
        state = states.get(url)
        rows.append({'url': url, 'name': names.get(url) or '', 'checked_at': state.checked_at if state else None,
                     'changed_at': state.changed_at if state else None, 'last_entry_day': state.last_entry_day if state else None,
                     **judge(state.output_days if state else None)})
    return rows

OUTPUT_DAYS = 7

def output_rates(s, at=None):
    """source id -> what it brought in over the last 7 days: entries it saw for the first time, and that per day.

    Display only (产出频率只显示): how often a source is fetched (min_interval_minutes) is never changed from this.
    A source observed for less than 7 days is averaged over the days it has been observed (at least one).
    """
    at = at or datetime.now(timezone.utc)
    cutoff = (at - timedelta(days=OUTPUT_DAYS)).isoformat()
    firsts = select(Snapshot.source_id, Snapshot.signal_id, func.min(Snapshot.observed_at).label('first')).group_by(Snapshot.source_id, Snapshot.signal_id).subquery()
    counts = dict(s.execute(select(firsts.c.source_id, func.count()).where(firsts.c.first >= cutoff).group_by(firsts.c.source_id)).all())
    since = dict(s.execute(select(Snapshot.source_id, func.min(Snapshot.observed_at)).group_by(Snapshot.source_id)).all())
    rates = {}
    for source_id, first in since.items():
        observed = min(OUTPUT_DAYS, max(1.0, (at - datetime.fromisoformat(first)).total_seconds() / 86400))
        count = counts.get(source_id, 0)
        rates[source_id] = {'count': count, 'per_day': round(count / observed, 1), 'days': OUTPUT_DAYS, 'observed_days': round(observed, 1)}
    return rates

@router.get('/api/sources')
def sources():
    with Session() as s:
        rates = output_rates(s)
        empty = {'count': 0, 'per_day': 0.0, 'days': OUTPUT_DAYS, 'observed_days': 0}
        return [{**asdict(source), 'output_7d': rates.get(source.id, empty), **({'feed_health': feed_health(s, source)} if source.platform in FEED_PLATFORMS else {})}
                for source in s.scalars(select(Source).order_by(Source.id))]

from .tiers import TIER_PATTERN, feed_tier

# A feed, channel or account can be official (T1/T1_5) or not (T2); hot lists are whole sources.
ENTRY_TIER = '^(T1|T1_5|T2)$'

class Channel(BaseModel):
    id: str = Field(pattern=r'^UC[\w-]{22}$')
    name: str = Field(default='', max_length=100)
    tier: str | None = Field(default=None, pattern=ENTRY_TIER)

class Feed(BaseModel):
    url: str = Field(pattern=r'^https://', max_length=500)
    name: str = Field(default='', max_length=100)
    tier: str | None = Field(default=None, pattern=ENTRY_TIER)

class Subreddit(BaseModel):
    name: str = Field(pattern=r'^[A-Za-z0-9_]{2,21}$')

class InstagramAccount(BaseModel):
    name: str = Field(pattern=r'^[A-Za-z0-9._]{1,30}$')
    tier: str | None = Field(default=None, pattern=ENTRY_TIER)

class WebList(BaseModel):
    """A list page read with CSS selectors (sources.parse_web_list; settings after AIHOT web_list). Unknown keys are refused."""
    model_config = ConfigDict(extra='forbid')
    url: str = Field(pattern=r'^https://', max_length=500)
    name: str = Field(default='', max_length=100)
    tier: str | None = Field(default=None, pattern=ENTRY_TIER)
    itemSelector: str = Field(min_length=1, max_length=300)
    linkSelector: str | None = Field(default=None, max_length=300)
    titleSelector: str | None = Field(default=None, max_length=300)
    publishedAtSelector: str | None = Field(default=None, max_length=300)
    summarySelector: str | None = Field(default=None, max_length=300)
    allowUrlPrefixes: list[str] = Field(default_factory=list, max_length=10)
    denyUrlPrefixes: list[str] = Field(default_factory=list, max_length=10)
    baseUrl: str | None = Field(default=None, pattern=r'^https?://', max_length=500)
    publishedAtUtcOffset: str | None = Field(default=None, pattern=r'^[+-]\d{2}:\d{2}$')

def web_list_config(entry: WebList) -> dict:
    """Validated settings as stored: public URL, selectors that compile, empty fields dropped."""
    import soupsieve
    data = entry.model_dump(exclude_none=True)
    data['url'] = public_feed_url(entry.url)
    for key in ('itemSelector', 'linkSelector', 'titleSelector', 'publishedAtSelector', 'summarySelector'):
        if data.get(key, '').strip() == '':
            data.pop(key, None)
            continue
        data[key] = data[key].strip()
        try:
            soupsieve.compile(data[key])
        except soupsieve.SelectorSyntaxError:
            raise HTTPException(400, 'invalid_selector')
    if 'itemSelector' not in data:
        raise HTTPException(400, 'invalid_selector')
    for key in ('allowUrlPrefixes', 'denyUrlPrefixes'):
        data[key] = [p.strip() for p in data.get(key, []) if p.strip()]
        if not data[key]:
            data.pop(key)
    data['tier'] = entry.tier or feed_tier({'url': data['url']}, 'T2')
    return data

class SourcePatch(BaseModel):
    enabled: bool | None = None
    tier: str | None = Field(default=None, pattern=TIER_PATTERN)
    min_interval_minutes: int | None = Field(default=None, ge=30, le=1440)
    channels: list[Channel] | None = Field(default=None, max_length=50)
    feeds: list[Feed] | None = Field(default=None, max_length=50)
    # Combined six to an r/a+b+c listing; a long mix lets the biggest subreddits crowd out the rest.
    subreddits: list[Subreddit] | None = Field(default=None, max_length=24)
    # Instagram: each account is one page load in the shared headless browser (~15 s), so at most 10. X: two API calls each, at most 20.
    accounts: list[InstagramAccount] | None = Field(default=None, max_length=20)
    lists: list[WebList] | None = Field(default=None, max_length=20)

def public_feed_url(url):
    # Feeds are fetched directly by the backend: refuse local and private targets.
    from .sources import public_url
    try:
        return public_url(url)
    except ValueError as exc:
        raise HTTPException(400, str(exc))

class PreviewInput(BaseModel):
    kind: str = Field(pattern='^(rss|web_list)$')
    url: str | None = Field(default=None, pattern=r'^https://', max_length=500)
    list: WebList | None = None  # web_list: the settings being tried; its url is the page

@router.post('/api/sources/preview')
async def source_preview(data: PreviewInput):
    """Fetch one feed once and show what a scan would get; nothing is stored. Private addresses are refused, redirects included."""
    from .sources import preview, UpstreamError
    if data.kind == 'web_list':
        if not data.list:
            raise HTTPException(400, 'list_required')
        entry = web_list_config(data.list)
        url = entry['url']
    else:
        if not data.url:
            raise HTTPException(400, 'url_required')
        entry, url = None, public_feed_url(data.url)
    try:
        return await preview(data.kind, url, CONFIG['scanning']['max_age_hours'], entry)
    except UpstreamError as exc:
        raise HTTPException(400 if exc.code == 'feed_url_not_public' else 502, exc.code)

@router.patch('/api/sources/{source_id}')
def source_patch(source_id: str, data: SourcePatch):
    with Session.begin() as s:
        source = s.get(Source, source_id)
        if not source:
            raise HTTPException(404, 'source_not_found')
        if data.channels is not None:
            if source.platform != 'youtube':
                raise HTTPException(400, 'channels_not_supported')
            source.config_json = {**source.config_json, 'channels': [{**c.model_dump(), 'tier': c.tier or 'T2'} for c in data.channels]}
        if data.feeds is not None:
            if source.platform != 'rss':
                raise HTTPException(400, 'feeds_not_supported')
            source.config_json = {**source.config_json, 'feeds': [{'url': url, 'name': f.name, 'tier': f.tier or feed_tier({'url': url}, 'T2')} for f in data.feeds for url in [public_feed_url(f.url)]]}
        if data.subreddits is not None:
            if source.platform != 'reddit':
                raise HTTPException(400, 'subreddits_not_supported')
            source.config_json = {**source.config_json, 'subreddits': [r.model_dump() for r in data.subreddits]}
        if data.lists is not None:
            if source.platform != 'web':
                raise HTTPException(400, 'lists_not_supported')
            source.config_json = {**source.config_json, 'lists': [web_list_config(entry) for entry in data.lists]}
        if data.accounts is not None:
            if source.id not in ('instagram_accounts', 'x_accounts'):
                raise HTTPException(400, 'accounts_not_supported')
            if source.id == 'instagram_accounts' and len(data.accounts) > 10:
                raise HTTPException(422, 'too_many_accounts')
            source.config_json = {**source.config_json, 'accounts': [{'name': a.name if source.id == 'x_accounts' else a.name.lower(), 'tier': a.tier or 'T1'} for a in data.accounts]}
        for key, value in data.model_dump(exclude_none=True, include={'enabled', 'min_interval_minutes', 'tier'}).items():
            setattr(source, key, value)
        return asdict(source)

class OpmlImport(BaseModel):
    opml: str = Field(min_length=1, max_length=1_000_000)
    dry_run: bool = False  # report what would happen without saving

def rss_source(s, source_id):
    source = s.get(Source, source_id)
    if not source:
        raise HTTPException(404, 'source_not_found')
    if source.platform != 'rss':
        raise HTTPException(400, 'feeds_not_supported')
    return source

@router.post('/api/sources/{source_id}/opml')
def opml_import(source_id: str, data: OpmlImport):
    """Append the feeds of an OPML file: duplicates skipped, refused addresses listed with their reason, never saved."""
    from . import opml
    try:
        incoming = opml.parse(data.opml)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    with Session.begin() as s:
        source = rss_source(s, source_id)
        result = opml.plan(source.config_json.get('feeds', []), incoming)
        if not data.dry_run and result['added']:
            source.config_json = {**source.config_json, 'feeds': result['feeds']}
        return {'dry_run': data.dry_run, 'found': len(incoming), 'total': len(result['feeds']),
                **{key: result[key] for key in ('added', 'duplicates', 'rejected')}}

@router.get('/api/sources/{source_id}/opml')
def opml_export(source_id: str):
    from . import opml
    with Session() as s:
        source = rss_source(s, source_id)
        content = opml.export(source.config_json.get('feeds', []), f'PulseRadar · {source.name}')
    return Response(content, media_type='text/x-opml; charset=utf-8', headers={'Content-Disposition': f'attachment; filename="pulseradar-{source_id}.opml"'})
