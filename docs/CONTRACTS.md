# 数据、任务与执行契约

## 来源

`Source` 配置先由 YAML 初始化，之后 DB 为生效配置。公开榜单固定于可信配置，不接受客户端任意替换目标 URL。

`Batch` 包含 source_id、board、fetched_at、items、status、error_code、raw_count、parser_version、duration_ms、upstream_fetched_at（未知保持空）。没有可识别条目时为 source_layout_changed，不能当作成功空榜。

五种适配器：`jina`（HTML 榜单经 Jina Reader）、`json`（B站/V2EX/知乎公开接口直连）、`feed`（YouTube 频道、RSS/Atom、Reddit 子版，以及网页列表）、`xapi`（twitter-cli 的 Cookie 客户端）、`browser`（无头 Chrome，Instagram/Facebook/TikTok 复用登录态；微博热搜与 B站排行无需登录）。适配器按平台选择，个别来源可由 `SOURCE_ADAPTERS` 覆盖（`bilibili_rank` 走浏览器）；JSON 来源可在 `JSON_HEADERS` 指定请求头（抖音需 Referer）。

国内热榜：抖音以 sentence_id 为 external_id、URL 为 douyin.com/hot/<id>，指标 hot_value、video_count；今日头条以 ClusterIdStr 为 external_id，指标 heat；百度跳过置顶行，无热度指标；掘金以 content_id 为 external_id，指标 view/like/collect/comment_count；B站热搜词指标 heat；B站排行与综合热门共用视频字段。微博热搜解析 s.weibo.com 服务端渲染的表格（capture 的 html 模式），跳过没有名次的置顶/推广行，URL 只保留 q 参数，指标 heat，byline 带"新/热/沸/爆"标记。热榜条目没有发布时间。订阅源的频道/地址/子版存于 `sources.config_json`，可通过 PATCH 修改；YouTube 只接受 UC 频道 ID，RSS 只接受 https 公网地址，Reddit 只接受子版名（最多 10 个）。

条件请求（迁移 010，`feed_states`，做法借鉴 AIHOT `sources/rss.ts`）：订阅源每个地址一行，存 etag、last_modified、response_url（跟随跳转后的最终地址）、config_hash（解析设置的摘要，网页列表的选择器变了就不再沿用旧验证信息）、checked_at 与 changed_at（最后一次回 200 的时间）。下次请求带 If-None-Match / If-Modified-Since；304 且最终地址与上次相同时这个地址算"无更新"：不解析、不算失败、不触发 source_layout_changed，整个来源全部无更新时 run 为 success、count 0（任务事件 source_finished 带 unchanged 数）；304 但跳转到了别的地址时，不带验证信息重新完整读一次；没发验证信息却收到 304 视为 source_unavailable。验证信息只在该次读取成功并入库时，与入库同一个事务写入，读取失败或解析不出条目的地址保留旧值，崩溃不会跳过条目。

预览（先预览再添加，借鉴 AIHOT "先预览，再创建"）：`POST /api/sources/preview` `{"kind": "rss", "url": "https://…"}` 只抓取一次，不写库（不建信号、不存验证信息），返回 title、final_url、total（解析出的条目数）、recent（`scanning.max_age_hours` 窗口内、扫描会收的条数）、window_hours 和前 20 条（title、url、published_at、summary、byline、in_window）。地址先过与 PATCH 相同的公网校验（`sources.public_url`，`main.public_feed_url` 调用它）；抓取时每一跳（含跳转）都要求域名解析出的全部地址是公网地址（`sources.resolved_public`），否则 400 `feed_url_not_public`；抓取失败返回 502 和与扫描相同的错误码（source_unavailable、parse_failed、source_layout_changed 等）。

