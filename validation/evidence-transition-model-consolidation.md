# Evidence Transition Model Consolidation Report

Date: 2026-08-10
Baseline: `16cd8bef4a0d741f0ae07d2ad5520db9a87ba998` on `codex/core-consolidation-zero-friction`
Runtime version: `1.2.0`
Transition contract version: `1`

## Outcome

Status: **READY — ENGINEERING AND INDEPENDENT REVIEW PASS**.

The Runtime now implements `Immutable Evidence + Current Verified Transition Projection`. One plain-Python Registry describes the executable Evidence graph; old Run facts remain immutable; local views evaluate current capabilities at read time; live execution reuses the same projection before its existing identity, auth, transport, retry, Raw, and Run machinery.

No authentication flow, endpoint family, generic executor, automatic fan-out, workflow engine, LLM, write operation, or cache database was added. Actual Tingyun HTTP requests made by this pass: **0**.

## Implementation summary

- `transitions.py` owns `TransitionSpec`, explicit kind policies, Source command/runtime mapping, the Registry, and evaluation. It retains the mature trace semantic resolver instead of replacing Live-validated predicates.
- `action_contracts.py` is now a compatibility adapter derived from the Registry. Stored `available_actions/action_contracts/action_blockers` remain readable but do not authorize current execution.
- New generated Transition invocations contain only `input.from`. The old `source_run_id + source_item_ref` CLI pair is still accepted and cannot be mixed with `--from`.
- `item_catalog.py` reads only one Run and its Manifest-declared normalized `evidence/` artifacts. Preview is capped at 10; path traversal, symlink escape, missing items, and duplicate refs fail closed.
- `run show` includes bounded Item headers; `item show` is a redacted, bounded Node View separating identity, display, facts, lineage, time, and navigation; `can` returns the identical Transition projection without the Node facts.
- `run recent` adds index-only run-type/status/since/limit filters. `status` no longer depends on or displays the Research Index.
- Deprecated heuristic `depth` commands remain callable, are hidden from default help, emit compatibility metadata, and declare `removal_target: v2`.
- `docs/reference/transitions.md` is generated from the Registry and checked for drift.

## Transition inventory

The generated row-per-transition contract, including exact identity, user parameters, commands, predicates, and budgets, is [`docs/reference/transitions.md`](../docs/reference/transitions.md). This matrix includes every mature Item kind and producer.

| Evidence kind | Producer | Transition(s) | Surface / budget | Status |
| --- | --- | --- | --- | --- |
| `business_system_candidate` | Core `discover` | `collect`; 7 business-scoped bounded source transitions | Core / 3; Advanced / 1 each | AVAILABLE with bizSystemId; otherwise BLOCKED |
| `candidate` | Core Collect; `recent-requests` | `investigate_trace`; 15 bounded Candidate source transitions | Core / 1; Advanced / 1 each | Identity/predicate conditional |
| `trace` | Core `investigate_trace` | `inspect_call_tree`; snapshot; logs | Core / 1; Advanced / 1 | Identity conditional |
| `trace_locate` | `source trace-locate` | `inspect_call_tree`; snapshot; logs | Core / 1; Advanced / 1 | Identity conditional |
| `trace_tree_node` | Core `inspect_call_tree` | exceptions; stack; SQL | Advanced / 1 each | Exact node identity conditional |
| `error_trace` | `source error-traces` | `source_trace_locate` | Advanced / 1 | Identity conditional |
| `instance` | `source application-instances` | agent version; CPU chart; JVM chart | Advanced / 1 each | Exact instance identity conditional |
| `external_dependency` | `source external-calls` | `source_external_traces` | Advanced / 1 | BLOCKED unless componentName is proven |
| `alarm_event` | global `source alarm-events` | `source_alarm_detail` | Advanced / 1 | alarmEventId conditional |
| `alarm_detail` | `source alarm-detail` | metric series; application instances; direct Trace blocker | Advanced / 1; Core / 1 blocked | Metric/app conditional; direct Trace requires Candidate |
| `metric_series_point` | performance/alarm metric sources | none | none | EVIDENCE_ONLY |
| `jvm_chart` | `source jvm-chart` | none | none | EVIDENCE_ONLY |
| `application_info` | `source application-info` | none | none | EVIDENCE_ONLY |
| `agent_version` | `source agent-version` | none | none | EVIDENCE_ONLY |
| `instance_cpu_chart` | `source instance-cpu-chart` | none | none | EVIDENCE_ONLY |
| `health_window` | `source health-windows` | none | none | EVIDENCE_ONLY |
| `trace_sql` | `source trace-sql-info` | none | none | EVIDENCE_ONLY |
| `trace_snapshot_span` | `source trace-snapshot-info` | none | none | EVIDENCE_ONLY |
| `trace_exception` | `source trace-exceptions` | none | none | EVIDENCE_ONLY |
| `trace_stack` | `source trace-stack` | none | none | EVIDENCE_ONLY |
| `alarm_rules` | global `source alarm-rules` | none | none | EVIDENCE_ONLY |
| `alarm_target_group` | global `source alarm-config-catalog` | none | none | EVIDENCE_ONLY |
| `external_traces` | `source external-traces` | none | none | EVIDENCE_ONLY |
| `error_smart_actions` | `source error-smart-actions` | none | none | EVIDENCE_ONLY |
| `error_smart_exceptions` | `source error-smart-exceptions` | none | none | EVIDENCE_ONLY |
| `trace_logs` | `source trace-logs` | none | none | EVIDENCE_ONLY |
| `request_info` | `source request-info` | none | none | EVIDENCE_ONLY |
| `action_chart` | `source action-charts` | none | none | EVIDENCE_ONLY |
| `apdex_series` | `source apdex-series` | none | none | EVIDENCE_ONLY |
| `apm_profiles` | global `source apm-profiles` | none | none | EVIDENCE_ONLY |
| `instance_agent_check` | `source instance-agent-check` | none | none | EVIDENCE_ONLY |
| `health_level_statistics` | `source health-level-statistics` | none | none | EVIDENCE_ONLY |
| `alarm_summary` | global `source alarm-summary` | none | none | EVIDENCE_ONLY |

