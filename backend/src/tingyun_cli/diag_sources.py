"""Single-request, closed-set diagnostics from the December 29 capture."""
import base64
import re

OVERVIEW = "/server-api/graph/query/overview"
DIAGRAM = "/server-api/graph/query/diagram"
LINE = "/server-api/topo/line/application/"
EXT = "/server-api/topo/line/external/"
EDGE = LINE + "chart/up-response-throught-error"
POOL_METRICS = "CurrentThreadCount,CurrentThreadsBusy,CurrentQueueCount,CurrentRejectedCount"
DRUID = dict(cpu="cpuUsage", cpu_detail="cpuUsageDetail", memory="memory",
             memory_dist="memoryDistribution", network="network", disk_throughput="diskThroughput",
             disk_usage="diskUsage", forks="forks")
REMOTE = dict(cpu="cpuUsage", load="load1PerCore", memory="memory", page_fault="majorPageFault",
              network="network", disk_throughput="diskThroughput", disk_iops="diskIOPS",
              disk_rw_time="diskRWTime", disk_io_util="diskIoUtil", disk_usage="diskUsage")
PROCESS = dict(cpu="cpuUsage", memory="memory", disk_io="diskIO", page_fault="majorPageFault",
               openfile="openfile", swap="swap")
SMART = {"error-apm-data": "errorAPMData/list", "error-user-data": "errorUserData/list",
         "error-decompose": "errorDecompose/chart", "exception-decompose": "exceptionDecompose/chart",
         "exception-stats": "exceptionStatistics/list"}
REQUEST = {"breakdown-table": "response_time_breakdown_table",
           "breakdown-trend": "response_time_breakdown_trend", "components": "database_nosql_external_metric",
           "instances": "request_instance_overview", "hosts": "request_host_overview"}
TOP = {"top-response": "top_response_time_ms", "top-error": "top_error", "top-throughput": "top_throughput"}
APP = dict(instance_metrics="application_instance_list", app_backtrace="application_backtrace",
           app_service_flow="application_service_flow")
DIAG_ROUTES = {
    **{key: {"default": OVERVIEW} for key in APP},
    "instance_meta": {"meta": "/server-api/graph/instance/receive", "by-ip": "/sys-api/host/linux/getHostByIpEnv"},
    "jvm_thread_pools": {"pools": "/server-api/instance/jvm/threadPool/getNames",
                         "thread-state": DIAGRAM, "cpu-state": DIAGRAM},
    "host_info": {"info": "/sys-api/overview/queryHostInfo", "up": "/sys-api/overview/getUp",
                  "devices": "/sys-api/host/linux/getLinuxDevice", "log-paths": "/sys-api/host/linux/getHostLogPathList"},
    "host_chart": {**{"druid_" + k: "/sys-api/host/linux/druid/" + v for k, v in DRUID.items()},
                   **{"remote_" + k: "/sys-api//remote/host/chart/" + v for k, v in REMOTE.items()}},
    "process_remote_chart": {k: "/sys-api//remote/process/chart/" + v for k, v in PROCESS.items()},
    "topo_line": {
        "up-list": LINE + "upList", "down-list": LINE + "downList",
        "up-chart": LINE + "chart/up-response", "down-chart": LINE + "chart/down-response",
        "edge-overview": EDGE, "edge-response": EDGE + "/response",
        "edge-throughput": EDGE + "/throught", "edge-error": EDGE + "/error",
        "ext-up-list": EXT + "upList", "ext-down-list": EXT + "downList",
        "ext-up-chart": EXT + "chart/up-response", "ext-down-chart": EXT + "chart/down-response",
    },
    "edge_traces": {"default": "/server-api/action/trace"},
    "background_list": {"list": "/server-api/webaction/list/backgroundList",
                        "graph": "/server-api/graph/queryActionGraph", **dict.fromkeys(TOP, OVERVIEW)},
    "db_deep": {"info": "/server-api/Database/info", "graph": "/server-api/graph/component/queryDataBaseGraph",
                "actions": "/server-api/Database/actionName/list", "apps": "/server-api/Database/applicationName/list",
                "idc": "/server-api/Database/idc",
                "chart-resp-throughput": "/server-api/component/chart/respTime-throughput-database",
                "chart-error": "/server-api/component/chart/errorRate-errorCount-count"},
    "nosql_deep": {"components": "/server-api/NoSQL/componentName/list", "overview": "/server-api/NoSQL/overview",
                   "analysis": "/server-api/NoSQL/analysis", "graph": "/server-api/graph/component/queryNosqlGraph",
                   "actions": "/server-api/NoSQL/actionName/list", "apps": "/server-api/NoSQL/applicationName/list",
                   "chart": "/server-api/component/chart/respTime-throughput", "traces": "/server-api/NoSQL/trace"},
    "request_deep": {**dict.fromkeys(REQUEST, OVERVIEW), "breakdown-trend": DIAGRAM,
                     "affect-users": "/server-api/action/affectUsers",
                     **{k: "/server-api/error/smart/" + v for k, v in SMART.items()}},
}
DIAG_PAGED = ("edge_traces",)
CHARTS = ("host_chart", "process_remote_chart")
DIAG_OPTIONS = {k: ("mode",) for k, routes in DIAG_ROUTES.items() if len(routes) > 1 and k not in CHARTS}
DIAG_OPTIONS["edge_traces"] = ("page_size", "sort_field", "sort_direction")
GET_MODES = {"up-chart", "down-chart", "ext-up-chart", "ext-down-chart",
             "edge-response", "edge-throughput", "edge-error"}


