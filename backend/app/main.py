import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone, timedelta
import json
from pathlib import Path
import sqlite3
import os
from urllib.parse import urlsplit
from fastapi import FastAPI, HTTPException, Request, Query
from fastapi.responses import StreamingResponse, FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, func, text, update
from .db import initialize, Session, engine
from .models import Source, FetchRun, Signal, Snapshot, Event, EventSignal, Task, TaskEvent, Feedback, Report, Profile, Idea, Brief, EventCluster, EventRelation, now
from .settings import ROOT, DATA, CONFIG
from .tasks import worker, create_scan, emit, TERMINAL
from .sources import canonical_url

def asdict(row):
    return {c.name: getattr(row, c.name) for c in row.__table__.columns}

@asynccontextmanager
async def lifespan(app):
    # Hold an OS file lock for this process; multiple workers would race queue claims.
    lock = open(DATA / 'worker.lock', 'a+b')
    try:
        if os.name == 'nt':
            import msvcrt
            lock.seek(0)
            if not lock.read(1):
                lock.write(b'0')
                lock.flush()
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        initialize()
        task = asyncio.create_task(worker())
        from .scheduler import start_scheduler
        scheduler = start_scheduler()
        yield
    finally:
        if 'task' in locals():
            if 'scheduler' in locals() and scheduler:
                scheduler.shutdown(wait=False)
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        lock.close()

app = FastAPI(title='PulseRadar', lifespan=lifespan)

@app.middleware('http')
async def local_only(request: Request, call_next):
    try:
        host = urlsplit('http://' + request.headers.get('host', '')).hostname
    except ValueError:
        host = None
    if host not in ('127.0.0.1', 'localhost', 'testserver'):
        return JSONResponse({'error_code': 'invalid_host', 'message': '仅允许本机访问', 'retryable': False}, status_code=403)
    origin = request.headers.get('origin')
    allowed = {'http://127.0.0.1:8765', 'http://localhost:8765', 'http://127.0.0.1:5173', 'http://localhost:5173'}
    if origin and origin not in allowed:
        return JSONResponse({'error_code': 'invalid_origin', 'message': '请求来源不受信任', 'retryable': False}, status_code=403)
    if request.headers.get('sec-fetch-site') == 'cross-site':
        return JSONResponse({'error_code': 'cross_site_request', 'message': '禁止跨站访问本机服务', 'retryable': False}, status_code=403)
    response = await call_next(request)
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['Referrer-Policy'] = 'no-referrer'
    response.headers['X-Frame-Options'] = 'DENY'
    return response

@app.exception_handler(HTTPException)
async def api_error(request, exc):
    return JSONResponse({'error_code': str(exc.detail), 'message': str(exc.detail), 'retryable': exc.status_code >= 500 or exc.status_code==429}, status_code=exc.status_code)

@app.get('/api/health')
def health():
    with Session() as s:
        s.execute(text('SELECT 1'))
    return {'status': 'ok', 'database': 'ok', 'timezone': CONFIG['app']['timezone'], 'version': '0.1.0', 'scheduler_enabled': CONFIG['scheduler']['enabled']}

FEED_PLATFORMS = ('rss', 'youtube', 'reddit', 'web')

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

@app.get('/api/sources')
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
    # Combined into one r/a+b+c feed; a long mix lets the biggest subreddits crowd out the rest.
    subreddits: list[Subreddit] | None = Field(default=None, max_length=10)
    # Each account is one page load in the shared headless browser (~15 s).
    accounts: list[InstagramAccount] | None = Field(default=None, max_length=10)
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

@app.post('/api/sources/preview')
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

@app.patch('/api/sources/{source_id}')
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
            if source.id != 'instagram_accounts':
                raise HTTPException(400, 'accounts_not_supported')
            source.config_json = {**source.config_json, 'accounts': [{'name': a.name.lower(), 'tier': a.tier or 'T1'} for a in data.accounts]}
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

@app.post('/api/sources/{source_id}/opml')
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

@app.get('/api/sources/{source_id}/opml')
def opml_export(source_id: str):
    from . import opml
    with Session() as s:
        source = rss_source(s, source_id)
        content = opml.export(source.config_json.get('feeds', []), f'PulseRadar · {source.name}')
    return Response(content, media_type='text/x-opml; charset=utf-8', headers={'Content-Disposition': f'attachment; filename="pulseradar-{source_id}.opml"'})

