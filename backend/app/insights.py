"""Trend insights for the dashboard: event heat (heat.py), what is heating up, growing fastest, resonating across
platforms, lasting for days, and where the creator's own topics stand.

Everything is computed from stored snapshots and digests; nothing here calls a model.
Days are rolling 24-hour windows counted back from now ("today" = the last 24 hours), so the
picture doesn't reset at midnight. Window keys are 0 for the newest and negative going back.
"""
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from statistics import median
from zoneinfo import ZoneInfo
import re
from sqlalchemy import select
from .models import Brief, Event, EventSignal, Feedback, Idea, Report, Signal, Snapshot, Source, Task
from .settings import CONFIG
from .topic import min_relevance, on_topic

# Platform names and catch-all words say nothing about a trend.
GENERIC = {'ai', 'llm', 'llms', 'agent', 'agents', 'aiagent', '开源', '大模型', '人工智能', '模型', '智能体', 'github', 'huggingface',
           'hackernews', 'hn', 'ycombinator', 'b站', 'bilibili', 'youtube', '知乎', 'zhihu', 'v2ex', 'rss',
           'reddit', 'x', 'twitter', 'instagram', 'ins', 'facebook', 'fb', 'tiktok', 'reels',
           'weibo', '微博', 'douyin', '抖音', 'toutiao', '头条', '今日头条', 'baidu', '百度', 'juejin', '掘金', '热搜'}
# The one metric per platform whose growth means "more people are paying attention".
PRIMARY = {'hackernews': ('points', 'points'), 'github': ('stars', 'stars'), 'huggingface': ('likes', 'likes'), 'bilibili': ('view', 'plays'),
           'v2ex': ('replies', 'replies'), 'zhihu': ('heat', 'heat'), 'youtube': ('views', 'plays'), 'reddit': ('points', 'points'),
           'x': ('posts', 'posts'), 'instagram': ('like_count', 'likes'), 'facebook': ('reactions', 'likes'), 'tiktok': ('playCount', 'plays'),
           'weibo': ('heat', 'heat'), 'douyin': ('hot_value', 'heat'), 'toutiao': ('heat', 'heat'), 'juejin': ('view', 'reads')}


def entity_key(name):
    return re.sub(r'[\s\-_·.]+', '', (name or '').strip().lower())

def title_of(event):
    return (event.insight_json or {}).get('title_zh') or event.title

def relevance_of(event):
    return (event.insight_json or {}).get('relevance', 0)

def brief_item(event, **extra):
    return {'id': event.id, 'title': title_of(event), 'category': (event.insight_json or {}).get('category'), **extra}

