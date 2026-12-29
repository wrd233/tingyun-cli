from __future__ import annotations

import json
from typing import Any, Dict, Mapping, Optional, Tuple
from .candidates import is_inspect_call_tree_eligible, is_investigate_trace_eligible
from .item_catalog import ItemCatalogError, resolve_item
from .investigation_sources import PATHS, ERROR_PATHS, investigation_request, validate_options
# --- v1.5 Track A ---
from .diag_sources import DIAG_ROUTES, diag_request, required as required_identity
# --- v1.5 Track B ---
from .config_sources import CONFIG_ROUTES, config_request
from .runtime_sources import ROUTES, runtime_request
from .source_capabilities import (
    action_chart_request,
    agent_version_request,
    alarm_config_catalog_request,
    alarm_event_detail_request,
    alarm_events_request,
    alarm_metric_series_request,
    alarm_rules_request,
    alarm_summary_request,
    apdex_series_request,
    apm_profiles_request,
    application_info_request,
    application_instances_request,
    error_smart_request,
    error_traces_request,
    external_traces_request,
    external_uri_request,
    health_level_statistics_request,
    health_windows_request,
    instance_agent_check_request,
    instance_cpu_chart_request,
    jvm_chart_request,
    performance_timeseries_requests,
    recent_request_ranking_request,
    request_info_request,
    trace_exceptions_request,
    trace_locate_request,
    trace_logs_request,
    trace_snapshot_request,
    trace_sql_request,
    trace_stack_request,
)
from .storage import RunStore
from .time_context import resolve_time_context
from .transitions import evaluate_item_transitions, source_command_for_runtime_capability


class Blocked(Exception):
    pass


def _local_blocked_plan(command: str, reason_code: str) -> Dict[str, Any]:
    return {
        "schema_version": 1,
        "command": command,
        "status": "BLOCKED",
        "reason_code": reason_code,
        "live_request_count": 0,
    }


def _validated_source(store, source_run_id, source_item_ref):
    try:
        source = _resolve_source(store, source_run_id, source_item_ref)
    except ItemCatalogError as exc:
        raise Blocked(exc.reason_code) from exc
    except (FileNotFoundError, KeyError) as exc:
        raise Blocked("INVALID_SOURCE_REF") from exc
    return source


def _validated_time(time_context_value, clock):
    try:
        time_context = resolve_time_context(time_context_value, clock or __import__("time"))
    except ValueError as exc:
        raise Blocked("UNSUPPORTED_TIME_SHAPE") from exc
    return time_context


