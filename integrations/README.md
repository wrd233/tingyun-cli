# 听云 APM × dsh 一键启动

在仓库根目录执行，无需预装插件或加载 env.example。

```bash
integrations/start-local
```

首次启动自动检查 Python 3.9+、Node、dsh，用 npm 离线打包并安装到 web profile。后续启动逐文件比较插件，有更新才重装。dsh 0.3.x 需要 Node `^24.22.3 || >=26.13.1`，插件兼容范围为 `>=0.2.1-rc.2 <0.4.0`。同一端口上的旧实例需先退出，其他端口的 Web 实例可以保留。

默认打开本机 Web（127.0.0.1:18762），命令网关监听 127.0.0.1:18761。终端仅显示 Web 根地址，首次认证请用 dsh 自动打开的页面。Ctrl+C 关闭本次启动的进程。插件通过 /healthz 随机挑战核对密钥，复用通过验证的外部网关，退出时保留它。旧版网关需先更新并重启。设置 `TY_AUTO_GATEWAY=0` 可禁止自启。

### 多个 dsh 共用 web profile

其他工作区的 dsh 也可能通过热加载启用听云插件。联合启动器自启网关时使用私有的 `provider-<Web端口>.sock`，只把端口编号传给网关子进程。直接启动保留 `provider.sock` 兼容路径。已有网关须先通过密钥挑战才能复用，复用时保留该网关原有凭据源。不同账号或环境请分别设置 TY_HOME、TY_PORT、TY_WEB_PORT 和 TINGYUN_DATA_ROOT。

只有网关挑战通过且未认证的 `POST /__tingyun` 返回 401 或 403，启动器才报告就绪。405 表示控制路由不可用。检查启动器打印的分类错误，可用 `lsof -nU | grep provider` 确认持有者。不要手动删除活跃套接字。启动器隐藏原始异常、认证地址及请求头。

### 在任意目录运行

也可以只安装或强制更新一次，随后在受信任的业务目录直接启动。直接运行时 Web 端口由 dsh 决定。

```bash
integrations/dsh-plugin-tingyun/install web
cd /tmp
dsh web
```

安装器使用 dsh plugin remove 和 add --offline 更新目标插件，保留当前 tgz 供 profile 使用。仓库及 Python 绝对路径写入私有 `~/.ty-gateway/runtime.json`（0600），其中禁止存凭据。仓库路径依次取 TY_REPO、私有配置、插件相对路径。移动仓库后重新安装。可用 TY_PROFILE、TY_PORT、TY_WEB_PORT 覆盖联合启动配置。卸载用 `dsh plugin --profile web remove dsh-plugin-tingyun`，凭据需单独管理。

独立网关可用 `integrations/gateway/gateway start`。加 `--standalone` 使用外部安全配置的 TINGYUN_BASE_URL 和 TINGYUN_AUTHORIZATION。默认 Run 在仓库的 .tingyun-runs/，更换账号或上游时为每个环境指定独立的 TINGYUN_DATA_ROOT 绝对目录。请用只读账号，关闭终端跟踪、浏览器网络导出及隧道请求记录。

### 配置和登录

1. 在 dsh Web 右侧栏打开新标签页，选「听云 APM」。在「设置」里输入受信的地址源（协议、主机、可选端口，不带路径和查询参数）、账号与密码，优先 HTTPS。确认目标后保存。也可使用注册的「听云 APM」授权流。
2. 在内嵌页面点「自动填账密」，检查表单后手动登录。复杂表单可手填。首次业务请求成功后状态应显示「已捕获 Token」。点「验证工具」可用 tingyun_read status 确认凭据配置。用一次明确的 discover 验证其可用性。
3. 遇到前端写死绝对域名、Cookie 策略限制、WebSocket 或外部单点登录时，先停止录制，再退出联合脚本。已安装 Playwright 与 Chrome 时使用下列方式重启，独立 Chromium 窗口会代替 iframe。只识别配置源的 API。

```bash
integrations/start-local --managed
# 未自动找到时设置 TY_PLAYWRIGHT 指向 Playwright 包绝对路径
```

配置写入 `ctx.credentials` 的 grant。实装的 credentials-local 使用用户私有文件，不保证加密或与同一用户的本机工具隔离。不要在不受信任的工作区或多人共用账号下使用。页面填充仅在主动点击后允许，页面本身必须可信。反代使用独立随机 localhost 子域，保留同源 API、同源重定向和 Cookie，限制嵌入者为本机 dsh。网页仍有登录账号的原生操作权限，录制观察流量，不会赋予 CLI 写权限。

### 选择通道

