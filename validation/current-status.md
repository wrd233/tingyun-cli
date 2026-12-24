# Current Validation Status

- Runtime version: `1.4.0`.
- Current implementation: 461 tests PASS on 2026-12-24 (388 at 94573d5), including Registry-authorized and Manifest-authoritative Source execution, Core output-driven E2E, four connected Advanced graph E2Es, preflight budget consistency, ranking-lineage safety, projection redaction, bounded-option errors, path safety, and compatibility.
- Core Golden Path: Live-validated only for the recorded targets, windows and runtime versions in the historical ledgers.
- Advanced Source: promoted per capability from protocol/capture/live evidence; not collectively Live-Proven.
- Current pass: Node v26.15.1 and dsh 0.3.0-rc.4 PASS in default, managed and isolated Web profile modes with loopback Fake Tingyun. Run `integrations/start-local` for setup and launch, then `dsh web` from a trusted directory. See [gateway and dsh acceptance](gateway-offline.md).
- Historical independent specification and standards reviews: PASS with no remaining P0–P2 findings.
- Protocol research index: maintenance-only generated health is `PASS` with zero recorded issues; it is not a Runtime `status` dependency.

## v1.4 capture replay

The four private archives contain 96 trace, 63 component, 20 application and 50 global HTTP 200 pairs. The 26 request variants were checked against one recorded example each. Host paging replaces the browser's 2147483647 limit with 10 by default and 50 maximum. The offline harness follows returned Run references through database actions and samples, deployment processes and CPU, cross and vertical topology, and application settings.

- The components capture separates SQL text from action identity. Samples have actionGuid but no confirmed traceId.
- Deployment and process metrics captures use different hosts. The fixture joins synthetic IDs for offline testing. Direct chart requests use the recorded default environment unless the selected process metric supplies its environment.
- Both problem requests returned business error 1005. Log overview and database errors only have empty responses. No successful problem row, unfiltered global problem query or independent snapshot enablement flag was verified.
- Trace statistics reuse detail and call-tree payloads. Application deep-dive LIVE-001 verifies the existing application_info identity shape.

## v1.3 capture replay

The three private directories contained 119, 319 and 38 matched request/response pairs. The second directory contained 16 more pairs than the handoff count. All 476 pairs returned HTTP 200. HTTP status alone does not establish business success. Local replay covered 62 responses across the 16 new recipes. The committed fixture uses substituted identifiers and short business values.

- The external chain matched componentName from the component list to uriList and External/trace, then matched a returned value to opName. The old unscoped URI list still blocks component-specific lookup.
- The interface chain matched actionId to the IF search. The offline test uses the resulting trace ID and action GUID to request the call tree, snapshot and logs. The direct Dubbo action resolver remains unchanged.
- The three impact requests used unpadded Base64 names matching exception list entries. The response carries distributions at the top level. Captured user lists and problem detail lists were empty. The platform emitted P80 and only one explicit traceStatus filter code (2).
- Browser checks use a loopback service. No production operation, live verification of new filters or automatic traversal was performed.

The 2026-12-24 ETMS audit follow-up uses synthetic 24-item alarm and 420-node fixtures, exact metric replay through FakeTransport, bounded gateway inputs, and loopback capture with a new API prefix and reflected secret checks. No additional production requests were made. The observed requestType and empty error-ranking gaps remain open.

Historical evidence is archived under `docs/history/validation/`, including the 2026-08-04 four-chain canary ledger and 2026-08-05 source batch ledger. Historical reports are proof records, not current Runtime contracts.

Current terminal gates: Transition reference drift PASS, Research drift PASS, protocol consistency PASS, 7 JSON schemas parse, compileall PASS, Markdown local links PASS, and `git diff --check` PASS. Consolidation details are in `validation/evidence-transition-model-consolidation.md`; the preceding Core consolidation remains documented in `validation/core-consolidation-zero-friction.md`.
