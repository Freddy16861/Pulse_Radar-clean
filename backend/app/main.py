import asyncio
from contextlib import asynccontextmanager
import os
from urllib.parse import urlsplit
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import select, text
from .db import initialize, Session
from .models import Profile
from .settings import ROOT, DATA, CONFIG
from .tasks import worker
from . import routes_events, routes_feeds, routes_reports, routes_sources, routes_tasks
from .models import asdict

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
    if host not in ('127.0.0.1', 'localhost'):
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
    # 'app' is the marker start-server.bat checks, so another program on port 8765 is never taken for this one.
    return {'app': CONFIG['app']['name'], 'status': 'ok', 'database': 'ok', 'timezone': CONFIG['app']['timezone'], 'version': '0.1.0', 'scheduler_enabled': CONFIG['scheduler']['enabled']}

@app.get('/api/profiles')
def profiles():
    with Session() as s:
        return [asdict(p) for p in s.scalars(select(Profile))]

@app.get('/api/diagnostics')
def diagnostics():
    from .pi_bridge import backend, runtime_command, PiError
    try:
        runtime_command()
        pi_status = 'installed'
    except PiError as exc:
        pi_status = exc.code
    from .scheduler import read_ledger
    ai = CONFIG.get('ai', {})
    b = backend()
    if b == 'agy':
        model = ai.get('agy_model')
        research_model = ai.get('agy_research_model') or model
        reasoning_effort = None
        research_reasoning_effort = None
    elif b == 'codex':
        model = ai.get('codex_model', 'gpt-6-luna')
        research_model = ai.get('codex_research_model') or model
        reasoning_effort = ai.get('codex_reasoning_effort', 'low')
        research_reasoning_effort = ai.get('codex_research_reasoning_effort', 'medium')
    else:
        model = 'Pi 默认模型'
        research_model = model
        reasoning_effort = None
        research_reasoning_effort = None
    return {'pi': {'status': pi_status, 'backend': b, 'model': model, 'research_model': research_model,
                   'reasoning_effort': reasoning_effort, 'research_reasoning_effort': research_reasoning_effort,
                   'automatic_research': False, 'tools': ['pulseradar_read']},
            'reader': 'Jina Reader (Agent Reach)', 'scheduler_enabled': CONFIG['scheduler']['enabled'], 'daily_scans': CONFIG['scheduler']['daily_scans'], 'scheduler_state': read_ledger(), 'sources': routes_sources.sources(), 'note': '渠道 doctor 健康不等于榜单采集成功；请查看每个来源最后一次实际扫描。'}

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

# Routes live in routes_*.py by area; the frontend mount comes last because it catches every other path.
for module in (routes_sources, routes_tasks, routes_events, routes_reports, routes_feeds):
    app.include_router(module.router)

dist = ROOT / 'frontend/dist'

if dist.exists():
    app.mount('/', StaticFiles(directory=dist, html=True), name='frontend')