def method_for(kind, mode):
    return "GET" if kind == "topo_line" and mode in GET_MODES else "POST"


def diag_route_endpoints():
    return {(method_for(k, m), path) for k, routes in DIAG_ROUTES.items() for m, path in routes.items()}


def endpoint_id(method, path):
    return "ep_" + method.lower() + re.sub("[-/]", "_", path.lower())


def required(wire, key):
    value = wire.get(key)
    if type(value) not in (int, str) or not str(value).strip() or not str(value).isprintable():
        raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
    return str(value)


def fields(wire, *keys):
    return {k: required(wire, k) for k in keys}


def _graph(kind, mode, wire, window, begin):
    app = required(wire, "applicationId")
    labels = dict(applicationIds=[app])
    body = dict(window, labels=labels)
    if kind in APP or kind == "background_list":
        metric = APP[kind] if kind in APP else TOP[mode]
        if kind == "background_list":
            labels.update(applicationIds=[int(app)], actionTypes=["BG"])
        else:
            labels["actionTypes"] = [wire.get("actionType") or wire.get("requestType") or "TX"]
        if kind == "app_service_flow":
            labels["cross"] = "true"
        if kind != "app_backtrace":
            body["zoomTime"] = True
    elif kind == "jvm_thread_pools":
        labels["instanceIds"] = [required(wire, "instanceId")]
        metric = mode.replace("-", "_") + "_diagram"
        if mode == "cpu-state":
            body["zoomTime"] = True
    else:
        metric = REQUEST[mode]
        labels["actionIds"] = [required(wire, "actionId")]
        if mode.startswith("breakdown"):
            body["beginTime"] = begin
        else:
            body["zoomTime"] = True
            if mode == "components":
                labels.update(dataType="COMP", componentType="Database")
            else:
                # Both the misspelling and the bare metric key are on the wire.
                labels.update(applictionIds=labels.pop("applicationIds"), systemId=[int(required(wire, "bizSystemId"))],
                              actionTypes=[_action_type(wire)])
                return dict(body, metric=metric), {metric: "", "lang": "zh_CN"}
    return dict(body, metric=metric), dict(metric=metric, lang="zh_CN")


def _action_type(wire):
    return required(wire, "actionType" if wire.get("actionType") else "requestType")


def _line(mode, wire, form, nonce):
    body = dict(form, bizSystemId=required(wire, "bizSystemId"))
    if mode.startswith("ext-"):
        if wire.get("componentType", "External") != "External":
            raise ValueError("INVALID_SOURCE_OPTION")
        up = mode.startswith("ext-up")
        body.update(fields(wire, "applicationId", "componentSubtype"), componentType="External",
                    dataType="COMP" if up else "OP", txActionType=wire.get("txActionType", ""))
        body["txBizSystemId"] = str(wire.get("txBizSystemId") or body["bizSystemId"])
        for key in ("txApplicationId", "txActionId"):
            body[key] = str(wire.get(key, "0"))
        if mode.endswith("list"):
            return dict(body, topoType="system")
        if up:
            return dict(body, random=str(nonce), **fields(wire, "actionId", "actionType"))
        return dict(body, random=str(nonce), actionId="0", opName=required(wire, "opName"))
    body.update(fields(wire, "callerBizSystemId", "calleeBizSystemId"))
    if mode in ("edge-response", "edge-throughput", "edge-error"):
        return dict(body, chartQueryType=wire.get("chartQueryType", "BIZD"))
    body.update(dataType="BIZD")
    if mode.endswith("list"):
        return dict(body, isBizToBiz="true", isBizTopo="true")
    if mode == "down-chart":
        return dict(body, **fields(wire, "calleeApplicationId", "calleeActionId", "calleeActionType"))
    body.update(fields(wire, "callerApplicationId", "callerActionId", "callerActionType"), calleeApplicationId="0")
    if mode == "edge-overview":
        body.update(applicationId="0", actionType="", actionId="0", isBizTopo="true")
    return body


