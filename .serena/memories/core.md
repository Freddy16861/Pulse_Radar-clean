# PulseRadar core
Local-only AI/tech intelligence + video topic desk. Pipeline: sources -> dedupe events -> AI digest -> clustering -> daily brief -> Pi evidence research -> 3-angle creative drafts. Single user, 127.0.0.1:8765 only.

## Layout
- `backend/app/` FastAPI app (flat modules): `main.py` app/lifespan/local_only/mount, `routes_sources|tasks|events|reports|feeds.py` API routes (APIRouter), `retention.py` daily prune+VACUUM, `sources.py` per-platform fetchers, `models.py` SQLAlchemy, `db.py` engine+alembic init, `scheduler.py` APScheduler, `tasks.py` controlled tasks, `pi_bridge.py` Pi RPC, `cluster/digest/brief/daily/heat/ranking/tiers/cadence/freshness/opml/outfeeds/insights/research/creative/social.py` feature logic.
- `backend/alembic/versions/NNN_*.py` sequential migrations (001..011); new schema => new numbered migration.
- `backend/tests/` pytest + `fixtures/` (recorded platform payloads).
- `frontend/src` React 19 + Vite; prod build is served by backend (no Vite needed in prod).
- `config/app.yaml` (tz, schedule, budget; restart to apply), `config/sources.yaml` (seed only; DB is source of truth after init), `config/pi-tools.ts`.
- `scripts/` ps1 start/stop/dev, `audit.py`, `smoke.py`. Root `start-server.bat`, `stop-server.bat`, `login-pulseradar.bat`; `scripts/check.ps1`, `scripts/ensure-frontend.ps1`.
- `docs/` CONTRACTS.md (API/data contracts), ENV_AUDIT.md, IMPLEMENTATION_PLAN.md. README.md is overview+usage; detailed feature rules in docs/FEATURES.md (Chinese). Architecture doc v1.0 in docs/.

## Invariants
- User-supplied/network URLs fetched by the backend go through `sources.resolved_public` hook (scan feeds, preview, direct article reads).
- Listen on 127.0.0.1 only; Host/Origin checked (no testserver), no CORS. Never change bind address.
- Timezone from `config/app.yaml`, overridden per machine by untracked `config/app.local.yaml`; tests pin `Asia/Shanghai` (conftest).
- Secrets never written to project or printed (X cookies from `~/.agent-reach/config.yaml` / env).
- Research may only use allow-listed domains; unread links are not evidence.
- Manual edits (event splits, draft versions) must not be overwritten by automation.
- Missing publish time/metrics stay null, never guessed.
- Tech/AI only (user requirement 2026-10-20): every user-facing surface (events list, categories, brief, daily, insights, /feed/*) must filter with `topic.on_topic`/`on_topic_sql` (digested, not 大众热点, relevance >= topic.min_relevance=60). Off-topic rows stay in DB but are never shown. Any new surface must apply it too.
- Social platforms (IG/FB/TikTok) use dedicated Chrome profile `data/browser-profile`, throwaway accounts, low frequency.
- Data: `data/pulseradar.db` (SQLite WAL), `data/backups`, `logs/`.

See `mem:tech_stack`, `mem:suggested_commands`, `mem:conventions`, `mem:task_completion`.
