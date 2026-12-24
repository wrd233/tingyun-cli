# Agent Operating Contract

## 从这里开始

1. 用 `tingyun status` 确认本地配置状态；它不会访问服务端或显示凭据。
2. 用 Acquire 命令获取 Evidence：`discover`、`collect`、`investigate`、按需 `source`。
3. 用 `run recent` / `run show` 查看 Run，用 `item show --from ...` 查看对象和可执行 ID，按需加 `--with-transitions` 展开，用 `can --from ...` 查看当前 Runtime Transition。
4. 只在需要深度审计时直接打开 `evidence/*.json` 或 `raw/*.json`。

默认心智模型只有三类：Acquire、Read / Navigate、Optional Deterministic Local Tools。不要先学习内部 Core/Advanced/Depth/Workflow/Composition/Model 分层。

## Golden Path

```text
discover
-> run show
-> item show
-> collect --from <run/item> --time-context <window>
-> run show
-> inspect candidates / item show / can
-> investigate --from <run/item> --action <available-transition>
-> inspect_call_tree（若当前 Trace 可以）
```

`--from <run-id>/<item-ref>` 是 `source_run_id + source_item_ref` 的严格语法糖。旧双参数仍兼容；不得混用。旧版非 `run-*` Run ID 只要仍是单段安全标识符也可读取。Candidate 的 declaring Run 是创建它的 Collect/SOURCE Run，不能替换成更早的 Discovery Run。

## 必须遵守

- 不传裸 `bizSystemId`、`applicationId`、`actionId`、`traceId` 或 `instanceId` 作为普通调查入口。
- 不按名称、展示顺序、IP 文本或相近时间猜身份。
- 只执行 `item show` / `can` 当前投影为 `AVAILABLE` 的 Transition；旧 Evidence 中持久化的 `available_actions/action_contracts/action_blockers` 只是兼容数据，不能覆盖当前 Registry。
- `can` 只表示能够执行，不表示 priority、recommendation、next best action 或 likely cause。
- `FAILED` 表示请求/语义失败；`EMPTY` 表示成功但无数据；`PARTIAL` 的成功 Artifact 仍可消费。
- `error_rate` 单位是 percent；5% 写作 `5`。
- Trace proof 与 Navigation proof 分开；没有独立 route proof 就不输出内部 URL。
- `requested_time_context` 是请求窗口，`observed_time` 是实体观测时间；判断新鲜度时不得把前者当成后者。
- `navigation.status` 只使用 `AVAILABLE` / `NOT_AVAILABLE`；`NOT_AVAILABLE` 的 reason 是确定性缺失，不是调查结论。
- Trace 子证据必须保留 `trace_sample_ref`，不可把不同 Trace 的 SQL、Snapshot、Exception、Stack 或 Logs 混成同一样本。
- Candidate `row_count == 1000` 不是全量证明；Source 不自动翻页或 fan-out。
- CLI 的 `SUCCESS/PARTIAL/BLOCKED` 是执行/证据状态，不是系统健康或 RCA 结论。

## 何时使用 Advanced Source

Core Evidence 不足，且当前 Item 的 Transition Contract 明确允许时，调用一个 `source` recipe。每次只选择一个目标，不扫描所有应用、实例、Trace 或树节点。

- application/instance/JVM 系列必须保持同一 exact identity 与重叠窗口。
- trace exceptions/stack/SQL 只接受 Call Tree 当前 Run 声明的 exact `trace_tree_node`。
- Call Tree 的 `totalTime` / `exclTime` 以毫秒事实投影，`exclRatio` 以 percent 投影；它们不等同于瓶颈或根因判断。
- `alarm_detail` 仅在 target key 为 `$$application_instance` 时提供 instance identity；不得从 display name 或其他 target 类型猜测。
- response ranking 仅在身份完整且 can 允许时可继续 Trace。2026-12-24 样本缺 requestType。error/throughput ranking 不继承该证明，error 排名为空也不能排除同期错误。
- `alarm-events` 等少数全局入口仍是显式有界 recipe，不创建通用搜索器。

完整 Transition 参考见 `docs/reference/transitions.md`，source 参数参考见 `docs/reference/source-commands.md`；四条调查骨架见 `docs/golden-chains/`。

## Optional deterministic local tools

保留的工具只在程序必须保证确定性时使用：verified URL render、strict compare/diff、Trace sample semantic assessment、Evidence Composition、System Model compile/validate/diff。

Evidence Composition 绑定显式 Incident/Window/Run/Item lineage；System Model 从显式 Run refs 生成 byte-stable observation snapshot。二者均 0 HTTP、0 LLM、0 新 Run，不执行 Workflow、不生成 RCA；System Model 的缺失语义固定为 `NOT_OBSERVED_IN_AFTER_INPUTS`。

旧的 selection、window choice、triage、clustering、external analysis 与 workflow-plan `depth` 命令仅保留兼容入口并标记 deprecated，默认帮助已隐藏，移除目标为 v2；新 Agent 应根据 Evidence 与 Golden Chain guidance 自己做这些调查选择。

## 安全和请求克制

- Core Collect 固定 3 个逻辑请求；Advanced Source 固定单 recipe。
- retry/auth replay attempt 分别保存，`live_request_count` 是实际 raw request attempt 数。
- 无 generic endpoint runner、无自动 fan-out、无写操作、无 LLM、无 workflow engine。
- 缺少 `TINGYUN_AUTHORIZATION` 时 Live 命令在 HTTP 前生成 `BLOCKED / AUTH_NOT_CONFIGURED`。
- stale `.inflight` 由 Live command startup 冻结；纯本地导航与 `status` 不修改它。

需要判断协议成熟度、Runtime promotion、Workflow 或 Gap 时读 `research/generated/research-index.json`；Current Truth 层级见 README，历史材料不覆盖当前代码、schema 与 contract。
