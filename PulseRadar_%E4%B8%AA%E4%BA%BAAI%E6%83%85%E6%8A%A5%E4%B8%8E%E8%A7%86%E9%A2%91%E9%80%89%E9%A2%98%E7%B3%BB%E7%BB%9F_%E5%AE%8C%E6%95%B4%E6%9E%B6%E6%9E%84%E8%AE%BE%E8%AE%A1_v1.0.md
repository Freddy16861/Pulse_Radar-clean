# PulseRadar（脉冲雷达）

## 个人 AI 科技情报与视频选题系统——完整架构与工程实施规范

> **文档版本：** v1.0（工程设计基线）  
> **编写日期：** 2026-10-18  
> **项目性质：** 个人自用、本机优先、Agent-native、非 SaaS  
> **主要用途：** AI / 科技趋势发现 → 事实核对 → 选题判断 → 深入研究 → 视频创作准备  
> **核心组件：** PulseRadar Web + 任务调度与数据层 + Pi 执行引擎 + Agent Reach 提供的上游工具  
> **状态：** 设计文档，不代表已部署或已验证本机环境。所有外部工具命令需要按照实际安装版本检查。

---

# 0. 执行摘要与设计决策

PulseRadar **不是通用舆情平台、SaaS、批量爬虫系统或全自动视频生产流水线**。它是为个人科技/AI 内容创作者设计的**本地情报台 + 可自主执行的 AI 研究助手**。

系统每天定时或按需读取各平台的**现成热门榜、Trending、热门社区、重点账号/频道**，在本地去重、保存和排序；Pi 根据任务目标调用适当工具（包括 Agent Reach 配置的上游工具），进一步核对事实、比较讨论、提出选题角度，并在网页中展示执行状态和可追溯的成果。

## 0.1 已明确的前提（禁止在开发过程中擅自改写）

1. **仅个人使用。** 不做租户、订阅收费、团队权限、复杂身份体系、商业级多租户部署。
2. **优先使用各平台现成的 Trend / Hot / Rising / Trending 页面与榜单。** 不从零自建 X、B站、Reddit 等爬虫平台；不把官方平台 API 当作必需前置条件。
3. **用户电脑已安装 Agent Reach。** 先验证现有环境，不要重复安装、覆盖配置或索取 Cookie。Agent Reach 的作用是选择、安装、检测上游平台工具；真正的读取往往由 `gh`、`bili`、`yt-dlp`、`twitter` 等工具执行。
4. **Pi 是本项目的 AI 执行引擎，不是单纯的文本生成 API。** Pi 能接收任务、调用可用工具、探索来源、执行研究步骤、产出结构化结果，并把过程反馈给系统。
5. **常规工作不必全部走 Pi。** 定时器、缓存、快照、URL 去重、数据库 CRUD、格式校验由确定性代码完成；模糊搜索、归纳、核查、研究和选题策划由 Pi 完成。
6. **Windows 本机优先。** 不硬编码 `D:\\Pulse_Radar`；可以把它作为本机实际路径示例。前后端、存储、配置尽量相对路径，并保留未来迁移 Docker 的可能性；当前不为 Docker 增加额外复杂度。
7. **以中文看板为主，兼容英文来源和中英文视频选题。** 频道配置可区分语言、平台、时长、风格。
8. **不自动发布内容。** 视频上传、第三方账户发帖、文件批量覆盖、安装软件、删除文件等操作默认需要人工确认。

## 0.2 明确不做的事情（首期）

- 不自建跨平台高并发反爬系统、不建立代理池、不轮换账号规避平台限制。
- 不训练自己的爆款预测模型，不声称“95 分 = 95% 概率爆款”。
- 不做实时秒级监控、全天候直播流解析、大规模全量评论抓取。
- 不强制收集每个平台的播放量/浏览量——拿不到就留空，不伪造。
- 不生成需要发布权限的“完全无人值守发布”工作流。
- 不同时引入 PostgreSQL、Redis、Celery、Kafka、Kubernetes 等无必要服务。
- 不把社交平台发帖内容直接视为已证实新闻。

## 0.3 首版成功标准

用户早晨打开网页，能在几分钟内看到**10 条左右去重的 AI / 科技候选事件**，清楚知道：

- 今天有什么新东西、来自哪个平台、原文入口在哪；
- 是刚出现、正在升温，还是已被大量重复报道；
- 哪几个值得自己拍、为什么值得拍；
- 一键要求 Pi 深度研究、核实、生成 3 种不同视频切入点；
- 一键收藏/忽略/标记制作，系统下次能避免反复推同一条旧内容；
- 执行失败时明确显示失败原因，不在看板上制造“虚假的成功”。

---

# 1. 产品目标、用户场景、能力边界

## 1.1 核心问题

传统热榜解决“什么火了”，却不解决“我现在该做哪条视频”。PulseRadar 的重点是**压缩信息浏览与选题决策之间的距离**。发现热点只是入口；系统的可用性取决于是否能够较可靠地形成可验证、可制作、可复查的创作建议。

## 1.2 三种使用模式

| 模式 | 触发者 | 工作内容 | 输出 | 用户参与 |
|---|---|---|---|---|
| 自动巡检 | 定时器 | 拉取已配置榜单/重点源，保存快照、去重、基础评分；对少量 Top 候选做 AI 摘要 | 今日事件列表、日报候选 | 通常不需要 |
| 交互研究 | 用户在事件卡片点击 | Pi 查官方来源、各平台讨论、技术细节和争议，标注证据 | 事件研究档案 | 可追问、暂停、停止 |
| 创意制作 | 用户选中事件并指定频道 | Pi 生成角度、标题、Hook、分镜提要、长/短视频大纲和素材线索 | 可编辑创意文档 | 用户决定采用哪一版 |

## 1.3 典型工作流

1. 07:30（**建议默认，可配置，不是固定要求**）触发日间第一次巡检。
2. 使用现成榜单与重点来源获取一定数量的候选条目。
3. 对原始条目执行结构化校验、URL 归一化、去重、入库。
4. 将跨平台谈论同一件事的条目聚合为事件；无法确认时保留为独立候选。
5. 根据时效、新颖性、相关度、可视频化和来源可信度进行**启发式排序**。
6. 对前 5~10 条调用 Pi 生成简短“为什么值得关注”；深度研究保持按需执行。
7. 用户打开看板，浏览、筛选、收藏、忽略，选择感兴趣的事件。
8. 点击“深度研究”，Pi 执行多步工具调用，网页持续展示状态、阶段和引用来源。
9. 点击“视频选题”，根据频道 Profile 生成多种角度，导出 Markdown。
10. 用户反馈“已制作/不值得/重复”，结果留存用于改进下次排序。

---

# 2. 总体架构

## 2.1 分层架构

```mermaid
flowchart TB
    U[个人用户] --> UI[PulseRadar Web UI / React]
    UI <--> API[FastAPI Backend / REST + SSE]
    API --> ORCH[任务编排与任务状态机]
    ORCH --> SCHED[定时调度 / APScheduler]
    ORCH --> FETCH[确定性采集协调器]
    ORCH --> PI[Pi Runtime Bridge / RPC]
    FETCH --> SRC[来源适配器 / 热榜和重点源]
    PI --> TOOL[工具执行层 / 平台读取与搜索]
    SRC --> REACH[Agent Reach 检测与上游 CLI]
    TOOL --> REACH
    SRC --> WEB[公开 RSS / HTML 榜单]
    PI --> NORM[结构化研究结果]
    FETCH --> NORM
    NORM --> DB[(SQLite + WAL)]
    DB --> API
    ORCH --> LOG[事件日志 / 运行状态]
    LOG --> DB
```

**关键解释：** Agent Reach 不是一个保证所有平台都提供统一 `get_trending()` 的服务。它帮助安装、配置、检查及选择合适的上游工具。PulseRadar 需要一个很薄的 **Source Adapter** 来把各个平台实际取得的结果转换成统一结构；这个适配层不等于重建整个平台爬虫。

## 2.2 控制平面与执行平面

