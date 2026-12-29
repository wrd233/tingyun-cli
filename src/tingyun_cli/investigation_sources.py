"""Fixed single-request recipes from the December browser captures."""
from __future__ import annotations

import base64
import re
import time

from .candidates import candidate_semantic_kind, resolve_verified_trace_action_type
# --- v1.5 Track A ---
from .diag_sources import DIAG_OPTIONS, DIAG_ROUTES
# --- v1.5 Track B ---
from .config_sources import CONFIG_OPTIONS, CONFIG_ROUTES, validate_config_options
from .runtime_sources import PAGED
from .source_capabilities import _advanced

METRICS = {
    "trace_search": "trace_current_overview",
    "app_components": "app_component_list",
    "app_callers": "app_upper_list",
    "app_callees": "app_under_app_list",
    "app_problems": "problem_info_metric",
    "app_problem_detail": "problem_detail_metric",
}
ERROR_PATHS = {
    "error_impact_detail": "errorAndException/detail",
    "error_messages": "exceptionMessages/list",
    "error_trend": "exceptionTrend/chart",
}
PATHS = {
    **dict.fromkeys(METRICS, "/server-api/graph/query/overview"),
    **{k: "/server-api/error/smart/" + v for k, v in ERROR_PATHS.items()},
    "external_response_chart": "/server-api/application/ext/charts/response-throught",
    "external_time_percentage": "/server-api/component/chart/time-consuming-percentage",
    "interface_list": "/server-api/webaction/list/interfaceList",
    "action_decompose": "/server-api/component/performanceDecompose/list",
    "action_response_quantile": "/server-api/webaction/charts/response-quantlie",
    "biz_overview": "/server-api/application/business/overview/{bizSystemId}",
    "app_events": "/server-api/graph/event",
}
OPTIONS = {
    # --- v1.5 Track A ---
    **DIAG_OPTIONS,
    # --- v1.5 Track B ---
    **CONFIG_OPTIONS,
    **dict.fromkeys(PAGED, ("page_size",)),
    "db_sql_list": ("mode",),
    "trace_search": ("page_size", "trace_status", "timeframe", "request_id", "action_type", "sort_field", "sort_direction"),
    "external_traces": ("page_size",),
    "interface_list": ("action_name", "sort_field", "sort_direction"),
}
PATTERNS = {
    "mode": r"actions|analysis",
    "trace_status": r"2",
    "timeframe": r"[0-9]{1,9}-[0-9]{1,9}",
    "request_id": r"[a-zA-Z0-9_-]{1,128}",
    "action_type": r"TX|IF|BG",
    "action_name": r"[\w./$()-]{1,256}",
    "error_name": r"[\w.$: ()/-]{1,256}",
    "sort_direction": r"ASC|DESC|asc|desc",
}


def validate_options(kind, page, options):
    # --- v1.5 Track B ---
    if kind in CONFIG_ROUTES:
        return validate_config_options(kind, page, options)
    if type(page) is not int or not 1 <= page <= 20:
        raise ValueError("INVALID_PAGE")
    for key, value in options.items():
        if key not in OPTIONS.get(kind, ()) and not (kind in ERROR_PATHS and key == "error_name"):
            raise ValueError("INVALID_SOURCE_OPTION")
        if key == "page_size":
            valid = type(value) is int and 1 <= value <= 50
        elif key == "mode" and kind in DIAG_ROUTES:
            valid = isinstance(value, str) and value in DIAG_ROUTES[kind]
        elif key == "sort_field":
            valid = value == ("timestamp" if kind in ("trace_search", "edge_traces") else "response")
        else:
            valid = isinstance(value, str) and re.fullmatch(PATTERNS[key], value)
        if not valid:
            raise ValueError("INVALID_SOURCE_OPTION")
        if key == "timeframe":
            low, high = map(int, value.split("-"))
            if low >= high:
                raise ValueError("INVALID_TIMEFRAME")


def action_type(item):
    wire = item["wire_identity"]
    request = str(wire.get("requestType") or "")
    semantic = item.get("semantic_kind") or candidate_semantic_kind(item.get("name") or "", request)
    if semantic == "DUBBO_PROVIDER_INTERFACE" and request in ("TX,IF", "IF"):
        return "IF"
    return wire.get("actionType") or resolve_verified_trace_action_type(semantic, request)


def endpoint_id(kind):
    path = PATHS[kind].replace("{bizSystemId}", "by_bizsystemid")
    return "ep_post" + re.sub("[-/]", "_", path.lower())


