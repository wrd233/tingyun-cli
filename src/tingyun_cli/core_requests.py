from __future__ import annotations

from typing import Any, Dict
from .candidates import candidate_semantic_kind, resolve_verified_trace_action_type


def _topology_request(biz_system_id: str, time_context: Dict[str, Any]) -> Dict[str, Any]:
    endpoint = time_context["endpoint"]
    return {
        "endpoint_id": "ep_post_server_api_graph_querybizdetailgraph",
        "method": "POST",
        "path": "/server-api/graph/queryBizDetailGraph",
        "body_kind": "form",
        "body": {
            "bizSystemId": biz_system_id,
            "timePeriod": str(endpoint["timePeriod"]),
            "endTime": endpoint["endTime"],
            "mergeGraph": "1",
            "cascadingDisplay": "1",
            "lang": "zh_CN",
        },
    }


def _performance_request(biz_system_id: str, time_context: Dict[str, Any]) -> Dict[str, Any]:
    endpoint = time_context["endpoint"]
    return {
        "endpoint_id": "ep_post_server_api_application_charts_response",
        "method": "POST",
        "path": "/server-api/application/charts/response",
        "body_kind": "form",
        "body": {
            "bizSystemId": biz_system_id,
            "businessType": "BIZ_SYSTEM",
            "timePeriod": str(endpoint["timePeriod"]),
            "endTime": endpoint["endTime"],
            "lang": "zh_CN",
        },
    }


def _candidate_request(biz_system_id: str, time_context: Dict[str, Any]) -> Dict[str, Any]:
    endpoint = time_context["endpoint"]
    return {
        "endpoint_id": "ep_post_server_api_graph_query_overview",
        "variant_id": "variant_metric_request_overview",
        "method": "POST",
        "path": "/server-api/graph/query/overview",
        "query": {"request_overview": "", "lang": "zh_CN"},
        "body_kind": "json",
        "body": {
            "endTime": endpoint["endTime"],
            "timePeriod": endpoint["timePeriod"],
            "metric": "request_overview",
            "autoMetrics": [
                "actionName",
                "requestType",
                "applicationName",
                "responseP50",
                "responseP75",
                "responseP95",
                "responseP99",
                "responseTimeMillisecondAvg",
                "throughput",
                "totalCount",
                "errorRate",
                "errorTotalCount",
                "slowCount",
                "exceptionCountTotal",
                "apdex",
                "option",
            ],
            "zoomTime": False,
            "labels": {"systemIds": [biz_system_id]},
            "lang": "zh_CN",
        },
    }


def _business_tree_request(time_context: Dict[str, Any]) -> Dict[str, Any]:
    endpoint = time_context["endpoint"]
    return {
        "endpoint_id": "ep_get_server_api_data_business_getbusinesstree",
        "method": "GET",
        "path": "/server-api/data/business/getBusinessTree",
        "query": {
            "timePeriod": str(endpoint["timePeriod"]),
            "endTime": endpoint["endTime"],
            "hidden7dNoDataApp": "true",
            "random": "0",
            "lang": "zh_CN",
        },
    }


def _trace_detail_request(source: Dict[str, Any], time_context: Dict[str, Any]) -> Dict[str, Any]:
    # --- v1.5 Track A ---
    if source.get("kind") == "trace":
        wire = source["wire_identity"]
        body = {k: str(wire[k]) for k in ("traceId", "bizSystemId", "queryTimestamp")}
        return dict(endpoint_id="ep_post_server_api_action_trace_detail", method="POST",
                    path="/server-api/action/trace/detail", body_kind="form",
                    body=dict(body, timePeriod=str(time_context["endpoint"]["timePeriod"]),
                              endTime=time_context["endpoint"]["endTime"], lang="zh_CN"))
    identity = source.get("wire_identity", {})
    endpoint = time_context["endpoint"]
    request_type = str(identity.get("requestType") or identity.get("actionType") or "")
    semantic_kind = source.get("semantic_kind") or candidate_semantic_kind(str(source.get("name") or ""), request_type)
    action_type = resolve_verified_trace_action_type(str(semantic_kind), request_type)
    return {
        "endpoint_id": "ep_post_server_api_action_trace_detail",
        "method": "POST",
        "path": "/server-api/action/trace/detail",
        "body_kind": "form",
        "body": {
            "bizSystemId": identity.get("bizSystemId"),
            "applicationId": identity.get("applicationId"),
            "actionId": identity.get("actionId"),
            "actionType": action_type,
            "timePeriod": str(endpoint["timePeriod"]),
            "endTime": endpoint["endTime"],
            "lang": "zh_CN",
        },
    }


def _call_tree_request(source: Dict[str, Any], time_context: Dict[str, Any]) -> Dict[str, Any]:
    if (source.get("source") or {}).get("capability") == "edge_traces":
        request = _trace_detail_request(source, time_context)
        wire = source["wire_identity"]
        request.update(endpoint_id="ep_post_server_api_action_trace_calltree",
                       path="/server-api/action/trace/callTree")
        request["body"].update(actionGuid=wire["actionGuid"], filterList=wire.get("filterList", ""),
                               percentileStatus="true")
        return request
    identity = source.get("wire_identity", {})
    endpoint = time_context["endpoint"]
    return {
        "endpoint_id": "ep_post_server_api_action_trace_calltree",
        "method": "POST",
        "path": "/server-api/action/trace/callTree",
        "body_kind": "form",
        "body": {
            "bizSystemId": identity.get("bizSystemId"),
            "applicationId": identity.get("applicationId"),
            "actionGuid": identity.get("actionGuid"),
            "traceId": identity.get("traceId"),
            "actionId": identity.get("actionId"),
            "actionType": identity.get("actionType") or resolve_verified_trace_action_type(str(source.get("semantic_kind") or "UNKNOWN"), str(identity.get("requestType") or "")),
            "queryTimestamp": identity.get("queryTimestamp"),
            "timePeriod": str(endpoint["timePeriod"]),
            "endTime": endpoint["endTime"],
            "lang": "zh_CN",
        },
    }
