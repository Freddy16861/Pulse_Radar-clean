import asyncio
import json
import sqlite3
from datetime import datetime,timezone
from pathlib import Path
import pytest
from sqlalchemy import select,func
from app.db import Session
from app.models import Task, Source, Event, Report, Profile, Idea, Signal, EventSignal
from app.tasks import create_scan, execute_scan
from app.creative import create_idea,markdown
from app.scheduler import scan_slot,read_ledger,backup_database
from app.settings import DATA

async def test_running_scan_cancel_stops_fetch(monkeypatch):
    from app import tasks
    started=asyncio.Event()
    stopped=asyncio.Event()
    async def hanging(source,*limits):
        started.set()
        try:await asyncio.Event().wait()
        finally:stopped.set()
    monkeypatch.setattr(tasks,'fetch',hanging)
    task_id,_=create_scan(['hn_top'])
    with Session.begin() as s:s.get(Task,task_id).status='running'
    operation=asyncio.create_task(execute_scan(task_id))
    await asyncio.wait_for(started.wait(),2)
    with Session.begin() as s:s.get(Task,task_id).status='cancelling'
    await asyncio.wait_for(operation,2)
    assert stopped.is_set()
    with Session() as s:assert s.get(Task,task_id).status=='cancelled'

def test_scan_interval_reuses_finished_task():
    task_id,_=create_scan()
    with Session.begin() as s:
        s.get(Task,task_id).status='succeeded'
        for source in s.scalars(select(Source)):
            source.last_attempt_at=datetime.now(timezone.utc).isoformat()
    again,created=create_scan()
    assert again==task_id and not created
    with pytest.raises(ValueError,match='source_cooldown'):create_scan(['hn_top'])

def test_slot_is_durable_and_backup_restores():
    scan_slot('2026-10-18T07:30')
    scan_slot('2026-10-18T07:30')
    assert read_ledger()['slots']['2026-10-18T07:30']['disposition']=='queued'
    with Session() as s:assert s.scalar(select(func.count()).select_from(Task))==1
    name=backup_database()
    with sqlite3.connect(DATA/'backups'/name) as restored:
        assert restored.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
        assert restored.execute('select count(*) from task_runs').fetchone()[0]==1

def test_creative_requires_research_and_preserves_versions(client):
    with pytest.raises(ValueError,match='research_required'):create_idea('missing','default')
    with Session.begin() as s:
        event=Event(title='Test',canonical_url='https://github.com/org/repo')
        s.add(event);s.flush()
        task=Task(task_type='event_research',event_id=event.id,status='succeeded')
        s.add(task);s.flush()
        report=Report(event_id=event.id,task_id=task.id,report_json={'claims':[]},model_name='test')
        s.add(report);s.flush()
        idea=Idea(event_id=event.id,profile_id='default',source_research_id=report.id,content_json={'user_markdown':'# Original'},version=1)
        s.add(idea);s.flush()
        idea_id=idea.id
    response=client.patch('/api/ideas/'+idea_id,json={'markdown':'# Edited'})
    assert response.status_code==200 and response.json()['version']==2
    assert client.get('/api/ideas/'+idea_id+'/export.md').text=='# Original'
    assert client.get('/api/ideas/'+response.json()['id']+'/export.md').text=='# Edited'

def test_feedback_can_be_undone(client):
    with Session.begin() as s:
        event=Event(title='Test',canonical_url='https://github.com/org/repo')
        s.add(event);s.flush();event_id=event.id
    client.post('/api/events/'+event_id+'/feedback',json={'action':'ignored'})
    assert client.get('/api/events').json()['total']==0
    assert client.get('/api/events?feedback=ignored').json()['total']==1
    client.post('/api/events/'+event_id+'/feedback',json={'action':'reset'})
    assert client.get('/api/events').json()['total']==1

def test_concurrent_emit_allocates_unique_sequences():
    from concurrent.futures import ThreadPoolExecutor
    from app.models import TaskEvent
    from app.tasks import emit
    task_id,_=create_scan()
    def burst(_):
        for _ in range(10):
            with Session.begin() as s:emit(s,task_id,'phase_changed',{'phase':'race'})
    with ThreadPoolExecutor(4) as pool:list(pool.map(burst,range(4)))
    with Session() as s:
        sequences=sorted(s.scalars(select(TaskEvent.sequence).where(TaskEvent.task_id==task_id)))
    assert sequences==list(range(1,42))

def test_cancel_never_overwrites_finished_task(client):
    task_id,_=create_scan()
    with Session.begin() as s:s.get(Task,task_id).status='succeeded'
    assert client.post(f'/api/tasks/{task_id}/cancel').json()['status']=='succeeded'
    assert client.post('/api/tasks/nope/cancel').status_code==404

def test_backups_are_pruned(monkeypatch):
    from app import scheduler
    monkeypatch.setitem(scheduler.CONFIG,'backup',{'keep':2})
    names=[backup_database() for _ in range(3)]
    assert sorted(p.name for p in (DATA/'backups').glob('pulseradar-*.db'))==names[1:]

def test_dashboard_aggregates_recent_activity(client):
    from app.models import FetchRun, Feedback
    from app.sources import parse_board, parse_json, Batch
    from app.tasks import ingest
    fixtures=Path(__file__).parent/'fixtures'
    stamp=datetime.now(timezone.utc).isoformat()
    task_id,_=create_scan()
    with Session.begin() as s:
        for source_id,file in [('hn_top','hn.md'),('hf_trending','hf.json')]:
            source=s.get(Source,source_id)
            run=FetchRun(source_id=source_id,task_id=task_id,status='success',duration_ms=1000)
            s.add(run);s.flush()
            text=(fixtures/file).read_text(encoding='utf-8')
            items=parse_json(source_id,json.loads(text)) if file.endswith('.json') else parse_board(source_id,text)
            ingest(s,source,run,Batch(source_id,source.board,stamp,items,'success',None,len(items),'test',1))
        s.add(FetchRun(source_id='github_trending',task_id=task_id,status='failed',error_code='rate_limited'))
        event=s.scalar(select(Event).limit(1))
        s.add(Feedback(event_id=event.id,action='produced'))
    data=client.get('/api/dashboard?days=7').json()
    assert len(data['daily'])==7 and data['daily'][-1]['counts']=={'hackernews':2,'huggingface':2}
    assert data['totals']=={'new_events':3,'new_signals':4,'cross_platform':1,'researched':0,'ideated':0,'produced':1}
    rows={row['id']:row for row in data['sources']}
    assert rows['hn_top']['success']==1 and rows['hn_top']['avg_duration_ms']==1000
    assert rows['github_trending']['failed']==1
    assert data['tasks']==[{'task_type':'scan','counts':{'queued':1}}]
    assert client.get('/api/dashboard?days=0').status_code==422

def test_scan_skips_only_cooling_sources(client):
    with Session.begin() as s:
        s.get(Source,'hn_top').last_attempt_at=datetime.now(timezone.utc).isoformat()
    data=client.post('/api/scans',json={}).json()
    assert data['created'] and [x['id'] for x in data['skipped']]==['hn_top'] and data['skipped'][0]['ready_at']
    with Session() as s:
        ids=s.get(Task,data['task_id']).payload_json['source_ids']
    assert 'hn_top' not in ids and 'github_trending' in ids
