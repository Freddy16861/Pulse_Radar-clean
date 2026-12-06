import asyncio
import json
import logging
import threading
from functools import wraps
from datetime import datetime, timezone, timedelta
from sqlalchemy import select, func, insert, update
from .db import Session
from .models import Source, FetchRun, FeedState, Signal, Snapshot, Event, EventSignal, Task, TaskEvent, now, uid
from .sources import fetch, enrich, date_items, ENRICHED_PLATFORMS, DATED_PLATFORMS
from .settings import ROOT, CONFIG, DATA
from .tiers import best_tier
from .cadence import merge as merge_days

ACTIVE = ('queued', 'running', 'cancelling', 'retry_wait')
TERMINAL = ('succeeded', 'partial', 'failed', 'cancelled', 'interrupted')
# One wake-up event per worker lane (see worker()).
LANE_WAKE: dict[str, asyncio.Event] = {}
# Research and video ideas: started by a click, so on agy they get a lane of their own.
MANUAL = ('event_research', 'idea_studio')
QUEUE_LOCK=threading.RLock()

def serialized_queue(function):
    @wraps(function)
    def wrapped(*args,**kwargs):
        with QUEUE_LOCK:
            return function(*args,**kwargs)
    return wrapped

_LOOP = None

def wake():
    """Thread-safe worker wake-up: queue creators run in FastAPI's threadpool and APScheduler's executor."""
    if _LOOP is None:
        return  # Worker not started yet; it scans the queue on its first iteration.
    try:
        _LOOP.call_soon_threadsafe(lambda: [event.set() for event in LANE_WAKE.values()])
    except RuntimeError:
        pass  # Loop already closed during shutdown.

def emit(session, task_id, kind, payload=None):
    # One INSERT…SELECT takes SQLite's write lock before reading MAX, so concurrent
    # emitters (API threadpool vs worker) cannot allocate the same sequence.
    next_sequence = select(func.coalesce(func.max(TaskEvent.sequence), 0) + 1).where(TaskEvent.task_id == task_id).scalar_subquery()
    sequence = session.execute(insert(TaskEvent).values(id=uid(), task_id=task_id, sequence=next_sequence, kind=kind, payload_json=payload or {}, created_at=now()).returning(TaskEvent.sequence)).scalar_one()
    folder=DATA/'logs' if DATA != ROOT/'data' else ROOT/'logs'
    try:
        folder.mkdir(exist_ok=True)
        with (folder/'tasks.jsonl').open('a',encoding='utf-8') as file:
            file.write(json.dumps({'task_id':task_id,'sequence':sequence,'kind':kind,'payload':payload or {},'at':now()},ensure_ascii=False)+'\n')
    except OSError:
        # DB events remain authoritative even when diagnostic logging fails.
        pass

@serialized_queue
def create_scan(source_ids=None):
    with Session.begin() as s:
        sources = s.scalars(select(Source).where(Source.enabled == True)).all()
        chosen = sorted(source_ids or [source.id for source in sources])
        known = {source.id for source in sources}
        if not chosen or not set(chosen) <= known:
            raise ValueError('unknown_or_disabled_source')
        active = s.scalars(select(Task).where(Task.task_type == 'scan', Task.status.in_(ACTIVE))).all()
        # Don't overlap source scans even when one click selects a subset.
        for task in active:
            if set(task.payload_json['source_ids']) & set(chosen):
                return task.id, False
        cooling = sorted(source.id for source in sources if source.id in chosen and source.last_attempt_at and datetime.now(timezone.utc)-datetime.fromisoformat(source.last_attempt_at)<timedelta(minutes=source.min_interval_minutes))
        ready = [source_id for source_id in chosen if source_id not in cooling]
        if not ready:
            # Reuse only a scan from inside the interval; an old one with the same list is not "recent".
            window = timedelta(minutes=max(source.min_interval_minutes for source in sources if source.id in chosen))
            since = (datetime.now(timezone.utc) - window).isoformat()
            recent = s.scalar(select(Task).where(Task.task_type=='scan',Task.status.in_(('succeeded','partial')),Task.created_at>=since).order_by(Task.created_at.desc()).limit(1))
            if recent and sorted(recent.payload_json['source_ids']) == chosen:
                return recent.id,False
            raise ValueError('source_cooldown')
        # Sources still inside their interval are skipped; the rest scan now instead of blocking the whole request.
        task = Task(task_type='scan', payload_json={'source_ids': ready, 'skipped_cooldown': cooling})
        s.add(task)
        s.flush()
        emit(s, task.id, 'task_queued')
        task_id = task.id
    wake()
    return task_id, True

