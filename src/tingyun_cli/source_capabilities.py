from __future__ import annotations

import time
from typing import Any, Dict, List, Mapping


def performance_timeseries_requests(biz_system_id: str, time_context: Mapping[str, Any]) -> List[Dict[str, Any]]:
    return [
        _business_chart_request("ep_post_server_api_application_charts_response", "/server-api/application/charts/response", biz_system_id, time_context, advanced=False),
        _business_chart_request("ep_post_server_api_application_charts_error", "/server-api/application/charts/error", biz_system_id, time_context),
        _business_chart_request("ep_post_server_api_application_charts_throught", "/server-api/application/charts/throught", biz_system_id, time_context),
    ]


def alarm_events_request(time_context: Mapping[str, Any], *, page_number: int = 1, page_size: int = 10, event_type: str = "1,4,7") -> Dict[str, Any]:
    endpoint = time_context["endpoint"]
    return _advanced({"endpoint_id": "ep_post_nalarm_api_event_tracelist", "method": "POST", "path": "/nalarm-api/event/traceList", "body_kind": "form", "body": {"pageNumber": str(page_number), "pageSize": str(page_size), "timePeriod": str(endpoint["timePeriod"]), "endTime": _end_time_seconds(time_context), "eventType": event_type, "frequent": "0", "lang": "zh_CN"}})


def alarm_event_detail_request(alarm_event_id: str, time_context: Mapping[str, Any]) -> Dict[str, Any]:
    endpoint = time_context["endpoint"]
    return _advanced({"endpoint_id": "ep_post_nalarm_api_event_trace", "method": "POST", "path": "/nalarm-api/event/trace", "body_kind": "form", "body": {"id": str(alarm_event_id), "timePeriod": str(endpoint["timePeriod"]), "endTime": _end_time_seconds(time_context), "lang": "zh_CN"}})


def alarm_metric_series_request(identity: Mapping[str, Any], time_context: Mapping[str, Any]) -> Dict[str, Any]:
    endpoint = time_context["endpoint"]
    body = {field: identity.get(field) for field in ("metric", "codeIndex", "policyId", "policyCheckMode", "product", "targetType", "eventItems")}
    body.update({"id": identity.get("alarmEventId") or identity.get("id"), "timePeriod": endpoint["timePeriod"], "endTime": _end_time_seconds(time_context)})
    return _advanced({"endpoint_id": "ep_post_nalarm_api_event_metric_chart", "method": "POST", "path": "/nalarm-api/event/metric/chart", "body_kind": "json", "body": body})


def application_instances_request(biz_system_id: str, application_id: str, time_context: Mapping[str, Any]) -> Dict[str, Any]:
    endpoint = time_context["endpoint"]
    return _advanced({"endpoint_id": "ep_post_server_api_application_instance_select", "method": "POST", "path": "/server-api/application/instance/select", "body_kind": "form", "body": {"bizSystemId": biz_system_id, "applicationId": application_id, "timePeriod": str(endpoint["timePeriod"]), "endTime": endpoint["endTime"], "lang": "zh_CN"}})


def application_info_request(application_id: str) -> Dict[str, Any]:
    return _advanced({
        "endpoint_id": "ep_post_server_api_graph_information",
        "method": "POST",
        "path": "/server-api/graph/information",
        "query": {"metric": "application_info", "lang": "zh_CN"},
        "body_kind": "json",
        "body": {"metric": "application_info", "labels": {"applicationIds": [str(application_id)]}, "lang": "zh_CN"},
        "variant_id": "application_info",
    })


def agent_version_request(instance_id: str) -> Dict[str, Any]:
    return _advanced({
        "endpoint_id": "ep_post_server_api_action_trace_detail_queryagentversioninfo",
        "method": "POST",
        "path": "/server-api/action/trace/detail/queryAgentVersionInfo",
        "body_kind": "form",
        "body": {"instanceId": str(instance_id), "lang": "zh_CN"},
    })


