# Commands (PowerShell, from repo root)
- Run: double-click `start-server.bat` (rebuilds stale frontend, hidden bg via `.project-launcher/server.ps1`, PID recorded in `.local-server/`, opens browser); `stop-server.bat` (verified PID tree only); foreground: `.\scripts\start.ps1`; log `.local-server\backend.stderr.log`. Logon task `PulseRadar-Local` -> `scripts/run-background.ps1` -> same launcher (kept by user choice).
- Dev: `scripts/dev.ps1` (backend) + `npm --prefix frontend run dev`.
- Install: `python -m venv .venv`; `.\.venv\Scripts\python.exe -m pip install -r backend\requirements.lock`; `npm --prefix frontend ci`; `npm --prefix frontend run build`.
- All checks: `.\scripts\check.ps1` (ruff F/E9, pytest, tsc, vitest); also the pre-commit hook via `core.hooksPath .githooks`.
- Tests only: `.\.venv\Scripts\python.exe -m pytest -c backend/pyproject.toml backend/tests -q`
- Audit: `python scripts/audit.py` (`--pi` calls the real model once). Smoke: `.\.venv\Scripts\python.exe scripts/smoke.py` (needs running backend; performs a real scan).
- Login for social sources: `login-pulseradar.bat`.
- Serena `find_file` on `.` pulls in `.venv`/node_modules; scope to `backend/app`, `backend/tests`, `scripts`.
