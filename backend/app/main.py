import asyncio
import ipaddress
from contextlib import asynccontextmanager
from datetime import datetime, timezone, timedelta
import json
from pathlib import Path
import sqlite3
import os
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo
from fastapi import FastAPI, HTTPException, Request, Query
from fastapi.responses import StreamingResponse, FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import select, func, text, update
from .db import initialize, Session, engine
from .models import Source, FetchRun, Signal, Snapshot, Event, EventSignal, Task, TaskEvent, Feedback, Report, Profile, Idea, Brief, now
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

@app.get('/api/sources')
def sources():
    with Session() as s:
        return [asdict(source) for source in s.scalars(select(Source).order_by(Source.id))]

class Channel(BaseModel):
    id: str = Field(pattern=r'^UC[\w-]{22}$')
    name: str = Field(default='', max_length=100)

class Feed(BaseModel):
    url: str = Field(pattern=r'^https://', max_length=500)
    name: str = Field(default='', max_length=100)

class SourcePatch(BaseModel):
    enabled: bool | None = None
    min_interval_minutes: int | None = Field(default=None, ge=30, le=1440)
    channels: list[Channel] | None = Field(default=None, max_length=50)
    feeds: list[Feed] | None = Field(default=None, max_length=50)

def public_feed_url(url):
    # Feeds are fetched directly by the backend: refuse local and private targets.
    host = urlsplit(url).hostname or ''
    try:
        address = ipaddress.ip_address(host)
        if not address.is_global:
            raise HTTPException(400, 'feed_url_not_public')
    except ValueError:
        if host == 'localhost' or host.endswith(('.localhost', '.local', '.internal')) or '.' not in host:
            raise HTTPException(400, 'feed_url_not_public')
    try:
        return canonical_url(url)
    except ValueError:
        raise HTTPException(400, 'invalid_feed_url')

@app.patch('/api/sources/{source_id}')
def source_patch(source_id: str, data: SourcePatch):
    with Session.begin() as s:
        source = s.get(Source, source_id)
        if not source:
            raise HTTPException(404, 'source_not_found')
        if data.channels is not None:
            if source.platform != 'youtube':
                raise HTTPException(400, 'channels_not_supported')
            source.config_json = {**source.config_json, 'channels': [c.model_dump() for c in data.channels]}
        if data.feeds is not None:
            if source.platform != 'rss':
                raise HTTPException(400, 'feeds_not_supported')
            source.config_json = {**source.config_json, 'feeds': [{'url': public_feed_url(f.url), 'name': f.name} for f in data.feeds]}
        for key, value in data.model_dump(exclude_none=True, include={'enabled', 'min_interval_minutes'}).items():
            setattr(source, key, value)
        return asdict(source)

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
    for signal, row in zip(signals, data['signals']):
        snapshot=s.scalar(select(Snapshot).where(Snapshot.signal_id==signal.id).order_by(Snapshot.observed_at.desc()).limit(1))
        if snapshot:
            ranks.append(snapshot.rank)
            row['rank'], row['metrics'] = snapshot.rank, snapshot.metrics_json
    data['score_json']=score(event,data['platforms'],ranks)
    data['feedback'] = [asdict(f) for f in s.scalars(select(Feedback).where(Feedback.event_id == event.id).order_by(Feedback.created_at.desc()))]
    return data

@app.get('/api/events')
def events(q: str = '', platform: str = '', feedback: str = '', category: str = '', sort: str = Query('latest',pattern='^(latest|priority)$'), limit: int = Query(30, ge=1, le=100), offset: int = Query(0, ge=0)):
    with Session() as s:
        query = select(Event)
        if q:
            query = query.where(Event.title.contains(q, autoescape=True))
        if platform:
            query = query.where(Event.id.in_(select(EventSignal.event_id).join(Signal, EventSignal.signal_id == Signal.id).where(Signal.platform == platform)))
        if category:
            query = query.where(func.json_extract(Event.insight_json, '$.category') == category)
        if feedback:
            query = query.where(Event.id.in_(select(Feedback.event_id).where(Feedback.action == feedback)))
        else:
            query = query.where(~Event.id.in_(select(Feedback.event_id).where(Feedback.action == 'ignored')))
        total = s.scalar(select(func.count()).select_from(query.subquery()))
        if sort=='priority':
            # Single-user bounded collection: rank current candidates, not just the current page.
            rows=s.scalars(query.order_by(Event.first_seen_at.desc()).limit(2000)).all()
            ranked=sorted((event_data(s,event) for event in rows),key=lambda e:(e['score_json']['priority'],e['first_seen_at']),reverse=True)
            items=ranked[offset:offset+limit]
        else:
            rows = s.scalars(query.order_by(Event.first_seen_at.desc(), Event.id).offset(offset).limit(limit)).all()
            items=[event_data(s,event) for event in rows]
        return {'items':items, 'total':total, 'limit':limit, 'offset':offset}