网页列表（`web_lists`，platform `web`，配置项借鉴 AIHOT `web_list`）：`config_json.lists` 每项为 url、name、tier 与 itemSelector（必填）、linkSelector、titleSelector、publishedAtSelector、summarySelector、allowUrlPrefixes、denyUrlPrefixes、baseUrl、publishedAtUtcOffset；`PATCH /api/sources/web_lists` `{"lists": [...]}` 整体替换（最多 20 个），未知配置项 422，选择器写错或缺条目选择器 400 `invalid_selector`，地址过公网校验，空字段不保存，等级未写时官方域名为 T1、其余 T2。走 `feed` 适配器：同样的条件请求（config_hash 为选择器等解析设置的摘要）、同样的 7 天窗口（没有日期的条目不收）、同样的部分失败规则；选择器一条都没匹配到为 source_layout_changed。解析（`sources.parse_web_list`）：itemSelector 在整页找条目，其他选择器在条目内取第一个匹配（也可匹配条目自身）；链接取 href，按跳转后的最终地址（或 baseUrl）补全，同站 http 升为 https，指回列表页自身的跳过，重复链接只取第一次；标题取节点文字（不填用链接文字）；日期依次读 datetime、content、title 属性和文字，接受 ISO、RFC 822、`Oct 14, 2026` 这类英文日期和 `2026年10月14日`/`2026-10-14`，纯日期按 UTC 零点，不带时区的时间按 publishedAtUtcOffset（默认 +08:00），版本号、缺日的月份、不存在的日期不算日期；地址前缀规则忽略协议。external_id 与 URL 都是规范化后的文章地址，byline 为列表名称。只读原始 HTML，不执行 JavaScript，不经 Jina；摘要补读与 RSS 相同。预览 `{"kind": "web_list", "list": {...}}`，校验同 PATCH。

OPML（`opml.py`）：`POST /api/sources/rss_feeds/opml` `{"opml": "<文件内容>", "dry_run": true|false}`（最大 1 MB）读出所有带 xmlUrl 的 outline（含嵌套文件夹），名称取 title 或 text；含 DOCTYPE/ENTITY、不是 opml 根元素或无法解析的为 400 `invalid_opml`。逐个判断：非 https 为 not_https，过 `sources.public_url`（与 PATCH 相同）不通过为 feed_url_not_public / invalid_feed_url，规范化后与已有订阅或本文件前面的重复为 duplicates，超过 50 个为 too_many_feeds；新增的追加在原列表之后，等级按域名自动定（官方域名 T1，其余 T2）。dry_run 只返回结果不保存。返回 found、total（导入后的订阅数）、added、duplicates、rejected（url、name、reason）。`GET /api/sources/rss_feeds/opml` 导出 OPML 2.0（`text/x-opml`，附件），每个订阅一个 `type="rss"` 的 outline，等级写在 category（`#T1`）。只支持 RSS 来源，其他为 400 `feeds_not_supported`。

按节奏判断断更（`cadence.py`，迁移 011，规则借鉴 AIHOT docs/sources.md"抓取频率"）：`feed_states.output_days` 存这个地址近 90 天的发布日（UTC 日期，去重），`last_entry_day` 存它列出的最新一条的日期（不限 90 天）。每次完整读取（200 且解析出条目）把这次列出的全部条目（不只 7 天窗口内的）的发布日并入并裁到 90 天，304 不改；与验证信息同一事务写入。output_days 为空（NULL，从未完整读取）的地址下次不带验证信息，保证升级后先完整读一次。判断：90 天内的发布日少于 4 个为 unknown（reason：not_read 从未完整读取、none_in_window 读过但窗口内没有、too_few_days 不足 4 天），否则相邻日期间隔的中位数为节奏，距最后一个发布日的天数超过 4 倍中位间隔为 stale（可能断更），其余 ok。unknown 不是故障，不影响来源状态；抓取间隔 min_interval_minutes 不参与判断。与 AIHOT 的差别：发布日取订阅源/网页列表本身列出的日期，而不是入库文章的发布/发现时间，所以没有"首次导入算一天"这一条。`GET /api/sources` 对 rss、youtube、reddit、web 来源附 `feed_health`：按当前配置的每个地址给 url、name、status、reason、days、last_day、silent_days、median_gap_days、last_entry_day、checked_at、changed_at。

产出频率（只显示）：`GET /api/sources` 每个来源附 `output_7d` `{count, per_day, days: 7, observed_days}`。count 为这个来源在最近 7 天里第一次观测到的信号数（按 metric_snapshots 里每个来源、每个信号的最早 observed_at 计算，同一信号被别的来源先收到不影响它在这个来源的计数）；per_day = count ÷ min(7, 这个来源最早快照至今的天数，至少 1)；没有任何快照的来源为 0。借鉴 AIHOT 按近 7 天产出调整抓取频率的做法，但只显示，不修改 `min_interval_minutes`，也没有定时调整任务。

Reddit：popular/all 单独一个订阅，其余子版合并成一个 `r/a+b+c` 订阅（limit=50），两次请求间隔 61 秒（匿名每分钟 1 次），429 时等一分钟重试一次。条目保持 hot 顺序，按订阅交替排名，同一帖子只取第一次出现。外链帖子的 URL 为被链接文章（Reddit 自身托管的图片/视频仍用讨论页），自述正文作为 summary；没有互动指标。

