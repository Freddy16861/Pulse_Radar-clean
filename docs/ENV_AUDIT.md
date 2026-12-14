# 本机环境审计

日期：2026-10-18。项目位置 `D:\Pulse_Radar`。时区见 `config/app.yaml`。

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
| 微博热搜 | weibo.com/ajax/side/hotSearch、hot_band、m.weibo.cn、经 Jina 读 s.weibo.com | 6/6 返回 403 或 Sina Visitor System 访客页 | 直接请求不可读；无头 Chrome 可读，见下节 |
| YouTube 频道 | youtube.com/feeds/videos.xml?channel_id= | 4 个频道全部成功，每个 15 条 | 已接入，频道可在设置页编辑 |
| RSS | OpenAI、DeepMind、Google AI、Hugging Face Blog | 4 个均成功；Anthropic 无公开 RSS（404） | 已接入，订阅源可在设置页编辑 |

真实扫描（数据库副本）：5 个新来源全部 success；订阅源窗口为 48 小时时 YouTube 为 0 条，已改为 7 天（`max_age_hours: 168`），复扫得到 YouTube 3 条、RSS 25 条。知乎接口为非官方移动端接口，B站有风控，二者都可能随时失效，届时来源健康会显示异常而非空榜。

### 条件请求实测（2026-10-19）

直接请求 7 个 RSS：DeepMind（`"FkT1fg"`）、Hugging Face（弱 ETag `W/"3f6f6-…"`）、量子位带 ETag，回传 If-None-Match 后都返回 304、0 字节；OpenAI、Google AI、少数派、IT之家既无 ETag 也无 Last-Modified；YouTube 频道订阅与 Reddit RSS 也都没有。数据库副本上连续扫描 rss_feeds 两次：第一次 7 个地址全部 200，第二次 3 个 304、4 个 200，两次 run 都是 success、来源无错误。

预览接口实测（数据库副本，真实网络）：simonwillison.net Atom 30 条（近 7 天 19 条，展示前 20 条）、量子位 10 条；anthropic.com/news 是网页不是订阅，返回 source_layout_changed；`https://127.0.0.1/rss` 与解析到 127.0.0.1 的 `localtest.me` 均被拒绝（feed_url_not_public）。

### 网页列表实测（2026-10-19）

https://www.anthropic.com/news 直接请求返回 200、约 430 KB 服务端渲染 HTML（Next.js，Cache-Control no-store，没有 ETag/Last-Modified，也没有 RSS）。列表项是 `<a class="PublicationList-module-scss-module__…__listItem">`，内含 `<time>Oct 18, 2026</time>`、分类和 `…__title` 标题；类名带构建哈希，所以默认配置用 `a[class*="PublicationList"][class*="listItem"]`、`[class*="__title"]`、`time` 这类只匹配稳定部分的选择器，网站改版后需要在设置页调整。页面上方的精选卡片与列表重复，不另收。数据库副本上扫描 web_lists：10 条全部有标题、链接、日期，近 7 天 4 条入库（T1，摘要经 Jina 补读）；预览接口同样返回 10 条。解析用已在 requirements.lock 里的 beautifulsoup4 4.15.0 / soupsieve 3.0.3（纯 Python），没有新增依赖。

### OPML 实测（2026-10-19）

用公开的 hn-popular-blogs-2025.opml（92 个订阅，gist emschwartz/e6d2bf86…）在数据库副本上导入：先 dry_run，再正式导入，原有 7 个之外新增 43 个到 50 个上限，2 个 http 地址（antirez.com、aaronsw.com）不导入，其余 47 个列为超过上限；再导入一次新增 0、已订阅 43。导出得到 50 个 outline，等级在 category 里，能被同一个导入器读回。

### 按节奏判断断更实测（2026-10-19）

数据库副本扫描两次 rss_feeds（第二次 3 个 304，发布日保留）：OpenAI 58 个发布日、中位间隔 1 天；DeepMind 23 天、5 天；Google AI 13 天、4 天；Hugging Face 34 天、2 天；少数派 4 天、1 天，均正常；量子位与 IT之家的订阅只列最近两天的文章，节奏未知。Anthropic News 网页列表 7 个发布日、中位 2.5 天，正常。导入 hn-popular-blogs 的 50 个订阅后：33 正常、2 可能断更（dwarkesh.com 中位 4 天、静默 18 天；dynomight.net 中位 6 天、静默 25 天）、15 未知（如 susam.net 最近一篇在 5 月，近 90 天没有；rachelbythebay.com 连接超时，未读到）。同日 3 个 YouTube 频道订阅返回 404（上游问题，其余时段可读），显示为未读到。

### 产出频率实测（2026-10-19）

数据库副本（正式库 2026-10-18 06:35 起才有快照，收录约 1 天，按 1 天平均）：HN 78 条、知乎 65 条、RSS 55 条、B站综合热门 52 条、Hugging Face 32 条、X 热门榜 30 条、网页列表 4 条、YouTube 3 条；当天新接入、尚未在正式库扫描过的国内热榜为 0。各来源抓取间隔保持 60/120 分钟不变。

### RSS 输出实测（2026-10-19）

数据库副本：`/feed/daily.xml` 5 期（1 期规则日报、4 份 AI 简报），`/feed/selected.xml` 50 条，`/feed/category/AI%20模型.xml` 15 条；带 If-None-Match 重复请求返回 304、0 字节；Host 为 evil.example 或带外站 Origin 返回 403。

