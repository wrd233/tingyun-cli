# Storage Consolidation Decision

## Decision summary

- `run-meta.json`: implemented as inflight-only metadata. `begin_run` writes it under `.inflight`; both normal finalize and stale freeze remove it before publishing the immutable Run. Readers remain compatible with old finalized Runs that contain the file.
- `manifest.json + coverage.json + preflight.json`: `DEFERRED_TO_STORAGE_V2`.
- Raw request/response/error physical layout: `DEFERRED_TO_STORAGE_V2`; unchanged in this pass.
- Domain Evidence files: remain separate by design.

## Control-plane dependency graph

```text
preflight.json
  -> frozen requested intent / safety / expected logical request count

manifest.json
  -> CLI receipt entry
  -> Run/Item navigation
  -> Evidence Composition Run reader
  -> System Model Run reader
  -> sanitized export
  -> schemas/tests/historical fixtures
  -> coverage_ref

coverage.json
  -> PARTIAL and per-step attempt semantics
  -> Agent deep audit
  -> sanitized export
  -> tests and old Run compatibility
```

The three documents have different lifecycle responsibilities. Merging them now would touch command finalization, interrupted/blocked Run generation, Composition, System Model, exporter, fixtures, schemas and compatibility readers. The immediate user benefit is already delivered by `run show`, which provides one bounded local control-plane view without rewriting immutable storage.

## Estimated benefit and migration risk

Removing two files from each finalized Run saves a small fixed filesystem count, but not Raw/Evidence volume and not Agent navigation work after `run show`. Migration risk is high because path-based integrity checks and historical Runs treat the current refs as durable contracts. The benefit/risk ratio is therefore insufficient for this non-breaking pass.

## Storage v2 prerequisites

1. Versioned final-control-plane schema with embedded preflight and coverage sections.
2. Dual-layout readers for CLI navigation, Composition, System Model and export.
3. Fixture corpus containing SUCCESS, PARTIAL, BLOCKED, INTERRUPTED, retry and auth-replay Runs in both layouts.
4. Explicit hash/path migration rules without rewriting old Runs.
5. Golden Chain, export and byte-stability regression proof.

## Raw layout decision

Per-attempt `request-*.json`, `response-*.json` and `error-*.json` remain unchanged. JSONL consolidation would alter `derived_from`, attempt refs, schemas, export and old Run compatibility for little navigation benefit. It is not a prerequisite for zero-friction UX and must not be coupled to control-plane v2.