X（`xapi`）：凭据优先取环境变量 `TWITTER_AUTH_TOKEN`/`TWITTER_CT0`，否则读 `PULSERADAR_TWITTER_CONFIG`（默认 `~/.agent-reach/config.yaml`）；缺失或失效为 auth_required。`x_trends` 调 1.1 trends/place（`config_json.woeid`），跳过推广项，URL 为 x.com 搜索页，有讨论量时附 `tweets`。`x_explore` 取 ExplorePage 里的 TimelineTrend：新闻故事 external_id 为 `story:<id>`、URL 为 x.com/i/trending/<id>，普通话题为小写名称与搜索页；"15K posts" 记为 `posts`，分类写入 byline。没有发布时间和 summary。

浏览器来源（`browser`）：同一配置目录 `data/browser-profile` 由模块级锁串行使用；UA 去掉 HeadlessChrome，不启用自动化标记。只保存匹配平台 API 路径的响应体，解析为纯函数。跳转到登录页或 challenge/checkpoint 为 auth_required；配置目录被登录窗口占用为 browser_busy；未找到 Chrome 为 browser_unavailable；页面打开了但没解析到条目为 source_layout_changed。Instagram 按 code 去重，Reels 用 /reel/、帖子用 /p/；Facebook 从 Story 取文案、作者、时间、视频 ID，互动数来自另行返回的 feedback 对象（id 为 base64 的 `feedback:<post_id>`）；TikTok 跳过广告；`tiktok_explore` 读探索页（按地区），`tiktok_foryou` 读"为你推荐"（按账号兴趣，滚动 10 次）。capture 的标记同时匹配响应 URL 和 GraphQL 操作名（请求头 x-fb-friendly-name）。`instagram_accounts` 逐个打开 `config_json.accounts` 的主页，只保留 PolarisProfilePosts* 查询里的帖子（含合作帖，不含页面推荐），跨账号去重，按 `max_age_hours` 过滤并按发布时间倒序；窗口内无新帖为成功空结果，有账号没读到帖子时 run 为 partial、warning 为 some_accounts_failed，全部为空为 source_layout_changed。账号名经 PATCH 校验（字母数字点下划线，最多 10 个，存小写）。标题取文案第一行（最多 120 字），文案更长时整段作为 summary（来源原文）。

`Item` 为平台资源 ID、规范 URL、标题、榜位、真实指标与可空的 published_at。首版不从人类相对时间反推发布时间，不捏造互动指标。采集时间、首次发现时间与发布时间严格区分。

信源分级（`tiers.py`，迁移 007；等级划分与间距借鉴 AIHOT `industry/selection.ts`）：`sources.tier` 为 T1 官方一手（官方博客、Instagram 官方账号）、T1_5 官方账号与准官方（GitHub 仓库页、Hugging Face 模型卡）、T2 媒体与个人（HN、Reddit、B站、YouTube 个人频道、推荐流等）、HOT 热榜。多订阅源的来源给每个订阅源/频道/账号单独标 `tier`（存于 config_json，PATCH 时可带；RSS 未写时官方域名默认 T1，其余 T2；Instagram 账号默认 T1）。入库时信号记下携带它的订阅源等级，同一信号被多个来源收到时保留最一手的等级；事件等级取其信号中最一手的。排序把等级加到 AI 加工的相关度上（T1 +16、T1_5 +11，对应 AIHOT 门槛 60/65/76 的差距，封顶 100），只算一次，不另做第二次独立打分；今日简报候选按同一排序截取，提示词里附每条来源的等级。`PATCH /api/sources/{id}` 接受 `tier`；设置页可改每个来源的等级，订阅源编辑框行末写 `#T1`/`#T1_5`/`#T2`。

旧文不刷屏（`freshness.py`，借鉴 AIHOT 同名规则）：热榜类来源（等级为 HOT 的来源：知乎、微博两榜、抖音、今日头条、百度、掘金、B站热搜词、X 热门榜与探索）本身表示"此刻在热"，不受限制。其余为文章型来源：信号要有可信发布时间，且发布时间不早于首次发现前 `scanning.max_age_hours`（默认 168 小时）；GitHub 与 Hugging Face 的可信时间是仓库/模型创建时间，趋势榜常见几个月前的仓库，只要求有日期、不按窗口归档。事件只要有一个信号满足条件即可列出。不满足的事件照常入库、加工，但不进今日简报候选、不进"全部线索"默认视图和分类计数（`GET /api/events?held=true` 与按收藏/忽略等状态筛选时显示，`held_back` 为 undated 或 archived）。HN 的时间取官方 API 的 item.time（发帖时间），GitHub 取 repos API 的 created_at，每次扫描只查库里还没有日期的条目（最多 30 条，失败保持无日期）；后续读到的日期会补进已有信号，已知日期不被覆盖。

