# Runtime Transition Contract

The plain-Python Registry in `tingyun_cli.transitions` is the single current authority for Evidence continuation. It declares, per mature Evidence kind:

- the consumed kind and stable transition ID;
- `CORE_LIVE` or `ADVANCED_READ_ONLY` surface;
- exact command/action/capability mapping;
- required wire identity and explicit parameters;
- logical request budget and any verified semantic predicate.

`item show` and `can` evaluate the Registry dynamically over immutable Evidence. They return the same `transition_policy`, `transitions`, and `blocked_transitions`; `run show` uses the same projection for bounded Item headers. Old Runs therefore gain newly promoted Runtime capabilities without mutation.

An available transition contains `status=AVAILABLE`, one canonical invocation whose input is `from: run/item`, required parameters, and a logical request budget. A blocked transition retains the same identity and adds a stable `reason_code` plus exact missing identity fields. A blocker is not an invitation to guess.

Important blockers include:

- `ACTION_IDENTITY_INCOMPLETE`: Core investigation lacks exact wire identity.
- `UNRESOLVED_TRACE_ACTION_TYPE`: semantic kind and requestType have no verified resolver.
- `RANKING_LINEAGE_NOT_INHERITED`: error/throughput ranking does not inherit response-ranking Trace proof.
- `TRACE_CANDIDATE_REQUIRED`: an alarm target cannot jump directly to Trace without Candidate identity.
- `SOURCE_IDENTITY_INCOMPLETE`: an Advanced Source lacks exact scoped identity.

`business_system_candidate -> collect` is a first-class transition with budget 3. Candidate, Trace, Trace Locate, exact Trace Tree Node, Error Trace, Instance, External Dependency, Alarm Event, and Alarm Detail kinds declare their continuations explicitly. Mature leaf kinds declare `EVIDENCE_ONLY`; unknown kinds fail closed as `UNSUPPORTED`.

Legacy normalized Items may still persist `available_actions`, `action_contracts`, and `action_blockers`. `action_contracts.py` derives new compatibility fields from the Registry, but current views and execution never treat historical declarations as authority. The legacy input pair `source_run_id + source_item_ref` remains accepted; generated invocations use only `from`.

`AVAILABLE` means “the current Runtime can execute this exact bounded contract.” It does not mean recommended, safe to auto-run, priority, next best action, or likely cause. The Registry performs no branching, workflow scheduling, identity guessing, fan-out, LLM call, or write operation.

The generated exhaustive reference is [`reference/transitions.md`](reference/transitions.md). Refresh or verify it with:

```bash
python3 research/tools/generate_transition_reference.py
python3 research/tools/generate_transition_reference.py --check
```
