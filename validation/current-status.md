# Current Validation Status

- Runtime version: `1.2.0`.
- Current implementation: 388 tests PASS on 2026-12-24 (355 at f233b6c), including Registry-authorized and Manifest-authoritative Source execution, Core output-driven E2E, four connected Advanced graph E2Es, preflight budget consistency, ranking-lineage safety, projection redaction, bounded-option errors, path safety, and compatibility.
- Core Golden Path: Live-validated only for the recorded targets, windows and runtime versions in the historical ledgers.
- Advanced Source: promoted per capability from protocol/capture/live evidence; not collectively Live-Proven.
- Current pass: Node v24.24.0 and dsh 0.3.0-rc.4 PASS in default, managed and isolated Web profile modes with loopback Fake Tingyun. Run `integrations/start-local` for setup and launch, then `dsh web` from a trusted directory. See [gateway and dsh acceptance](gateway-offline.md).
- Historical independent specification and standards reviews: PASS with no remaining P0–P2 findings.
- Protocol research index: maintenance-only generated health is `PASS` with zero recorded issues; it is not a Runtime `status` dependency.

The 2026-12-24 ETMS audit follow-up uses synthetic 24-item alarm and 420-node fixtures, exact metric replay through FakeTransport, bounded gateway inputs, and loopback capture with a new API prefix and reflected secret checks. No additional production requests were made. The observed requestType and empty error-ranking gaps remain open.

Historical evidence is archived under `docs/history/validation/`, including the 2026-08-04 four-chain canary ledger and 2026-08-05 source batch ledger. Historical reports are proof records, not current Runtime contracts.

Current terminal gates: Transition reference drift PASS, Research drift PASS, protocol consistency PASS, 7 JSON schemas parse, compileall PASS, Markdown local links PASS, and `git diff --check` PASS. Consolidation details are in `validation/evidence-transition-model-consolidation.md`; the preceding Core consolidation remains documented in `validation/core-consolidation-zero-friction.md`.
