# PulseRadar · 脉冲雷达

个人本机 AI/科技情报与视频选题台。真实来源 → 去重事件 → Pi 证据研究 → 三角度创意稿 → 人工编辑与 Markdown 导出。

## 当前可用

- 8 个免登录来源：HN、GitHub Trending（Agent Reach 推荐的 Jina Reader 后端）；Hugging Face 官方 API、B站综合热门、V2EX 最热、知乎热榜（直接读取公开接口）；YouTube 关注频道、RSS AI 官方博客（订阅源，只收近 7 天发布，可在设置页编辑）。
- 微博热搜免登录被 Sina Visitor System 拦截，未接入；X、Reddit、Facebook、Instagram、小红书需要登录态，TikTok/抖音无可用后端，均未接入。见 [环境审计](docs/ENV_AUDIT.md)。
- 内容补全：保存来源自带的简介、作者/频道/节点和真实互动数据（分数、评论、星数、播放、热度等）；HN 文章、无简介的 RSS 文章经 Jina 读取开头段落，HF 读取模型卡开头，每次扫描最多补读 30 条。
- AI 加工：每次扫描成功后自动排队"AI 加工"任务，用 Pi 默认模型每批 20 条生成中文标题、一句话说明、关注理由、分类与频道相关度；只依据来源标题、简介和数据，无简介时标注"仅凭标题"。首页按分类筛选，排序改用相关度。可在 `config/app.yaml` 的 `pi.automatic_digest` 关闭。
- 今日简报（首页）：AI 加工后自动生成，把过去 48 小时讲同一件事的多平台条目合并成话题，每个话题写清发生了什么、为什么重要、热度与信号、可做角度，并附原文链接；可手动重新生成，每次保存为新快照。真实运行：120 条候选整理出 12 个话题约 1 分钟。
- SQLite/WAL、Alembic 迁移、来源健康与榜位快照、相同原文跨平台聚合。
- 今日简报、今日雷达（单条线索，每页 10 个按相关度排序）、数据看板、探索、事件工作台、任务中心、设置。
- Pi RPC 真实工具调用、SSE 补发、任务取消、超时和重启中断恢复。
- 研究证据校验、频道画像、三角度视频创意、草稿版本、备注、收藏/忽略/已制作。
- 定时扫描 07:30 / 12:30 / 18:30，启动最多补一个时段，19:00 一致性备份。
- 时区 `Asia/Shanghai`，仅监听 `127.0.0.1:8765`。

## 启动

已安装依赖的本机，在项目目录执行：

```powershell
.\scripts\start.ps1
```

打开 http://127.0.0.1:8765 。前端生产构建由后端托管，不需要再启动 Vite。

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

排序使用首次发现、榜位与关键词，是低置信度启发式，不是爆款概率。没有可靠发布时间和互动指标时保持为空。跨平台只自动合并相同规范化 URL，不进行不透明的语义合并。

Jina Reader 可能返回缓存；采集时间不等于原文发布时间或页面实时更新时间。`Published Time` 元数据不作为缓存新鲜度证明。

研究只允许访问许可域名。未成功读取的链接不得当证据；结构校验无法保证每句事实都正确，发布前仍需人工核实。创意只依据已保存研究，不能把官方宣传变成独立实测结论。

尚未验收：连续 7 天无人干预稳定性、1–2 周选题质量；暂不包含跨语言机会差、对标视频字幕/评论拆解、更多登录态平台、复杂模型路由、语义聚类。

查看 [环境审计](docs/ENV_AUDIT.md)、[实施与验收状态](docs/IMPLEMENTATION_PLAN.md)、[接口与数据契约](docs/CONTRACTS.md)。原始 v1.0 设计文档保留原文件名和原内容。
