# Runtime Transition Reference

This file is generated from the plain-Python Runtime Registry. Do not edit it by hand.
Transition contract version: `1`.

`AVAILABLE` means executable under the current Runtime contract; it is not a recommendation.
Every canonical invocation uses one strict `--from <run/item>` reference.

## Evidence kind policies

| Evidence kind | Policy |
| --- | --- |
| `action_chart` | `EVIDENCE_ONLY` |
| `agent_version` | `EVIDENCE_ONLY` |
| `alarm_detail` | `HAS_TRANSITIONS` |
| `alarm_event` | `HAS_TRANSITIONS` |
| `alarm_rules` | `EVIDENCE_ONLY` |
| `alarm_summary` | `EVIDENCE_ONLY` |
| `alarm_target_group` | `EVIDENCE_ONLY` |
| `apdex_series` | `EVIDENCE_ONLY` |
| `apm_profiles` | `EVIDENCE_ONLY` |
| `application_info` | `EVIDENCE_ONLY` |
| `business_system_candidate` | `HAS_TRANSITIONS` |
| `candidate` | `HAS_TRANSITIONS` |
| `error_smart_actions` | `EVIDENCE_ONLY` |
| `error_smart_exceptions` | `EVIDENCE_ONLY` |
| `error_trace` | `HAS_TRANSITIONS` |
| `external_dependency` | `HAS_TRANSITIONS` |
| `external_traces` | `EVIDENCE_ONLY` |
| `health_level_statistics` | `EVIDENCE_ONLY` |
| `health_window` | `EVIDENCE_ONLY` |
| `instance` | `HAS_TRANSITIONS` |
| `instance_agent_check` | `EVIDENCE_ONLY` |
| `instance_cpu_chart` | `EVIDENCE_ONLY` |
| `jvm_chart` | `EVIDENCE_ONLY` |
| `metric_series_point` | `EVIDENCE_ONLY` |
| `request_info` | `EVIDENCE_ONLY` |
| `trace` | `HAS_TRANSITIONS` |
| `trace_exception` | `EVIDENCE_ONLY` |
| `trace_locate` | `HAS_TRANSITIONS` |
| `trace_logs` | `EVIDENCE_ONLY` |
| `trace_snapshot_span` | `EVIDENCE_ONLY` |
| `trace_sql` | `EVIDENCE_ONLY` |
| `trace_stack` | `EVIDENCE_ONLY` |
| `trace_tree_node` | `HAS_TRANSITIONS` |

## Transition contracts

