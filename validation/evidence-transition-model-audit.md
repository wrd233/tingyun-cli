# Evidence Transition Model Pre-Implementation Audit

Date: 2026-08-10

Objective: consolidate the current checkout around `Immutable Evidence + Current Verified Transition Projection` without changing authentication, transport, Raw-before-Normalized, immutable Run, retry/replay, or request-safety contracts.

## Checkout and baseline

- Branch: `codex/core-consolidation-zero-friction`
- HEAD: `16cd8bef4a0d741f0ae07d2ad5520db9a87ba998`
- Upstream branch: `origin/codex/core-consolidation-zero-friction` at the same commit
- `origin/main`: `0ea8688bb692c041ffd34d2aa697f36d45f59934`
- Worktree before this audit: clean
- Import origin: this checkout's `src/tingyun_cli/`
- Baseline: `PYTHONPATH=src python3 -m pytest -q` -> `295 passed`
- Previous consolidation is present locally and must be preserved: strict `EvidenceRef`, `--from`, local `status/run/item/can`, inflight-only `run-meta.json`, historical-doc moves, and deprecated compatibility metadata.

## Current responsibility map

| Concern | Current implementation | Audit result |
|---|---|---|
| Typed identity | `refs.py` | Strict and reusable; keep unchanged. |
| Persisted capability declaration | `action_contracts.py` | One growing `if/elif` ledger; only nine kinds are considered. |
| Source recipes | `source_capabilities.py` | Correct place for HTTP method/path/body recipes; do not move recipes into a Transition registry. |
| Runtime source validation | `commands._source_request_for_capability` | Contains the authoritative identity/kind checks, but is not connected to `can`. |
| Core validation | `commands._validate_collect_inputs` and `_validate_investigate_inputs` | Collect checks kind/identity; investigate still trusts persisted `available_actions`. |
| Item resolution and views | `local_navigation.py` | Manifest-declared and path-safe, but `run show` has no item preview and `item show/can` trust historical action fields. |
| Redaction | `local_navigation._redact_secrets` | Shared only inside local navigation; suitable to extract/reuse for Catalog/Projection. |
| Parser/source names | `cli.py` | Command and capability mappings are hand-maintained separately from Action Contracts. |
| Runtime health | `local_navigation.local_status` | Includes `research/generated/research-index.json`, although normal runtime execution does not depend on it. |
| Deprecated depth | `cli.py` | Execution emits deprecation metadata, but top-level and `depth --help` still expose the entire namespace by default. |

## Mature Evidence Item inventory

`HAS_TRANSITIONS` below means the kind participates in verified continuation, including an explicitly blocked edge. `EVIDENCE_ONLY` means the item is a bounded observation whose lack of outgoing Transition is intentional. No kind is inferred from filenames; these are producer-emitted `kind`/`item_type` values.

