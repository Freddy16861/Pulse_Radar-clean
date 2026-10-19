# PulseRadar · 脉冲雷达

个人本机 AI/科技情报与视频选题台。真实来源 → 去重事件 → Pi 证据研究 → 三角度创意稿 → 人工编辑与 Markdown 导出。

## 当前可用

- 24 个来源。免登录 17 个：HN、GitHub Trending（Agent Reach 推荐的 Jina Reader 后端）；Hugging Face 官方 API、B站综合热门、V2EX 最热、知乎热榜、抖音热榜、今日头条热榜、百度热搜、掘金热榜、B站热搜词（直接读取公开接口）；微博科技热搜、微博热搜、B站知识区排行（后台无头浏览器，无需登录）；YouTube 关注频道、RSS 订阅（AI 官方博客与量子位、少数派、IT之家）、Reddit 热门（订阅源，只收近 7 天发布，可在设置页编辑）。需要登录 7 个：X 热门榜（美国）、X 探索推荐、Instagram 探索与 Reels、Instagram 关注账号、Facebook Reels、TikTok 探索、TikTok 为你推荐。
- Reddit：读官方 RSS（匿名 .json 已被封），默认 r/popular + AI 子版（LocalLLaMA、singularity、OpenAI、ClaudeAI、MachineLearning，后者合并成一个订阅）。RSS 没有点赞/评论数；匿名每分钟只允许 1 次请求，所以这个来源一次扫描约 1 分钟。外链帖子使用被链接文章的地址，能和 HN 等平台的同一篇文章合并。
- X：用 twitter-cli 和 Agent Reach 里配置的专用账号 Cookie（`~/.agent-reach/config.yaml`，或环境变量 `TWITTER_AUTH_TOKEN`/`TWITTER_CT0`）读 X 官方接口：热门榜（地点由 `config_json.woeid` 决定，默认美国）和探索页"为你推荐"（新闻式热点，带讨论量，按账号兴趣推荐）。不打开浏览器。凭据只在进程内使用，不写入项目、不打印。
- Instagram、Facebook、TikTok：扫描时在后台启动无头 Chrome（本机 Google Chrome，不另下载浏览器），复用专用配置目录 `data/browser-profile` 里登录的专用账号，只收集平台网页自己请求到的数据：Instagram 探索页与 Reels（赞、评论）、Facebook Reels（赞、评论、分享）、TikTok 探索页与"为你推荐"（播放、赞、评论、分享）。TikTok 探索页按 IP 所在地区推荐（登录与否都一样）；"为你推荐"、Instagram、Facebook 按登录账号的兴趣推荐，想多看 AI 内容，要在手机上用专用账号关注 AI 账号、给 AI 视频点赞，并用 TikTok"内容偏好 → 过滤关键词"屏蔽无关标签。TikTok 的搜索、话题页和账号主页在无头浏览器里会弹滑块验证码，不接入。Instagram 账号主页不弹验证码，"Instagram · 关注账号"直接读设置页里填的账号（默认 openai、chatgpt、nvidia、googledeepmind、runwayapp、microsoft，最多 10 个，每个约 11 秒），只收近 7 天的帖子，不需要专用账号真的去关注。三者共用一个配置目录，依次读取，每个 20–60 秒。
- 这几个平台的自动读取通常违反平台使用条款，账号有被限制的风险，务必用专用账号、保持低频；网页改版会让解析失效，届时来源健康会显示"来源页面结构变化"。
- 国内平台（2026-10-19 实测）：微博直接请求接口返回 403/访客验证页，但无头 Chrome 能自动通过新浪访客验证，读 s.weibo.com 热搜页（科技分类最贴近 AI 选题）；B站分区排行直接请求返回风控码 -352，用浏览器打开排行榜页即可。小红书未登录会弹登录框，待用专用账号登录后再测；机器之心 RSS 失效、36氪快讯接口返回 2020 年旧数据、虎嗅与快手连接超时、微信公众号无公开渠道，均未接入。见 [环境审计](docs/ENV_AUDIT.md)。
- 内容补全：保存来源自带的简介、作者/频道/节点和真实互动数据（分数、评论、星数、播放、热度等）；HN 文章、无简介的 RSS 文章与 Reddit 外链文章经 Jina 读取开头段落，HF 读取模型卡开头，每次扫描最多补读 30 条。
- 信源分级：每个来源标一个等级——官方一手（OpenAI/DeepMind/Google/HF 官方博客、Instagram 官方账号）、准官方（GitHub 仓库、HF 模型卡）、媒体与个人、热榜。官方一手和准官方在排序与今日简报候选里加分（+16/+11，只加一次，不额外调用模型），卡片上标"官方一手/准官方"。设置页可改等级；RSS、YouTube、Instagram 账号在编辑框行末写 `#T1`、`#T1_5`、`#T2` 单独标。
- 旧文不刷屏：HN、GitHub、Hugging Face、Reddit、RSS、视频与社交平台这类文章型来源，没有可信发布时间（或发布超过 7 天才被发现）的条目照常入库，但不进今日简报，也不在"全部线索"默认显示（勾选"含无日期/旧文"可看到）。HN 发帖时间读官方 API，GitHub 读仓库创建时间（趋势榜的老仓库不算旧文）。热榜类（微博、抖音、头条、百度、知乎、B站热搜词、X 热榜等）不受影响。
- AI 加工：每次扫描成功后自动排队"AI 加工"任务，用 Pi 默认模型每批 20 条生成中文标题、一句话说明、关注理由、分类与频道相关度；只依据来源标题、简介和数据，无简介时标注"仅凭标题"。首页按分类筛选，排序改用相关度。可在 `config/app.yaml` 的 `pi.automatic_digest` 关闭。
- 今日简报（首页）：AI 加工后自动生成，把过去 48 小时讲同一件事的多平台条目合并成话题，每个话题写清发生了什么、为什么重要、热度与信号、可做角度，并附原文链接；可手动重新生成，每次保存为新快照。真实运行：120 条候选整理出 12 个话题约 1 分钟。
- 事件聚簇：AI 加工后自动把近 14 天里讲同一件事的不同平台报道归成一个事件（扫描 → 加工 → 聚簇 → 简报）。先按中英文标题、说明和公司/模型名的文字重合度找候选，再让 Pi 判断是同一次发生、后续进展、无关还是综合稿；不用向量服务或付费接口。"全部线索"里同一事件折叠成一张卡片，展开能看到各平台的报道；详情页可以"不是同一件事"拆开，人工改过的不会被自动覆盖。Pi 被限流时连续两批失败就停，下次扫描再判。真实运行（数据库副本，2026-10-19）：回填 221 条，第一次运行 200 条、5 批约 6.5 分钟（其中一批超过 300 秒被中止，那 5 条下一次重判），第二次 26 条、2 批 33 秒；共 15 条并入已有事件，如 X 上的"Anthropic 承诺向公益基金投入股份"与 Reddit/HN 的同一新闻、Gemini 4 Argon 的 4 篇官方博客与 Instagram 机器人演示、LFM2.5 模型与它的 GGUF 版和端侧教程。
- SQLite/WAL、Alembic 迁移、来源健康与榜位快照、相同原文跨平台聚合。
- 今日简报、全部线索（按相关度/最新排序，可按分类、平台、公司/模型名称筛选）、趋势洞察、事件工作台、任务中心、设置。
- 事件热度：按事件（含聚簇后的多平台报道）计算，48 小时内每个独立来源只算一次，每 24 小时减半，不调用模型；和 6 小时前比涨得快的标"上升"，新出现的标"新"。"全部线索"可按热度排序，参考优先级 = 相关度（含信源等级）50% + 热度 40% + 榜位 10%；趋势洞察新增"事件热度"榜（至少两个独立来源）。
- 趋势洞察：升温最快的公司/模型/产品（最近 24 小时 vs 之前每天平均）、增速最快（两次扫描间主要互动指标的每小时增长，按平台常态比较）、跨平台共振（简报话题与多平台同时出现的名称）、长线话题（连续多天在榜）、我的选题进度（收藏→研究→出选题→制作）；采集统计收为底部一行系统状态。名称由 AI 加工提取，平台名、泛称以及发布者自称（如 OpenAI 博客提到 OpenAI）不计入。
- Pi RPC 真实工具调用、SSE 补发、任务取消、超时和重启中断恢复。
- 研究证据校验、频道画像、三角度视频创意、草稿版本、备注、收藏/忽略/已制作。
- 定时扫描 07:30 / 12:30 / 18:30，启动最多补一个时段，19:00 一致性备份。
- 时区 `Asia/Shanghai`，仅监听 `127.0.0.1:8765`。

