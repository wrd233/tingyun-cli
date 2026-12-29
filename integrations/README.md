# 听云 APM × dsh 一键启动与插件分发

## 方式一：通过 DSH 插件索引一键安装与升级（推荐，多台电脑最丝滑）

1. 在 DSH 的 **插件 → 实验性插件** 中开启 **自定义插件索引**。
2. 切到 **发现** 标签页 → **添加索引源**，填入 GitHub Pages 索引地址：
   `https://wrd233.github.io/tingyun-cli/index.json`
3. 点击 **「听云 APM」** 卡片 → **安装**（后续发布新版本后，卡片会自动提示「有新版本」并支持一键点击更新）。

> **发布新版只需一步**：修改 `integrations/dsh-plugin-tingyun/package.json` 中的 `version` 并推 `plugin-v<version>` 标签（或在 GitHub Actions 手动运行 `Release DSH Plugin & Market Index`），流水线会自动验证代码、发布自包含 `plugin-dist` 分支、更新 GitHub Pages 插件索引并上传离线 `.tgz` 到 GitHub Release（需在 GitHub 仓库 Settings → Pages 中启用 **GitHub Actions** 作为构建来源）。
> 也可直接命令行在线安装已发布的 `plugin-dist` 提交：`dsh plugin --profile web add git+https://github.com/wrd233/tingyun-cli.git#<commit>`。

## 方式二：离线直接安装发布包（不需要 Git 仓库）

将确认来源的 **dsh-plugin-tingyun-1.2.1.tgz** 下载到普通目录。发布包包含 Node Host、内置 Agent 调查规范提示词、双语插件元数据与图标、Python 后端、运行所需 schemas 和协议定义；无需事先 clone、pip install 本项目，也无插件 npm 运行依赖。不要从未审核的来源安装插件。

Windows PowerShell / CMD（先安装 Node、dsh 与 Python 官方运行环境，以下三步相同）：

~~~powershell
py -3 -c "import sys; assert sys.version_info >= (3,9); print(sys.executable)"
dsh plugin --profile web add --offline .\dsh-plugin-tingyun-1.2.1.tgz
dsh web
~~~

macOS / Linux：

~~~sh
python3 -c "import sys; assert sys.version_info >= (3,9); print(sys.executable)"
dsh plugin --profile web add --offline ./dsh-plugin-tingyun-1.2.1.tgz
dsh web
~~~

打开右侧栏「听云 APM」，按下文登录。更新时先用 dsh plugin --profile web remove dsh-plugin-tingyun 移除旧包，再安装新的已核验发布包。卸载不会自动删除本地凭据、运行证据或密钥。

插件支持 dsh >=0.2.1-rc.2 <0.4.0、Node >=22.15；dsh 0.3.x 需要 Node ^24.22.3 或 >=26.13.1。Python 探测依次尝试 TY_PYTHON、保存路径、Windows py -3、python3、python；也可用 TY_PYTHON 显式设置已安装解释器的绝对路径。不要将 Microsoft Store 的 Python 占位链接当作解释器。

**兼容性说明：** Node 插件与 Python 网关现已共同支持跨平台回环 TCP 凭据通道（`provider.json`）及 Windows 私有 ACL 校验，通过 `npm run plugin:pack` 打包出的自包含 `.tgz` 可直接用于 Windows / macOS / Linux。Windows 上建议安装完成后执行一次 `dsh web` 与侧栏「验证工具」做端到端确认。

## 从源码开发与离线验证（跨平台 Node 入口）

在仓库根执行，下列命令不需要 Bash：

~~~sh
npm run doctor
npm run plugin:pack
npm run plugin:install
npm start
npm run check:offline
~~~

开发者需要 npm；pytest 用于开发验证，可在独立 Python 环境提前安装。doctor 仅诊断运行版本、Python、dsh、私有目录和可选浏览器环境，不创建网关密钥。check:offline 运行 Python/协议/链接/Node 测试和打包检查；缺失的可选 Playwright 或 dsh 端到端环境明示 ENVIRONMENT_SKIPPED，真实测试失败不会掩饰为跳过。

