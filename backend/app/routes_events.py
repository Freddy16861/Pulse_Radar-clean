"""Events: the clue list (latest / priority / heat, folded by story), detail, clustering fixes, feedback, research, ideas."""
from datetime import datetime, timezone, timedelta
from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select, func
from .db import Session
from .models import asdict, Signal, Snapshot, Event, EventSignal, Feedback, Report, Idea, EventCluster, EventRelation

router = APIRouter()

def event_data(s, event):
    signals = s.scalars(select(Signal).join(EventSignal, EventSignal.signal_id == Signal.id).where(EventSignal.event_id == event.id)).all()
    data = asdict(event)
    data['signals'] = [asdict(signal) for signal in signals]
    data['platforms'] = sorted({signal.platform for signal in signals})
    from .ranking import score
    ranks=[]
    from .tiers import best_tier
    data['tier']=best_tier([signal.tier for signal in signals])
    for signal, row in zip(signals, data['signals']):
        snapshot=s.scalar(select(Snapshot).where(Snapshot.signal_id==signal.id).order_by(Snapshot.observed_at.desc()).limit(1))
        if snapshot:
            ranks.append(snapshot.rank)
            row['rank'], row['metrics'] = snapshot.rank, snapshot.metrics_json
    from .heat import for_event
    data['score_json']=score(event,data['platforms'],ranks,[signal.tier for signal in signals],for_event(s,event.id))
    from .freshness import hot_sources, held_back_reason
    hot = set(s.scalars(select(Snapshot.signal_id).where(Snapshot.signal_id.in_([x.id for x in signals]), Snapshot.source_id.in_(hot_sources()))))
    data['held_back'] = held_back_reason(signals, hot)
    data['feedback'] = [asdict(f) for f in s.scalars(select(Feedback).where(Feedback.event_id == event.id).order_by(Feedback.created_at.desc()))]
    return data

# Priority and heat sorts rank the stories of this window: heat is zero after 48 hours, and older entries stay reachable in "latest".
RANK_WINDOW_DAYS = 14

def ranked(s, query, sort):
    """Event ids of the query by score_json[sort], then priority, then newest; scored in bulk (a few queries, not several per event)."""
    from collections import defaultdict
    from sqlalchemy import and_
    from .ranking import score
    from .heat import compute
    from .cluster import story_of
    since = (datetime.now(timezone.utc) - timedelta(days=RANK_WINDOW_DAYS)).isoformat()
    query = query.where(Event.first_seen_at >= since)
    events = s.scalars(query).all()
    if not events:
        return []
    latest = select(Snapshot.signal_id, func.max(Snapshot.observed_at).label('at')).group_by(Snapshot.signal_id).subquery()
    found = defaultdict(lambda: (set(), [], []))  # event id -> platforms, tiers, ranks
    for event_id, platform, tier, rank in s.execute(
            select(EventSignal.event_id, Signal.platform, Signal.tier, Snapshot.rank).join(Signal, Signal.id == EventSignal.signal_id)
            .outerjoin(latest, latest.c.signal_id == Signal.id).outerjoin(Snapshot, and_(Snapshot.signal_id == Signal.id, Snapshot.observed_at == latest.c.at))
            .where(EventSignal.event_id.in_(query.with_only_columns(Event.id)))):
        platforms, tiers, ranks = found[event_id]
        platforms.add(platform)
        tiers.append(tier)
        if rank is not None:
            ranks.append(rank)
    # The same heat table event_data reads through heat.for_event, computed once for the request.
    heat = s.info.setdefault('heat', compute(s))
    stories = story_of(s, [e.id for e in events])
    keys = {}
    for event in events:
        platforms, tiers, ranks = found[event.id]
        scored = score(event, sorted(platforms), ranks, tiers, heat.get(stories[event.id]))
        keys[event.id] = (scored[sort], scored['priority'], event.first_seen_at)
    return sorted(keys, key=keys.get, reverse=True)

