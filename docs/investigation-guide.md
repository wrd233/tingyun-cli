# Investigation Guide

Start with the Core Golden Path. Read Manifest and Coverage before artifacts, and preserve successful siblings in PARTIAL Runs.

Use one Advanced Source recipe only when Core Evidence identifies the exact next question. Never type naked IDs when an Evidence Item is available. Treat source list completeness as bounded unless total coverage is explicit.

For an exception branch, inspect Trace Detail first, then Call Tree. Select a `trace_tree_node` item emitted by Call Tree and run `source trace-exceptions` and, only when the explicit node stack is needed, `source trace-stack` on that exact item. Both requests are bound to Call Tree treeId plus Trace Detail traceId, bizSystemId, queryTimestamp, and the selected time context. A plain Trace item is intentionally insufficient, and the CLI never traverses all nodes.

Read the current `transitions` / `blocked_transitions` from `item show` or `can` before execution. `CORE_LIVE` and `ADVANCED_READ_ONLY` each create one immutable Run and state their logical request budget. Local views and Optional deterministic tools mean 0 HTTP/0 Run. No Transition Contract is a workflow engine. A blocked transition names the missing identity or unproven lineage; do not guess around it. The generated inventory is `docs/reference/transitions.md`.

Use retained deterministic comparisons only on existing Evidence. The former selection/window/triage/clustering/external-analysis/workflow-plan `depth` entries remain callable solely for compatibility, are hidden from default help, and target removal in v2; their output is local analysis, not a new fact acquisition or diagnosis.

Five workflow plans are available: `slow_transaction`, `external_dependency_timeout`, `instance_anomaly`, `transaction_error`, and `alarm_to_trace`. Plans do not execute. A `RESEARCH_ONLY` step is an honest optional gap, not an executable promise.

For an alarm-led investigation, bind the external Seed to an exact historical Window, run Core Collect, and use `inspect candidates match`. Execute only an EXACT/eligible identity; retain STRONG match basis for review, and never auto-execute WEAK. Verify the Trace target independently, then run `trace-sample-assess` before following a target-correct Trace to its Call Tree.

For an unresolved Dubbo/interface Candidate, start from a verified parent Web transaction and inspect its target-correct Trace/Call Tree. Do not translate `DubboProvider + TX,IF` into `TX` or `IF` without direct proof, and do not auto-execute the parent-first guidance.

The Protocol also records a verified trace-search/list path whose selected overview `id` enters Trace Detail as traceId. It is not a Runtime command and does not prove the direct Dubbo actionType resolver. Likewise, observed page URLs are not stable links until reload, new-tab, and cross-session verification succeeds.

After evidence acquisition, write an explicit Investigation Manifest and run `evidence-compile`, followed by `evidence-validate`. Treat compiler `FAILED` and validator `FAIL` as evidence-integrity outcomes to repair, not as partial reports. The compiler never performs same-name joins, generates an RCA, or chooses another Live request.

Use System Model only when the question crosses investigation boundaries: “what objects and runtime relations have these explicit Runs observed, when, with what freshness and coverage?” It is not a replacement for Evidence Composition. Compile/validate a snapshot, then diff two snapshots; treat every `not_observed` result as a coverage statement, never a deletion claim.