Inventory totals: **33 explicit mature kinds**, **10 HAS_TRANSITIONS**, **23 EVIDENCE_ONLY**, **42 Transition specs**, **5 Core edges**, and **37 Advanced read-only edges**. There are currently no kinds whose correct semantic policy is `TERMINAL`; leaf observations are intentionally classified as `EVIDENCE_ONLY`.

## Graph integrity report

| Invariant | Result | Evidence |
| --- | --- | --- |
| Every transition consumes a known kind | PASS | `test_every_transition_consumes_known_kind_and_maps_real_runtime_contract` |
| Every continuation kind has explicit policy | PASS | 33-kind classification test and generated reference |
| Every invocation maps a real command | PASS | all 42 canonical invocations parser-roundtrip |
| Every Source transition maps a real capability | PASS | parser mapping plus source capability lookup |
| Request budgets are consistent | PASS | Core and connected Advanced E2E compare projected budgets with actual preflight recipes; production preflight reads Registry budgets |
| Identity requirements match runtime preflight | PASS | every AVAILABLE edge reaches auth preflight, never identity rejection |
| No orphan Runtime transition | PASS | unique `(kind, transition_id)`, real parser/runtime mapping, and complete identity-bound Source coverage |
| Business-system first hop is present | PASS | `business_system_candidate -> collect` projection and Core E2E |
| Canonical output contains no old dual ref | PASS | Registry, adapter, source-normalization, parser and serialization tests |
| Ambiguous refs and unsafe paths fail closed | PASS | shared execution/view duplicate rejection plus Artifact/Coverage traversal and symlink escape regressions |

### Dead-contract audit resolution

- The handwritten kind/action ledger was removed; `action_contracts.py` is a Registry adapter.
- Duplicate Item parsing/display/redaction logic was replaced by Item Catalog plus shared projection helpers.
- Global bounded seed commands remain deliberately outside the Item graph; they are not fake Transitions.
- Deprecated heuristic Depth parsers remain only for compatibility and no longer pollute default help.
- Historical persisted actions remain data compatibility only; no Runtime view or live preflight consumes them as authority.
- Every identity-bound Source execution is authorized by the Registry before capability-specific request construction. An unregistered `(kind, capability)` fails before auth/HTTP.
- Every Registry edge maps a parser and runtime validator; the invariant suite found no orphan Transition or identity-bound Source outside the graph.

## Core closure demo

`test_fake_core_golden_path_uses_execution_result_end_to_end` executes the acquisition steps with deterministic fixture transports and invokes the public CLI for every navigation step. Representative outputs are:

```text
discover receipt
run show -> preview ref=run-.../item-0001, transition_ids includes collect, actual_request_count=0
can      -> transitions includes collect, invocation.input.from=run-.../item-0001, actual_request_count=0
collect --from ... --time-context last_30m
run show -> candidates preview includes investigate_trace, actual_request_count=0
can      -> transitions includes investigate_trace, actual_request_count=0
investigate --from ... --action investigate_trace
run show -> trace preview includes inspect_call_tree, actual_request_count=0
can      -> transitions includes inspect_call_tree, actual_request_count=0
```

