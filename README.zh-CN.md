# PulseRadar · 脉冲雷达

[English](README.md)

个人本机 AI/科技情报与视频选题台。真实来源 → 去重事件 → AI 证据研究 → 三角度创意稿 → 人工编辑与 Markdown 导出。

## 功能概览

- 25 个来源：18 个免登录（HN、GitHub Trending、Hugging Face、B站、V2EX、知乎、抖音、今日头条、百度、掘金、微博、YouTube、RSS、Reddit、网页列表等），7 个需要专用账号登录（X、Instagram、Facebook、TikTok）。
- 只有科技与 AI：AI 加工后不属于"大众热点"（娱乐、社会、明星、生活类）且相关度 ≥ 60 的线索才会出现在任何地方——全部线索、今日简报、规则日报、趋势洞察、本机 RSS 输出；其余的照常存库（避免下次扫描重复加工），但不显示，也不能在筛选里选出来。门槛在 `config/app.yaml` 的 `topic.min_relevance`。还没 AI 加工的线索要等加工完才出现，加工顺序是官方一手与科技来源优先、热榜最后。
- 扫描 → AI 加工（中文标题、分类、相关度）→ 事件聚簇（多平台同一件事归一）→ 今日简报；另有不调用模型的规则日报。
- 选题雷达：从近 72 小时的线索里挑出适合做技术拆解视频的主题（有突破、有原理可讲、最好有演示、正在被讨论，整个科技领域，不限 AI），每个选题一张卡片：是什么、突破在哪、可拆解的原理、需核实、真实热度和原始链接；可点"想做/不想做/已做过"让它学你的口味。随扫描自动更新，也可手动"挑选题"。为它加了作品/演示/硬件来源：X 重点账号（马斯克、特斯拉、SpaceX、OpenAI、英伟达、Figure 等）、Reddit 科技与作品子版、科技公司官方 YouTube、Show HN/Hackaday/IEEE 机器人等 RSS、Hugging Face 每日论文。
- 全部线索按相关度、最新或热度排序，按分类、平台、公司/模型名筛选；旧文和无日期条目默认不刷屏。
- 趋势洞察数据看板、事件工作台（研究证据、三角度选题稿、草稿版本）、任务中心、设置页（来源健康、断更判断、产出频率、OPML、订阅试抓）。
- 本机 RSS 输出：`/feed/daily.xml`、`/feed/selected.xml`、`/feed/category/<分类>.xml`。
- 定时扫描 07:30 / 12:30 / 18:30，19:00 清理旧记录并备份；时区见 `config/app.yaml`（本机可在不提交的 `config/app.local.yaml` 里改），仅监听 `127.0.0.1:8765`。

## AI 层：官方 agy CLI（默认）或 Pi

用到模型的只有 6 处：AI 加工、事件聚簇、今日简报、选题雷达（随扫描自动串起来），证据研究、选题稿（手动点）。抓取、去重、热度、排序、规则日报、趋势看板、RSS 输出都不调用模型。

- 默认 `config/app.yaml` 的 `ai.backend: agy`：用官方 Antigravity CLI（`agy`）和你在 agy 里登录的账号，不经过 Pi。需要先在终端运行一次 `agy` 登录；可执行文件自动从 PATH 或 `%LOCALAPPDATA%\antigravity` 查找，找不到时用环境变量 `PULSERADAR_AGY` 指定路径。
- 模型：加工/聚簇/简报/选题用 `ai.agy_model`（gemini-3.8-flash-low，实测一批 20 条约 30 秒），研究用 `ai.agy_research_model`（medium）。
- agy 下 AI 加工最多 3 批同时跑（`ai.agy_parallel_batches`），遇到限流自动降为逐批；研究和选题稿走独立通道，后台正在扫描或加工时点了也立即开始。
- 安全：agy 自带命令行、读写文件、浏览器等工具且不能关闭，PulseRadar 在专用工作目录 `data/agy/` 用 hook 拦截全部工具调用；只有研究能用项目自带的 `pulseradar_read`，且只能读许可域名的公开页面。GitHub 仓库、Hugging Face 模型首页直接读 README；其他页面先用 Jina Reader，Jina 限流或拒绝时自动直接读原网页。不需要申请任何 key。不修改你全局的 agy 配置。详见 [接口与数据契约](docs/CONTRACTS.md) 的 agy 一节。
- 切回 Pi：把 `ai.backend` 改成 `pi` 后重启服务，行为与改造前相同（单队列、逐批）。改造前的版本另有 git 标签 `baseline-pi-before-agy`。