def ingest(session, source, run, batch):
    for item in batch.items:
        signal = session.scalar(select(Signal).where(Signal.platform == source.platform, Signal.external_id == item.external_id))
        if not signal:
            signal = Signal(platform=source.platform, external_id=item.external_id, canonical_url=item.url, title=item.title, published_at=item.published_at, first_seen_at=batch.fetched_at)
            session.add(signal)
            session.flush()
        signal.last_seen_at = batch.fetched_at
        signal.title = item.title
        # Keep an earlier summary when this pass had none (enrichment is capped per scan).
        signal.summary = item.summary or signal.summary
        signal.byline = item.byline or signal.byline
        # A date found on a later read fills an undated entry (旧文不刷屏); a known date is never replaced.
        signal.published_at = signal.published_at or item.published_at
        # The same post can arrive through an official account and a recommendation feed: keep the most first-hand tier.
        signal.tier = best_tier([signal.tier, item.tier or source.tier])
        session.add(Snapshot(source_id=source.id, signal_id=signal.id, fetch_run_id=run.id, observed_at=batch.fetched_at, rank=item.rank, metrics_json=item.metrics))
        event = session.scalar(select(Event).where(Event.canonical_url == signal.canonical_url))
        if not event:
            event = Event(canonical_url=signal.canonical_url, title=item.title, first_seen_at=batch.fetched_at, score_json={'basis': '榜位与首次发现；不是爆款概率', 'confidence': 'low'})
            session.add(event)
            session.flush()
        if not session.get(EventSignal, (event.id, signal.id)):
            session.add(EventSignal(event_id=event.id, signal_id=signal.id))
            event.updated_at = batch.fetched_at

def save_validators(session, source_id, batch):
    """Keep each feed's validators for the next conditional request, in the same transaction as the ingest."""
    for url, validator in batch.validators.items():
        row = session.get(FeedState, (source_id, url)) or FeedState(source_id=source_id, url=url)
        row.etag, row.last_modified = validator.get('etag'), validator.get('last_modified')
        row.response_url, row.config_hash = validator.get('response_url'), validator.get('config_hash', '')
        row.checked_at = batch.fetched_at
        if validator.get('changed'):
            row.changed_at = batch.fetched_at
        if 'days' in validator:
            row.output_days = merge_days(row.output_days, validator['days'])
            row.last_entry_day = max(filter(None, [row.last_entry_day, validator.get('latest')]), default=None)
        session.add(row)