| Evidence kind | Producer | Current persisted actions | Audited policy | Notes |
|---|---|---|---|---|
| `business_system_candidate` | Core `discover` targets | none | HAS_TRANSITIONS | Forgotten first hop: must expose `collect`; exact `bizSystemId` also supports selected bounded source continuations. |
| `candidate` | Core Collect and `source recent-requests` | partial | HAS_TRANSITIONS | Main transaction/application continuation node. Several executable source capabilities are currently absent from Action Contracts. |
| `trace` | Core `investigate_trace` | partial | HAS_TRANSITIONS | `inspect_call_tree`, snapshot and logs are mature. |
| `trace_locate` | `source trace-locate` | three actions | HAS_TRANSITIONS | Current projection/runtime mismatch for snapshot and logs must be closed. |
| `trace_tree_node` | Core `inspect_call_tree` | three actions | HAS_TRANSITIONS | Exact-node stack/exception/SQL continuation. |
| `error_trace` | `source error-traces` | `source_trace_locate` | HAS_TRANSITIONS | Exact error-Trace bridge. |
| `instance` | `source application-instances` | three actions | HAS_TRANSITIONS | Exact instance JVM/CPU/agent continuation. |
| `external_dependency` | `source external-calls` | blocked unless exact component identity exists | HAS_TRANSITIONS | Current producer does not prove `componentName`; retain BLOCKED rather than map host/name heuristically. |
| `alarm_event` | Global `source alarm-events` | `source_alarm_detail` | HAS_TRANSITIONS | Exact `alarmEventId` continuation. |
| `alarm_detail` | `source alarm-detail` | metric edge plus blocked Trace edge | HAS_TRANSITIONS | Metric series is executable when metric identity is complete; direct Trace remains blocked until a Candidate exists. |
| `metric_series_point` | performance/alarm metric source | none | EVIDENCE_ONLY | Bounded chart observation. |
| `jvm_chart` | `source jvm-chart` | none | EVIDENCE_ONLY | Terminal chart observation. |
| `application_info` | `source application-info` | none | EVIDENCE_ONLY | Technology/display facts; no new verified edge is required by current Golden Chains. |
| `agent_version` | `source agent-version` | none | EVIDENCE_ONLY | Terminal runtime-version observation. |
| `instance_cpu_chart` | `source instance-cpu-chart` | none | EVIDENCE_ONLY | Terminal chart observation. |
| `health_window` | `source health-windows` | none | EVIDENCE_ONLY | Window observation, not a representative Trace. |
| `trace_sql` | `source trace-sql-info` | none | EVIDENCE_ONLY | Exact-node SQL fact. |
| `trace_snapshot_span` | `source trace-snapshot-info` | none | EVIDENCE_ONLY | Snapshot fact; instance continuation still requires separately verified instance selection. |
| `trace_exception` | `source trace-exceptions` | none | EVIDENCE_ONLY | Exact-node exception fact. |
| `trace_stack` | `source trace-stack` | none | EVIDENCE_ONLY | Exact-node stack fact. |
| `alarm_rules` | Global `source alarm-rules` | none | EVIDENCE_ONLY | Global catalog output. |
| `alarm_target_group` | Global `source alarm-config-catalog` | none | EVIDENCE_ONLY | Global catalog output. |
| `external_traces` | `source external-traces` | none | EVIDENCE_ONLY | Bounded result rows; current identity is insufficient for a promoted Core Trace edge. |
| `error_smart_actions` | `source error-smart-actions` | none | EVIDENCE_ONLY | Candidate evidence, not an automatically executable edge. |
| `error_smart_exceptions` | `source error-smart-exceptions` | none | EVIDENCE_ONLY | Candidate evidence; application identity is not guaranteed. |
| `trace_logs` | `source trace-logs` | none | EVIDENCE_ONLY | Bounded log facts. |
| `request_info` | `source request-info` | none | EVIDENCE_ONLY | Request metadata fact. |
| `action_chart` | `source action-charts` | none | EVIDENCE_ONLY | Terminal chart observation. |
| `apdex_series` | `source apdex-series` | none | EVIDENCE_ONLY | Terminal chart observation. |
| `apm_profiles` | Global `source apm-profiles` | none | EVIDENCE_ONLY | Global configuration facts. |
| `instance_agent_check` | `source instance-agent-check` | none | EVIDENCE_ONLY | Terminal boolean observation. |
| `health_level_statistics` | `source health-level-statistics` | none | EVIDENCE_ONLY | Terminal aggregate observation. |
| `alarm_summary` | Global `source alarm-summary` | none | EVIDENCE_ONLY | Terminal aggregate/chart observation. |

Artifact kinds such as `identity`, `topology`, `performance`, `targets`, `candidates`, `call_tree`, and `instance_context` are containers or non-item Evidence and are not themselves continuation kinds.

## Runtime capability audit

### Global entries

These are bounded acquisition seeds, not Evidence Item Transitions:

- `alarm-events`
- `alarm-rules`
- `alarm-config-catalog`
- `apm-profiles`
- `alarm-summary`

### Existing item transitions represented in Action Contracts

- Core: `investigate_trace`, `inspect_call_tree`
- Alarm: `source_alarm_detail`, `source_alarm_metric_series`
- Candidate/application: `source_application_info`, `source_health_windows`, `source_request_info`, `source_action_chart`
- Trace: `source_trace_snapshot`, `source_trace_logs`
- Error Trace: `source_trace_locate`
- Trace node: `source_trace_exceptions`, `source_trace_stack`, `source_trace_sql`
- Instance: `source_agent_version`, `source_instance_cpu_chart`, `source_jvm_chart`
- External dependency: `source_external_traces`

### Mature item-bound runtime capabilities omitted from current Action Contracts

- `collect`
- `source_performance_error_series`
- `source_performance_throughput_series`
- `source_recent_requests`
- `source_application_instances`
- `source_external_calls`
- `source_apdex_series`
- `source_error_smart_actions`
- `source_error_smart_exceptions`
- `source_instance_agent_check`
- `source_health_level_statistics`
- `source_error_traces`

