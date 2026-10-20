"""本机 RSS 输出: the daily editions and briefs, the selected leads and each category as RSS 2.0.

Served only on 127.0.0.1 behind the same Host/Origin checks as the rest of the app, so only a feed
reader on this machine can subscribe. Each item links to the original article (the app itself has no
per-item pages); guids are stable ids, pubDate is the source's publication time when known. Nothing
volatile (build time) goes into a document, so its ETag only changes when its content does.

Feed layout adapted from KKKKhazix/AIHOT packages/backend/src/publication/feeds.ts and
apps/api/src/routes/feeds.ts (MIT License, Copyright (c) 2026 数字生命卡兹克): one item per daily
issue with its entries as a list, selected items newest first (50, a category feed its last 7 days),
CDATA bodies, guid isPermaLink=false, and an ETag over the document.
"""
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
import html
import re
from sqlalchemy import func, select
# A selected lead clears the daily edition's tier bar (daily.THRESHOLDS, after AIHOT industry/selection.ts).
from .daily import THRESHOLDS
from .digest import CATEGORIES
from .freshness import event_listed
from .models import Brief, DailyReport, Event, EventSignal, Feedback, Signal
from .tiers import TIER_BONUS, TIER_LABELS, best_tier

ISSUES_KEPT = 30      # daily editions and AI briefs, each
SELECTED_ITEMS = 50
WINDOW_DAYS = 7
TTL_MINUTES = 30

def cdata(text: str) -> str:
    text = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f]', '', text or '')
    return '<![CDATA[' + text.replace(']]>', ']]]]><![CDATA[>') + ']]>'

def rfc822(stamp: str) -> str:
    return format_datetime(datetime.fromisoformat(stamp).astimezone(timezone.utc), usegmt=True)

def esc(text) -> str:
    return html.escape(str(text or ''), quote=True)

def channel(base: str, path: str, title: str, description: str, items: list[str]) -> str:
    return (f'<?xml version="1.0" encoding="UTF-8"?>\n<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom">\n  <channel>\n'
            f'    <title>{esc(title)}</title>\n    <link>{esc(base)}/</link>\n    <description>{esc(description)}</description>\n'
            f'    <language>zh-CN</language>\n    <atom:link href="{esc(base + path)}" rel="self" type="application/rss+xml"/>\n'
            f'    <ttl>{TTL_MINUTES}</ttl>\n    <generator>PulseRadar</generator>\n' + '\n'.join(items) + '\n  </channel>\n</rss>\n')

def item(title: str, link: str, description: str, guid: str, published: str | None, category: str | None = None) -> str:
    return ('    <item>\n'
            f'      <title>{cdata(title)}</title>\n      <link>{esc(link)}</link>\n      <description>{cdata(description)}</description>\n'
            + (f'      <category>{esc(category)}</category>\n' if category else '')
            + (f'      <pubDate>{rfc822(published)}</pubDate>\n' if published else '')
            + f'      <guid isPermaLink="false">{esc(guid)}</guid>\n    </item>')

def daily_item(base: str, report: DailyReport, hidden: set) -> str:
    # hidden: off-topic event ids (topic.py); editions written before that rule may hold them.
    content = {**report.content_json, **{k: [e for e in report.content_json.get(k, []) if e['event_id'] not in hidden] for k in ('items', 'flash')}}
    def entry(e, lead=False):
        meta = ' · '.join(filter(None, [e.get('tier_label'), e.get('source')]))
        body = f'<p>{esc(e.get("what"))}</p><p>{esc(e.get("why"))}</p>' if lead else (f' — {esc(e.get("what"))}' if e.get('what') else '')
        return f'<li><a href="{esc(e["url"])}">{esc(e["title"])}</a>{f" <small>{esc(meta)}</small>" if meta else ""}{body}</li>'
    parts = []
    if content.get('items'):
        parts.append('<h3>正文</h3><ol>' + ''.join(entry(e, i == 0) for i, e in enumerate(content['items'])) + '</ol>')
    if content.get('flash'):
        parts.append('<h3>快讯</h3><ul>' + ''.join(entry(e) for e in content['flash']) + '</ul>')
    if not parts:
        parts.append('<p>这一期没有达到门槛的内容。</p>')
    headline = (content['items'][0] if content['items'] else {}).get('title')
    title = f'规则日报 · {report.edition_date}' + (f' — {headline}' if headline else '')
    return item(title, base + '/', ''.join(parts), f'daily-{report.edition_date}', report.created_at, '规则日报')