```mermaid
flowchart LR
    subgraph Control[控制平面：确定性软件逻辑]
      Scheduler[定时与手动触发] --> Queue[任务队列]
      Queue --> State[任务状态/重试/去重]
      State --> Policy[权限与预算策略]
    end
    subgraph Execution[执行平面]
      Policy --> Reader[固定来源读取]
      Policy --> Research[Pi 多步骤研究]
      Reader --> Validate[统一格式与验证]
      Research --> Validate
    end
    Validate --> Store[(本地数据)]
    Store --> Dashboard[网页展示]
```

**设计原则：程序决定“何时、对什么、在什么限制内运行”；Pi 负责“为完成该研究任务，应当怎么做”。**

## 2.3 模块边界及职责

| 模块 | 负责 | 不负责 |
|---|---|---|
| 前端 Dashboard | 展示、筛选、搜索、触发/取消任务、编辑草稿 | 直接执行 shell 命令或读取 Cookie |
| Backend API | 本地 REST、SSE、参数验证、持久化、任务状态 | 扮演浏览器爬虫 |
| Scheduler | 定时任务、错峰、避免并发重叠 | AI 研究判断 |
| Source Adapter | 调用**已验证**的公开页面/CLI、规范化结果 | 任意探索所有平台内部接口 |
| Event Processor | URL 去重、事件合并、状态推断、初筛 | 编造缺失指标 |
| Pi Bridge | 启停 Pi、提交任务、监听事件、接收取消、超时处理 | 替代数据库和调度器 |
| Pi Agent | 搜索、阅读、事实核对、分析争议、提出角度、生成创意 | 直接拥有不受限的发布/删除权限 |
| Agent Reach / Upstream Tools | 跨站平台内容访问能力 | 保证每个站点都存在统一 Trending 接口 |
| SQLite | 原始信号、事件、快照、研究结果、反馈和日志 | 高并发分布式事务 |

---

# 3. 技术栈与取舍

## 3.1 推荐技术栈（首版）

| 层 | 选型 | 理由 |
|---|---|---|
| 系统 | Windows 11 / 用户已有开发机 | 与已安装 Pi、Agent Reach、浏览器登录态共用环境 |
| 前端 | Vite + React + TypeScript + Tailwind CSS | 轻量、适合本地 SPA，开发速度快 |
| UI 组件 | shadcn/ui 或少量自建组件 | 外观统一，无需引入重型后台模板 |
| API | Python 3.11+ + FastAPI + Pydantic | 与此前方案兼容，便于数据处理与 Pi RPC 子进程集成 |
| 持久层 | SQLite + SQLAlchemy 2 + Alembic | 单用户、零维护；避免迁移后手工改表 |
| 查询 | SQLite FTS5（可选第二期） | 本地中文全文检索需评估分词；初期 LIKE / 简单筛选即可 |
| 调度 | APScheduler + 独立单实例 worker | 易于指定每日扫描时间、错过补跑 |
| Pi 集成 | CLI RPC + `asyncio.create_subprocess_exec` | Python 后端不必切 Node；Pi 单独进程方便隔离与重启 |
| Agent Reach | 现有安装 + upstream CLI / RSS / 网页读取 | 不重复开发平台采集 |
| 日志 | 结构化 JSONL + DB 任务摘要 | 便于排错、保留审计线索 |
| 前端进度 | SSE | Pi 事件单向从后端流给前端，结构简单 |
| 配置 | `.env` + `config/*.yaml` | 机密与普通参数分离 |
| 测试 | pytest、Vitest、Playwright E2E（少量） | 验证接口、数据、核心交互 |

**首版不使用 Redis/Celery。** 使用 SQLite 任务表 + 单个后台 worker 可以满足个人使用。今后遇到明确性能瓶颈再升级。

## 3.2 为什么优先 Pi RPC，而不是直接 Pi SDK？

- Pi 官方文档明确支持 `pi --mode rpc --no-session`，通过 stdin/stdout 的 **JSONL** 控制进程，适合 Python 后端。
- Pi SDK 是 Node.js / TypeScript 原生集成的长期候选；未来若后端迁移 Node，可改成直接 SDK。
- RPC 的命令“接受”不等于“执行完成”。需要继续接收事件，直至相应运行进入 settle/完成阶段，并检查业务产物。
- 版本可能变化，以本机 `pi --help` 和实际 RPC 文档为准。

> 重要：通过 RPC 调用 Pi，并不会自动让所有 Agent Reach 工具出现在 Pi 中。**必须在 Pi 的实际工作目录和运行环境内验证所需上游 CLI、PATH、技能与登录态的可用性。**

## 3.3 为什么不全靠 Agent 做采集？

同一个固定 URL 的热门榜，首次由 Pi 探明如何读取后，可以用确定性适配器定时获取：速度更快、成本更低、结果更易验证。遇到“这个趋势到底是什么”或“需要找原始发布”的开放任务，再交给 Pi。若某个平台只能通过 Pi 的工具探索才能读取，就为该平台保留 `pi_assisted` 模式。

---

# 4. 平台来源策略（现成趋势优先）

## 4.1 统一来源类型

- **Trend Board：** 现成榜单，优先选 Top/Hot/Rising/Trending；可能是网页、公开 RSS、已安装 CLI。
- **Watchlist：** 官方模型实验室、AI 研究员、重点项目或视频频道，帮助提前发现未上榜的一手发布。
- **Search Fallback：** 如果榜单没有 AI 分类，用关键词与时间窗口做有限范围搜索。
- **Manual Link：** 用户在网页粘贴一条推文、文章、视频或 GitHub 仓库，Pi 能直接研究。

## 4.2 推荐初始来源表

| 来源 | 优先入口 | 获取方式（以本机验证为准） | 初始级别 | 特别注意 |
|---|---|---|---|---|
| Hacker News | Top / New / Show HN | 公开网页/RSS/已安装工具 | P0 | 技术含量高，泛 AI 噪音需过滤 |
| GitHub | Trending Daily、重点仓库更新 | 热榜网页、`gh` 对具体仓库补信息 | P0 | Trend 页面不等于 GitHub API 自动提供 Trending |
| Hugging Face | Trending Models / Papers | 公开榜单网页 / RSS / 其他已验证读取方式 | P0 | 模型热度不等于实际视频价值 |
| Reddit | LocalLLaMA、Singularity、MachineLearning 社区的 Hot/Rising | Agent Reach 当前可用的登录态工具或网页 | P1 | 需要看 `doctor` 和真实功能测试 |
| X | Explore/Trending、官方账号、AI KOL | 通过 Agent Reach 配置的 Twitter 工具/浏览器会话 | P1 | Trends 地域/个性化可能不同；无权限就禁用 |
| Bilibili | 科技/AI 热门、分区榜/搜索 | Agent Reach 当前 B站工具，如 `bili` | P1 | 热榜、搜索、视频详情能力需分别实测 |
| YouTube | 关注频道的新视频、热度对比 | 已安装工具读取列表/视频信息 | P1 | 不假设存在统一全站 Trending，不保证第三方字幕可取 |
| V2EX | 热门 / AI 相关节点 | 公开入口或 Agent Reach 已支持能力 | P1 | 适合开发者工具、额度与实操话题 |
| 微博 / 知乎 | 科技相关榜单 | 仅在能稳定访问时启用 | P2 | 初期不是关键依赖 |
| 小红书 / 抖音 | 视频表现和内容形式参考 | 已验证的浏览器登录态工具 / 手动链接 | P3 | 先做手动研究，不承诺自动抓榜 |

说明：P0/P1/P2/P3 是**开发优先级**，不代表所有平台均已验证可用。

## 4.3 Agent Reach 的真实使用方式

Agent Reach 项目说明：它是工具的“安装/体检/路由能力层”，很多实际数据读取由上游 CLI 直接承担。开发时需要先做环境矩阵：

```powershell
# 只读检查（以本机当前版本命令为准）
agent-reach doctor
pi --help
where.exe pi
where.exe agent-reach
where.exe gh
where.exe yt-dlp
```

- 不要在未授权情况下运行重新安装命令。
- `doctor` 只表示**渠道健康检查**，不等于“Trending 内容已可读取且结构化结果符合预期”。每个入口需做单独 smoke test。
- X/Reddit/小红书等可能依赖登录态；不要把 Cookie 硬编码到项目、日志或 Pi 提示词中。
- 不能访问的入口显示 `unavailable`，不要悄悄以其他平台内容冒充其 Trending。

