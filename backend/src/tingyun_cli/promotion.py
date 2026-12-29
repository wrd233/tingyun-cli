from __future__ import annotations

from typing import Any, Dict

# --- v1.5 Track A ---
from .diag_sources import DIAG_ROUTES, method_for, endpoint_id as diag_id
# --- v1.5 Track B ---
from .config_sources import CONFIG_ROUTES
from .runtime_sources import ROUTES, route_id
from .investigation_sources import PATHS, endpoint_id


def promotion_matrix(*, include_deltas=True) -> Dict[str, Dict[str, Any]]:
    """All consolidated runtime promotion rows (v1.5 Track A + Track B included in canonical ledgers)."""
    pending_a = [
        _advanced(kind + "_" + variant, diag_id(method_for(kind, variant), path), kind)
        for kind, routes in DIAG_ROUTES.items() if include_deltas for variant, path in routes.items()
    ]
    pending_b = [
        _advanced(kind + "_" + mode.replace("-", "_"), route.endpoint_id, kind, variants={"mode": [mode]})
        for kind, routes in CONFIG_ROUTES.items() if include_deltas for mode, route in routes.items()
    ]
    rows = [
        *pending_a,
        *pending_b,
        *(_advanced(kind + "_" + variant, route_id(path), kind)
          for kind, routes in ROUTES.items() for variant, path in routes.items()),
        *(_advanced(name, endpoint_id(name), "search_trace_candidates" if name == "trace_search" else name) for name in PATHS),
        _core("read_response_timeseries", "ep_post_server_api_application_charts_response", "read_performance_timeseries"),
        _advanced("read_error_timeseries", "ep_post_server_api_application_charts_error", "read_performance_timeseries"),
        _advanced("read_throughput_timeseries", "ep_post_server_api_application_charts_throught", "read_performance_timeseries"),
        _advanced("list_alarm_events", "ep_post_nalarm_api_event_tracelist", "list_alarm_events", variants={"event_type": ["1,4,7", "2,3,5,6"]}),
        _advanced("read_alarm_event_detail", "ep_post_nalarm_api_event_trace", "read_alarm_event_detail"),
        _advanced("read_alarm_metric_series", "ep_post_nalarm_api_event_metric_chart", "read_alarm_event_detail"),
        _advanced("read_application_overview", "ep_post_server_api_application_instance_select", "read_application_overview"),
        _advanced("list_recent_request_response", "ep_post_server_api_webaction_list_responselist", "list_recent_requests"),
        _advanced("list_recent_request_error", "ep_post_server_api_webaction_list_errorlist", "list_recent_requests", lineage="NOT_INHERITED"),
        _advanced("list_recent_request_throughput", "ep_post_server_api_webaction_list_throughtlist", "list_recent_requests", lineage="NOT_INHERITED"),
        _advanced("list_external_calls", "ep_post_server_api_application_ext_urilist", "list_external_calls"),
        _advanced("list_trace_exceptions", "ep_post_server_api_action_trace_detail_exceptions", "list_trace_exceptions"),
        _advanced("get_trace_stack", "ep_post_server_api_action_trace_detail_stacktraces", "get_trace_stack"),
        _advanced("read_jvm_chart", "ep_post_server_api_instance_jvm_chart", "read_jvm_chart", variants={"chart": ["heap", "gc", "threads", "session", *(["thread_pool"] if include_deltas else [])]}),
        _advanced("read_application_info", "ep_post_server_api_graph_information", "read_application_info"),
        _advanced("read_agent_version", "ep_post_server_api_action_trace_detail_queryagentversioninfo", "read_agent_version"),
        _advanced("read_instance_cpu_chart", "ep_post_server_api_instance_cpu_chart", "read_instance_cpu_chart"),
        _advanced("read_health_windows", "ep_post_server_api_health_simpletrace", "read_health_windows"),
        _advanced("read_trace_sql", "ep_post_server_api_action_trace_detail_tracesqlinfo", "read_trace_sql"),
        _advanced("read_trace_snapshot", "ep_post_server_api_action_trace_detail_snapshottimeinfo", "read_trace_snapshot"),
        _advanced("read_alarm_rules", "ep_post_nalarm_api_config_setting_pagelist", "read_alarm_rules"),
        _advanced("read_alarm_config_catalog", "ep_post_nalarm_api_config_setting_initview", "read_alarm_config_catalog"),
        _advanced("read_request_info", "ep_post_server_api_graph_information", "read_request_info", variants={"variant": ["application_info", "request_info"]}),
        _advanced("read_action_chart", "ep_post_server_api_graph_query_diagram", "read_action_chart", variants={"chart": ["request_trace_type", "response_time_breakdown", "throughput_diagram"]}),
        _advanced("read_apdex_series", "ep_post_server_api_application_charts_apdex", "read_apdex_series"),
        _advanced("read_external_traces", "ep_post_server_api_external_trace", "read_external_traces"),
        _advanced("read_error_smart_actions", "ep_post_server_api_error_smart_action_list", "read_error_smart_actions"),
        _advanced("read_error_smart_exceptions", "ep_post_server_api_error_smart_errorandexception_list", "read_error_smart_exceptions"),
        _advanced("read_apm_profiles", "ep_post_server_api_apm_profile_search", "read_apm_profiles"),
        _advanced("read_instance_agent_check", "ep_post_server_api_data_instance_istingyunagent", "read_instance_agent_check"),
        _advanced("read_health_level_statistics", "ep_post_server_api_health_healthlevelstatistics", "read_health_level_statistics"),
        _advanced("read_alarm_summary", "ep_post_nalarm_api_event_trace_triggerchartstate", "read_alarm_summary", variants={"chart": ["trigger", "count"]}),
        _advanced("read_alarm_summary_count", "ep_post_nalarm_api_event_trace_countstate", "read_alarm_summary", variants={"chart": ["count"]}),
        _advanced("read_trace_logs", "ep_post_server_api_data_logtrace_searchlogtrace", "read_trace_logs"),
        _advanced("read_error_traces", "ep_post_server_api_errortrace", "read_error_traces"),
        _advanced("read_trace_locate", "ep_post_server_api_action_trace_detail", "get_trace_detail", variants={"variant": ["locate_by_guid"]}),
        _research("list_component_operations", "list_component_operations", "uneven DB/NoSQL/MQ evidence depth", safety="READ"),
        _research("overview.max", "read_performance_timeseries", "unit and aggregation semantics are not confirmed", safety="READ"),
        _rejected("manage_alarm_rules", "manage_alarm_rules", "Tingyun mutation is forbidden", safety="WRITE"),
    ]
    return {row["capability"]: row for row in rows}