@router.get('/api/events')
def events(q: str = '', platform: str = '', feedback: str = '', category: str = '', entity: str = '', sort: str = Query('latest',pattern='^(latest|priority|heat)$'), limit: int = Query(30, ge=1, le=100), offset: int = Query(0, ge=0), held: bool = False, fold: bool = True):
    with Session() as s:
        # Tech and AI only (topic.py): off-topic or undigested events never reach the list, whatever the filters.
        from .topic import on_topic_sql
        query = select(Event).where(on_topic_sql())
        # 旧文不刷屏: undated or old article entries are stored but only shown on request (held=true).
        if not held and not feedback:
            from .freshness import event_listed
            query = query.where(event_listed())
        if q:
            query = query.where(Event.title.contains(q, autoescape=True))
        if platform:
            query = query.where(Event.id.in_(select(EventSignal.event_id).join(Signal, EventSignal.signal_id == Signal.id).where(Signal.platform == platform)))
        if entity:
            from .insights import events_with_entity, entity_key
            query = query.where(Event.id.in_(events_with_entity(s, entity_key(entity))))
        if category:
            query = query.where(func.json_extract(Event.insight_json, '$.category') == category)
        if feedback:
            query = query.where(Event.id.in_(select(Feedback.event_id).where(Feedback.action == feedback)))
        else:
            query = query.where(~Event.id.in_(select(Feedback.event_id).where(Feedback.action == 'ignored')))
        ranking = sort in ('priority', 'heat')
        if fold:
            # One card per story: the reports of one happening on several platforms fold into its representative.
            from .cluster import story_of
            order = ranked(s, query, sort) if ranking else list(s.scalars(query.with_only_columns(Event.id).order_by(Event.first_seen_at.desc(), Event.id)))
            stories = story_of(s, order)
            groups = {}
            for event_id in order:
                groups.setdefault(stories[event_id], []).append(event_id)
            items = []
            for story_id, ids in list(groups.items())[offset:offset + limit]:
                lead = ids[0] if ranking else representative(s, ids)
                data = event_data(s, s.get(Event, lead))
                data['cluster'] = cluster_brief(s, story_id, lead)
                items.append(data)
            return {'items': items, 'total': len(groups), 'limit': limit, 'offset': offset}
        if ranking:
            order = ranked(s, query, sort)
            return {'items': [event_data(s, s.get(Event, i)) for i in order[offset:offset + limit]], 'total': len(order), 'limit': limit, 'offset': offset}
        total = s.scalar(select(func.count()).select_from(query.subquery()))
        rows = s.scalars(query.order_by(Event.first_seen_at.desc(), Event.id).offset(offset).limit(limit)).all()
        return {'items': [event_data(s, event) for event in rows], 'total': total, 'limit': limit, 'offset': offset}

def representative(s, ids):
    """The card that speaks for a story in the latest view: the most first-hand source, then the most platforms, then the newest."""
    from .tiers import TIERS
    if len(ids) == 1:
        return ids[0]
    tiers, platforms = {}, {}
    for event_id, tier, platform in s.execute(select(EventSignal.event_id, Signal.tier, Signal.platform).join(Signal, Signal.id == EventSignal.signal_id).where(EventSignal.event_id.in_(ids))):
        tiers[event_id] = min(tiers.get(event_id, len(TIERS)), TIERS.index(tier) if tier in TIERS else len(TIERS))
        platforms.setdefault(event_id, set()).add(platform)
    return min(ids, key=lambda i: (tiers.get(i, len(TIERS)), -len(platforms.get(i, ())), ids.index(i)))

