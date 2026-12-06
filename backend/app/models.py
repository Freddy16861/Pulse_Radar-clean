from datetime import datetime, timezone
from uuid import uuid4
from sqlalchemy import JSON, Boolean, Float, ForeignKey, Index, Text, UniqueConstraint, CheckConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

def now():
    return datetime.now(timezone.utc).isoformat()

def uid():
    return uuid4().hex

class Base(DeclarativeBase):
    pass

class Source(Base):
    __tablename__ = 'sources'
    id: Mapped[str] = mapped_column(primary_key=True)
    name: Mapped[str]
    platform: Mapped[str]
    board: Mapped[str]
    url: Mapped[str]
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    min_interval_minutes: Mapped[int] = mapped_column(default=60)
    last_success_at: Mapped[str | None]
    last_attempt_at: Mapped[str | None]
    last_error: Mapped[str | None]
    consecutive_failures: Mapped[int] = mapped_column(default=0)
    # Multi-feed sources: {'channels': [...]} for YouTube, {'feeds': [...]} for RSS, {'subreddits': [...]} for Reddit.
    config_json: Mapped[dict] = mapped_column(JSON, default=dict)
    # Source tier (tiers.py): T1 official first-hand, T1_5 official/quasi-official, T2 media and people, HOT hot lists.
    tier: Mapped[str] = mapped_column(default='T2')

class FetchRun(Base):
    __tablename__ = 'fetch_runs'
    id: Mapped[str] = mapped_column(primary_key=True, default=uid)
    source_id: Mapped[str] = mapped_column(ForeignKey('sources.id'))
    task_id: Mapped[str] = mapped_column(ForeignKey('task_runs.id'))
    started_at: Mapped[str] = mapped_column(default=now)
    finished_at: Mapped[str | None]
    status: Mapped[str] = mapped_column(default='running')
    count: Mapped[int] = mapped_column(default=0)
    raw_count: Mapped[int] = mapped_column(default=0)
    parser_version: Mapped[str] = mapped_column(default='jina-markdown-v1')
    duration_ms: Mapped[int] = mapped_column(default=0)
    error_code: Mapped[str | None]
    upstream_fetched_at: Mapped[str | None]

class Signal(Base):
    __tablename__ = 'raw_signals'
    __table_args__ = (UniqueConstraint('platform', 'external_id'),)
    id: Mapped[str] = mapped_column(primary_key=True, default=uid)
    platform: Mapped[str]
    external_id: Mapped[str]
    canonical_url: Mapped[str] = mapped_column(index=True)
    title: Mapped[str]
    published_at: Mapped[str | None]
    first_seen_at: Mapped[str] = mapped_column(default=now)
    last_seen_at: Mapped[str] = mapped_column(default=now)
    summary: Mapped[str | None] = mapped_column(Text)
    byline: Mapped[str | None]
    # Most first-hand tier of the feeds/accounts that carried it; null for signals stored before tiers.
    tier: Mapped[str | None]

class Snapshot(Base):
    __tablename__ = 'metric_snapshots'
    __table_args__ = (UniqueConstraint('fetch_run_id', 'signal_id'), Index('ix_snapshot_signal_time', 'signal_id', 'observed_at'))
    id: Mapped[str] = mapped_column(primary_key=True, default=uid)
    source_id: Mapped[str] = mapped_column(ForeignKey('sources.id'))
    signal_id: Mapped[str] = mapped_column(ForeignKey('raw_signals.id'))
    fetch_run_id: Mapped[str] = mapped_column(ForeignKey('fetch_runs.id'))
    observed_at: Mapped[str] = mapped_column(default=now)
    rank: Mapped[int]
    metrics_json: Mapped[dict] = mapped_column(JSON, default=dict)

class Event(Base):
    __tablename__ = 'events'
    __table_args__ = (Index('ix_event_stage_time', 'stage', 'first_seen_at'),)
    id: Mapped[str] = mapped_column(primary_key=True, default=uid)
    canonical_url: Mapped[str] = mapped_column(unique=True)
    title: Mapped[str]
    category: Mapped[str] = mapped_column(default='technology')
    stage: Mapped[str] = mapped_column(default='new')
    first_seen_at: Mapped[str] = mapped_column(default=now)
    updated_at: Mapped[str] = mapped_column(default=now)
    score_json: Mapped[dict] = mapped_column(JSON, default=dict)
    verified_state: Mapped[str] = mapped_column(default='unverified')
    # AI digest of the event (Chinese title, one-liner, category, relevance); null until processed.
    insight_json: Mapped[dict | None] = mapped_column(JSON)

class EventSignal(Base):
    __tablename__ = 'event_signals'
    event_id: Mapped[str] = mapped_column(ForeignKey('events.id'), primary_key=True)
    signal_id: Mapped[str] = mapped_column(ForeignKey('raw_signals.id'), primary_key=True)
    link_reason: Mapped[str] = mapped_column(default='canonical_url')
    confidence: Mapped[float] = mapped_column(Float, default=1.0)