### 国内平台实测（2026-10-19）

| 来源 | 入口 | 结果 | 处理 |
|---|---|---|---|
| 微博热搜 | 无头 Chrome（未登录、全新配置）打开 s.weibo.com/top/summary?cate=tech / realtimehot | 自动通过新浪访客验证；科技 30 条、总榜 52 条（含 1 条置顶），服务端渲染表格带热度；直接请求 weibo.com/ajax 为 403、m.weibo.cn 为访客页 | 已接入科技热搜与总热搜 |
| B站分区排行 | ranking/v2 直连 / 浏览器打开 /v/popular/rank/knowledge | 直连 rid=0/36/188 均为 -352；浏览器打开时同一接口返回 100 条 | 已接入知识区排行（浏览器） |
| B站热搜词 | s.search.bilibili.com/main/hotword | 直连 30 条，带 heat_score | 已接入 |
| 抖音热榜 | douyin.com/aweme/v1/web/hot/search/list（带 Referer） | 直连 50 条，带 hot_value、video_count | 已接入 |
| 今日头条热榜 | toutiao.com/hot-event/hot-board | 直连 50 条，带 HotValue | 已接入 |
| 百度热搜 | top.baidu.com/api/board?platform=wise | 直连 51 条（含 1 条置顶），无热度值 | 已接入 |
| 掘金热榜 | api.juejin.cn article_rank | 直连 50 条，带阅读/点赞/收藏 | 已接入 |
| 量子位 / 少数派 / IT之家 | RSS | 10 / 10 / 60 条 | 加入 RSS 订阅 |
| 小红书 | 无头 Chrome 打开 /explore | 未登录弹登录框，页面 __INITIAL_STATE__ 有 31 条推荐（标题、点赞、作者）；签名接口无法直连 | 待登录后实测 |
| 机器之心 / 36氪 / 虎嗅 / 快手 | RSS、newsflash 接口 | RSS 返回 HTML；快讯为 2020 年数据；连接超时 | 未接入 |

端到端扫描（数据库副本）：8 个来源全部 success，整次 38 秒；浏览器来源微博各约 23 秒、B站排行约 14 秒，其余接口 1–2 秒。

### Reddit / X / TikTok / Facebook / Instagram 实测（2026-10-19）

| 来源 | 入口 | 结果 | 处理 |
|---|---|---|---|
| Reddit | www.reddit.com/r/{sub}/.rss | 免登录可读；`x-ratelimit-remaining` 显示匿名每分钟仅 1 次，第二个请求即 429；`r/a+b+c/.rss?limit=50` 一次返回 50 条多子版 hot 帖子 | 已接入：popular + 合并订阅，间隔 61 秒；.json 接口与经 Jina 读取均为 403 |
| X 热榜 | 1.1 trends/place、GraphQL ExplorePage（twitter-cli 0.8.5，专用账号 Cookie） | trends/place 50 条（与 trends24.in 一致）；ExplorePage 9 条新闻式热点，含讨论量与分类；x.com 对无头 Chrome 的 HeadlessChrome UA 直接返回错误码 | 已接入官方接口，替换 trends24.in |
| TikTok | 无头 Chrome 打开 /explore | 未登录可得探索页约 40 条（播放/赞/评论/分享），但按 IP 地区推荐（本机所在地区）；/tag、/search 未登录有登录墙；Creative Center 接口 no permission。登录后（扫码，2026-10-19）无头 Chrome 打开 /search/video?q=AI%20agent 与 /tag/ai 各一次，均立即弹出滑块验证码：`/api/search/item/full/`、`/api/challenge/item_list/` 返回 200 但响应体为空（`/api/challenge/detail/` 只有话题信息） | 已接入探索页（登录后仍按地区推荐）与"为你推荐"：登录后无头 Chrome 读 /foryou 滚动 10 次未弹验证码，得 14 条（36 秒）。账号主页 /@openai 同样立即弹滑块验证码。关键词搜索、话题页、账号主页不接入（不绕过验证码） |
| Instagram / Facebook | 无头 Chrome 复用专用配置目录登录态 | Instagram 探索 21 条、Reels 16 条，含赞/评论；Facebook Reels 约 10 条，文案与互动数分在不同响应；均未触发验证。Playwright 打开的登录窗口带自动化标记，X/TikTok 提示"浏览器不安全"，需用普通 Chrome 窗口登录 | 已接入。账号主页（2026-10-19）：无头浏览器打开不弹验证码，帖子来自 /api/graphql 的 PolarisProfilePostsQuery（每页 12 条，含合作帖）；openai、chatgpt、nvidia、googledeepmind、runwayapp、microsoft 均有近期帖子，anthropicai、perplexity.ai、elevenlabsio、metaai 读不到帖子；6 个账号一次读取 68 秒，137 条中近 7 天 30 条 |

端到端扫描（数据库副本）：Reddit 30 条、成功、约 64 秒，26 条有摘要，2 个事件与 HN 同一文章合并；X 30 条、成功、约 0.4 秒。

登录态来源端到端扫描（数据库副本，2026-10-19）：x_trends 30 条 0.5 秒、x_explore 9 条 1.5 秒、instagram_explore 30 条 64 秒、facebook_reels 10 条 23 秒、tiktok_explore 30 条 62 秒，全部 success，整次扫描 85 秒。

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
