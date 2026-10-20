"""On topic: PulseRadar is about tech and AI. One rule decides what any page, brief, report or feed may show.

An event is on topic when the AI digest has read it, did not put it in 大众热点 (entertainment, society,
celebrity and lifestyle chatter) and gave it at least `topic.min_relevance` (default 60) for the channel.
Off-topic events stay in the database (so the next scan recognises them and the model never reads
them twice), but nothing displays them. Events not digested yet wait for the digest after each scan,
which reads official and tech sources first (digest.pending_events) so the backlog is hot-list chatter.
"""
from sqlalchemy import and_, func
from .models import Event
from .settings import CONFIG

OFF_TOPIC_CATEGORY = '大众热点'

def min_relevance():
    return int((CONFIG.get('topic') or {}).get('min_relevance', 60))

def on_topic(event):
    insight = event.insight_json or {}
    return bool(insight) and insight.get('category') != OFF_TOPIC_CATEGORY and (insight.get('relevance') or 0) >= min_relevance()

def on_topic_sql():
    """The same rule as a SQL condition on Event."""
    return and_(Event.insight_json.is_not(None),
                func.coalesce(func.json_extract(Event.insight_json, '$.category'), '') != OFF_TOPIC_CATEGORY,
                func.coalesce(func.json_extract(Event.insight_json, '$.relevance'), 0) >= min_relevance())