async def execute_scan(task_id):
    with Session() as s:
        task = s.get(Task, task_id)
        ids = task.payload_json['source_ids']
    failed = 0
    semaphore = asyncio.Semaphore(CONFIG['scanning']['max_concurrent_fetches'])
    async def one(source_id):
        nonlocal failed
        async with semaphore:
            with Session.begin() as s:
                source = s.get(Source, source_id)
                source.last_attempt_at = now()
                run = FetchRun(source_id=source_id, task_id=task_id)
                s.add(run)
                s.flush()
                run_id = run.id
                emit(s, task_id, 'source_started', {'source_id': source_id})
                # A feed whose publication days were never recorded is read in full once (no validators), so a 304 cannot hide its rhythm.
                validators = {row.url: {'etag': row.etag, 'last_modified': row.last_modified, 'response_url': row.response_url, 'config_hash': row.config_hash}
                              for row in s.scalars(select(FeedState).where(FeedState.source_id == source_id, FeedState.output_days.is_not(None)))}
            limits = (CONFIG['scanning']['max_items_per_source'], CONFIG['scanning']['max_age_hours'])
            batch = await fetch(source, *limits, validators=validators)
            if batch.error_code in ('network_timeout','rate_limited'):
                with Session.begin() as s:
                    emit(s,task_id,'source_retry',{'source_id':source_id,'error_code':batch.error_code,'attempt':2})
                await asyncio.sleep(2)
                batch = await fetch(source, *limits, validators=validators)
            if not batch.error_code and source.platform in ENRICHED_PLATFORMS:
                with Session() as s:
                    summarized = set(s.scalars(select(Signal.external_id).where(Signal.platform == source.platform, Signal.summary.is_not(None), Signal.external_id.in_([i.external_id for i in batch.items]))))
                pending = [item for item in batch.items if item.external_id not in summarized]
                if pending:
                    with Session.begin() as s:
                        emit(s, task_id, 'phase_changed', {'phase': f'补读 {source.name} 简介', 'source_id': source_id, 'key': 'log.readSummary', 'vars': {'name': source.name}})
                    await enrich(source.platform, pending, reader=CONFIG['scanning'].get('reader', 'jina'))
            if not batch.error_code and source.platform in DATED_PLATFORMS:
                # 旧文不刷屏: look up the publication time once per entry; known dates come from the DB.
                with Session() as s:
                    dated = dict(s.execute(select(Signal.external_id, Signal.published_at).where(Signal.platform == source.platform, Signal.published_at.is_not(None), Signal.external_id.in_([i.external_id for i in batch.items]))).all())
                for item in batch.items:
                    item.published_at = item.published_at or dated.get(item.external_id)
                if any(not item.published_at for item in batch.items):
                    with Session.begin() as s:
                        emit(s, task_id, 'phase_changed', {'phase': f'读取 {source.name} 发布时间', 'source_id': source_id, 'key': 'log.readDates', 'vars': {'name': source.name}})
                    await date_items(source.platform, batch.items)
            with Session.begin() as s:
                run = s.get(FetchRun, run_id)
                source = s.get(Source, source_id)
                run.finished_at = now()
                run.status, run.count, run.raw_count = batch.status, len(batch.items), batch.raw_count
                run.error_code, run.duration_ms = batch.error_code, batch.duration_ms
                run.upstream_fetched_at, run.parser_version = batch.upstream_fetched_at, batch.parser_version
                if batch.error_code:
                    failed += 1
                    source.last_error = batch.error_code
                    source.consecutive_failures += 1
                else:
                    ingest(s, source, run, batch)
                    save_validators(s, source_id, batch)
                    source.last_success_at = batch.fetched_at
                    # Partial feed reads still count as success but stay visible in source health.
                    source.last_error = batch.warning
                    source.consecutive_failures = 0
                emit(s, task_id, 'source_finished', {'source_id': source_id, 'status': batch.status, 'count': len(batch.items), 'error_code': batch.error_code or batch.warning, 'unchanged': batch.unchanged})
    group = asyncio.gather(*(one(source_id) for source_id in ids))
    cancellation_requested=False
    try:
        while not group.done():
            with Session() as s:
                cancelling=s.get(Task,task_id).status=='cancelling'
            if cancelling:
                cancellation_requested=True
                group.cancel()
                await asyncio.gather(group,return_exceptions=True)
                with Session.begin() as s:
                    for run in s.scalars(select(FetchRun).where(FetchRun.task_id==task_id,FetchRun.status=='running')):
                        run.status,run.error_code,run.finished_at='cancelled','cancelled',now()
                break
            await asyncio.sleep(.2)
        if not cancellation_requested:
            await group
    except BaseException:
        group.cancel()
        await asyncio.gather(group,return_exceptions=True)
        raise
    with Session.begin() as s:
        task = s.get(Task, task_id)
        if task.status == 'cancelling':
            task.status = 'cancelled'
        else:
            task.status = 'succeeded' if failed == 0 else 'failed' if failed == len(ids) else 'partial'
        task.finished_at = now()
        if failed:
            task.error_code = 'source_unavailable'
        emit(s, task_id, 'task_' + task.status, {'failed_sources': failed})
        finished = task.status
    if finished in ('succeeded', 'partial') and CONFIG['pi'].get('automatic_digest', False):
        from .digest import create_digest
        digest_id, _ = create_digest(source='scan')
        # Nothing new to digest: still cluster leftovers, then refresh the brief if the last one is stale (digest chains it otherwise).
        if not digest_id:
            from .cluster import create_cluster
            create_cluster(source='scan', brief_if_older=6)