def instance_cpu_chart_request(identity: Mapping[str, Any], time_context: Mapping[str, Any]) -> Dict[str, Any]:
    endpoint = time_context["endpoint"]
    return _advanced({
        "endpoint_id": "ep_post_server_api_instance_cpu_chart",
        "method": "POST",
        "path": "/server-api/instance/cpu/chart",
        "body_kind": "form",
        "body": {
            "name": "Tyapm3ad6e1fc",
            "data": "",
            "timePeriod": str(endpoint["timePeriod"]),
            "endTime": _end_time_seconds(time_context),
            "bizSystemId": str(identity["bizSystemId"]),
            "applicationId": str(identity["applicationId"]),
            "instanceId": str(identity["instanceId"]),
            "lang": "zh_CN",
        },
        "variant_id": "chart_cpu",
    })


def health_windows_request(biz_system_id: str, application_id: str, time_context: Mapping[str, Any]) -> Dict[str, Any]:
    endpoint = time_context["endpoint"]
    return _advanced({
        "endpoint_id": "ep_post_server_api_health_simpletrace",
        "method": "POST",
        "path": "/server-api/health/simpleTrace",
        "body_kind": "form",
        "body": {
            "endTime": endpoint["endTime"],
            "timePeriod": str(endpoint["timePeriod"]),
            "targetName": str(application_id),
            "targetType": "SAPP",
            "bizSystemId": str(biz_system_id),
            "lang": "zh_CN",
        },
    })


def trace_sql_request(identity: Mapping[str, Any], time_context: Mapping[str, Any]) -> Dict[str, Any]:
    endpoint = time_context["endpoint"]
    return _advanced({
        "endpoint_id": "ep_post_server_api_action_trace_detail_tracesqlinfo",
        "method": "POST",
        "path": "/server-api/action/trace/detail/traceSqlInfo",
        "body_kind": "form",
        "body": {
            "treeId": identity["treeId"],
            "traceId": identity["traceId"],
            "bizSystemId": identity["bizSystemId"],
            "queryTimestamp": identity["queryTimestamp"],
            "timePeriod": str(endpoint["timePeriod"]),
            "endTime": endpoint["endTime"],
            "lang": "zh_CN",
        },
    })


def trace_snapshot_request(identity: Mapping[str, Any], time_context: Mapping[str, Any]) -> Dict[str, Any]:
    endpoint = time_context["endpoint"]
    body = {
        "timePeriod": str(endpoint["timePeriod"]),
        "endTime": endpoint["endTime"],
        "traceId": identity["traceId"],
        "bizSystemId": identity["bizSystemId"],
        "lang": "zh_CN",
        "traceIds": "",
    }
    if identity.get("queryTimestamp") not in (None, ""):
        body["queryTimestamp"] = identity["queryTimestamp"]
    return _advanced({
        "endpoint_id": "ep_post_server_api_action_trace_detail_snapshottimeinfo",
        "method": "POST",
        "path": "/server-api/action/trace/detail/snapshotTimeInfo",
        "body_kind": "form",
        "body": body,
    })


def recent_request_ranking_request(biz_system_id: str, time_context: Mapping[str, Any], *, ranking: str) -> Dict[str, Any]:
    endpoints = {
        "response": ("ep_post_server_api_webaction_list_responselist", "/server-api/webaction/list/responseList"),
        "error": ("ep_post_server_api_webaction_list_errorlist", "/server-api/webaction/list/errorList"),
        "throughput": ("ep_post_server_api_webaction_list_throughtlist", "/server-api/webaction/list/throughtList"),
    }
    if ranking not in endpoints:
        raise ValueError("UNSUPPORTED_SOURCE_VARIANT")
    endpoint_id, path = endpoints[ranking]
    endpoint = time_context["endpoint"]
    return _advanced({"endpoint_id": endpoint_id, "variant_id": f"ranking_{ranking}", "method": "POST", "path": path, "body_kind": "form", "body": {"bizSystemId": biz_system_id, "timePeriod": str(endpoint["timePeriod"]), "endTime": endpoint["endTime"], "lang": "zh_CN"}})


def external_uri_request(biz_system_id: str, application_id: str, time_context: Mapping[str, Any]) -> Dict[str, Any]:
    endpoint = time_context["endpoint"]
    return _advanced({"endpoint_id": "ep_post_server_api_application_ext_urilist", "method": "POST", "path": "/server-api/application/ext/uriList", "body_kind": "form", "body": {"bizSystemId": biz_system_id, "applicationId": application_id, "timePeriod": str(endpoint["timePeriod"]), "endTime": endpoint["endTime"], "lang": "zh_CN"}})