`raw_signals(platform, external_id)` 去重；多个来源榜单通过 snapshots 关联同一资源。相同 canonical URL 关联同一事件；保留各平台 signal、来源、run 与 snapshot。URL 只去常见跟踪参数，保留资源查询参数、路径大小写和协议。

## 本机 RSS 输出

`outfeeds.py`（结构借鉴 AIHOT `publication/feeds.ts`、`routes/feeds.ts`）。三类 RSS 2.0，`application/rss+xml; charset=utf-8`，GET 与 HEAD：

- `/feed/daily.xml`：规则日报（daily_reports）与 AI 今日简报（briefs）各最近 30 期，一期一个 item，按生成时间倒序。guid `daily-<刊期>` / `brief-<id>`（isPermaLink=false），link 为本机首页，pubDate 为生成时间，category 为"规则日报"/"AI 今日简报"；description 里日报列正文（头条带说明与关注理由）和快讯，简报列每个话题的概要、为什么重要和引用原文链接。
- `/feed/selected.xml`：近 7 天（按首次发现）已加工、未忽略、通过"旧文不刷屏"的事件里，AI 相关度达到其信源等级门槛的（`daily.THRESHOLDS`：T1 60、T1_5 65、T2 与热榜 76）；同一故事只留分数（相关度 + 等级加分，封顶 100）最高的一条；按发布时间（信号里最早的发布时间，没有则首次发现时间）倒序，最多 50 条。title 为中文标题，link 为原文，guid 为事件 id，category 为分类，description 为一句话说明、关注理由、相关度与来源、原标题和原文链接。
- `/feed/category/<分类>.xml`：同上，只取该分类（8 个固定分类，路径里 URL 编码）；未知分类 404。

ETag 为整份文档的 SHA-256 前缀（`"rss-…"`），If-None-Match 命中返回 304 空响应；`Cache-Control: private, max-age=300, must-revalidate`。文档里没有构建时间等随时间变化的字段，内容不变 ETag 就不变。频道与条目链接按请求的 base URL 生成（127.0.0.1 或 localhost）。路由走与其他接口相同的 `local_only` 中间件（Host 只允许 127.0.0.1/localhost，Origin 只允许本机前端，拒绝 cross-site），不加 CORS；服务只监听 127.0.0.1。`GET /api/feeds` 列出这些地址供设置页显示。

## 任务

状态：queued → running → succeeded / partial / failed；queued → cancelled；running → cancelling → cancelled；进程重启后的 running/cancelling → interrupted。

- worker 单实例；采集最多并发 2。`ai.backend: pi` 时所有任务一条队列、同一时间一个；`agy` 时分两条通道：手动通道（研究、创意）和后台通道（扫描、加工、聚簇、简报）各自按优先级取任务，点研究不再等后台跑完。
- 重叠的活动扫描复用任务；扫描间隔内相同来源集复用最近成功任务，不修改采集时间。
- rate_limited/network_timeout 最多一次自动重试；认证和页面结构错误不自动重试。
- 部分来源失败时任务为 partial，保留成功来源数据与失败来源最后成功时间。
- 手动研究和创意优先于扫描队列；每个任务保留独立 ID。
- 尚未提供通用自动 retry_wait 调度；失败后用户重新触发生成新的执行记录。

SSE `id` 是 task_events.sequence，`Last-Event-ID` 或 after 参数支持补发。终态发完持久事件后关闭流；无伪造百分比。

## Pi

双向 UTF-8 JSONL，严格 LF 分隔；stdout 协议与 stderr 分离。只在 agent_settled 后校验最终业务产物；provider 错误、无产物、错误 Schema 均失败。

宿主执行运行时长与调用数预算，取消先发送 abort，5 秒内未退出则结束子进程。不会因浏览器关闭而取消任务。研究每任务独立 Pi 进程，worker 队列限制为单并发，不按 HTTP 请求无限创建进程。

模型沿用 Pi 当前默认配置。显式加载提供商扩展、项目受限工具；其他扩展/MCP/默认文件工具不启用。工具内部再次检查 HTTPS、许可域名、端口、无账号信息、响应体大小与调用预算。

## agy（官方 Antigravity CLI）

`config/app.yaml` 的 `ai.backend: agy`（默认）时，`pi_bridge.run` 转给 `agy_bridge.run`，调用方和返回结构不变。每次调用一个 `agy` 进程，prompt 走 stdin（`--input-format stream-json`，不受命令行长度限制），读 `--output-format stream-json`；最终答案取最后一段有文字的 agent_response。模型：`ai.agy_model`（默认 gemini-3.8-flash-low），研究用 `ai.agy_research_model`（medium）。

