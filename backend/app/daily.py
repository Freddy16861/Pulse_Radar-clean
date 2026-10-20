"""Rule-based daily report: one entry per story, laid out by fixed rules, no model call.

It stands next to the AI brief (brief.py) and is the fallback when the model is unavailable. An
edition covers the previous day 08:00 to the edition day 08:00 in the app's timezone. A report
belongs to the edition whose window holds the later of its first sighting and its digest (so a
report digested after the cut-off goes to the next edition, never to none), and appears in one
edition only. A story enters when one of its new reports clears its tier's relevance bar, or
when it has an official first-hand report and three or more independent sources. Its entry is the
occurrence with the most reports, spoken for by the most first-hand report in it; the story's other
new reports are listed under it. A story already in one of the last seven editions returns to the
main list only when the party itself has a new first-hand report or four or more sources carry it;
otherwise it is a one-line flash. Entries are ordered by importance, at most two per source; the
first twelve form the main list, at most ten more go to flashes.

Rules adapted from KKKKhazix/AIHOT docs/selection.md ("日报") and industry/selection.ts
(MIT License, Copyright (c) 2026 数字生命卡兹克); the relevance bars reuse AIHOT's tier thresholds.
"""
from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo
from sqlalchemy import select
from .db import Session
from .freshness import event_listed
from .models import DailyReport, Event, EventCluster, EventSignal, Feedback, Signal, Snapshot, Source
from .settings import CONFIG
from .tiers import TIER_BONUS, TIER_LABELS, TIERS

RULE_VERSION = 'daily-v1'
EDITION_HOUR = 8
MAIN_LIMIT = 12
FLASH_LIMIT = 10
PER_SOURCE = 2
LOOKBACK_EDITIONS = 7
FOLLOW_UP_MIN_SOURCES = 4
OFFICIAL_MIN_SOURCES = 3
# AIHOT's selection thresholds by tier, applied to the digest's 0–100 relevance; hot lists use the T2 bar.
THRESHOLDS = {'T1': 60, 'T1_5': 65, 'T2': 76, 'HOT': 76}
# How many past editions a missed day may be rebuilt for (after downtime), oldest first.
CATCH_UP_DAYS = 3
FEED_SOURCES = frozenset({'rss_feeds', 'youtube_channels', 'instagram_accounts', 'web_lists'})

def tz():
    return ZoneInfo(CONFIG['app']['timezone'])

def window(edition: date):
    """UTC bounds of an edition: the day before at 08:00 to the edition day at 08:00, local time."""
    end = datetime.combine(edition, time(EDITION_HOUR), tz())
    return (end - timedelta(days=1)).astimezone(timezone.utc), end.astimezone(timezone.utc)

def current_edition(now=None):
    local = (now or datetime.now(timezone.utc)).astimezone(tz())
    return local.date() if local.hour >= EDITION_HOUR else local.date() - timedelta(days=1)

def placed_at(event):
    """When a report is ready for an edition: first sighting, or its digest if that came later."""
    stamps = [event.first_seen_at, (event.insight_json or {}).get('processed_at')]
    return max(datetime.fromisoformat(s) for s in stamps if s)

def source_key(source_id, byline):
    return f'{source_id}:{byline or "?"}' if source_id in FEED_SOURCES else source_id

