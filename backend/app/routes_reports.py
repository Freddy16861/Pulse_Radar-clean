"""AI digest, daily brief, rule-based daily report, categories and the trend dashboard."""
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select, func
from .db import Session
from .models import Event, Feedback, Brief
from .routes_events import event_data

router = APIRouter()

@router.post('/api/digest', status_code=202)
def digest_now():
    from .digest import create_digest
    task_id, created = create_digest('manual')
    if not task_id:
        raise HTTPException(409, 'nothing_to_digest')
    return {'task_id': task_id, 'created': created, 'events_url': f'/api/tasks/{task_id}/stream'}

@router.post('/api/briefs', status_code=202)
def brief_now():
    from .brief import create_brief
    task_id, reason = create_brief('manual')
    if not task_id:
        raise HTTPException(503 if reason == 'pi_unavailable' else 409, reason)
    return {'task_id': task_id, 'events_url': f'/api/tasks/{task_id}/stream'}

@router.get('/api/briefs')
def briefs(limit: int = Query(20, ge=1, le=100)):
    with Session() as s:
        return [{'id': b.id, 'created_at': b.created_at, 'headline': b.content_json.get('headline', ''), 'topic_count': len(b.content_json.get('topics', []))}
                for b in s.scalars(select(Brief).order_by(Brief.created_at.desc()).limit(limit))]

@router.get('/api/briefs/{brief_id}')
def brief_detail(brief_id: str):
    # 'latest' resolves to the newest brief; events are expanded with current signals, metrics and feedback.
    with Session() as s:
        brief = s.scalar(select(Brief).order_by(Brief.created_at.desc()).limit(1)) if brief_id == 'latest' else s.get(Brief, brief_id)
        if not brief:
            raise HTTPException(404, 'brief_not_found')
        content = brief.content_json
        from .topic import on_topic
        def expand(ids):
            # Briefs written before the tech/AI rule may list off-topic events; they are left out when shown.
            return [event_data(s, event) for event in (s.get(Event, i) for i in ids) if event and on_topic(event)]
        topics = [topic for topic in ({**topic, 'events': expand(topic['event_ids'])} for topic in content.get('topics', [])) if topic['events']]
        grouped = {i for topic in content.get('topics', []) for i in topic['event_ids']}
        others = sorted(expand([i for i in content.get('candidate_ids', []) if i not in grouped]), key=lambda e: e['score_json']['priority'], reverse=True)[:12]
        return {'id': brief.id, 'created_at': brief.created_at, 'model_name': brief.model_name, 'headline': content.get('headline', ''),
                'candidate_count': content.get('candidate_count', 0), 'platforms': content.get('platforms', []), 'window_hours': content.get('window_hours'),
                'topics': topics, 'others': others}

@router.get('/api/daily')
def daily_list(limit: int = Query(14, ge=1, le=60)):
    from .models import DailyReport
    with Session() as s:
        return [{'edition_date': d.edition_date, 'created_at': d.created_at, 'items': len(d.content_json.get('items', [])), 'flash': len(d.content_json.get('flash', []))}
                for d in s.scalars(select(DailyReport).order_by(DailyReport.edition_date.desc()).limit(limit))]

@router.post('/api/daily')
def daily_now():
    """Write any due edition now (the scheduler also checks every half hour). Editions already written are not rewritten."""
    from .daily import ensure
    return {'written': ensure()}

@router.get('/api/daily/{edition}')
def daily_detail(edition: str):
    # 'latest' is the newest edition; entries keep the titles and links they had when the edition was written.
    from .models import DailyReport
    with Session() as s:
        report = s.scalar(select(DailyReport).order_by(DailyReport.edition_date.desc()).limit(1)) if edition == 'latest' else s.scalar(select(DailyReport).where(DailyReport.edition_date == edition))
        if not report:
            raise HTTPException(404, 'daily_not_found')
        # Editions written before the tech/AI rule may hold off-topic entries; they are left out when shown.
        from .topic import on_topic
        content = report.content_json
        ids = {i['event_id'] for i in content.get('items', []) + content.get('flash', [])}
        hidden = {e.id for e in s.scalars(select(Event).where(Event.id.in_(ids))) if not on_topic(e)} if ids else set()
        items, flash = [i for i in content.get('items', []) if i['event_id'] not in hidden], [i for i in content.get('flash', []) if i['event_id'] not in hidden]
        headline = content.get('headline') if (content.get('headline') or {}).get('event_id') not in hidden else (items[0] if items else None)
        return {**content, 'items': items, 'flash': flash, 'headline': headline, 'highlights': [i for i in content.get('highlights', []) if i not in hidden],
                'id': report.id, 'created_at': report.created_at}