agy 会加载全部内置工具（命令行、读写文件、浏览器、网页搜索…），没有关掉的参数，而且用户全局授权（如 `read_url(*)`）对它同样生效，所以边界是工作目录 `DATA/agy/<mode>/.agents/hooks.json` 里的 PreToolUse hook（`agy_hook.py`）：
- `closed`（加工、聚簇、简报、创意）：所有工具一律拒绝。
- `research`：只放行 `pulseradar_pulseradar/pulseradar_read`（`agy_tools.py`，该工作目录插件里的 stdio MCP 服务，与 `pi-tools.ts` 同样的许可域名、HTTPS、端口、大小与调用预算检查），且 URL 在许可域名内；其余全部拒绝。agy CLI 没有直接读网页的工具，也没有项目级授权，无交互模式不能弹窗确认 MCP，所以研究调用带 `--dangerously-skip-permissions`，此时 hook 仍硬拦截（实测命令、读文件、网页搜索、非许可域名均被拒）。
- hook 本身出错或超时时 agy 拦下那次调用（实测）。另设第二道防线：stream 里出现未授权工具执行完成（state DONE）就立即结束整个进程树并报 `tool_not_blocked`。
- 研究能引用的 URL 只来自 MCP 服务实际读成功后写的日志（每次运行单独一个文件，运行结束删除），不信任模型自报。
- 分页：agy 只把不超过 10240 字节（UTF-8，按字节不按字符：3600 个汉字 = 10800 字节即被隐藏；agy 1.4.7 带 hook 实测 10240 显示、10241 隐藏）的工具结果直接给模型，更大的一律换成"The output was large and was saved to: <文件>"，而读文件被 hook 拒绝，模型等于什么都没看到——曾导致研究反复换地址读满预算、报告只依据小文件。所以 `pulseradar_read` 每次最多返回 9500 字节（`PAGE_BYTES`，按 UTF-8 字节算整个回复，留约 7% 余量）；返回前先去掉图片与徽章、内嵌 HTML 标签，以及模型本来就读不了的链接地址（非许可域名、相对路径；许可域名的链接保留地址），实测正文减少 5–10%，带 `offset`、`next_offset`（最后一段为 null）、`total_characters`；模型用同一 url 加 `offset` 继续读。同一 url 一次运行只下载一次，后续分段不计入调用预算；桥接的步数上限相应放宽到 `max_tool_calls × 4`。Pi 不截断工具结果，`pi-tools.ts` 不分页。

研究读网页（`agy_tools.py` 与 `pi-tools.ts` 相同），不需要任何 key：GitHub 仓库首页、Hugging Face 模型/数据集/Space 首页直接读 README（`raw.githubusercontent.com/<owner>/<repo>/HEAD/README.md`、`/raw/main/README.md`），因为 Jina 给这类页面的 Markdown 前 2.4 万字几乎全是导航（实测研究因此读不到正文）；README 读不到（如需登录的模型卡 401）再走下面的顺序。其他页面先走 Jina Reader；匿名 Jina 每个 IP 每分钟 20 次、且与扫描补读共用，被拒（403/429）或失败时直接读页面本身，只保留可见文字（去掉 script/style/标签）。仓库内的其他页面（issue、release…）绝不拿 README 顶替，否则证据与链接对不上。直接读只跟随仍在许可域名内的跳转（最多 3 次），原始 HTML 上限 2 MB，输出仍截到 2.4 万字；`raw.githubusercontent.com` 只能由这一步自己生成，模型不能直接请求。都失败时报 Jina 的错误码。返回里 `read_via` 为 jina / readme / direct。实测 openai.com 直接读会被其防护拦截（403）。

取消、超时或被防线终止时用 `taskkill /T` 结束 agy 及其 language server、MCP 子进程。错误码：`agy_unavailable`、`agy_not_logged_in`、`agy_crashed`、`rate_limited`、`model_error`、`tool_not_blocked`。每次调用 agy 自身约 1 万输入 token 的系统提示，且会在 `~/.gemini/antigravity-cli/conversations` 留一条对话记录。

加工并行：agy 下 `digest` 的批次最多 `ai.agy_parallel_batches`（3）批同时跑；任一批遇到限流，该批稍后单独重试，本次加工剩余批次改为逐批。聚簇批次前后依赖（前一批的归组结果是后一批的候选），保持逐批。Pi 下一律逐批。

## 内容补全与 AI 加工