def _component(kind, mode, wire, form):
    db = kind == "db_deep"
    component = "Database" if db else "NoSQL"
    if wire.get("componentType", component) != component:
        raise ValueError("INVALID_COMPONENT_SOURCE")
    body = dict(form, bizSystemId=required(wire, "bizSystemId"))
    if mode == "components":
        return dict(body, componentType=component, dataType="COMP")
    body.update(fields(wire, "componentName", "componentSubtype"), componentType=component)
    if mode == "idc":
        return {k: body[k] for k in ("componentName", "timePeriod", "bizSystemId", "lang")}
    if mode == "graph":
        return body
    if mode == "overview":
        return dict(body, dataType="COMP", sortDirection="DESC", sortField="respTime")
    body["dataType"] = "OP"
    if mode in ("actions", "apps"):
        body.update(pageSize="1000", pageNumber="1", limit="true")
        if mode == "actions":
            body.update(sortField="respTime", sortDirection="DESC")
            if db:
                body["applicationId"] = str(wire.get("applicationId", ""))
        return body
    body["applicationId"] = str(wire.get("applicationId", ""))
    if db:
        return dict(body, opName=wire.get("opName", ""), instanceId="", txActionId="")
    body.update(pageSize="20" if mode == "traces" else "1000", pageNumber="1", isLimit="true")
    if mode != "traces":
        body["absEndTime"] = body["endTime"]
    if mode != "analysis":
        body["opName"] = required(wire, "opName")
    return body


def _smart(mode, wire, form, begin):
    stats = mode == "exception-stats"
    error_name = wire.get("errorName") or ""
    if not isinstance(error_name, str):
        raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
    name = base64.b64encode(error_name.encode()).decode().rstrip("=")
    body = dict(form, bizSystemId=required(wire, "bizSystemId"), bizSystemName=wire.get("bizSystemName", ""),
                beginTime=begin, localeOptionContent="undefined", actionIds=required(wire, "actionId"),
                actionTypes=_action_type(wire), errorLevel=wire.get("errorLevel") or
                ("EX" if mode.startswith("exception") else "ER"), errorFilter=wire.get("errorFilter", "0"))
    if stats:
        body.update(actionType="", errorMode=wire.get("errorMode", ""), errorName=name,
                    messageLose=wire.get("messageLose", ""), queryType="stackTrace")
        body["beginTime"] += ":00"
        body["endTime"] += ":00"
    else:
        body["applicationId"] = required(wire, "applicationId")
        if mode != "exception-decompose":
            body["actionName"] = wire.get("actionName", "")
        if mode.endswith("-data"):
            body.update(errorModes=wire.get("errorMode", ""), errorNames=name,
                        groupByActionId="false")
            if mode == "error-apm-data":
                body["dataItem"] = "true"
            else:
                body["groupByUserId"] = "true"
    return body


