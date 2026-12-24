# CLI Contract

## Live Commands

Live 命令：

```text
discover
collect
source
investigate
```

只输出小型 JSON Receipt：

```json
{
  "schema_version": 1,
  "command": "collect",
  "status": "SUCCESS",
  "run_id": "run-...",
  "manifest_path": ".tingyun-runs/runs/run-.../manifest.json"
}
```

`SUCCESS`、`PARTIAL`、`BLOCKED` 都表示 CLI 成功产出可信 Receipt，进程退出码为 0。

`PARTIAL` 不表示诊断结论。它表示 Run 已 finalized，但至少一个 required Artifact 在执行后成为 `FAILED` 或 `BLOCKED`。Agent 应读取 `coverage.json` 和每个 Artifact 的 `status`。

## Discover

```bash
tingyun discover --query "name"
```

访问业务系统树，生成 `evidence/targets.json`。名称只用于发现和过滤，不会静默选择目标。

## Collect

```bash
tingyun collect --from run-.../item-0001 --time-context last_30m
```

输入必须来自 Discovery Run 的 target item。Core Evidence 固定为 identity、topology、performance、candidates。

`topology`、`performance`、`candidates` 是独立 evidence-producing step。Preflight 成功后，任一步 request 失败会生成对应 `FAILED` Artifact，Run 整体为 `PARTIAL`；其他成功 Artifact 仍保留。

支持时间：

- `last_30m`
- `last_60m`
- `YYYY-MM-DDTHH:MM..YYYY-MM-DDTHH:MM`

不能精确表达的时间形状会生成 `BLOCKED / UNSUPPORTED_TIME_SHAPE`，且 `live_request_count = 0`。

## Investigate

```bash
tingyun investigate --from run-.../item-0001 --action investigate_trace
```

Action 必须由当前 Runtime Registry 对 Source Item 动态投影为 `AVAILABLE`。旧 Run 中持久化的 `available_actions`、`action_contracts` 与 `action_blockers` 只作为输入兼容数据，不授权执行，也不能覆盖当前 identity/semantic predicate。

CLI 还会在发起 HTTP 前重新校验该 Action 的必要 wire identity：

- `investigate_trace`：`bizSystemId`、`applicationId`、`actionId`、`requestType`
- `inspect_call_tree`：`bizSystemId`、`applicationId`、`actionGuid`、`traceId`

校验失败生成 `BLOCKED / ACTION_IDENTITY_INCOMPLETE`，不访问服务端。

## Typed Evidence Ref and continuation compatibility

Canonical text form is `run-id/item-ref`. Parsing is strict: the Run portion must start with `run-`, both portions use safe reference characters, and a bare item or extra path segment is rejected. `--from` is accepted by `collect`, `investigate` and identity-bound `source` commands, then normalized to the existing `source_run_id + source_item_ref` pair. The legacy pair remains supported; mixing forms is an argparse error.

This is a UX abstraction only. It does not permit naked wire IDs, name lookup or alternative lineage.

## Local navigation

```bash
tingyun status
tingyun run recent --run-type COLLECT --status SUCCESS --since 2026-08-10T00:00:00Z --limit 20
tingyun run show run-... --item-preview 3
tingyun item show --from run-.../item-0001
tingyun can --from run-.../item-0001
```

All are machine-readable, 0 HTTP, 0 new Run, 0 `.inflight`, 0 index writes and 0 Run mutation. They do not load or print auth values. `run recent` is index-first with bounded filters and is tolerant of a malformed entry; `run show` returns bounded Artifact and Item summaries; `item show` only searches Manifest-declared Evidence Artifacts, reports ambiguity, and separates identity/display/facts/lineage/time/navigation; `can` returns the full current Transition projection without recommendation. These three views expose `schema_version: 2`, Runtime version, and Transition contract version where applicable.

### 有界导航与采集回执

`run show RUN --sort excl_time_desc --offset 0 --item-preview 10` 在每个 Artifact 内先排序再取页。默认保持原序，偏移从 0 开始，预览默认 3 条，可选 1–20。排序白名单为 `default`、`total_time_desc`、`excl_time_desc`、`response_desc`、`error_rate_desc`。调用树前两种耗时单位为毫秒。响应排序采用 response_avg，缺失时取 ranking_response 原值，其单位可未知。缺值排末尾，同值保持原序。排序不改变 ref。预览的 `display.has_metric` 帮助定位告警子项，是否可执行仍以 `can` 为准。

