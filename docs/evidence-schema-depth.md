# Investigation Depth Evidence Schema

Depth schemas are bounded additions, not a universal Evidence ontology.

- Metric semantic status is one of `VERIFIED`, `AMBIGUOUS`, `UNKNOWN`.
- A duration is named `duration_ms` only when the input unit is verified as ms; otherwise raw field/value/unit are retained without a normalized value.
- Scope is explicit (`business_system`, `application`, `instance`, `transaction`, `trace`, `trace_node`, `alarm`, `external_dependency`) and is never inferred from a nearby name.
- Selection records strategy, ordering, filters, tie behavior, candidate count, source dataset, and rank; it never stores chain-of-thought.
- Local comparison/narrowing/diff results preserve supplied Run/Item/Raw refs and exact timestamps.
- Correction records supersede derived artifacts without editing old Runs.
- SOURCE Items point `source_run_id` to their current SOURCE Run and use `source_refs` for Raw provenance.

Completeness uses `FULL` only when an observed total is covered; otherwise `BOUNDED` or `UNKNOWN`. `overview.max` stays UNKNOWN and fixed-duration clusters stay candidate signals.

## v1.1 evidence identity

- Candidate evidence preserves labels and exact wire identity while adding conservative `semantic_kind` and explicit action resolution.
- Composite `requestType` is a wire label, not semantic identity. The resolver requires both semantic kind and the exact label.
- Exception signals are `THROWN_EXCEPTION`, `LOGGED_ERROR_EVENT`, `ERROR_FLAG_FALSE_LOG_EVENT`, or `UNKNOWN_EXCEPTION_SIGNAL`; Candidate exception counts remain semantically unknown.
- A `trace_tree_node` item is emitted only when Call Tree provides an exact node ID and its source Trace Detail item provides traceId, bizSystemId, and queryTimestamp. It is the sole Runtime identity accepted by the node-scoped exception Source; actionGuid/applicationId/actionType are not substitutes.
- Evidence Envelope adapters expose Candidate rows, performance windows, exception events, and recursive Call Trees to existing bounded primitives without editing the source artifact.
- Compiled evidence uses Manifest binding identity, never same-name lookup. Deep spans retain node ID, parent, depth, total/exclusive time, type/name, and evidence ref.
- Only `LIVE_OBSERVED` and `DERIVED_FROM_VERIFIED_ROUTE` links propagate as verified navigation.

## v1.2 transition and model contracts

- Current continuation is a dynamic Runtime projection, not immutable Evidence state. The Registry declares exact consumed kind, identity, parameters, surface, command and logical request budget; generated invocations use only `from`.
- `available_actions`, `action_contracts`, and `action_blockers` remain readable compatibility fields. New compatibility serialization is Registry-derived, while `run show`, `item show`, `can`, and execution preflight ignore stale declarations and compute current Transitions.
- Alarm details expose metric-series continuation only with complete metric identity. Their transaction target does not inherit Candidate `requestType`; the direct Trace jump remains `TRACE_CANDIDATE_REQUIRED`.
- Exact `trace_tree_node` items expose node-scoped exception, stack and SQL transitions. Ordinary Trace items never inherit these transitions.
- System Model entities and relations reuse Run/Artifact/Item/Raw refs. Stable ownership observations and windowed runtime observations are distinct; every runtime relation has a time context.
