# Local Depth Consolidation Audit

Audit rule: retain a Runtime command only when handing it to an Agent would lose a property that must be deterministic—identity, schema, hash, unit/semantic handling, verified route rendering or exact structural comparison. Compatibility entries are not deleted in this release.

| Capability | Current Surface | Deterministic Value | Agent Can Replace? | Decision | Reason |
|---|---|---:|---:|---|---|
| promotion-matrix | depth | High | No | KEEP OPTIONAL | Exact protocol/runtime qualification is program-owned; not a default workflow concept. |
| trace-candidates | depth | Medium | Yes | DEPRECATE / MOVE | Acquisition already emits normalized candidates; ad-hoc conversion is not needed in the default Runtime. |
| select-trace | depth | Low | Yes | DEPRECATE / MOVE | Slowest/error/newest selection is an investigation choice, not Evidence correctness. |
| narrow-window | depth | Low | Yes | DEPRECATE / MOVE | Choosing the next window is Agent workflow judgment. |
| triage-path | depth | Low | Yes | DEPRECATE / MOVE | Static/API path classification is a small heuristic and not a protocol invariant. |
| locate-peak | depth | Medium | Yes | DEPRECATE / MOVE | It explicitly recommends a peak/window; metric caveats remain in Evidence for the Agent. |
| cluster-errors | depth | Low/Medium | Yes | DEPRECATE / MOVE | Signature grouping and representative selection are candidate analysis. |
| trace-url | depth | High | No | KEEP OPTIONAL | Only verified route rendering may produce an internal navigation URL. |
| compare-windows | depth | High | No | KEEP OPTIONAL | Stable metric/unit delta conversion is deterministic and easy to misapply manually. |
| diff-call-trees | depth | High | No | KEEP OPTIONAL | Exact structural identity and deterministic tree diff are correctness properties. |
| analyze-external | depth | Low | Yes | DEPRECATE / MOVE | Fixed-duration clustering is explicitly a candidate signal, not a Runtime fact or diagnosis. |
| workflow-plan | depth | Low | Yes | DEPRECATE / MOVE | Step choice belongs to Agent + Golden Chain guidance; retaining it as a default concept drifts toward a workflow engine. |
| trace-sample-assess | depth | High | No | KEEP OPTIONAL | Candidate/Trace aggregate semantics are reused by Evidence Composition and must stay consistent. |
| evidence-compile / validate | depth | High | No | KEEP OPTIONAL | Enforces canonical Incident/Window/Run/Item lineage, Raw refs, hashes and deterministic publication. |
| system-model compile / validate / diff | depth | High | No | KEEP OPTIONAL | Enforces byte-stable explicit-Run snapshots, freshness, conflict and non-deletion absence semantics. |

Deprecated commands remain tested and callable, but are hidden from default `depth --help`. Their JSON adds:

```json
{
  "deprecation": {
    "status": "DEPRECATED_COMPATIBILITY_ENTRY",
    "replacement": "...",
    "removal_target": "v2"
  }
}
```

This release does not delete their modules because tests, historical manifests/guides and external callers may still depend on the CLI shapes. New Agent guidance carries the useful investigation knowledge in `docs/golden-chains/`; v2 is the declared removal target, subject to caller evidence and a breaking-release migration note.