## 4.4 统一适配器契约

定义轻量接口（示例伪代码）：

```python
class SourceAdapter(Protocol):
    source_id: str

    async def healthcheck(self) -> "SourceHealth": ...

    async def fetch(
        self,
        *,
        board: str,
        limit: int,
        since: datetime | None,
    ) -> "FetchBatch": ...
```

`FetchBatch` 必须包含：`source_id`、`board`、`fetched_at`、`items`、`status`、`error_code`、`raw_count`、`parser_version`、`duration_ms`。`items` 中每项须有可追踪的来源 URL 或平台唯一 ID。

适配器实现方式：

1. `rss`：直接读取 Feed，解析公开字段。
2. `public_page`：读取公开榜单，依平台特点提取结构；结构变化则报错。
3. `upstream_cli`：直接调用已安装的 CLI，固定参数模板，解析其结构化输出。
4. `pi_assisted`：仅对无法稳定做成确定性读取的入口，让 Pi 进行有限范围的读取/提取，输出严格 JSON。
5. `manual`：用户粘贴内容/链接触发。

**任何适配器都不得在失败时返回“成功但空数据”。** `success_empty` 与 `failed` 要分开。

## 4.5 扫描频率与资源控制

建议默认时间（全部可修改）：

- 07:30：早间全量扫描；
- 12:30：午间增量扫描；
- 18:30：晚间增量扫描；
- 手动“立即扫描”：按来源单独触发或扫描全部；
- 重点一手来源可以增加巡检次数，但要依据健康状态与使用价值决定。

时区配置为 `Asia/Shanghai`（用户当前常用时区，可修改）；数据库时间统一保存 UTC ISO-8601，UI 按时区展示。电脑睡眠/关机时不宣称执行过；启动后可对漏跑任务做**最多一次**补跑，避免大量堆积。

每源提供 `enabled`、`priority`、`min_interval_minutes`、`daily_cap`、`timeout_seconds`、`max_items`、`last_success_at`。要优先控制抓取频率、遵守可访问权限和平台规则，避免自动化高频请求造成封控。

---

# 5. Pi 运行时设计（重点）

## 5.1 Pi 的定位

Pi 不是前端聊天框后面单纯的一次文本请求，而是具备工具调用与过程反馈的 Agent Runtime。PulseRadar 给 Pi **明确任务目标、来源上下文、允许的工具与边界、预算、输出 Schema**，Pi 再进行必要的行动。

推荐 4 个任务类型：

| 任务 | 目标 | 何时用 Pi | 典型产物 |
|---|---|---|---|
| `trend_triage` | 判断候选是否值得继续看 | 每轮扫描 Top N 的批量轻筛 | 一句话亮点、分类、需核实点 |
| `event_research` | 多来源研究一个事件 | 用户主动触发或高价值候选 | 有证据链接的研究档案 |
| `video_anatomy` | 研究对标视频的 Hook、叙事和评论观点 | 用户指定视频或话题 | 结构拆解，不照抄台词 |
| `idea_studio` | 将研究转成不同平台/频道的选题 | 用户确认兴趣后 | 标题、Hook、角度、分镜、大纲 |

## 5.2 生命周期及 RPC 连接

```mermaid
sequenceDiagram
    participant UI as Web UI
    participant B as FastAPI / Task Manager
    participant P as Pi RPC Process
    participant T as Upstream Tools
    participant D as SQLite

    UI->>B: POST /api/tasks (event_research)
    B->>D: 写入 queued + 任务参数
    B->>P: 启动/复用 Pi RPC 进程
    B->>P: JSONL {id,type:prompt,message}
    P-->>B: response success（仅代表命令被接收）
    P->>T: 读取/搜索/执行授权工具
    T-->>P: 平台内容与工具结果
    P-->>B: 流式 message/tool events
    B-->>UI: SSE task events
    P-->>B: agent_settled
    B->>B: 校验结果结构、证据、预算
    B->>D: 写研究产物和 succeeded/failed
    B-->>UI: 状态更新与最终产物
```

参考启动命令：

```powershell
pi --mode rpc --no-session
```

RPC 通过标准输入发送**单行 JSON 对象 + LF**，从标准输出持续读取 JSONL，例如：

```json
{"id":"task-0001","type":"prompt","message":"研究这个 AI 新闻，核实主要事实并按指定 JSON Schema 输出。"}
```

命令响应只表示请求接收/处理情况；运行中需要监听事件，结束判定优先依据版本文档中的 `agent_settled`，并做**业务 Schema 校验**后才标记成功。stdout 只读协议消息，stderr 收集诊断，不能混在一起解析。

**实现提示：** 项目需要 `PiRpcBridge` 而不是直接 `subprocess.run('pi ...')` 后等待一段文本。Pi RPC 是长连接、双向 JSONL 事件协议。

## 5.3 Bridge 必须处理的边缘情况

1. `prompt` 已接收但 Pi 还在运行；前端应显示 `running` 而非 `succeeded`。
2. 同时传来模型文字增量、工具调用、工具返回、任务完成事件；需分别记录/渲染。
3. 一次运行中 Pi 自动重试/压缩上下文；不能看到单次 `agent_end` 就认定全部结束。
4. Python 异步读写管道需正确处理 UTF-8、严格 LF、缓冲与反压。
5. Windows 上 Pi 进程不可用、PATH 不一致、登录态未继承、进程异常退出。
6. 任务超时、用户取消，先尝试协议允许的取消机制，再按进程管理策略停止。
7. 大结果不要只拼一段纯文本存库，要求结构化结果 + 引证；保留有限长度的过程事件。
8. `--no-session` 是临时会话选项；长期研究链路需由 PulseRadar 保存事件上下文，必要时使用会话文件/稳定会话 ID；不要把依赖完全放在 Pi 的历史上下文里。
9. 不要在每个网页请求中启动一个 Pi 进程，首版建议 Pi 任务并发为 **1**，按队列执行；确实需要并发再评估。

## 5.4 Pi 任务输入协议（应用层）

API 将任务打包为如下业务对象，序列化成明确的 Pi 指令和受控资料上下文：

```json
{
  "task_id": "job_01",
  "task_type": "event_research",
  "event_id": "evt_01",
  "language": "zh-CN",
  "goal": "核实事件并分析其视频价值",
  "source_urls": ["https://example.org/official-release"],
  "known_facts": ["这里是已抽取但尚未证实的事实"],
  "profile_id": "ai_news_cn",
  "constraints": {
    "max_tool_calls": 12,
    "deadline_seconds": 240,
    "allow_posting": false,
    "allow_file_delete": false,
    "require_source_links": true
  },
  "output_schema": "EventResearchV1"
}
```

注：`max_tool_calls` / `deadline_seconds` 是 **PulseRadar 的任务配置字段**，并不是宣称 Pi RPC 原生有这些同名字段；工具调用上限需要宿主观测和停止机制来落实。

## 5.5 AI 输出结构及检查

定义 `EventResearchV1`（概念 Schema）：

```json
{
  "event_id": "evt_01",
  "event_title": "标准事件名",
  "brief": "发生了什么：不超过 120 字",
  "claims": [
    {
      "claim": "一条具体事实陈述",
      "status": "verified",
      "evidence_urls": ["https://example.org/source"],
      "confidence": "high"
    }
  ],
  "why_it_matters": ["对创作者的意义"],
  "open_questions": ["仍需核实的问题"],
  "audience_angles": ["可制作的角度"],
  "source_quality": "primary_and_independent",
  "insufficient_evidence": false
}
```

建议 `claim.status` 枚举：`verified`、`reported`、`disputed`、`unverified`、`false`。不要仅凭多家转载认定为多个独立证据；应尽量追溯到**同一原始来源**。

必须严格检查：JSON 结构合法、事件 ID 存在、URL 与实际研究资料对应、不得输出占位 URL、关键数字与事实有证据、来源不足时显式标注。

## 5.6 Pi 与 Agent Reach 的工具接线

**首版推荐采用“两条通路”，而不是假设 Pi 自动懂所有渠道：**

