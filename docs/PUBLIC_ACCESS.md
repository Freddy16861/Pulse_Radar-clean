# 公网只读访问

使用 Cloudflare Tunnel，源站必须配置为 **HTTP / 127.0.0.1:8766**。不要指向 8765。

- `127.0.0.1:8765`：原本的本机管理入口，保持 Host / Origin 检查。
- `127.0.0.1:8766`：独立只读网关，只允许明确列出的 GET 内容接口和前端静态资源；所有写请求返回 403。来源配置、任务日志、诊断、个人笔记、选题草稿不会通过此入口公开。
- 公网页面显示 READ ONLY，隐藏管理入口和操作，关闭调用 AI 的内容翻译；固定界面文案仍可切换语言。

## 启动和停止

双击 `start-public.bat` 启动本机服务、只读网关和隧道。双击 `stop-public.bat` 停止公网访问及其守护任务。

运行 `scripts/install-public-startup.ps1` 可注册当前用户的 Windows 计划任务 `PulseRadar-Public`（不覆盖同名任务）。任务在用户登录时启动，独立于 Codex、Antigravity 和浏览器，每 20 秒检查并恢复服务进程；已安装时，`start-public.bat` 启动此任务。任务以普通用户身份运行，不保存账号密码。退出编辑器不影响服务；关机、注销或休眠仍会中断访问。`stop-public.bat` 会停止守护任务，避免服务被立即拉起；任务仍会在下次登录时启动。

隧道 Token 保存在 `.local-server/tunnel-token.txt`，此目录已被 Git 忽略。文件可首次粘贴 Cloudflare 提供的完整安装命令，启动脚本只提取 Token，**不执行文件中的命令**。不要提交或分享此文件。Token 通过 `--token-file` 提供，进程命令行和进程记录不包含 Token 值。

进程记录：`.local-server/public-processes.json`。日志：`.local-server/gateway.stderr.log`、`.local-server/tunnel.stderr.log`。启动器通过进程号、启动时间、命令行核对进程归属，重复启动复用已记录进程，端口被其他程序占用时不结束该程序。

高级命令：`scripts/public-tunnel.ps1 -Action Status` 查看进程状态，`-Action Prepare` 仅启动本地只读网关。PowerShell 执行策略要求时，可使用批处理入口。

Cloudflare 控制台中将域名路由到只读网关后，访问 `https://your-domain.example.com` 验证。电脑必须保持开机、联网且不休眠。