`item show` 默认给出 `available_transition_ids` 和 `blocked_transition_count`。需要完整契约时加 `--with-transitions` 或调用 `can`。视图省略 tooltip，eventItems 仅显示条数，完整内容保留在 Evidence。重复路径告警按原因统计，每类最多列出五例。

`discover`、`collect`、`investigate`、`source` 回执增加 `artifact_summary` 数组，每项仅含 name、status、item_count、reason_code。计数为可导航 Item 数。成功 Run 可包含 EMPTY，FAILED 仍使 Run 为 PARTIAL。没有 Artifact 时数组为空。

## Inspect

```bash
tingyun inspect candidates all --run-id run-...
tingyun inspect candidates top --run-id run-... --metric p99 --limit 10
tingyun inspect candidates filter --run-id run-... --metric error_rate --operator ">" --value 5
```

`inspect` 是纯本地 JSON 视图，不创建 Run。

`top/filter` 只接受稳定 metric。若当前 Candidate Dataset 的所有行都缺失该 metric，CLI 返回 `LOCAL_ERROR / UNAVAILABLE_METRIC` JSON，而不是对缺省值做误导性排序。

`error_rate` 的稳定单位是 percent。筛选 5% 使用 `--value 5`，不是旧的 ratio-style 小数值。

## Advanced Source

`source alarm-events --time-context last_60m --page 2` 每次只读指定页，默认第 1 页，范围 1–20，固定每页 10 条。跨页比较时可指定相同精确时间窗。摘要保留事件类型、级别、状态、策略、描述、目标、开始时间和原始 duration。

`source` 子命令见 README。`alarm-events`、`alarm-rules`、`alarm-config-catalog`、`alarm-summary` 和 `apm-profiles` 是不要求 Item ref 的 Global bounded recipes；其余命令要求 canonical `--from` 或兼容的 `source_run_id + source_item_ref`。身份、时间、capability、auth 全部在 Live Lock 前校验。每次 recipe 的 `expected_logical_request_count = 1`，Manifest `live_request_count` 记录 retry/auth replay 后的实际 attempts。

SOURCE Run 使用现有目录布局和状态语义。response ranking 可在完整、精确、已验证 identity 下暴露 `investigate_trace`；error/throughput ranking 不继承 responseList 的 Trace lineage。`trace-exceptions` 与 `trace-stack` 只接受 exact `trace_tree_node`，各执行一个逻辑请求；普通 Trace 和自动 fan-out 都会在 HTTP 前阻塞。

## Optional deterministic local tools and deprecated compatibility entries

`depth` 命令只读输入 JSON并输出确定性 JSON。它们不创建 data root、Run 或 index，不访问 token/HTTP。Verified URL、strict compare/diff、Trace semantic assessment、Evidence Composition 和 System Model 保留为 Optional tools。Selection/window/triage/clustering/external analysis/workflow-plan 入口仅为兼容保留、默认帮助隐藏，输出 `DEPRECATED_COMPATIBILITY_ENTRY` 与 `removal_target: v2`；新 Agent 应使用 Evidence 和 Golden Chain guidance。

`system-model-compile/validate/diff` 也属于 Local Depth。Compile 只读取显式 Run refs 和其声明 Artifact，输出独立快照目录；Validate/Diff 不加载 transport。System Model diff 的缺失语义固定为 `NOT_OBSERVED_IN_AFTER_INPUTS`。

## Plan-only

`collect --plan-only` 只做本地解析和校验，不创建 Run、不写 `.inflight/`、不写 `runs.jsonl`、不访问 HTTP。无效 source Run、item_ref、source kind 或时间形状会返回：

```json
{
  "schema_version": 1,
  "command": "collect",
  "status": "BLOCKED",
  "reason_code": "INVALID_SOURCE_REF",
  "live_request_count": 0
}
```

Ready plan 使用 `expected_logical_request_count`。真实 Run Manifest 的 `live_request_count` 是实际 HTTP attempts，retry/auth replay 会增加它。

## Startup and Auth

每次 CLI startup 会先冻结 confirmed stale `.inflight/` Run 为 `INTERRUPTED`，不会冻结 active owner PID。

默认生产 transport 缺少 `TINGYUN_AUTHORIZATION` 时，`discover` / `collect` / `source` / `investigate` 返回 `BLOCKED / AUTH_NOT_CONFIGURED`，且 `live_request_count = 0`。