class ScanInput(BaseModel):
    source_ids: list[str] | None = Field(default=None, max_length=10)

@app.post('/api/scans', status_code=202)
def scan(data: ScanInput):
    try:
        task_id, created = create_scan(data.source_ids)
        with Session() as s:
            skipped = []
            for source_id in s.get(Task, task_id).payload_json.get('skipped_cooldown', []):
                source = s.get(Source, source_id)
                ready_at = datetime.fromisoformat(source.last_attempt_at) + timedelta(minutes=source.min_interval_minutes)
                skipped.append({'id': source.id, 'name': source.name, 'ready_at': ready_at.isoformat()})
        return {'task_id': task_id, 'created': created, 'skipped': skipped, 'events_url': f'/api/tasks/{task_id}/stream'}
    except ValueError as exc:
        raise HTTPException(429 if str(exc)=='source_cooldown' else 400, str(exc))

@app.get('/api/scans/{task_id}')
def scan_result(task_id: str):
    with Session() as s:
        task = s.get(Task, task_id)
        if not task:
            raise HTTPException(404, 'task_not_found')
        return {**asdict(task), 'sources': [asdict(r) for r in s.scalars(select(FetchRun).where(FetchRun.task_id == task_id))]}

def event_data(s, event):
    signals = s.scalars(select(Signal).join(EventSignal, EventSignal.signal_id == Signal.id).where(EventSignal.event_id == event.id)).all()
    data = asdict(event)
    data['signals'] = [asdict(signal) for signal in signals]
    data['platforms'] = sorted({signal.platform for signal in signals})
    from .ranking import score
    ranks=[]
    from .tiers import best_tier
    data['tier']=best_tier([signal.tier for signal in signals])
    for signal, row in zip(signals, data['signals']):
        snapshot=s.scalar(select(Snapshot).where(Snapshot.signal_id==signal.id).order_by(Snapshot.observed_at.desc()).limit(1))
        if snapshot:
            ranks.append(snapshot.rank)
            row['rank'], row['metrics'] = snapshot.rank, snapshot.metrics_json
    from .heat import for_event
    data['score_json']=score(event,data['platforms'],ranks,[signal.tier for signal in signals],for_event(s,event.id))
    from .freshness import hot_sources, held_back_reason
    hot = set(s.scalars(select(Snapshot.signal_id).where(Snapshot.signal_id.in_([x.id for x in signals]), Snapshot.source_id.in_(hot_sources()))))
    data['held_back'] = held_back_reason(signals, hot)
    data['feedback'] = [asdict(f) for f in s.scalars(select(Feedback).where(Feedback.event_id == event.id).order_by(Feedback.created_at.desc()))]
    return data