def member_cards(s, ids):
    """Light rows for the other reports of a story: enough to show the platform, source tier and link."""
    from .tiers import best_tier
    if not ids:
        return []
    signals = {}
    for event_id, platform, tier, byline in s.execute(select(EventSignal.event_id, Signal.platform, Signal.tier, Signal.byline).join(Signal, Signal.id == EventSignal.signal_id).where(EventSignal.event_id.in_(ids))):
        signals.setdefault(event_id, []).append((platform, tier, byline))
    rows = {c.event_id: c for c in s.scalars(select(EventCluster).where(EventCluster.event_id.in_(ids)))}
    cards = []
    from .topic import on_topic_sql
    # A hot-list copy of a tech story that the digest filed under 大众热点 is not shown as one of its reports.
    for event in sorted(s.scalars(select(Event).where(Event.id.in_(ids), on_topic_sql())), key=lambda e: e.first_seen_at):
        row = rows.get(event.id)
        found = signals.get(event.id, [])
        cards.append({'id': event.id, 'title': (event.insight_json or {}).get('title_zh') or event.title, 'original_title': event.title,
                      'canonical_url': event.canonical_url, 'first_seen_at': event.first_seen_at, 'platforms': sorted({p for p, _, _ in found}),
                      'bylines': sorted({b for _, _, b in found if b}), 'tier': best_tier([t for _, t, _ in found]),
                      'role': row.role if row else None, 'relation': row.relation if row else None, 'confidence': row.confidence if row else None,
                      'method': row.method if row else None, 'locked': bool(row and row.locked)})
    return cards

def cluster_brief(s, story_id, lead_id):
    from .cluster import story_members
    ignored = set(s.scalars(select(Feedback.event_id).where(Feedback.action == 'ignored')))
    others = [i for i in story_members(s, [story_id]).get(story_id, []) if i != lead_id and i not in ignored]
    members = member_cards(s, others)
    return {'story_id': story_id, 'size': len(members) + 1, 'members': members}

@router.get('/api/events/{event_id}')
def event_detail(event_id: str):
    with Session() as s:
        event = s.get(Event, event_id)
        if not event:
            raise HTTPException(404, 'event_not_found')
        data = event_data(s, event)
        data['reports'] = [asdict(r) for r in s.scalars(select(Report).where(Report.event_id == event_id).order_by(Report.created_at.desc()))]
        data['ideas'] = [asdict(i) for i in s.scalars(select(Idea).where(Idea.event_id == event_id).order_by(Idea.created_at.desc()))]
        row = s.get(EventCluster, event_id)
        story_id = row.story_id if row and row.status == 'done' else event_id
        data['cluster'] = {**cluster_brief(s, story_id, event_id), 'status': row.status if row else None, 'role': row.role if row else None,
                           'method': row.method if row else None, 'locked': bool(row and row.locked), 'relation': row.relation if row else None,
                           'confidence': row.confidence if row else None, 'matched_event_id': row.matched_event_id if row else None}
        titles = {e.id: (e.insight_json or {}).get('title_zh') or e.title for e in s.scalars(select(Event).join(EventRelation, EventRelation.candidate_event_id == Event.id).where(EventRelation.event_id == event_id))}
        data['relations'] = [{**asdict(r), 'candidate_title': titles.get(r.candidate_event_id)} for r in s.scalars(select(EventRelation).where(EventRelation.event_id == event_id).order_by(EventRelation.created_at.desc()))]
        from .creative import markdown
        for idea_data in data['ideas']:
            idea = s.get(Idea,idea_data['id'])
            idea_data['markdown'] = markdown(idea,s.get(Report,idea.source_research_id))
        return data

class ClusterInput(BaseModel):
    action: str = Field(pattern='^(detach|join)$')
    target_event_id: str | None = Field(default=None, max_length=64)

@router.post('/api/events/{event_id}/cluster')
def cluster_edit(event_id: str, data: ClusterInput):
    """Correct a clustering by hand: detach the event into its own story, or join another event's story. Locked from then on."""
    from .cluster import manual_detach, manual_join
    with Session.begin() as s:
        if not s.get(Event, event_id):
            raise HTTPException(404, 'event_not_found')
        if data.action == 'detach':
            row = manual_detach(s, event_id)
        else:
            if not data.target_event_id or data.target_event_id == event_id or not s.get(Event, data.target_event_id):
                raise HTTPException(400, 'invalid_target_event')
            row = manual_join(s, event_id, data.target_event_id)
        return {'event_id': event_id, 'story_id': row.story_id, 'role': row.role, 'locked': row.locked}