@app.get('/api/events/{event_id}')
def event_detail(event_id: str):
    with Session() as s:
        event = s.get(Event, event_id)
        if not event:
            raise HTTPException(404, 'event_not_found')
        data = event_data(s, event)
        data['reports'] = [asdict(r) for r in s.scalars(select(Report).where(Report.event_id == event_id).order_by(Report.created_at.desc()))]
        data['ideas'] = [asdict(i) for i in s.scalars(select(Idea).where(Idea.event_id == event_id).order_by(Idea.created_at.desc()))]
        from .creative import markdown
        for idea_data in data['ideas']:
            idea = s.get(Idea,idea_data['id'])
            idea_data['markdown'] = markdown(idea,s.get(Report,idea.source_research_id))
        return data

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

@app.get('/api/categories')
def categories():
    from .digest import CATEGORIES
    with Session() as s:
        counts = dict(s.execute(select(func.json_extract(Event.insight_json, '$.category'), func.count()).where(Event.insight_json.is_not(None), ~Event.id.in_(select(Feedback.event_id).where(Feedback.action == 'ignored'))).group_by(func.json_extract(Event.insight_json, '$.category'))).all())
        return [{'category': c, 'count': counts.get(c, 0)} for c in CATEGORIES]

@app.get('/api/dashboard')
def dashboard(days: int = Query(14, ge=1, le=90)):
    # Buckets by local calendar day; DB timestamps stay UTC ISO strings, so range filters compare as text.
    tz = ZoneInfo(CONFIG['app']['timezone'])
    start_day = datetime.now(tz).date() - timedelta(days=days - 1)
    cutoff = datetime.combine(start_day, datetime.min.time(), tz).astimezone(timezone.utc).isoformat()
    with Session() as s:
        daily = {(start_day + timedelta(days=i)).isoformat(): {} for i in range(days)}
        for platform, seen in s.execute(select(Signal.platform, Signal.first_seen_at).where(Signal.first_seen_at >= cutoff)):
            bucket = daily.get(datetime.fromisoformat(seen).astimezone(tz).date().isoformat())
            if bucket is not None:
                bucket[platform] = bucket.get(platform, 0) + 1
        # Funnel cohort: events first seen inside the range.
        cohort = select(Event.id).where(Event.first_seen_at >= cutoff)
        def reached(column, *conditions):
            return s.scalar(select(func.count(func.distinct(column))).where(column.in_(cohort), *conditions))
        cross_platform = select(EventSignal.event_id).join(Signal, EventSignal.signal_id == Signal.id).where(EventSignal.event_id.in_(cohort)).group_by(EventSignal.event_id).having(func.count(func.distinct(Signal.platform)) > 1)
        totals = {
            'new_events': s.scalar(select(func.count()).select_from(cohort.subquery())),
            'new_signals': sum(sum(bucket.values()) for bucket in daily.values()),
            'cross_platform': s.scalar(select(func.count()).select_from(cross_platform.subquery())),
            'researched': reached(Report.event_id),
            'ideated': reached(Idea.event_id),
            'produced': reached(Feedback.event_id, Feedback.action == 'produced'),
        }
        runs = {}
        for source_id, status, count, duration in s.execute(select(FetchRun.source_id, FetchRun.status, func.count(), func.avg(FetchRun.duration_ms)).where(FetchRun.started_at >= cutoff).group_by(FetchRun.source_id, FetchRun.status)):
            runs.setdefault(source_id, {})[status] = (count, duration)
        source_rows = []
        for source in s.scalars(select(Source).order_by(Source.id)):
            stats = runs.get(source.id, {})
            # Partial feed reads ingested data, so they count toward success.
            ok = [stats[k] for k in ('success', 'partial') if k in stats]
            success = (sum(c for c, _ in ok), (sum(c * d for c, d in ok) / sum(c for c, _ in ok)) if ok else None)
            source_rows.append({'id': source.id, 'name': source.name, 'platform': source.platform, 'enabled': source.enabled,
                                'success': success[0], 'failed': stats.get('failed', (0, None))[0], 'cancelled': stats.get('cancelled', (0, None))[0],
                                'avg_duration_ms': round(success[1]) if success[1] is not None else None,
                                'last_success_at': source.last_success_at, 'last_error': source.last_error, 'consecutive_failures': source.consecutive_failures})
        task_counts = {}
        for task_type, status, count in s.execute(select(Task.task_type, Task.status, func.count()).where(Task.created_at >= cutoff).group_by(Task.task_type, Task.status)):
            task_counts.setdefault(task_type, {})[status] = count
        return {'days': days, 'timezone': CONFIG['app']['timezone'], 'start': start_day.isoformat(),
                'platforms': sorted({row['platform'] for row in source_rows}),
                'daily': [{'date': day, 'counts': counts} for day, counts in daily.items()],
                'totals': totals, 'sources': source_rows,
                'tasks': [{'task_type': task_type, 'counts': counts} for task_type, counts in sorted(task_counts.items())]}

dist = ROOT / 'frontend/dist'
if dist.exists():
    app.mount('/', StaticFiles(directory=dist, html=True), name='frontend')