def _core(capability: str, endpoint_id: str, protocol_capability: str) -> Dict[str, Any]:
    return {"capability": capability, "protocol_capability": protocol_capability, "runtime_status": "CORE_LIVE_VALIDATED", "promotion_status": "SUPERSEDED_BY_MAIN", "endpoint_id": endpoint_id, "access": "READ"}


def _advanced(capability: str, endpoint_id: str, protocol_capability: str, *, lineage: str = "SCOPED", variants: Dict[str, Any] = None) -> Dict[str, Any]:
    row = {"capability": capability, "protocol_capability": protocol_capability, "runtime_status": "ADVANCED_READ_ONLY", "promotion_status": "PORTED_ADVANCED_READ_ONLY", "endpoint_id": endpoint_id, "access": "READ", "verification": "EXISTING_PROTOCOL_EVIDENCE", "lineage": lineage}
    if variants:
        row["variants"] = variants
    return row


def _research(capability: str, protocol_capability: str, reason: str, *, safety: str) -> Dict[str, Any]:
    return {"capability": capability, "protocol_capability": protocol_capability, "runtime_status": "RESEARCH_ONLY", "promotion_status": "PORTED_RESEARCH_ONLY", "reason": reason, "access": safety}


def _rejected(capability: str, protocol_capability: str, reason: str, *, safety: str) -> Dict[str, Any]:
    return {"capability": capability, "protocol_capability": protocol_capability, "runtime_status": "REJECTED", "promotion_status": "REJECTED_WITH_REASON", "reason": reason, "access": safety}
