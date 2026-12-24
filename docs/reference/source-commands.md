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
- `external-traces`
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
