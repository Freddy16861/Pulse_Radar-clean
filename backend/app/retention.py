"""Bounded history: metric snapshots and task progress logs are pruned after a while, then the file is compacted.

Every page reads at most 30 days of snapshots (trend page) and heat 54 hours, so older rows only
grow the file and its backups. A signal keeps its first snapshot (when it was first seen, used by
the 7-day output rate) and its latest one (current rank and metrics on cards). Task progress
events of finished tasks are only replayed to live streams; the task rows themselves are kept.
"""
from datetime import datetime, timedelta, timezone
from sqlalchemy import delete, func, select, text
from .db import Session, engine
from .models import Snapshot, Task, TaskEvent
from .settings import CONFIG
from .tasks import TERMINAL

def settings():
    config = CONFIG.get('retention') or {}
    return int(config.get('snapshot_days', 90)), int(config.get('task_event_days', 30))

def prune(at=None, vacuum=True):
    """Delete old rows; returns {'snapshots': n, 'task_events': n}. VACUUM only when something was deleted."""
    at = at or datetime.now(timezone.utc)
    snapshot_days, task_event_days = settings()
    snapshot_cutoff = (at - timedelta(days=snapshot_days)).isoformat()
    task_cutoff = (at - timedelta(days=task_event_days)).isoformat()
    with Session.begin() as s:
        ends = select(Snapshot.signal_id, func.min(Snapshot.observed_at).label('first'), func.max(Snapshot.observed_at).label('last')).group_by(Snapshot.signal_id).subquery()
        keep = select(Snapshot.id).join(ends, ends.c.signal_id == Snapshot.signal_id).where(Snapshot.observed_at.in_([ends.c.first, ends.c.last]))
        snapshots = s.execute(delete(Snapshot).where(Snapshot.observed_at < snapshot_cutoff, Snapshot.id.not_in(keep))).rowcount
        finished = select(Task.id).where(Task.status.in_(TERMINAL), Task.finished_at.is_not(None), Task.finished_at < task_cutoff)
        task_events = s.execute(delete(TaskEvent).where(TaskEvent.task_id.in_(finished))).rowcount
    if vacuum and (snapshots or task_events):
        with engine.connect() as connection:
            connection.execution_options(isolation_level='AUTOCOMMIT').execute(text('VACUUM'))
    return {'snapshots': snapshots, 'task_events': task_events}
