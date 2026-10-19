"""旧文不刷屏: which events may enter the daily brief and the default "全部线索" view.

Article-type sources (HN, GitHub, Hugging Face, Reddit, RSS, social feeds) describe a piece of
content that was published at some point; without a trusted publication time we cannot tell a
new post from an old one resurfacing, so such entries are stored but stay out of the brief and
the default list until a later read finds their date. Entries published longer than
`scanning.max_age_hours` before we first saw them are archived the same way. Hot lists (Weibo,
Douyin, Toutiao, Baidu, Bilibili hot words, X trends, Zhihu…) mean "hot right now" by
themselves and are exempt.

Rule adapted from KKKKhazix/AIHOT docs/sources.md ("规则：旧文不刷屏"), MIT License,
Copyright (c) 2026 数字生命卡兹克.
"""
from datetime import datetime
from sqlalchemy import and_, exists, func, or_, select
from .models import Event, EventSignal, Signal, Snapshot
from .settings import CONFIG

# Boards whose ranking itself is the news: no publication time is expected or needed.
HOT_SOURCES = frozenset({'zhihu_hot', 'weibo_tech', 'weibo_hot', 'douyin_hot', 'toutiao_hot', 'baidu_hot', 'juejin_hot',
                         'bilibili_hotword', 'x_trends', 'x_explore'})
# Repositories and models: the trusted time is when the repo was created. A trending repo is
# often months old, so the age window does not apply; only an undated entry is held back.
REPO_PLATFORMS = frozenset({'github', 'huggingface'})

def max_age_days():
    return CONFIG['scanning'].get('max_age_hours', 168) / 24

def signal_listed():
    """SQL condition on Signal: from a hot list, or carrying a trusted and recent-enough publication time."""
    hot = exists(select(Snapshot.id).where(Snapshot.signal_id == Signal.id, Snapshot.source_id.in_(HOT_SOURCES)))
    dated = and_(Signal.published_at.is_not(None),
                 or_(Signal.platform.in_(REPO_PLATFORMS),
                     func.julianday(Signal.first_seen_at) - func.julianday(Signal.published_at) <= max_age_days()))
    return or_(hot, dated)

def event_listed():
    """SQL condition on Event: at least one of its signals qualifies (an undated HN post merged with a dated RSS article is listed)."""
    return exists(select(EventSignal.signal_id).join(Signal, Signal.id == EventSignal.signal_id)
                  .where(EventSignal.event_id == Event.id, signal_listed()))

def held_back_reason(signals, hot_signal_ids=()):
    """Why an event is held back, for the UI: 'undated', 'archived' or None. `signals` are Signal rows of one event."""
    if any(s.id in hot_signal_ids for s in signals):
        return None
    reasons = set()
    for s in signals:
        if not s.published_at:
            reasons.add('undated')
            continue
        if s.platform in REPO_PLATFORMS:
            return None
        age = (datetime.fromisoformat(s.first_seen_at) - datetime.fromisoformat(s.published_at)).total_seconds() / 86400
        if age <= max_age_days():
            return None
        reasons.add('archived')
    return 'archived' if 'archived' in reasons else 'undated' if reasons else None
