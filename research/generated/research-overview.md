# Generated Research Overview

> Generated from the four canonical files in `research/protocol/`; do not edit by hand.

Health: **PASS**. Endpoints: **401**; variants: **443**; capabilities: **50**; workflows: **5**; gaps: **20**.

## Capability maturity and Runtime status

| Capability | Verification | Runtime | Workflows | Gaps |
|---|---|---|---:|---:|
| `analyze_transaction_errors` | VERIFIED | NOT_PROMOTED | 1 | 2 |
| `assess_trace_sample` | VERIFIED | NOT_PROMOTED | 1 | 0 |
| `compile_investigation_evidence` | VERIFIED | NOT_PROMOTED | 1 | 0 |
| `get_trace_agent_context` | PARTIALLY_VERIFIED | NOT_PROMOTED | 1 | 1 |
| `get_trace_call_tree` | VERIFIED | NOT_PROMOTED | 4 | 0 |
| `get_trace_detail` | VERIFIED | ADVANCED_READ_ONLY | 4 | 5 |
| `get_trace_stack` | VERIFIED | ADVANCED_READ_ONLY | 2 | 1 |
| `list_alarm_events` | VERIFIED | ADVANCED_READ_ONLY | 2 | 1 |
| `list_business_systems` | VERIFIED | NOT_PROMOTED | 1 | 1 |
| `list_component_operations` | PARTIALLY_VERIFIED | RESEARCH_ONLY | 1 | 1 |
| `list_external_calls` | VERIFIED | ADVANCED_READ_ONLY | 1 | 0 |
| `list_recent_requests` | VERIFIED | ADVANCED_READ_ONLY | 1 | 2 |
| `list_request_overview_candidates` | VERIFIED | NOT_PROMOTED | 2 | 0 |
| `list_service_interfaces` | PARTIALLY_VERIFIED | NOT_PROMOTED | 1 | 0 |
| `list_trace_exceptions` | VERIFIED | ADVANCED_READ_ONLY | 3 | 1 |
| `list_transactions` | PARTIALLY_VERIFIED | NOT_PROMOTED | 2 | 3 |
| `manage_alarm_rules` | VERIFIED | REJECTED | 0 | 1 |
| `manage_anomaly_detection_policy` | VERIFIED | NOT_PROMOTED | 0 | 1 |
| `manage_business_settings` | PARTIALLY_VERIFIED | NOT_PROMOTED | 0 | 1 |
| `match_investigation_candidate` | VERIFIED | NOT_PROMOTED | 1 | 0 |
| `normalize_candidate_semantics` | VERIFIED | NOT_PROMOTED | 1 | 1 |
| `read_action_chart` | VERIFIED | ADVANCED_READ_ONLY | 0 | 0 |
| `read_agent_version` | VERIFIED | ADVANCED_READ_ONLY | 0 | 0 |
| `read_alarm_config_catalog` | VERIFIED | ADVANCED_READ_ONLY | 0 | 0 |
| `read_alarm_event_detail` | VERIFIED | ADVANCED_READ_ONLY | 1 | 2 |
| `read_alarm_rules` | VERIFIED | ADVANCED_READ_ONLY | 0 | 0 |
| `read_alarm_summary` | VERIFIED | ADVANCED_READ_ONLY | 0 | 0 |
| `read_apdex_series` | VERIFIED | ADVANCED_READ_ONLY | 0 | 0 |
| `read_apm_profiles` | VERIFIED | ADVANCED_READ_ONLY | 0 | 0 |
| `read_application_info` | VERIFIED | ADVANCED_READ_ONLY | 0 | 0 |
| `read_application_overview` | VERIFIED | ADVANCED_READ_ONLY | 1 | 2 |
| `read_business_topology` | VERIFIED | NOT_PROMOTED | 1 | 1 |
| `read_error_smart_actions` | VERIFIED | ADVANCED_READ_ONLY | 0 | 0 |
| `read_error_smart_exceptions` | VERIFIED | ADVANCED_READ_ONLY | 0 | 0 |
| `read_error_traces` | VERIFIED | ADVANCED_READ_ONLY | 0 | 0 |
| `read_external_traces` | VERIFIED | ADVANCED_READ_ONLY | 0 | 0 |
| `read_health_level_statistics` | VERIFIED | ADVANCED_READ_ONLY | 0 | 0 |
| `read_health_windows` | VERIFIED | ADVANCED_READ_ONLY | 0 | 0 |
| `read_instance_agent_check` | VERIFIED | ADVANCED_READ_ONLY | 0 | 0 |
| `read_instance_cpu_chart` | VERIFIED | ADVANCED_READ_ONLY | 0 | 0 |
| `read_jvm_chart` | VERIFIED | ADVANCED_READ_ONLY | 0 | 0 |
| `read_performance_timeseries` | VERIFIED | ADVANCED_READ_ONLY+CORE_LIVE_VALIDATED+RESEARCH_ONLY | 1 | 0 |
| `read_request_info` | VERIFIED | ADVANCED_READ_ONLY | 0 | 0 |
| `read_trace_logs` | VERIFIED | ADVANCED_READ_ONLY | 0 | 0 |
| `read_trace_snapshot` | VERIFIED | ADVANCED_READ_ONLY | 0 | 0 |
| `read_trace_sql` | VERIFIED | ADVANCED_READ_ONLY | 0 | 0 |
| `resolve_action_context` | PARTIALLY_VERIFIED | NOT_PROMOTED | 1 | 2 |
| `search_trace_candidates` | VERIFIED | NOT_PROMOTED | 1 | 1 |
| `search_trace_logs` | PARTIALLY_VERIFIED | NOT_PROMOTED | 2 | 0 |
| `validate_compiled_evidence` | VERIFIED | NOT_PROMOTED | 1 | 0 |

## Health issues

No health issues.

## Navigation

Use `research-index.json` for endpoint, workflow, gap, promotion, distribution, orphan, and source-hash detail. Use `research/tools/research_views.py diff` to compare two generated JSON views.