@app.get('/api/events')
def events(q: str = '', platform: str = '', feedback: str = '', category: str = '', entity: str = '', sort: str = Query('latest',pattern='^(latest|priority|heat)$'), limit: int = Query(30, ge=1, le=100), offset: int = Query(0, ge=0), held: bool = False, fold: bool = True):
    with Session() as s:
        query = select(Event)
        # 旧文不刷屏: undated or old article entries are stored but only shown on request (held=true).
        if not held and not feedback:
            from .freshness import event_listed
            query = query.where(event_listed())
        if q:
            query = query.where(Event.title.contains(q, autoescape=True))
        if platform:
            query = query.where(Event.id.in_(select(EventSignal.event_id).join(Signal, EventSignal.signal_id == Signal.id).where(Signal.platform == platform)))
        if entity:
            from .insights import events_with_entity, entity_key
            query = query.where(Event.id.in_(events_with_entity(s, entity_key(entity))))
        if category:
            query = query.where(func.json_extract(Event.insight_json, '$.category') == category)
        if feedback:
            query = query.where(Event.id.in_(select(Feedback.event_id).where(Feedback.action == feedback)))
        else:
            query = query.where(~Event.id.in_(select(Feedback.event_id).where(Feedback.action == 'ignored')))
        if fold:
            # One card per story: the reports of one happening on several platforms fold into its representative.
            from .cluster import story_of
            if sort in ('priority','heat'):
                rows=s.scalars(query.order_by(Event.first_seen_at.desc()).limit(2000)).all()
                ranked=sorted((event_data(s,event) for event in rows),key=lambda e:(e['score_json'][sort],e['score_json']['priority'],e['first_seen_at']),reverse=True)
                by_id={e['id']:e for e in ranked}
                order=[e['id'] for e in ranked]
            else:
                order=list(s.scalars(query.with_only_columns(Event.id).order_by(Event.first_seen_at.desc(), Event.id).limit(2000)))
                by_id={}
            stories=story_of(s,order)
            groups={}
            for event_id in order:
                groups.setdefault(stories[event_id],[]).append(event_id)
            page=list(groups.items())[offset:offset+limit]
            items=[]
            for story_id, ids in page:
                lead=ids[0] if sort in ('priority','heat') else representative(s, ids)
                data=by_id.get(lead) or event_data(s, s.get(Event, lead))
                data['cluster']=cluster_brief(s, story_id, lead)
                items.append(data)
            return {'items':items, 'total':len(groups), 'limit':limit, 'offset':offset}
        total = s.scalar(select(func.count()).select_from(query.subquery()))
        if sort in ('priority','heat'):
            # Single-user bounded collection: rank current candidates, not just the current page.
            rows=s.scalars(query.order_by(Event.first_seen_at.desc()).limit(2000)).all()
            ranked=sorted((event_data(s,event) for event in rows),key=lambda e:(e['score_json'][sort],e['score_json']['priority'],e['first_seen_at']),reverse=True)
            items=ranked[offset:offset+limit]
        else:
            rows = s.scalars(query.order_by(Event.first_seen_at.desc(), Event.id).offset(offset).limit(limit)).all()
            items=[event_data(s,event) for event in rows]
        return {'items':items, 'total':total, 'limit':limit, 'offset':offset}

def representative(s, ids):
    """The card that speaks for a story in the latest view: the most first-hand source, then the most platforms, then the newest."""
    from .tiers import TIERS
    if len(ids) == 1:
        return ids[0]
    tiers, platforms = {}, {}
    for event_id, tier, platform in s.execute(select(EventSignal.event_id, Signal.tier, Signal.platform).join(Signal, Signal.id == EventSignal.signal_id).where(EventSignal.event_id.in_(ids))):
        tiers[event_id] = min(tiers.get(event_id, len(TIERS)), TIERS.index(tier) if tier in TIERS else len(TIERS))
        platforms.setdefault(event_id, set()).add(platform)
    return min(ids, key=lambda i: (tiers.get(i, len(TIERS)), -len(platforms.get(i, ())), ids.index(i)))

def member_cards(s, ids):
    """Light rows for the other reports of a story: enough to show the platform, source tier and link."""
    from .tiers import best_tier
    if not ids:
        return []
    signals = {}
    for event_id, platform, tier, byline in s.execute(select(EventSignal.event_id, Signal.platform, Signal.tier, Signal.byline).join(Signal, Signal.id == EventSignal.signal_id).where(EventSignal.event_id.in_(ids))):
        signals.setdefault(event_id, []).append((platform, tier, byline))
    rows = {c.event_id: c for c in s.scalars(select(EventCluster).where(EventCluster.event_id.in_(ids)))}
    cards = []
    for event in sorted(s.scalars(select(Event).where(Event.id.in_(ids))), key=lambda e: e.first_seen_at):
        row = rows.get(event.id)
        found = signals.get(event.id, [])
        cards.append({'id': event.id, 'title': (event.insight_json or {}).get('title_zh') or event.title, 'original_title': event.title,
                      'canonical_url': event.canonical_url, 'first_seen_at': event.first_seen_at, 'platforms': sorted({p for p, _, _ in found}),
                      'bylines': sorted({b for _, _, b in found if b}), 'tier': best_tier([t for _, t, _ in found]),
                      'role': row.role if row else None, 'relation': row.relation if row else None, 'confidence': row.confidence if row else None,
                      'method': row.method if row else None, 'locked': bool(row and row.locked)})
    return cards

