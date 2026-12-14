# PulseRadar

**A personal, local-first AI and tech news radar that turns 25 sources into deduplicated events, evidence-backed research and video topic ideas.**

[中文说明](README.zh-CN.md)

PulseRadar runs on your own Windows PC. It scans public sources on a schedule, uses an AI model to translate, classify and score each item, groups the same story across platforms into one event, and builds a daily brief. For video makers, a topic radar picks stories worth a technical breakdown and learns from your "want / don't want / done" feedback.

## Features

- **25 sources:** 18 need no login (Hacker News, GitHub Trending, Hugging Face, Reddit, YouTube, RSS, Bilibili, V2EX, Zhihu, Weibo and more). 7 use a dedicated logged-in browser profile (X, Instagram, Facebook, TikTok).
- **Tech and AI only:** items below the relevance threshold (`topic.min_relevance` in `config/app.yaml`) are stored but never shown.
- **Pipeline:** scan → AI processing (title, category, relevance) → event clustering across platforms → daily brief, plus a rule-based daily report that uses no model.
- **Topic radar:** cards for stories worth a breakdown video: what it is, what's new, the principle to explain, what to verify, and links.
- **Workbench:** trend dashboard, event workspace with evidence research and three-angle drafts, task center, source health settings, OPML import.
- **Local RSS output:** `/feed/daily.xml`, `/feed/selected.xml`, `/feed/category/<name>.xml`.
- **Scheduler:** scans at 07:30, 12:30 and 18:30, then cleanup and backup at 19:00. The time zone is set in `config/app.yaml` and can be overridden in an uncommitted `config/app.local.yaml`.
- **UI languages:** English (default), Simplified Chinese, Japanese, Korean, Spanish, French, German.

The server listens on `127.0.0.1:8765` only.

## AI backend

Only six features call a model: processing, clustering, daily brief, topic radar, evidence research and drafts. Scanning, deduplication, ranking, the rule-based report, dashboards and RSS do not.

- **Default (`ai.backend: agy`):** uses the official Antigravity CLI with your own `agy` login. Run `agy` once in a terminal to sign in. Set `PULSERADAR_AGY` if the executable is not on `PATH`.
- **Alternative (`ai.backend: pi`):** uses the Pi CLI and its configured provider.
- **Sandboxing:** all agy tool calls are blocked by a hook in `data/agy/`. Research can only read public pages on an allow-list of domains through the built-in `pulseradar_read` tool. No API keys are needed.

## Install

Windows, Python 3 and Node.js:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.lock
npm --prefix frontend ci
npm --prefix frontend run build
.\start-server.bat
```

`start-server.bat` starts the server in the background and opens http://127.0.0.1:8765. `stop-server.bat` stops only the processes it started. For logged-in sources, run `login-pulseradar.bat` once and sign in to the dedicated accounts in the window it opens.

For development, run `scripts/dev.ps1` in one terminal and `npm --prefix frontend run dev` in another.

## Tests

```powershell
.\scripts\check.ps1
```

This runs ruff, backend pytest, frontend `tsc` and vitest. To run it before every commit, set `git config core.hooksPath .githooks`.

## Configuration and data

- `config/app.yaml`: time zone, schedule, budgets, retention.
- `config/sources.yaml`: initial source list. After the first run, sources are managed in the UI.
- `config/pi-tools.ts`: domain allow-list and tool permissions for research.
- `data/pulseradar.db`: local SQLite database, with backups in `data/backups/`.

## Limits

Ranking is a heuristic, not a prediction of views. Heat only counts the sources PulseRadar collects. Research only reads allow-listed domains, and every fact still needs human checking before publishing.

More detail: [features](docs/FEATURES.md), [contracts](docs/CONTRACTS.md), [public access](docs/PUBLIC_ACCESS.md).

## License

[MIT](LICENSE). Some rules and small algorithms are adapted from [AIHOT](https://github.com/KKKKhazix/AIHOT) under the MIT License; see [NOTICE](NOTICE).
