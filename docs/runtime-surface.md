# Canonical Runtime Surface

This file is the canonical high-level Runtime inventory. Endpoint details live in `research/protocol/`; Agent sequencing lives in `AGENT.md` and `docs/golden-chains/`.

## 1. Acquire

`discover`, `collect`, `investigate`, and `source` are the only server-reading namespaces. They create immutable Runs, preserve Raw-before-Normalized provenance, and use the existing safety, pacing, retry, auth replay and request-budget contracts.

- Core Golden Path: `discover -> collect (3 logical requests) -> investigate_trace -> inspect_call_tree`.
- Advanced Source: one explicit fixed READ recipe, one logical request, one SOURCE Run.
- Continuation identity: `source_run_id + source_item_ref`, preferably serialized as strict `--from run-id/item-ref`.
- No generic endpoint executor, fan-out, workflow execution, identity guessing or WRITE path.

## 2. Read / Navigate

`status`, `run recent`, `run show`, `item show`, `can`, `inspect candidates`, and `sanitized-export` are local views/tools. They perform 0 HTTP and create 0 Run. Navigation commands do not write `runs.jsonl`, create `.inflight`, read auth values, mutate Runs, or freeze stale inflight work.

- `run recent` uses the append-only index, accepts bounded `run-type/status/since/limit` filters, and tolerates malformed/old entries.
- `run show` projects stable `created_at` from the Run manifest or append-only index, plus bounded Artifact summaries and Item headers without printing Raw or full datasets.
- `item show` resolves a strict Run-bound item only through Manifest-declared Evidence Artifacts and returns a secret-safe Node View.
- Every `inspect candidates` mode adapts legacy candidate data to schema v2 Items with canonical ref, kind, identity, display, Evidence source and verified navigation; missing, malformed or unsafe Candidate Evidence returns a local machine error.
- `requested_time_context` is the requested query window; `observed_time` is the entity/sample time recorded by Evidence. The compatibility `time_context` field retains requested-window meaning.
- Navigation is machine-readable: verified routes return `AVAILABLE`; absent verification returns `NOT_AVAILABLE` with a reason and never leaks an unverified URL.
- Safe legacy non-`run-*` Run IDs remain readable, while absolute paths, separators, traversal and symlink escapes remain rejected.
- `can` is the Transition subset of the same current Registry projection used by `item show`; it never recommends and never trusts stale persisted action fields.

Call Tree normalized Items retain current-Run node ownership, exact wire identity, parent/child IDs, verified display facts, and timing from `nodeMap`: `totalTime` and `exclTime` are milliseconds, while `exclRatio` is percent. Existing Capture evidence confirmed the millisecond interpretation against trace node start/end deltas. Trace children carry the parent `trace_sample_ref`; explicit local sorting orders measured values without inferring bottlenecks.

Local previews accept nonnegative offset and 1–20 items per Artifact. The default Item view lists executable IDs and a blocked count. Use `can` or `item show --with-transitions` for details. Live receipts include per-Artifact status, count and reason.

Alarm event pages are explicit, bounded to 1–20 with 10 rows per request. Application targets `$$sapp` and `$$application` supply missing application identity. New alarm detail Evidence stores event groups once within the declaring Artifact. Metric requests resolve that group through the selected Item. Inline legacy identities remain readable. Only `action_error_ratio` detail values use `RATIO_0_TO_1`. Other scales are `RAW_UNSPECIFIED`.

Successful missing/null/empty stack data yields EMPTY with EMPTY_STACK_DATA. Invalid frame shapes remain FAILED. Empty JVM charts yield EMPTY. Error traces preserve all refs and count distinct GUIDs and duplicates. Smart exception NULL placeholders and topology node health -1 become null. External dependencies still require verified componentName. Recent rankings missing requestType remain blocked for Trace. An empty error ranking cannot establish absence of errors.

Bounded Alarm and JVM Node Views expose deterministic summaries rather than full event/point collections. An Alarm instance identity is emitted only for the verified `$$application_instance` target type. JVM summaries preserve metric, unit, requested point window, min/max/average/latest and point count; mixed GC count/time tooltip series remain separate metrics.

## 3. Optional Deterministic Local Tools

These stay outside the default Agent mental model because their value is program-enforced determinism:

- verified Trace URL rendering;
- strict metric/window and Call Tree comparison;
- Trace sample semantic assessment used by Evidence Composition;
- Evidence Composition compile/validate for explicit investigation lineage, hashes and readiness;
- System Model compile/validate/diff for explicit Run-backed snapshots, freshness, conflict and `NOT_OBSERVED_IN_AFTER_INPUTS` semantics;
- protocol/research promotion matrix and schema validation.

All are 0 HTTP and create 0 Run. They do not choose priorities, recommend investigation steps or produce RCA.

## Deprecated compatibility surface

The following `depth` entries remain callable for backward compatibility but are hidden from default help: trace candidate conversion/selection, window narrowing/peak choice, path triage, error clustering, external candidate analysis and workflow plans. Their output includes `DEPRECATED_COMPATIBILITY_ENTRY` and `removal_target: v2`. Decisions and rationale are recorded in `docs/optional/local-depth-audit.md`.

## Research-only or rejected

Trace search/list, generic alarm/event queries, transaction export/write operations, ambiguous `overview.max`, generic endpoint execution, unbounded scans, automatic workflows and all writes remain outside production Runtime. Protocol knowledge does not imply Runtime promotion.
