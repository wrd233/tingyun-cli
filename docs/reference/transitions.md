# Runtime Transition Reference

This file is generated from the plain-Python Runtime Registry. Do not edit it by hand.
Transition contract version: `1`.

`AVAILABLE` means executable under the current Runtime contract; it is not a recommendation.
Every canonical invocation uses one strict `--from <run/item>` reference.

## Evidence kind policies

| Evidence kind | Policy |
| --- | --- |
| `action_chart` | `EVIDENCE_ONLY` |
| `action_decompose` | `EVIDENCE_ONLY` |
| `action_naming` | `EVIDENCE_ONLY` |
| `action_response_quantile` | `EVIDENCE_ONLY` |
| `agent_version` | `EVIDENCE_ONLY` |
| `alarm_detail` | `HAS_TRANSITIONS` |
| `alarm_event` | `HAS_TRANSITIONS` |
| `alarm_rules` | `EVIDENCE_ONLY` |
| `alarm_summary` | `EVIDENCE_ONLY` |
| `alarm_target_group` | `EVIDENCE_ONLY` |
| `anomaly_policy` | `EVIDENCE_ONLY` |
| `anomaly_reset` | `EVIDENCE_ONLY` |
| `apdex_series` | `EVIDENCE_ONLY` |
| `apm_profiles` | `EVIDENCE_ONLY` |
| `app_callees` | `EVIDENCE_ONLY` |
| `app_callers` | `EVIDENCE_ONLY` |
| `app_component` | `HAS_TRANSITIONS` |
| `app_events` | `EVIDENCE_ONLY` |
| `app_problem` | `HAS_TRANSITIONS` |
| `app_problem_detail` | `EVIDENCE_ONLY` |
| `app_problems` | `EVIDENCE_ONLY` |
| `app_settings` | `EVIDENCE_ONLY` |
| `application` | `HAS_TRANSITIONS` |
| `application_info` | `HAS_TRANSITIONS` |
| `background_action` | `HAS_TRANSITIONS` |
| `baseline` | `EVIDENCE_ONLY` |
| `biz_overview` | `EVIDENCE_ONLY` |
| `business_configuration` | `EVIDENCE_ONLY` |
| `business_system` | `HAS_TRANSITIONS` |
| `business_system_candidate` | `HAS_TRANSITIONS` |
| `candidate` | `HAS_TRANSITIONS` |
| `center_event` | `EVIDENCE_ONLY` |
| `collection_setting` | `EVIDENCE_ONLY` |
| `custom_indicator` | `EVIDENCE_ONLY` |
| `data_item_set` | `EVIDENCE_ONLY` |
| `data_item_status` | `EVIDENCE_ONLY` |
| `database_chart` | `EVIDENCE_ONLY` |
| `database_component` | `HAS_TRANSITIONS` |
| `database_error` | `EVIDENCE_ONLY` |
| `database_operation` | `EVIDENCE_ONLY` |
| `database_pool` | `HAS_TRANSITIONS` |
| `database_sample` | `EVIDENCE_ONLY` |
| `database_sql` | `HAS_TRANSITIONS` |
| `default_policy` | `EVIDENCE_ONLY` |
| `deploy_host` | `HAS_TRANSITIONS` |
| `diag_graph_node` | `EVIDENCE_ONLY` |
| `diag_series` | `EVIDENCE_ONLY` |
| `error_impact_detail` | `EVIDENCE_ONLY` |
| `error_messages` | `EVIDENCE_ONLY` |
| `error_setting` | `EVIDENCE_ONLY` |
| `error_smart_actions` | `HAS_TRANSITIONS` |
| `error_smart_exceptions` | `HAS_TRANSITIONS` |
| `error_trace` | `HAS_TRANSITIONS` |
| `error_trend` | `EVIDENCE_ONLY` |
| `event_chart` | `EVIDENCE_ONLY` |
| `event_count` | `EVIDENCE_ONLY` |
| `external_dependency` | `HAS_TRANSITIONS` |
| `external_response_chart` | `EVIDENCE_ONLY` |
| `external_time_percentage` | `EVIDENCE_ONLY` |
| `external_traces` | `EVIDENCE_ONLY` |
| `global_problem` | `HAS_TRANSITIONS` |
| `health_level_statistics` | `EVIDENCE_ONLY` |
| `health_window` | `EVIDENCE_ONLY` |
| `host_info` | `HAS_TRANSITIONS` |
| `host_process` | `HAS_TRANSITIONS` |
| `instance` | `HAS_TRANSITIONS` |
| `instance_agent_check` | `EVIDENCE_ONLY` |
| `instance_cpu_chart` | `EVIDENCE_ONLY` |
| `instance_meta` | `HAS_TRANSITIONS` |
| `interface_item` | `HAS_TRANSITIONS` |
| `jvm_chart` | `EVIDENCE_ONLY` |
| `jvm_thread_pool` | `HAS_TRANSITIONS` |
| `log_overview` | `EVIDENCE_ONLY` |
| `logback_setting` | `EVIDENCE_ONLY` |
| `metric_series_point` | `EVIDENCE_ONLY` |
| `nosql_component` | `HAS_TRANSITIONS` |
| `nosql_sample` | `EVIDENCE_ONLY` |
| `notify_template` | `HAS_TRANSITIONS` |
| `notify_template_detail` | `EVIDENCE_ONLY` |
| `platform_problem` | `EVIDENCE_ONLY` |
| `problem_detail` | `EVIDENCE_ONLY` |
| `process_chart` | `EVIDENCE_ONLY` |
| `push_channel` | `EVIDENCE_ONLY` |
| `push_platform` | `EVIDENCE_ONLY` |
| `push_summary` | `EVIDENCE_ONLY` |
| `recipient` | `EVIDENCE_ONLY` |
| `recipient_group` | `EVIDENCE_ONLY` |
| `request_fact` | `EVIDENCE_ONLY` |
| `request_host` | `HAS_TRANSITIONS` |
| `request_info` | `HAS_TRANSITIONS` |
| `response_catalog` | `EVIDENCE_ONLY` |
| `response_policy` | `EVIDENCE_ONLY` |
| `score_profile` | `EVIDENCE_ONLY` |
| `service_flow_node` | `EVIDENCE_ONLY` |
| `service_interface` | `HAS_TRANSITIONS` |
| `snapshot_setting` | `EVIDENCE_ONLY` |
| `topo_line_item` | `HAS_TRANSITIONS` |
| `topology_edge` | `HAS_TRANSITIONS` |
| `topology_node` | `HAS_TRANSITIONS` |
| `trace` | `HAS_TRANSITIONS` |
| `trace_exception` | `EVIDENCE_ONLY` |
| `trace_locate` | `HAS_TRANSITIONS` |
| `trace_logs` | `EVIDENCE_ONLY` |
| `trace_snapshot_span` | `EVIDENCE_ONLY` |
| `trace_sql` | `EVIDENCE_ONLY` |
| `trace_stack` | `EVIDENCE_ONLY` |
| `trace_tree_node` | `HAS_TRANSITIONS` |
| `upstream_action` | `EVIDENCE_ONLY` |
| `upstream_ip` | `EVIDENCE_ONLY` |
| `web_profile` | `EVIDENCE_ONLY` |
| `worktime` | `EVIDENCE_ONLY` |