发布包生成在 integrations/dsh-plugin-tingyun/，输出文件数、压缩大小及 SHA-256，需把相应 tgz 与校验值一同交付。pack.mjs 在临时目录仅复制白名单源码和协议资源，核验实际压缩归档的每个成员与字节，结束后清理自己的临时目录；禁止直接 npm pack 产生不含后端的残缺包。不包含凭据、env 文件、用户配置、现网抓包、运行证据和测试目录。

可以直接使用既有兼容入口：

~~~sh
integrations/start-local
integrations/dsh-plugin-tingyun/install web
integrations/check-offline
~~~

Windows 对应入口：

~~~cmd
integrations\start-local.cmd
integrations\dsh-plugin-tingyun\install.cmd web
~~~

统一的直接调用入口还支持：

~~~sh
node integrations/local.mjs start --managed
node integrations/local.mjs install web
node integrations/local.mjs pack
node integrations/local.mjs doctor
node integrations/local.mjs gateway init
node integrations/local.mjs gateway start
node integrations/local.mjs gateway check
~~~

首次从源码启动自动打包安装，后续逐文件比较插件及其后端资源，仅在变化时重装。默认 Web 监听 127.0.0.1:18762，命令网关监听 127.0.0.1:18761。终端仅显示 Web 根地址，首次认证请用 dsh 自动打开的页面。Ctrl+C 关闭本次启动的子进程。插件通过 /healthz 随机挑战核对密钥，只复用经过验证的外部网关，退出时保留它。设置 TY_AUTO_GATEWAY=0 可禁止自启。

### 私有目录与多个 dsh 共用 web profile

TY_HOME 默认取用户主目录下的 .ty-gateway；POSIX 使用 0700 目录和 0600 文件，Windows 启动前验证仅当前用户及受信系统主体能访问的 ACL，拒绝不安全的共享目录。不要把该目录设为用户根目录、系统目录或多人共享路径。runtime.json 仅保存路径设置，不保存口令或令牌。

凭据通道使用随机回环 TCP 端口和私有 provider.json 描述文件。多个 Web 实例冲突时使用 provider-<Web端口>.json。macOS/Linux 可兼容旧 Python 网关的 provider.sock；Windows 不使用 Unix socket。用 TY_PROVIDER_TRANSPORT=tcp 可要求合并后的纯 TCP 链路。描述文件含仅供本机认证的秘密，不应分享或手工编辑，不要删除活跃实例的通道。它与远程命令网关的 gateway.key 是不同的凭据。

启动器只有在凭据端点、网关身份挑战和未认证的 POST /__tingyun（401 或 403）均正常后才报告就绪；405 表示控制路由不可用。原始异常、认证地址、请求头不会写到启动日志。默认端口冲突时先退出自己的旧实例，或指定不同 TY_PORT、TY_WEB_PORT、TY_HOME 和 TINGYUN_DATA_ROOT，避免不同账号混用运行证据。

### 路径与运行数据

开发时 runtime.json 维护源码仓库和已验证 Python 路径，保留其他合法配置。后端依次选择 TY_REPO 显式目录、私有配置仍有效的 repo、源码相对目录、发布包自带 backend。移动/删除旧仓库后，不再因已失效的路径而妨碍发布包启动。直接运行 dsh 时允许在任意可信业务目录工作，不需要 cd 到本项目。

源码模式默认 Run 在仓库 .tingyun-runs/、录制在 research/sources/captures/；发布包模式默认 Run 在 TY_HOME/runs、录制在 TY_HOME/captures，不向进程当前工作目录或 node_modules 写入产物。更换账号或上游时设置独立、绝对的 TINGYUN_DATA_ROOT。不要将凭据或业务证据加入 Git。

独立命令网关及客户端验证使用上方 gateway 子命令。旧的 macOS/Linux integrations/gateway/gateway 仍可直接使用。只有该显式旧 Python 入口的 --standalone 支持外部配置 TINGYUN_BASE_URL 和 TINGYUN_AUTHORIZATION；Node 启动器有意不继承这两个字段，不通过命令行传递它们。请使用只读账号，禁用终端跟踪、浏览器网络导出及隧道请求记录。

### 配置和登录