def _validate_collect_inputs(
    store: RunStore,
    source_run_id: str,
    source_item_ref: str,
    time_context_value: str,
    *,
    clock=None,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    source = _validated_source(store, source_run_id, source_item_ref)
    time_context = _validated_time(time_context_value, clock)
    return source, time_context


def _validate_investigate_inputs(store: RunStore, source_run_id: str, source_item_ref: str, action: str) -> Dict[str, Any]:
    source = _validated_source(store, source_run_id, source_item_ref)
    projection = evaluate_item_transitions(source, f"{source_run_id}/{source_item_ref}")
    available = {row["transition_id"] for row in projection["transitions"]}
    if action not in available:
        blocker = next(
            (
                row
                for row in projection["blocked_transitions"]
                if row.get("transition_id") == action
            ),
            None,
        )
        raise Blocked(str(blocker.get("reason_code")) if blocker else "INVALID_ACTION")
    if action not in {"investigate_trace", "inspect_call_tree"}:
        raise Blocked("ACTION_NOT_STABLE")
    if not _action_identity_complete(source, action):
        raise Blocked("ACTION_IDENTITY_INCOMPLETE")
    return source


def _validate_source_inputs(
    store: RunStore,
    capability: str,
    source_run_id: Optional[str],
    source_item_ref: Optional[str],
    time_context_value: str,
    *,
    ranking: str,
    page: int = 1,
    event_type: str = "1,4,7",
    chart: Optional[str] = None,
    error_name: Optional[str] = None,
    options=None,
    clock=None,
) -> Tuple[Optional[Dict[str, Any]], Dict[str, Any], Dict[str, Any], str, str, Dict[str, Any], int]:
    try:
        public_capability = source_command_for_runtime_capability(capability)
    except KeyError as exc:
        raise Blocked("CAPABILITY_NOT_EXPOSED") from exc
    time_context = _validated_time(time_context_value, clock)
    source = None
    request_budget = 1
    if capability == "deploy_hosts" and (source_run_id or source_item_ref):
        raise Blocked("INVALID_SOURCE_OPTION")
    global_entry = capability == "global_topo" and not (source_run_id or source_item_ref)
    # --- v1.5 Track B ---
    if capability in CONFIG_ROUTES:
        global_entry = not (source_run_id or source_item_ref)
    if not global_entry and capability not in {"deploy_hosts", "alarm_events", "alarm_rules", "alarm_config_catalog", "apm_profiles", "alarm_summary"}:
        if not source_run_id or not source_item_ref:
            raise Blocked("SOURCE_IDENTITY_INCOMPLETE")
        # --- v1.5 Track B ---
        if capability in CONFIG_ROUTES:
            try:
                resolved = resolve_item(store.root, f"{source_run_id}/{source_item_ref}")
            except ItemCatalogError as exc:
                raise Blocked("INVALID_SOURCE_REF") from exc
            if (resolved.manifest.get("run_id") != source_run_id
                    or resolved.manifest.get("overall") not in ("SUCCESS", "PARTIAL")
                    or resolved.artifact.get("status") != "SUCCESS"
                    or not any(d.get("path") == resolved.evidence_ref and d.get("status") == "SUCCESS"
                               for d in resolved.manifest.get("artifacts", []))):
                raise Blocked("INVALID_SOURCE_REF")
            source = resolved.item
        else:
            source = _validated_source(store, source_run_id, source_item_ref)
        projection = evaluate_item_transitions(
            source, f"{source_run_id}/{source_item_ref}"
        )
        available = next(
            (
                row
                for row in projection["transitions"]
                if row.get("invocation", {}).get("capability") == public_capability
            ),
            None,
        )
        if available is None:
            blocker = next(
                (
                    row
                    for row in projection["blocked_transitions"]
                    if row.get("invocation", {}).get("capability") == public_capability
                ),
                None,
            )
            raise Blocked(
                str(blocker.get("reason_code"))
                if blocker
                else "SOURCE_TRANSITION_NOT_AVAILABLE"
            )
        request_budget = int(available["logical_request_budget"])
    try:
        request, artifact_name, artifact_kind, metadata = _source_request_for_capability(
            capability,
            source,
            time_context,
            ranking=ranking,
            page=page,
            event_type=event_type,
            chart=chart,
            error_name=error_name,
            options=options,
        )
    except ValueError as exc:
        code = str(exc)
        raise Blocked(code if code.isupper() else "SOURCE_IDENTITY_INCOMPLETE") from exc
    if source is not None:
        metadata["continuation_from"] = {"run_id": source_run_id, "item_ref": source_item_ref}
    return source, time_context, request, artifact_name, artifact_kind, metadata, request_budget


def _source_request_for_capability(
    capability: str,
    source: Optional[Dict[str, Any]],
    time_context: Dict[str, Any],
    *,
    ranking: str,
    page: int = 1,
    event_type: str = "1,4,7",
    chart: Optional[str] = None,
    error_name: Optional[str] = None,
    options=None,
) -> Tuple[Dict[str, Any], str, str, Dict[str, Any]]:
    identity = (source or {}).get("wire_identity", {})
    parent = {"source_run_id": (source or {}).get("source_run_id"), "source_item_ref": (source or {}).get("item_ref")}
    if isinstance((source or {}).get("trace_sample"), Mapping):
        parent["trace_sample"] = dict(source["trace_sample"])
    opts = dict(options or {})
    if capability in ERROR_PATHS and error_name is not None:
        opts["error_name"] = error_name
    validate_options(capability, page, opts)
    # --- v1.5 Track A ---
    if capability in DIAG_ROUTES:
        return diag_request(capability, source, time_context, page, chart, opts)
    # --- v1.5 Track B ---
    if capability in CONFIG_ROUTES:
        if chart is not None or error_name is not None:
            raise ValueError("INVALID_SOURCE_OPTION")
        return config_request(capability, source, time_context, page, opts)
    if capability in ROUTES:
        return runtime_request(capability, source, time_context, page, chart, opts)
    if capability in PATHS:
        request = investigation_request(capability, source, time_context, page, opts)
        metadata = {"capability": capability, "business_system_id": identity["bizSystemId"],
                    "application_id": identity.get("applicationId"), **parent}
        if capability == "trace_search":
            metadata["page_size"] = request["body"]["page"]["size"]
            metadata["bound_identity"] = {
                k: identity[k] for k in ("bizSystemId", "applicationId", "instanceId", "actionId")
                if identity.get(k) not in (None, "")
            }
            if "actionTypes" in request["body"]["labels"]:
                metadata["bound_identity"]["actionType"] = request["body"]["labels"]["actionTypes"][0]
        return request, capability + ".json", capability, metadata
    if capability == "alarm_events":
        if type(page) is not int or not 1 <= page <= 20:
            raise ValueError("INVALID_PAGE")
        return alarm_events_request(time_context, page_number=page, event_type=event_type), "alarm_events.json", "alarm_events", {"capability": "list_alarm_events", "page_number": page, "page_size": 10, "event_type": event_type}
    if capability in {"performance_error_series", "performance_throughput_series"}:
        biz_id = identity.get("bizSystemId")
        if not biz_id:
            raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
        requests = performance_timeseries_requests(str(biz_id), time_context)
        is_error = capability == "performance_error_series"
        return requests[1 if is_error else 2], f"{capability}.json", capability, {"capability": capability, "business_system_id": str(biz_id), "metric": "error_rate" if is_error else "throughput", "unit": "percent" if is_error else "per_second", "aggregation": "series", "semantic_status": "VERIFIED", **parent}
    if capability == "alarm_detail":
        alarm_id = identity.get("alarmEventId")
        if not alarm_id:
            raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
        return alarm_event_detail_request(str(alarm_id), time_context), "alarm_detail.json", "alarm_detail", {"capability": "read_alarm_event_detail", "alarm_id": str(alarm_id), "business_system_id": identity.get("bizSystemId"), "application_id": identity.get("applicationId"), **parent}
    if capability == "alarm_metric_series":
        required = ("alarmEventId", "metric", "codeIndex", "policyId", "policyCheckMode", "product", "targetType", "eventItems")
        if any(identity.get(field) in (None, "", []) for field in required):
            raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
        return alarm_metric_series_request(identity, time_context), "alarm_metric_series.json", "alarm_metric_series", {"capability": "read_alarm_metric_series", "alarm_id": str(identity["alarmEventId"]), "metric": identity["metric"], "unit": identity.get("unit", "UNKNOWN"), "semantic_status": "UNKNOWN", **parent}
    if capability == "recent_requests":
        biz_id = identity.get("bizSystemId")
        if not biz_id:
            raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
        return recent_request_ranking_request(str(biz_id), time_context, ranking=ranking), "recent_requests.json", "recent_requests", {"capability": "list_recent_requests", "ranking": ranking, "business_system_id": str(biz_id), **parent}
    if capability in {"application_instances", "external_calls"}:
        biz_id, app_id = identity.get("bizSystemId"), identity.get("applicationId")
        if not biz_id or not app_id:
            raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
        metadata = {"capability": "read_application_overview" if capability == "application_instances" else "list_external_calls", "business_system_id": str(biz_id), "application_id": str(app_id), **parent}
        if capability == "application_instances":
            return application_instances_request(str(biz_id), str(app_id), time_context), "instance_context.json", "instance_context", metadata
        request = external_uri_request(str(biz_id), str(app_id), time_context)
        if source.get("kind") == "app_component":
            metadata["component"] = {k: identity[k] for k in ("componentType", "componentSubtype", "componentName")}
            request["body"].update(componentName=identity["componentName"], instanceId="0", opName="")
        return request, "external_calls.json", "external_calls", metadata
    if capability in {"trace_exceptions", "trace_stack"}:
        if (source or {}).get("kind") != "trace_tree_node":
            raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
        required = ("bizSystemId", "treeId", "traceId", "queryTimestamp")
        if any(identity.get(field) in (None, "") for field in required):
            raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
        metadata = {"capability": "list_trace_exceptions" if capability == "trace_exceptions" else "get_trace_stack", "business_system_id": str(identity["bizSystemId"]), "tree_id": str(identity["treeId"]), "trace_id": str(identity["traceId"]), "query_timestamp": identity["queryTimestamp"], **parent}
        if capability == "trace_exceptions":
            return trace_exceptions_request(identity, time_context), "trace_exceptions.json", "trace_exceptions", metadata
        return trace_stack_request(identity, time_context), "trace_stack.json", "trace_stack", metadata
    if capability == "jvm_chart":
        if chart == "thread_pool":
            if source.get("kind") != "jvm_thread_pool":
                raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
            parent["metricCategory"] = required_identity(identity, "metricCategory")
        elif not _is_verified_instance_source(source):
            raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
        required = ("bizSystemId", "applicationId", "instanceId")
        if any(identity.get(field) in (None, "") for field in required):
            raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
        return jvm_chart_request(chart, identity, time_context), "jvm_chart.json", "jvm_chart", {"capability": "read_jvm_chart", "chart": chart, "business_system_id": str(identity["bizSystemId"]), "application_id": str(identity["applicationId"]), "instance_id": str(identity["instanceId"]), **parent}
    if capability == "application_info":
        application_id = identity.get("applicationId")
        if application_id in (None, ""):
            raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
        return application_info_request(str(application_id)), "application_info.json", "application_info", {"capability": "read_application_info", "application_id": str(application_id), "business_system_id": identity.get("bizSystemId"), **parent}
    if capability == "health_windows":
        biz_id, app_id = identity.get("bizSystemId"), identity.get("applicationId")
        if not biz_id or not app_id:
            raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
        return health_windows_request(str(biz_id), str(app_id), time_context), "health_windows.json", "health_windows", {"capability": "read_health_windows", "business_system_id": str(biz_id), "application_id": str(app_id), **parent}
    if capability == "agent_version":
        if not _is_verified_instance_source(source) or identity.get("instanceId") in (None, ""):
            raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
        return agent_version_request(str(identity["instanceId"])), "agent_version.json", "agent_version", {"capability": "read_agent_version", "business_system_id": identity.get("bizSystemId"), "application_id": identity.get("applicationId"), "instance_id": str(identity["instanceId"]), **parent}
    if capability == "instance_cpu_chart":
        if not _is_verified_instance_source(source):
            raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
        required = ("bizSystemId", "applicationId", "instanceId")
        if any(identity.get(field) in (None, "") for field in required):
            raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
        return instance_cpu_chart_request(identity, time_context), "instance_cpu_chart.json", "instance_cpu_chart", {"capability": "read_instance_cpu_chart", "business_system_id": str(identity["bizSystemId"]), "application_id": str(identity["applicationId"]), "instance_id": str(identity["instanceId"]), **parent}
    if capability == "trace_sql":
        if (source or {}).get("kind") != "trace_tree_node":
            raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
        required = ("bizSystemId", "treeId", "traceId", "queryTimestamp")
        if any(identity.get(field) in (None, "") for field in required):
            raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
        return trace_sql_request(identity, time_context), "trace_sql.json", "trace_sql", {"capability": "read_trace_sql", "business_system_id": str(identity["bizSystemId"]), "trace_id": str(identity["traceId"]), "tree_id": str(identity["treeId"]), "query_timestamp": identity["queryTimestamp"], **parent}
    if capability == "trace_snapshot":
        if (source or {}).get("kind") not in {"trace", "trace_locate"}:
            raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
        required = ("bizSystemId", "traceId")
        if any(identity.get(field) in (None, "") for field in required):
            raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
        return trace_snapshot_request(identity, time_context), "trace_snapshot.json", "trace_snapshot", {"capability": "read_trace_snapshot", "business_system_id": str(identity["bizSystemId"]), "trace_id": str(identity["traceId"]), **parent}
    if capability in {"alarm_rules", "alarm_config_catalog", "apm_profiles"}:
        if capability == "alarm_rules":
            return alarm_rules_request(), "alarm_rules.json", "alarm_rules", {"capability": "read_alarm_rules"}
        if capability == "alarm_config_catalog":
            return alarm_config_catalog_request(), "alarm_config_catalog.json", "alarm_config_catalog", {"capability": "read_alarm_config_catalog"}
        return apm_profiles_request(), "apm_profiles.json", "apm_profiles", {"capability": "read_apm_profiles"}
    if capability == "request_info":
        required = ("applicationId", "actionId")
        if any(identity.get(field) in (None, "") for field in required):
            raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
        return request_info_request(identity, time_context), "request_info.json", "request_info", {"capability": "read_request_info", "business_system_id": identity.get("bizSystemId"), "application_id": str(identity["applicationId"]), "action_id": str(identity["actionId"]), **parent}
    if capability == "action_chart":
        required = ("applicationId", "actionId")
        if any(identity.get(field) in (None, "") for field in required):
            raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
        return action_chart_request(chart, identity, time_context), "action_chart.json", "action_chart", {"capability": "read_action_chart", "chart": chart, "business_system_id": identity.get("bizSystemId"), "application_id": str(identity["applicationId"]), "action_id": str(identity["actionId"]), **parent}
    if capability == "apdex_series":
        biz_id = identity.get("bizSystemId")
        if not biz_id:
            raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
        return apdex_series_request(str(biz_id), time_context), "apdex_series.json", "apdex_series", {"capability": "read_apdex_series", "business_system_id": str(biz_id), **parent}
    if capability == "external_traces":
        if (source or {}).get("kind") not in ("external_dependency", "app_component"):
            raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
        required = ("bizSystemId", "applicationId", "componentName")
        if any(identity.get(field) in (None, "") for field in required):
            raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
        size = opts.get("page_size", 20)
        request = external_traces_request(identity, time_context, page=page, page_size=size)
        metadata = {"capability": "read_external_traces", "business_system_id": str(identity["bizSystemId"]),
                    "application_id": str(identity["applicationId"]), "component_name": identity["componentName"],
                    "page_size": size, **parent}
        return request, "external_traces.json", "external_traces", metadata
    if capability in {"error_smart_actions", "error_smart_exceptions"}:
        biz_id = identity.get("bizSystemId")
        if not biz_id:
            raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
        kind = "actions" if capability == "error_smart_actions" else "exceptions"
        request = error_smart_request(kind, str(biz_id), str(identity.get("bizSystemName") or ""), identity.get("applicationId"), time_context)
        return request, f"{capability}.json", capability, {"application_id": identity.get("applicationId"), "capability": "read_error_smart_actions" if capability == "error_smart_actions" else "read_error_smart_exceptions", "business_system_id": str(biz_id), "business_system_name": identity.get("bizSystemName") or "", **parent}
    if capability == "instance_agent_check":
        application_id = identity.get("applicationId")
        if application_id in (None, ""):
            raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
        return instance_agent_check_request(str(application_id)), "instance_agent_check.json", "instance_agent_check", {"capability": "read_instance_agent_check", "application_id": str(application_id), "business_system_id": identity.get("bizSystemId"), **parent}
    if capability == "health_level_statistics":
        biz_id = identity.get("bizSystemId")
        if not biz_id:
            raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
        return health_level_statistics_request(str(biz_id), time_context), "health_level_statistics.json", "health_level_statistics", {"capability": "read_health_level_statistics", "business_system_id": str(biz_id), **parent}
    if capability == "alarm_summary":
        return alarm_summary_request(chart, time_context), "alarm_summary.json", "alarm_summary", {"capability": "read_alarm_summary", "chart": chart}
    if capability == "trace_logs":
        if (source or {}).get("kind") not in {"trace", "trace_locate"} or identity.get("traceId") in (None, ""):
            raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
        if not identity.get("applicationId"):
            raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
        legacy = (source.get("source") or {}).get("capability") == "trace_search"
        return trace_logs_request(identity, time_context, trace_filter=legacy), "trace_logs.json", "trace_logs", {"capability": "read_trace_logs", "trace_filter": legacy, "application_id": identity.get("applicationId"), "business_system_id": identity.get("bizSystemId"), "trace_id": str(identity["traceId"]), **parent}
    if capability == "error_traces":
        biz_id, app_id = identity.get("bizSystemId"), identity.get("applicationId")
        if not biz_id or not app_id:
            raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
        if not error_name:
            raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
        return error_traces_request(str(biz_id), str(app_id), error_name, time_context), "error_traces.json", "error_traces", {"capability": "read_error_traces", "business_system_id": str(biz_id), "application_id": str(app_id), "error_name": error_name, **parent}
    if capability == "trace_locate":
        if (source or {}).get("kind") != "error_trace":
            raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
        required = ("traceGuid", "timestampTrace")
        if any(identity.get(field) in (None, "") for field in required):
            raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
        metadata = {
            "capability": "read_trace_locate",
            "business_system_id": identity.get("bizSystemId"),
            "application_id": identity.get("applicationId"),
            "trace_guid": str(identity["traceGuid"]),
            "query_timestamp": identity["timestampTrace"],
            "time_period": time_context["endpoint"]["timePeriod"],
            "end_time": time_context["endpoint"]["endTime"],
            **parent,
        }
        return trace_locate_request(identity, time_context), "trace_locate.json", "trace_locate", metadata
    raise ValueError("CAPABILITY_NOT_EXPOSED")


def _is_verified_instance_source(source: Optional[Mapping[str, Any]]) -> bool:
    if not isinstance(source, Mapping):
        return False
    if source.get("kind") == "instance":
        return True
    identity = source.get("wire_identity")
    return (
        source.get("kind") == "alarm_detail"
        and isinstance(identity, Mapping)
        and identity.get("targetType") == "$$application_instance"
    )


def _resolve_source(store: RunStore, run_id: str, item_ref: str) -> Dict[str, Any]:
    try:
        resolved = resolve_item(store.root, f"{run_id}/{item_ref}")
        if (resolved.manifest.get("overall") not in ("SUCCESS", "PARTIAL")
                or resolved.artifact.get("status") != "SUCCESS"):
            raise Blocked("INVALID_SOURCE_REF")
        return resolved.item
    except ItemCatalogError as exc:
        invalid_but_non_path_legacy_pair = (
            exc.reason_code == "INVALID_TYPED_REF"
            and "/" not in run_id
            and "\\" not in run_id
            and "/" not in item_ref
            and "\\" not in item_ref
        )
        if exc.reason_code in {"RUN_NOT_FOUND", "ITEM_NOT_FOUND"} or invalid_but_non_path_legacy_pair:
            raise KeyError(item_ref) from exc
        raise


def _read_manifest(store: RunStore, run_id: str) -> Dict[str, Any]:
    path = store.run_path(run_id) / "manifest.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def _action_identity_complete(source: Dict[str, Any], action: str) -> bool:
    if action == "investigate_trace":
        return source.get("kind") == "trace" or is_investigate_trace_eligible(source)
    if action == "inspect_call_tree":
        return is_inspect_call_tree_eligible(source)
    return False