The Agent discovers every hop from Receipts and local CLI output; the test never reads Evidence directly to choose a continuation. The fixture chain also executes `inspect_call_tree` to prove the projected final edge is live-runtime reachable.

## Advanced closure demo

| Graph path | Connected E2E proof | Fixture requests |
| --- | --- | ---: |
| instance -> JVM | `test_instance_to_jvm_consumes_each_projected_edge` | 1 per selected edge |
| alarm event -> detail -> metric | `test_alarm_event_to_detail_to_metric_consumes_each_projected_edge` | 1 per selected edge |
| trace tree node -> stack | `test_trace_to_call_tree_node_to_stack_consumes_each_projected_edge` | 1 per selected edge |
| error trace -> trace locate | `test_error_trace_to_locate_consumes_each_projected_edge` | 1 per selected edge |

All four are bounded, serial, exact-identity recipes. The Registry does not select an instance, chart, alarm, node, error signature, or next edge.

## Compatibility report

| Compatibility surface | Result |
| --- | --- |
| Old Runs without action fields | PASS — current transitions appear dynamically |
| Old persisted action contracts | PASS — still readable; ignored as current authority |
| Old CLI source ref pair | PASS — accepted; mixing with `--from` rejected |
| Old depth commands | PASS — callable and tested; hidden/deprecated through v1.x; v2 removal target |
| Old sanitized export behavior | PASS — remains identity-sanitized/non-executable and now strips both legacy and current transition fields |
| Old finalized `run-meta.json` | PASS — readable; new finalized Runs remain inflight-meta-free |
| Stored Run/Evidence schema v1 | PASS — unchanged; local Run/Item/Can projection advances to schema v2 |

## Request safety report

| Operation | Actual HTTP | Run/index mutation |
| --- | ---: | --- |
| `run show` | 0 | none |
| `item show` | 0 | none |
| `can` | 0 | none |
| Registry evaluation | 0 | none |
| `run recent` filters | 0 | none; index-only read |

The Core fixture regression records 6 deterministic transport requests: Discover 1, Collect 3, Trace Detail 1, and Call Tree 1. Advanced fixture regressions remain one logical request per selected edge. These are fake transports, not Tingyun traffic. No Live regression was run because this pass changes the local capability projection and running a canary would not validate its 0-HTTP contract; actual Tingyun request count is **0**.

Raw-before-Normalized, per-attempt Raw refs, immutable finalize, retry/auth replay accounting, FAILED/EMPTY/PARTIAL distinctions, request pacing, and existing live-lock behavior remain covered by the full Runtime suite.

## Redaction and boundedness

- Local projection removes nested Authorization, Cookie, Set-Cookie, token, API key, password, secret, Bearer, and Basic credential forms.
- `run show` emits at most 10 Item headers per Artifact and never emits full facts.
- `item show` bounds mapping width, recursion depth, list previews, and long strings while preserving exact required identity fields needed for comprehension.
- Sanitized export removes identity, URL, raw response, legacy actions, current transitions, and executable typed refs.
- Item Catalog scans one explicitly named Run and only Manifest declarations; it creates no cache, SQLite database, or second index.

## Before / after mental model

Before:

```text
Run -> Manifest/Coverage -> Artifact -> Candidate -> persisted Available Actions
    -> Action Contract / Source Contract -> remembered Golden Path / Depth namespace
```

After:

```text
Run
  -> Evidence Item (immutable facts)
  -> current verified Transition (Runtime projection)
  -> Run

Optional deterministic local tools remain separate.
```

The CLI still does not rank or recommend Transitions. It exposes legal bounded edges; the Agent retains question selection, stopping judgment, and interpretation.

## Verification gates

| Gate | Result |
| --- | --- |
| Baseline full suite | PASS — 295 tests |
| Final full suite | PASS — 341 tests |
| Independent specification and standards review | PASS — no remaining P0–P2 findings |
| Transition reference drift | PASS |
| Research generated-view drift/health | PASS — no drift, no issues |
| Protocol consistency | PASS |
| Seven JSON schemas parse | PASS |
| Python compileall | PASS |
| Markdown relative links | PASS |
| `git diff --check` | PASS |
| New Tingyun HTTP requests | 0 |

The pre-implementation inventory and dead-contract analysis is preserved in [`evidence-transition-model-audit.md`](evidence-transition-model-audit.md).