def cluster_brief(s, story_id, lead_id):
    from .cluster import story_members
    ignored = set(s.scalars(select(Feedback.event_id).where(Feedback.action == 'ignored')))
    others = [i for i in story_members(s, [story_id]).get(story_id, []) if i != lead_id and i not in ignored]
    return {'story_id': story_id, 'size': len(others) + 1, 'members': member_cards(s, others)}

@app.get('/api/events/{event_id}')
def event_detail(event_id: str):
    with Session() as s:
        event = s.get(Event, event_id)
        if not event:
            raise HTTPException(404, 'event_not_found')
        data = event_data(s, event)
        data['reports'] = [asdict(r) for r in s.scalars(select(Report).where(Report.event_id == event_id).order_by(Report.created_at.desc()))]
        data['ideas'] = [asdict(i) for i in s.scalars(select(Idea).where(Idea.event_id == event_id).order_by(Idea.created_at.desc()))]
        row = s.get(EventCluster, event_id)
        story_id = row.story_id if row and row.status == 'done' else event_id
        data['cluster'] = {**cluster_brief(s, story_id, event_id), 'status': row.status if row else None, 'role': row.role if row else None,
                           'method': row.method if row else None, 'locked': bool(row and row.locked), 'relation': row.relation if row else None,
                           'confidence': row.confidence if row else None, 'matched_event_id': row.matched_event_id if row else None}
        titles = {e.id: (e.insight_json or {}).get('title_zh') or e.title for e in s.scalars(select(Event).join(EventRelation, EventRelation.candidate_event_id == Event.id).where(EventRelation.event_id == event_id))}
        data['relations'] = [{**asdict(r), 'candidate_title': titles.get(r.candidate_event_id)} for r in s.scalars(select(EventRelation).where(EventRelation.event_id == event_id).order_by(EventRelation.created_at.desc()))]
        from .creative import markdown
        for idea_data in data['ideas']:
            idea = s.get(Idea,idea_data['id'])
            idea_data['markdown'] = markdown(idea,s.get(Report,idea.source_research_id))
        return data

class ClusterInput(BaseModel):
    action: str = Field(pattern='^(detach|join)$')
    target_event_id: str | None = Field(default=None, max_length=64)

@app.post('/api/events/{event_id}/cluster')
def cluster_edit(event_id: str, data: ClusterInput):
    """Correct a clustering by hand: detach the event into its own story, or join another event's story. Locked from then on."""
    from .cluster import manual_detach, manual_join
    with Session.begin() as s:
        if not s.get(Event, event_id):
            raise HTTPException(404, 'event_not_found')
        if data.action == 'detach':
            row = manual_detach(s, event_id)
        else:
            if not data.target_event_id or data.target_event_id == event_id or not s.get(Event, data.target_event_id):
                raise HTTPException(400, 'invalid_target_event')
            row = manual_join(s, event_id, data.target_event_id)
        return {'event_id': event_id, 'story_id': row.story_id, 'role': row.role, 'locked': row.locked}

class ClusterRun(BaseModel):
    limit: int | None = Field(default=None, ge=1, le=1000)

@app.post('/api/clusters', status_code=202)
def cluster_now(data: ClusterRun = ClusterRun()):
    """Cluster pending events of the last 14 days now (also the bounded backfill after upgrading)."""
    from .cluster import create_cluster
    task_id, created = create_cluster('backfill', limit=data.limit)
    if not task_id:
        raise HTTPException(409, 'nothing_to_cluster')
    return {'task_id': task_id, 'created': created, 'events_url': f'/api/tasks/{task_id}/stream'}

class FeedbackInput(BaseModel):
    action: str = Field(pattern='^(saved|ignored|later|produced|reset)$')
    note: str = Field(default='', max_length=2000)

@app.post('/api/events/{event_id}/feedback')
def feedback(event_id: str, data: FeedbackInput):
    with Session.begin() as s:
        if not s.get(Event, event_id):
            raise HTTPException(404, 'event_not_found')
        # Feedback is the current editorial state; replacing it allows undo.
        for previous in s.scalars(select(Feedback).where(Feedback.event_id == event_id)):
            s.delete(previous)
        s.add(Feedback(event_id=event_id, action=data.action, note=data.note))
    return {'status': 'ok'}

