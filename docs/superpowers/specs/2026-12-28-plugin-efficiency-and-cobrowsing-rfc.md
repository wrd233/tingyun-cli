# 听云 DSH 插件：少一次往返，不少一份证明

> 工程 RFC，2026-12-28。审计对象：`main` / `plugin-v1.2.1`，`d1aadf39471ece332a1e370aaa56c01eb52daa9e`。本文是设计，不是版本发布说明。没有改产品、调用真实听云、读取真实凭据或录制用户界面。示例中的 `$…` 是**运行时从已授权返回值绑定的变量**，不是可以照抄的资源标识。除标注“现有”外，协议、额度、TTL、工期和目标值均为提案。

## 1. Executive Summary & 现状瓶颈量化矩阵

**先做三件事：在真正发包处保护上游，把一次采集的第一眼证据随回执送回，把“能查”与“能在网页定位”彻底分开。** 第一件防过载；第二件在两条样本链中各少 5、3 次工具往返且不减证据；第三件让用户立即看到可用的证据卡，不把未经验证的页面当成捷径。不要先拆工具，不要先造遥控浏览器。

下表路径从仓库根计；为控制表宽，下文 `P/` = `src/tingyun_cli/`，`J/` = `integrations/dsh-plugin-tingyun/`。行号均指冻结提交。**实测**指隔离本地运行；**静态**指读源码或枚举规则；**推算**不是线上或用户模型数据；**验收**尚未实现。

