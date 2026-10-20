from datetime import datetime, timedelta, timezone
from sqlalchemy import func, select
from app.db import Session
from app.models import FetchRun, Signal, Snapshot, Task, TaskEvent
from app.retention import prune

NOW = datetime.now(timezone.utc)

def ago(days):
    return (NOW - timedelta(days=days)).isoformat()

def test_prune_keeps_first_and_latest_snapshot_and_recent_history():
    with Session.begin() as s:
        task = Task(task_type='scan', status='succeeded', finished_at=ago(40)); live = Task(task_type='scan', status='running')
        s.add_all([task, live]); s.flush()
        old_signal = Signal(platform='hackernews', external_id='a', canonical_url='https://example.com/a', title='a')
        new_signal = Signal(platform='hackernews', external_id='b', canonical_url='https://example.com/b', title='b')
        s.add_all([old_signal, new_signal]); s.flush()
        for signal, days in ((old_signal, (200, 150, 120, 100)), (new_signal, (95, 1))):
            for d in days:
                run = FetchRun(source_id='hn_top', task_id=task.id); s.add(run); s.flush()
                s.add(Snapshot(source_id='hn_top', signal_id=signal.id, fetch_run_id=run.id, rank=1, observed_at=ago(d), metrics_json={}))
        s.add_all([TaskEvent(task_id=task.id, sequence=1, kind='task_started'), TaskEvent(task_id=live.id, sequence=1, kind='task_started')])
    assert prune(vacuum=False) == {'snapshots': 2, 'task_events': 1}
    with Session() as s:
        kept = {(sig, at[:10]) for sig, at in s.execute(select(Snapshot.signal_id, Snapshot.observed_at))}
        assert kept == {(old_signal.id, ago(200)[:10]), (old_signal.id, ago(100)[:10]), (new_signal.id, ago(95)[:10]), (new_signal.id, ago(1)[:10])}
        assert s.scalar(select(func.count()).select_from(TaskEvent)) == 1 and s.scalar(select(func.count()).select_from(Task)) == 2
    assert prune() == {'snapshots': 0, 'task_events': 0}
