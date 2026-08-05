# Runtime Surface

## Core Agent Surface

`discover`, three-request `collect`, `inspect candidates`, `investigate_trace`, `inspect_call_tree`, and `sanitized-export`. This is the default mental model and scoped Live-validated Golden Path.

## Advanced Read-only Source Surface

`performance-error-series`, `performance-throughput-series`, `alarm-events`/`alarm-detail`/`alarm-metric-series`, `alarm-rules`, `alarm-config-catalog`, `alarm-summary`, `recent-requests`, `application-instances`, `application-info`, `request-info`, `action-charts`, `agent-version`, `jvm-chart`, `instance-cpu-chart`, `apdex-series`, `health-windows`, `health-level-statistics`, `external-calls`, `external-traces`, `error-smart-actions`, `error-smart-exceptions`, `apm-profiles`, `instance-agent-check`, node-scoped `trace-exceptions`/`trace-stack`/`trace-sql-info`, `trace-snapshot-info`, `trace-logs`, `error-traces`, and `trace-locate`. Each invocation is one fixed READ recipe and one immutable SOURCE Run. Exceptions, stack, and SQL require an exact Call Tree `trace_tree_node` item; trace snapshot and trace logs require an exact Trace item; external traces require an `external_dependency` item with component identity; `error-traces` requires an explicit `error_name` and returns paged error trace rows; `trace-locate` requires an `error_trace` item with `traceGuid`/`timestampTrace` and emits the verified trace-detail URL; no node guessing, automatic loops, or fanout.

`alarm-events` accepts `--event-type 1,4,7` (trigger) or `2,3,5,6` (resolve/recovery). `jvm-chart` accepts `--chart heap|gc|threads|session` and `instance-cpu-chart` reads the CPU series; both require an exact `instance` item so alarm, JVM, CPU, and agent facts bind to the same `instanceId`. `health-windows` returns deterministic health-state windows (begin/end/eventLevel/eventType), not representative traces; representative Trace entry stays with `recent-requests` + `investigate`.

## Local-only Surface

Promotion matrix, Candidate exact matching, trace candidates/selection and sample assessment, Evidence Envelope adaptation, window narrowing/peak, path/error triage, window/instance/call-tree comparison, external candidate analysis, corrections, five workflow plans, and System Model compile/validate/diff. These perform 0 HTTP and create 0 Run.

## Deterministic Evidence Composition Surface

`depth evidence-compile` reads one formal Investigation Manifest and immutable Runs into a new compiled directory. `depth evidence-validate` verifies the product and its hashes. Both perform 0 HTTP, create 0 Run, and do not mutate data-root, `.inflight`, or `runs.jsonl`. They compile evidence and readiness only; report generation is not a runtime surface.

`depth system-model-compile` reads one formal System Model Manifest plus explicit immutable Run refs into a snapshot. `system-model-validate` verifies hashes, endpoints, evidence refs and time semantics; `system-model-diff` reports added, changed and not-observed facts. These reuse existing evidence semantics and never interpret absence as deletion.

## Research-only or rejected

Trace search/list, alarm event-center queries, transaction error analysis/export, component operations with uneven evidence, ambiguous `overview.max`, generic endpoint execution, unbounded scans, and all writes. None enters production safety. Stack is promoted only as the exact-node `trace-stack` recipe; every unbound or fan-out form remains rejected. Protocol verification does not imply Runtime promotion.