def report_rows(s, events):
    """event id -> {tier, source key, source name, platforms} from its signals and the boards that carried them."""
    ids = [e.id for e in events]
    names = dict(s.execute(select(Source.id, Source.name)).all())
    signals = s.execute(select(EventSignal.event_id, Signal.id, Signal.tier, Signal.platform, Signal.byline)
                        .join(Signal, Signal.id == EventSignal.signal_id).where(EventSignal.event_id.in_(ids))).all() if ids else []
    boards = dict(s.execute(select(Snapshot.signal_id, Snapshot.source_id).where(Snapshot.signal_id.in_([r[1] for r in signals]))
                            .order_by(Snapshot.observed_at)).all()) if signals else {}
    grouped = defaultdict(list)
    for event_id, signal_id, tier, platform, byline in signals:
        grouped[event_id].append((TIERS.index(tier) if tier in TIERS else len(TIERS), signal_id, tier, platform, byline))
    out = {}
    for event_id, rows in grouped.items():
        # The report speaks through its most first-hand signal.
        _, signal_id, tier, platform, byline = min(rows)
        board = boards.get(signal_id)
        out[event_id] = {'tier': tier, 'source_key': source_key(board, byline),
                         'source': f"{names.get(board, board or platform)}{' · ' + byline if board in FEED_SOURCES and byline else ''}",
                         'platforms': {r[3] for r in rows}}
    return out

def participants(s, start, end):
    """story id -> independent sources that showed it inside the window (heat.py's notion of a source)."""
    from .heat import evidence
    out = defaultdict(set)
    for story, key, at, _, _ in evidence(s, end):
        if start <= at < end:
            out[story].add(key)
    return out

