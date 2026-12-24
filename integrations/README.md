# 连接公司内网后 5 分钟上线验收清单

准备好 Python 3.9+、Node 22+（升级到 dsh 0.3.0+ 时需 Node `^24.22.3 || >=26.13.1`）、兼容范围内的 dsh（`0.2.1-rc.2` – `0.3.x`）和两台获准互访的设备。以下命令从仓库根目录执行。五分钟按依赖和虚拟网络已就绪估算。先用只读听云账号，关闭终端跟踪、浏览器网络导出及隧道请求记录。请勿把密码或密钥粘贴到聊天、脚本、命令行或 Git。

### 第 1 分钟 · 安装与启动

```bash
cd /path/to/tingyun-cli
integrations/dsh-plugin-tingyun/install web
source integrations/gateway/env.example
integrations/start-local
```

安装脚本执行 `npm run build`、`npm pack` 和 `dsh plugin --profile web add --offline <本地 tgz>`。保持安装包路径稳定。脚本通过 bundle 插入独立 Cordis 条目，保留原 profile 补丁。若已有 Web 进程，先正常退出。本次开发仅装入临时 profile。移除用 `dsh plugin --profile web remove dsh-plugin-tingyun`，另在凭据管理中处理授权记录。

联合启动脚本在前台运行，Ctrl+C 同时停止本次网关与 Web。默认 Web 在 127.0.0.1:18762，命令 API 在 127.0.0.1:18761。独立运行网关可用 `integrations/gateway/gateway start`，前台 Ctrl+C 停止。加 `--standalone` 使用外部已安全配置的 `TINGYUN_BASE_URL` 和 `TINGYUN_AUTHORIZATION`，不向插件取值。两种模式不要同时占用同一端口。默认 Run 在仓库本机 `.tingyun-runs/`。更换账号或上游时为每个环境指定不同的 `TINGYUN_DATA_ROOT` 绝对目录。

### 第 2 分钟 · 配置和登录

1. 在 dsh Web 右侧栏打开新标签页，选「听云 APM」。在「设置」里输入受信的地址源（协议、主机、可选端口，不带路径和查询参数）、账号与密码，优先 HTTPS。确认目标后保存。也可使用注册的「听云 APM」授权流。
2. 在内嵌页面点「自动填账密」，检查表单后手动登录。复杂表单可手填。首次业务请求成功后状态应显示「已捕获 Token」。这只代表已保存凭据。用一次明确的 discover 验证其可用性。
3. 遇到前端写死绝对域名、Cookie 策略限制、WebSocket 或外部单点登录时，先停止录制，再退出联合脚本。已安装 Playwright 与 Chrome 时使用下列方式重启，独立 Chromium 窗口会代替 iframe。只识别配置源的 API。

```bash
TY_MODE=managed TY_PLAYWRIGHT=/absolute/path/to/node_modules/playwright integrations/start-local
```

配置写入 `ctx.credentials` 的 grant。实装的 credentials-local 使用用户私有文件，不保证加密或与同一用户的本机工具隔离。不要在不受信任的工作区或多人共用账号下使用。页面填充仅在主动点击后允许，页面本身必须可信。反代使用独立随机 localhost 子域，保留同源 API、同源重定向和 Cookie，限制嵌入者为本机 dsh。网页仍有登录账号的原生操作权限，录制观察流量，不会赋予 CLI 写权限。

### 第 3 分钟 · 选择通道

- 优先 EasyTier / Tailscale。两台设备加入同一受控网络，ACL 和防火墙仅允许测试机访问命令端口。停止上面的脚本，用 `TY_BIND=100.80.1.2 integrations/start-local` 重启，将示例替换为本机的虚拟网卡 IPv4。客户端使用 `TY_URL=http://100.80.1.2:18761`。仅在已加密的隧道内使用 HTTP。不要绑定所有网卡。
- 也可保持默认回环，用 `ssh -N -L 18761:127.0.0.1:18761 user@虚拟网卡地址`，客户端地址用本地回环。
- 获批后才使用临时 HTTPS 穿透。保持网关默认回环，在另一个终端运行 `cloudflared tunnel --url http://127.0.0.1:18761`。将分配的 HTTPS 根地址作为 TY_URL。国内工具如 cpolar、花生壳可按可用套餐配置 HTTPS 域名到本机 HTTP 127.0.0.1:18761，保留路径和鉴权头，关闭访问记录、请求体留存与回放。第三方终止 TLS 可能看见鉴权与业务数据。无法确认安全策略时只用虚拟网络。禁止映射 dsh Web、网页代理或凭据源。
- 首次运行用系统随机源生成 256 位密钥，位置为 `~/.ty-gateway/gateway.key`。目录 0700，文件 0600。通过获准的加密文件传输单独交给客户端，勿复制整个目录。测试后先关闭隧道，再停止网关、撤销旧密钥并重新执行 `integrations/gateway/gateway init` 生成新文件。已有文件不会被自动覆盖。