## Transition contracts

| Consumes | Transition | Surface | Invocation | Required identity | Required parameters | Budget | Predicate |
| --- | --- | --- | --- | --- | --- | ---: | --- |
| `alarm_detail` | `investigate_trace` | `CORE_LIVE` | `investigate --action investigate_trace --from <run/item>` | none | none | 1 | `candidate_required` |
| `alarm_detail` | `source_agent_version` | `ADVANCED_READ_ONLY` | `source agent-version --from <run/item>` | `bizSystemId`, `applicationId`, `instanceId` | `time_context` | 1 | `verified_instance_target` |
| `alarm_detail` | `source_alarm_metric_series` | `ADVANCED_READ_ONLY` | `source alarm-metric-series --from <run/item>` | `alarmEventId`, `metric`, `codeIndex`, `policyId`, `policyCheckMode`, `product`, `targetType`, `eventItems` | `time_context` | 1 | `none` |
| `alarm_detail` | `source_app_backtrace` | `ADVANCED_READ_ONLY` | `source app-backtrace --from <run/item>` | `bizSystemId`, `applicationId` | `time_context` | 1 | `none` |
| `alarm_detail` | `source_app_callees` | `ADVANCED_READ_ONLY` | `source app-callees --from <run/item>` | `bizSystemId`, `applicationId` | `time_context` | 1 | `none` |
| `alarm_detail` | `source_app_callers` | `ADVANCED_READ_ONLY` | `source app-callers --from <run/item>` | `bizSystemId`, `applicationId` | `time_context` | 1 | `none` |
| `alarm_detail` | `source_app_components` | `ADVANCED_READ_ONLY` | `source app-components --from <run/item>` | `bizSystemId`, `applicationId` | `time_context` | 1 | `none` |
| `alarm_detail` | `source_app_events` | `ADVANCED_READ_ONLY` | `source app-events --from <run/item>` | `bizSystemId`, `applicationId` | `time_context` | 1 | `none` |
| `alarm_detail` | `source_app_problem_detail` | `ADVANCED_READ_ONLY` | `source app-problem-detail --from <run/item>` | `bizSystemId`, `applicationId` | `time_context` | 1 | `none` |
| `alarm_detail` | `source_app_problems` | `ADVANCED_READ_ONLY` | `source app-problems --from <run/item>` | `bizSystemId`, `applicationId` | `time_context` | 1 | `none` |
| `alarm_detail` | `source_app_service_flow` | `ADVANCED_READ_ONLY` | `source app-service-flow --from <run/item>` | `bizSystemId`, `applicationId` | `time_context` | 1 | `none` |
| `alarm_detail` | `source_app_settings` | `ADVANCED_READ_ONLY` | `source app-settings --from <run/item>` | `bizSystemId`, `applicationId` | `time_context` | 1 | `none` |
| `alarm_detail` | `source_application_instances` | `ADVANCED_READ_ONLY` | `source application-instances --from <run/item>` | `bizSystemId`, `applicationId` | `time_context` | 1 | `none` |
| `alarm_detail` | `source_collection_settings` | `ADVANCED_READ_ONLY` | `source collection-settings --from <run/item>` | `bizSystemId`, `applicationId` | `time_context` | 1 | `config` |
| `alarm_detail` | `source_data_items` | `ADVANCED_READ_ONLY` | `source data-items --from <run/item>` | `bizSystemId`, `applicationId` | `time_context` | 1 | `config` |
| `alarm_detail` | `source_error_config` | `ADVANCED_READ_ONLY` | `source error-config --from <run/item>` | `bizSystemId`, `applicationId` | `time_context` | 1 | `config` |
| `alarm_detail` | `source_instance_cpu_chart` | `ADVANCED_READ_ONLY` | `source instance-cpu-chart --from <run/item>` | `bizSystemId`, `applicationId`, `instanceId` | `time_context` | 1 | `verified_instance_target` |
| `alarm_detail` | `source_instance_metrics` | `ADVANCED_READ_ONLY` | `source instance-metrics --from <run/item>` | `applicationId` | `time_context` | 1 | `none` |
| `alarm_detail` | `source_interface_list` | `ADVANCED_READ_ONLY` | `source interface-list --from <run/item>` | `bizSystemId`, `applicationId` | `time_context` | 1 | `none` |
| `alarm_detail` | `source_jvm_chart` | `ADVANCED_READ_ONLY` | `source jvm-chart --from <run/item>` | `bizSystemId`, `applicationId`, `instanceId` | `time_context`, `chart` | 1 | `verified_instance_target` |
| `alarm_event` | `source_alarm_detail` | `ADVANCED_READ_ONLY` | `source alarm-detail --from <run/item>` | `alarmEventId` | `time_context` | 1 | `none` |
| `app_component` | `source_external_calls` | `ADVANCED_READ_ONLY` | `source external-calls --from <run/item>` | `bizSystemId`, `applicationId`, `componentName`, `componentType`, `componentSubtype` | `time_context` | 1 | `external_component` |
| `app_component` | `source_external_response_chart` | `ADVANCED_READ_ONLY` | `source external-response-chart --from <run/item>` | `bizSystemId`, `applicationId`, `componentName`, `componentType`, `componentSubtype` | `time_context` | 1 | `external_component` |
| `app_component` | `source_external_time_percentage` | `ADVANCED_READ_ONLY` | `source external-time-percentage --from <run/item>` | `bizSystemId`, `applicationId`, `componentName`, `componentType`, `componentSubtype` | `time_context` | 1 | `external_component` |
| `app_component` | `source_external_traces` | `ADVANCED_READ_ONLY` | `source external-traces --from <run/item>` | `bizSystemId`, `applicationId`, `componentName`, `componentType`, `componentSubtype` | `time_context` | 1 | `external_component` |
| `app_problem` | `source_problem_detail` | `ADVANCED_READ_ONLY` | `source problem-detail --from <run/item>` | `problemId` | `time_context` | 1 | `config` |
| `application` | `source_app_backtrace` | `ADVANCED_READ_ONLY` | `source app-backtrace --from <run/item>` | `bizSystemId`, `applicationId` | `time_context` | 1 | `none` |
| `application` | `source_app_service_flow` | `ADVANCED_READ_ONLY` | `source app-service-flow --from <run/item>` | `bizSystemId`, `applicationId` | `time_context` | 1 | `none` |
| `application` | `source_background_list` | `ADVANCED_READ_ONLY` | `source background-list --from <run/item>` | `bizSystemId`, `applicationId` | `time_context` | 1 | `none` |
| `application` | `source_collection_settings` | `ADVANCED_READ_ONLY` | `source collection-settings --from <run/item>` | `bizSystemId`, `applicationId` | `time_context` | 1 | `config` |
| `application` | `source_data_items` | `ADVANCED_READ_ONLY` | `source data-items --from <run/item>` | `bizSystemId`, `applicationId` | `time_context` | 1 | `config` |
| `application` | `source_edge_traces` | `ADVANCED_READ_ONLY` | `source edge-traces --from <run/item>` | `bizSystemId`, `callerBizSystemId` | `time_context` | 1 | `none` |
| `application` | `source_error_config` | `ADVANCED_READ_ONLY` | `source error-config --from <run/item>` | `bizSystemId`, `applicationId` | `time_context` | 1 | `config` |
| `application` | `source_instance_metrics` | `ADVANCED_READ_ONLY` | `source instance-metrics --from <run/item>` | `applicationId` | `time_context` | 1 | `none` |
| `application` | `source_request_deep` | `ADVANCED_READ_ONLY` | `source request-deep --from <run/item>` | `bizSystemId`, `applicationId`, `actionId` | `time_context` | 1 | `none` |
| `application` | `source_topo_line` | `ADVANCED_READ_ONLY` | `source topo-line --from <run/item>` | `bizSystemId`, `callerBizSystemId`, `calleeBizSystemId` | `time_context` | 1 | `line` |
| `application_info` | `source_app_backtrace` | `ADVANCED_READ_ONLY` | `source app-backtrace --from <run/item>` | `bizSystemId`, `applicationId` | `time_context` | 1 | `none` |
| `application_info` | `source_app_callees` | `ADVANCED_READ_ONLY` | `source app-callees --from <run/item>` | `bizSystemId`, `applicationId` | `time_context` | 1 | `none` |
| `application_info` | `source_app_callers` | `ADVANCED_READ_ONLY` | `source app-callers --from <run/item>` | `bizSystemId`, `applicationId` | `time_context` | 1 | `none` |
| `application_info` | `source_app_components` | `ADVANCED_READ_ONLY` | `source app-components --from <run/item>` | `bizSystemId`, `applicationId` | `time_context` | 1 | `none` |
| `application_info` | `source_app_events` | `ADVANCED_READ_ONLY` | `source app-events --from <run/item>` | `bizSystemId`, `applicationId` | `time_context` | 1 | `none` |
| `application_info` | `source_app_problem_detail` | `ADVANCED_READ_ONLY` | `source app-problem-detail --from <run/item>` | `bizSystemId`, `applicationId` | `time_context` | 1 | `none` |
| `application_info` | `source_app_problems` | `ADVANCED_READ_ONLY` | `source app-problems --from <run/item>` | `bizSystemId`, `applicationId` | `time_context` | 1 | `none` |
| `application_info` | `source_app_service_flow` | `ADVANCED_READ_ONLY` | `source app-service-flow --from <run/item>` | `bizSystemId`, `applicationId` | `time_context` | 1 | `none` |
| `application_info` | `source_app_settings` | `ADVANCED_READ_ONLY` | `source app-settings --from <run/item>` | `bizSystemId`, `applicationId` | `time_context` | 1 | `none` |
| `application_info` | `source_background_list` | `ADVANCED_READ_ONLY` | `source background-list --from <run/item>` | `bizSystemId`, `applicationId` | `time_context` | 1 | `none` |
| `application_info` | `source_collection_settings` | `ADVANCED_READ_ONLY` | `source collection-settings --from <run/item>` | `bizSystemId`, `applicationId` | `time_context` | 1 | `config` |
| `application_info` | `source_data_items` | `ADVANCED_READ_ONLY` | `source data-items --from <run/item>` | `bizSystemId`, `applicationId` | `time_context` | 1 | `config` |
| `application_info` | `source_edge_traces` | `ADVANCED_READ_ONLY` | `source edge-traces --from <run/item>` | `bizSystemId`, `callerBizSystemId` | `time_context` | 1 | `none` |
| `application_info` | `source_error_config` | `ADVANCED_READ_ONLY` | `source error-config --from <run/item>` | `bizSystemId`, `applicationId` | `time_context` | 1 | `config` |
| `application_info` | `source_instance_metrics` | `ADVANCED_READ_ONLY` | `source instance-metrics --from <run/item>` | `applicationId` | `time_context` | 1 | `none` |
| `application_info` | `source_interface_list` | `ADVANCED_READ_ONLY` | `source interface-list --from <run/item>` | `bizSystemId`, `applicationId` | `time_context` | 1 | `none` |
| `application_info` | `source_request_deep` | `ADVANCED_READ_ONLY` | `source request-deep --from <run/item>` | `bizSystemId`, `applicationId`, `actionId` | `time_context` | 1 | `none` |
| `application_info` | `source_topo_line` | `ADVANCED_READ_ONLY` | `source topo-line --from <run/item>` | `bizSystemId`, `callerBizSystemId`, `calleeBizSystemId` | `time_context` | 1 | `line` |
| `background_action` | `source_background_list` | `ADVANCED_READ_ONLY` | `source background-list --from <run/item>` | `bizSystemId`, `applicationId` | `time_context` | 1 | `none` |
| `background_action` | `source_request_deep` | `ADVANCED_READ_ONLY` | `source request-deep --from <run/item>` | `bizSystemId`, `applicationId`, `actionId` | `time_context` | 1 | `none` |
| `business_system` | `source_collection_settings` | `ADVANCED_READ_ONLY` | `source collection-settings --from <run/item>` | `bizSystemId` | `time_context` | 1 | `config` |
| `business_system` | `source_data_items` | `ADVANCED_READ_ONLY` | `source data-items --from <run/item>` | `bizSystemId` | `time_context` | 1 | `config` |
| `business_system` | `source_edge_traces` | `ADVANCED_READ_ONLY` | `source edge-traces --from <run/item>` | `bizSystemId`, `callerBizSystemId` | `time_context` | 1 | `none` |
| `business_system` | `source_error_config` | `ADVANCED_READ_ONLY` | `source error-config --from <run/item>` | `bizSystemId` | `time_context` | 1 | `config` |
| `business_system` | `source_event_center` | `ADVANCED_READ_ONLY` | `source event-center --from <run/item>` | `bizSystemId` | `time_context` | 1 | `config` |
| `business_system` | `source_nosql_deep` | `ADVANCED_READ_ONLY` | `source nosql-deep --from <run/item>` | `bizSystemId` | `time_context` | 1 | `none` |
| `business_system` | `source_system_catalog` | `ADVANCED_READ_ONLY` | `source system-catalog --from <run/item>` | `bizSystemId` | `time_context` | 1 | `config` |
| `business_system` | `source_topo_line` | `ADVANCED_READ_ONLY` | `source topo-line --from <run/item>` | `bizSystemId`, `callerBizSystemId`, `calleeBizSystemId` | `time_context` | 1 | `line` |
| `business_system_candidate` | `collect` | `CORE_LIVE` | `collect --from <run/item>` | `bizSystemId` | `time_context` | 3 | `none` |
| `business_system_candidate` | `source_apdex_series` | `ADVANCED_READ_ONLY` | `source apdex-series --from <run/item>` | `bizSystemId` | `time_context` | 1 | `none` |
| `business_system_candidate` | `source_biz_overview` | `ADVANCED_READ_ONLY` | `source biz-overview --from <run/item>` | `bizSystemId` | `time_context` | 1 | `business_path` |
| `business_system_candidate` | `source_collection_settings` | `ADVANCED_READ_ONLY` | `source collection-settings --from <run/item>` | `bizSystemId` | `time_context` | 1 | `config` |
| `business_system_candidate` | `source_data_items` | `ADVANCED_READ_ONLY` | `source data-items --from <run/item>` | `bizSystemId` | `time_context` | 1 | `config` |
| `business_system_candidate` | `source_db_list` | `ADVANCED_READ_ONLY` | `source db-list --from <run/item>` | `bizSystemId` | `time_context` | 1 | `none` |
| `business_system_candidate` | `source_edge_traces` | `ADVANCED_READ_ONLY` | `source edge-traces --from <run/item>` | `bizSystemId`, `callerBizSystemId` | `time_context` | 1 | `none` |
| `business_system_candidate` | `source_error_config` | `ADVANCED_READ_ONLY` | `source error-config --from <run/item>` | `bizSystemId` | `time_context` | 1 | `config` |
| `business_system_candidate` | `source_error_impact_detail` | `ADVANCED_READ_ONLY` | `source error-impact-detail --from <run/item>` | `bizSystemId` | `time_context`, `error_name` | 1 | `none` |
| `business_system_candidate` | `source_error_messages` | `ADVANCED_READ_ONLY` | `source error-messages --from <run/item>` | `bizSystemId` | `time_context`, `error_name` | 1 | `none` |
| `business_system_candidate` | `source_error_smart_actions` | `ADVANCED_READ_ONLY` | `source error-smart-actions --from <run/item>` | `bizSystemId` | `time_context` | 1 | `none` |
| `business_system_candidate` | `source_error_smart_exceptions` | `ADVANCED_READ_ONLY` | `source error-smart-exceptions --from <run/item>` | `bizSystemId` | `time_context` | 1 | `none` |
| `business_system_candidate` | `source_error_trend` | `ADVANCED_READ_ONLY` | `source error-trend --from <run/item>` | `bizSystemId` | `time_context`, `error_name` | 1 | `none` |
| `business_system_candidate` | `source_event_center` | `ADVANCED_READ_ONLY` | `source event-center --from <run/item>` | `bizSystemId` | `time_context` | 1 | `config` |
| `business_system_candidate` | `source_health_level_statistics` | `ADVANCED_READ_ONLY` | `source health-level-statistics --from <run/item>` | `bizSystemId` | `time_context` | 1 | `none` |
| `business_system_candidate` | `source_interface_list` | `ADVANCED_READ_ONLY` | `source interface-list --from <run/item>` | `bizSystemId` | `time_context` | 1 | `none` |
| `business_system_candidate` | `source_nosql_deep` | `ADVANCED_READ_ONLY` | `source nosql-deep --from <run/item>` | `bizSystemId` | `time_context` | 1 | `none` |
| `business_system_candidate` | `source_performance_error_series` | `ADVANCED_READ_ONLY` | `source performance-error-series --from <run/item>` | `bizSystemId` | `time_context` | 1 | `none` |
| `business_system_candidate` | `source_performance_throughput_series` | `ADVANCED_READ_ONLY` | `source performance-throughput-series --from <run/item>` | `bizSystemId` | `time_context` | 1 | `none` |
| `business_system_candidate` | `source_recent_requests` | `ADVANCED_READ_ONLY` | `source recent-requests --from <run/item>` | `bizSystemId` | `time_context`, `ranking` | 1 | `none` |
| `business_system_candidate` | `source_system_catalog` | `ADVANCED_READ_ONLY` | `source system-catalog --from <run/item>` | `bizSystemId` | `time_context` | 1 | `config` |
| `business_system_candidate` | `source_topo_line` | `ADVANCED_READ_ONLY` | `source topo-line --from <run/item>` | `bizSystemId`, `callerBizSystemId`, `calleeBizSystemId` | `time_context` | 1 | `line` |
| `business_system_candidate` | `source_trace_search` | `ADVANCED_READ_ONLY` | `source trace-search --from <run/item>` | `bizSystemId` | `time_context` | 1 | `none` |
| `candidate` | `investigate_trace` | `CORE_LIVE` | `investigate --action investigate_trace --from <run/item>` | `bizSystemId`, `applicationId`, `actionId`, `requestType` | none | 1 | `verified_trace_action` |
| `candidate` | `source_action_chart` | `ADVANCED_READ_ONLY` | `source action-charts --from <run/item>` | `applicationId`, `actionId` | `time_context`, `chart` | 1 | `none` |
| `candidate` | `source_action_decompose` | `ADVANCED_READ_ONLY` | `source action-decompose --from <run/item>` | `bizSystemId`, `applicationId`, `actionId` | `time_context` | 1 | `action_type` |
| `candidate` | `source_action_response_quantile` | `ADVANCED_READ_ONLY` | `source action-response-quantile --from <run/item>` | `bizSystemId`, `applicationId`, `actionId` | `time_context` | 1 | `action_type` |
| `candidate` | `source_apdex_series` | `ADVANCED_READ_ONLY` | `source apdex-series --from <run/item>` | `bizSystemId` | `time_context` | 1 | `none` |
| `candidate` | `source_app_backtrace` | `ADVANCED_READ_ONLY` | `source app-backtrace --from <run/item>` | `bizSystemId`, `applicationId` | `time_context` | 1 | `none` |
| `candidate` | `source_app_callees` | `ADVANCED_READ_ONLY` | `source app-callees --from <run/item>` | `bizSystemId`, `applicationId` | `time_context` | 1 | `none` |
| `candidate` | `source_app_callers` | `ADVANCED_READ_ONLY` | `source app-callers --from <run/item>` | `bizSystemId`, `applicationId` | `time_context` | 1 | `none` |
| `candidate` | `source_app_components` | `ADVANCED_READ_ONLY` | `source app-components --from <run/item>` | `bizSystemId`, `applicationId` | `time_context` | 1 | `none` |
| `candidate` | `source_app_events` | `ADVANCED_READ_ONLY` | `source app-events --from <run/item>` | `bizSystemId`, `applicationId` | `time_context` | 1 | `none` |
| `candidate` | `source_app_problem_detail` | `ADVANCED_READ_ONLY` | `source app-problem-detail --from <run/item>` | `bizSystemId`, `applicationId` | `time_context` | 1 | `none` |
| `candidate` | `source_app_problems` | `ADVANCED_READ_ONLY` | `source app-problems --from <run/item>` | `bizSystemId`, `applicationId` | `time_context` | 1 | `none` |
| `candidate` | `source_app_service_flow` | `ADVANCED_READ_ONLY` | `source app-service-flow --from <run/item>` | `bizSystemId`, `applicationId` | `time_context` | 1 | `none` |
| `candidate` | `source_app_settings` | `ADVANCED_READ_ONLY` | `source app-settings --from <run/item>` | `bizSystemId`, `applicationId` | `time_context` | 1 | `none` |
| `candidate` | `source_application_info` | `ADVANCED_READ_ONLY` | `source application-info --from <run/item>` | `applicationId` | `time_context` | 1 | `none` |
| `candidate` | `source_application_instances` | `ADVANCED_READ_ONLY` | `source application-instances --from <run/item>` | `bizSystemId`, `applicationId` | `time_context` | 1 | `none` |
| `candidate` | `source_background_list` | `ADVANCED_READ_ONLY` | `source background-list --from <run/item>` | `bizSystemId`, `applicationId` | `time_context` | 1 | `none` |
| `candidate` | `source_collection_settings` | `ADVANCED_READ_ONLY` | `source collection-settings --from <run/item>` | `bizSystemId`, `applicationId` | `time_context` | 1 | `config` |
| `candidate` | `source_data_items` | `ADVANCED_READ_ONLY` | `source data-items --from <run/item>` | `bizSystemId`, `applicationId` | `time_context` | 1 | `config` |
| `candidate` | `source_edge_traces` | `ADVANCED_READ_ONLY` | `source edge-traces --from <run/item>` | `bizSystemId`, `callerBizSystemId` | `time_context` | 1 | `none` |
| `candidate` | `source_error_config` | `ADVANCED_READ_ONLY` | `source error-config --from <run/item>` | `bizSystemId`, `applicationId` | `time_context` | 1 | `config` |
| `candidate` | `source_error_smart_actions` | `ADVANCED_READ_ONLY` | `source error-smart-actions --from <run/item>` | `bizSystemId` | `time_context` | 1 | `none` |
| `candidate` | `source_error_smart_exceptions` | `ADVANCED_READ_ONLY` | `source error-smart-exceptions --from <run/item>` | `bizSystemId` | `time_context` | 1 | `none` |
| `candidate` | `source_error_traces` | `ADVANCED_READ_ONLY` | `source error-traces --from <run/item>` | `bizSystemId`, `applicationId` | `time_context`, `error_name` | 1 | `none` |
| `candidate` | `source_external_calls` | `ADVANCED_READ_ONLY` | `source external-calls --from <run/item>` | `bizSystemId`, `applicationId` | `time_context` | 1 | `none` |
| `candidate` | `source_health_level_statistics` | `ADVANCED_READ_ONLY` | `source health-level-statistics --from <run/item>` | `bizSystemId` | `time_context` | 1 | `none` |
| `candidate` | `source_health_windows` | `ADVANCED_READ_ONLY` | `source health-windows --from <run/item>` | `bizSystemId`, `applicationId` | `time_context` | 1 | `none` |
| `candidate` | `source_instance_agent_check` | `ADVANCED_READ_ONLY` | `source instance-agent-check --from <run/item>` | `applicationId` | `time_context` | 1 | `none` |
| `candidate` | `source_instance_metrics` | `ADVANCED_READ_ONLY` | `source instance-metrics --from <run/item>` | `applicationId` | `time_context` | 1 | `none` |
| `candidate` | `source_interface_list` | `ADVANCED_READ_ONLY` | `source interface-list --from <run/item>` | `bizSystemId`, `applicationId` | `time_context` | 1 | `none` |
| `candidate` | `source_performance_error_series` | `ADVANCED_READ_ONLY` | `source performance-error-series --from <run/item>` | `bizSystemId` | `time_context` | 1 | `none` |
| `candidate` | `source_performance_throughput_series` | `ADVANCED_READ_ONLY` | `source performance-throughput-series --from <run/item>` | `bizSystemId` | `time_context` | 1 | `none` |
| `candidate` | `source_recent_requests` | `ADVANCED_READ_ONLY` | `source recent-requests --from <run/item>` | `bizSystemId` | `time_context`, `ranking` | 1 | `none` |
| `candidate` | `source_request_deep` | `ADVANCED_READ_ONLY` | `source request-deep --from <run/item>` | `bizSystemId`, `applicationId`, `actionId` | `time_context` | 1 | `none` |
| `candidate` | `source_request_info` | `ADVANCED_READ_ONLY` | `source request-info --from <run/item>` | `applicationId`, `actionId` | `time_context` | 1 | `none` |
| `candidate` | `source_topo_line` | `ADVANCED_READ_ONLY` | `source topo-line --from <run/item>` | `bizSystemId`, `callerBizSystemId`, `calleeBizSystemId` | `time_context` | 1 | `line` |
| `candidate` | `source_trace_search` | `ADVANCED_READ_ONLY` | `source trace-search --from <run/item>` | `bizSystemId`, `applicationId`, `actionId` | `time_context` | 1 | `none` |
| `database_component` | `source_db_connection_pool` | `ADVANCED_READ_ONLY` | `source db-connection-pool --from <run/item>` | `bizSystemId`, `componentType`, `componentSubtype`, `componentName`, `dataType` | `time_context` | 1 | `database` |
| `database_component` | `source_db_deep` | `ADVANCED_READ_ONLY` | `source db-deep --from <run/item>` | `bizSystemId`, `componentSubtype`, `componentName` | `time_context` | 1 | `db_component` |
| `database_component` | `source_db_errors` | `ADVANCED_READ_ONLY` | `source db-errors --from <run/item>` | `bizSystemId`, `componentType`, `componentSubtype`, `componentName`, `dataType` | `time_context` | 1 | `database` |
| `database_component` | `source_db_operations` | `ADVANCED_READ_ONLY` | `source db-operations --from <run/item>` | `bizSystemId`, `componentType`, `componentSubtype`, `componentName`, `dataType` | `time_context` | 1 | `database` |
| `database_component` | `source_db_sql_list` | `ADVANCED_READ_ONLY` | `source db-sql-list --from <run/item>` | `bizSystemId`, `componentType`, `componentSubtype`, `componentName`, `dataType` | `time_context` | 1 | `database` |
| `database_pool` | `source_db_connection_pool` | `ADVANCED_READ_ONLY` | `source db-connection-pool --from <run/item>` | `bizSystemId`, `componentType`, `componentSubtype`, `componentName`, `dataType`, `metricCategory`, `applicationId`, `instanceId` | `time_context` | 1 | `database` |
| `database_sql` | `source_db_sql_traces` | `ADVANCED_READ_ONLY` | `source db-sql-traces --from <run/item>` | `bizSystemId`, `componentType`, `componentSubtype`, `componentName`, `dataType`, `actionId`, `actionType` | `time_context` | 1 | `database` |
| `deploy_host` | `source_host_chart` | `ADVANCED_READ_ONLY` | `source host-chart --from <run/item>` | `hostId` | `time_context`, `chart` | 1 | `none` |
| `deploy_host` | `source_host_info` | `ADVANCED_READ_ONLY` | `source host-info --from <run/item>` | `hostId` | `time_context` | 1 | `none` |
| `deploy_host` | `source_host_processes` | `ADVANCED_READ_ONLY` | `source host-processes --from <run/item>` | `hostId` | `time_context` | 1 | `none` |
| `error_smart_actions` | `source_request_deep` | `ADVANCED_READ_ONLY` | `source request-deep --from <run/item>` | `bizSystemId`, `applicationId`, `actionId` | `time_context` | 1 | `none` |
| `error_smart_exceptions` | `source_error_impact_detail` | `ADVANCED_READ_ONLY` | `source error-impact-detail --from <run/item>` | `bizSystemId`, `errorName`, `errorLevel`, `errorMode` | `time_context` | 1 | `none` |
| `error_smart_exceptions` | `source_error_messages` | `ADVANCED_READ_ONLY` | `source error-messages --from <run/item>` | `bizSystemId`, `errorName`, `errorLevel`, `errorMode` | `time_context` | 1 | `none` |
| `error_smart_exceptions` | `source_error_trend` | `ADVANCED_READ_ONLY` | `source error-trend --from <run/item>` | `bizSystemId`, `errorName`, `errorLevel`, `errorMode` | `time_context` | 1 | `none` |
| `error_trace` | `source_trace_locate` | `ADVANCED_READ_ONLY` | `source trace-locate --from <run/item>` | `bizSystemId`, `applicationId`, `traceGuid`, `timestampTrace` | `time_context` | 1 | `none` |
| `external_dependency` | `source_external_traces` | `ADVANCED_READ_ONLY` | `source external-traces --from <run/item>` | `bizSystemId`, `applicationId`, `componentName` | `time_context` | 1 | `none` |
| `external_dependency` | `source_topo_line` | `ADVANCED_READ_ONLY` | `source topo-line --from <run/item>` | `bizSystemId`, `applicationId`, `componentSubtype` | `time_context` | 1 | `none` |
| `global_problem` | `source_problem_detail` | `ADVANCED_READ_ONLY` | `source problem-detail --from <run/item>` | `problemId` | `time_context` | 1 | `config` |
| `host_info` | `source_host_chart` | `ADVANCED_READ_ONLY` | `source host-chart --from <run/item>` | `hostId` | `time_context`, `chart` | 1 | `none` |
| `host_process` | `source_host_processes` | `ADVANCED_READ_ONLY` | `source host-processes --from <run/item>` | `hostId`, `processName` | `time_context` | 1 | `none` |
| `host_process` | `source_process_chart` | `ADVANCED_READ_ONLY` | `source process-chart --from <run/item>` | `hostId`, `processName`, `containerName` | `time_context`, `chart` | 1 | `none` |
| `instance` | `source_agent_version` | `ADVANCED_READ_ONLY` | `source agent-version --from <run/item>` | `bizSystemId`, `applicationId`, `instanceId` | `time_context` | 1 | `none` |
| `instance` | `source_collection_settings` | `ADVANCED_READ_ONLY` | `source collection-settings --from <run/item>` | `bizSystemId`, `applicationId`, `instanceId` | `time_context` | 1 | `config` |
| `instance` | `source_host_chart` | `ADVANCED_READ_ONLY` | `source host-chart --from <run/item>` | `hostId` | `time_context`, `chart` | 1 | `none` |
| `instance` | `source_host_info` | `ADVANCED_READ_ONLY` | `source host-info --from <run/item>` | `hostId` | `time_context` | 1 | `none` |
| `instance` | `source_instance_cpu_chart` | `ADVANCED_READ_ONLY` | `source instance-cpu-chart --from <run/item>` | `bizSystemId`, `applicationId`, `instanceId` | `time_context` | 1 | `none` |
| `instance` | `source_instance_meta` | `ADVANCED_READ_ONLY` | `source instance-meta --from <run/item>` | `applicationId`, `instanceId` | `time_context` | 1 | `instance_or_ip` |
| `instance` | `source_interface_list` | `ADVANCED_READ_ONLY` | `source interface-list --from <run/item>` | `bizSystemId`, `applicationId` | `time_context` | 1 | `none` |
| `instance` | `source_jvm_chart` | `ADVANCED_READ_ONLY` | `source jvm-chart --from <run/item>` | `bizSystemId`, `applicationId`, `instanceId` | `time_context`, `chart` | 1 | `none` |
| `instance` | `source_jvm_thread_pools` | `ADVANCED_READ_ONLY` | `source jvm-thread-pools --from <run/item>` | `bizSystemId`, `applicationId`, `instanceId` | `time_context` | 1 | `none` |
| `instance` | `source_process_remote_chart` | `ADVANCED_READ_ONLY` | `source process-remote-chart --from <run/item>` | `hostId`, `processName` | `time_context`, `chart` | 1 | `none` |
| `instance` | `source_trace_search` | `ADVANCED_READ_ONLY` | `source trace-search --from <run/item>` | `bizSystemId`, `applicationId`, `instanceId` | `time_context` | 1 | `none` |
| `instance_meta` | `source_host_chart` | `ADVANCED_READ_ONLY` | `source host-chart --from <run/item>` | `hostId` | `time_context`, `chart` | 1 | `none` |
| `instance_meta` | `source_host_info` | `ADVANCED_READ_ONLY` | `source host-info --from <run/item>` | `hostId` | `time_context` | 1 | `none` |
| `instance_meta` | `source_instance_meta` | `ADVANCED_READ_ONLY` | `source instance-meta --from <run/item>` | `applicationId`, `instanceId` | `time_context` | 1 | `instance_or_ip` |
| `instance_meta` | `source_jvm_thread_pools` | `ADVANCED_READ_ONLY` | `source jvm-thread-pools --from <run/item>` | `bizSystemId`, `applicationId`, `instanceId` | `time_context` | 1 | `none` |
| `instance_meta` | `source_process_remote_chart` | `ADVANCED_READ_ONLY` | `source process-remote-chart --from <run/item>` | `hostId`, `processName` | `time_context`, `chart` | 1 | `none` |
| `interface_item` | `source_action_decompose` | `ADVANCED_READ_ONLY` | `source action-decompose --from <run/item>` | `bizSystemId`, `applicationId`, `actionId` | `time_context` | 1 | `action_type` |
| `interface_item` | `source_action_response_quantile` | `ADVANCED_READ_ONLY` | `source action-response-quantile --from <run/item>` | `bizSystemId`, `applicationId`, `actionId` | `time_context` | 1 | `action_type` |
| `interface_item` | `source_trace_search` | `ADVANCED_READ_ONLY` | `source trace-search --from <run/item>` | `bizSystemId`, `applicationId`, `actionId` | `time_context` | 1 | `none` |
| `jvm_thread_pool` | `source_jvm_chart` | `ADVANCED_READ_ONLY` | `source jvm-chart --from <run/item>` | `bizSystemId`, `applicationId`, `instanceId`, `metricCategory` | `time_context`, `chart` | 1 | `none` |
| `nosql_component` | `source_nosql_deep` | `ADVANCED_READ_ONLY` | `source nosql-deep --from <run/item>` | `bizSystemId`, `componentSubtype`, `componentName` | `time_context` | 1 | `none` |
| `notify_template` | `source_alarm_delivery` | `ADVANCED_READ_ONLY` | `source alarm-delivery --from <run/item>` | `id`, `channelType` | `time_context` | 1 | `config` |
| `request_host` | `source_host_chart` | `ADVANCED_READ_ONLY` | `source host-chart --from <run/item>` | `hostId` | `time_context`, `chart` | 1 | `none` |
| `request_host` | `source_host_info` | `ADVANCED_READ_ONLY` | `source host-info --from <run/item>` | `hostId` | `time_context` | 1 | `none` |
| `request_info` | `source_request_deep` | `ADVANCED_READ_ONLY` | `source request-deep --from <run/item>` | `bizSystemId`, `applicationId`, `actionId` | `time_context` | 1 | `none` |
| `service_interface` | `source_action_decompose` | `ADVANCED_READ_ONLY` | `source action-decompose --from <run/item>` | `bizSystemId`, `applicationId`, `actionId` | `time_context` | 1 | `action_type` |
| `service_interface` | `source_action_response_quantile` | `ADVANCED_READ_ONLY` | `source action-response-quantile --from <run/item>` | `bizSystemId`, `applicationId`, `actionId` | `time_context` | 1 | `action_type` |
| `service_interface` | `source_request_deep` | `ADVANCED_READ_ONLY` | `source request-deep --from <run/item>` | `bizSystemId`, `applicationId`, `actionId` | `time_context` | 1 | `none` |
| `service_interface` | `source_trace_search` | `ADVANCED_READ_ONLY` | `source trace-search --from <run/item>` | `bizSystemId`, `applicationId`, `actionId` | `time_context` | 1 | `none` |
| `topo_line_item` | `source_edge_traces` | `ADVANCED_READ_ONLY` | `source edge-traces --from <run/item>` | `bizSystemId`, `callerBizSystemId` | `time_context` | 1 | `none` |
| `topo_line_item` | `source_topo_line` | `ADVANCED_READ_ONLY` | `source topo-line --from <run/item>` | `bizSystemId`, `callerBizSystemId`, `calleeBizSystemId` | `time_context` | 1 | `line` |
| `topology_edge` | `source_edge_traces` | `ADVANCED_READ_ONLY` | `source edge-traces --from <run/item>` | `bizSystemId`, `callerBizSystemId` | `time_context` | 1 | `none` |
| `topology_edge` | `source_topo_line` | `ADVANCED_READ_ONLY` | `source topo-line --from <run/item>` | `bizSystemId`, `callerBizSystemId`, `calleeBizSystemId` | `time_context` | 1 | `line` |
| `topology_node` | `source_global_problems` | `ADVANCED_READ_ONLY` | `source global-problems --from <run/item>` | `targetId`, `targetType` | `time_context` | 1 | `problem_target` |
| `topology_node` | `source_global_topo` | `ADVANCED_READ_ONLY` | `source global-topo --from <run/item>` | `nodeId` | `time_context` | 1 | `none` |
| `topology_node` | `source_log_overview` | `ADVANCED_READ_ONLY` | `source log-overview --from <run/item>` | `applicationId` | `time_context` | 1 | `none` |
| `trace` | `inspect_call_tree` | `CORE_LIVE` | `investigate --action inspect_call_tree --from <run/item>` | `bizSystemId`, `applicationId`, `actionGuid`, `traceId` | none | 1 | `none` |
| `trace` | `investigate_trace` | `CORE_LIVE` | `investigate --action investigate_trace --from <run/item>` | `bizSystemId`, `traceId`, `queryTimestamp` | none | 1 | `edge_sample` |
| `trace` | `source_trace_logs` | `ADVANCED_READ_ONLY` | `source trace-logs --from <run/item>` | `traceId`, `applicationId` | `time_context` | 1 | `none` |
| `trace` | `source_trace_snapshot` | `ADVANCED_READ_ONLY` | `source trace-snapshot-info --from <run/item>` | `bizSystemId`, `traceId` | `time_context` | 1 | `none` |
| `trace_locate` | `inspect_call_tree` | `CORE_LIVE` | `investigate --action inspect_call_tree --from <run/item>` | `bizSystemId`, `applicationId`, `actionGuid`, `traceId` | none | 1 | `none` |
| `trace_locate` | `source_trace_logs` | `ADVANCED_READ_ONLY` | `source trace-logs --from <run/item>` | `traceId`, `applicationId` | `time_context` | 1 | `none` |
| `trace_locate` | `source_trace_snapshot` | `ADVANCED_READ_ONLY` | `source trace-snapshot-info --from <run/item>` | `bizSystemId`, `traceId` | `time_context` | 1 | `none` |
| `trace_tree_node` | `source_trace_exceptions` | `ADVANCED_READ_ONLY` | `source trace-exceptions --from <run/item>` | `bizSystemId`, `treeId`, `traceId`, `queryTimestamp` | `time_context` | 1 | `none` |
| `trace_tree_node` | `source_trace_sql` | `ADVANCED_READ_ONLY` | `source trace-sql-info --from <run/item>` | `bizSystemId`, `treeId`, `traceId`, `queryTimestamp` | `time_context` | 1 | `none` |
| `trace_tree_node` | `source_trace_stack` | `ADVANCED_READ_ONLY` | `source trace-stack --from <run/item>` | `bizSystemId`, `treeId`, `traceId`, `queryTimestamp` | `time_context` | 1 | `none` |

Blocked transitions use the same contract and add a stable `reason_code` plus exact missing identity fields.
Legacy persisted `available_actions`, `action_contracts`, and `action_blockers` remain readable compatibility data; views and execution derive current truth from this Registry.