class ClusterRun(BaseModel):
    limit: int | None = Field(default=None, ge=1, le=1000)

@router.post('/api/clusters', status_code=202)
def cluster_now(data: ClusterRun = ClusterRun()):
    """Cluster pending events of the last 14 days now (also the bounded backfill after upgrading)."""
    from .cluster import create_cluster
    task_id, created = create_cluster('backfill', limit=data.limit)
    if not task_id:
        raise HTTPException(409, 'nothing_to_cluster')
    return {'task_id': task_id, 'created': created, 'events_url': f'/api/tasks/{task_id}/stream'}

class FeedbackInput(BaseModel):
    action: str = Field(pattern='^(saved|ignored|later|produced|reset)$')
    note: str = Field(default='', max_length=2000)

@router.post('/api/events/{event_id}/feedback')
def feedback(event_id: str, data: FeedbackInput):
    with Session.begin() as s:
        if not s.get(Event, event_id):
            raise HTTPException(404, 'event_not_found')
        # Feedback is the current editorial state; replacing it allows undo.
        for previous in s.scalars(select(Feedback).where(Feedback.event_id == event_id)):
            s.delete(previous)
        s.add(Feedback(event_id=event_id, action=data.action, note=data.note))
    return {'status': 'ok'}

class ResearchInput(BaseModel):
    force: bool = False

@router.post('/api/events/{event_id}/research', status_code=202)
def research(event_id: str, data: ResearchInput = ResearchInput()):
    from .research import create_research
    from .pi_bridge import PiError
    try:
        task_id = create_research(event_id, data.force)
        return {'task_id':task_id, 'events_url':f'/api/tasks/{task_id}/stream'}
    except ValueError as exc:
        raise HTTPException(404, str(exc))
    except PiError as exc:
        raise HTTPException(503, exc.code)

class IdeaInput(BaseModel):
    profile_id: str = 'default'

@router.post('/api/events/{event_id}/ideas',status_code=202)
def ideas_create(event_id: str, data: IdeaInput = IdeaInput()):
    from .creative import create_idea
    try:
        task_id=create_idea(event_id,data.profile_id)
        return {'task_id':task_id,'events_url':f'/api/tasks/{task_id}/stream'}
    except ValueError as exc:
        raise HTTPException(409,str(exc))

@router.get('/api/ideas/{idea_id}/export.md')
def idea_export(idea_id: str):
    from .creative import markdown
    with Session() as s:
        idea=s.get(Idea,idea_id)
        if not idea: raise HTTPException(404,'idea_not_found')
        content=markdown(idea,s.get(Report,idea.source_research_id))
        return Response(content,media_type='text/markdown; charset=utf-8',headers={'Content-Disposition':f'attachment; filename="pulseradar-{idea.id[:8]}-v{idea.version}.md"'})

class IdeaEdit(BaseModel):
    markdown: str = Field(min_length=1,max_length=100000)

@router.patch('/api/ideas/{idea_id}')
def idea_edit(idea_id: str, data: IdeaEdit):
    with Session.begin() as s:
        idea=s.get(Idea,idea_id)
        if not idea: raise HTTPException(404,'idea_not_found')
        version=(s.scalar(select(func.max(Idea.version)).where(Idea.event_id==idea.event_id,Idea.profile_id==idea.profile_id)) or 0)+1
        copy=Idea(event_id=idea.event_id,profile_id=idea.profile_id,source_research_id=idea.source_research_id,content_json={**idea.content_json,'user_markdown':data.markdown},version=version)
        s.add(copy);s.flush()
        return {'id':copy.id,'version':version}
