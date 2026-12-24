# Advanced Source Command Reference

Every command below is one explicit, bounded READ recipe that creates one immutable SOURCE Run. Prefer discovery through `item show` and `can`; the generated kind/identity/parameter contract is [`transitions.md`](transitions.md), while this file is the exhaustive parser namespace reference.

All identity-bound forms accept either:

```text
--from run-.../item-...
```

or the compatible legacy pair:

```text
--source-run-id run-... --source-item-ref item-...
```

They cannot be mixed. Each command also requires `--time-context`.

## Global bounded recipes

- `alarm-events` (`--event-type`, `--page` 1–20, default 1, 10 rows per request)
- `alarm-rules`
- `alarm-config-catalog`
- `alarm-summary` (`--chart trigger|count`)
- `apm-profiles`

## Business system, application and request

- `performance-error-series`
- `performance-throughput-series`
- `recent-requests` (`--ranking response|error|throughput`)
- `application-instances`
- `application-info`
- `request-info`
- `action-charts` (`--chart request_trace_type|response_time_breakdown|throughput_diagram`)
- `apdex-series`
- `health-windows`
- `health-level-statistics`
- `external-calls`
- `external-traces` (component or exact dependency, `--page` 1–20, `--page-size` 1–50, default 20)
- `error-smart-actions`
- `error-smart-exceptions`
- `error-traces` (`--error-name` exact signature)
- `trace-locate`

## Alarm continuation

- `alarm-detail`
- `alarm-metric-series`

## Instance continuation

- `agent-version`
- `instance-agent-check`
- `instance-cpu-chart`
- `jvm-chart` (`--chart heap|gc|threads|session`)

## Exact Trace / Call Tree continuation

- `trace-snapshot-info`
- `trace-logs`
- `trace-sql-info`
- `trace-exceptions`
- `trace-stack`

Trace SQL, exceptions and stack require an exact `trace_tree_node` carrying `bizSystemId + treeId + traceId + queryTimestamp`. The CLI never guesses a node or traverses a tree automatically. `trace-locate` requires an `error_trace` item; it does not accept a naked trace GUID.

For parser-level options and the current generated list, run `tingyun source --help` and `tingyun source <command> --help`.

## v1.3 录制验证的单请求调查

所有命令要求 `--from`、`--time-context`。一次只读一页，沿 `can` 选择下一项。

- `interface-list` 支持 `--action-name`、`--sort-field response`、`--sort-direction ASC|DESC`，最多保留 1000 行。选择 IF 接口后可查 `action-decompose`、`action-response-quantile`（原样保留服务端的分位名，本次为 P50/P80/P95/P99）。
- `trace-search` 支持 `--action-type TX|IF|BG`、`--trace-status 2`、`--timeframe 500-5000`、`--request-id`、`--page` 1–20、`--page-size` 1–50（默认 15）、`--sort-field timestamp`、`--sort-direction asc|desc`。本批只观察到状态码 2，不推断其含义或其他编码。DubboProvider TX,IF 默认带 IF。结果为 trace，可接 inspect_call_tree、trace-snapshot-info 和 trace-logs。
- `app-components` 的 External 行可查 external-calls、external-traces、`external-response-chart`、`external-time-percentage`。选择 external-calls 的对端后，external-traces 自动绑定 opName。
- `biz-overview` 返回业务系统计数和直方图。应用级查询包括 `app-callers`、`app-callees`、`app-events`、`app-problems` 和 `app-problem-detail`。后两项仅展示听云平台信号，详情录制只有空列表。
- `error-impact-detail`、`error-messages`、`error-trend` 继承 error-smart-exceptions 的原始错误名、级别和模式。业务系统入口需 `--error-name` 明文类名，限定 EX / Code Exception。影响分布的 percent、tracePercent 保留原始比例，不显示用户标识。
