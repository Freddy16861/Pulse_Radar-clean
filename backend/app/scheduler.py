"""One local scheduler; durable slot ledger prevents accumulated catch-up runs."""
import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from .settings import CONFIG, DATA

def backup_database():
    folder=DATA/'backups'
    folder.mkdir(exist_ok=True)
    name=datetime.now(timezone.utc).strftime('pulseradar-%Y%m%dT%H%M%S%fZ.db')
    # sqlite3's own context manager only commits; closing() releases the file handles.
    with closing(sqlite3.connect(DATA/'pulseradar.db')) as source,closing(sqlite3.connect(folder/name)) as target:
        source.backup(target)
    prune_backups(folder)
    return name

def prune_backups(folder):
    # UTC timestamps in the names sort chronologically; keep only the newest N.
    keep=max(1,int(CONFIG.get('backup',{}).get('keep',30)))
    for old in sorted(folder.glob('pulseradar-*.db'))[:-keep]:
        try:old.unlink()
        except OSError:pass

def read_ledger():
    path=DATA/'scheduler-state.json'
    try:return json.loads(path.read_text(encoding='utf-8'))
    except (OSError,ValueError):return {'slots':{},'last_backup_at':None}

def write_ledger(state):
    temporary=DATA/'scheduler-state.tmp'
    temporary.write_text(json.dumps(state,ensure_ascii=False,indent=2),encoding='utf-8')
    temporary.replace(DATA/'scheduler-state.json')

def scan_slot(slot):
    from .tasks import create_scan
    state=read_ledger()
    if slot in state['slots']:return
    try:
        task_id,created=create_scan()
        state['slots'][slot]={'task_id':task_id,'disposition':'queued' if created else 'reused'}
    except ValueError as exc:
        state['slots'][slot]={'disposition':'skipped','reason':str(exc)}
    state['slots']=dict(sorted(state['slots'].items())[-90:])
    write_ledger(state)

def daily_backup():
    from .retention import prune
    state=read_ledger()
    # Prune old history first so backups stay small; a failed prune never blocks the backup.
    try:state['last_prune']={**prune(),'at':datetime.now(timezone.utc).isoformat()}
    except Exception as exc:state['last_prune']={'error':type(exc).__name__,'at':datetime.now(timezone.utc).isoformat()}
    state['last_backup_file']=backup_database()
    state['last_backup_at']=datetime.now(timezone.utc).isoformat()
    write_ledger(state)

def daily_editions():
    # Rule-based daily report (no model): the current edition after 08:00, plus missed ones after downtime.
    from .daily import ensure
    try:
        ensure()
    except Exception:
        pass  # Retried by the next half-hourly check; never takes the scheduler down.

def start_scheduler():
    if not CONFIG['scheduler']['enabled']:return None
    tz=ZoneInfo(CONFIG['app']['timezone'])
    scheduler=AsyncIOScheduler(timezone=tz)
    def current_slot(time):
        scan_slot(datetime.now(tz).date().isoformat()+'T'+time)
    for time in CONFIG['scheduler']['daily_scans']:
        hour,minute=map(int,time.split(':'))
        scheduler.add_job(current_slot,CronTrigger(hour=hour,minute=minute,timezone=tz),args=[time],id='scan-'+time,max_instances=1,coalesce=True,misfire_grace_time=3600)
    scheduler.add_job(daily_backup,CronTrigger(hour=19,minute=0,timezone=tz),id='daily-backup',max_instances=1,coalesce=True,misfire_grace_time=3600)
    scheduler.add_job(daily_editions,CronTrigger(minute='5,35',timezone=tz),id='daily-report',max_instances=1,coalesce=True,misfire_grace_time=1800)
    current=datetime.now(tz)
    due=[time for time in CONFIG['scheduler']['daily_scans'] if time<=current.strftime('%H:%M')]
    if due:
        # Latest missed slot only, never a backlog for every missed scan.
        current_slot(max(due))
    state=read_ledger()
    if not state['last_backup_at'] or state['last_backup_at'][:10]!=datetime.now(timezone.utc).date().isoformat():
        daily_backup()
    daily_editions()
    scheduler.start()
    return scheduler
