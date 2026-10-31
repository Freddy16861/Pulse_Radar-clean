# Task completion
1. Run backend tests: `.\.venv\Scripts\python.exe -m pytest -c backend/pyproject.toml backend/tests -q` (all must pass).
2. Frontend touched: `npm --prefix frontend run build` (runs `tsc -b`; must pass).
3. Schema touched: add numbered Alembic migration; verify upgrade on a DB copy.
4. Behavior change: update README.md and `docs/CONTRACTS.md` if API/data contract changed.
5. Service-affecting change: verify with `scripts/smoke.py` against running backend when feasible.
Lint: ruff (F, E9 only) via `scripts/check.ps1`; no formatter. Do not commit/push unless asked.