def trace_exceptions_request(identity: Mapping[str, Any], time_context: Mapping[str, Any]) -> Dict[str, Any]:
    endpoint = time_context["endpoint"]
    return _advanced({"endpoint_id": "ep_post_server_api_action_trace_detail_exceptions", "method": "POST", "path": "/server-api/action/trace/detail/exceptions", "body_kind": "form", "body": {"treeId": identity.get("treeId"), "traceId": identity.get("traceId"), "bizSystemId": identity.get("bizSystemId"), "queryTimestamp": identity.get("queryTimestamp"), "timePeriod": str(endpoint["timePeriod"]), "endTime": endpoint["endTime"], "lang": "zh_CN"}})


def trace_stack_request(identity: Mapping[str, Any], time_context: Mapping[str, Any]) -> Dict[str, Any]:
    endpoint = time_context["endpoint"]
    return _advanced({"endpoint_id": "ep_post_server_api_action_trace_detail_stacktraces", "method": "POST", "path": "/server-api/action/trace/detail/stackTraces", "body_kind": "form", "body": {"treeId": identity.get("treeId"), "traceId": identity.get("traceId"), "bizSystemId": identity.get("bizSystemId"), "queryTimestamp": identity.get("queryTimestamp"), "timePeriod": str(endpoint["timePeriod"]), "endTime": endpoint["endTime"], "lang": "zh_CN"}})


JVM_CHART_VARIANTS = {
    "heap": {"name": "Heap Usage", "metricScope": "Memory", "metricCategory": "Heap", "metricName": "Used,Committed,Max"},
    "gc": {"name": "GC", "metricScope": "GC", "metricName": "Count,Time"},
    "threads": {"name": "Threads", "metricScope": "Thread", "metricCategory": "NULL", "metricName": "Count"},
    "session": {"name": "Session", "metricScope": "Session", "metricName": "ActiveSessions,ExpiredSessions,RejectedSessions,AverageAliveTime"},
}


def jvm_chart_request(chart: str, identity: Mapping[str, Any], time_context: Mapping[str, Any]) -> Dict[str, Any]:
    variant = JVM_CHART_VARIANTS.get(chart)
    if variant is None:
        raise ValueError("UNSUPPORTED_SOURCE_VARIANT")
    body = dict(variant)
    body.update({
        "onlyQueryType": "false",
        "timePeriod": str(time_context["endpoint"]["timePeriod"]),
        "endTime": _end_time_seconds(time_context),
        "bizSystemId": str(identity["bizSystemId"]),
        "applicationId": str(identity["applicationId"]),
        "instanceId": str(identity["instanceId"]),
        "lang": "zh_CN",
    })
    return _advanced({"endpoint_id": "ep_post_server_api_instance_jvm_chart", "method": "POST", "path": "/server-api/instance/jvm/chart", "body_kind": "form", "body": body, "variant_id": f"chart_{chart}"})


def _end_time_seconds(time_context: Mapping[str, Any]) -> str:
    resolved = time_context.get("resolved") or {}
    end_epoch_ms = resolved.get("end_epoch_ms")
    if end_epoch_ms is None:
        return time_context["endpoint"]["endTime"]
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(int(end_epoch_ms) / 1000))


def _business_chart_request(endpoint_id: str, path: str, biz_system_id: str, time_context: Mapping[str, Any], *, advanced: bool = True) -> Dict[str, Any]:
    endpoint = time_context["endpoint"]
    request = {"endpoint_id": endpoint_id, "method": "POST", "path": path, "body_kind": "form", "body": {"bizSystemId": biz_system_id, "businessType": "BIZ_SYSTEM", "timePeriod": str(endpoint["timePeriod"]), "endTime": endpoint["endTime"], "lang": "zh_CN"}}
    return _advanced(request) if advanced else request


def _advanced(request: Dict[str, Any]) -> Dict[str, Any]:
    request["runtime_surface"] = "ADVANCED_SOURCE"
    return request