class Task(Base):
    __tablename__ = 'task_runs'
    __table_args__ = (CheckConstraint("status in ('queued','running','succeeded','partial','failed','cancelling','cancelled','interrupted','retry_wait')"), Index('ix_task_status_priority', 'status', 'priority', 'created_at'))
    id: Mapped[str] = mapped_column(primary_key=True, default=uid)
    task_type: Mapped[str]
    event_id: Mapped[str | None] = mapped_column(ForeignKey('events.id'))
    status: Mapped[str] = mapped_column(default='queued')
    priority: Mapped[int] = mapped_column(default=50)
    idempotency_key: Mapped[str | None] = mapped_column(unique=True)
    payload_json: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[str] = mapped_column(default=now)
    started_at: Mapped[str | None]
    finished_at: Mapped[str | None]
    error_code: Mapped[str | None]
    error_message: Mapped[str | None]
    result_ref: Mapped[str | None]
    retry_count: Mapped[int] = mapped_column(default=0)

class TaskEvent(Base):
    __tablename__ = 'task_events'
    __table_args__ = (UniqueConstraint('task_id', 'sequence'),)
    id: Mapped[str] = mapped_column(primary_key=True, default=uid)
    task_id: Mapped[str] = mapped_column(ForeignKey('task_runs.id'), index=True)
    sequence: Mapped[int]
    kind: Mapped[str]
    payload_json: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[str] = mapped_column(default=now)

class Report(Base):
    __tablename__ = 'research_reports'
    id: Mapped[str] = mapped_column(primary_key=True, default=uid)
    event_id: Mapped[str] = mapped_column(ForeignKey('events.id'))
    task_id: Mapped[str] = mapped_column(ForeignKey('task_runs.id'), unique=True)
    report_json: Mapped[dict] = mapped_column(JSON)
    model_name: Mapped[str]
    created_at: Mapped[str] = mapped_column(default=now)

class Claim(Base):
    __tablename__ = 'evidence_claims'
    id: Mapped[str] = mapped_column(primary_key=True, default=uid)
    event_id: Mapped[str] = mapped_column(ForeignKey('events.id'))
    report_id: Mapped[str] = mapped_column(ForeignKey('research_reports.id'))
    claim_text: Mapped[str] = mapped_column(Text)
    status: Mapped[str]
    evidence_urls_json: Mapped[list] = mapped_column(JSON, default=list)

class Profile(Base):
    __tablename__ = 'creator_profiles'
    id: Mapped[str] = mapped_column(primary_key=True)
    name: Mapped[str]
    language: Mapped[str] = mapped_column(default='zh-CN')
    preferences_json: Mapped[dict] = mapped_column(JSON, default=dict)

class Idea(Base):
    __tablename__ = 'idea_drafts'
    id: Mapped[str] = mapped_column(primary_key=True, default=uid)
    event_id: Mapped[str] = mapped_column(ForeignKey('events.id'))
    profile_id: Mapped[str] = mapped_column(ForeignKey('creator_profiles.id'))
    source_research_id: Mapped[str] = mapped_column(ForeignKey('research_reports.id'))
    content_json: Mapped[dict] = mapped_column(JSON)
    version: Mapped[int] = mapped_column(default=1)
    created_at: Mapped[str] = mapped_column(default=now)

class Feedback(Base):
    __tablename__ = 'user_feedback'
    id: Mapped[str] = mapped_column(primary_key=True, default=uid)
    event_id: Mapped[str] = mapped_column(ForeignKey('events.id'), index=True)
    action: Mapped[str]
    note: Mapped[str] = mapped_column(Text, default='')
    created_at: Mapped[str] = mapped_column(default=now)

class Brief(Base):
    """A generated daily brief: topics that merge related events across platforms. Each run is a new snapshot."""
    __tablename__ = 'briefs'
    id: Mapped[str] = mapped_column(primary_key=True, default=uid)
    task_id: Mapped[str] = mapped_column(ForeignKey('task_runs.id'), unique=True)
    created_at: Mapped[str] = mapped_column(default=now, index=True)
    model_name: Mapped[str]
    content_json: Mapped[dict] = mapped_column(JSON)

class Story(Base):
    """A persistent event cluster: reports of one real-world occurrence and its direct developments (cluster.py)."""
    __tablename__ = 'stories'
    id: Mapped[str] = mapped_column(primary_key=True, default=uid)
    created_at: Mapped[str] = mapped_column(default=now)