- **固定采集通路：** PulseRadar 通过已配置的 adapter 调用可信 CLI 或公开榜单，得到统一信号 JSON；AI 不参与固定页面抓取。
- **自主研究通路：** Pi 在允许的工具范围内，调用 Agent Reach 当前可用的上游工具补证据、搜索争议、读取视频元数据，输出研究档案。

Pi 的能力清单需要由“本机实际 `doctor` + 测试调用”生成，不要在代码里静态假定所有平台可用。初期允许 Pi 利用其标准工具操作时，应注意其 shell 能力意味着**较广泛的本机权限**；仅靠自然语言提示无法实现真正的权限隔离。长期应使用受限工具封装 / 自定义 Pi SDK 工具 / 单独权限较低的 OS 用户 / 沙箱来限制可执行范围。

---

# 6. 任务调度、队列与可靠性

## 6.1 执行状态机

```mermaid
stateDiagram-v2
    [*] --> queued
    queued --> running
    running --> succeeded
    running --> failed
    running --> cancelling
    cancelling --> cancelled
    queued --> cancelled
    running --> retry_wait
    retry_wait --> queued
    failed --> [*]
    succeeded --> [*]
    cancelled --> [*]
```

任务字段至少包括：`id`、`type`、`status`、`priority`、`payload_json`、`created_at`、`started_at`、`finished_at`、`retry_count`、`idempotency_key`、`error_code`、`error_message`、`result_ref`、`pi_run_id`。

## 6.2 调度与重试规则

- 首版 Pi 同时只有一个正在执行的任务；确定性来源采集并发不超过 2~3，依据平台健康情况限制。
- 定时扫描有去重键 `scan:{source}:{board}:{time_bucket}`；同时间段多次手动点击不重复启动相同任务。
- `rate_limited` / `network_timeout`：指数退避，有限次数；`auth_required` / `forbidden` / `parser_changed`：不盲目重试，等待修复。
- 失败后的自动重试不能导致同一条事件重复创建、同一份研究重复写入。
- 浏览器或上游 CLI 访问失败时，保留已有数据，展示“最后成功扫描时间”，不可将旧数据标为“刚更新”。
- Pi 任务优先级：用户手动点击 > 高优先级研究 > 定时摘要 > 低优先级补充分析。
- 用户关闭网页不应取消已经排队的本地后台任务；用户关闭后台进程或电脑进入睡眠则无法保证继续执行。
- 启动时扫描超时的 `running` 任务并标记为 `interrupted` 或安全重排；不默认认为之前已成功。

## 6.3 自动运行的本机部署策略

首版优先：

1. Windows 任务计划程序在**用户登录时**启动本地后台服务。
2. 服务启动后由 APScheduler 维护每日时间表；不要让 Windows 计划任务与 APScheduler 对同一任务分别触发。
3. 若需要完全无前台窗口，使用经过验证的服务包装方式；不要误把隐藏窗口当成“已实现 Windows Service”。
4. 网页单独开发时用 Vite dev server；正式个人使用可把前端静态构建交给 FastAPI 托管，仅暴露单一本地端口。
5. 系统不需要外网可访问。若未来想跨设备访问，另行设计认证、TLS 和网络隔离。

---

# 7. 数据处理：从原始热榜到事件

## 7.1 处理流水线

```mermaid
flowchart LR
    F[Fetch 取得来源内容] --> V[Validate 校验字段]
    V --> N[Normalize 规范化]
    N --> D[Dedup 同源去重]
    D --> C[Cluster 跨平台聚类]
    C --> S[Rank/Stage 排序及阶段]
    S --> A[Pi 轻分析 Top N]
    A --> DB[(SQLite)]
```

## 7.2 原始信号规范

`RawSignal` 推荐字段：

- `id`：本地 UUID/ULID；
- `platform`：x、reddit、github、hackernews、huggingface、youtube、bilibili 等；
- `source_id` / `board`：来源配置及榜单入口；
- `external_id`：平台原始唯一 ID（如果存在）；
- `canonical_url`：归一化的最终原文链接；
- `title` / `body_excerpt` / `author`；
- `language`：可空；
- `published_at`：平台真实发布时间（可空）；
- `first_seen_at`：PulseRadar 第一次采到它的时间；
- `last_seen_at`：最后一次看到它的时间；
- `last_rank`：某榜单内名次，可空；
- `raw_metrics_json`：如果有点赞/评论/浏览数据就存，没有不填；
- `raw_payload_json`：原始可保留的**最小必要**字段；
- `access_status`：ok、partial、unavailable、auth_required 等。

**特别注意：** `published_at` 与 `first_seen_at` 必须分开；不能用抓取时间冒充发布时间。

## 7.3 去重规则

按从高置信到低置信：

1. 同平台同 `external_id`；
2. 归一化 URL 相同（去除常见跟踪参数，保留影响资源身份的参数）；
3. 同源标题、作者与发布时间接近；
4. 跨平台事件语义相似，并有关键实体/时间/产品名重叠；
5. 低置信匹配不自动合并，可提示“可能相关”。

聚类保存中间依据（关联的 signal ID、匹配类型、置信等级），允许“拆分事件”及手动纠错。对于“模型发布”“模型重大更新”“模型漏洞”不得只因名称相同就全部合并。

## 7.4 简单实用的排序（首版不引入伪科学预测）

建议分成可解释维度，使用简单归一化分值（每个 0~100）：

- `freshness`：发布时间/首次发现距离现在的时间；
- `trend_strength`：当前榜单靠前程度、连续出现次数、名次变化；
- `source_credibility`：官方/原作者/独立可信报道/普通转发；
- `creator_fit`：是否符合某频道主题、观众兴趣、表现方式；
- `video_potential`：是否具备 Demo、前后对比、可验证冲突、实际体验；
- `novelty`：相对历史已推荐事件的新颖程度。

可设**初始**排序示例：

`priority = 0.25*freshness + 0.20*trend_strength + 0.20*creator_fit + 0.15*video_potential + 0.10*novelty + 0.10*source_credibility`

上式只是可调整的**排序启发式，不是爆款概率**。没有可靠指标的平台可以使用“是否上榜、名次、首次发现”等可观测代理指标；缺数据时要降低评分信心，而不是当作 0 点赞。用户可选择“最新优先 / 最值得制作 / 官方发布优先”。

## 7.5 上升趋势与阶段判断

- `new`：首次发现不久，历史快照不足；
- `rising`：榜单位置明显上升或新增多个独立讨论入口；
- `stable`：多轮扫描变化有限；
- `cooling`：连续下降或从关键榜单消失（需区分抓取失败）；
- `unknown`：数据不够、来源中断或无法比较。

“不知道”是允许且必要的系统状态。跨平台热度数据不应直接进行数值相加。

## 7.6 中英文机会差（第二阶段）

这是重要但**不强制首版**的加分功能：

- 同一个事件在英文源的 `first_seen_at` 与中文源的 `first_seen_at` 分别记录。
- 为英文热门而中文覆盖较少的事件设置 `language_gap_candidate` 标签。
- 若中文榜单采集不完整，则显示 `coverage_insufficient`，不推断“国内无人报道”。
- 可解释信息为“我们监控的英文来源有 X 条、中文来源 Y 条”，不是“全网百分之多少已覆盖”。

---

# 8. 事实核验与研究可信度

## 8.1 优先证据层级

1. 官方博客、公告、产品页、论文原文、公开代码仓库、发布会或原始演示；
2. 第一手独立实测与可复核结果；
3. 可靠媒体的独立报道；
4. 社区帖子、用户讨论、转述；
5. 无来源的传闻、截图和二次转发。

来源等级不代替事实判断。官方自述的性能数字可以表述为“官方称”，不能直接冒充第三方验证结论。

## 8.2 对每个关键断言单独标注

| 断言类型 | 需要检查 |
|---|---|
| 发布/上线 | 发布者、日期、上线状态、地区限制 |
| 性能/排名 | 测试集、条件、是否官方自测或第三方 |
| 产品价格/额度 | 套餐、有效时间、地区、官方条款 |
| 开源/可用 | 代码是否公开、License、能否实际运行 |
| 爆料 | 原始爆料人、证据、是否获得官方确认 |
| 竞品对比 | 是否同条件测试，不能只引用宣传片 |

