# Generated Research Overview

> Generated from the four canonical files in `research/protocol/`; do not edit by hand.

Health: **PASS**. Endpoints: **478**; variants: **520**; capabilities: **100**; workflows: **5**; gaps: **20**.

## Capability maturity and Runtime status

| Capability | Verification | Runtime | Workflows | Gaps |
|---|---|---|---:|---:|
| `action_decompose` | VERIFIED | ADVANCED_READ_ONLY | 0 | 0 |
| `action_response_quantile` | VERIFIED | ADVANCED_READ_ONLY | 0 | 0 |
| `alarm_delivery` | VERIFIED | ADVANCED_READ_ONLY | 0 | 0 |
| `analyze_transaction_errors` | VERIFIED | NOT_PROMOTED | 1 | 2 |
| `anomaly_policies` | VERIFIED | ADVANCED_READ_ONLY | 0 | 0 |
| `app_backtrace` | VERIFIED | ADVANCED_READ_ONLY | 0 | 1 |
| `app_callees` | VERIFIED | ADVANCED_READ_ONLY | 0 | 0 |
| `app_callers` | VERIFIED | ADVANCED_READ_ONLY | 0 | 0 |
| `app_components` | VERIFIED | ADVANCED_READ_ONLY | 0 | 0 |
| `app_events` | VERIFIED | ADVANCED_READ_ONLY | 0 | 0 |
| `app_problem_detail` | VERIFIED | ADVANCED_READ_ONLY | 0 | 0 |
| `app_problems` | VERIFIED | ADVANCED_READ_ONLY | 0 | 0 |
| `app_service_flow` | VERIFIED | ADVANCED_READ_ONLY | 0 | 1 |
| `app_settings` | VERIFIED | ADVANCED_READ_ONLY | 0 | 0 |
| `assess_trace_sample` | VERIFIED | NOT_PROMOTED | 1 | 0 |
| `background_list` | VERIFIED | ADVANCED_READ_ONLY | 0 | 0 |
| `biz_overview` | VERIFIED | ADVANCED_READ_ONLY | 0 | 0 |
| `collection_settings` | VERIFIED | ADVANCED_READ_ONLY | 0 | 0 |
| `compile_investigation_evidence` | VERIFIED | NOT_PROMOTED | 1 | 0 |
| `data_items` | VERIFIED | ADVANCED_READ_ONLY | 0 | 0 |
| `db_connection_pool` | VERIFIED | ADVANCED_READ_ONLY | 0 | 1 |
| `db_deep` | VERIFIED | ADVANCED_READ_ONLY | 0 | 1 |
| `db_errors` | VERIFIED | ADVANCED_READ_ONLY | 0 | 1 |
| `db_list` | VERIFIED | ADVANCED_READ_ONLY | 0 | 1 |
| `db_operations` | VERIFIED | ADVANCED_READ_ONLY | 0 | 1 |
| `db_sql_list` | VERIFIED | ADVANCED_READ_ONLY | 0 | 1 |
| `db_sql_traces` | VERIFIED | ADVANCED_READ_ONLY | 0 | 1 |
| `deploy_hosts` | VERIFIED | ADVANCED_READ_ONLY | 0 | 1 |
| `edge_traces` | VERIFIED | ADVANCED_READ_ONLY | 0 | 1 |
| `error_config` | VERIFIED | ADVANCED_READ_ONLY | 0 | 0 |
| `error_impact_detail` | VERIFIED | ADVANCED_READ_ONLY | 0 | 0 |
| `error_messages` | VERIFIED | ADVANCED_READ_ONLY | 0 | 0 |
| `error_trend` | VERIFIED | ADVANCED_READ_ONLY | 0 | 0 |
| `event_center` | VERIFIED | ADVANCED_READ_ONLY | 0 | 0 |
| `external_response_chart` | VERIFIED | ADVANCED_READ_ONLY | 0 | 0 |
| `external_time_percentage` | VERIFIED | ADVANCED_READ_ONLY | 0 | 0 |
| `get_trace_agent_context` | PARTIALLY_VERIFIED | NOT_PROMOTED | 1 | 1 |
| `get_trace_call_tree` | VERIFIED | NOT_PROMOTED | 4 | 0 |
| `get_trace_detail` | VERIFIED | ADVANCED_READ_ONLY | 4 | 5 |
| `get_trace_stack` | VERIFIED | ADVANCED_READ_ONLY | 2 | 1 |
| `global_problems` | VERIFIED | ADVANCED_READ_ONLY | 0 | 0 |
| `global_topo` | VERIFIED | ADVANCED_READ_ONLY | 0 | 0 |
| `host_chart` | VERIFIED | ADVANCED_READ_ONLY | 0 | 1 |
| `host_info` | VERIFIED | ADVANCED_READ_ONLY | 0 | 1 |
| `host_processes` | VERIFIED | ADVANCED_READ_ONLY | 0 | 1 |
| `instance_meta` | VERIFIED | ADVANCED_READ_ONLY | 0 | 1 |
| `instance_metrics` | VERIFIED | ADVANCED_READ_ONLY | 0 | 1 |
| `interface_list` | VERIFIED | ADVANCED_READ_ONLY | 0 | 0 |
| `jvm_thread_pools` | VERIFIED | ADVANCED_READ_ONLY | 0 | 1 |
| `list_alarm_events` | VERIFIED | ADVANCED_READ_ONLY | 2 | 1 |
| `list_business_systems` | VERIFIED | NOT_PROMOTED | 1 | 1 |
| `list_component_operations` | PARTIALLY_VERIFIED | RESEARCH_ONLY | 1 | 1 |
| `list_external_calls` | VERIFIED | ADVANCED_READ_ONLY | 1 | 0 |
| `list_recent_requests` | VERIFIED | ADVANCED_READ_ONLY | 1 | 2 |
| `list_request_overview_candidates` | VERIFIED | NOT_PROMOTED | 2 | 0 |
| `list_service_interfaces` | PARTIALLY_VERIFIED | NOT_PROMOTED | 1 | 0 |
| `list_trace_exceptions` | VERIFIED | ADVANCED_READ_ONLY | 3 | 1 |
| `list_transactions` | PARTIALLY_VERIFIED | NOT_PROMOTED | 2 | 3 |
| `log_overview` | VERIFIED | ADVANCED_READ_ONLY | 0 | 0 |
| `manage_alarm_rules` | VERIFIED | REJECTED | 0 | 1 |
| `manage_anomaly_detection_policy` | VERIFIED | NOT_PROMOTED | 0 | 1 |
| `manage_business_settings` | PARTIALLY_VERIFIED | NOT_PROMOTED | 0 | 1 |
| `match_investigation_candidate` | VERIFIED | NOT_PROMOTED | 1 | 0 |
| `normalize_candidate_semantics` | VERIFIED | NOT_PROMOTED | 1 | 1 |
| `nosql_deep` | VERIFIED | ADVANCED_READ_ONLY | 0 | 1 |
| `problem_detail` | VERIFIED | ADVANCED_READ_ONLY | 0 | 0 |
| `process_chart` | VERIFIED | ADVANCED_READ_ONLY | 0 | 1 |
| `process_remote_chart` | VERIFIED | ADVANCED_READ_ONLY | 0 | 1 |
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
| `request_deep` | VERIFIED | ADVANCED_READ_ONLY | 0 | 0 |
| `resolve_action_context` | PARTIALLY_VERIFIED | NOT_PROMOTED | 1 | 2 |
| `search_trace_candidates` | VERIFIED | ADVANCED_READ_ONLY | 1 | 1 |
| `search_trace_logs` | PARTIALLY_VERIFIED | NOT_PROMOTED | 2 | 0 |
| `system_catalog` | VERIFIED | ADVANCED_READ_ONLY | 0 | 0 |
| `topo_line` | VERIFIED | ADVANCED_READ_ONLY | 0 | 1 |
| `validate_compiled_evidence` | VERIFIED | NOT_PROMOTED | 1 | 0 |

Verification scope for `global_problems`: both captured HTTP 200 responses reported business error 1005. Only the targeted request and failure handling are verified. Successful problem rows remain unverified.

## Health issues

No health issues.

## Navigation

Use `research-index.json` for endpoint, workflow, gap, promotion, distribution, orphan, and source-hash detail. Use `research/tools/research_views.py diff` to compare two generated JSON views.