def _overview(kind, source, app, page, opts):
    wire = source["wire_identity"]
    metric = METRICS[kind]
    query = {"metric": metric} if kind in ("app_callers", "app_callees") else {metric: ""}
    labels = {"applicationIds": [app]}
    body = {"metric": metric, "labels": labels, "zoomTime": True}
    if kind.startswith("app_problem"):
        detail = kind == "app_problem_detail"
        labels.update(targetType="$$sapp", treeListFlag=detail)
        if not detail:
            labels["applicationIds"] = [int(app) if app.isascii() and app.isdigit() else app]
    if kind == "trace_search":
        del body["zoomTime"]
        labels.clear()
        for key, label in (("bizSystemId", "systemIds"), ("applicationId", "applicationIds"),
                           ("instanceId", "instanceIds"), ("actionId", "actionIds")):
            if wire.get(key) not in (None, ""):
                labels[label] = [str(wire[key])]
        bound = action_type(source)
        if bound not in ("TX", "IF", "BG"):
            bound = None
        if bound and opts.get("action_type", bound) != bound:
            raise ValueError("ACTION_TYPE_CONFLICT")
        if bound or "action_type" in opts:
            labels["actionTypes"] = [bound or opts["action_type"]]
        if "trace_status" in opts:
            labels["traceStatus"] = [opts["trace_status"]]
        for key, label in (("request_id", "requestId"), ("timeframe", "timeframe")):
            if key in opts:
                labels[label] = opts[key]
        body["page"] = {"number": page, "size": opts.get("page_size", 15)}
        body["order"] = {"fields": [opts.get("sort_field", "timestamp")],
                         "type": opts.get("sort_direction", "desc").lower()}
    return body, query


def investigation_request(kind, source, context, page, opts):
    wire = source["wire_identity"]
    biz = str(wire["bizSystemId"])
    app = str(wire.get("applicationId") or "0")
    path = PATHS[kind].format(bizSystemId=biz)
    query = {}
    body = {"bizSystemId": biz, "applicationId": app}
    if kind in METRICS:
        body, query = _overview(kind, source, app, page, opts)
    elif kind == "app_events":
        query = {"list": ""}
        body = {"action": "list", "targetType": "$app", "targetValue": app, "eventType": ""}
    elif kind == "interface_list":
        body.update(actionName=opts.get("action_name", ""), sortField=opts.get("sort_field", "response"),
                    sortDirection=opts.get("sort_direction", "DESC").upper())
    elif kind.startswith("action_"):
        body.update(actionId=str(wire["actionId"]), actionType=action_type(source), curP=str(int(time.time()*1000)))
        body.update({"dataType": "COMP"} if kind == "action_decompose" else {"instanceId": "0"})
    elif kind.startswith("external_"):
        body.update(componentName=wire["componentName"])
        if kind == "external_response_chart":
            body.update(instanceId="0", opName=wire.get("opName", ""))
        else:
            body.update(dataType="COMP", componentType="External")
    elif kind == "biz_overview":
        body = {}
    elif kind in ERROR_PATHS:
        name = wire.get("errorName") or opts.get("error_name")
        if not name or opts.get("error_name", name) != name:
            raise ValueError("ERROR_NAME_REQUIRED_OR_CONFLICT")
        encoded = base64.b64encode(name.encode()).decode().rstrip("=")
        body = dict(bizSystemId=biz, bizSystemName=wire.get("bizSystemName", ""),
                    beginTime=context["resolved"]["start_time"],
                    localeOptionContent="Last 2 days" if context["endpoint"]["timePeriod"] == 2880 else "undefined",
                    errorName=encoded, errorLevel=wire.get("errorLevel", "EX"),
                    errorMode=wire.get("errorMode", "Code Exception"))
        if kind == "error_messages":
            body["beginTime"] += ":00"
            body["endTime"] = context["endpoint"]["endTime"] + ":00"
        if kind != "error_trend":
            body["actionType"] = ""
    endpoint = context["endpoint"]
    period = endpoint["timePeriod"]
    body.update(timePeriod=int(period) if query else str(period), endTime=body.get("endTime", endpoint["endTime"]), lang="zh_CN")
    request = _advanced(dict(method="POST", path=path, endpoint_id=endpoint_id(kind),
                             body_kind="json" if query else "form", body=body))
    if query:
        request["query"] = {**query, "lang": "zh_CN"}
    return request