def build(s, edition: date):
    start, end = window(edition)
    earlier = s.scalars(select(DailyReport).where(DailyReport.edition_date < edition.isoformat())
                        .order_by(DailyReport.edition_date.desc()).limit(LOOKBACK_EDITIONS)).all()
    reported_stories = {i['story_id'] for d in earlier for i in d.content_json.get('items', []) + d.content_json.get('flash', [])}
    seen_reports = set()
    for d in s.scalars(select(DailyReport).where(DailyReport.edition_date < edition.isoformat())):
        for item in d.content_json.get('items', []) + d.content_json.get('flash', []):
            seen_reports.update([item['event_id'], *(r['event_id'] for r in item.get('developments', []))])
    ignored = select(Feedback.event_id).where(Feedback.action == 'ignored')
    from .topic import on_topic_sql
    # Tech and AI only (topic.py), on top of the tier bars below.
    pool = s.scalars(select(Event).where(on_topic_sql(), Event.first_seen_at >= (start - timedelta(days=7)).isoformat(),
                                         Event.first_seen_at < end.isoformat(), ~Event.id.in_(ignored), event_listed())).all()
    news = [e for e in pool if start <= placed_at(e) < end and e.id not in seen_reports]
    info = report_rows(s, news)
    clusters = {c.event_id: c for c in s.scalars(select(EventCluster).where(EventCluster.event_id.in_([e.id for e in news]), EventCluster.status == 'done'))}
    sources = participants(s, start, end)
    stories = defaultdict(list)
    for event in news:
        row = clusters.get(event.id)
        stories[row.story_id if row else event.id].append(event)

    def clears(event):
        tier = info.get(event.id, {}).get('tier') or 'T2'
        return event.insight_json.get('relevance', 0) >= THRESHOLDS.get(tier, THRESHOLDS['T2'])
    def rank_key(event):
        tier = info.get(event.id, {}).get('tier')
        return (TIERS.index(tier) if tier in TIERS else len(TIERS), -event.insight_json.get('relevance', 0), event.first_seen_at)

    entries = []
    for story_id, reports in stories.items():
        tiers = [info.get(e.id, {}).get('tier') for e in reports]
        official = 'T1' in tiers
        count = len(sources.get(story_id, ())) or len({info.get(e.id, {}).get('source_key') for e in reports})
        selected = [e for e in reports if clears(e)]
        if not selected and not (official and count >= OFFICIAL_MIN_SOURCES):
            continue
        # The occurrence with the most new reports speaks for the story, through its most first-hand report.
        occurrences = defaultdict(list)
        for e in reports:
            row = clusters.get(e.id)
            occurrences[row.occurrence_id if row else e.id].append(e)
        lead_group = max(occurrences.values(), key=lambda group: (len(group), any(clears(e) for e in group), -min(rank_key(e)[0] for e in group)))
        lead = min(lead_group, key=rank_key)
        follow_up = story_id in reported_stories
        own_move = any(t in ('T1', 'T1_5') for t in tiers)
        best = max((e.insight_json.get('relevance', 0) + TIER_BONUS.get(info.get(e.id, {}).get('tier'), 0) for e in (selected or reports)))
        importance = min(100, best) + 4 * count + (10 if official else 0) - (15 if follow_up else 0)
        meta = info.get(lead.id, {})
        insight = lead.insight_json
        entries.append({
            'story_id': story_id, 'event_id': lead.id, 'title': insight.get('title_zh') or lead.title, 'original_title': lead.title,
            'what': insight.get('what', ''), 'why': insight.get('why', ''), 'category': insight.get('category'), 'relevance': insight.get('relevance', 0),
            'url': lead.canonical_url, 'tier': meta.get('tier'), 'tier_label': TIER_LABELS.get(meta.get('tier')), 'source': meta.get('source'),
            'source_key': meta.get('source_key') or lead.id, 'platforms': sorted(meta.get('platforms', ())), 'sources': count, 'reports': len(reports),
            'official': official, 'follow_up': follow_up, 'own_move': own_move, 'importance': importance,
            'developments': [{'event_id': e.id, 'title': e.insight_json.get('title_zh') or e.title, 'url': e.canonical_url,
                              'platforms': sorted(info.get(e.id, {}).get('platforms', ())), 'tier': info.get(e.id, {}).get('tier')}
                             for e in sorted(reports, key=lambda e: e.first_seen_at) if e.id != lead.id],
        })
    entries.sort(key=lambda e: (e['importance'], e['relevance']), reverse=True)
    items, flash, per_source = [], [], Counter()
    for entry in entries:
        # A story reported in the last seven editions returns to the main list only with a new move or wide coverage.
        if entry['follow_up'] and not (entry['own_move'] or entry['sources'] >= FOLLOW_UP_MIN_SOURCES):
            reason = 'follow_up'
        elif per_source[entry['source_key']] >= PER_SOURCE:
            reason = 'source_cap'
        elif len(items) >= MAIN_LIMIT:
            reason = 'overflow'
        else:
            per_source[entry['source_key']] += 1
            items.append(entry)
            continue
        if len(flash) < FLASH_LIMIT:
            flash.append({**{k: entry[k] for k in ('story_id', 'event_id', 'title', 'url', 'tier', 'tier_label', 'source', 'platforms', 'sources', 'follow_up', 'importance')},
                          'reason': reason, 'developments': []})
    return {'edition_date': edition.isoformat(), 'window_start': start.isoformat(), 'window_end': end.isoformat(), 'rule_version': RULE_VERSION,
            'timezone': CONFIG['app']['timezone'], 'headline': items[0] if items else None, 'highlights': [i['event_id'] for i in items[1:4]],
            'items': items, 'flash': flash, 'stats': {'reports': len(news), 'stories': len(stories), 'entries': len(entries)}}

def ensure(now=None):
    """Write the current edition and up to CATCH_UP_DAYS missed ones, oldest first; an edition already written is never rewritten."""
    current = current_edition(now)
    written = []
    with Session.begin() as s:
        have = set(s.scalars(select(DailyReport.edition_date).where(DailyReport.edition_date >= (current - timedelta(days=CATCH_UP_DAYS)).isoformat())))
        first = s.scalar(select(Event.first_seen_at).order_by(Event.first_seen_at).limit(1))
        for back in range(CATCH_UP_DAYS, -1, -1):
            edition = current - timedelta(days=back)
            # No edition before there was any data (a fresh install starts with today's).
            if edition.isoformat() in have or not first or window(edition)[1] <= datetime.fromisoformat(first):
                continue
            content = build(s, edition)
            start, end = window(edition)
            s.add(DailyReport(edition_date=edition.isoformat(), window_start=start.isoformat(), window_end=end.isoformat(), rule_version=RULE_VERSION, content_json=content))
            s.flush()
            written.append(edition.isoformat())
    return written
