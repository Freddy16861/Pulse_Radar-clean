"""Event heat: attention to a story over the last 48 hours from independent sources. Pure arithmetic, no model.

Each independent source counts once per story in the window, however many scans saw it, and its
contribution halves every 24 hours from the last time it showed the story. A source is the board
(HN front page, Weibo hot search…); for chronological feeds (RSS, YouTube channels, Instagram
accounts) each feed or account is its own source, and its time is the post's publication time,
since appearing in a feed is not attention by itself. Compared with the same sum six hours ago,
a story whose first evidence is younger than six hours is "new", and one that grew by half and by
at least one fresh source is "rising".

Window, once-per-source counting and the 24-hour half-life follow KKKKhazix/AIHOT
packages/backend/src/events/hot.ts (MIT License, Copyright (c) 2026 数字生命卡兹克).
"""
from collections import defaultdict
from datetime import datetime, timedelta, timezone
import math
from sqlalchemy import func, select
from .models import Event, EventCluster, EventSignal, Signal, Snapshot

WINDOW_HOURS = 48
HALF_LIFE_HOURS = 24
COMPARE_HOURS = 6
# Rising: at least this much of the earlier heat, and at least this much more in absolute terms (~one fresh source).
RISING_RATIO = 1.5
RISING_DELTA = 0.75
# The trend page's heat list only shows stories that two or more independent sources carry.
MIN_SOURCES = 2
FEED_SOURCES = frozenset({'rss_feeds', 'youtube_channels', 'instagram_accounts', 'web_lists'})
RULE_VERSION = 'heat-v1-48h-halflife24h-compare6h'

def _time(stamp):
    return datetime.fromisoformat(stamp)

def evidence(s, now):
    """(story id, source key, time, event id, platform) for every observation that can reach the window, oldest first."""
    since = (now - timedelta(hours=WINDOW_HOURS + COMPARE_HOURS)).isoformat()
    rows = s.execute(select(EventSignal.event_id, Snapshot.source_id, Snapshot.observed_at, Signal.published_at, Signal.byline, Signal.platform)
                     .join(Signal, Signal.id == EventSignal.signal_id).join(Snapshot, Snapshot.signal_id == Signal.id)
                     .where(Snapshot.observed_at >= since)).all()
    stories = dict(s.execute(select(EventCluster.event_id, EventCluster.story_id).where(EventCluster.status == 'done',
                                                                                      EventCluster.event_id.in_({r[0] for r in rows}))).all()) if rows else {}
    out = []
    for event_id, source_id, observed, published, byline, platform in rows:
        if source_id in FEED_SOURCES:
            key, at = f'{source_id}:{byline or "?"}', published or observed
        else:
            key, at = source_id, observed
        out.append((stories.get(event_id) or event_id, key, _time(at), event_id, platform))
    return out

def _sum(latest, at):
    return sum(0.5 ** ((at - t).total_seconds() / 3600 / HALF_LIFE_HOURS) for t in latest.values())

def compute(s, now=None):
    """story id -> {heat, heat_prev, trend ('new'|'rising'|'steady'|'cooling'), trend_pct, sources, platforms, events, first_at, latest_at}."""
    now = now or datetime.now(timezone.utc)
    then = now - timedelta(hours=COMPARE_HOURS)
    current, earlier, platforms, events = defaultdict(dict), defaultdict(dict), defaultdict(set), defaultdict(set)
    rows = evidence(s, now)
    for story, key, at, event_id, platform in rows:
        if at > now:
            continue
        if at >= now - timedelta(hours=WINDOW_HOURS):
            current[story][key] = max(current[story].get(key, at), at)
            platforms[story].add(platform)
            events[story].add(event_id)
        if then - timedelta(hours=WINDOW_HOURS) <= at <= then:
            earlier[story][key] = max(earlier[story].get(key, at), at)
    # "New" is about when we first saw the story at all (its earliest member), not only inside the window.
    seen = dict(s.execute(select(Event.id, Event.first_seen_at).where(Event.id.in_({r[3] for r in rows}))).all()) if rows else {}
    first = {}
    for story, _, _, event_id, _ in rows:
        if event_id in seen:
            first[story] = min(first.get(story, _time(seen[event_id])), _time(seen[event_id]))
    # Members without recent evidence count too: a story seen last week is not new because one report is.
    for story, earliest in s.execute(select(EventCluster.story_id, func.min(Event.first_seen_at)).join(Event, Event.id == EventCluster.event_id)
                                     .where(EventCluster.status == 'done', EventCluster.story_id.in_(list(current))).group_by(EventCluster.story_id)):
        first[story] = min(first.get(story, _time(earliest)), _time(earliest))
    out = {}
    for story, latest in current.items():
        heat, prev = _sum(latest, now), _sum(earlier.get(story, {}), then)
        if first.get(story, now) > then and not earlier.get(story):
            trend = 'new'
        elif heat >= prev * RISING_RATIO and heat - prev >= RISING_DELTA:
            trend = 'rising'
        else:
            trend = 'steady' if heat >= prev * .8 else 'cooling'
        out[story] = {'heat': round(heat, 2), 'heat_prev': round(prev, 2), 'trend': trend,
                      'trend_pct': round((heat - prev) / prev * 100) if prev else None,
                      'sources': len(latest), 'platforms': sorted(platforms[story]), 'events': sorted(events[story]),
                      'first_at': first.get(story, now).isoformat(), 'latest_at': max(latest.values()).isoformat()}
    return out

def heat_score(heat):
    """0–100 for ranking: one fresh source ≈ 39, three ≈ 78, five ≈ 92."""
    return round(100 * (1 - math.exp(-heat / 2))) if heat else 0

def for_event(s, event_id):
    """The heat entry of an event's story, computed once per session (request) and cached on it."""
    if 'heat' not in s.info:
        s.info['heat'] = compute(s)
    row = s.get(EventCluster, event_id)
    return s.info['heat'].get(row.story_id if row and row.status == 'done' else event_id)