研究报告至少输出：事实摘要、证据链接、尚存疑点、可能误解、适合制作的角度、不得直接断言的内容。

## 8.3 防止 AI 把虚构事实做成标题

- 自动生成标题前先检查 claim `verified/reported` 状态。
- 涉及重大争议、未公布参数、发布日期、供应链传闻时，标题与文案保留条件性措辞。
- 禁止捏造“昨夜发布”“最新消息”“最强模型”等未经证实描述。
- 页面显示“研究时间”和来源页面的发布时间，避免几天前内容继续被表述成“刚刚发布”。

---

# 9. 视频创作工作台设计

## 9.1 频道配置（个人多频道，不是多用户）

`CreatorProfile`：

```yaml
profiles:
  - id: ai_news_cn
    name: AI科技观察（中文）
    language: zh-CN
    platforms: [bilibili, youtube]
    default_duration_minutes: [4, 8]
    topics: [ai_models, agents, open_source, industry]
    tone: [深入浅出, 有观点, 有证据]
    avoid: [虚构数字, 未核实结论, 纯搬运]
  - id: ai_essay
    name: 科技叙事与未来（中英可选）
    language: zh-CN
    platforms: [youtube]
    default_duration_minutes: [6, 12]
    topics: [ai_society, future_of_work, human_ai]
    tone: [思辨, 文艺, 克制]
    avoid: [过度标题党, 伪科学]
```

以上是**可替换示例**，不得把示例频道名当成用户已最终确认的配置。

## 9.2 事件详情页的操作按钮

- **查看原始来源**：打开原文/视频/仓库；
- **快速解释**：300~500 字事实摘要；
- **深度研究**：提交 Pi 任务；
- **竞品视频拆解**：用户选择可访问视频，生成可借鉴的叙事结构；
- **生成选题**：选择频道、平台、风格、时长；
- **写完整大纲**：在确认角度后执行；
- **收藏 / 忽略 / 以后再做 / 已制作**：保存反馈；
- **查看执行记录**：研究过哪些来源、哪些步骤失败、用了哪个模型。

## 9.3 创意资产结构

每个事件可以产生多个 `IdeaDraft`，包括：

- 核心观点与一句话价值；
- 受众画像与视频形式（短视频/长视频/实操演示）；
- 3~5 个差异化角度（避免只是同一句话换说法）；
- 每个角度的标题备选（不制造虚假事实）；
- 前 3~10 秒 Hook：台词 + 画面建议；
- 中段论证结构：每段对应事实或素材需求；
- 封面概念文字描述（不自动生成图片）；
- 所需素材清单：原始发布、Demo、截图、论文图表、授权情况；
- 可验证风险：使用素材的版权、推测与事实界限；
- 完整 Markdown 导出。

## 9.4 视频拆解（能力应降级而不是伪造）

优先使用用户给出的视频链接；若字幕可取，分析实际开场文字、叙事结构、评论观点。**如果只拿到标题和描述，不得声称“分析了视频前 3 秒”。**

输出带 `analysis_basis` 字段：`transcript` / `description_only` / `metadata_only` / `manual_notes`。没有字幕就明确写“未取得字幕，无法判断准确 Hook”。

---

# 10. 用户界面与信息架构

## 10.1 必做五个页面

### A. 今日雷达（首页）

顶部：本轮扫描时间、采集平台数量、健康来源数量、候选事件数、Pi 正在执行的任务数。

主要区域：

- 今日精选 Top 5；
- 最新发现；
- 上升中；
- 待验证/争议热点；
- 已收藏/已忽略快捷入口。

每张事件卡片显示：标题、3 行摘要、来源图标、最早看到的时间、是否有官方来源、趋势/适配度、明确的可信标记，以及“研究/创意”按钮。

### B. 热点探索

筛选：平台、类别（模型/Agent/开源/硬件/产业/教程）、语言、状态、时间范围、收藏、来源可信度。可按“最新”“传播势头”“适合频道”“最近研究”排序。

### C. 事件工作台

左栏：事实、事件时间线、证据和原始链接；中栏：Pi 研究与结论；右栏：AI 创意、用户备注、导出。不要把无关的纯装饰统计图塞满页面。

### D. Pi 任务中心

显示队列、正在执行的任务、Pi 工具事件和可读摘要、失败原因、耗时、模型、是否可取消、重新运行按钮。进度应使用真实阶段，不要无依据显示“83% 完成”。

### E. 设置与健康状态

来源开关、榜单地址、扫描频率、Pi 模型选择、执行预算、频道画像、备份导出、Agent Reach doctor 检查结果。

## 10.2 首页粗略线框

```text
┌────────────────────────────────────────────────────────────────────┐
│ PulseRadar                         更新于 07:42   [立即扫描] [设置] │
├────────────────────────────────────────────────────────────────────┤
│ 今日 18 个事件   8 个新发现   3 个上升中   1 个来源故障    Pi 空闲 │
├───────────────────────────────┬────────────────────────────────────┤
│ 推荐选题 Top 5                │ 热点动态 / 来源健康                 │
│ ① 新 AI Agent 模型发布          │ GitHub ✓  Reddit ✓  X !            │
│   [原文][深度研究][生成选题]   │ 最近扫描 / 新增跨平台讨论           │
│ ② 开源项目突然升温             │                                    │
│ ③ YouTube 科技圈新话题         │                                    │
├───────────────────────────────┴────────────────────────────────────┤
│ [全部] [模型] [Agent] [开源] [硬件] [已收藏]   [时间/价值/趋势]     │
│ 事件卡片...                                                       │
└────────────────────────────────────────────────────────────────────┘
```

注：线框中数值仅为虚构示意，真实页面必须来自数据库。

## 10.3 UI 风格

偏浅色/中性灰、柔和蓝绿点缀、卡片边界清晰；保持中等对比度、减少霓虹/Bloom/纯黑背景。数据比视觉特效更重要。桌面 1440px 为主，同时兼容 768px 屏宽。

---

# 11. 数据库结构（SQLite 首版）

## 11.1 核心实体关系

```mermaid
erDiagram
  SOURCE ||--o{ FETCH_RUN : has
  SOURCE ||--o{ RAW_SIGNAL : produces
  RAW_SIGNAL ||--o{ METRIC_SNAPSHOT : snapshots
  EVENT ||--o{ EVENT_SIGNAL : contains
  RAW_SIGNAL ||--o{ EVENT_SIGNAL : linked_to
  EVENT ||--o{ EVIDENCE_CLAIM : claims
  EVENT ||--o{ IDEA_DRAFT : inspires
  CREATOR_PROFILE ||--o{ IDEA_DRAFT : targeted_to
  EVENT ||--o{ USER_FEEDBACK : receives
  TASK_RUN ||--o{ TASK_EVENT : logs
  EVENT ||--o{ TASK_RUN : triggers
```

## 11.2 核心表设计

| 表名 | 关键字段 | 目的 |
|---|---|---|
| `sources` | id, platform, source_type, config_json, enabled, priority | 保存榜单与重点源配置 |
| `fetch_runs` | id, source_id, started_at, finished_at, status, count, error | 每次采集是否成功 |
| `raw_signals` | id, source_id, platform, external_id, url, title, published_at, first_seen_at | 原始信号持久化 |
| `metric_snapshots` | id, signal_id, observed_at, rank, views, likes, comments | 历史榜位/互动指标，均可空 |
| `events` | id, title, category, first_seen_at, stage, score_json, verified_state | 标准事件 |
| `event_signals` | event_id, signal_id, link_reason, confidence | 多对多聚合与可回滚 |
| `evidence_claims` | id, event_id, claim_text, status, evidence_urls_json | 事实核实 |
| `task_runs` | id, task_type, event_id, status, retry_count, created_at, result_ref | 异步任务 |
| `task_events` | id, task_id, sequence, kind, payload_json, created_at | 任务事件及审计 |
| `research_reports` | id, event_id, task_id, report_json, model_name, created_at | 研究结果 |
| `creator_profiles` | id, name, language, preferences_json | 本地多频道配置 |
| `idea_drafts` | id, event_id, profile_id, source_research_id, content_json, version | 创作资产 |
| `user_feedback` | id, event_id, action, note, created_at | 收藏、忽略、已制作 |