- 优先 EasyTier / Tailscale。两台设备加入同一受控网络，ACL 和防火墙仅允许测试机访问命令端口。停止上面的脚本，用 `integrations/start-local --bind 100.80.1.2` 重启，将示例替换为本机的虚拟网卡 IPv4。客户端使用 `TY_URL=http://100.80.1.2:18761`。仅在已加密的隧道内使用 HTTP。不要绑定所有网卡。
- 也可保持默认回环，用 `ssh -N -L 18761:127.0.0.1:18761 user@虚拟网卡地址`，客户端地址用本地回环。
- 获批后才使用临时 HTTPS 穿透。安装 cloudflared 后用 `integrations/start-local --tunnel cloudflared`，终端输出临时 HTTPS 域名，作为客户端 TY_URL。仅映射 127.0.0.1 的命令网关，与非回环 --bind 互斥。Ctrl+C 先停隧道。第三方终止 TLS 可能看见鉴权与业务数据。无法确认安全策略时只用虚拟网络。禁止映射 dsh Web、网页代理或凭据源。
- 首次运行用系统随机源生成 256 位密钥，位置为 `~/.ty-gateway/gateway.key`。目录 0700，文件 0600。通过获准的加密文件传输单独交给客户端，勿复制整个目录。测试后先关闭隧道，再停止网关、撤销旧密钥并重新执行 `integrations/gateway/gateway init` 生成新文件。已有文件不会被自动覆盖。

### 另一台电脑验证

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

同源详情弹窗在当前侧栏打开，点「← 返回」回到上一页，录制持续运行。跨源弹窗仍被拦截。

### 录制登录后的实例页

录制器按配置同源筛选 XHR/Fetch，支持 trace-api、topo-api、infra-api、agent-api、api 等新前缀。排除静态、登录认证、验证码、心跳及轮询，只保存可解析的 JSON 或表单响应对。请求头不落盘，敏感字段与已知凭据在写入前过滤。未知接口按方法和完整路径归类，疑似写操作只在 diff 标注，不扩展运行时白名单。采集回执可直接查看 artifact_summary。

在登录页先点「🔴 开始录制」，场景名填 `login-instances`，登录后只打开一个已确认应用的实例列表，再点「⏹ 停止录制」。已登录时可在下一次正常登录前开始。录制跳过登录交换本身、静态资源和常见心跳，保留脱敏业务请求响应对与相对页面路由。对比 `/server-api/application/instance/select` 的参数、HTTP 与业务状态，重点看 applicationId、bizSystemId、时间窗及 data.content。2026-12-24 此接口实测 3/3 HTTP 200，旧 graph/information 的 500 已单独归档，勿自动重放失败请求。

录制时侧栏实时显示请求数，停止后显示总条数、按方法和路径去重的新接口、结构变化、疑似 WRITE 数和报告路径。结果在 `research/sources/captures/<timestamp>-login-instances/`。查看 routes.json、LIVE 系列文件和 capture-diff.md。单独复算用 `PYTHONPATH=src python3 -m tingyun_cli.capture_diff <录制目录>`。Diff 汇总未收录接口、结构差异、疑似写入与先前响应字段同值线索。可选字段、重复值和未知 POST 需人工复核。不会自动修改协议或白名单。非 JSON 响应仅记占位符。目录仍可能含内部业务数据，不要直接分享。

## 命令和维护

仅 POST /v1/command，Content-Type 为 application/json，Bearer 使用独立网关密钥。请求限 8 KiB，响应限 256 KiB。无任意路径、配置、文件、导出或 depth 参数。示例可用上面的 curl 替换请求体，也可交给 dsh 的 `tingyun_read` 工具。

| command | 其余 JSON 字段 |
|---|---|
| status | 无 |
| discover | 可选 query |
| run recent | 可选 limit 1–20、run_type、status、since |
| run show | run_id，可选 item_preview 1–20、offset ≥ 0、sort（default、total_time_desc、excl_time_desc、response_desc、error_rate_desc） |
| item show | from，可选 with_transitions 布尔值，默认仅列可执行 ID 和阻断数 |
| can | from，完整可执行与阻断契约 |
| collect | from、time_context |
| investigate | from、action，取当前可执行的 investigate_trace 或 inspect_call_tree |
| source | recipe、time_context，按 [Source 合同](../docs/reference/source-commands.md) 传 from、event_type、chart、ranking 或 error_name。alarm-events、trace-search、external-traces 接受 page 1–20，后两者支持 page_size 1–50。其他筛选项按合同使用下划线字段名，每次一页 |

工具的取消信号中止客户端等待，已经开始的网关请求可能仍会完成并保留不可变 Run。网关单进程串行处理，适合小范围受控测试。dsh 通过当前用户私有 Unix socket 供应最新凭据，网关不接收远程改密。真实静默续期尚无协议依据。插件仅预留 `startHost(ctx, {silentLogin})` 回调，输入当前记录和 AbortSignal，返回完整认证值。默认在 401 后重新读取宿主，只有令牌已变化才重试。禁止将录制内容直接执行为登录模板。