@router.get('/api/categories')
def categories(held: bool = False):
    from .digest import CATEGORIES
    from .freshness import event_listed
    from .topic import OFF_TOPIC_CATEGORY, on_topic_sql
    with Session() as s:
        counts = dict(s.execute(select(func.json_extract(Event.insight_json, '$.category'), func.count()).where(on_topic_sql(), Event.id.is_not(None) if held else event_listed(),~Event.id.in_(select(Feedback.event_id).where(Feedback.action == 'ignored'))).group_by(func.json_extract(Event.insight_json, '$.category'))).all())
        # 大众热点 is never shown (topic.py), so it is not offered as a filter either.
        return [{'category': c, 'count': counts.get(c, 0)} for c in CATEGORIES if c != OFF_TOPIC_CATEGORY]

@router.get('/api/insights')
def trend_insights(days: int = Query(7, ge=2, le=30)):
    from .insights import build
    with Session() as s:
        return build(s, days)


class TranslateInput(BaseModel):
    lang: str = Field(max_length=10)
    texts: list[str] = Field(max_length=200)

@router.post('/api/translate')
async def translate_texts(data: TranslateInput):
    """Translations of backend-written texts into a UI language. Missing ones are queued; `pending` tells the page to ask again."""
    from . import translate
    if data.lang not in translate.LANGUAGES:
        raise HTTPException(400, 'unsupported_language')
    texts = list(dict.fromkeys(t for t in data.texts if t.strip() and len(t) <= 20000))
    found = translate.lookup(data.lang, texts)
    missing = [t for t, v in found.items() if v is None]
    if missing:
        from .pi_bridge import PiError, runtime_command
        try:
            runtime_command()
        except PiError as exc:
            raise HTTPException(503, exc.code)
        translate.enqueue(data.lang, missing)
    return {'translations': {t: v for t, v in found.items() if v is not None}, 'pending': translate.outstanding(data.lang, missing)}

# ---------- topic radar (topics.py) ----------

@router.post('/api/topics', status_code=202)
def topics_now():
    from .topics import create_topics
    task_id, reason = create_topics('manual')
    if not task_id:
        raise HTTPException(503 if reason == 'pi_unavailable' else 409, reason)
    return {'task_id': task_id, 'events_url': f'/api/tasks/{task_id}/stream'}

@router.get('/api/topics/latest')
def topics_latest():
    """The newest radar run, with each pick's events expanded (current signals and metrics) and the user's verdict."""
    from .models import TopicReport, TopicScore
    with Session() as s:
        report = s.scalar(select(TopicReport).order_by(TopicReport.created_at.desc()).limit(1))
        if not report:
            raise HTTPException(404, 'topics_not_found')
        content = report.content_json
        picks = []
        for pick in content.get('picks', []):
            events = [event_data(s, e) for e in (s.get(Event, i) for i in pick['event_ids']) if e]
            if not events:
                continue
            row = s.get(TopicScore, pick['lead_event_id'])
            picks.append({**pick, 'events': events, 'verdict': row.verdict if row else None})
        return {'id': report.id, 'created_at': report.created_at, 'model_name': report.model_name,
                **{k: content.get(k) for k in ('window_hours', 'candidate_count', 'screened', 'detailed', 'failed_batches', 'weights')}, 'picks': picks}

class VerdictInput(BaseModel):
    verdict: str = Field(pattern='^(want|skip|done|reset)$')

@router.post('/api/topics/{event_id}/verdict')
def topic_verdict(event_id: str, data: VerdictInput):
    """the user's call on a pick: skipped and done ones are not picked again; recent verdicts guide the next scoring."""
    from .models import TopicScore, now
    with Session.begin() as s:
        if not s.get(Event, event_id):
            raise HTTPException(404, 'event_not_found')
        row = s.get(TopicScore, event_id) or TopicScore(event_id=event_id, input_hash='')
        row.verdict, row.verdict_at = (None, None) if data.verdict == 'reset' else (data.verdict, now())
        s.add(row)
    return {'status': 'ok'}