def diag_request(kind, source, context, page, chart, options):
    wire = source["wire_identity"]
    parent = source.get("kind") or source.get("item_type")
    routes = DIAG_ROUTES[kind]
    default = next(iter(routes))
    if kind == "nosql_deep" and parent == "nosql_component":
        default = "overview"
    if kind == "topo_line" and wire.get("componentType") == "External":
        default = "ext-up-list"
    if kind == "instance_meta" and not (wire.get("applicationId") and wire.get("instanceId")):
        default = "by-ip"
    mode = chart if kind in CHARTS else options.get("mode", default)
    if (not isinstance(mode, str) or mode not in routes or (kind not in CHARTS and chart is not None)
            or (kind not in DIAG_PAGED and page != 1) or options.keys() - set(DIAG_OPTIONS.get(kind, ()))):
        raise ValueError("INVALID_SOURCE_OPTION")
    if kind == "nosql_deep":
        if (parent in ("business_system", "business_system_candidate") and mode not in ("components", "overview")
                or parent == "nosql_component" and mode == "components"):
            raise ValueError("INVALID_COMPONENT_SOURCE")
    if kind == "topo_line" and parent == "external_dependency" and not mode.startswith("ext-"):
        raise ValueError("INVALID_SOURCE_OPTION")
    path, method = routes[mode], method_for(kind, mode)
    period, end = context["endpoint"]["timePeriod"], context["endpoint"]["endTime"]
    begin = context["resolved"]["start_time"]
    form = dict(timePeriod=str(period), endTime=end, lang="zh_CN")
    query, encoding = {}, "form"
    if path in (OVERVIEW, DIAGRAM):
        encoding = "json"
        body, query = _graph(kind, mode, wire, dict(form, timePeriod=int(period)), begin)
    elif kind == "instance_meta":
        if mode == "meta":
            encoding, query = "json", {"metaInfo": "", "lang": "zh_CN"}
            labels = dict(applicationIds=[required(wire, "applicationId")], instanceIds=[required(wire, "instanceId")],
                          timePeriod=int(period), beginTime=begin, endTime=end)
            body = dict(action="metaInfo", labels=labels, lang="zh_CN")
        else:
            body = dict(ip=required(wire, "ip" if wire.get("ip") else "instanceIp"),
                        env=required(wire, "env"), os="linux", lang="zh_CN")
    elif kind == "jvm_thread_pools":
        body = dict(form, **fields(wire, "bizSystemId", "applicationId", "instanceId"),
                    metricScope="ThreadPool", metricName=POOL_METRICS, onlyQueryType="false")
    elif kind == "host_info":
        host = required(wire, "hostId")
        body = dict(id=host, lang="zh_CN")
        if mode == "up":
            encoding, query, body = "json", {"lang": "zh_CN"}, dict(targetId=host, upType=10)
    elif kind in CHARTS:
        body = dict(form, id=required(wire, "hostId"))
        if mode.startswith("druid_"):
            body.update(componentType="1", name=wire.get("deviceName", ""))
        else:
            body["beginTime"] = begin
            if kind == "process_remote_chart":
                body["name"] = required(wire, "processName")
    elif kind == "topo_line":
        body = _line(mode, wire, form, context["resolved"]["end_epoch_ms"])
        if method == "GET":
            query, body, encoding = body, None, "none"
    elif kind == "edge_traces":
        body = dict(form, **fields(wire, "bizSystemId", "callerBizSystemId"), metricStr=wire.get("metricStr", ""),
                    pageNumber=str(page), pageSize=str(options.get("page_size", 20)),
                    sortField=options.get("sort_field", "timestamp"), sortDirection=options.get("sort_direction", "desc").lower())
        if wire.get("callerApplicationId"):
            body.update(fields(wire, "callerApplicationId"))
            # No edge ID is present on some list rows. Never substitute a host or action ID.
            body["id"] = required(wire, "id") if wire.get("id") else ""
    elif kind == "background_list":
        body = dict(form, bizSystemId=required(wire, "bizSystemId"))
        if mode == "list":
            body.update(applicationId="0", sortField="response", sortDirection="DESC")
        else:
            if wire.get("actionType", wire.get("requestType")) != "BG":
                raise ValueError("INVALID_BACKGROUND_SOURCE")
            body.update(fields(wire, "applicationId", "actionId"), actionType="BG", mergeGraph="1")
    elif kind in ("db_deep", "nosql_deep"):
        body = _component(kind, mode, wire, form)
    elif mode in SMART:
        body = _smart(mode, wire, form, begin)
    else:
        body = dict(form, **fields(wire, "applicationId", "actionId", "bizSystemId"),
                    actionTypes=_action_type(wire), type=wire.get("type", "action"))
    request = dict(endpoint_id=endpoint_id(method, path), method=method, path=path, query=query,
                   body_kind=encoding, body=body, runtime_surface="ADVANCED_SOURCE")
    # Never replicate the alarm event group or arbitrary nested parent payloads.
    keys = ("bizSystemId applicationId actionId actionType instanceId hostId processName ip instanceIp os env "
            "callerBizSystemId callerApplicationId calleeBizSystemId calleeApplicationId "
            "callerActionType calleeActionType callerActionId calleeActionId componentName componentSubtype "
            "componentType opName txBizSystemId txApplicationId txActionId txActionType").split()
    bound = {k: wire[k] for k in keys if type(wire.get(k)) in (str, int) and wire[k] != ""}
    meta = dict(capability=kind, variant=mode, bound_identity=bound)
    if kind in DIAG_PAGED:
        meta.update(page=page, page_size=int(body["pageSize"]))
    return request, kind + ".json", kind, meta