每项功能的具体规则、阈值和实测记录见 [功能说明](docs/FEATURES.md)。

## 启动与停止

- 双击项目根目录的 `start-server.bat`：前端源码比构建产物新时先自动重新构建，再在后台启动服务（不留窗口），就绪后打开 http://127.0.0.1:8765 。已在运行时复用现有进程，只打开浏览器。8765 端口被别的程序占用时报错，不会误认，也不会结束那个程序。
- 双击 `stop-server.bat` 停止：只结束 `start-server.bat` 记录过、并核对了进程号、启动时间和命令行的进程及其子进程（含扫描时的无头浏览器）。没在运行时直接提示，重复执行安全。
- 进程记录和服务日志在 `.local-server\`（`backend.stderr.log`）。失败时窗口会保留并显示中文原因。
- 首次使用 Instagram、Facebook、TikTok 来源，或来源显示"登录已失效"时，双击 `login-pulseradar.bat`：它用专用配置目录打开一个普通 Chrome 窗口（与日常 Chrome 分开），在里面登录专用账号（TikTok 建议用手机扫码），登录完关闭窗口即可。扫描进行中时它会提示稍后再试；登录窗口开着时，这三个来源的扫描会显示"专用浏览器正被登录窗口占用"。
- 需要在前台看日志时，可在项目目录执行 `.\scripts\start.ps1`。前端生产构建由后端托管，不需要再启动 Vite。
- 登录自启动（经确认保留的例外）：当前用户登录时，计划任务 `PulseRadar-Local` 运行 `scripts
un-background.ps1`，它走和 `start-server.bat` 相同的启动器（不开浏览器），所以 `stop-server.bat` 一样能停掉。应用本身只维护一个调度器，计划任务不重复安排采集。隐藏进程不是 Windows Service，退出登录、关机、睡眠均不能保证继续工作。新机器需要时运行 `scripts\install-startup.ps1` 注册。

## 安装与重建

依赖只安装在项目 `.venv` 和 `frontend/node_modules`，未改变全局 Python 环境。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend
equirements.lock
npm --prefix frontend ci
npm --prefix frontend run build
.\start-server.bat
```

`requirements.lock` 与 npm lock 文件记录本机验收版本（`backend/pyproject.toml` 列出同样的直接依赖）。升级依赖后必须重新验收，不自动更新 Pi 或 Agent Reach。

开发：一个终端运行 `scripts/dev.ps1`，另一个运行 `npm --prefix frontend run dev`。后端路由按领域分在 `backend/app/routes_*.py`（来源、任务、事件、简报日报、RSS 输出），`main.py` 只负责应用启动、本机访问检查和挂载。

## 测试与检查

```powershell
.\scripts\check.ps1
```

依次运行 ruff（只查未定义名称、未用导入、语法错误，不改代码风格）、后端 pytest、前端 `tsc` 和 vitest，任一步失败即停止。本仓库已设置 `git config core.hooksPath .githooks`，提交前自动运行它；临时跳过用 `git commit --no-verify`。新克隆的仓库需要自己执行一次这条 `git config`。

```powershell
python scripts/audit.py
python scripts/audit.py --pi
.\.venv\Scripts\python.exe scripts/smoke.py
```

`audit.py --pi` 会调用一次当前默认模型；禁用工具、MCP 和其他扩展，只加载已有的模型提供商。`smoke.py` 要求后端已启动，会执行真实扫描；扫描间隔内返回已有任务，不重新请求来源。

## 界面语言

界面右上角有语言下拉框：English（默认）、简体中文、日本語、한국어、Español、Français、Deutsch。切换即时生效、不丢页面状态，选择记在浏览器里（`localStorage` 的 `pulseradar.lang`）。后端写出的内容（AI 摘要、简报、日报、研究报告、选题稿）原文是中文：切到其他语言时，页面先显示原文，同时请求 `POST /api/translate`，后端用现有 agy/Pi 通道分批翻译并缓存到 `translations` 表（同一段文字同一语言只翻一次），完成后页面自动刷新为译文；AI 分类、信源等级、状态、错误码、任务日志由前端按键翻译，不耗 AI。来源网站自己的标题、作者名保持原样。