`raw_signals.summary` 只保存来源提供的文字（接口简介、订阅源摘要、页面开头段落、模型卡开头），不保存模型生成内容；补读失败保持为空。`byline` 为作者、频道、节点、站点或语言。

`events.insight_json` 为 AI 加工结果：title_zh、what、why、category（固定 8 类）、relevance（0–100）、tags，加上 basis（summary / title_only，由宿主按是否有简介判定）、input_hash、model、processed_at。加工任务 `digest` 每批独立调用 Pi（禁用工具），输出经 Pydantic 校验；未知或重复的 event_id 丢弃，缺失条目留待下次；单批失败不影响其他批次（任务为 partial）。标题和简介不变时不重复加工。AI 加工结果只用于导读与排序，不是事实核实。

## 事件聚簇

`cluster.py`，迁移 008（关系定义、判断方法、14 天召回、文字召回与置信度门槛借鉴 AIHOT，见 NOTICE）。事件（一个规范 URL）之上再分"故事"：`stories` 一行一个故事；`event_clusters` 每个事件一行：story_id、occurrence_id（同一次发生的报道共用，后续进展另起）、role（root / occurrence / development / roundup）、relation、confidence、matched_event_id、method（pi / lexical / root / unjudged / manual）、attempts、locked；`event_relations` 保存模型对每个候选给出的关系（relation、confidence、note、similarity、model、prompt_version、task_id），作为审计记录。

链路：scan → digest → cluster → brief。AI 加工有新结果后排队 `cluster`（优先级 42，在加工之后、简报之前）；没有待归组的事件时直接排简报（扫描无新内容时仍按"最新简报超过 6 小时"判断）。都在后台通道（Pi 下与所有任务同一队列）。

待归组：已加工、首次发现在 `cluster_recall_days`（14）天内、分类不是"大众热点"、还没有 done 记录的事件，按首次发现先后处理，每次最多 `cluster_max_events`（200）条——升级后第一次运行就是有上限的回填，`POST /api/clusters`（可带 limit）可手动触发。召回：AI 中文标题、原标题、有简介时的一句话说明和实体名，切成中文二字组、英文词与数字、实体，按本次文档集 IDF 加权算余弦；同一次发生只取最像的一条，≥0.14 的前 5 个作候选（实测 221 条中约 40 条有候选）。没有候选的直接成为新故事；与候选几乎相同（≥0.9）的直接并入（method=lexical），不调模型。其余每 `cluster_batch_size`（6）条一批调用一次 Pi（禁用工具），对每个候选判 SAME_OCCURRENCE / SAME_STORY / UNRELATED / ROUNDUP，Pydantic 校验，每条新报道必须恰好覆盖每个候选，缺答的那条记一次失败、不当作"无关"。并入规则：SAME_OCCURRENCE 且把握 ≥0.8 并入该候选的同一次发生；否则 SAME_STORY 且 ≥0.75 并入该故事、另起一次发生；判为 ROUNDUP 的自成故事，且不再作为别人的候选；其余自成故事。不做 AIHOT 的第二个模型复核（会让 Pi 调用翻倍），也不做故事间合并。

可靠性：单批失败只影响本批，记 attempts 后继续下一批；连续 2 批失败（限流、超时）结束本次运行，剩余下次再判；同一事件失败 3 次后自成故事（method=unjudged），不再无限等待。已归组的事件不再自动重判；人工改过的（locked）任何任务都不覆盖。写入时以候选的当前归属为准（运行中被人工挪动也不会写错）。

人工更正：`POST /api/events/{id}/cluster` `{"action": "detach"}` 拆成独立故事，`{"action": "join", "target_event_id": "…"}` 并入目标事件的同一次发生；两者都设 locked。

"全部线索"默认按故事折叠（`fold=false` 可关闭）：每个故事一张卡片，`total` 为故事数；最新排序时代表卡片取等级最一手、平台最多、最新的那条，相关度排序时取排序最前的那条；`cluster` 字段给出 story_id、size 和其余报道（平台、署名、等级、关系、把握、是否人工）。详情页另给 `relations`。今日简报候选里同一故事的条目带相同的 `story` 短标记，提示词要求放进同一话题。

## 事件热度与排序