## 启动

已安装依赖的本机，双击项目根目录的 `start-pulseradar.bat`：在后台启动服务（不留窗口），就绪后自动打开 http://127.0.0.1:8765 ；已在运行时直接打开浏览器。双击 `stop-pulseradar.bat` 停止服务。启动日志在 `logs\server.stderr.log`。

首次使用 Instagram、Facebook、TikTok 来源，或来源显示"登录已失效"时，双击 `login-pulseradar.bat`：它用专用配置目录打开一个普通 Chrome 窗口（与日常 Chrome 分开），在里面登录专用账号（TikTok 建议用手机扫码），登录完关闭窗口即可。扫描进行中时它会提示稍后再试；登录窗口开着时，这三个来源的扫描会显示"专用浏览器正被登录窗口占用"。

需要在前台看日志时，可在项目目录执行 `.\scripts\start.ps1`。前端生产构建由后端托管，不需要再启动 Vite。

当前机器已注册当前用户登录启动任务 `PulseRadar-Local`。应用本身只维护一个调度器；计划任务不重复安排三次采集。隐藏进程不是 Windows Service，退出登录、关机、睡眠均不能保证继续工作。

## 安装与重建

依赖只安装在项目 `.venv` 和 `frontend/node_modules`，未改变全局 Python 环境。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.lock
npm --prefix frontend ci
npm --prefix frontend run build
.\scripts\start.ps1
```

`requirements.lock` 与 npm lock 文件记录本机验收版本。升级依赖后必须重新验收，不自动更新 Pi 或 Agent Reach。

开发：一个终端运行 `scripts/dev.ps1`，另一个运行 `npm --prefix frontend run dev`。

## 测试与诊断

```powershell
.\.venv\Scripts\python.exe -m pytest -c backend/pyproject.toml backend/tests -q
python scripts/audit.py
python scripts/audit.py --pi
.\.venv\Scripts\python.exe scripts/smoke.py
```

`audit.py --pi` 会调用一次当前默认模型；禁用工具、MCP 和其他扩展，只加载已有的模型提供商。`smoke.py` 要求后端已启动，会执行真实扫描；扫描间隔内返回已有任务，不重新请求来源。

## 配置和数据

- `config/app.yaml`：应用时区、调度与预算；修改后重启后端生效。
- `config/sources.yaml`：首次初始化的来源种子；之后以数据库为准，可通过 UI/API 修改来源状态。
- `config/pi-tools.ts`：研究工具的许可域名与工具权限；没有 shell、文件读取、写入、发布工具。
- `data/pulseradar.db`：本地数据库；`data/backups`：SQLite backup API 备份。
- `data/scheduler-state.json`：已处理扫描时段与最后备份记录。
- `logs/tasks.jsonl`：受控任务阶段和工具摘要，DB 的 `task_events` 是正式记录。
- 频道画像和人工草稿存于数据库；用户手动修改草稿会生成新版本。
- 默认复用 Pi 的 provider/model，不复制凭据；Antigravity 提供商仅加载已安装的入口。

如 Pi 安装位置不能自动发现，可通过环境变量 `PULSERADAR_PI_ENTRY` 指定 CLI 的 JavaScript 入口。不得将密钥写入这个变量。

## 数据与能力限制

排序使用频道相关度、信源等级、事件热度与榜位，是低置信度启发式，不是爆款概率；热度只数我们采集到的来源，没有覆盖到的平台不计入。没有可靠发布时间和互动指标时保持为空。跨平台合并：相同规范化 URL 直接合并；不同 URL 由事件聚簇（文字召回 + Pi 判断）归成同一事件，每次判断都保存在 event_relations 里可查，判断错了可在详情页拆开。

Jina Reader 可能返回缓存；采集时间不等于原文发布时间或页面实时更新时间。`Published Time` 元数据不作为缓存新鲜度证明。

研究只允许访问许可域名。未成功读取的链接不得当证据；结构校验无法保证每句事实都正确，发布前仍需人工核实。创意只依据已保存研究，不能把官方宣传变成独立实测结论。

尚未验收：连续 7 天无人干预稳定性、1–2 周选题质量；暂不包含跨语言机会差、对标视频字幕/评论拆解、更多登录态平台、复杂模型路由、向量语义检索。

查看 [环境审计](docs/ENV_AUDIT.md)、[实施与验收状态](docs/IMPLEMENTATION_PLAN.md)、[接口与数据契约](docs/CONTRACTS.md)。原始 v1.0 设计文档保留原文件名和原内容。
