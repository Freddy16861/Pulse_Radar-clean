from pathlib import Path
import json
import pytest
from sqlalchemy import select, func
from app.db import Session
from app.models import Source, Signal, Event, EventSignal, Task, FetchRun, Snapshot
from app.sources import canonical_url, parse_board, parse_json, Batch
from app.tasks import ingest, create_scan, execute_scan, recover, emit
from app.research import parse_result
from app.pi_bridge import PiError

FIXTURES = Path(__file__).parent / 'fixtures'

def board(source_id, file):
    text = (FIXTURES/file).read_text(encoding='utf-8')
    return parse_json(source_id, json.loads(text)) if file.endswith('.json') else parse_board(source_id, text)

def test_url_preserves_resource_identity():
    assert canonical_url('https://example.com/watch?v=one&utm_source=x#abc') == 'https://example.com/watch?v=one'
    assert canonical_url('https://example.com/watch?v=one') != canonical_url('https://example.com/watch?v=two')
    assert canonical_url('https://example.com/A') != canonical_url('https://example.com/a')
    with pytest.raises(ValueError):
        canonical_url('file:///secret')

@pytest.mark.parametrize('source,file,count', [('hn_top','hn.md',2),('github_trending','github.md',2),('hf_trending','hf.json',2)])
def test_real_source_fixture(source,file,count):
    items = board(source, file)
    assert len(items) == count
    assert all(item.url.startswith('https://') for item in items)
    if file.endswith('.md'):
        assert parse_board(source, 'Sign in / error page') == []

def test_ingest_dedupes_and_keeps_board_history():
    with Session.begin() as s:
        task = Task(task_type='scan')
        s.add(task); s.flush()
        hn = s.get(Source, 'hn_top')
        hf = s.get(Source, 'hf_trending')
        for source,file in [(hn,'hn.md'),(hn,'hn.md'),(hf,'hf.json')]:
            run = FetchRun(source_id=source.id,task_id=task.id)
            s.add(run); s.flush()
            items = board(source.id,file)
            ingest(s,source,run,Batch(source.id,source.board,'2026-10-18T00:00:00+00:00',items,'success',None,len(items),'test',1))
        # 2 HN + 2 HF signals; the DeepSeek model on both boards merges into one event.
        assert s.scalar(select(func.count()).select_from(Signal)) == 4
        assert s.scalar(select(func.count()).select_from(Event)) == 3
        assert s.scalar(select(func.count()).select_from(Snapshot)) == 6
        assert s.scalar(select(func.count()).select_from(EventSignal)) == 4
        # HN boards expose only relative ages, so no publish time is invented; the HF API gives a real one.
        assert all((signal.published_at is None) == (signal.platform == 'hackernews') for signal in s.scalars(select(Signal)))

async def test_failure_is_partial_and_keeps_previous_success(monkeypatch):
    from app import tasks
    task_id,_ = create_scan(['hn_top','github_trending','hf_trending'])
    with Session.begin() as s:
        s.get(Source,'hn_top').last_success_at = '2026-10-17T00:00:00+00:00'
    async def mocked(source,*limits,**options):
        if source.id == 'hn_top':
            return Batch(source.id,source.board,'2026-10-18T00:00:00+00:00',[],'failed','rate_limited',0,'test',10)
        return Batch(source.id,source.board,'2026-10-18T00:00:00+00:00',board(source.id,'github.md' if source.id == 'github_trending' else 'hf.json'),'success',None,1,'test',10)
    monkeypatch.setattr(tasks,'fetch',mocked)
    await execute_scan(task_id)
    with Session() as s:
        assert s.get(Task,task_id).status == 'partial'
        assert s.get(Source,'hn_top').last_success_at == '2026-10-17T00:00:00+00:00'
        assert s.get(Source,'hn_top').last_error == 'rate_limited'

def test_active_overlap_and_recovery():
    first,created = create_scan(['hn_top'])
    second,created2 = create_scan()
    assert first == second and created and not created2
    with Session.begin() as s:
        s.get(Task,first).status='running'
    recover()
    with Session() as s:
        assert s.get(Task,first).status == 'interrupted'

def test_api_local_security_feedback_and_cancel(client):
    assert client.get('/api/health').status_code == 200
    assert client.get('/api/health',headers={'Host':'evil.example'}).status_code == 403
    assert client.get('/api/health',headers={'Host':'testserver'}).status_code == 403  # test-only names are not loopback
    assert client.post('/api/scans',json={},headers={'Origin':'https://evil.example'}).status_code == 403
    response = client.post('/api/scans',json={})
    assert response.status_code == 202
    task_id = response.json()['task_id']
    assert client.post(f'/api/tasks/{task_id}/cancel').json()['status'] == 'cancelled'
    assert client.get('/api/events').json()['items'] == []
    assert client.get('/api/tasks/nope').status_code == 404

def test_sse_replay_cursor(client):
    task_id,_ = create_scan()
    with Session.begin() as s:
        emit(s,task_id,'phase_changed',{'phase':'test'})
        emit(s,task_id,'task_succeeded')
        s.get(Task,task_id).status='succeeded'
    response = client.get(f'/api/tasks/{task_id}/stream',headers={'Last-Event-ID':'1'})
    assert 'id: 2' in response.text and 'id: 3' in response.text and 'id: 1\n' not in response.text

def test_research_rejects_unread_citations_and_wrong_id():
    payload = {'event_id':'e','event_title':'Demo','brief':'test','claims':[{'claim':'demo','status':'reported','confidence':'low','evidence_urls':['https://github.com/org/repo']}],'why_it_matters':[],'open_questions':[],'audience_angles':[],'source_quality':'primary','insufficient_evidence':True}
    assert parse_result(json.dumps(payload),'e',{'https://github.com/org/repo'}).insufficient_evidence
    with pytest.raises(PiError):
        parse_result(json.dumps(payload),'e',{'https://github.com/other/repo'})
    with pytest.raises(PiError):
        parse_result(json.dumps(payload),'wrong',{'https://github.com/org/repo'})
    with pytest.raises(PiError):
        parse_result(json.dumps(payload),'e',set())
