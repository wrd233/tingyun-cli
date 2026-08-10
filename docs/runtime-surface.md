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
- `run show` projects control-plane, bounded Artifact summaries, and bounded Item headers without printing Raw or full datasets.
- `item show` resolves a strict Run-bound item only through Manifest-declared Evidence Artifacts and returns a secret-safe Node View.
- `can` is the Transition subset of the same current Registry projection used by `item show`; it never recommends and never trusts stale persisted action fields.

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