These omissions explain why a capability can exist in parser/source/runtime/docs but remain undiscoverable from an Evidence Item.

## Contract drift and integrity findings

1. `business_system_candidate -> collect` is executable in Core but absent from `can`.
2. Every available Action Contract emits `source_run_id + source_item_ref`; `can` rewrites that to `from`, so two public invocation representations remain.
3. Every current Action Contract hard-codes budget `1`; Collect cannot be represented and budget truth is not checked against preflight recipes.
4. `can` and `item show` read immutable persisted fields, so old Runs cannot acquire newly promoted current Runtime capabilities.
5. `trace_locate` advertises snapshot/log Transitions, while current source validation rejects both because it requires `kind == trace`.
6. `external_dependency -> external-traces` needs `componentName`; current `external-calls` normalization does not prove it. The correct projection is BLOCKED, not a host/name guess.
7. Source parser, source command mapping, capability allowlist, request builder, Action Contract, docs, and tests each duplicate part of `kind -> capability` truth.
8. No explicit registry classifies zero-transition kinds, so intentional Evidence-only outputs and forgotten contracts are indistinguishable.
9. `run show` reads only Manifest-declared normalized artifacts and is bounded by one Run, but returns count only; it cannot complete `Run -> Item` navigation.
10. `item show` mixes exact identity, friendly values and full item summary; `identity`/`display`/bounded `facts` are not cleanly separated.
11. Local redaction is recursive and key-based but lacks property-style coverage for nested Authorization/Cookie/Bearer/access-token/secret fixtures across all three views.
12. `run recent` has only `--limit`; its index-only implementation is suitable for adding bounded `run_type/status/since` filters.
13. Runtime `status` does not need Research Index to execute; Research health belongs to maintenance tooling.
14. Deprecated choice/heuristic Depth commands emit compatibility metadata but remain visible in default help, so the default mental surface is not yet reduced.

## Golden Chain dependency audit

| Golden Chain | Required continuation visibility | Current result |
|---|---|---|
| Business system understanding | discovery candidate -> collect -> candidate/application source edges -> Trace | FAIL: first hop and several application/source edges are not projected. |
| Alarm to cause | alarm event -> detail -> metric; Candidate -> Trace; instance -> JVM | PARTIAL: main alarm and instance edges exist; app/instance discovery still relies on docs. |
| Slow transaction / Trace deep dive | candidate -> Trace -> call tree -> exact-node stack/exception/SQL | PASS for persisted new Runs; FAIL for old Runs that lack current action fields. |
| Instance runtime | candidate/application -> application-instances -> instance -> JVM/CPU/agent | PARTIAL: instance edges exist; application-instances is not projected. |
| Error Trace bridge | candidate -> error-traces -> error_trace -> trace-locate -> call tree/snapshot/logs | FAIL: error-traces is not projected and trace-locate snapshot/log execution disagrees with `can`. |

The remaining decision points (which Candidate, chart, ranking, window, error name, instance, or node to choose) are legitimate Agent choices and must not be ranked or automated.

## Deprecated Depth and documentation audit

- Keep Optional deterministic tools: promotion matrix, verified Trace URL, strict window/tree comparisons, Trace sample assessment, Evidence compile/validate, System Model compile/validate/diff.
- Deprecated compatibility entries: trace candidate conversion, trace selection, window narrowing, path triage, peak location, error clustering, external candidate analysis, workflow plan.
- Current behavior is callable and machine-deprecated, but help still teaches all entries.
- Required removal policy: compatible through v1.x, remove at v2 / next breaking major.
- README and AGENT already use Acquire / Navigate / Optional tools, but still teach `available_actions/action_contracts` as current truth rather than dynamic Transitions.

## Implementation constraints established by this audit

- Add one plain-Python Transition Registry and evaluator; keep HTTP recipes in their current modules.
- Make current projection the truth for `run show`, `item show`, `can`, and live preflight validation.
- Retain `action_contracts.py` as a compatibility adapter for serialized legacy fields.
- Accept old input pairs, emit only canonical `from` in Transition invocation output.
- Build Item Catalog only from Manifest-declared `evidence/` artifacts, with bounded preview and the existing path-escape/ambiguity protections.
- Do not guess missing identity, especially external component and Trace identity.
- Keep every local projection at 0 HTTP, 0 new Run, and 0 index writes.
- Use system-level invariants and parser roundtrips to prevent future command/capability/budget/identity drift.