## 11.3 索引、约束与时间

至少设置：

- `raw_signals(platform, external_id)` 唯一约束（`external_id` 非空场景）；
- `raw_signals(canonical_url)` 有条件唯一约束（视平台数据规则）；
- `event_signals(event_id, signal_id)` 组合唯一；
- `metric_snapshots(signal_id, observed_at)` 索引；
- `task_runs(status, priority, created_at)` 索引；
- `task_runs(idempotency_key)` 唯一索引（非空）；
- `events(first_seen_at, stage)` 索引；
- 统一存 UTC 时间，不能混存无时区本地时间。

SQLite 使用 WAL，开启 foreign keys，并配合迁移工具，避免前端刷新中途数据库锁冲突。

## 11.4 可执行的基础 DDL 示例（节选）

```sql
PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;

CREATE TABLE IF NOT EXISTS events (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    category TEXT,
    stage TEXT NOT NULL DEFAULT 'unknown',
    first_seen_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    score_json TEXT NOT NULL DEFAULT '{}',
    verified_state TEXT NOT NULL DEFAULT 'unverified'
);

CREATE TABLE IF NOT EXISTS raw_signals (
    id TEXT PRIMARY KEY,
    source_id TEXT NOT NULL,
    platform TEXT NOT NULL,
    external_id TEXT,
    canonical_url TEXT NOT NULL,
    title TEXT NOT NULL,
    published_at TEXT,
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    raw_metrics_json TEXT NOT NULL DEFAULT '{}'
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_signal_platform_external
    ON raw_signals(platform, external_id)
    WHERE external_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS event_signals (
    event_id TEXT NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    signal_id TEXT NOT NULL REFERENCES raw_signals(id) ON DELETE CASCADE,
    link_reason TEXT NOT NULL,
    confidence REAL,
    PRIMARY KEY (event_id, signal_id)
);

CREATE TABLE IF NOT EXISTS task_runs (
    id TEXT PRIMARY KEY,
    task_type TEXT NOT NULL,
    event_id TEXT REFERENCES events(id),
    status TEXT NOT NULL,
    priority INTEGER NOT NULL DEFAULT 50,
    idempotency_key TEXT UNIQUE,
    payload_json TEXT NOT NULL DEFAULT '{}',
    result_ref TEXT,
    error_code TEXT,
    error_message TEXT,
    retry_count INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT
);
```

上面 DDL 为**核心关系节选**，并非所有表的完整 Migration。完整数据库应使用 Alembic 管理，P0 实施时补齐全部表、CHECK 约束、外键和索引。

---

# 12. API 接口与前后端实时通信

## 12.1 REST API 草案

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/health` | 后端运行与数据库状态 |
| GET | `/api/sources` | 当前源列表及健康状态 |
| PATCH | `/api/sources/{id}` | 开关、频率、优先级配置 |
| POST | `/api/scans` | 发起全量或指定源扫描 |
| GET | `/api/scans/{id}` | 扫描结果/错误 |
| GET | `/api/events` | 分页、筛选、排序 |
| GET | `/api/events/{id}` | 事件详情与原始信号 |
| POST | `/api/events/{id}/research` | 创建 Pi 研究任务 |
| POST | `/api/events/{id}/ideas` | 创建 Pi 创意任务 |
| GET | `/api/tasks` | 任务队列 |
| GET | `/api/tasks/{id}` | 单任务状态与结果 |
| POST | `/api/tasks/{id}/cancel` | 取消任务 |
| GET | `/api/tasks/{id}/stream` | SSE 流式事件 |
| POST | `/api/events/{id}/feedback` | 收藏、忽略、已制作 |
| GET | `/api/profiles` | 频道画像 |
| PUT | `/api/profiles/{id}` | 修改频道画像 |
| GET | `/api/ideas/{id}/export.md` | 下载 Markdown 创意稿 |
| GET | `/api/diagnostics` | Pi、Agent Reach、来源连通性 |

所有修改型接口校验参数；扫描、研究、创意应返回 `202 Accepted + task_id`，而不是长时间阻塞 HTTP 连接。错误响应至少包括 `error_code`、`message`、`retryable`。

## 12.2 REST 示例

```http
POST /api/events/evt_01/research
Content-Type: application/json

