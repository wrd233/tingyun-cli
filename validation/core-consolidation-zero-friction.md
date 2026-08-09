# Core Consolidation & Zero-Friction Validation

Date: 2026-08-10

Checkout baseline: `main` at `0ea8688bb692c041ffd34d2aa697f36d45f59934`

Baseline parity: `HEAD == origin/main` before implementation

Runtime version: `1.2.0`

## Outcome

Status: **PASS / READY FOR REVIEW**.

The pass adds a thin local Run/Evidence navigation surface, strict Typed Evidence Ref, `--from` continuation, doctor-lite status and inflight-only `run-meta.json`; reduces the default Runtime mental model to Acquire / Read-Navigate / Optional Deterministic Local Tools; deprecates investigation-choice depth entries without breaking them; and separates current truth from historical requirements/validation.

No authentication experience, endpoint family, LLM, workflow engine, fan-out, generic endpoint runner, Raw format or domain Evidence layout was added or changed. Actual Tingyun HTTP requests during this pass: **0**.

## Implementation Summary

Added:

- `EvidenceRef(run_id, item_ref)` strict parser and canonical `run/item` serialization.
- `--from` on `collect`, `investigate` and every identity-bound `source`; legacy pair remains compatible and mixing is an argparse error.
- `status`, `run recent`, `run show`, `item show`, and `can` as machine-readable local commands.
- Manifest-declared item resolution, explicit missing/ambiguous reason codes, bounded Artifact summaries and secret-key redaction.
- Four offline zero-friction Golden Chain navigation tests.
- Canonical source reference, Depth audit, Storage v2 decision and current validation status.

Changed:

- `run-meta.json` remains in `.inflight` for owner/stale checks, then is removed after the atomic finalize move. Old finalized Runs containing it remain readable/export-compatible.
- Eight choice/heuristic depth commands emit `DEPRECATED_COMPATIBILITY_ENTRY`; their implementation and tests remain for compatibility.
- README and AGENT now describe three concepts instead of the previous five-layer entry model.
- Historical requirements moved to `docs/history/requirements/`; historical validation moved to `docs/history/validation/`.

Not changed:

- Core Collect request recipe/count, endpoint allowlists, transport, retry/auth replay, action resolver/revalidation, Raw/Normalized schemas, domain Evidence files, Composition semantics, System Model semantics or credentials.
- `manifest.json`, `coverage.json`, and `preflight.json` physical layout.
- Raw per-attempt request/response/error file layout.
- Existing immutable Runs.

## Core Invariants Checklist

| Invariant | Result | Evidence |
|---|---|---|
| Raw-before-Normalized | PASS | Existing runtime tests remain green; focused Core/Source replay included. |
| Immutable Run | PASS | Local navigation is read-only; finalization only removes inflight lifecycle metadata before publication completes. |
| FAILED != EMPTY | PASS | Full suite plus Golden Chain EMPTY tests remain green; navigation projects status without reinterpretation. |
| source_run_id + item_ref lineage | PASS | Typed Ref immediately normalizes to the same pair; bare item/naked IDs rejected. |
| action identity revalidation | PASS | `commands.py` execution path unchanged; `--from` reaches existing validator. |
| Core Collect logical request count = 3 | PASS | Core execution code unchanged; contract suite green. |
| Advanced Source bounded one-recipe semantics | PASS | Source builders/executor unchanged; focused Source runtime replay green. |
| no generic endpoint executor | PASS | No endpoint surface changes; protocol consistency PASS. |
| no automatic fan-out | PASS | No loop/orchestration changes; exact-node tests green. |
| old Run readable | PASS | Old manifest/coverage/preflight/item/run-meta layouts covered by navigation and existing fixtures. |
| sanitized export compatible | PASS | Export suite green; old `run-meta.json` remains an allowed optional input. |
| System Model semantics preserved | PASS | Deterministic compile/validate/diff tests green, including `NOT_OBSERVED_IN_AFTER_INPUTS`. |

## UX Before / After

Before:

```text
discover receipt
-> open manifest.json
-> open coverage.json
-> locate evidence/targets.json
-> copy source_run_id
-> copy item_ref
-> collect
-> open manifest + coverage + candidates
-> copy source_run_id + item_ref
-> investigate
```

After:

```text
discover
-> run show <run>
-> item show --from <run/item>
-> collect --from <run/item> --time-context last_60m
-> run show <run>
-> can --from <run/item>
-> investigate --from <run/item> --action investigate_trace
```

Actual synthetic CLI projection used for validation:

