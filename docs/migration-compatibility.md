# Migration and Compatibility

Core commands, three-request Collect, immutable Run layout, exact action resolver, FAILED/EMPTY/PARTIAL semantics, and sanitized export remain compatible. Old Runs are not rewritten and readers tolerate absent depth/source fields.

Current continuation moved from persisted per-Item action declarations to one Runtime `TransitionContract` Registry. `item show` and `can` dynamically evaluate old and new Items, so an old Run can expose newly promoted transitions without mutation. Legacy `available_actions`, `action_contracts`, and `action_blockers` remain readable and newly written compatibility fields are Registry-derived.

The legacy input pair `--source-run-id + --source-item-ref` remains accepted and cannot be mixed with `--from`; all generated invocations use canonical `--from <run/item>`. `run show`, `item show`, and `can` now return schema version 2 projections while stored Run/Evidence schemas remain version 1.

Sanitized exports strip both legacy executable action fields and current transition fields, so an external handoff cannot become a continuation source. Deprecated heuristic `depth` commands remain callable but are hidden from default help and carry `removal_target: v2`.

New SOURCE Runs use `schema_version: 1`, `run_type: SOURCE`, the existing Manifest/Coverage/Raw/Evidence layout, `expected_logical_request_count: 1`, and actual attempt counting in `live_request_count`.

Donor's five-request Core Collect and universal Stable promotion were intentionally rejected. Error and throughput series are explicit source commands instead.