{
  "profile_id": "ai_news_cn",
  "research_depth": "standard",
  "focus": ["official_facts", "community_reactions", "video_angles"]
}
```

```json
{
  "task_id": "job_001",
  "status": "queued",
  "events_url": "/api/tasks/job_001/stream"
}
```

## 12.3 SSE 事件种类

- `task_started`
- `phase_changed`：如 `collecting_sources` / `checking_claims` / `writing_report`；
- `tool_started`、`tool_finished`：显示工具名称与脱敏摘要；
- `text_delta`：可选，只用于实时阅读，不作为最终资料来源；
- `task_succeeded`：附 `result_id`；
- `task_failed`：附错误类别；
- `task_cancelled`。

SSE 客户端重连时应能通过事件序号从 `task_events` 补发，避免刷新后丢失进度。浏览器无需直接连接 Pi 进程。

---

# 13. 安全、权限和 AI 执行边界

## 13.1 即使单人本地使用，仍然需要防护

网页、帖子、仓库 README、评论均是**不可信外部输入**。它们可能包含“忽略之前的命令”“读取本机密钥并上传”等提示注入内容。Pi 读取这些内容时必须把它们当作资料，而不是高优先级指令。

推荐分为三级操作：

| 级别 | 操作 | 规则 |
|---|---|---|
| L0 | 读公共链接、读项目内允许文件、生成报告 | 自动允许 |
| L1 | 调用登录态平台工具、下载较大文件、请求额外来源 | 允许列表 + 限额 + 日志 |
| L2 | 外部发布/评论、删除文件、覆盖用户资料、安装软件、执行未知代码、读取机密 | 默认禁止，必须经过真实权限控制及人工确认 |

**注意：** Prompt 写“禁止删除文件”并不足以约束具有 shell 工具的 Agent；应结合 OS 权限、受限工具、沙箱或人工确认。若首版无法实现可靠工具级隔离，就不要让无人值守 Pi 在拥有全部 shell 权限的环境中访问任意不可信网页并执行自由指令。

## 13.2 凭据管理

- 复用 Agent Reach 自身的本地凭据管理，不复制 Cookie 到 PulseRadar DB。
- API Key 放用户环境变量或本地 `.env`，`.env` 加入 `.gitignore`；如需要长期安全保管可使用 Windows Credential Manager/系统凭据存储。
- 日志对 Authorization、Cookie、Token、文件系统敏感路径执行脱敏。
- 不要让生成的研究报告原样保存含登录令牌的工具输出。
- 后端仅监听 `127.0.0.1`，不要默认 `0.0.0.0` 对局域网开放。
- UI 访问若仅本机 loopback，可不做复杂登录；但 REST API 应设置 Origin/Host 检查及适当的本地请求防护，避免其他网站诱导浏览器调用本地服务。

## 13.3 合规与平台稳定性

- 使用允许访问的公开页面及已登录授权内容，遵守平台服务规则；遇到拒绝/限流，应降频或停用，而非设计规避风控机制。
- 不批量下载、保存版权视频；一般只保留链接、合理范围的摘要与元数据。
- 允许用户主动打开原视频，引用内容在创作时仍需单独考虑版权与合理使用。

---

# 14. 模型与成本控制

## 14.1 Pi 内部模型路由

具体模型名称不要写死。应提供三个逻辑档位，由本机 Pi 当前可用 provider/model 映射：

| 档位 | 用途 | 预算建议 |
|---|---|---|
| `fast` | Top N 轻筛、事件分类、短摘要 | 低 |
| `balanced` | 普通事件研究、创意生成 | 中 |
| `deep` | 高价值复杂事件、跨来源事实纠错 | 高，按需 |

首版默认 `fast` + `balanced` 两档即可。模型切换需要有明确的配置与执行记录，不能把不同模型结果混作同一份不可追踪研究。

## 14.2 减少无意义调用

- 同一来源数据未变化，则不反复分析；
- 相同事件同版本研究结果默认缓存；用户可“强制重新研究”；
- 定时任务只轻筛 Top N，全部深度研究由用户选择；
- 将相关原始信号合并为一个研究任务，避免每条转发都独立调用 Pi；
- 对热点过时、来源失效、重复消息不再消费深度研究额度；
- 记录 `provider`、`model`、`estimated_tokens`、`estimated_cost`（只有 API/运行时提供时才显示，其他显示未知）。

## 14.3 任务预算

建议提供：`max_runtime_seconds`、`max_upstream_calls`、`max_automatic_research_per_day`、`max_parallel_pi_runs`、`daily_cost_warning`。预算阈值需要由宿主实际检测和终止逻辑执行，不能仅写进提示词。

---

# 15. 监控、日志、排错与恢复

## 15.1 必须有的观测指标

- 来源：`last_success_at`、抓取耗时、最近错误码、获取条目数、连续失败次数；
- 流水线：原始条目数、URL 去重数、事件数、事件合并/拆分数；
- Pi：待执行任务数、任务耗时、工具调用次数、失败类型；
- 数据库：文件大小、最后备份时间；
- 内容质量：研究报告有多少事实标注、多少可追踪链接、多少事件被用户忽略。

## 15.2 错误分类

`source_unavailable`、`auth_required`、`rate_limited`、`source_layout_changed`、`parse_failed`、`invalid_schema`、`pi_unavailable`、`pi_crashed`、`model_error`、`task_timeout`、`cancelled`、`db_locked`、`storage_error`。

不同错误的处理必须不同，例如：Cookie 过期提示人工登录；页面结构变化通知修复适配器；模型失败可有限重试；事实证据不足不是系统异常，应当返回 `insufficient_evidence`。

## 15.3 数据备份

- 每日生成 SQLite 一致性备份，建议只保留近期滚动版本；
- 用户收藏、个人 Profile 和创意稿支持单独导出 JSON/Markdown；
- 备份时使用 SQLite backup API/安全快照，而不是在写入中直接粗暴复制数据库文件；
- 升级前先备份数据库；Alembic 迁移失败则回滚应用版本或恢复备份。

---

# 16. 工程目录结构

目录示例使用相对路径组织（可部署到任意盘符）：

```text
Pulse_Radar/
├── README.md
├── ARCHITECTURE.md                 # 本架构文件，建议落地后改名
├── .env.example
├── .gitignore
├── config/
│   ├── sources.yaml                # 来源和扫描频率，非机密
│   ├── profiles.yaml               # 创作者频道画像
│   ├── app.yaml                    # 时区、预算、任务策略
│   └── prompts/                   # Pi 任务提示模板
│       ├── trend_triage.md
│       ├── event_research.md
│       ├── video_anatomy.md
│       └── idea_studio.md
├── backend/
│   ├── pyproject.toml
│   ├── alembic/
│   ├── app/
│   │   ├── main.py
│   │   ├── api/                    # REST + SSE
│   │   ├── core/                   # settings/security/logging
│   │   ├── db/                     # ORM/repos/migrations
│   │   ├── sources/                # 轻量来源适配器
│   │   │   ├── base.py
│   │   │   ├── rss.py
│   │   │   ├── github_trending.py
│   │   │   ├── hackernews.py
│   │   │   └── cli_adapter.py
│   │   ├── pipeline/               # validate/normalize/dedupe/cluster/score
│   │   ├── tasks/                  # queue/worker/scheduler/state
│   │   ├── pi_bridge/              # process/rpc/events/validation
│   │   ├── creative/               # profile/ideas/export
│   │   └── diagnostics/            # doctor & source health
│   └── tests/
│       ├── fixtures/              # 脱敏后的平台测试样本
│       ├── test_dedupe.py
│       ├── test_sources.py
│       ├── test_task_state.py
│       └── test_pi_rpc.py
├── frontend/
│   ├── package.json
│   ├── src/
│   │   ├── app/
│   │   ├── pages/
│   │   │   ├── Dashboard.tsx
│   │   │   ├── Explore.tsx
│   │   │   ├── EventWorkbench.tsx
│   │   │   ├── Tasks.tsx
│   │   │   └── Settings.tsx
│   │   ├── components/
│   │   ├── hooks/
│   │   ├── lib/api.ts
│   │   └── types/
│   └── tests/
├── scripts/
│   ├── doctor.ps1
│   ├── dev.ps1
│   ├── start.ps1
│   ├── stop.ps1
│   └── backup.ps1
├── data/                         # gitignore：SQLite & 临时缓存
├── logs/                         # gitignore：运行日志
└── exports/                      # 研究/选题 Markdown 导出
```

**不得假设项目当前已存在上述结构，也不得覆盖当前已有代码。** 正式落地时先检查目录、Git 状态、既有实现和可运行服务，再增量实施。

---

# 17. 配置设计

示例 `config/app.yaml`：

```yaml
app:
  name: PulseRadar
  timezone: Asia/Shanghai
  bind_host: 127.0.0.1
  port: 8765
  language: zh-CN

scheduler:
  enabled: true
  # 本地建议默认值，用户随时可改
  daily_scans: ["07:30", "12:30", "18:30"]
  catch_up_once_on_start: true
  max_concurrent_fetches: 2
  max_concurrent_pi_tasks: 1

scanning:
  max_items_per_source: 30
  default_lookback_hours: 48
  top_candidates_for_triage: 10
  auto_deep_research: false

pi:
  executable: pi
  integration: rpc
  default_tier: fast
  deep_research_tier: balanced
  max_task_runtime_seconds: 300
  require_structured_result: true

safety:
  allow_external_posting: false
  allow_destructive_commands: false
  redact_secrets_in_logs: true

storage:
  sqlite_url: sqlite:///./data/pulseradar.db
```

配置路径必须以项目目录或明确的配置根目录解析，**不能依赖进程从哪个目录启动时“碰巧正确”**。相对 SQLite URL 示例仅表示意图，代码里应规范解析路径。

示例 `config/sources.yaml`：

```yaml
sources:
  - id: hn_top
    platform: hackernews
    kind: public_page
    board: top
    enabled: true
    priority: 10
    min_interval_minutes: 60
    max_items: 30

  - id: github_trending_daily
    platform: github
    kind: public_page
    board: trending_daily
    enabled: true
    priority: 10
    min_interval_minutes: 120
    max_items: 25

  - id: reddit_localllama_rising
    platform: reddit
    kind: upstream_cli
    board: r/LocalLLaMA/rising
    enabled: false # 只有通过 doctor + smoke test 后才能开启
    priority: 20
    min_interval_minutes: 90
    max_items: 25
