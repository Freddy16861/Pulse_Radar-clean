"""Scans and the task queue: start, inspect, cancel, and the SSE progress stream."""
import asyncio
from datetime import datetime, timedelta
import json
from fastapi import APIRouter, HTTPException, Request, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from .db import Session
from .models import asdict, Source, FetchRun, Task, TaskEvent, now
from .tasks import create_scan, emit, TERMINAL

router = APIRouter()

class ScanInput(BaseModel):
    source_ids: list[str] | None = Field(default=None, max_length=10)

@router.post('/api/scans', status_code=202)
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

@router.get('/api/scans/{task_id}')
def scan_result(task_id: str):
    with Session() as s:
        task = s.get(Task, task_id)
        if not task:
            raise HTTPException(404, 'task_not_found')
        return {**asdict(task), 'sources': [asdict(r) for r in s.scalars(select(FetchRun).where(FetchRun.task_id == task_id))]}

@router.get('/api/tasks')
def tasks():
    with Session() as s:
        return [asdict(t) for t in s.scalars(select(Task).order_by(Task.created_at.desc()).limit(100))]

@router.get('/api/tasks/{task_id}')
def task_detail(task_id: str):
    with Session() as s:
        task = s.get(Task, task_id)
        if not task:
            raise HTTPException(404, 'task_not_found')
        return asdict(task)

@router.post('/api/tasks/{task_id}/cancel')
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

@router.get('/api/tasks/{task_id}/stream')
async def stream(task_id: str, request: Request, after: int = Query(0, ge=0)):
    with Session() as s:
        if not s.get(Task, task_id):
            raise HTTPException(404, 'task_not_found')
    try:
        cursor = max(after, int(request.headers.get('last-event-id', '0')))
    except ValueError:
        raise HTTPException(400, 'invalid_event_cursor')
    def read(after):
        # Sync SQLite reads run in a thread so open streams never stall the event loop (and the worker on it).
        with Session() as s:
            rows = s.scalars(select(TaskEvent).where(TaskEvent.task_id == task_id, TaskEvent.sequence > after).order_by(TaskEvent.sequence)).all()
            return [(row.sequence, row.kind, asdict(row)) for row in rows], s.get(Task, task_id).status in TERMINAL
    async def generate():
        nonlocal cursor
        while not await request.is_disconnected():
            rows, terminal = await asyncio.to_thread(read, cursor)
            for sequence, kind, data in rows:
                cursor = sequence
                yield f'id: {cursor}\nevent: {kind}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n'
            if terminal:
                return
            yield ': heartbeat\n\n'
            await asyncio.sleep(.7)
    return StreamingResponse(generate(), media_type='text/event-stream', headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'})