`heat.py`（窗口、每来源一次与 24 小时半衰借鉴 AIHOT `events/hot.ts`），只读快照，不调模型。热度按故事算（未归组的事件自成一个故事）：取最近 48 小时内的观测，每个独立来源只算一次，贡献为 0.5^(距今小时/24)，用它在窗口内最后一次出现的时间。来源是榜单本身（`sources.id`）；按时间排列的订阅流（RSS、YouTube 频道、Instagram 账号）每个订阅源/账号各算一个来源，时间用帖子的发布时间（出现在订阅流里不代表有人关注）。同样算法回到 6 小时前（只用当时已有的观测）得到 heat_prev：故事最早的成员首次发现不到 6 小时、且 6 小时前没有观测的为 new；heat ≥ 1.5 × heat_prev 且至少多 0.75（约一个新来源）为 rising；其余为 steady / cooling。同一请求内只算一次（缓存在 Session.info）。

参考优先级（`ranking.score`）= 50% × 相关度（含信源等级加分）+ 40% × 热度分（100 × (1 − e^(−热度/2))，一个新来源约 39、三个约 78）+ 10% × 榜位；热度取代原来的"首次发现距今小时"。`score_json` 增加 heat、heat_score、heat_trend、heat_trend_pct、heat_sources。`GET /api/events?sort=heat` 按热度排序。`sort=priority|heat` 只排近 14 天首次出现的事件（`routes_events.RANK_WINDOW_DAYS`），一次批量算分（`routes_events.ranked`，与逐条 `event_data` 的分数一致），不再截取最新 2000 条；`total` 为窗口内的数量。`sort=latest` 不受窗口限制。今日简报候选按同一优先级截取。趋势洞察 `hot`：至少 2 个独立来源的故事，按热度取前 10，附 trend、trend_pct、sources、platforms、合并的报道数。

## 今日简报

`brief` 任务在事件聚簇之后自动排队（扫描后无新内容时，若最新简报超过 6 小时也会刷新），也可手动触发。候选为 `brief_window_hours` 内已加工、未忽略的事件，按排序取前 `brief_max_candidates` 条，一次调用 Pi（禁用工具）合并话题并撰写。输出经 Pydantic 校验：未知 id 丢弃，每个事件只归入第一个包含它的话题，空话题丢弃，最多 `brief_max_topics` 个。每次生成写入新的 `briefs` 快照（headline、topics、candidate_ids、platforms），失败不影响上一份简报。话题只综合已有说明与互动数据，不是事实核实；lead_event_id 为话题内相关度最高的事件，用于深度研究入口。

## 规则日报

`daily.py`，迁移 009（规则借鉴 AIHOT `docs/selection.md` 的"日报"，入选门槛沿用其 `industry/selection.ts` 的分级门槛）。不调用模型，与 AI 今日简报并存，模型不可用时作兜底。`daily_reports` 每个刊期一行（edition_date 唯一，window_start/end 为 UTC，rule_version，content_json），写入后不再改写。

刊期：`app.timezone` 当天 08:00 出刊，覆盖前一天 08:00 到当天 08:00。调度器每小时 :05 和 :35 检查一次，启动时也检查；到点的刊期写一次，停机错过的最多补 3 天（从旧到新，最早不早于有数据的那天），没有达到门槛的刊期照常写空刊。`POST /api/daily` 立即检查；`GET /api/daily` 列出刊期，`GET /api/daily/{date|latest}` 读一期。

选条：报道（事件）归入"首次发现"与"AI 加工完成"中较晚的那个时刻所在的刊期，每条报道只进一期；已忽略的、旧文不刷屏拦下的不进。按事件聚簇的故事分组：故事里有一条新报道的相关度达到其信源等级门槛（T1 60、T1_5 65、T2 与热榜 76），或有官方一手报道且窗口内有 3 个以上独立来源（与热度相同的来源定义）时入选。一件事一条：取新报道最多的那个"同一次发生"，由其中等级最一手（再按相关度）的报道出面，故事的其他新报道列在下面（developments）。最近 7 期（正文或快讯）报过的故事是跟进：只有窗口内有 T1/T1_5 的新报道（当事方的新动作）或 4 个以上独立来源时才进正文，否则进快讯。重要性 = 最高相关度（含等级加分）+ 4 × 独立来源数 + 有官方一手 10 − 跟进 15，从高到低排；同一来源（榜单，或订阅流里的单个订阅源/账号）正文最多 2 条，前 12 条为正文（第 1 条头条，第 2–4 条今日看点），之后最多 10 条一行快讯（reason：follow_up / source_cap / overflow）。条目保存生成时的标题、说明、来源和链接。

## 趋势洞察