复核入口：[仓库安全契约](../../safety.md) · [网关入口与输出](../../../src/tingyun_cli/gateway.py#L246-L304) · [每次尝试与时钟](../../../src/tingyun_cli/http.py#L95-L128) · [工具参数与转发](../../../integrations/dsh-plugin-tingyun/index.js#L70-L156) · [控制通道与轮询](../../../integrations/dsh-plugin-tingyun/client.js#L146-L210) · [告警曲线夹具](../../../tests/fixtures/capture_2026_07_15/alarm_metric_chart.json#L4-L10)。

|瓶颈|冻结代码 / 证据|量与口径|决定|
|---|---|---|---|
|命令锁隔开并发，却没隔开先后两次发包|`P/http.py:95–128,195–202`；`P/acquire.py:98–105,125–150,189–217`；`P/gateway.py:271–291,307–328`|实测：3 个独立 discover 的假钟起点 `0,0,0` 秒；同一 collect 三次为 `0,2,4`。不是生产 QPS。16 是连接槽，不是每分钟 16 次。|限整个网关去同一上游，不以工具名分桶。|
|本地导航也连凭据提供方|`P/gateway.py:100–114,143–197,200–236,293–304,356–365`；`J/index.js:288–329,421–426`|Linux：5 命令各 12 次，60 次 Provider 建连、60 次描述符读取、60 次目录+120 次文件安全校验；0 次听云请求。单次桥接 factory P50 4.507 / P95 23.100 ms。|先有授权分区和等强脱敏，再谈 0 Provider IPC。|
|静态页面反复问“在线吗”；Windows 冷启动另有成本|`J/client.js:146–173,203–210,652–662`；`J/index.js:522–545`；`J/runtime.js:152–175`；`J/platform.js:86–155,159–193`|30 次可见虚拟 tick = 30 控制调用、30 次凭据记录读取、30 健康挑战；后台文档均 0。特定 Windows 冷启路径静态 6 次 PowerShell 核验，**不是每次心跳 6 次**。|显示缓存与发 bearer 前的新挑战分开；ACL 分安全阶段批核。|
|回执无可选择的 ref|`P/run_results.py:204–220`；`P/local_navigation.py:99–106,151–204`|慢链 16→11 次工具调用，32,411→23,359 B；告警 11→8，13,949→10,485 B。新侧是本地推演，不是已部署延时。|选入式预览、手动展开保底；不省去真实采集。|
|单工具参数不是 25 项，修正输入缺依据|`J/index.js:70–138`；`P/gateway.py:25–87,271–291`；`P/investigation_sources.py:36–72`|29 个属性（1+28），9 个命令，61 个 source recipe；9×28 的 252 种单字段搭配中 219 个首层即不合法；6 个不同无效输入在网关得到同一 400。不是 86.9% 模型出错率。|先做字段诊断与零上游 help；再用真实对照决定要不要分工具。|
|可调查不等于可导航；点击可能改变告警|`P/candidates.py:184–203`；`P/normalize_trace.py:113–136,170–181`；`research/protocol/endpoint-contracts.yaml:898–901`；告警副作用见 `research/protocol/tingyun-capability-protocol.md:58–62`|2 个可渲染的路由族。实测 6 个候选仅 2 个有概览导航；另有 Trace 缺身份的函数级反例。已观察到告警详情之后的「标记已读」写请求；未对服务端标志做前后回读。|先证据卡、后用户同意的原地注记；跨页默认关闭。|

**复核方法与边界。** 网关试验用临时私有数据根、真实 Handler/RunStore、本机 TCP 假 Provider、禁用对外传输。依次跑 `status/run recent/run show/item show/can`；ref 来自合成 Run。对照只用等价内存配置替代桥接 factory：60 个公开 JSON 全等、32 个证据文件指纹不变。独立计时按 factory 调用前后取单次时差再算分位数（Python 3.12.16）；独立复跑另取 60 次，计数和字节相等性一致、factory P50/P95 为 1.470/7.312 ms；这些时延会随机器负载变。包含解析与磁盘的总耗时不能通过两组 P95 相减归因给 IPC。Node 24.24.0 以真实 client 定时逻辑与 Host、虚拟可见性和合成健康 peer 测 30 tick；排除启动，主动 verify 是 2 次健康+1 命令。Windows 是源码计数，不给毫秒结论。没有生产吞吐、账户命中率、模型账单、物理 Windows/Electron 或前端跨部署结果。第 3 节给两条链的选择条件与字节算法，第 6 节给可从干净检出复跑的基线与未来放行门。

## 2. 架构一：网关限流、IPC 减负与短 TTL 复用设计

### 2.1 从命令互斥到按实际发送记账

现有 `HttpExecutor.last_start` 属于单个 executor；`_pace` 用墙钟、在写 raw 和 transport 前更新；同 Run 的 retry/replay 再经过它。Source 每次重建 executor（`P/source_execution.py:43–92`）。同根 `live.lock` 保证不并行，不持久化上笔开始时间（`P/storage.py:35–63`）；`P/budgeting.py:7–60` 有 2s/5s 与 ledger 模型，明确不执行限流/请求；不能引用为已上线缓存。`AGENT.md:63–69` 与 `docs/safety.md:30–68` 界定锁、三笔 collect、冻结请求与重试。

**提案：一个网关进程、一个可信 canonical origin、一把 attempt 准入锁。** 现行 2s 默认来自 `P/config.py:13–29`，新计时不改变证据窗口的业务墙钟。上层 profile/grant 可额外收紧，不分摊出更大总额。直接 CLI、多网关、普通人类浏览器不在这个“全局”里；要跨进程共用，先接同一 broker，不承诺凭本机一个字典做到。登录动作若需上游请求，另设最多一次的认证预算，单列，不冒充业务证据。

```text
OriginBucket = {last_upstream_at_ns?, last_heavy_at_ns?, starts:deque,
               heavy_starts:deque, reserved_by_command, in_flight:0|1, lock}
class = registry[(validated endpoint_id, variant)]    // 不由 Agent 自报
Light: origin总24次/滚动60s，任意相邻起点≥2s
Heavy: 同时计入总额；另限6次/60s，重型相邻起点≥5s
可发时刻 = max(now, last_any+2s, 若重型则last_heavy+5s, 满窗的最早释放时刻)
```

以 monotonic 计时，窗口 `(now−60s,now]`；满两种窗取较晚的释放。只给已登记读 endpoint 分级：业务系统树可轻，拓扑/候选排行/调用树按重，同路径不同 variant 单列（`P/core_requests.py:7–39,42–93,119–138`）；未分级的合法读按重，未知/写仍拒绝。人审这些初始预算，不以其冒充供应商配额；总/重型窗口都空且无预留、无在飞的桶才可回收；达到桶数上限时拒新，不驱逐活跃窗口，新进程无可靠计数时保守等一窗，不用重启清额度。

1. **前门**：认证、语法、exact ref/当前 transition、时间、上游授权和既有 preflight 先于 live.lock；可复用命中是本地读取。其余按 logical steps 短预留（collect=3，source=1），不囤所有潜在重试。按总额和重型额分别扣除尚未兑现的预留；发出一笔就原子地将该笔从预留移到 starts，不双计、不透支。无入场余量不建 Run/Raw；协商扩展返回 429 + `Retry-After`，例 `{"error":"rate limited","reason_code":"RATE_LIMITED","scope":"upstream","retry_after_ms":6000,"actual_request_count":0}`。这是**准入层**结果，与旧 CLI 的 BLOCKED Run 不混。旧客户端即使不懂详情也不能绕开保护，保留有限错误；不得自动续打。停等预算建议≤5s，不在全局命令锁内睡到窗口结束。
2. **传输门**：`QUEUED → RESERVED → RAW_READY → SENT → SETTLED`；依现有“先验只读→写脱敏 raw→send”顺序，把正式 transport 的发送许可放在参数准备完成、即将调用 `opener.open` 的边界（`P/http.py:44–69`），假 transport 的 send 用等价挂点。此处计的是客户端尝试开始，不是服务端确实收包；一次最多一个在飞。写 raw 失败不记发送；失败发送也计 quota。取消/失败释放**未用**预留，真实尝试不可退。过额度的重试不发包；若已有部分结果，回原 Run 的真实 attempts、成功 sibling、未发步骤及原因，不能伪报 0。不得因过流制造虚假 raw/新重试；若 raw 已写后进程中断按原 stale recovery 处理，不把它标为已收到响应。明确既有落盘尝试计数与 transport 实际开始是两个观测点。
3. **不耽误读证据**：初版保留命令串行，先兑现 rate 与上限；后续只让已提交的本地只读请求分流，读取完整索引快照、不读 `.inflight`/不触发恢复。锁要保护真正的发送/配额和不可变提交，不能靠删锁提速。预留及队列双重有界，身份切换与 `fresh` 都不重置总额度。

### 2.2 本地读取、会话短租、上游认证失效

今天 bridge 对五个本地命令也在 dispatch **之前**读 `provider.json` 或带端口的描述符，核 owner、文件打开前后身份后，用一条凭据连接取 current（`P/gateway.py:143–197,200–236,293–304`）。`allow_unconfigured` 不等于绕过校验；冻结版有一处**不能把“未配置”当实情的歧义**：缺 TCP 描述符转旧 socket 后，local 路径把读时的 `OSError/ValueError/RecursionError` 也折成空配置，不只限于 socket 不存在；正常 TCP 连不上会失败，但 Host 若在读凭据时异常，现行协议可返回与真正空会话相同的 `{}`（`J/index.js:317–330`）。本地内存对照能复现这个区别，无须读取任何凭据。新版须区分「明确空」与「不可核实」，不能让异常生成可信空状态；旧方不能提供区别时，不启用新快路。standalone 和直接 CLI 不走该桥（`P/gateway.py:356–365`；`P/cli.py:223–230,246–274,304–307`）。**零 IPC 是零 Credential Provider IPC**，不是零 DSH→网关请求，不是零本地读盘，更不取消敏感调用之前的 fresh peer proof。另须分开**读取状态与触发恢复**：旧 `status` 会枚举本根 `.inflight` 并给出 stale 计数/Run ID（`P/local_navigation.py:207–231`），只是不会调用启动恢复。新分区读者不遍历共用根；同口径计数取自有权的宿主状态快照，无法证明时退原隔离入口或标未知，不把“合成空闲数据字节相同”外推到其他主体或进行中的 Run。

|提议对象，仅进程内|可信生产者 / 使用者|失效及失败表现|
|---|---|---|
|`Scope = {providerInstance,profile,grantPartition,canonicalOrigin,storePartition,epoch,tlsPolicy}`|宿主验证登录主体/工作区后签发不透明绑定，控制面不得信 Agent 上报。分区须能证明**该 Run 的所属**；公共 bearer 和合法 ref 都不是租户授权。|换人、换源、TLS 变化、注销、重启、撤权、通道丢失均使旧代失效。无绑定的历史 Run 不给新能力；legacy 原授权入口不扩权。|
|`LocalReadContext = {scope, finalizedReader, readonlyStatus, redactionContext}`|控制通道发布非秘密显示快照；现有等强的精确值去敏在**独立的私有内存层**，先筛输入再筛输出；凭据不入快照、模型、日志、Run 或复用索引。|匹配当前及必要历史私密值；无法证明等强性/所有权则退经验证的旧 Provider 路径或不可用，不无条件跳过 config。v1 能证明时保持 CONFIGURED/NOT_CONFIGURED；桥状态未知仅 503/旧路径，v2 可表 UNVERIFIED+as_of。|
|`LiveLease = {scope, generation, expiresMonotonic, privateConfigHandle}`|仅 host/grant 已认证且撤销通知可证，才试行 3–5 秒 RAM 私密租约。现有 framing 要求每条连接独立+EOF，不建议把旧 socket 长持。|换代即 purge；不能靠路径、mtime 或 TTL 论证未撤权。拿不到代际授权则禁跨命令私密复用，不承诺语言运行时物理抹除。|

`P/privacy.py:7–29` 与 `P/gateway.py:293–304` 不只按键去敏，还去掉普通字符串里的已知私密值；删掉 Provider 后若不补强，这层会消失。`J/index.js:428–465` 同源换账号未必清 token，`saveToken` 现只核 base；先做主体+epoch+TLS 的 compare-and-swap，再许租约。迟到登录/工具回包不能复活旧 scope；控制代次不经 Agent 投影传递。

认证状态机：`UNKNOWN → CONFIGURED_UNVERIFIED → LAST_VERIFIED` 仅限当前主体**实际成功上游读**；同代上游 401/业务 AUTH_EXPIRED → 立即失效租约/缓存、更新侧栏。Run 首次恢复**调用前**设尝试位，限定原 scope、原冻结窗口/参数、同主体确有新凭据才重放一次；每次线上尝试各记 raw 与额度。失败停住，显示需登录，不把缓存成功当认证成功，同代并发合并通知/恢复。换主体不能跨代重放。现实现 `P/http.py:154–181,219–228` 是恢复**成功后**才设位，需补同 Run 后续 sibling 的失败负例。网关自身 bearer 401、control 403、离线均不是上游过期；verify 只证明“凭据已配置”（`J/index.js:522–545`）。取消 Agent 自动登录/填表；认证恢复只遵守已有明确授权路径。

### 2.3 短 TTL 的是指针，不是事实

`P/storage.py:65–77,98–128` 最终提交 manifest/coverage 并追加索引，拒绝覆盖；`P/run_results.py:176–179` 说明 EMPTY/SKIPPED 也可能汇总为 SUCCESS。不能只看顶层，不能伪造新 Run/重写 observed_time。RFC 选择**显式 opt-in**：v1、v2 未传与 `fresh:true` 都保持新采，仍受限流；只有 `fresh:false` 允许复用。

- `key=(scope+epoch+TLS/策略版本,运行/recipe/transition版本,命令,声明Run+item与真实解析身份,验证的endpoint+variant集合,规范化query/过滤/页/排序/选项,请求窗口种类+冻结精确起止/时区)`。同 wire 不同 query 可能选出不同事实（`P/core_artifacts.py:41–65`）；相对窗在 `P/time_context.py:14–64` 冻结，不能按“同一分钟”合并。若要重复同窗，须显式、受权地**复用原冻结窗**（提案 `as_of_run`）；原始来源/实体 observed 缺省仍缺省。
- `LRU[128]: key → {immutableRunRef, committedAtMonotonic, expiresAt, evidenceFingerprint}`。轻 15s、重最多 30s（建议）；只对登记命令、逐 artifact 均成功、非空、输入输出完整且分区可信者填入。PARTIAL/EMPTY/SKIPPED/FAILED/BLOCKED/INTERRUPTED 一概不存。每次命中重验当前授权、epoch、声明与指纹；不把历史 transition 权限缓存到现在。只进内存，不存 raw、正文、token、路径。
- 同 key 在验证授权后单飞；只在正常 finalize 完成后可发布。leader 取消/失败不悄悄接力发包；waiter 局部取消不抹别人的 Run。`fresh:true` 跳过命中与 in-flight 合并，不跳限额；旧代事务完成不得写回已换代缓存。命中仅原回执的受限读视图，额外字段形如 `{"run_id":"$original.run_id","reused":true,"new_run_created":false,"actual_request_count":0,"original_live_request_count":1,"cache_age_ms":700,"requested_window_source":"original_run"}`；这不是说原 Run 花了零个请求。三次原本各发一笔、输入与授权完全一致的单请求采集，在显式同窗复用下从 3 笔降为 1 笔是理想条件推算；不代表 collect 的三种不同请求能合并，非实测命中率。

### 2.4 Windows 与显示心跳：别把认证挑战缓存掉

Node 的 `securePath` 对合格既有路径通常每次启一个 PowerShell（`J/platform.js:53–69,86–155,159–193,234–251`）。典型非 bundled 冷启，目录、配置与 key 合规、Provider 描述符初次不存在：读配置 2 次（`J/runtime.js:65–108`），准备 provider 2 次（`J/index.js:348–372`），取 gateway key 2 次（`J/runtime.js:136–149,172–175`），合计 **6 次静态推算**；修复、fallback、外部 launcher 另计。Python 热路是 ctypes 验 Win32 DACL，SID 通常缓存，**不是每验证一个路径就起 PowerShell**（`P/platform_compat.py:94–115,118–188`）。同一安全操作阶段用固定 argv 批核，逐对象验证 owner/SID、完整控制、继承、链接/reparse、类型、打开前后身份；写入/rename 即分新阶段。不能以一次成功/mtime/路径白名单替代。Constrained PowerShell 保留等强 fallback，不证明则停。macOS/Linux 仍核权限与身份；原生 Windows 进程数及 P50/P95/RSS 待测。

`J/client.js:203–210` 的 hidden 是 document，不是未激活侧栏 tab；silent 失败保旧状态且计时器不会等待前次结束。Host `J/index.js:501–505,522–545` 读凭据记录，再 `gateway.online()`，每次 nonce 是新挑战（`J/runtime.js:152–175`）。提案：仅 UI 的事件/显示快照，如 `{"seq":8,"generation":2,"state":"LAST_ONLINE","observedAt":"$host.as_of","expiresAt":"$host.expires"}`，只给已授权**本会话活跃可见**订阅；首次、重新可见、配置/录制/进程退出时刷新，单飞；失效显示“上次在线／现在未知”。无可验证的事件投递就经原安全 carrier 带 `since_seq` 条件轮询。稳定可见目标每分钟 30→≤4，录制必要时 2s，文档隐藏/未激活 0，人工 verify 独算；初次与手动不计入。**显示缓存只画徽标。每次敏感 POST 仍需 fresh challenge、正确 peer、禁止重定向。**


## 3. 架构二：Agent 提效，少问一次但不替它选结论

### 3.1 两条真实执行路径，哪些往返可以合

以下名字按现有命令；`R` 是 acquire 回执，`S` 是紧随的 `run show`。只合并粗体 R/S，完整保留 can 与终点 item show。所有下游 ref **来自上一步输出**。每一行是**顺序工具调用**，不是“一步=一个模型请求=一次上游 HTTP”；独立的终点读取可并发。

|路径|逐步所见（左至右）|没有被省掉的证据|
|---|---|---|
|慢事务|① status；**② discover R / ③ S 业务系统**；④ can；**⑤ collect R / ⑥ S 候选**；⑦ can；**⑧ investigate_trace R / ⑨ S Trace**；⑩ can；**⑪ inspect_call_tree R / ⑫ S 按独占耗时找节点**；⑬ can；**⑭ source:trace-stack R / ⑮ S 栈条目**；⑯ item show 读栈与血缘。|5 对合并，16→11（−31.25%）。选的是具有数值的 900 ms **独占**节点，不是“根因”；7 笔合成上游逻辑请求仍是 1+3+1+1+1。真实执行出处 `tests/test_final_runtime_integrity.py:279–346,354–409`；`tests/test_transition_advanced_e2e.py:209–247`；`P/core_artifacts.py:294–310,366–377`。|
|告警|① status；**② source:alarm-events R / ③ S 事件**；④ can；**⑤ source:alarm-detail R / ⑥ S 详情**；⑦ can；**⑧ source:alarm-metric-series R / ⑨ S 两点**；⑩⑪ 分别 item show 读观测 42 和阈值 30。|3 对合并，11→8（−27.27%）。3 笔合成上游调用不变；没有访问会改变告警状态的页面，不从两个点判断已恢复，不翻下一页。出处 `tests/test_transition_advanced_e2e.py:89–127,164–206`；详情与时间 `P/normalize_alarm.py:66–96,170–196`，两条曲线的值见 `tests/fixtures/capture_2026_07_15/alarm_metric_chart.json:4–10`。|

**测量配方。** 同一份临时 RunStore、Python 3.13.5；拒绝 socket 外连，调用实际 `gateway.command_args → Handler.execute_command → cli.dispatch → public_result/scrub/sanitize_projection`；采集 transport/clock 用内存队列/假钟（`1783430000.0` 秒）。慢链让合成候选具备完整 WEB 类型，基于仓内 `tests/fixtures/capture_2026_07_15/trace_call_tree.json` 在 nodeMap 设根 total/excl=1200/100、子=900/900 ms，终点用 `trace_stack.json` 同目录夹具。告警复用同目录 `alarm_detail.json`、`alarm_metric_chart.json`，事件起止位于假钟前 9/4 秒，实际/阈值点在前 6 秒，确保按真实可执行边相接。把每步 (参数,公开结果) 各自按 `json.dumps(x,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode('utf-8')` 累加；**不是** HTTP 包长。新侧对同一 R/S 替换成带 `inline_preview:"top"` 的请求和同一回执+预览，只取整个 Run 最多三条已声明 ref、kind、短标签、artifact（独占排序附数值及单位），全链验证原选中 ref 仍在，保持 can/细读。这是使用合成 display 的离线反事实，而非生产开关。参照法复制旧头部的 display（`P/projection.py:47–64`），并非任意真实标签都获准展示；正式实现还须逐字段白名单和序列化后总额检查。第 6 节附完整字节复算。

慢链原结果字节逐项：`304,194,1624,5241,418,2482,8781,195,1907,1160,199,2889,1233,196,1643,2772`；告警：`304,197,1277,588,197,1611,3863,204,1488,1686,1688`。含参数的两链总字节分别 **−27.93%、−24.83%**。若近似用 4B/token，只能估为 8.1k→5.8k / 3.49k→2.62k 的**工具载荷**；没有 tokenizer/真实 DSH 会话/模型命中率或账单，不能换算整场对话节省。目标不在前三、缺排序事实、已有 ref 或确需检视其余 artifact 时，收益减少直至为零；不为了数字跳过这些读取。若以后优化 can，只在协商后按真实已知 transition_id 筛当前合同，或显示数目/阻断；不把 can 解释为推荐。

### 3.2 协商一次，旧调用一字不增

保留 `tingyun_read`。新 Host 在**已认证的正常 status** 上尝试版本协商标头（提案 `X-Ty-Features: v2`，不用在每次命令体塞开关）；老网关不返回能力就继续 v1。新网关只向已获权支持者返回登记的 capabilities。上游不支持/超时/读结果失败都不为了判断兼容性重复 acquire。工具注册按可信宿主能力且按 profile，不把未提供的 enum 提前宣告；当会话主体/endpoint 变更重协商。**常规旧成功与旧错误维持原形状/状态码**；新增的真正超额拒绝是行为变化（见 P0.1），不能冒充完全无变化，现有 request ≤8192 B、reply ≤262144 B 仍守（`P/gateway.py:246–259,271–304`）。`J/index.js:119–156` 目前削去部分 schema 限制、execute 另校验，直接 `res.json()`；新客户端显式区分 error/reason、transport、auth 与受限投影。

**添加项示例**（不是整个旧回执的替代品）：

```json
{"command":"investigate","from":"$trace.ref","action":"inspect_call_tree","inline_preview":"top","sort":"excl_time_desc"}
```
```json
{"inline_preview":{"state":"OK","sort":"excl_time_desc","items":[{"artifact":"call_tree","ref":"$node.ref","kind":"trace_tree_node","display":{"name":"调用节点"},"sort_value":900,"unit":"ms"}],"omitted_count":0,"next":{"command":"run show","run_id":"$receipt.run_id"}}}
```

已有 `P/item_catalog.py:29–56,143–174,177–201,204–262` 定义排序、声明、冲突与当前投影。默认 sort 叫**证据顺序**，不叫“最慢”；排序字段缺失不给确定名次。`top` 仅在 bounded reader 能验证**当前合格候选全集**时宣称排序；按预算先在各 artifact 实得范围再展示，不混不同单位/类别争“总榜”。不把完整 item_header/原始身份、SQL、堆栈、自由文字带进回执。`single` 是明确选择的自动展开：**整个 Run 全部已声明且可验证的合格条目中只有一项**（不能先按条目挑成单例）且身份、授权、预算齐才附固定白名单 facts；多条、无项、未验、超限分别 `MULTIPLE/NO_ITEMS/NOT_VERIFIED/BUDGET`，保留手动 show/can。不自动调一个 live 命令，不翻页，不按标题选第一条。

每 Run 总计≤3 条、额外字段连 key/转义/标点≤2048 B；保留旧 artifact_summary 的 FAILED/EMPTY/PARTIAL 与 omitted_count。**投影先筛私密，再测实际 wire**：gateway 用 `json.dumps(...,allow_nan=False).encode()` 的默认 ASCII 转义与分隔符；如旧体本身合规，超限先去附加 facts，再去预览，最终仍回原回执，不重采。旧体本身超限保留 413。DSH 又经 `JSON.stringify` 生成 text node；为**新增** tool-view 及其对 model 的文本另设总 ≤262144 B 展示门、局部 ≤2048 B 差量，超额用原来冗余最少的文字/回执或已授权的本地 ref；不因新增展示而破坏既有 v1。读取同样须有预算（建议声明数据总≤4 MiB、最多16 artifact；小于预算不代表可放宽输出）。读不全时不能先全盘排序再“只回 3 条”，也不能谎称全集最重。

### 3.3 一个入口还是三个？先在最容易出错的地方给答案

`J/index.js:70–118` 的 schema 是所有命令的并集；`P/gateway.py:25–87` 各自允许的可选数为 status 0 / discover 1 / run recent 4 / run show 4 / item show 2 / can 1 / collect 2 / investigate 2 / source 17。真正可选项又受 recipe 限制（`P/transitions.py:603–615`；`P/investigation_sources.py:36–72`；`docs/reference/source-commands.md:3–21,72–75`）。向真实 Handler 喂 collect 缺 from、status 夹 limit、page=21、trace-search 的 sort_field 型值不符、不支持 action、limit 类型错，六者都是 `{"error":"invalid request"}`。JS 已挡其中一些，不应把六次都算成生产网络往返。已通过语法但 ref 不存在属另一个 LOCAL_ERROR 层（`P/cli.py:246–273`）。

静态文档 `docs/reference/transitions.md:3–7` 也把 AVAILABLE 定义成“能执行”而非建议。

**P0 决策：一工具、字段级诊断、零听云 HTTP 的静态目录。** `recipes` 分页≤12 项、固定有界游标；`help` 按已登记 recipe 给类型、允许值、输入 ref kind、一个变量例子、是否访问上游/预算，**不公布对象存在性，不对具体 ref 判 AVAILABLE**。两端由相同 registry 合约生成/校验。未知字段仅标记 `field:"$"`，不回名字、不回值、路径、栈、argv；最多 3 个问题。未认证/畸形 body/超长仍返回旧通用错误。示例：

```json
{"command":"help","recipe":"trace-search"}
```
```json
{"recipe":"trace-search","uses_upstream":true,"this_help_upstream_count":0,"allowed":{"sort_field":["timestamp"]},"requires_current_transition":true}
```
```json
{"error":"invalid request","code":"INVALID_FIELD","issues":[{"field":"sort_field","reason":"NOT_ALLOWED_FOR_RECIPE","allowed":["timestamp"]}],"help":{"command":"help","recipe":"trace-search"}}
```

拆 acquire/navigate/analyze 可缩小字段面，但会重复 schema、增加选错工具机会，61 个 recipe 仍在。P2 只作实验：至少 60 个固定任务（20 正常/20 单字段错误/20 语义阻断），同模型、温度、上下文和上游 fixture 做配对/交错；报首调正确率、一次修复率、总对话 token、误发的上游调用、样本分母与区间。仅当两种正确率不退、成本有可复测收益、误采仍零才选择新版表面；不默认把老巨工具+3 个新工具一起塞给模型。无实测，不宣称已经提高准确率。

### 3.4 四种确定性分析：零 HTTP 不等于零写

新入口 `command:"analyze"` 只接受下表闭合字段，token/profile/路径/输出目录/generic JSON 不可传。只吃当前授权分区中的 finalized、声明的 typed refs；每个 Run 的证据同样校验。预算提案：≤8 Runs、16 artifacts、解码总量4 MiB、树≤2048节点深≤32、结果≤32行/16 KiB；超过即 `INPUT_BUDGET`，不能在样本残缺时照样断言完整。读固定声明文件，防越根/链接替换，必要完整性核验在预算内，**不返回路径或 raw，不扫描全机**。0 写包括 0 新 Run、索引、临时文件、rename/mkdir/unlink、启动恢复；0 听云请求单独计。输出加 `actual_request_count:0`，负对照同样核文件无变化。

|分析 & 拟议请求 JSON|可兑现的结果|必须堵住的误判|
|---|---|---|
|`{"command":"analyze","analysis":"compare_windows","before":"$before.ref","incident":"$incident.ref"}`|`scope_verified,window_pair,source_refs,metrics[{metric,unit,before,incident,delta,completeness}]`；以证据明确的单位/聚合相减。|`P/compare.py:6–25,28–55,68–75` 现会把**不同实例**的 80/120 ms 也算 FULL、+40；输入同实体、同指标/单位/聚合才比。时间对比允许不同窗，不等长总数不比较，率需要同口径。跨实例需相同业务上下文/重叠窗和各自独立身份。0 基线无倍率；百分数之差用百分点。按名字/子序对两棵树不是身份，先不开放通用 tree diff。|
|`{"command":"analyze","analysis":"assess_trace","candidate":"$candidate.ref","trace":"$trace.ref"}`|`sample_assessment,reasons,trace_duration,unit,candidate_p95,duration_position,source_refs`；只用 `ABNORMAL_ALIGNED/NORMAL_CONTRAST/UNKNOWN`。|`P/trace_sample_assessment.py:8–42,45–73,92–103` 当前 `or` 链让单独的 duration=0 变缺失。按存在性取值、finite/单位检查；同 action、样本、窗口与 declaring lineage；可选 alarm 是受权 ref 而非任意字符串。缺证据 UNKNOWN，非 RCA，不据一个 Trace 外推全部。|
|`{"command":"analyze","analysis":"model_summary","runs":["$runA","$runB"],"as_of":"$explicit_utc"}`|`coverage,entity_count,edge_count,conflict_count,unmodeled,as_of`；按显式窗口/输入编译，必要时对两组有权结果做同口径 diff。|`P/system_model.py:46–108,111–155,173–239` 中 compile 会建目录、写 snapshot 和 validation；现在**不开放**路径接口。抽纯构造和内存校验、同输入/时刻 byte-stable；未知/缺失是 `NOT_OBSERVED_IN_AFTER_INPUTS`，非“已消失”。老 DSH 不支持数组则用受控输入集绑定，否则延后。|
|`{"command":"analyze","analysis":"evidence_readiness","scope_ref":"$user_bound_incident_set"}`|`accepted_count,rejected_count,coverage,gap_codes,readiness_level`，只答“哪些证据够、还缺什么”。|`P/evidence_composition.py:48–90,145–186,211–242,281–331,613–618,632–638` 要求 Incident/Window/Candidate/Trace/tree lineage，但会建临时目录、写入、替换，甚至移除既有空输出目录。先分离内存计算；绑定须可由当前受权主体明确建立，不能任意一个 Run 自动串全案。任一条件缺失继续 CLI-only。|

**v2 公共结果约定（提案）。** 所有成功均有受权来源、证据覆盖与 `actual_request_count:0`，有限枚举不是叙事结论。下例是合成返回样式，不是新采数据；`null` 不是 0。外层字段类型固定（refs 为受限字符串数组、数值必须有限、覆盖计数为非负整数）；公共失败只保守披露 `REF_UNAVAILABLE / INCOMPARABLE / INPUT_BUDGET` 等短码，不区分“别人的 ref 真的存在”与“根本不存在”。

```json
{"analysis":"compare_windows","status":"SUCCESS","source_refs":["$before.ref","$incident.ref"],"window_pair":["$before.window","$incident.window"],"scope_verified":true,"metrics":[{"metric":"latency","unit":"ms","before":80,"incident":120,"delta":40,"completeness":"FULL"}],"actual_request_count":0}
```
```json
{"analysis":"assess_trace","status":"SUCCESS","source_refs":["$candidate.ref","$trace.ref"],"sample_assessment":"UNKNOWN","reasons":["insufficient_or_nonaligning_evidence"],"trace_duration":0,"unit":"ms","candidate_p95":null,"duration_position":"UNAVAILABLE","actual_request_count":0}
```
```json
{"analysis":"model_summary","status":"SUCCESS","source_refs":["$runA","$runB"],"as_of":"$explicit_utc","entity_count":2,"edge_count":1,"conflict_count":0,"coverage":{"input_runs":2},"unmodeled":[],"actual_request_count":0}
```
```json
{"analysis":"evidence_readiness","status":"PARTIAL","source_refs":["$bound_set.ref"],"accepted_count":1,"rejected_count":0,"coverage":{"window_count":1},"gap_codes":["TRACE_NOT_ESTABLISHED"],"readiness_level":"INSUFFICIENT","actual_request_count":0}
```

### 3.5 一行只说四件事，AUTH_EXPIRED 从事实来

现在 `J/prompt.js:1–34` 是固定 section；`P/local_navigation.py:207–231` 的 auth 仅表示已配置。官方 DSH 固定快照提供[动态 context 接口](https://github.com/deepseek-ai/deepseek-harness/blob/81aef2ec2d2f0a9e3d1baf1aafba2176d34dfcbf/packages/core/system-prompt/src/index.ts#L515-L529)与[动态上下文与缓存语义](https://github.com/deepseek-ai/deepseek-harness/blob/81aef2ec2d2f0a9e3d1baf1aafba2176d34dfcbf/packages/core/system-prompt/README.md#L138-L156)，不代表每个已装版本都有，更不是某个模型 KV 命中率的实测。特性探测 `ctx.systemPrompt.context`，固定 section 保持逐字/顺序不变，动态信息留在 user-role snapshot；卸载注销。宿主可能在一次用户回合多次组装模型步骤；每次最多一行/256 UTF‑8 B、纯内存读取，无探活、无调凭据、无全库 recent：

> 听云｜网关：最近在线｜登录：已过期，请在侧栏重新登录｜目标：当前目标 A｜最近：SOURCE 部分成功，2 项

目标默认为当前授权会话的别名；只有用户明确允许时才展示经确认的规范 origin（无 userinfo/path/query），不能把 defaultBase 说成当前；离开旧作用域清空最近 Run/目标，不把自由名、URL、错误文本或页面内容注入 prompt。来自当前 scope 的真实上游 AUTH_EXPIRED 主动一次提醒，同 scope 重复去重；迟到旧代忽略；仅重填凭据变“已配置，未校验”。不可用则省略该功能；不新增静默调查，动态行本身仍占 token。


## 4. 架构三：插件内部交互与 Co-Browsing 视觉导览

### 4.1 哪些“页”真的存在

|对象|此版能证明什么|用户能看到的入口|
|---|---|---|
|Web 事务概览|`P/candidates.py:116–139,162–172,184–203`：仅 WEB_TRANSACTION 且原 requestType 恰 WEB 或 TX、三项归属 ID 全时渲染 `web_server_action_overview`；不是任意应用或实例首页。`research/protocol/tingyun-capability-protocol.md:113–121` 和 `research/protocol/endpoint-contracts.yaml:694–699,898–901` 只支持曾在新页看到并值匹配，非跨会话稳定。|可看本地证据；已有正确页且所有绑定成立才出现“在当前页标出”。|
|特定 Trace 详情|`P/trace_url.py:7–36`、`P/normalize_trace.py:113–136,152–181`：trace_locate 使用采集到的详情模板和 log tab；业务 trace 的请求地址 **不是** APM 页面。构造器有固定旧 host，调用处没有把当前部署作为证明传进去。|不把旧 href 换域拼一个“看起来对”的新网址；当前缺 deployment/identity proof 就回证据。|
|应用、实例、告警、树节点、图表|`P/transitions.py:216–225,319–326,361–457` 给业务读取，不给浏览器路由。`P/projection.py:111–153` 区分可投影的导航。`research/protocol/gaps-and-conflicts.md:306–315` 明列跨会话缺口；`research/protocol/tingyun-capability-protocol.md:58–62` 记录告警详情载入还可写“已读”。|不猜路径、不出死按钮；显示“看本条证据”。已具当页精确证明时也只作被动注记。|

合成反证：完整 Web/WEB 与 Web/TX 均可调查且可给概览；SpringController/TX,IF 与 SpringController/BG 可调查但无概览（BG 在分类器中属于后台事务）；Dubbo/TX,IF 与缺 action 身份的案例两者皆无（`tests/test_final_closure_contracts.py:220–233`）。只给 kind 的应用/实例/告警等反例都没有导航，不是说这些类型永远不可导航。直接喂 `_trace_locate` 仅 id、缺 biz 时，低层仍造出含 `None` 的目标并标“已验证”；缺 data.id 则 shape mismatch。这是**函数级反例**，不是证明正常受门控的 gateway 可以产生它。`tests/test_error_trace_chain_2026_08_05.py:154–201` 是受控测试，不是部署证明。

晋升要分四层：**能渲染 → 单次观察 → 指定部署/版本跨重载、新标签和新会话可复现 → 所有浏览器请求也经只读闭包约束**。只由人审脱敏 fixture 签入版本化 manifest：固定 routeKind/template、严格字段类型与序列化再解析相等、scope/origin/当前模型版本、必需参数、网络闭包、失效条件。`AGENT.md:25–40` 不许根据名称、顺序、相近时间或调查权省略一层。旧 Run 没有关联证据就不补认。**本版即使两种可渲染模板，也没有这份闭包，不准自动跨页。**

### 4.2 从 Agent 到一个人选定的一扇窗：通信协议（提案）

今天只有 `tingyun_read` 的 JSON text renderer（`J/index.js:119–159`）；宿主共用一份 surface/状态（`J/index.js:421–438,501–545`）。桌面优先 `__DSH_TRANSPORT__.fetch('api/tingyun/control')`，若有该 carrier 就直接返回其结果（含 404）；只有**没有** carrier 时，Web 才请求同源 `/api/tingyun/control` 并仅在 404 后退到 `/__tingyun`；`J/client.js:92–110`、`J/index.js:557–616`。后者已有 16 KiB、method/peer/socket/Origin 等分层检查；custom header 不是身份。iframe 是 `allow-forms allow-scripts allow-same-origin` 的真人浏览界面（`J/client.js:617–631`），普通代理实际能转多种写方法（`J/proxy.js:257–269,298–317`），不是只读浏览器。原有 `ty-fill/ty-back/ty-no-form`（`J/client.js:181–188,212–223,299–319`；`J/proxy.js:70–103`）**永不成为 Agent 导览动作**。

1. **Agent tool → Host**：`tingyun_spotlight` 只能提议已声明证据、枚举意图/锚，不接收 URL/原始业务 ID/目标会话/selector/XPath/HTML/CSS/脚本/任意文字。Host 从已认证的调用上下文得到 principal、会话、当前 scope；重新验 finalized Run/ref 与只读证明，若宿主不能证明调用归属则直接 `EVIDENCE_ONLY`。没有 renderer 的 CLI/TUI 不排队、不开浏览器。
2. **Host → client.js**：本人先在当前会话显式启用并选定**唯一活跃可见 tab**。不借用整个机器的 surface。使用现有认证 carrier 扩充插件自有有界 mailbox（不是假定 DSH 已有某个推送函数），按真实 peer→session→tab 投递，或有证明时才用 per-peer event。最多 1 active+1 最新待办，TTL 15s，重复 intent 不递增。UI 给“在当前页标出 / 留在证据页 / 清除”；接受需显式用户手势及 Host 一次校验，发起工具调用不算接受。
3. **client → iframe → 注入的 `observe()` overlay**：目标严格采用**当前可信 surface/frame origin**，不是听云 upstream 字符串；父与子都核 source Window、精确 origin、预先绑定的 frame/routeGeneration、不可重放的一次性 nonce、seq、deadline、允许键/类型和≤2 KiB。每次重载换绑定，绝不以 `*`、`null`、claimed parent 或 CSP 通配符代替。iframe 和上游脚本仍是同一低信任上下文，nonce 不是数据权限。对当前匹配给予固定视觉动作；ACK 只能报看得见哪种匹配，不能认证、落证据或驱动其他操作。

以下是**不同边界的独立示例消息**，不是 Agent 可以自造的级联调用；`$g/$n` 等由 Host/受信握手绑定：

```json
{"from":"$item.ref","intent":"locate","anchor":"summary"}
```
```json
{"v":1,"state":"PENDING_USER","guide_id":"$g","actual_request_count":0}
```
```json
{"v":1,"kind":"guide.offer","id":"$g","seq":7,"frameGen":3,"routeGen":2,"ttlMs":15000,"anchor":"summary"}
```
```json
{"v":1,"kind":"guide.paint","id":"$g","nonce":"$n","seq":7,"frameGen":3,"routeGen":2,"anchor":"summary"}
```
```json
{"v":1,"kind":"guide.result","id":"$g","nonce":"$n","seq":7,"frameGen":3,"routeGen":2,"match":"REGION"}
```

`OFFERED → PENDING_USER → BOUND → WAITING → EXACT | REGION`；未识别/多匹配/不可见/权限未证 `→ EVIDENCE_ONLY(reason)`；用户清除、切页/重新配置/撤权/超时 `→ CANCELLED | EXPIRED` 并卸载。工具只等 Host 收件，不抢焦点、不等待用户读完。回执计零仅指本次工具未访问听云，不隐去人类正在浏览的既有流量。旧 seq/晚 ACK/应用重启都不能复活。Desktop 自定义 scheme `dsh-app://app` 必须以目标 Electron 确认真实 event.origin 与 frame-ancestors；`J/index.js:399–419` 的 safeFrameParent 支持较宽来源，**不是消息授权**。file:/opaque/null/blocked 降级，不放宽 CSP、不开系统浏览器、不直打端口绕过 transport。`integrations/tests/cross-platform.test.mjs:431–485` 现为 mocked desktop surface，不是真机证据。`J/managed.js:8–26,45–66,104–123` 可选本机浏览器不是该 iframe 协议，首版只出证据。

**跨页另立专项而非先开开关。** 即使是“人点了”也不能让 Agent 的只读承诺失效。需独立 fail-closed 只读 surface，先验 exact origin、逐段 canonical 值、每次跳转、网页和 SPA 后续每个 API/资源（含重定向每跳、方法/参数/作用域/预算；旁路通信一并阻断）；有未知请求、可能写入或无法在发送前围住整个闭包就**不开放该路线**。不得先用普通代理加载看看会不会写。人类原站代理保持原用途与授权，不能借其能力执行通用导航。

### 4.3 高亮不是 DOM 遥控，双向分享不是页面监听

**节制地找，再如实退一级。** 当前已证 route + 固定 root 下，白名单只看事先审过的身份标记/枚举；唯一且确认为同一对象才画 EXACT，重名、双命中或身份不确定不取第一项。`MutationObserver` 限白名单子树、许可属性，最多 500 个候选元素/20 个 RAF 合并批次/1.5s，无可证 root 不全页搜。虚拟列表离屏不自动滚动、分页、展开；知道容器只标 REGION／“该行未显示”。Canvas/ECharts 无语义点只描容器+已取得的证据数值，不读 chart 私有 option、像素或伪报点命中。无证据就停在卡片。多步导览最多三个**已证**锚，每一步人点“下一步”；不点击业务节点。

使用代码内固定样式、独立且可移除的 overlay，`pointer-events:none`、`aria-hidden`，不改原业务 DOM 属性、输入、焦点、滚动或 IME，不罩敏感表单、不模仿登录；样式不接收外部值，文本经白名单后 `textContent`。可信外壳有清除按钮/Esc，失焦换页、滚动重定位失败即取消或降级；100 次进入/退出回收 observer/rAF/timer/节点。现有 HTML 观察注入点在 `J/proxy.js:70–103,346–354`。

**反向：“把当前页给 Agent”。** `J/proxy.js:70–81,274–283` 的 `/__ty_route` 记录 pathname+hash（不含 location.search），兼听 History/DOMContentLoaded；`J/capture.js:127–134` 去问号后内容，未录制时也更新内存 page，录制中才作去重记录，部分片段仍可包含身份。四次合成事件归并为两行，不代表脱敏、授权或 Evidence。不能拿 `capture.page` / URL / 页面标题套个正则就上送。限同会话的最新 tab+frame+route 代次，用经审页型 + 部署别名 + 可选受权声明引用 + 证明等级生成≤1 KiB 草稿；无绑定则仅“当前页未识别／未关联证据”。这里的“已证”必须是当前 tab 仍绑定同一条证据，而非仅页型已知。示例：

```json
{"view_kind":"transaction_overview","target_alias":"当前目标 A","association":"SCOPED_EVIDENCE","refs":["$user_selected.ref"],"time_basis":"requested_window"}
```

**先预览完整拟发送值，可删字段或取消 → 用户选择插入新草稿/手动复制 → 用户另行发送。** 不覆盖已有草稿；批准后数据/会话换过就重新预览。禁 route/query/hash、主机名/IP、cookie/header、input、DOM/title、捕获日志、SQL、原 ID 等。取消不影响录制、登录或文件；已经发到对话的内容不能承诺“清除高亮即撤回”。无渲染槽/草稿 API 退成手动文字，不自动写剪贴板。

### 4.4 卡片、侧栏与进入/离开状态

**同一份证据，两种读法。** 聊天基于 wire tool name 在能力存在时启用[官方 tool.call.toolview](https://github.com/deepseek-ai/deepseek-harness/blob/81aef2ec2d2f0a9e3d1baf1aafba2176d34dfcbf/packages/client/ui-tool/README.md#L36-L53)，缺则保留现有受限 JSON/text。右栏“听云原站｜结构化证据”只保一个 iframe，切证据暂停观察/显示轮询，不二次登录、不用另一份请求生成同数据、不停止用户已经启动的录制。还原焦点/滚动；回看聊天是纯显示，不重发工具/导览。不把纯 UI 卡的重复制图数据再次塞进模型。

|卡片|可画|不可画|
|---|---|---|
|调用树|同 trace_sample_ref、真实父子边、总时/独占双条(ms)与独占率(percent)。`P/core_artifacts.py:305–348,366–377`。|无开始/结束坐标不用时间火焰图；父子/并发不相加，缺资料不画零。|
|排行|确有顺序的 metric/unit、窗口、已见 N / 遗漏数量、样本范围。`P/candidates.py:32–44,55–73`。|截断样本不称全系统 Top；response/error/throughput 不互换。|
|两窗对照|同实体/口径与可比窗口的 before、incident、差值、可信程度、声明 ref。|不同比例/单位不比；百分率差为百分点，缺值/零基线不算倍率；不能依据卡片诊断根因。|

每卡首层≤5 行、一个主动作，需要时≤20 行细读；分开显示采集结果/页面可定位性。没可证目标时按钮改“看本条证据”，不要显示“去原站”再弹错。官方参考[会话侧栏](https://github.com/deepseek-ai/deepseek-harness/blob/81aef2ec2d2f0a9e3d1baf1aafba2176d34dfcbf/packages/client/ui-sidebar-right/README.md#L65-L86)、[草稿引用能力](https://github.com/deepseek-ai/deepseek-harness/blob/81aef2ec2d2f0a9e3d1baf1aafba2176d34dfcbf/packages/client/ui-conversation/README.md#L60-L64)、[认证连接](https://github.com/deepseek-ai/deepseek-harness/blob/81aef2ec2d2f0a9e3d1baf1aafba2176d34dfcbf/packages/client/connection/README.md#L24-L50)均固定在 `81aef2ec2d2f0a9e3d1baf1aafba2176d34dfcbf`。其中 `inputActions.insertQuote` 只证明能在 plain 模式插入**当前**草稿，不保证创建另一份草稿；只有空草稿且本人确认才使用，没有可独立创建的新草稿时保留现有内容、改为手动复制。以上不是已经打通当前宿主版本的证明。

**内部 UI 体检与修复触点：**

- **连接/过期：**`J/client.js:146–209` 的 silent 403/404/断网保留旧外观，序列判断并未覆盖所有非 silent 响应。分列“网关最近在线／未知／离线”与“凭据状态”，标上次核验、主动刷新；过期只提醒一次，不自动发探测、申请更多权限或把断网说成登出。配置、验证、打开等**全操作**用一致世代/序列拦迟到。
- **内网自签/切换源：**`J/client.js:372–408,524–534`、`J/index.js:163–185,428–453`、`J/proxy.js:138–153,176–207` 已有显式私有地址证书例外；文案应为“此地址暂不校验服务端证书”，不是“已信任认证”。优先受信 CA，不自动降 HTTP；跨 origin/身份/TLS 策略清旧 grant、cookie 状态、表单材料与导览，重新让用户明确选择，不走自动凭据搬运。
- **录制：**`J/capture.js:111–139,195–242`、`J/index.js:513–544` 的 active/pending/count/summary 在内存，停止还须等待/导出；分 `idle/recording/finishing/complete/failed/interrupted`，stop 出错不报已保存，重启不说恢复中。若以后支持恢复，仅人选的非敏感本地状态标识，不自动重录；本机报告路径不发 chat。录制属于人类明确动作，与导览零写逻辑分开。
- **窄侧栏/键盘：**`J/client.js:23–37,65–73,299–330,584–631` 当前有 28px 按钮、绝对定位录制栏、120px 输入等；按容器宽度降单列，核心控件目标≥44×44 CSS px，320/390/768 宽测；Tab 有序，最内层 Esc 清除，还原焦点，支持 reduced motion。managed 没可证返回目标时不显示假后退；明确“回主页”与“刷新当前页”的区别。此为代码体检与实测目标，**不是本轮真机通过**。


## 5. 安全红队评审结论与硬约束清单

判定针对**设计能否推进**，不是功能已经通过上线验收。基准是 `AGENT.md:25–40,44–51,55–69`、`docs/safety.md:3–9,19–46,48–69`。禁止 generic endpoint、任意文件/selector、裸 ID、猜实体、自动 fan-out、写生产数据、泄露秘密或基于“能力可用”推导处置建议。跨主体/未知归属/不存在对越权调用给同样的有限不可用提示，避免借错误探知其他人数据。分区从授权宿主而非工具输入产生。旧合法本地入口仍在原隔离范围内，不给旧数据追认身份，更不迁移/改写旧 Run。

|编号与裁决|必须带走的护栏 / 拒绝项（验收负例）|
|---|---|
|G01 限流：需护栏|同一 origin 总闸不可被 fresh、换 grant、重试重置；模拟竞争、取消、发前失败、部分已发、59.999/60s 重启；发多少记多少。|
|G02 本地 IPC：需护栏|仅正确分区且能等强去敏时 0 Provider；拒读 inflight，旧记录归属不明走原安全模式。用普通文本里的合成私密哨兵、同源换人、不可用 provider 证明未误放。|
|G03 短租与 401：需护栏|同源换账号/TLS、provider 重启或 late refresh 必失效；Run 一次恢复尝试；**否决** TTL 代替撤销、旧 EOF 协议强改长连接。|
|G04 Run 复用：需护栏|仅 finalized 指针，精确窗+授权+血缘+完整 artifact；**否决** 默认命中/相对窗取整/跨主体/空或部分数据被缓存为完整。|
|G05 心跳：需护栏|显示单飞、过时诚实、旧 seq 丢弃；**否决** 用曾经在线/缓存 proof 发送 bearer，或一个全机广播频道。|
|G06 Windows：需护栏|同安全阶段批核，不跨写入、rename；真实普通/Constrained 双路径正反测。**否决** 路径/mtime/旧“安全”正缓存替代身份/DACL。|
|A01 预览：需护栏|协商后≤3条、整附加体≤2 KiB，保全部原状态；中英/非 BMP/同值多匹配/超预算/原 receipt 超限；**否决**自动采集和重放。|
|A02 单工具与静态 help：通过；字段错误：需护栏|只列已授权静态语法/≤3 项登记错误，不确认输入中隐含对象存在。**否决**反射未知键、值、argv；鉴权之前保留通用失败。|
|A03 精简 can／拆工具：需护栏|只过滤当前 registry 的既有结果；用同模型配对录数再决定新工具，旧 API 保留。对未协商的老网关不乐观重试。|
|A04 compare：需护栏|不同实例相同名、不同聚合/单位、缺值和零基线不能画等价；UNKNOWN/PARTIAL 比假精确更好。|
|A05 assess：需护栏|同样本/来源/窗口；0、非有限数、缺异常字段和证据不齐各有负例；模型不可用单例宣称根因。|
|A06 模型：否决直通 CLI|只有受权输入集、纯内存构建/校验、显式 as_of、不读任意路径、同输入同字节成立才重审。|
|A07 编排：否决直通 CLI|不得建/删临时目录、写出调查包；有 host 权限绑定的 incident/window/trace 审查器再上线，否则保持 CLI-only。|
|A08 运行态：需护栏|四槽/一行/≤256 B；配置不等于有效；页面文字、异常、raw 和内部路径不得成为 prompt；无能力不注入。|
|C01 卡片/单 iframe 双视图：通过；证据投影需护栏|有单位/取样与覆盖边界、没有坐标不造火焰时序；回看不重录/重发、不抢输入。|
|C02 已开页原地注记：需护栏|用户选定的可见 tab 与当前认证 session、scope、frame 代次缺一不可；**否决**共享队列广播、远程自报 target。|
|C03 跨页：否决当前方案|普通代理可以写、告警页已有读标记副作用。仅在新的独立只读网络闭包经负例验证后另行评审；未知页保持证据。|
|C04 frame：需护栏|双向精确源/window、代次+nonce+TTL、校验大小/枚举；上游可伪造视觉 ACK，权限/证据不得依赖 ACK；**否决**通配 targetOrigin、opaque 降级放宽 CSP。|
|C05 DOM/Canvas：需护栏|白名单根、唯一锚、有界监听；虚拟行/图表退容器。**否决**任意 selector/注入/填表/自动滚动/业务点击/读取表单 cookie。|
|C06 从页面分享：需护栏|本次所选枚举先预览→草稿→另行发送；接受/取消前后无录制、文件与上游变化；**否决**被动跟踪/自动发/跨会话。|
|C07 登录、录制：需护栏；触控与键盘纯 UI：通过|切 origin/TLS/账号清上下文/迟到结果；不自动填旧凭据、不降级 HTTP；中断不冒报已录完；取消后焦点回到正确控件。|

**已经做的负对照，而非待办冒充实绩。** 在内存流上调用冻结版 `Handler.reply`：ASCII **完整 JSON body** 为 262143/262144/262145 B 时 HTTP 分别 200/200/413（拒绝体 33 B）；`{"s":"界×N"}`（值实际重复，不含“×N”）的 N=43689/43690 对应 262143/262149 B→200/413，后者若误用 `ensure_ascii=False` 的 UTF‑8 口径，仅算得 131079 B。`J/index.js:123–156` 的模型 text 外套独算。输入端不放松单 Content-Length/no transfer-encoding、≤8192 B；Host 的 16 KiB control 不能充当证据隧道。所有网关路线保留 `Cache-Control:no-store`。不以 N 项或字符数替代字节/解码预算。

另一组纯函数负例：把非凭据的合成哨兵放入普通 note，只有把该值传给 `scrub` 才被去掉；内部 `session_epoch` 还可被公开禁键过滤，因此代次必须走私有通道。旧 `_overall_from_statuses([SUCCESS,EMPTY,SKIPPED])` 结果确是 SUCCESS，单有 `summary.duration=0` 旧 Trace 评估确得 None。依据 `P/privacy.py:7–29`、`P/projection.py:7–64,156–180`、`P/run_results.py:176–179`、`P/trace_sample_assessment.py:8–22`。这些是防泄露/证据真实性校验，不是探测真实平台。

**共同硬门。** 所有新 DTO 先按 purpose allowlist 组装，再保留现有 `public_result → scrub → sanitize_projection`，再按输出层分别编码、测长；未知字段/路径/UNC/越根/可替换 link/reparse、自由文本与非有限数一律不当可信值。read-only 不加载 raw 给模型；正式 ACL、HTTPS 验证与用户同意原样保留。纯本地操作连启动恢复也不得触发（`P/cli.py:246–274,304–307`）。不加运行时 Python/npm 依赖；现有 pytest 仅作开发测试工具，managed 已有可选 Playwright 不升为依赖。三 OS 与 CLI/Web/Desktop 的退路和实机门见下节。


## 6. 按 ROI 排序的分阶段实施路线图（P0 / P1 / P2）

**立即立项的五个包**：① **限流保护**：真实发送前的共享闸，先堵最确定的上游风险；② **Agent 提效**：opt-in 回执预览，两个样本直接少 5/3 次调用；③ **Agent 提效**：单工具静态 help+字段诊断，先让一次出错可修；④ **网关/Agent 提效**：建立受权本地读通道，先解 60/60 次无谓 Provider 请求，不拿凭据隔离换性能；⑤ **浏览器联动/富展示**：真调用树/排行/两窗证据卡与同 iframe 双视图，无 route 仍有价值。**不要因为第⑤项的演示效果好，就跳到自动打开生产告警页。**

下表为**后续**实施清单，均是估算的人日（含写测试，不含等待平台/真实机器）；本 RFC 不修改这些文件。沿用 `P/`、`J/`；`T/` = `tests/`，`N` = `integrations/tests/cross-platform.test.mjs`，不是文件名。以每行列出的文件为该包责任范围；新建路径标「新」。共享 `P/gateway.py` 与 `J/index.js` 各指定一位接线负责人，先冻结参数表/DTO/测试向量再合入，不能让多线同时改相同分发分支。新 Python 普通模块可按现有 `J/scripts/pack.mjs:26–41,55–72` 纳入；前端方案限已有可打包模块，不靠未登记的 JS 文件在开发机“碰巧能跑”。

|包 / 价值 / 依赖|明确拟改文件（含测试）|工量 / 风险 / 兼容性|可自动验收的出口|
|---|---|---|---|
|P0.1 总闸与可重试入场错误；独立先行|`P/gateway.py`、`P/config.py`、`P/http.py`、`P/acquire.py`、`P/source_execution.py`；新 `P/upstream_governor.py`、新 `T/test_gateway_governor.py`、`T/test_contract_hardening.py`|3–4 人日 / 中高。v1 成功形状不变，触限时**会有新拒绝行为**，不称完全无行为变化。|新/旧 caller 都受总闸，跨命令≥2s、重型≥5s且24/6每滚动分钟；边界、并发、fresh、replay、raw 失败、途中拒绝、等待预算和健康独立均通过。|
|P0.2 安全分区、会话代次与本地只读；是数据类新特性的前置|`J/index.js`、`J/runtime.js`、`P/gateway.py`、`P/local_navigation.py`、`P/privacy.py`、`P/http.py`；新 `P/read_context.py`；`T/test_gateway_offline.py`、`T/test_local_navigation.py`、`N`|4–6 人日 / 高；不足时旧路或拒绝，新分区不追认旧 Run。首批只做本地路径，秘密跨命令租约可继续关。|5×12 请求在目标模式 Provider=0/上游=0；与基线私密投影字节同、证据树同；同源换人/断联、旧 epoch 哨兵、401 来源、refresh 失败两次、刷新晚到、替换文件与读 inflight 全部拒绝/诚实回退。|
|P0.3 help/错误；与 P0.2 的接口对齐后可并行做静态部分|`P/gateway.py`、`P/investigation_sources.py`、`J/index.js`、`J/prompt.js`、`T/test_gateway_offline.py`、`T/test_surface_consistency.py`、`N`|2–3 人日 / 低中；default v1 不变，仅明确协商扩展。|冻结 v1 表面 9/29/61 的计数，v2 新命令独验；按当前 registry 生成帮助；6 组无效输入均给正确原因/修法且 0 听云、无反射；未认证/8KiB/未知字段/旧客户端负例；help 不声称可执行。|
|P0.4 inline_preview 与可选 single；依 P0.2/协商|`P/run_results.py`、`P/item_catalog.py`、`P/gateway.py`、`P/projection.py`、`J/index.js`；新 `T/test_inline_preview.py`、`T/test_final_runtime_integrity.py`、`T/test_transition_advanced_e2e.py`、`N`|2–4 人日 / 中；新增可拆字段、不改历史 Run/裸 CLI 默认。|同源上面的两条 fixture 流分别≤11/8 个工具步骤，mock upstream 恰 7/3，终点事实/动作权限不变；v1 返回逐字对照，3条/2KiB、双层边界、重复 ID/并列、预算不足、PARTIAL 与已提交回执保留。|
|P1.1 证据卡/单 iframe 与 UI 恢复；只消费获权事实|`J/index.js`、`J/client.js`、`J/capture.js`、`J/managed.js`、`J/locale/zh.json`、`J/locale/en.json`、`N`|3–5 人日 / 中；无 slot 退纯文本，不上第三方图表库。历史消息不产生后效。|三类卡+双视图、只 1 iframe；无 route 改看证据；320/390/768 容器、44px、Tab/Esc/IME、减少动态；录制中切视图不掉记录，stop失败/重启不报成功，回看零上游。|
|P1.2 状态、动态行与心跳；依 P0.2|`J/index.js`、`J/client.js`、`J/runtime.js`、`J/prompt.js`、`N`|2–3 人日 / 中；降级保留旧认证 control carrier；恒定静态前缀。|30个虚拟 tick 的稳定可见分钟≤4次心跳、后台0；跨标签/旧事件/录制/断线分别验。100 次取动态行无探活/读密/写文件、≤256 B；敏感命令仍 fresh challenge，失效一次提醒。|
|P1.3 两个低风险只读分析；依 P0.2|`P/compare.py`、`P/trace_sample_assessment.py`、`P/gateway.py`、`J/index.js`；新 `P/local_analytics.py`、新 `T/test_local_analytics.py`|2–4 人日 / 中；CLI 路径模式不暴露，不更改上游 schema。|不同比较维度、零/缺、错 sample/window/tenant、超预算、重复声明均有固定结果；0 connect、0 写打开、0 mkdir/rename/unlink、输入不变且两次同字节。|
|P1.4 Windows 冷启；与分析独立|`J/platform.js`、`J/runtime.js`、`J/index.js`、`integrations/local.mjs`、`N`、`T/test_cross_platform_compat.py`|2–3 人日 / 高（ACL）；POSIX 不降级，原校验失败绝不放行。|同一 fixture 记录分阶段进程种类/数量、P50/P95，并证明省去至少一项重复启动；普通与受限 Win 各正反、替换/继承权限拒绝。无实机证据则不启批核。|
|P1.5 Run 指针复用；有可靠撤销才试 LiveLease|`P/gateway.py`、`P/read_context.py`（P0.2 新）、`P/budgeting.py`、`P/time_context.py`、`J/index.js`；新 `T/test_scoped_run_reuse.py`、`N`|3–5 人日 / 高；v1 默认 fresh。独立关闭指针/私密租约，不改原始数据。|同输入显式复用3→1 mock尝试、老 Run 树与索引 hash 不变；换 scope/TLS/页/排序/冻结毫秒均 miss；EMPTY/PARTIAL/缺证据不复用、fresh 不绕限、不隐式重放。|
|P2.1 同页高亮/人选分享；依 P1.1 与受信 per-tab 绑定|`J/index.js`、`J/client.js`、`J/proxy.js`、`J/capture.js`、`J/managed.js`、`P/projection.py`、`T/test_transition_projection.py`、`N`；新 `integrations/tests/guide-boundary.test.mjs`|5–8 人日 / 高；分宿主 opt-in，仅已开页。**不含跨页上线**。|合成页测越域/跨会话/重放/失效/旧 frame/低信任 ACK、虚拟列表/图表/模糊锚/超时全部无产品副作用；100 次清除零残留、0 业务点击/写请求；分享先看后送。Desktop 未证精确源则只证据。|
|P2.2 内存模型/证据编排、工具面实验；依 P1.3 和受权输入集|`P/system_model.py`、`P/evidence_composition.py`、`P/local_analytics.py`（P1.3 新）、`P/gateway.py`、`J/index.js`、`J/prompt.js`、`T/test_system_model_v0.py`、`T/test_v1_1_composition.py`、`T/test_local_analytics.py`（P1.3 新）|4–7 人日 / 高；不可证时 CLI-only；拆工具只作实验，不承诺启用。|合法输入与旧 CLI 算法同口径、无写入与泄露、所有负例不变；60 个配对场景达到第 3 节门槛才暴露新表面。专用跨页得另做网络闭包风险评审，未编号为交付。|

**共同发布门（未来实施）：**现有 `.github/workflows/ci-cross-platform.yml:3–7,13–41,43–63` 配 Linux/macOS/Windows、Python 3.9/3.12、Node 24。插件范围是 `J/package.json:38–47` 的 Node ≥22.15、DSH ≥0.2.1-rc.2 且 <0.4.0；保包下限兼容。CI 不是三端实机证据，且只推本文档分支不会触发该 push job。纯 CLI、`dsh web`、DSH Desktop 三种端对三 OS 均要登记实际版本和 pass/skip/原因：CLI 证据/错误/0写；Web 认证 carrier、端口/浏览器 origin、缺 renderer、窄栏/键盘；Desktop 用真实 App 验 transport、postMessage 精确 origin 与 CSP、不透明则诚实降级。并测旧客户端×新网关、新客户端×旧网关、旧旧和新新；已有本地 view 本来就是 `schema_version:2`（`P/local_navigation.py:120–147`），**不能把它作为能力协商**。

在独立临时数据根、无真实配置/会话、用 synthetic transport 的干净检出运行（预先提供现有 pytest 测试环境，无新增项目依赖）；本次文档审计不是这些拟议功能的实装。**冻结代码在 Linux 的独立复跑：pytest 8.4.2 / Python 3.12.16，537 项实际执行，536 通过、1 项受环境阻塞，0 跳过。** `tests/test_gateway_offline.py:163–171` 的旧 POSIX socket 用例在创建 AF_UNIX socket 时被云容器拒绝（EPERM），单独重试结果相同；未改测试、未模拟该分支过关。Node 24.24.0 插件语法 16 文件、合成集成 14/14，协议一致性、转换参考与 research views 三门通过。真实 Windows/macOS、DSH Desktop/Web 生产宿主仍未验。未来发布应在支持 AF_UNIX 的 POSIX 平台补跑，并保全相同分母、skip/xfail 原因和基线差异。

```sh
PYTHONPATH=src python -m pytest -q tests/test_final_runtime_integrity.py::test_fake_core_golden_path_uses_execution_result_end_to_end tests/test_transition_advanced_e2e.py::test_alarm_event_to_detail_to_metric_consumes_each_projected_edge tests/test_transition_advanced_e2e.py::test_trace_to_call_tree_node_to_stack_consumes_each_projected_edge
PYTHONPATH=src python -m pytest -q
python research/tools/check_protocol_consistency.py
python research/tools/generate_transition_reference.py --check
python research/tools/research_views.py check
node integrations/dsh-plugin-tingyun/scripts/build.mjs
node --test integrations/tests/cross-platform.test.mjs
git diff --check
```

上面环境变量写法用于 POSIX；PowerShell 先设 `$env:PYTHONPATH='src'` 再执行同一 `python -m pytest`。首行是**现状 golden chain**，不是“预览功能已通过”。未来应再加各包的新离线 fixtures，计真实 transport 尝试/全部文件变更/模型可见体积；发布包中复核新增模块实际可导入。在隔离 fake upstream / 各 OS 宿主跑正负对照，不拿真实租户充测试数据。

<details>
<summary>在冻结检出独立复算三个容易误判的数字（标准库，不发网络、不写文件）</summary>

从仓库根设 `PYTHONPATH=src`、`PYTHONDONTWRITEBYTECODE=1`，运行下列 Python。它直接走冻结代码的参数面、限速及回复体边界；不依赖本报告作者的工作目录。

```python
from io import BytesIO
from pathlib import Path
from tingyun_cli.config import Config
from tingyun_cli.http import HttpExecutor
from tingyun_cli.gateway import FIELDS, Handler
from tingyun_cli.transitions import source_runtime_capabilities
from tingyun_cli.run_results import _overall_from_statuses

opts = set().union(*FIELDS.values())
print(len(FIELDS), len(opts) + 1, len(source_runtime_capabilities()),
      len(FIELDS) * len(opts) - sum(map(len, FIELDS.values())))
# 9 / 29 / 61 / 219

class Clock:
    def __init__(self): self.now = 0
    def time(self): return self.now
    def sleep(self, delay): self.now += delay

def intervals(one_executor):
    c = Clock()
    def new():
        return HttpExecutor(store=None, run=None, config=Config("", Path(".")),
                            transport=object(), clock=c)
    e = new()
    out = []
    for _ in range(3):
        (e if one_executor else new())._pace()
        out.append(c.time())
    return out
print(intervals(False), intervals(True))  # [0,0,0] / [0,2,4]

class Reply:
    reply = Handler.reply
    def __init__(self): self.wfile = BytesIO()
    def send_response(self, code): self.status = code
    def send_header(self, *args): pass
    def end_headers(self): pass

for char, length in [("a",262134),("a",262135),("a",262136),
                     ("界",43689),("界",43690)]:
    h = Reply()
    h.reply(200, {"s":char*length})
    print(h.status, len(h.wfile.getvalue()))
# (200,262143) (200,262144) (413,33) (200,262143) (413,33)
print(_overall_from_statuses(["SUCCESS", "EMPTY", "SKIPPED"]))  # SUCCESS
```

以上三项是冻结版的函数级基线，不是调查链压测。下面再用真正分发器、临时 RunStore 和合成 transport 独立回放两条链。

</details>

<details>
<summary>复跑两条完整调查链：真实旧分发与同证据的新回执对照（标准库，零上游）</summary>

将下段 Python 存入**仓库外**临时文件，从冻结仓库根用 `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src python3 -B /临时目录/chain.py` 运行。仅对 OS 临时目录写入合成 Run 并在结束清理；不读取用户配置、无需安装包，禁止 socket 外连。行输出依次为旧工具调用数、新工具调用数、未减少的逻辑上游笔数、旧/新紧凑 UTF-8 字节。目标不在前三时不能删除 show；脚本断言原选中的 ref 仍在，每次 can 与终点 item 都照读。预期：`slow 16 11 7 32411 23359`、`alarm 11 8 3 13949 10485`。逐项取值和未来隐私收紧的边界在 §3.1；这些是合成传输和建议投影，不是计费 token 或生产链路时延。

```python
# chain-replay-v1
# Reference only; use repository fixtures, local temporary directories and blocked network sockets.
import json, socket, tempfile
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace as NS
from functools import partial
from tingyun_cli import cli, gateway
from tingyun_cli.config import Config
from tingyun_cli.transitions import source_runtime_capabilities

SER=lambda d:json.dumps(d,ensure_ascii=False,separators=(',',':'),allow_nan=False)
SIZE=lambda d:len(SER(d).encode())
def denied(*a,**kw): raise RuntimeError('network disabled for audit')
socket.socket.connect=denied
socket.create_connection=denied
fixture=lambda name:json.loads((Path('tests/fixtures/capture_2026_07_15')/(name+'.json')).read_text())
class Transport:
    def __init__(self,responses):self.responses=list(responses);self.n=0
    def send(self,req):self.n+=1;return self.responses.pop(0)
class Clock:
    now=1783430000.0
    def time(self):return self.now
    def sleep(self,s):self.now+=s
def run(root,flow):
    cfg=Config('https://fixture.invalid',root,min_request_interval_seconds=0,token_provider=lambda:'synthetic-for-audit')
    steps=[];ex=[];frames=[]
    def call(d, resp=None, fn=None):
        # Real projection boundary from execute_command, no socket/HTTP. Never read credential provider.
        http_handler=NS(server=NS(config_factory=lambda _: cfg),reply=lambda st,val:(st,val))
        a=gateway.command_args(d)
        if resp is None:
            st,v=gateway.Handler.execute_command(http_handler,a,d); n=0
        else:
            t=Transport(resp)
            with patch.object(cli,fn, partial(getattr(cli,fn),transport=t,clock=Clock())):
                st,v=gateway.Handler.execute_command(http_handler,a,d)
            n=t.n
            assert t.responses==[]
        assert st==200 and v['status']=='SUCCESS',(d,v.get('status'),v.get('reason_code'))
        if resp is None: assert v.get('actual_request_count')==0
        steps.append(dict(name=d.get('recipe',d.get('action',d['command'])),request_bytes=SIZE(d),result_bytes=SIZE(v),mock_attempts=n))
        frames.append((d,v))
        return v
    def get(d,resp,fn,artifact,sort=None):
        v=call(d,resp,fn)
        show=call(dict(command='run show',run_id=v['run_id'],**({'sort':sort} if sort else {})))
        group=next(x for x in show['artifacts'] if x['name']==artifact)
        # Prototype extraction: across run <=3 rows; default stored order or explicit existing sort.
        remaining=3; rows=[]; omitted=0
        for a in show['artifacts']:
            headers=a.get('preview',[]); kept=headers[:remaining];remaining-=len(kept)
            for h in kept:rows.append({ 'artifact':a['name'],'ref':h['ref'],'kind':h['kind'], 'display':h['display'],**({'sort_value':h['sort_value'],'unit':'ms'} if sort=='excl_time_desc' and h.get('sort_value') is not None else {})})
            omitted+=max(0,a.get('item_count',0)-len(kept))
        preview={'state':'OK','sort':sort or 'default','items':rows,'omitted_count':omitted,'next':{'command':'run show','run_id':v['run_id']}}
        assert SIZE(preview) <= 2048
        # Bound the whole optional field on the gateway's actual ASCII-escaped wire, not character count.
        wire = lambda x: len(json.dumps(x,allow_nan=False).encode())
        assert wire({**v,'inline_preview':preview})-wire(v) <= 2048
        req2={**d,'inline_preview':'top',**({'sort':sort} if sort else {})}
        ex.append((len(frames)-2,len(frames)-1,req2,{**v,'inline_preview':preview}))
        return group['preview'], rows
    def choose(candidates,f):
        hits=[h for h in candidates if f(h)]
        assert len(hits)==1,[(h['kind'],h.get('display'),h.get('sort_value')) for h in candidates]
        return hits[0]['ref']
    def edge(r,w):
        v=call({'command':'can','from':r}); rows=[a for a in v['transitions'] if a['transition_id']==w]
        assert len(rows)==1 and rows[0]['invocation']['input']['from']==r
        return r
    def read_item(r):return call({'command':'item show','from':r})
    def getone(d,resp,f,art,pred=lambda h:True,sort=None):
        headers,projected=get(d,resp,f,art,sort)
        r=choose(headers,pred)
        # Same target remains reachable in proposed bounded slice; otherwise no saved turn.
        assert r in [row['ref'] for row in projected]
        return r
    def src(recipe,r,res,artifact,pred=lambda h:True):
        return getone({'command':'source','recipe':recipe,'time_context':'last_60m',**({'from':r} if r else {})},[res],'run_source_capability',artifact,pred)
    call({'command':'status'})
    if flow=='slow':
        b=getone({'command':'discover','query':'System'},[{'status':200,'data':[{'bizSystemId':'biz-1','bizSystemName':'System'}]}],'run_discover','targets')
        c=getone({'command':'collect','time_context':'last_30m','from':edge(b,'collect')},[
            {'status':200,'data':{'nodes':[{'id':'app-1'}],'edges':[]}},
            {'status':200,'data':{'avg':[10]}},
            {'status':200,'data':[{'applicationId':'app-1','actionId':'action-1','actionName':'SpringController/synthetic/root','requestType':'WEB'}]}],'run_collect','candidates')
        t=getone({'command':'investigate','action':'investigate_trace','from':edge(c,'investigate_trace')},
            [{'status':200,'data':{'actionGuid':'guid-1','data':{'id':'trace-1'},'timestamp':int(Clock.now*1000),'duration':1200}}],'run_investigate','trace')
        tree=fixture('trace_call_tree')
        # Preserve tested response shape; designated synthetic inner node holds 900ms vs root 100ms self duration.
        tree['data']['nodeMap']={tree['data']['treeNode'][0]['id']:{'totalTime':1200,'exclTime':100},tree['data']['treeNode'][0]['child'][0]['id']:{'totalTime':900,'exclTime':900}}
        tree['data']['treeNode'][0]['child'][0].update(totalTime=900,exclTime=900)
        node=getone({'command':'investigate','action':'inspect_call_tree','from':edge(t,'inspect_call_tree')},
            [tree],'run_investigate','call_tree',lambda h:h.get('sort_value')==900,sort='excl_time_desc')
        # Measured sorting chosen explicitly by question, not a root cause verdict and not ID selection by position.
        final=src('trace-stack',edge(node,'source_trace_stack'),fixture('trace_stack'),'trace_stack')
        detail=read_item(final)
        assert detail['actual_request_count']==0
    else:
        detail=fixture('alarm_detail'); metric=fixture('alarm_metric_chart'); ref=detail['data']; parents={p['key']:p['value'] for p in ref['parentGroup']}
        for row in ref['alarmEventItems']: row.update(startTime=int(Clock.now*1000-9000),endTime=int(Clock.now*1000-4000))
        for row in metric['data']['chart']['series']: row['data'][0]['x']=int(Clock.now*1000-6000)
        for row in metric['data']['events']: row['timestamp']=int(Clock.now*1000-6000)
        e=src('alarm-events',None,{'status':200,'data':{'content':[{'id':ref['id'],'parentGroup':parents}]}},'alarm_events')
        d=src('alarm-detail',edge(e,'source_alarm_detail'),detail,'alarm_detail')
        headers,rows=get({'command':'source','recipe':'alarm-metric-series','time_context':'last_60m','from':edge(d,'source_alarm_metric_series')},[metric],'run_source_capability','alarm_metric_series')
        # Inspect every available point; no guessed refs, preserves actual and threshold.
        for h in headers:
            assert h['ref'] in [row['ref'] for row in rows]
            read_item(h['ref'])
    skip={b for a,b,c,d in ex}; replace={a:(c,d) for a,b,c,d in ex}
    current=sum(SIZE(d)+SIZE(v) for d,v in frames)
    new=sum(SIZE(replace.get(i,(d,v))[0])+SIZE(replace.get(i,(d,v))[1]) for i,(d,v) in enumerate(frames) if i not in skip)
    return (len(frames),len(frames)-len(skip),sum(s['mock_attempts'] for s in steps),current,new)

for flow,expected in [('slow',(16,11,7,32411,23359)),('alarm',(11,8,3,13949,10485))]:
    with tempfile.TemporaryDirectory(prefix='ty-rfc-replay-') as tmp:
        result=run(Path(tmp),flow)
        print(flow,*result)
        assert result==expected,(flow,result)
```

</details>

**回滚而不丢证据。** 为 limiter 参数、协商扩展、分区短路、复用、卡片与 guide 各留独立级别开关；回归失败先关闭对应可选功能，保留已提交 Run、v1 读取与安全节流，不擦数据/改历史/自动重打采集。任何跨 scope 泄露、写请求、替代证据、全包越界或 default wire 漂移都是发布阻断，不以省几次调用为由接受。
