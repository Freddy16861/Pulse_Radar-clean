# Conventions
- Terse, dense Python: flat modules in `backend/app`, little/no docstrings, single-quoted strings, compact one-line statements common. Match surrounding style.
- Sync SQLAlchemy via `db.Session`; schema changes via Alembic migration only.
- Each source = fetcher in `sources.py`; tests use recorded payloads in `backend/tests/fixtures` (no live network in tests).
- Commit messages: Chinese, describe user-visible behavior; trailing `Co-Authored-By` line per session attribution.
- User-facing docs/README are Chinese; update README feature list when adding behavior.
- Project .bat launchers: UTF-8 no BOM + CRLF, `chcp 65001`, `ping` for waits, `curl.exe -sf` health checks (global rule).
