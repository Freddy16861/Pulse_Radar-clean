# Tech stack
- Python >=3.11, venv at `.venv` (Windows: `.venv\Scripts\python.exe`); deps pinned in `backend/requirements.lock`, declared in `backend/pyproject.toml`.
- FastAPI + uvicorn, SQLAlchemy 2 (sync, SQLite WAL), Alembic, httpx, PyYAML, APScheduler 3.x, BeautifulSoup (web lists).
- Tests: pytest + pytest-asyncio (`asyncio_mode=auto`).
- Frontend: React 19, TypeScript, Vite 6, lucide-react (`frontend/`, npm lockfile).
- External: Pi CLI (RPC; entry via `PULSERADAR_PI_ENTRY` if not auto-found), Agent Reach / twitter-cli, Jina Reader, local Google Chrome (headless).
- Dependency upgrades require re-acceptance; never auto-update Pi or Agent Reach.
- Tracking: beads (`.beads`), Serena (python LS) enabled.