### 第 4 分钟 · 另一台电脑验证

客户端只需 Python 3 和 [verify.py](gateway/verify.py)，密钥放在同一约定位置。下面用虚拟 IP 举例。curl 从标准输入读鉴权头，禁止 `-v`、`--trace`、`-L` 或 shell 跟踪。

```bash
set +x
export TY_URL=http://100.80.1.2:18761
curl -fsS "$TY_URL/healthz"
curl -sS -o /dev/null -w '%{http_code}\n' -H 'Content-Type: application/json' \
  -d '{"command":"status"}' "$TY_URL/v1/command"  # 401
python3 - <<'PYTHON'
import os, subprocess
from pathlib import Path
key = (Path.home()/".ty-gateway/gateway.key").read_text().strip()
subprocess.run(["curl", "-fsS", "-H", "@-", "-H", "Content-Type: application/json",
                "-d", '{"command":"status"}', os.environ["TY_URL"]+"/v1/command"],
               input=("Authorization: Bearer "+key+"\n").encode(), check=True)
PYTHON
TY_QUERY='已确认的业务系统名' python3 integrations/gateway/verify.py
TY_REF='替换为上一步明确选中的run-id/item-ref' python3 integrations/gateway/verify.py
```

首次调用检查 status、run recent、discover、run show，列出候选引用。若同名，先用 item show 核实身份。第二次对指定目标执行 item show、can、collect，窗口 last_30m。未选引用时不采集。HTTP 200 仍需检查 JSON 的 status。PARTIAL 可继续使用成功证据，FAILED 不等于 EMPTY。401 先核网关密钥，503 先检查 dsh 是否启动且填写了地址，AUTH_EXPIRED 先在侧栏重新登录并触发业务 API，再发起新的采集。

### 第 5 分钟 · 录制登录后的实例页

在登录页先点「🔴 开始录制」，场景名填 `login-instances`，登录后只打开一个已确认应用的实例列表，再点「⏹ 停止录制」。已登录时可在下一次正常登录前开始。录制跳过登录交换本身、静态资源和常见心跳，保留脱敏业务请求响应对与相对页面路由。对比 `/server-api/application/instance/select` 的参数、HTTP 与业务状态，重点看 applicationId、bizSystemId、时间窗及 data.content。历史 500 仍待证实，勿自动重放失败请求。

结果在 `research/sources/captures/<timestamp>-login-instances/`。查看 routes.json、LIVE 系列文件和 capture-diff.md。单独复算用 `PYTHONPATH=src python3 -m tingyun_cli.capture_diff <录制目录>`。Diff 汇总未收录接口、结构差异、疑似写入与先前响应字段同值线索。可选字段、重复值和未知 POST 需人工复核。不会自动修改协议或白名单。非 JSON 响应仅记占位符。目录仍可能含内部业务数据，不要直接分享。

## 命令和维护

仅 POST /v1/command，Content-Type 为 application/json，Bearer 使用独立网关密钥。请求限 8 KiB，响应限 256 KiB。无任意路径、配置、文件、导出或 depth 参数。示例可用上面的 curl 替换请求体，也可交给 dsh 的 `tingyun_read` 工具。

| command | 其余 JSON 字段 |
|---|---|
| status | 无 |
| discover | 可选 query |
| run recent | 可选 limit 1–20、run_type、status、since |
| run show | run_id，可选 item_preview 1–10 |
| item show、can | from |
| collect | from、time_context |
| investigate | from、action，取当前可执行的 investigate_trace 或 inspect_call_tree |
| source | recipe、time_context，按 [Source 合同](../docs/reference/source-commands.md) 传 from、event_type、chart、ranking 或 error_name |

工具的取消信号中止客户端等待，已经开始的网关请求可能仍会完成并保留不可变 Run。网关单进程串行处理，适合小范围受控测试。dsh 通过当前用户私有 Unix socket 供应最新凭据，网关不接收远程改密。真实静默续期尚无协议依据。插件仅预留 `startHost(ctx, {silentLogin})` 回调，输入当前记录和 AbortSignal，返回完整认证值。默认在 401 后重新读取宿主，只有令牌已变化才重试。禁止将录制内容直接执行为登录模板。
