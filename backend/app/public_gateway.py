"""Separate, read-only origin for Cloudflare Tunnel; never expose port 8765."""
from contextlib import asynccontextmanager
from pathlib import Path
import re

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response

DIST = Path(__file__).resolve().parents[2] / 'frontend' / 'dist'
READ_PATH = re.compile(r'/api/(?:events(?:/[A-Za-z0-9_-]+)?|briefs(?:/[A-Za-z0-9_-]+)?|daily(?:/[A-Za-z0-9_-]+)?|topics/latest|categories|insights)')


@asynccontextmanager
async def lifespan(app):
    async with httpx.AsyncClient(base_url='http://127.0.0.1:8765', trust_env=False, timeout=30) as client:
        app.state.upstream = client
        yield


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


def redact(value):
    """Editorial notes and AI runtime details belong to the local workspace."""
    if isinstance(value, dict):
        return {k: redact(v) for k, v in value.items() if k not in ('note', 'ideas', 'preferences_json', 'model_name', 'model')}
    if isinstance(value, list):
        return [redact(v) for v in value]
    return value


@app.middleware('http')
async def readonly(request: Request, call_next):
    if request.method not in ('GET', 'HEAD'):
        return JSONResponse({'error_code': 'public_read_only', 'message': '公网仅供浏览，管理操作请在本机使用。'}, status_code=403)
    response = await call_next(request)
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['X-Frame-Options'] = 'DENY'
    response.headers['Referrer-Policy'] = 'no-referrer'
    response.headers['Cache-Control'] = 'no-store'
    return response


@app.get('/api/health')
async def health():
    return {'app': 'PulseRadar-Public', 'status': 'ok', 'read_only': True}


@app.api_route('/{path:path}', methods=['GET', 'HEAD'])
async def public(request: Request, path: str):
    route = '/' + path
    if READ_PATH.fullmatch(route):
        # Build a relative URL without forwarding Host, Origin, cookies, or proxy headers.
        try:
            result = await request.app.state.upstream.get(route, params=request.query_params.multi_items())
        except httpx.HTTPError:
            return JSONResponse({'message': '内容服务暂时不可用，请稍后重试。'}, status_code=503)
        return JSONResponse(redact(result.json()), status_code=result.status_code)
    if path in ('', 'index.html'):
        html = (DIST / 'index.html').read_text(encoding='utf-8')
        return HTMLResponse(html.replace('<head>', '<head><meta name="pulseradar-access" content="read-only">', 1))
    if path.startswith('assets/') or path in ('vite.svg', 'favicon.ico'):
        target = (DIST / path).resolve()
        if target.is_relative_to(DIST.resolve()) and target.is_file():
            return FileResponse(target)
    return Response(status_code=404)