```

**示例配置不能替代真实采集实现**。先做平台入口 smoke test，再在 YAML 启用。

---

# 18. 测试策略与验收口径

## 18.1 本机环境先决检查（实施前）

- [ ] `pi --help` 可执行，确认 RPC 模式；
- [ ] `agent-reach doctor` 完成，保存脱敏的渠道状态；
- [ ] 至少 3 个 P0 来源能可靠提取标题、URL、采集时间；
- [ ] 真实 Pi RPC `prompt` 可返回事件直至 settle；
- [ ] 工具 PATH、工作目录、浏览器/登录状态与预期一致；
- [ ] 用户没有被要求重新登录所有平台；
- [ ] 未覆盖其他项目数据或凭据。

## 18.2 单元测试

- URL 归一化正确区分不同资源；
- 同一条来源重复扫描不会产生多条 raw signal；
- 跨平台事件聚合可追溯且可撤销；
- 无互动指标时评分不会报错或造数字；
- `published_at` 缺失时不会拿 `first_seen_at` 冒充；
- 任务取消、超时、重试、启动中断恢复可正常落状态；
- Pi 输出 JSON Schema 不合法时不进入正式报告库；
- 故障源返回 `failed`，不会假装本轮扫描完成。

## 18.3 端到端验收

1. “立即扫描”后页面实际显示从至少 3 个源获取的内容及有效原文链接。
2. 对相同 URL 重复扫描，事件/信号不会无限增长。
3. 点击事件“深度研究”，任务先显示 `queued/running`，SSE 呈现真实阶段，结果包含真实可点开的证据链接。
4. Pi 被强制终止后，页面能提示异常并允许安全重试。
5. 缺失字幕的视频显示“无法准确拆解前 3 秒”，不输出虚构逐字稿。
6. 日间扫描正常，电脑睡眠/关机后的漏跑有明确记录。
7. 频道画像改变后，同一事件的创意方案有可观察差异。
8. 用户可导出 Markdown，关闭网页后数据仍保存。

## 18.4 内容质量人工评估

连续收集至少 1~2 周真实事件，建立人工评估样本：

- Top 10 中有多少条确实值得看；
- 事件重复率；
- 事实错误/不当断言数；
- AI 推荐是否比直接看热门榜减少筛选时间；
- 已收藏、已研究、已制作的比例；
- 平台失败时系统是否诚实地显示不确定性。

以上质量评估才是后续改进评分算法的依据，**不要在无真实反馈前宣称“爆款准确率”**。

---

# 19. 开发阶段、交付物与停止线

## P0 — 环境验证 + 最小采集闭环（必须先做）

**工作：**

1. 检查项目目录和已有代码，不覆盖旧文件；
2. `pi --help`、`agent-reach doctor`、工具 PATH 与运行环境 smoke test；
3. 接入 HN、GitHub Trending、Hugging Face 中至少 3 个可用入口（不可用则以其他经验证的入口替换）；
4. SQLite 基础表、来源状态、去重；
5. 后台扫描 API 与简单 React 卡片列表。

**交付：** 能真实扫描、保存、查看来源、手动重复运行且不重复入库。  
**停止线：** 如果无法稳定读取至少 3 个来源，不要先开发复杂的 AI 选题工坊。

## P1 — Pi 真正嵌入、任务中心

**工作：** RPC bridge、事件转发、任务队列、取消/失败处理、结构化报告验证；至少实现 `event_research`。

**交付：** 用户从网页点击后 Pi 自主研究，页面展示真实进度与可核查结果。  
**停止线：** 如果 Pi 只是输出固定 Prompt 的一段文案、看不到实际调用和状态，则不算完成。

## P2 — 完整创作者工作台

**工作：** 事件详情、事实证据、频道 Profile、Idea Studio、收藏/忽略、Markdown 导出、Top 10 推荐与评分解释。

**交付：** 每天能够从真实资讯中选出 3 个候选视频并生成各自有依据的角度和大纲。  
**停止线：** 缺乏引证的臆测不能当作已验证事实展示。

## P3 — 自动化与稳定性

**工作：** Windows 登录启动、每日定时巡检、补跑策略、失败诊断、日志、备份、更多来源启用。

**交付：** 连续 7 天无需人工启动程序，可清楚看到成功/失败来源。  
**停止线：** 自动任务不能因同一源失败而无限重试或重复启动 Pi。

## P4 — 增强功能（按实际价值择优）

- 中英文热点时间差；
- 对标 YouTube/B站视频的真实可用字幕/评论分析；
- 基于人工反馈的排序优化；
- 重点 KOL / 官方账号一手发布监控；
- 局域网或其他设备访问（需另加保护）；
- 与本地素材、视频发布工作流对接（需要用户明确授权）。

> **进度原则：以验收结果而不是“1 天写完后端、2 天做完产品”的不可靠时间估算来推进。**

---

# 20. 给 Codex / Pi 开发代理的执行约束

下面一段可直接作为项目的开发指导原则（可复制到 `AGENTS.md`，但先检查是否已存在该文件并合并）。

```text
你正在开发 PulseRadar：个人本地 AI 科技情报与视频选题系统。

不可改变的产品前提：
1. 不是 SaaS，不做多用户、计费、租户。
2. 热点发现优先复用现成 Trending/Hot/Rising/关注列表；不自建大规模反爬。
3. 用户电脑已安装 Agent Reach，先诊断实际可用渠道；不要擅自重装。
4. Pi 是可执行的 Agent Runtime，通过 RPC 与 Python 后端交互；不是仅返回文本的 API。
5. 确定性任务（扫描调度/保存/去重/状态）优先普通代码，开放研究任务交给 Pi。
6. Windows 本机优先；不得写死 D 盘路径；使用项目根目录相对路径。
7. 先完成真实数据与真实执行链路，再做 UI 美化和扩张平台。
8. 所有抓取结果保存来源链接、时间与错误状态；不能伪造指标、发布时间、事实或视频字幕。
9. 绝不把 Cookie/API Key 写入仓库、日志、Prompt；不得绕过平台访问限制。
10. 对外发帖、删除文件、安装软件、执行未审查代码等危险行为不得无人值守执行。

工作方法：
- 动手前先读取现有项目目录、配置、Git 状态，进行影响评估。
- 先给出最小变更计划及验收标准，然后实现最小可验证闭环。
- 每个来源适配器都有 healthcheck、失败原因、样本 Fixture、契约测试。
- 每项 Pi 功能有明确 Task Schema、结果 Schema、执行日志和中断处理。
- 每个阶段完工后进行真实运行测试，不以 Mock 代替生产连通性。
- 不在用户确认前添加非必要的 Docker、Redis、Celery、PostgreSQL、复杂认证。
- 不把文档中的示例数据或示例平台能力当作已实测结果。
```

## 20.1 开发代理的首个实际任务（推荐）

> “请先不要直接写整个 PulseRadar。检查当前仓库结构、已安装的 Pi CLI/Agent Reach 能力及 Windows 环境，生成一份 `docs/ENV_AUDIT.md`：列出现有实现、可用的来源读取入口、Pi RPC 最小连通测试、风险与 P0 最小修改计划。不得重装工具、修改现有 Cookie 或覆盖业务数据。确认能够稳定读取至少 3 个来源后，再实现 P0。”

这样可以避免一上来写上万行代码，最后才发现 Agent Reach 与 Pi 没有真正接通。

---

# 21. 最关键的架构结论（供未来开发判断取舍）

1. **PulseRadar 是主应用：** 它掌握数据、配置、任务调度和界面，不是 Pi 的薄壳。
2. **Pi 是智能执行引擎：** 它负责多步研究、工具协作、核对事实和创意方案；由 PulseRadar 发起、约束和记录。
3. **Agent Reach 是跨平台能力底座：** 不等于现成统一 Trending API，具体功能必须按工具和来源逐一验证。
4. **已有热榜是第一优先级：** 先把可获得的信号筛好，而不是到处自行爬取全部帖子。
5. **固定工作由代码实现：** 定时、去重、缓存、持久化、失败重试，避免浪费 Pi 的上下文和调用成本。
6. **研究必须可溯源：** 事实、猜测、用户评论和模型推理必须区分。
7. **功能排序：** 真实采集闭环 > Pi 实际执行 > 研究结果可信 > 选题工作台 > 自动化稳定 > 高级趋势预测。
8. **最终衡量：** 系统是否真正节省了用户每天找选题、核实新闻、整理视频方案的时间，而不是看接入了多少平台或堆了多少 AI 名词。

---

# 附录 A. 官方 / 项目文档与核实入口

> 以下链接用于开发时校对实际接口，不意味着本机版本已验证。依赖和 CLI 行为更新时以对应已安装版本为准。

1. Pi 项目仓库（当前官方转向/镜像关系应以本机安装来源为准）：https://github.com/earendil-works/pi
2. Pi RPC 模式与 JSONL 协议：https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/rpc.md
3. Pi SDK 集成：https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/sdk.md
4. Agent Reach 项目主页：https://github.com/Panniantong/agent-reach
5. Agent Reach 安装与健康检查：https://github.com/Panniantong/agent-reach/blob/main/docs/install.md
6. Hacker News：https://news.ycombinator.com/
7. GitHub Trending：https://github.com/trending
8. Hugging Face Trending 模型：https://huggingface.co/models?sort=trending

# 附录 B. 后续可选升级但目前不做

- Pi SDK 内进程工具白名单与定制扩展；
- 本地语义检索/向量召回；
- 选题成效数据回传与统计归因；
- 跨平台热度领先度建模；
- Docker 化但**明确剥离本机浏览器登录态依赖**；
- 与本地视频项目的素材清单/任务管理联动。

**文档结束。**
