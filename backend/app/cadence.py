"""按节奏判断断更: is a feed quiet for longer than its own rhythm, rather than for a fixed number of days?

Rule adapted from KKKKhazix/AIHOT docs/sources.md ("抓取频率", MIT License, Copyright (c) 2026
数字生命卡兹克): the publication days of the last 90 days, deduplicated to the day; the median gap
between neighbouring days is the feed's rhythm; at least 4 such days are needed to have a rhythm;
a silence longer than 4 times the median gap is "可能断更". A feed whose rhythm cannot be judged is
listed as unknown, never as a failure. How often we fetch it plays no part: that is how often we
look, not how often it publishes.

One difference: AIHOT counts the days its stored articles were published or discovered, and counts
a first import as a single day. Here the days come from the feed itself: every full read records
the dates of all entries it lists (feeds and web lists carry their recent history), so the rhythm
is the publisher's own from the first read, and no discovery time is involved.
"""
from datetime import date, datetime, timedelta, timezone
from statistics import median

WINDOW_DAYS = 90
MIN_DAYS = 4
QUIET_FACTOR = 4

def today() -> date:
    return datetime.now(timezone.utc).date()

def output_days(items, on: date | None = None) -> list[str]:
    """Distinct UTC publication days of a read's entries inside the window, oldest first."""
    on = on or today()
    start = on - timedelta(days=WINDOW_DAYS)
    days = {item.published_at[:10] for item in items if item.published_at}
    return sorted(d for d in days if start.isoformat() <= d <= on.isoformat())

def merge(stored: list[str] | None, fresh: list[str], on: date | None = None) -> list[str]:
    """Days kept for a feed: what earlier reads saw plus this one, trimmed to the window."""
    start = ((on or today()) - timedelta(days=WINDOW_DAYS)).isoformat()
    return sorted(d for d in set(stored or []) | set(fresh) if d >= start)

def judge(days: list[str] | None, on: date | None = None) -> dict:
    """{'status': 'ok' | 'stale' | 'unknown', 'days', 'last_day', 'silent_days', 'median_gap_days'}.

    days None means the feed was never read in full (no record), [] that it was but listed nothing in the window.
    """
    on = on or today()
    start = (on - timedelta(days=WINDOW_DAYS)).isoformat()
    picked = sorted({d for d in days or [] if start <= d <= on.isoformat()})
    last = picked[-1] if picked else None
    silent = (on - date.fromisoformat(last)).days if last else None
    if len(picked) < MIN_DAYS:
        reason = 'not_read' if days is None else 'none_in_window' if not picked else 'too_few_days'
        return {'status': 'unknown', 'reason': reason, 'days': len(picked), 'last_day': last, 'silent_days': silent, 'median_gap_days': None}
    moments = [date.fromisoformat(d) for d in picked]
    gap = median((b - a).days for a, b in zip(moments, moments[1:]))
    return {'status': 'stale' if silent > QUIET_FACTOR * gap else 'ok', 'reason': None, 'days': len(picked), 'last_day': last,
            'silent_days': silent, 'median_gap_days': gap}