def brief_item(base: str, brief: Brief, urls: dict) -> str:
    content = brief.content_json
    parts = []
    for topic in content.get('topics', []):
        if not any(i in urls for i in topic.get('event_ids', [])):
            continue  # every event of the topic is off topic (topic.py)
        links = ''.join(f'<li><a href="{esc(urls[i][0])}">{esc(urls[i][1])}</a></li>' for i in topic.get('event_ids', []) if i in urls)
        parts.append(f'<h3>{esc(topic.get("title"))}</h3><p>{esc(topic.get("summary"))}</p>'
                     + (f'<p>为什么重要：{esc(topic["why"])}</p>' if topic.get('why') else '') + (f'<ul>{links}</ul>' if links else ''))
    stamp = datetime.fromisoformat(brief.created_at).astimezone(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')
    title = f'AI 今日简报 · {stamp}' + (f' — {content["headline"]}' if content.get('headline') else '')
    return item(title, base + '/', ''.join(parts) or '<p>没有话题。</p>', f'brief-{brief.id}', brief.created_at, 'AI 今日简报')

def daily_feed(s, base: str) -> str:
    """Rule-based editions and AI briefs, one item per issue, newest first."""
    reports = s.scalars(select(DailyReport).order_by(DailyReport.edition_date.desc()).limit(ISSUES_KEPT)).all()
    briefs = s.scalars(select(Brief).order_by(Brief.created_at.desc()).limit(ISSUES_KEPT)).all()
    from .topic import on_topic
    ids = {i for b in briefs for t in b.content_json.get('topics', []) for i in t.get('event_ids', [])}
    ids |= {e['event_id'] for r in reports for k in ('items', 'flash') for e in r.content_json.get(k, [])}
    known = s.scalars(select(Event).where(Event.id.in_(ids))).all() if ids else []
    urls = {e.id: (e.canonical_url, (e.insight_json or {}).get('title_zh') or e.title) for e in known if on_topic(e)}
    hidden = {e.id for e in known if not on_topic(e)}
    issues = [(r.created_at, daily_item(base, r, hidden)) for r in reports] + [(b.created_at, brief_item(base, b, urls)) for b in briefs]
    issues.sort(key=lambda pair: pair[0], reverse=True)
    return channel(base, '/feed/daily.xml', 'PulseRadar · 日报与今日简报',
                   f'每天 08:00 的规则日报与 AI 今日简报，各保留最近 {ISSUES_KEPT} 期。只在本机提供。', [x for _, x in issues])

def selected(s, category: str | None = None, at: datetime | None = None) -> list[dict]:
    """Leads whose relevance clears their tier's bar, last 7 days, one per story, newest first."""
    from .cluster import story_of
    at = at or datetime.now(timezone.utc)
    from .topic import on_topic_sql
    query = (select(Event).where(on_topic_sql(), event_listed(), Event.first_seen_at >= (at - timedelta(days=WINDOW_DAYS)).isoformat(),
                                 ~Event.id.in_(select(Feedback.event_id).where(Feedback.action == 'ignored')))
             .order_by(Event.first_seen_at.desc()))
    if category:
        query = query.where(func.json_extract(Event.insight_json, '$.category') == category)
    events = s.scalars(query.limit(2000)).all()
    signals = {}
    for event_id, tier, published, platform, byline in s.execute(select(EventSignal.event_id, Signal.tier, Signal.published_at, Signal.platform, Signal.byline)
                                                                 .join(Signal, Signal.id == EventSignal.signal_id).where(EventSignal.event_id.in_([e.id for e in events]))):
        signals.setdefault(event_id, []).append((tier, published, platform, byline))
    rows = []
    for event in events:
        found = signals.get(event.id, [])
        tier = best_tier([t for t, _, _, _ in found]) or 'T2'
        relevance = (event.insight_json or {}).get('relevance', 0)
        if relevance < THRESHOLDS.get(tier, 76):
            continue
        dates = sorted(p for _, p, _, _ in found if p)
        rows.append({'event': event, 'tier': tier, 'score': min(100, relevance + TIER_BONUS.get(tier, 0)), 'published': dates[0] if dates else event.first_seen_at,
                     'platforms': sorted({p for _, _, p, _ in found}), 'bylines': sorted({b for _, _, _, b in found if b})})
    # One item per story: the highest-scoring report speaks for it.
    stories = story_of(s, [r['event'].id for r in rows])
    best = {}
    for row in rows:
        key = stories.get(row['event'].id, row['event'].id)
        if key not in best or row['score'] > best[key]['score']:
            best[key] = row
    return sorted(best.values(), key=lambda r: (r['published'], r['event'].id), reverse=True)[:SELECTED_ITEMS]

def selected_feed(s, base: str, category: str | None = None) -> str:
    items = []
    for row in selected(s, category):
        event, insight = row['event'], row['event'].insight_json or {}
        source = ' · '.join(filter(None, [TIER_LABELS.get(row['tier']), '、'.join(row['bylines'][:3]) or '、'.join(row['platforms'])]))
        body = (f'<p>{esc(insight.get("what"))}</p>' + (f'<p>关注理由：{esc(insight["why"])}</p>' if insight.get('why') else '')
                + f'<p>相关度 {row["score"]}{" · " + esc(source) if source else ""}</p>'
                + (f'<p>原标题：{esc(event.title)}</p>' if insight.get('title_zh') and insight['title_zh'] != event.title else '')
                + f'<p><a href="{esc(event.canonical_url)}">阅读原文</a></p>')
        items.append(item(insight.get('title_zh') or event.title, event.canonical_url, body, event.id, row['published'], insight.get('category')))
    if category:
        return channel(base, f'/feed/category/{category}.xml', f'PulseRadar · {category}',
                       f'近 {WINDOW_DAYS} 天「{category}」里相关度达到门槛的线索，一件事一条。只在本机提供。', items)
    return channel(base, '/feed/selected.xml', 'PulseRadar · 高相关度线索',
                   f'近 {WINDOW_DAYS} 天相关度达到门槛（官方一手 60、准官方 65、其余 76）的线索，一件事一条，最多 {SELECTED_ITEMS} 条。只在本机提供。', items)

def is_category(name: str) -> bool:
    from .topic import OFF_TOPIC_CATEGORY
    return name in CATEGORIES and name != OFF_TOPIC_CATEGORY