`GET /api/insights?days=N` 只读已存数据，不调用模型。时间按从现在倒推的 24 小时窗口划分（0 为最近 24 小时），不随午夜清零。升温榜统计最近窗口里提到某名称的不同事件数，与之前有数据的窗口日均比较；没有历史时不给倍数。名称来自 digest 的 `entities`（`DIGEST_VERSION` 变化会让 7 天内线索重新加工一次），按去空格、连字符、点后的小写形式合并。增速用同一信号最近两次快照（36 小时内、间隔至少 15 分钟）的主要指标差除以小时数，再除以该平台当前中位速度来跨平台排序，每平台最多 3 条。长线话题为出现在 2 个及以上窗口的事件。选题进度以当前反馈状态、研究报告和创意稿推导。

看板用到的附加字段：`day_labels`（与 `data_days` 一一对应，按时区写成窗口结束日 `MM/DD`）；`volume`（每个平台每个窗口出现的不同事件数 `counts` 与范围内合计 `total`，按合计降序）；`daily_events`（每个窗口的不同事件数）；`resonance.matrix`（升温与共振名称前 6 个 × 其出现平台，值为最近窗口里提到该名称且出现在该平台的事件数）；`long_running[].presence`（按 `data_days` 的 0/1 在榜标记）；`latest`（范围内最新发现的 12 条，排除已忽略）；`status.events_prev_window`（上一个同长度范围的不同事件数，用于"较上期"）。

## 研究可信度

研究 JSON 对照 Pydantic Schema 校验，event_id 必须一致，关键断言必须附来源，所有引证 URL 必须属于本次成功读取集合。事实状态为 verified、reported、disputed、unverified、false。结构校验和来源可追溯不等于独立事实查证，UI 保留证据不足提示和原始链接。

## 创意与反馈

创意必须依赖已有研究，保存 report ID、Profile 快照、provider/model 和版本。至少三个角度；claim_refs 引用研究内合法且非 false 的断言。人工编辑生成新版本，不覆盖旧稿。Markdown 不执行 HTML 或脚本。

反馈以当前编辑状态保存，可 reset；个人备注保留于 feedback。未实现完整反馈操作历史审计。

## 本机保护与恢复

监听 loopback，检查 Host、Origin 与跨站请求。数据库开启 WAL/外键/busy_timeout；迁移通过 Alembic 管理，初始迁移是冻结的显式建表语句。

SQLite backup API 一致性备份；不在写入时直接复制主库。调度使用本地时区、DB 时间为 UTC。时段账本限制启动补跑为最近的一个时段；系统睡眠期间不声称执行成功。

## 2026-10-20 审计整改

- `GET /api/health` 增加 `app: "PulseRadar"`，`start-server.bat` 以它判断 8765 端口上的确是本服务。
- 本机访问检查只接受 Host `127.0.0.1` / `localhost`（不再接受测试客户端的 `testserver`）。
- 定时扫描的 `feed` 适配器（RSS、YouTube、Reddit、网页列表）与预览相同，每一跳都校验解析地址为公网，失败为 `feed_url_not_public`。
- 摘要补读 `sources.enrich(platform, items, cap, reader)`：`reader` 取 `scanning.reader`（`jina` 默认，限流或连续 3 次失败后本次改为直连读取；`direct`；`off`）。直连读取逐跳校验公网地址，只解析 HTML。
- 订阅源与 OPML 用 defusedxml 解析：含实体声明的 XML 视为解析失败（`parse_failed` / `invalid_opml`），不展开。
- 保留期（`retention.prune`，19:00 备份前）：删除早于 `retention.snapshot_days`（90）的快照，但每个条目保留第一次和最近一次；删除已结束超过 `retention.task_event_days`（30）天任务的 `task_events`；有删除时 VACUUM。结果写入调度账本 `last_prune`。
- 科技与 AI 规则（`topic.on_topic` / `topic.on_topic_sql`，`topic.min_relevance` 默认 60）：`GET /api/events` 所有参数组合只返回符合规则的事件；`GET /api/categories` 不再返回 `大众热点`；`/api/briefs/{id}`、`/api/daily/{edition}` 与 `/feed/daily.xml` 读取时去掉已知不符合规则的条目（简报话题全部不符合则整题不显示）；`/api/feeds` 不列、`/feed/category/大众热点.xml` 返回 404；`/feed/selected.xml` 只含符合规则的线索；`brief.candidates` 与日报候选池只取符合规则的事件；故事成员卡片（`cluster.members`）不含不符合规则的报道，`size` 按显示的成员计。趋势洞察 `status` 增加 `collected_in_window`、`filtered_out`、`min_relevance`，`events_in_window` / `events_prev_window` 只计符合规则的事件。
- AI 加工排队顺序（`digest.pending_events`）：信源等级 T1 → T1_5 → T2 → HOT，同级科技平台优先，再按新到旧。