```json
{"command":"run show","status":"SUCCESS","run":{"run_type":"COLLECT","overall":"SUCCESS","live_request_count":3},"artifacts":[{"name":"candidates","status":"SUCCESS","evidence_ref":"evidence/candidates.json","item_count":1}],"actual_request_count":0}
{"command":"can","status":"SUCCESS","ref":"run-20260809T162918-346749000/item-0001","can":[{"action":"investigate_trace","surface":"CORE_LIVE","logical_request_budget":1,"input":{"from":"run-20260809T162918-346749000/item-0001"}}],"actual_request_count":0}
```

The finalized synthetic Run contained only:

```text
manifest.json
preflight.json
coverage.json
evidence/candidates.json
```

There was no `run-meta.json`.

## Complexity Before / After

| Metric | Before | After | Interpretation |
|---|---:|---:|---|
| Top-level CLI namespaces | 7 | 11 | Four thin navigation namespaces are added; conceptual groups still fall from 5 to 3. |
| Default Agent concepts | 5 | 3 | Core/Advanced/Depth/Workflow/Composition-Model -> Acquire/Read-Navigate/Optional Determinism. |
| Depth commands | 18 | 18 | 8 are deprecated compatibility entries; 10 deterministic entries remain Optional. |
| Default Agent reading path | 3 docs | 2 docs | README overview + AGENT contract; runtime detail is on demand. |
| README lines | 224 | 98 | Advanced command inventory moved to generated/standalone reference. |
| AGENT lines | 111 | 66 | Architecture duplication removed; operating rules retained. |
| Typical continuation field copies | 4 | 2 Typed Ref copies | Two separate fields per hop become one bound ref per hop. |
| Internal control files opened for normal Run navigation | 2+ | 0 | `run show` projects manifest/coverage/Artifact state. |
| Typical successful 3-request Collect files | 14 | 13 | Only finalized `run-meta.json` is removed; Raw/Evidence remain. |
| Major CLI/core module LOC | 3,688 | 4,203 | +515 for strict navigation/compatibility; no framework, registry, DB or transport change. |
| Tests | 270 | 295 | +25 acceptance/regression cases. |

The namespace and LOC metrics rise because the goal explicitly requires five new local views and compatibility handling. The added code is isolated in `refs.py` and `local_navigation.py`; server/runtime acquisition modules remain unchanged. User cognitive work, document duplication, field copying and finalized lifecycle files all decline.

## Depth Audit Summary

Keep Optional: promotion matrix, trace URL, compare windows, diff call trees, Trace sample assessment, Evidence compile/validate, System Model compile/validate/diff.

Deprecate/Move to Agent guidance: trace candidates conversion, select trace, narrow window, triage path, locate peak, cluster errors, analyze external and workflow plan.

No command is removed in this non-breaking release. The full row-by-row matrix and caller rationale are in `docs/optional/local-depth-audit.md`.

## Storage Decision Record

- `run-meta.json`: inflight-only for new Runs; deleted after atomic move; stale recovery and active-owner checks preserved; old finalized files tolerated.
- Manifest/Coverage/Preflight consolidation: **DEFERRED_TO_STORAGE_V2** because Composition, System Model, exporter, tests, schemas and old Runs depend on path-level contracts. `run show` delivers the UX benefit without immutable migration risk.
- Raw JSONL consolidation: **DEFERRED_TO_STORAGE_V2** because it would alter `derived_from`, attempt refs, schemas and export.
- Domain Evidence: unchanged and intentionally separate.

Dependency graph, expected benefit, migration risk and prerequisites are in `docs/optional/storage-v2-decision.md`.

## Validation Report

| Gate | Result |
|---|---|
| Baseline full suite | PASS — 270 tests |
| Final full suite | PASS — 295 tests |
| Focused Composition/System Model/Core/Source replay | PASS — 94 tests |
| Four zero-friction Golden Chain navigation regressions | PASS — 4 tests |
| Research generated-index drift | PASS — empty drift, health PASS |
| Protocol consistency | PASS |
| Seven JSON schemas parse | PASS |
| Python compileall | PASS |
| Markdown relative links | PASS — 0 missing |
| `git diff --check` | PASS |
| CLI help / `--from` smoke | PASS |
| Local secret-redaction/status smoke | PASS |
| New Tingyun HTTP requests | 0 |

The four chain regressions cover business-system Candidate continuation, alarm-event-to-detail gating, exact Trace tree-node depth actions and exact instance JVM/CPU/agent actions. Existing fixture suites retain request shape, Raw provenance, EMPTY/FAILED, identity blocking and normalized evidence proof.

No Live canary was run: this pass changes local navigation/document/storage lifecycle and the offline evidence was sufficient; issuing Tingyun requests would not validate the 0-HTTP commands and would add unnecessary platform load.