1. 在 dsh Web 右侧栏打开新标签页，选「听云 APM」。在「设置」里输入受信的地址源（协议、主机、可选端口，不带路径和查询参数）、账号与密码，优先 HTTPS。确认目标后保存。也可使用注册的「听云 APM」授权流。
2. 在内嵌页面点「自动填账密」，检查表单后手动登录。复杂表单可手填。首次业务请求成功后状态应显示「已捕获 Token」。点「验证工具」可用 tingyun_read status 确认凭据配置。用一次明确的 discover 验证其可用性。
3. 遇到前端写死绝对域名、Cookie 策略限制、WebSocket 或外部单点登录时，先停止录制，再退出联合脚本。已安装 Playwright 与 Chrome（Windows 也可用 Edge）时使用下列方式重启，独立 Chromium 窗口会代替 iframe。只识别配置源的 API。

```bash
node integrations/local.mjs start --managed
# 未自动找到时设置 TY_PLAYWRIGHT 指向 Playwright 包绝对路径
```

配置写入 `ctx.credentials` 的 grant。实装的 credentials-local 使用用户私有文件，不保证加密或与同一用户的本机工具隔离。不要在不受信任的工作区或多人共用账号下使用。页面填充仅在主动点击后允许，页面本身必须可信。反代使用独立随机 localhost 子域，保留同源 API、同源重定向和 Cookie，限制嵌入者为本机 dsh。网页仍有登录账号的原生操作权限，录制观察流量，不会赋予 CLI 写权限。

### 选择通道

- 优先 EasyTier / Tailscale。两台设备加入同一受控网络，ACL 和防火墙仅允许测试机访问命令端口。停止上面的脚本，用 `integrations/start-local --bind 100.80.1.2` 重启，将示例替换为本机的虚拟网卡 IPv4。客户端使用 `TY_URL=http://100.80.1.2:18761`。仅在已加密的隧道内使用 HTTP。不要绑定所有网卡。
- 也可保持默认回环，用 `ssh -N -L 18761:127.0.0.1:18761 user@虚拟网卡地址`，客户端地址用本地回环。
- 获批后才使用临时 HTTPS 穿透。安装 cloudflared 后用 `integrations/start-local --tunnel cloudflared`，终端输出临时 HTTPS 域名，作为客户端 TY_URL。仅映射 127.0.0.1 的命令网关，与非回环 --bind 互斥。Ctrl+C 先停隧道。第三方终止 TLS 可能看见鉴权与业务数据。无法确认安全策略时只用虚拟网络。禁止映射 dsh Web、网页代理或凭据源。
- 首次运行用系统随机源生成 256 位密钥，位置为当前 TY_HOME 下的 gateway.key（默认用户主目录 .ty-gateway）。POSIX 目录 0700、文件 0600；Windows 使用私有 ACL。通过获准的加密文件传输单独交给客户端，勿复制整个目录。测试后先关闭隧道，再停止网关、撤销旧密钥并重新执行 `integrations/gateway/gateway init` 生成新文件。已有文件不会被自动覆盖。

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

录制时侧栏实时显示请求数，停止后显示总条数、按方法和路径去重的新接口、结构变化、疑似 WRITE 数和报告路径。源码模式结果在 research/sources/captures/<timestamp>-login-instances/；发布包模式在 TY_HOME/captures 下。查看 routes.json、LIVE 系列文件和 capture-diff.md。单独复算用 `PYTHONPATH=src python3 -m tingyun_cli.capture_diff <录制目录>`。Diff 汇总未收录接口、结构差异、疑似写入与先前响应字段同值线索。可选字段、重复值和未知 POST 需人工复核。不会自动修改协议或白名单。非 JSON 响应仅记占位符。目录仍可能含内部业务数据，不要直接分享。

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

工具的取消信号中止客户端等待，已经开始的网关请求可能仍会完成并保留不可变 Run。网关单进程串行处理，适合小范围受控测试。dsh 通过当前用户私有回环 TCP 端点（POSIX 保留兼容 Unix socket）供应最新凭据，网关不接收远程改密。真实静默续期尚无协议依据。插件仅预留 `startHost(ctx, {silentLogin})` 回调，输入当前记录和 AbortSignal，返回完整认证值。默认在 401 后重新读取宿主，只有令牌已变化才重试。禁止将录制内容直接执行为登录模板。

### Gateway v2 与 DSH 按需导航