def recover():
    with Session.begin() as s:
        for task in s.scalars(select(Task).where(Task.status.in_(('running', 'cancelling')))):
            task.status = 'interrupted'
            task.finished_at = now()
            task.error_code = 'process_interrupted'
            emit(s, task.id, 'task_interrupted')
        for run in s.scalars(select(FetchRun).where(FetchRun.status == 'running')):
            run.status = 'failed'
            run.error_code = 'process_interrupted'
            run.finished_at = now()
            source=s.get(Source,run.source_id)
            source.last_error='process_interrupted'

async def worker():
    global _LOOP
    _LOOP = asyncio.get_running_loop()
    LANE_WAKE.clear()
    recover()
    from .pi_bridge import backend
    # On agy a click on research or ideas starts at once instead of waiting behind a scan or a 10-batch digest.
    # Pi keeps a single queue: one model run at a time.
    if backend() in ('agy', 'codex'):
        lanes = {'manual': Task.task_type.in_(MANUAL), 'background': Task.task_type.not_in(MANUAL)}
    else:
        lanes = {'all': None}
    await asyncio.gather(*(lane(name, condition) for name, condition in lanes.items()))

async def lane(name, condition):
    wake_up = LANE_WAKE.setdefault(name, asyncio.Event())
    while True:
        with Session.begin() as s:
            query = select(Task).where(Task.status == 'queued')
            if condition is not None:
                query = query.where(condition)
            task = s.scalar(query.order_by(Task.priority, Task.created_at).limit(1))
            task_id = task.id if task else None
            kind = task.task_type if task else None
            # Claim only if still queued; a concurrent cancel (or the other lane) may have won in between.
            if task and s.execute(update(Task).where(Task.id == task_id, Task.status == 'queued').values(status='running', started_at=now())).rowcount:
                emit(s, task_id, 'task_started')
            elif task:
                continue
        if not task_id:
            wake_up.clear()
            try:
                await asyncio.wait_for(wake_up.wait(), timeout=1)
            except asyncio.TimeoutError:
                pass
            continue
        await execute(task_id, kind)

async def execute(task_id, kind):
    try:
        if kind == 'scan':
            await execute_scan(task_id)
        elif kind == 'event_research':
            from .research import execute_research
            await execute_research(task_id)
        elif kind == 'idea_studio':
            from .creative import execute_idea
            await execute_idea(task_id)
        elif kind == 'digest':
            from .digest import execute_digest
            await execute_digest(task_id)
        elif kind == 'cluster':
            from .cluster import execute_cluster
            await execute_cluster(task_id)
        elif kind == 'brief':
            from .brief import execute_brief
            await execute_brief(task_id)
        elif kind == 'topic_radar':
            from .topics import execute_topics
            await execute_topics(task_id)
        else:
            raise ValueError('unknown_task_type')
    except asyncio.CancelledError:
        raise
    except Exception:
        # Without this the traceback is lost: the task only records internal_error.
        logging.getLogger(__name__).exception('task %s (%s) failed', task_id, kind)
        with Session.begin() as s:
            task = s.get(Task, task_id)
            task.status = 'failed'
            task.finished_at = now()
            task.error_code = 'internal_error'
            task.error_message = '执行异常，请查看诊断并重试；未保存为成功。'
            emit(s, task_id, 'task_failed', {'error_code': 'internal_error'})
            for run in s.scalars(select(FetchRun).where(FetchRun.task_id==task_id,FetchRun.status=='running')):
                run.status,run.error_code,run.finished_at='failed','internal_error',now()
                s.get(Source,run.source_id).last_error='internal_error'