| Consumes | Transition | Surface | Invocation | Required identity | Required parameters | Budget | Predicate |
| --- | --- | --- | --- | --- | --- | ---: | --- |
| `alarm_detail` | `investigate_trace` | `CORE_LIVE` | `investigate --action investigate_trace --from <run/item>` | none | none | 1 | `candidate_required` |
| `alarm_detail` | `source_agent_version` | `ADVANCED_READ_ONLY` | `source agent-version --from <run/item>` | `bizSystemId`, `applicationId`, `instanceId` | `time_context` | 1 | `verified_instance_target` |
| `alarm_detail` | `source_alarm_metric_series` | `ADVANCED_READ_ONLY` | `source alarm-metric-series --from <run/item>` | `alarmEventId`, `metric`, `codeIndex`, `policyId`, `policyCheckMode`, `product`, `targetType`, `eventItems` | `time_context` | 1 | `none` |
| `alarm_detail` | `source_application_instances` | `ADVANCED_READ_ONLY` | `source application-instances --from <run/item>` | `bizSystemId`, `applicationId` | `time_context` | 1 | `none` |
| `alarm_detail` | `source_instance_cpu_chart` | `ADVANCED_READ_ONLY` | `source instance-cpu-chart --from <run/item>` | `bizSystemId`, `applicationId`, `instanceId` | `time_context` | 1 | `verified_instance_target` |
| `alarm_detail` | `source_jvm_chart` | `ADVANCED_READ_ONLY` | `source jvm-chart --from <run/item>` | `bizSystemId`, `applicationId`, `instanceId` | `time_context`, `chart` | 1 | `verified_instance_target` |
| `alarm_event` | `source_alarm_detail` | `ADVANCED_READ_ONLY` | `source alarm-detail --from <run/item>` | `alarmEventId` | `time_context` | 1 | `none` |
| `business_system_candidate` | `collect` | `CORE_LIVE` | `collect --from <run/item>` | `bizSystemId` | `time_context` | 3 | `none` |
| `business_system_candidate` | `source_apdex_series` | `ADVANCED_READ_ONLY` | `source apdex-series --from <run/item>` | `bizSystemId` | `time_context` | 1 | `none` |
| `business_system_candidate` | `source_error_smart_actions` | `ADVANCED_READ_ONLY` | `source error-smart-actions --from <run/item>` | `bizSystemId` | `time_context` | 1 | `none` |
| `business_system_candidate` | `source_error_smart_exceptions` | `ADVANCED_READ_ONLY` | `source error-smart-exceptions --from <run/item>` | `bizSystemId` | `time_context` | 1 | `none` |
| `business_system_candidate` | `source_health_level_statistics` | `ADVANCED_READ_ONLY` | `source health-level-statistics --from <run/item>` | `bizSystemId` | `time_context` | 1 | `none` |
| `business_system_candidate` | `source_performance_error_series` | `ADVANCED_READ_ONLY` | `source performance-error-series --from <run/item>` | `bizSystemId` | `time_context` | 1 | `none` |
| `business_system_candidate` | `source_performance_throughput_series` | `ADVANCED_READ_ONLY` | `source performance-throughput-series --from <run/item>` | `bizSystemId` | `time_context` | 1 | `none` |
| `business_system_candidate` | `source_recent_requests` | `ADVANCED_READ_ONLY` | `source recent-requests --from <run/item>` | `bizSystemId` | `time_context`, `ranking` | 1 | `none` |
| `candidate` | `investigate_trace` | `CORE_LIVE` | `investigate --action investigate_trace --from <run/item>` | `bizSystemId`, `applicationId`, `actionId`, `requestType` | none | 1 | `verified_trace_action` |
| `candidate` | `source_action_chart` | `ADVANCED_READ_ONLY` | `source action-charts --from <run/item>` | `applicationId`, `actionId` | `time_context`, `chart` | 1 | `none` |
| `candidate` | `source_apdex_series` | `ADVANCED_READ_ONLY` | `source apdex-series --from <run/item>` | `bizSystemId` | `time_context` | 1 | `none` |
| `candidate` | `source_application_info` | `ADVANCED_READ_ONLY` | `source application-info --from <run/item>` | `applicationId` | `time_context` | 1 | `none` |
| `candidate` | `source_application_instances` | `ADVANCED_READ_ONLY` | `source application-instances --from <run/item>` | `bizSystemId`, `applicationId` | `time_context` | 1 | `none` |
| `candidate` | `source_error_smart_actions` | `ADVANCED_READ_ONLY` | `source error-smart-actions --from <run/item>` | `bizSystemId` | `time_context` | 1 | `none` |
| `candidate` | `source_error_smart_exceptions` | `ADVANCED_READ_ONLY` | `source error-smart-exceptions --from <run/item>` | `bizSystemId` | `time_context` | 1 | `none` |
| `candidate` | `source_error_traces` | `ADVANCED_READ_ONLY` | `source error-traces --from <run/item>` | `bizSystemId`, `applicationId` | `time_context`, `error_name` | 1 | `none` |
| `candidate` | `source_external_calls` | `ADVANCED_READ_ONLY` | `source external-calls --from <run/item>` | `bizSystemId`, `applicationId` | `time_context` | 1 | `none` |
| `candidate` | `source_health_level_statistics` | `ADVANCED_READ_ONLY` | `source health-level-statistics --from <run/item>` | `bizSystemId` | `time_context` | 1 | `none` |
| `candidate` | `source_health_windows` | `ADVANCED_READ_ONLY` | `source health-windows --from <run/item>` | `bizSystemId`, `applicationId` | `time_context` | 1 | `none` |
| `candidate` | `source_instance_agent_check` | `ADVANCED_READ_ONLY` | `source instance-agent-check --from <run/item>` | `applicationId` | `time_context` | 1 | `none` |
| `candidate` | `source_performance_error_series` | `ADVANCED_READ_ONLY` | `source performance-error-series --from <run/item>` | `bizSystemId` | `time_context` | 1 | `none` |
| `candidate` | `source_performance_throughput_series` | `ADVANCED_READ_ONLY` | `source performance-throughput-series --from <run/item>` | `bizSystemId` | `time_context` | 1 | `none` |
| `candidate` | `source_recent_requests` | `ADVANCED_READ_ONLY` | `source recent-requests --from <run/item>` | `bizSystemId` | `time_context`, `ranking` | 1 | `none` |
| `candidate` | `source_request_info` | `ADVANCED_READ_ONLY` | `source request-info --from <run/item>` | `applicationId`, `actionId` | `time_context` | 1 | `none` |
| `error_trace` | `source_trace_locate` | `ADVANCED_READ_ONLY` | `source trace-locate --from <run/item>` | `bizSystemId`, `applicationId`, `traceGuid`, `timestampTrace` | `time_context` | 1 | `none` |
| `external_dependency` | `source_external_traces` | `ADVANCED_READ_ONLY` | `source external-traces --from <run/item>` | `bizSystemId`, `applicationId`, `componentName` | `time_context` | 1 | `none` |
| `instance` | `source_agent_version` | `ADVANCED_READ_ONLY` | `source agent-version --from <run/item>` | `bizSystemId`, `applicationId`, `instanceId` | `time_context` | 1 | `none` |
| `instance` | `source_instance_cpu_chart` | `ADVANCED_READ_ONLY` | `source instance-cpu-chart --from <run/item>` | `bizSystemId`, `applicationId`, `instanceId` | `time_context` | 1 | `none` |
| `instance` | `source_jvm_chart` | `ADVANCED_READ_ONLY` | `source jvm-chart --from <run/item>` | `bizSystemId`, `applicationId`, `instanceId` | `time_context`, `chart` | 1 | `none` |
| `trace` | `inspect_call_tree` | `CORE_LIVE` | `investigate --action inspect_call_tree --from <run/item>` | `bizSystemId`, `applicationId`, `actionGuid`, `traceId` | none | 1 | `none` |
| `trace` | `source_trace_logs` | `ADVANCED_READ_ONLY` | `source trace-logs --from <run/item>` | `traceId` | `time_context` | 1 | `none` |
| `trace` | `source_trace_snapshot` | `ADVANCED_READ_ONLY` | `source trace-snapshot-info --from <run/item>` | `bizSystemId`, `traceId` | `time_context` | 1 | `none` |
| `trace_locate` | `inspect_call_tree` | `CORE_LIVE` | `investigate --action inspect_call_tree --from <run/item>` | `bizSystemId`, `applicationId`, `actionGuid`, `traceId` | none | 1 | `none` |
| `trace_locate` | `source_trace_logs` | `ADVANCED_READ_ONLY` | `source trace-logs --from <run/item>` | `traceId` | `time_context` | 1 | `none` |
| `trace_locate` | `source_trace_snapshot` | `ADVANCED_READ_ONLY` | `source trace-snapshot-info --from <run/item>` | `bizSystemId`, `traceId` | `time_context` | 1 | `none` |
| `trace_tree_node` | `source_trace_exceptions` | `ADVANCED_READ_ONLY` | `source trace-exceptions --from <run/item>` | `bizSystemId`, `treeId`, `traceId`, `queryTimestamp` | `time_context` | 1 | `none` |
| `trace_tree_node` | `source_trace_sql` | `ADVANCED_READ_ONLY` | `source trace-sql-info --from <run/item>` | `bizSystemId`, `treeId`, `traceId`, `queryTimestamp` | `time_context` | 1 | `none` |
| `trace_tree_node` | `source_trace_stack` | `ADVANCED_READ_ONLY` | `source trace-stack --from <run/item>` | `bizSystemId`, `treeId`, `traceId`, `queryTimestamp` | `time_context` | 1 | `none` |

Blocked transitions use the same contract and add a stable `reason_code` plus exact missing identity fields.
Legacy persisted `available_actions`, `action_contracts`, and `action_blockers` remain readable compatibility data; views and execution derive current truth from this Registry.
