# Architecture

## Core Model

```text
discover
  -> Discovery Run
  -> run show / item show / can
collect
  -> Core Evidence Run
  -> Agent reads identity/topology/performance/candidates
investigate
  -> Child Run
  -> new immutable evidence
source (advanced, explicit)
  -> one fixed read recipe
  -> SOURCE Run
optional deterministic local tools
  -> integrity / schema / unit / route guarantees
  -> 0 HTTP / 0 Run
```

CLI 负责安全、准确、克制地获取事实并保存证据。Agent 负责判断哪些事实重要、如何组合分析、下一步查什么以及何时停止。

当前默认心智模型收敛为 Acquire、Read / Navigate、Optional Deterministic Local Tools。Advanced Source 不泛化为 Live-Proven。

## Runtime Boundary

Runtime 高层只暴露：

```text
discover
collect
investigate
source
status / run / item / can / inspect
optional deterministic local tools
```

底层 Endpoint / Capability / Variant 是协议和 Recipe 内部构件，不作为默认 Agent Surface。

`source` 是单 recipe 的高级只读 acquisition namespace；旧 `depth` 中只有程序必须保证的确定性能力保留为 Optional surface，其余调查选择仅兼容保留并 deprecated。

## Source Model

所有从 Evidence 继续的动作使用：

```text
source_run_id + source_item_ref
```

`item_ref` 是 Run-local opaque reference。完整身份是 `run_id + item_ref`。

CLI 推荐把它严格序列化为 `run-id/item-ref` 并通过 `--from` 传递；内部立即归一化回相同双字段，不建立第二套身份。

## Runtime Transitions

形成规则：

```text
item kind
+ required wire identity present
+ verified predicate satisfied
+ transition stable
= AVAILABLE current transition
```

所有成熟 Evidence kind 在一个 plain-Python Registry 中显式声明为 `HAS_TRANSITIONS`、`EVIDENCE_ONLY` 或 `TERMINAL`。`run show`、`item show`、`can` 与执行前校验共享该 Registry；不可变旧 Run 在读取时动态获得当前 Runtime 能力。旧 `available_actions/action_contracts/action_blockers` 是兼容序列化，不是 Current Truth。

Transition 只表示可以执行，不表示推荐、优先级或诊断理由。canonical invocation 只生成 `--from <run/item>`，Legacy 双参数仅作为输入兼容。

Transition projection 是版本化 Runtime Surface，不是不可变 Evidence Fact，也不进入 Evidence Composition 或 Living System Model。Model 继续只表达被指定 Runs 实际观察到的实体、关系、窗口与覆盖。

Runtime 在执行 `investigate` 前会重新检查 action-specific identity。当前仅有：

```text
investigate_trace: bizSystemId + applicationId + actionId + requestType
inspect_call_tree: bizSystemId + applicationId + actionGuid + traceId
```

`investigate_trace` 还必须通过唯一的 semantic-kind + requestType resolver。当前仅编码已验证映射：Web+WEB -> WEB、Web+TX -> TX、Background+BG -> BG、Web+TX,IF -> TX。未知 semantic、DubboProvider+TX,IF 或顺序不同的 composite requestType 不暴露 Transition，也不能靠旧 Evidence 中的手写 action fields 绕过执行前校验。

Trace proof 与 Navigation proof 分开。`BG` 和 `TX,IF` 可以有 `investigate_trace`，但没有独立 route proof 时不输出内部 URL。

## Protocol vs Runtime

```text
Protocol can know more than Runtime may expose
```

协议保留 VERIFIED、PARTIALLY_VERIFIED、DOCUMENTED_ONLY 等材料。Runtime Stable Surface 只使用已验证的只读路径。

## Failure Boundary

HTTP execution returns a small execution result to the command layer. Normalized Artifacts use that result to record final raw provenance, attempt count, retry/auth metadata, and `FAILED` status when the request or upstream semantics failed.

`collect` keeps independent evidence steps separate. A failed topology, performance, or candidates step produces a finalized `PARTIAL` Run with successful sibling Artifacts preserved.

Core Collect 固定三个逻辑请求。error/throughput series 通过独立 source recipe 获取，避免默认请求量从 3 隐式增加到 5。

CLI startup runs a quick `.inflight/` recovery pass. Stale inflight Runs are frozen as `INTERRUPTED`; active owner PIDs are left untouched. Deterministic local validation runs before auth preparation and live-lock acquisition, so invalid source/time/action input is not hidden by `LIVE_EXECUTION_BUSY`.

Pure local navigation and `status` do not run startup recovery because their contract forbids Run mutation. `run-meta.json` remains present while inflight, then is removed before both ordinary and interrupted Runs are finalized.