文案在 `frontend/src/i18n/locales/<语言>.js`（扁平键值，`{变量}` 占位），英语 `en.js` 是基准。加新语言：复制 `en.js` 翻译，在 `frontend/src/i18n/index.ts` 的 `LANGUAGES` 登记；改完运行 `node <skill>/scripts/check-locales.mjs frontend/src/i18n/locales` 确认键一致。默认语言在 `index.ts` 的 `DEFAULT_LANGUAGE`。

## 本机 RSS 输出只给本机阅读器

服务仍然只监听 `127.0.0.1:8765`，订阅地址和其他接口一样检查 Host 与 Origin（Host 只能是 127.0.0.1 或 localhost），不加 CORS。所以只有运行在这台电脑上的 RSS 阅读器（如本机的 NetNewsWire、Fluent Reader、Thunderbird）能订阅；手机、其他电脑和在线阅读服务（Feedly、Inoreader 等由服务器替你拉取的）都访问不到。公网只读浏览现通过独立的 8766 网关与 Cloudflare Tunnel 提供，配置与启停见 [公网访问说明](docs/PUBLIC_ACCESS.md)；本机 RSS 接口仍不对外开放，不要直接改管理服务的监听地址。条目链接指向原文；PulseRadar 没有单条线索的网页，日报和简报条目链接到本机首页。

## 配置和数据

- `config/app.yaml`：应用时区、调度与预算；修改后重启后端生效。
- `config/sources.yaml`：首次初始化的来源种子；之后以数据库为准，可通过 UI/API 修改来源状态。
- `config/pi-tools.ts`：研究工具的许可域名与工具权限；没有 shell、文件读取、写入、发布工具。
- `data/pulseradar.db`：本地数据库；`data/backups`：SQLite backup API 备份。
- `data/scheduler-state.json`：已处理扫描时段与最后备份记录。
- `logs/tasks.jsonl`：受控任务阶段和工具摘要，DB 的 `task_events` 是正式记录。
- 保留期（`config/app.yaml` 的 `retention`）：每天 19:00 备份前清理 90 天前的榜位/互动快照（每个条目保留第一次和最近一次）和 30 天前已结束任务的进度记录，然后压缩数据库；任务本身、条目、事件、简报都不删除。结果记在 `data/scheduler-state.json` 的 `last_prune`。
- 频道画像和人工草稿存于数据库；用户手动修改草稿会生成新版本。
- `ai.backend: pi` 时复用 Pi 的 provider/model，不复制凭据；Antigravity 提供商仅加载已安装的入口。

如 Pi 安装位置不能自动发现，可通过环境变量 `PULSERADAR_PI_ENTRY` 指定 CLI 的 JavaScript 入口。不得将密钥写入这个变量。

## 数据与能力限制

排序使用频道相关度、信源等级、事件热度与榜位，是低置信度启发式，不是爆款概率；热度只数我们采集到的来源，没有覆盖到的平台不计入。没有可靠发布时间和互动指标时保持为空。跨平台合并：相同规范化 URL 直接合并；不同 URL 由事件聚簇（文字召回 + 模型判断）归成同一事件，每次判断都保存在 event_relations 里可查，判断错了可在详情页拆开。

Jina Reader 可能返回缓存；采集时间不等于原文发布时间或页面实时更新时间。`Published Time` 元数据不作为缓存新鲜度证明。

研究只允许访问许可域名。未成功读取的链接不得当证据；结构校验无法保证每句事实都正确，发布前仍需人工核实。创意只依据已保存研究，不能把官方宣传变成独立实测结论。

尚未验收：连续 7 天无人干预稳定性、1–2 周选题质量；暂不包含跨语言机会差、对标视频字幕/评论拆解、更多登录态平台、复杂模型路由、向量语义检索。

各功能的详细规则与实测记录见 [功能说明](docs/FEATURES.md)；另见 [环境审计](docs/ENV_AUDIT.md)、[实施与验收状态](docs/IMPLEMENTATION_PLAN.md)、[接口与数据契约](docs/CONTRACTS.md)。原始 v1.0 设计文档内容未改，已移到 [docs/PulseRadar_个人AI情报与视频选题系统_完整架构设计_v1.0.md](docs/PulseRadar_个人AI情报与视频选题系统_完整架构设计_v1.0.md)。

## 许可

[MIT](LICENSE)。部分规则和算法改编自 AIHOT（MIT），见 [NOTICE](NOTICE)。