@app.get('/api/tasks')
def tasks():
    with Session() as s:
        return [asdict(t) for t in s.scalars(select(Task).order_by(Task.created_at.desc()).limit(100))]

@app.get('/api/tasks/{task_id}')
def task_detail(task_id: str):
    with Session() as s:
        task = s.get(Task, task_id)
        if not task:
            raise HTTPException(404, 'task_not_found')
        return asdict(task)

@app.post('/api/tasks/{task_id}/cancel')
def cancel(task_id: str):
    with Session.begin() as s:
        # Conditional transitions: never overwrite a state the worker committed concurrently.
        if s.execute(update(Task).where(Task.id == task_id, Task.status == 'queued').values(status='cancelled', finished_at=now())).rowcount:
            emit(s, task_id, 'task_cancelled')
        elif s.execute(update(Task).where(Task.id == task_id, Task.status == 'running').values(status='cancelling')).rowcount:
            emit(s, task_id, 'phase_changed', {'phase': 'cancelling'})
        task = s.get(Task, task_id)
        if not task:
            raise HTTPException(404, 'task_not_found')
        return asdict(task)

@app.get('/api/tasks/{task_id}/stream')
async def stream(task_id: str, request: Request, after: int = Query(0, ge=0)):
    with Session() as s:
        if not s.get(Task, task_id):
            raise HTTPException(404, 'task_not_found')
    try:
        cursor = max(after, int(request.headers.get('last-event-id', '0')))
    except ValueError:
        raise HTTPException(400, 'invalid_event_cursor')
    async def generate():
        nonlocal cursor
        while not await request.is_disconnected():
            with Session() as s:
                rows = s.scalars(select(TaskEvent).where(TaskEvent.task_id == task_id, TaskEvent.sequence > cursor).order_by(TaskEvent.sequence)).all()
                terminal = s.get(Task, task_id).status in TERMINAL
                for row in rows:
                    cursor = row.sequence
                    yield f'id: {cursor}\nevent: {row.kind}\ndata: {json.dumps(asdict(row), ensure_ascii=False)}\n\n'
            if terminal:
                return
            yield ': heartbeat\n\n'
            await asyncio.sleep(.7)
    return StreamingResponse(generate(), media_type='text/event-stream', headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'})

@app.get('/api/profiles')
def profiles():
    with Session() as s:
        return [asdict(p) for p in s.scalars(select(Profile))]

@app.get('/api/diagnostics')
def diagnostics():
    from .pi_bridge import runtime_command, PiError
    try:
        runtime_command()
        pi_status = 'installed'
    except PiError as exc:
        pi_status = exc.code
    from .scheduler import read_ledger
    return {'pi': {'status': pi_status, 'automatic_research': False, 'tools':['pulseradar_read']}, 'reader': 'Jina Reader (Agent Reach)', 'scheduler_enabled': CONFIG['scheduler']['enabled'], 'daily_scans':CONFIG['scheduler']['daily_scans'], 'scheduler_state':read_ledger(), 'sources': sources(), 'note': '渠道 doctor 健康不等于榜单采集成功；请查看每个来源最后一次实际扫描。'}

class ResearchInput(BaseModel):
    force: bool = False

@app.post('/api/events/{event_id}/research', status_code=202)
def research(event_id: str, data: ResearchInput = ResearchInput()):
    from .research import create_research
    from .pi_bridge import PiError
    try:
        task_id = create_research(event_id, data.force)
        return {'task_id':task_id, 'events_url':f'/api/tasks/{task_id}/stream'}
    except ValueError as exc:
        raise HTTPException(404, str(exc))
    except PiError as exc:
        raise HTTPException(503, exc.code)

class ProfileInput(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    language: str = Field(default='zh-CN', pattern='^(zh-CN|en)$')
    preferences_json: dict = Field(default_factory=dict)

@app.put('/api/profiles/{profile_id}')
def profile_update(profile_id: str, data: ProfileInput):
    with Session.begin() as s:
        profile = s.get(Profile, profile_id)
        if not profile:
            raise HTTPException(404, 'profile_not_found')
        for key,value in data.model_dump().items():
            setattr(profile,key,value)
        return asdict(profile)

@app.post('/api/backup')
def backup():
    from .scheduler import backup_database
    name=backup_database()
    return {'status': 'ok', 'file': name}

class IdeaInput(BaseModel):
    profile_id: str = 'default'

@app.post('/api/events/{event_id}/ideas',status_code=202)
def ideas_create(event_id: str, data: IdeaInput = IdeaInput()):
    from .creative import create_idea
    try:
        task_id=create_idea(event_id,data.profile_id)
        return {'task_id':task_id,'events_url':f'/api/tasks/{task_id}/stream'}
    except ValueError as exc:
        raise HTTPException(409,str(exc))

@app.get('/api/ideas/{idea_id}/export.md')
def idea_export(idea_id: str):
    from .creative import markdown
    with Session() as s:
        idea=s.get(Idea,idea_id)
        if not idea: raise HTTPException(404,'idea_not_found')
        content=markdown(idea,s.get(Report,idea.source_research_id))
        return Response(content,media_type='text/markdown; charset=utf-8',headers={'Content-Disposition':f'attachment; filename="pulseradar-{idea.id[:8]}-v{idea.version}.md"'})

class IdeaEdit(BaseModel):
    markdown: str = Field(min_length=1,max_length=100000)

@app.patch('/api/ideas/{idea_id}')
def idea_edit(idea_id: str, data: IdeaEdit):
    with Session.begin() as s:
        idea=s.get(Idea,idea_id)
        if not idea: raise HTTPException(404,'idea_not_found')
        version=(s.scalar(select(func.max(Idea.version)).where(Idea.event_id==idea.event_id,Idea.profile_id==idea.profile_id)) or 0)+1
        copy=Idea(event_id=idea.event_id,profile_id=idea.profile_id,source_research_id=idea.source_research_id,content_json={**idea.content_json,'user_markdown':data.markdown},version=version)
        s.add(copy);s.flush()
        return {'id':copy.id,'version':version}

@app.post('/api/digest', status_code=202)
def digest_now():
    from .digest import create_digest
    task_id, created = create_digest('manual')
    if not task_id:
        raise HTTPException(409, 'nothing_to_digest')
    return {'task_id': task_id, 'created': created, 'events_url': f'/api/tasks/{task_id}/stream'}

@app.post('/api/briefs', status_code=202)
def brief_now():
    from .brief import create_brief
    task_id, reason = create_brief('manual')
    if not task_id:
        raise HTTPException(503 if reason == 'pi_unavailable' else 409, reason)
    return {'task_id': task_id, 'events_url': f'/api/tasks/{task_id}/stream'}

@app.get('/api/briefs')
def briefs(limit: int = Query(20, ge=1, le=100)):
    with Session() as s:
        return [{'id': b.id, 'created_at': b.created_at, 'headline': b.content_json.get('headline', ''), 'topic_count': len(b.content_json.get('topics', []))}
                for b in s.scalars(select(Brief).order_by(Brief.created_at.desc()).limit(limit))]

@app.get('/api/briefs/{brief_id}')
def brief_detail(brief_id: str):
    # 'latest' resolves to the newest brief; events are expanded with current signals, metrics and feedback.
    with Session() as s:
        brief = s.scalar(select(Brief).order_by(Brief.created_at.desc()).limit(1)) if brief_id == 'latest' else s.get(Brief, brief_id)
        if not brief:
            raise HTTPException(404, 'brief_not_found')
        content = brief.content_json
        def expand(ids):
            return [event_data(s, event) for event in (s.get(Event, i) for i in ids) if event]
        topics = [{**topic, 'events': expand(topic['event_ids'])} for topic in content.get('topics', [])]
        grouped = {i for topic in content.get('topics', []) for i in topic['event_ids']}
        others = sorted(expand([i for i in content.get('candidate_ids', []) if i not in grouped]), key=lambda e: e['score_json']['priority'], reverse=True)[:12]
        return {'id': brief.id, 'created_at': brief.created_at, 'model_name': brief.model_name, 'headline': content.get('headline', ''),
                'candidate_count': content.get('candidate_count', 0), 'platforms': content.get('platforms', []), 'window_hours': content.get('window_hours'),
                'topics': topics, 'others': others}

@app.get('/api/daily')
def daily_list(limit: int = Query(14, ge=1, le=60)):
    from .models import DailyReport
    with Session() as s:
        return [{'edition_date': d.edition_date, 'created_at': d.created_at, 'items': len(d.content_json.get('items', [])), 'flash': len(d.content_json.get('flash', []))}
                for d in s.scalars(select(DailyReport).order_by(DailyReport.edition_date.desc()).limit(limit))]

@app.post('/api/daily')
def daily_now():
    """Write any due edition now (the scheduler also checks every half hour). Editions already written are not rewritten."""
    from .daily import ensure
    return {'written': ensure()}

@app.get('/api/daily/{edition}')
def daily_detail(edition: str):
    # 'latest' is the newest edition; entries keep the titles and links they had when the edition was written.
    from .models import DailyReport
    with Session() as s:
        report = s.scalar(select(DailyReport).order_by(DailyReport.edition_date.desc()).limit(1)) if edition == 'latest' else s.scalar(select(DailyReport).where(DailyReport.edition_date == edition))
        if not report:
            raise HTTPException(404, 'daily_not_found')
        return {**report.content_json, 'id': report.id, 'created_at': report.created_at}

@app.get('/api/categories')
def categories(held: bool = False):
    from .digest import CATEGORIES
    from .freshness import event_listed
    with Session() as s:
        counts = dict(s.execute(select(func.json_extract(Event.insight_json, '$.category'), func.count()).where(Event.insight_json.is_not(None), Event.id.is_not(None) if held else event_listed(),~Event.id.in_(select(Feedback.event_id).where(Feedback.action == 'ignored'))).group_by(func.json_extract(Event.insight_json, '$.category'))).all())
        return [{'category': c, 'count': counts.get(c, 0)} for c in CATEGORIES]

@app.get('/api/insights')
def trend_insights(days: int = Query(7, ge=2, le=30)):
    from .insights import build
    with Session() as s:
        return build(s, days)

# 本机 RSS 输出 (outfeeds.py): loopback only, behind local_only like everything else; readers revalidate with the ETag.
def feed_response(request: Request, xml: str):
    import hashlib
    etag = '"rss-' + hashlib.sha256(xml.encode()).hexdigest()[:24] + '"'
    headers = {'ETag': etag, 'Cache-Control': 'private, max-age=300, must-revalidate'}
    if etag in [tag.strip() for tag in request.headers.get('if-none-match', '').split(',')]:
        return Response(status_code=304, headers=headers)
    return Response(xml, media_type='application/rss+xml; charset=utf-8', headers=headers)

def feed_base(request: Request):
    return str(request.base_url).rstrip('/')

@app.api_route('/feed/daily.xml', methods=['GET', 'HEAD'])
def feed_daily(request: Request):
    from .outfeeds import daily_feed
    with Session() as s:
        return feed_response(request, daily_feed(s, feed_base(request)))

@app.api_route('/feed/selected.xml', methods=['GET', 'HEAD'])
def feed_selected(request: Request):
    from .outfeeds import selected_feed
    with Session() as s:
        return feed_response(request, selected_feed(s, feed_base(request)))

@app.api_route('/feed/category/{file}', methods=['GET', 'HEAD'])
def feed_category(request: Request, file: str):
    from .outfeeds import selected_feed, is_category
    name = file[:-4] if file.endswith('.xml') else ''
    if not is_category(name):
        raise HTTPException(404, 'feed_not_found')
    with Session() as s:
        return feed_response(request, selected_feed(s, feed_base(request), name))

@app.get('/api/feeds')
def feeds_index(request: Request):
    """The RSS feeds this machine serves, for the Settings page."""
    from .digest import CATEGORIES
    from urllib.parse import quote
    base = feed_base(request)
    return [{'name': '日报与今日简报', 'url': base + '/feed/daily.xml'}, {'name': '高相关度线索', 'url': base + '/feed/selected.xml'}] + \
           [{'name': f'分类 · {c}', 'url': base + '/feed/category/' + quote(c) + '.xml'} for c in CATEGORIES]

dist = ROOT / 'frontend/dist'
if dist.exists():
    app.mount('/', StaticFiles(directory=dist, html=True), name='frontend')