def build(s, days=7):
    now = datetime.now(timezone.utc)
    cutoff = (now - timedelta(days=days)).isoformat()
    local_day = lambda stamp: -int((now - datetime.fromisoformat(stamp)).total_seconds() // 86400)

    ignored_ids = set(s.scalars(select(Feedback.event_id).where(Feedback.action == 'ignored')))
    rows = s.execute(select(EventSignal.event_id, Signal.id, Signal.platform, Snapshot.observed_at, Snapshot.metrics_json, Signal.byline)
                     .join(Signal, Signal.id == EventSignal.signal_id).join(Snapshot, Snapshot.signal_id == Signal.id)
                     .where(Snapshot.observed_at >= cutoff).order_by(Snapshot.observed_at)).all()
    # Every chart below sees only on-topic, not-ignored events; the raw numbers stay in the status line.
    seen_ids = {row[0] for row in rows}
    collected = {e.id: e for e in s.scalars(select(Event).where(Event.id.in_(seen_ids)))} if seen_ids else {}
    kept = {i for i, e in collected.items() if on_topic(e) and i not in ignored_ids}
    rows = [row for row in rows if row[0] in kept]
    event_days, event_platforms, signal_event, series, publishers = defaultdict(set), defaultdict(set), {}, defaultdict(list), defaultdict(set)
    platform_days = defaultdict(lambda: defaultdict(set))
    for event_id, signal_id, platform, observed, metrics, byline in rows:
        if byline:
            publishers[event_id].add(entity_key(byline))
        event_days[event_id].add(local_day(observed))
        event_platforms[event_id].add(platform)
        platform_days[platform][local_day(observed)].add(event_id)
        signal_event[signal_id] = (event_id, platform)
        series[signal_id].append((observed, metrics or {}))
    events = {i: collected[i] for i in event_days}
    data_days = sorted({d for ds in event_days.values() for d in ds})
    ref_day = data_days[-1] if data_days else None
    prior_days = data_days[:-1]
    tz = ZoneInfo(CONFIG['app']['timezone'])
    # Each rolling day is labelled by the local date its 24-hour window ends on.
    day_labels = [(now + timedelta(days=d)).astimezone(tz).strftime('%m/%d') for d in data_days]

    # 1. Rising entities: distinct events mentioning a name on the latest day vs the daily average before it.
    mentions, spellings, platforms_today = defaultdict(lambda: defaultdict(set)), defaultdict(Counter), defaultdict(set)
    for event_id, ds in event_days.items():
        event = events.get(event_id)
        for name in ((event.insight_json or {}).get('entities') or []) if event else []:
            key = entity_key(name)
            # A publisher naming itself (OpenAI's blog mentioning OpenAI) is not a trend.
            if not key or key in GENERIC or any(key in publisher for publisher in publishers[event_id]):
                continue
            spellings[key][name.strip()] += 1
            for day in ds:
                mentions[key][day].add(event_id)
            if ref_day in ds:
                platforms_today[key] |= event_platforms[event_id]
    rising = []
    for key, by_day in mentions.items():
        today = by_day.get(ref_day, set())
        if len(today) < 2:
            continue
        baseline = sum(len(by_day.get(d, ())) for d in prior_days) / len(prior_days) if prior_days else None
        ratio = round(len(today) / baseline, 1) if baseline else None
        rank = len(today) * (3 if baseline == 0 else min(ratio, 5) if ratio else 1) * (1 + .2 * len(platforms_today[key]))
        samples = sorted((events[i] for i in today), key=relevance_of, reverse=True)[:3]
        rising.append((rank, {'key': key, 'name': spellings[key].most_common(1)[0][0], 'count': len(today), 'baseline': round(baseline, 1) if baseline is not None else None,
                              'ratio': ratio, 'is_new': baseline == 0, 'platforms': sorted(platforms_today[key]),
                              'events': [brief_item(e) for e in samples],
                              'daily': [len(by_day.get(d, ())) for d in data_days]}))
    rising = [item for _, item in sorted(rising, key=lambda r: r[0], reverse=True)[:10]]

    # 2. Momentum: growth of each platform's main metric between the two latest snapshots, per hour.
    momentum_cutoff = (now - timedelta(hours=36)).isoformat()
    candidates = []
    for signal_id, points in series.items():
        event_id, platform = signal_event[signal_id]
        metric = PRIMARY.get(platform)
        if not metric or event_id not in events:
            continue
        valued = [(t, m[metric[0]]) for t, m in points if t >= momentum_cutoff and isinstance(m.get(metric[0]), (int, float))]
        if len(valued) < 2:
            continue
        (t0, v0), (t1, v1) = valued[-2], valued[-1]
        hours = (datetime.fromisoformat(t1) - datetime.fromisoformat(t0)).total_seconds() / 3600
        if hours < .25 or v1 <= v0:
            continue
        candidates.append({'event': events[event_id], 'platform': platform, 'unit': metric[1], 'value': v1, 'delta': v1 - v0, 'hours': round(hours, 1), 'rate': (v1 - v0) / hours})
    medians = {p: median(c['rate'] for c in candidates if c['platform'] == p) for p in {c['platform'] for c in candidates}}
    per_platform, momentum = Counter(), []
    # Rates differ by orders of magnitude across platforms; rank against each platform's typical pace.
    for c in sorted(candidates, key=lambda c: c['rate'] / (medians[c['platform']] or 1), reverse=True):
        if per_platform[c['platform']] >= 3 or len(momentum) >= 8:
            continue
        per_platform[c['platform']] += 1
        momentum.append(brief_item(c['event'], platform=c['platform'], unit=c['unit'], value=c['value'], delta=c['delta'], hours=c['hours'],
                                   rate=round(c['rate'], 1), vs_typical=round(c['rate'] / (medians[c['platform']] or 1), 1)))

    # 2b. Event heat (heat.py): stories by independent sources in the last 48 hours, with rising/new badges.
    from . import heat
    from .heat import compute as compute_heat
    heats = compute_heat(s, now)
    hot_events = {e.id: e for e in s.scalars(select(Event).where(Event.id.in_({i for h in heats.values() for i in h['events']})))} if heats else {}
    hot = []
    for story, h in sorted(heats.items(), key=lambda kv: kv[1]['heat'], reverse=True):
        members = [hot_events[i] for i in h['events'] if i in hot_events and i not in ignored_ids]
        # As in AIHOT's hot list, a story needs two independent sources; one board alone is not a trend.
        # A story is on the radar only when one of its reports is on topic (a tech story also covered by a hot list stays).
        if not any(on_topic(e) for e in members) or h['sources'] < heat.MIN_SOURCES:
            continue
        lead = max((e for e in members if on_topic(e)), key=relevance_of)
        hot.append(brief_item(lead, heat=h['heat'], heat_prev=h['heat_prev'], trend=h['trend'], trend_pct=h['trend_pct'], sources=h['sources'],
                              platforms=h['platforms'], reports=len(members)))
        if len(hot) >= 10:
            break

    # 3. Resonance: brief topics and named entities seen on two or more platforms.
    resonance_topics = []
    latest_brief = s.scalar(select(Brief).order_by(Brief.created_at.desc()).limit(1))
    if latest_brief:
        for topic in latest_brief.content_json.get('topics', []):
            platforms = sorted({p for i in topic['event_ids'] for p in event_platforms.get(i, ())})
            if len(platforms) >= 2:
                resonance_topics.append({'title': topic['title'], 'platforms': platforms, 'lead_event_id': topic.get('lead_event_id'), 'event_count': len(topic['event_ids'])})
    resonance_entities = sorted(({'key': k, 'name': spellings[k].most_common(1)[0][0], 'platforms': sorted(p), 'count': len(mentions[k].get(ref_day, ()))}
                                 for k, p in platforms_today.items() if len(p) >= 2), key=lambda e: (len(e['platforms']), e['count']), reverse=True)[:8]
    # Names x platforms grid for the heatmap: today's events naming each entity, split by the platforms they were seen on.
    matrix_keys = list(dict.fromkeys([r['key'] for r in rising] + [e['key'] for e in resonance_entities]))[:6]
    matrix_platforms = sorted({p for k in matrix_keys for p in platforms_today[k]})
    matrix = {'platforms': matrix_platforms,
              'rows': [{'key': k, 'name': spellings[k].most_common(1)[0][0],
                        'counts': [sum(1 for i in mentions[k].get(ref_day, ()) if p in event_platforms[i]) for p in matrix_platforms]} for k in matrix_keys]}

    # 4. Long-running: on a board on two or more distinct days.
    lasting = sorted((e for e in events.values() if len(event_days[e.id]) >= 2), key=lambda e: (len(event_days[e.id]), relevance_of(e)), reverse=True)[:8]
    long_running = [brief_item(e, days=len(event_days[e.id]), platforms=sorted(event_platforms[e.id]), first_seen_at=e.first_seen_at,
                               presence=[int(d in event_days[e.id]) for d in data_days]) for e in lasting]

    # 4b. Volume: distinct events seen per platform per day, for the stacked trend and the platform share.
    volume = sorted(({'platform': p, 'counts': [len(by_day.get(d, ())) for d in data_days], 'total': len(set().union(*by_day.values()))}
                     for p, by_day in platform_days.items()), key=lambda v: v['total'], reverse=True)
    daily_events = [sum(1 for ds in event_days.values() if d in ds) for d in data_days]
    latest = [brief_item(e, platforms=sorted(event_platforms[e.id]), first_seen_at=e.first_seen_at)
              for e in sorted(events.values(), key=lambda e: e.first_seen_at or '', reverse=True)][:12]

    # 5. My pipeline: where saved and worked-on topics stand.
    feedback = {f.event_id: f for f in s.scalars(select(Feedback))}
    reported = set(s.scalars(select(Report.event_id)))
    ideated = set(s.scalars(select(Idea.event_id)))
    produced = {i for i, f in feedback.items() if f.action == 'produced'}
    week_ago = (now - timedelta(days=7)).isoformat()
    stages = [('saved_unresearched', '已收藏、还没研究', [i for i, f in feedback.items() if f.action == 'saved' and i not in reported]),
              ('researched_no_idea', '已研究、还没出选题', [i for i in reported if i not in ideated]),
              ('idea_not_produced', '已出选题、还没制作', [i for i in ideated if i not in produced]),
              ('produced_week', '近 7 天已制作', [i for i in produced if feedback[i].created_at >= week_ago])]
    pipeline = []
    for key, label, ids in stages:
        listed = [e for e in (s.get(Event, i) for i in ids) if e]
        pipeline.append({'key': key, 'label': label, 'count': len(listed), 'events': [brief_item(e) for e in sorted(listed, key=relevance_of, reverse=True)[:5]]})

    # Operational status, kept to one line in the UI.
    sources = s.scalars(select(Source).where(Source.enabled == True)).all()
    last_scan = s.scalar(select(Task.finished_at).where(Task.task_type == 'scan', Task.status.in_(('succeeded', 'partial'))).order_by(Task.finished_at.desc()).limit(1))
    prev_cutoff = (now - timedelta(days=2 * days)).isoformat()
    prev_ids = select(EventSignal.event_id).join(Snapshot, Snapshot.signal_id == EventSignal.signal_id).where(Snapshot.observed_at >= prev_cutoff, Snapshot.observed_at < cutoff)
    events_prev = sum(1 for e in s.scalars(select(Event).where(Event.id.in_(prev_ids), Event.insight_json.is_not(None), Event.id.not_in(ignored_ids))) if on_topic(e))
    failed = s.scalars(select(Task.id).where(Task.status == 'failed', Task.created_at >= (now - timedelta(hours=24)).isoformat())).all()
    status = {'sources_enabled': len(sources), 'sources_healthy': sum(1 for x in sources if x.last_success_at and not x.last_error),
              'last_scan_at': last_scan, 'last_brief_at': latest_brief.created_at if latest_brief else None,
              'failed_tasks_24h': len(failed), 'events_in_window': len(events), 'events_prev_window': events_prev,
              # Everything collected in the window, and how much of it the tech/AI rule (on_topic) left out.
              'collected_in_window': len(collected), 'digested': sum(1 for e in collected.values() if e.insight_json),
              'filtered_out': len(collected) - len(events), 'min_relevance': min_relevance()}

    return {'days': days, 'timezone': CONFIG['app']['timezone'], 'ref_day': ref_day,
            'history_days': len(data_days), 'data_days': data_days, 'day_labels': day_labels,
            'entities_ready': any((e.insight_json or {}).get('entities') for e in events.values()),
            'rising': rising, 'momentum': momentum, 'hot': hot, 'resonance': {'topics': resonance_topics, 'entities': resonance_entities, 'matrix': matrix},
            'long_running': long_running, 'volume': volume, 'daily_events': daily_events, 'latest': latest, 'pipeline': pipeline, 'status': status}

def events_with_entity(s, key):
    return [e.id for e in s.scalars(select(Event).where(Event.insight_json.is_not(None)))
            if any(entity_key(name) == key for name in (e.insight_json or {}).get('entities') or [])]