上表是冻结的 v1。用已认证的 `status` 和请求头 `X-Ty-Features: v2` 协商，响应 `capabilities` 含 `compact_views` 时才使用下列扩展。直接请求网关须继续带该头。省略 `view` 保留原网关格式。DSH 的唯一工具 `tingyun_read` 在协商成功后为下列四条命令默认选 `compact`。指定 `view:"full"` 即取原投影。旧网关继续原调用，不重放采集。原生 CLI 参数不变。

| 命令 | 紧凑契约与展开方式 |
|---|---|
| `can` | 同一 `ref`、`kind` 下的 `AVAILABLE` / `BLOCKED` 按原顺序分组。核心动作保留整行。source 组共享 `command`、`surface`、`logical_request_budget` 和 `required_parameters`。组内 `recipes` 的字符串即 recipe，带差异的对象以同名字段覆盖组值，保留 `allowed_modes`、`mode`、阻断原因和缺失字段。执行时用顶层 ref 作 from。完整 invocation 的 capability 等于 recipe，input 为 from 及存在时的 mode，consumes_kind 等于 kind，status 取分组名。transition_id 默认是 `source_` 加 recipe 的短横线转下划线形式，显式 ID 优先。仅用 AVAILABLE，仍须通过具体变体的身份预检。 |
| `item show` | 保留事实、身份、请求窗与观测时间、可用 ID 及阻断数。去掉空血缘项及重复的 time_context。已有截断标记的大 attributes 改为展开提示，采集配置的重复分组只列非空组数。需要同时查契约时加 `with_transitions:true`，分组同 can。要完整旧格式则再加 `view:"full"`。 |
| `run show` | 预览保留 ref、状态、排序值与警告，逐项的 transition_ids 收为 available_count。相同的请求时间只列一次。用 can 查指定条目，用 full 取原目录。offset、item_preview、sort 不变。 |
| `recipes` | 一次列全，`plain` 为无 mode/chart 的名称，`mode` 和 `chart` 按 recipe 列出变体，total 是匹配的 recipe 数。compact 不接受 cursor 或 limit。DSH 传任一分页字段且省略 view 时自动使用原分页，limit 为 1–12。 |

- `recipes` 两种视图都可按 `consumes_kind`（含 `independent`）和 `query` 取交集。query 限 1–64 个 ASCII 字母、数字、下划线或短横线，忽略大小写并等价匹配两种连字符，按名称子串匹配。compact 只列与父类型相容的候选，命中 recipe 列其所有相容变体，仅命中变体则仅列匹配项。full 仍分页返回匹配 recipe 的原摘要。零匹配是成功的空目录。静态目录无法验证具体证据。
- `help` 可不带参数、指定 `target` 命令或指定 `recipe`。仅 recipe 可再选一个精确 `mode` 或 `chart`，聚焦允许值、父类型、字段和示例。省略选择器恢复全部约束。用 `{"command":"recipes","query":"remote_cpu"}` 查图，或 `{"command":"help","recipe":"collection-settings","mode":"application"}` 看该层所需的 from。
- `analysis_options` 是依据输入类型列出的本地分析名，见紧凑条目、Run 和有余量的 inline_preview。仅提示，不保证已满足样本、窗口、身份、配对和预算。预览仍限 3 条和额外 2 KiB，提示先让位于证据。用 `{"command":"help","target":"analyze"}` 查 8 个分析器及各自参数。analyze 只读已结束的 Run，无上游请求、无写入。
- full 仍受既有脱敏、事实预览、路径和 256 KiB 响应限制。查长列表用 run show 分页。需要原始细节时在有权访问的本机按 Run 的 manifest 与 evidence_ref 核对声明的证据及对应已脱敏 raw。网关不提供任意文件读取。
- v2 非法字段、选择器、视图或组合在执行前返回 HTTP 400 与 `code:"INVALID_FIELD"`、至多三条 issues，未知键统一为 `$`，不反射非法值。宿主也可能先拒绝不符合工具 schema 的输入。v1 仍使用原通用错误。
- 支持 skills 的 DSH 可按需加载 `tingyun-trace`、`tingyun-resources` 和 `tingyun-governance`。项目和用户同名 Skill 在标准 provider 中优先。只支持 register 的旧版由宿主决定优先级。缺少服务不影响工具或侧栏。

[设计取舍与离线复测](../docs/plans/2026-12-29-efficiency-and-skills-design.md)