class EventCluster(Base):
    """Where an event (one canonical URL) belongs. status 'pending' rows wait for a judgement; locked rows were set by hand."""
    __tablename__ = 'event_clusters'
    __table_args__ = (Index('ix_event_cluster_story', 'story_id'),)
    event_id: Mapped[str] = mapped_column(ForeignKey('events.id'), primary_key=True)
    status: Mapped[str] = mapped_column(default='pending')
    story_id: Mapped[str | None] = mapped_column(ForeignKey('stories.id'))
    # Reports of the same occurrence share this label inside a story; a development gets its own.
    occurrence_id: Mapped[str | None]
    # root (started the story), occurrence (same happening), development (a direct follow-up), roundup (multi-topic digest, never joins).
    role: Mapped[str | None]
    relation: Mapped[str | None]
    confidence: Mapped[float | None] = mapped_column(Float)
    matched_event_id: Mapped[str | None]
    # pi / lexical (near-identical text) / root (no candidate) / unjudged (gave up after failed calls) / manual.
    method: Mapped[str | None]
    model: Mapped[str | None]
    attempts: Mapped[int] = mapped_column(default=0)
    locked: Mapped[bool] = mapped_column(Boolean, default=False)
    decided_at: Mapped[str | None]

class EventRelation(Base):
    """Every relation the model gave between a new event and a candidate, kept as the audit trail of clustering."""
    __tablename__ = 'event_relations'
    __table_args__ = (Index('ix_event_relation_event', 'event_id'),)
    id: Mapped[str] = mapped_column(primary_key=True, default=uid)
    event_id: Mapped[str] = mapped_column(ForeignKey('events.id'))
    candidate_event_id: Mapped[str] = mapped_column(ForeignKey('events.id'))
    relation: Mapped[str]
    confidence: Mapped[float] = mapped_column(Float)
    note: Mapped[str] = mapped_column(Text, default='')
    similarity: Mapped[float] = mapped_column(Float)
    model: Mapped[str]
    prompt_version: Mapped[str]
    task_id: Mapped[str | None] = mapped_column(ForeignKey('task_runs.id'))
    created_at: Mapped[str] = mapped_column(default=now)

class DailyReport(Base):
    """A rule-based daily edition (daily.py), one per local edition date; written once, never rewritten."""
    __tablename__ = 'daily_reports'
    id: Mapped[str] = mapped_column(primary_key=True, default=uid)
    edition_date: Mapped[str] = mapped_column(unique=True)
    window_start: Mapped[str]
    window_end: Mapped[str]
    created_at: Mapped[str] = mapped_column(default=now)
    rule_version: Mapped[str]
    content_json: Mapped[dict] = mapped_column(JSON)

class FeedState(Base):
    """What the last successful read of one feed URL said about itself (sources.conditional_get).

    The validators (ETag, Last-Modified) are sent back on the next read; a 304 at the same final URL
    means "nothing new". Saved only together with the ingest of that read, so a crash never skips items.
    """
    __tablename__ = 'feed_states'
    source_id: Mapped[str] = mapped_column(ForeignKey('sources.id'), primary_key=True)
    url: Mapped[str] = mapped_column(primary_key=True)
    etag: Mapped[str | None]
    last_modified: Mapped[str | None]
    # Final URL after redirects: a 304 from a different destination says nothing about this feed.
    response_url: Mapped[str | None]
    # Parsing settings the validators were taken under (web lists); a change forces a full read.
    config_hash: Mapped[str] = mapped_column(default='')
    checked_at: Mapped[str] = mapped_column(default=now)
    # Last read that returned content (200), as opposed to 304.
    changed_at: Mapped[str | None]
    # UTC days (YYYY-MM-DD) the feed's entries were published on, last 90 days (cadence.py); null until a full read.
    output_days: Mapped[list | None] = mapped_column(JSON)
    # Newest publication day the feed lists, of any age: tells "quiet for months" from "never read".
    last_entry_day: Mapped[str | None]

def asdict(row):
    return {c.name: getattr(row, c.name) for c in row.__table__.columns}

class Translation(Base):
    """A translation of one backend-written text (AI summaries, briefs, reports) into a UI language, cached by hash (translate.py)."""
    __tablename__ = 'translations'
    key: Mapped[str] = mapped_column(primary_key=True)
    lang: Mapped[str] = mapped_column(index=True)
    text: Mapped[str] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(default=now)

class TopicScore(Base):
    """Topic radar (topics.py): one event's video-topic scores, kept so each event is scored once per input, and the user's verdict on it."""
    __tablename__ = 'topic_scores'
    event_id: Mapped[str] = mapped_column(ForeignKey('events.id'), primary_key=True)
    input_hash: Mapped[str]
    screen: Mapped[int | None] = mapped_column(default=None)
    detail_json: Mapped[dict | None] = mapped_column(JSON, default=None)
    model_name: Mapped[str] = mapped_column(default='')
    scored_at: Mapped[str] = mapped_column(default=now)
    verdict: Mapped[str | None] = mapped_column(default=None, index=True)
    verdict_at: Mapped[str | None] = mapped_column(default=None)

class TopicReport(Base):
    """One topic radar run: the picked video topics with their cards. Each run is a new snapshot."""
    __tablename__ = 'topic_reports'
    id: Mapped[str] = mapped_column(primary_key=True, default=uid)
    task_id: Mapped[str] = mapped_column(ForeignKey('task_runs.id'), unique=True)
    created_at: Mapped[str] = mapped_column(default=now, index=True)
    model_name: Mapped[str]
    content_json: Mapped[dict] = mapped_column(JSON)
