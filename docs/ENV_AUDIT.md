# 本机环境审计

日期：2026-10-18。项目位置 `D:\Pulse_Radar`。时区 `Asia/Shanghai`。

## 目录与 Git

开始时只有一份 63,161 字节、1,289 行架构 Markdown，没有业务代码，也没有 Git 仓库。

执行 `bd init --skip-agents --skip-hooks` 时，Beads 意外自动建立 Git 并提交辅助文件，HEAD 为 `cfb1d4bd57828f000f9e0a86b602c83b62501644`。已向用户说明；用户明确批准保留仓库、在 `master` 继续，不自动提交或推送。后续业务代码未暂存、未提交、未合并、未推送。

## 已检查的环境

| 项目 | 结果 |
|---|---|
| Python | 3.12.10 |
| Node | 24.19.0 |
| npm | 11.17.0 |
| Pi | `@earendil-works/pi-coding-agent` 1.1.0 |
| 默认模型 | antigravity / gemini-3.8-flash，直接复用用户当前配置 |
| 已有提供商扩展 | pi-antigravity 0.10.0，仅显式加载提供商入口 |
| Agent Reach | 已存在，执行 doctor；未重装、未改 Cookie |
| 后端依赖 | 项目独立 `.venv`，确切版本见 requirements.lock |
| 前端依赖 | 项目 frontend/node_modules，确切版本见 package-lock.json |

## 来源读取实测

使用 Agent Reach 技能中推荐的 Jina Reader 路径，不依赖 gh CLI，不索取登录态。

| 来源 | 入口 | 本轮条目 | 结果 |
|---|---|---:|---|
| HN Top | https://news.ycombinator.com/ | 29 | 标题、URL、HN ID、榜位可提取 |
| GitHub Trending | https://github.com/trending?since=daily | 13 | 仓库名、URL、榜位可提取 |
| Hugging Face Models | https://huggingface.co/models?sort=trending | 30 | 模型名、URL、榜位可提取 |

两轮后端真实扫描均成功。72 条信号聚合为 71 个事件，第二轮事件数仍是 71。快照按轮次保留。三个站点共用 Jina 读取服务，因此不是三个独立的网络容错后端。

### 免登录平台扩展实测（2026-10-18 第二轮）

直接请求公开接口或订阅源，不经 Jina，不使用 Cookie。稳定性为 6 轮、间隔 15 秒的短时测试，长期稳定性看来源健康与数据看板。

| 来源 | 入口 | 结果 | 处理 |
|---|---|---|---|
| B站综合热门 | api.bilibili.com/x/web-interface/popular | 6/6 成功，每次 30 条，含播放/点赞等真实指标 | 已接入 |
| B站科技区排行 | ranking/v2?rid=188 | 返回风控码 -352（同接口 rid=0、36 正常） | 未接入；-352 记为 rate_limited 可重试一次 |
| V2EX 最热 | www.v2ex.com/api/topics/hot.json | 6/6 成功，每次 9 条 | 已接入 |
| 知乎热榜 | api.zhihu.com/topstory/hot-list | 6/6 成功，每次 30 条，含热度 | 已接入；www.zhihu.com 的 v3 接口返回 401 |
| 微博热搜 | weibo.com/ajax/side/hotSearch、hot_band、m.weibo.cn、经 Jina 读 s.weibo.com | 6/6 返回 403 或 Sina Visitor System 访客页 | 免登录不可稳定读取，未接入 |
| YouTube 频道 | youtube.com/feeds/videos.xml?channel_id= | 4 个频道全部成功，每个 15 条 | 已接入，频道可在设置页编辑 |
| RSS | OpenAI、DeepMind、Google AI、Hugging Face Blog | 4 个均成功；Anthropic 无公开 RSS（404） | 已接入，订阅源可在设置页编辑 |

真实扫描（数据库副本）：5 个新来源全部 success；订阅源窗口为 48 小时时 YouTube 为 0 条，已改为 7 天（`max_age_hours: 168`），复扫得到 YouTube 3 条、RSS 25 条。知乎接口为非官方移动端接口，B站有风控，二者都可能随时失效，届时来源健康会显示异常而非空榜。

### Reddit / X / TikTok / Facebook / Instagram 实测（2026-10-19）

| 来源 | 入口 | 结果 | 处理 |
|---|---|---|---|
| Reddit | www.reddit.com/r/{sub}/.rss | 免登录可读；`x-ratelimit-remaining` 显示匿名每分钟仅 1 次，第二个请求即 429；`r/a+b+c/.rss?limit=50` 一次返回 50 条多子版 hot 帖子 | 已接入：popular + 合并订阅，间隔 61 秒；.json 接口与经 Jina 读取均为 403 |
| X 热榜 | trends24.in/united-states/ | 200，24 张小时榜，每张约 50 个话题；无推文正文，推文数多为空 | 已接入（第三方镜像）；twitter-cli 无热榜命令，且需 Cookie |
| TikTok | ads.tiktok.com creative_radar_api、tiktok.com/api/explore、/discover、经 Jina | no permission / missing required fields / 页面无热榜数据 / Jina 403 | 未接入 |
| Facebook / Instagram | — | 无公开热门接口；Agent Reach 仅支持 OpenCLI 复用 Chrome 登录态（本机未安装） | 未接入 |

端到端扫描（数据库副本）：Reddit 30 条、成功、约 64 秒，26 条有摘要，2 个事件与 HN 同一文章合并；X 30 条、成功、约 0.4 秒。

CLI doctor 在受限沙箱内显示部分 DNS 失败；沙箱外真实页面读取成功。不能把这类失败归因为用户电脑断网。其他 doctor 渠道仅是环境线索，没有完成业务 smoke test 的平台保持未启用。

## Pi RPC 验证

读取本机随附 docs/rpc.md、rpc-commands.md 和扩展示例核对协议。

- `get_state` 成功，JSONL 命令/响应 ID 可关联。
- `prompt` 命令接收不视为完成；实际观测 `agent_start`、消息事件、`agent_end`、`agent_settled`。
- 禁用所有扩展时，默认 Antigravity 模型无法注册；只加载已有提供商后，最小 JSON 测试通过。
- 真实事件研究成功调用 `pulseradar_read`；报告已保存，证据链接来自实际成功工具结果。
- 真实 Idea Studio 任务完成三角度创意并成功导出约 3,353 字符 Markdown。

研究进程禁用默认工具、MCP、技能和上下文文件发现，只允许项目的公开页面工具。创意任务再禁用该读取工具。未赋予任意 shell 或本地文件工具。

## 风险与后续验证

1. Reader 可能缓存；只报告采集时间，不冒充页面实时更新时间。
2. Markdown 页面结构改变会导致解析失败，必须修适配器而非返回假空结果。
3. Pi provider token 刷新仍由已有 Pi 提供商管理；PulseRadar 不保存或打印凭据。
4. 首版没有全网搜索工具，研究覆盖受许可域名限制；不足时标明证据不足。
5. 7 天稳定性和长期内容质量尚不能在单次开发中验收。
