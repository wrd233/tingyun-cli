"""Single-request variants observed in the December 24 database and infrastructure captures."""
import re

PROCESS = {
    "cpu": "Cpu", "memory": "Memory", "memory_ratio": "MemoryRatio",
    "disk_io": "DiskIO", "openfile": "Openfile", "openfile_ratio": "OpenfileRatio",
    "swap": "Swap", "num": "Num", "page_fault": "MajorPageFault",
}
ROUTES = {
    "db_list": {"components": "/server-api/Database/componentName/list"},
    "db_sql_list": {"actions": "/server-api/component/database/actionList",
                    "analysis": "/server-api/Database/analysis"},
    "db_sql_traces": {"samples": "/server-api/component/database/actionTraceList"},
    "db_operations": {"operations": "/server-api/Database/operate/analysisList"},
    "db_errors": {"errors": "/server-api/component/database/errorList"},
    "db_connection_pool": {"list": "/server-api/connection/list",
                           "database": "/server-api/connection/database/chart",
                           "pool": "/server-api/connection/chart"},
    "deploy_hosts": {"hosts": "/server-api/config/deploy/hosts"},
    "host_processes": {"instances": "/server-api/config/deploy/processinstances",
                       "metrics": "/sys-api/host/process/getProcessPage"},
    "process_chart": {k: "/sys-api/host/linux/druid/process" + v for k, v in PROCESS.items()},
    "global_topo": {"cross": "/nalarm-api/topo/cross", "vertical": "/nalarm-api/topo/vertical"},
    "global_problems": {"problems": "/nalarm-api/problem/list"},
    "app_settings": {"settings": "/server-api/data/business/queryApplicationSetting"},
    "log_overview": {"logs": "/sys-api/log/getLogContentOverviewList"},
}
PAGED = ("deploy_hosts", "global_problems", "log_overview")
DB_KEYS = ("bizSystemId", "componentType", "componentSubtype", "componentName", "dataType")
POOL_KEYS = ("metricCategory", "applicationId", "instanceId")


def route_id(path):
    return "ep_post" + re.sub("[-/]", "_", path.lower())


def database_body(variant, wire):
    body = dict(componentType="Database", dataType="COMP", bizSystemId=str(wire["bizSystemId"]))
    if variant == "components":
        return dict(body, schema="false")
    body.update(componentSubtype=wire["componentSubtype"], componentName=wire["componentName"])
    if variant == "samples":
        body.update(actionId=str(wire["actionId"]), actionType=wire["actionType"])
    if variant not in ("actions", "samples"):
        body.update(sortField="respTime", sortDirection="DESC")
        if variant == "errors":
            body["errorMode"] = "DatabaseException"
        else:
            body.update(dataType="OP", limit="true", pageNumber="1", pageSize="1000")
    if variant == "pool":
        body.update({k: str(wire[k]) for k in POOL_KEYS})
    return body


def runtime_request(kind, source, context, page, chart, options):
    wire = (source or {}).get("wire_identity", {})
    parent = (source or {}).get("kind") or (source or {}).get("item_type")
    variant = next(iter(ROUTES[kind]))
    if kind == "process_chart":
        variant = chart
    elif kind == "db_connection_pool":
        variant = ("pool" if parent == "database_pool" else "list") if chart is None else chart
        if (variant == "pool") != (parent == "database_pool"):
            raise ValueError("INVALID_POOL_SOURCE")
    elif kind == "db_sql_list":
        variant = options.get("mode", "actions")
    elif kind == "global_topo":
        variant = "vertical" if source else "cross"
    elif kind == "host_processes" and parent == "host_process":
        variant = "metrics"
    if variant not in ROUTES[kind] or (kind not in PAGED and page != 1):
        raise ValueError("INVALID_SOURCE_OPTION")
    path = ROUTES[kind][variant]
    endpoint = context["endpoint"]
    period, end = int(endpoint["timePeriod"]), endpoint["endTime"]
    form = dict(timePeriod=str(period), endTime=end, lang="zh_CN")
    size = options.get("page_size", 10)
    paging = dict(pageNumber=page, pageSize=size)
    encoding = "form"
    if kind.startswith("db_"):
        body = {**form, **database_body(variant, wire)}
    elif kind == "app_settings":
        body = dict(bizSystemId=str(wire["bizSystemId"]), applicationId=str(wire["applicationId"]), lang="zh_CN")
    elif kind == "process_chart":
        body = dict(form, id=str(wire["hostId"]), name=wire["processName"],
                    env=wire.get("env", "default"), containerName=wire["containerName"])
    elif variant == "vertical":
        body = dict(filterNodeId=wire["nodeId"], timePeriod=str(period), endTime=end)
    else:
        encoding = "json"
        if variant == "hosts":
            body = dict(paging, lastWeek=1)
        elif variant == "instances":
            body = dict(hostId=int(wire["hostId"]))
        elif variant == "metrics":
            host, name = str(wire["hostId"]), wire["processName"]
            body = dict(hostId=host, showK8sPause=False,
                        druidParam=dict(id=host, timePeriod=period, endTime=end),
                        filterData=[dict(code="processName", name="进程", label="进程：" + name, mode=1, value=[name])])
        elif variant == "cross":
            body = dict(layerId=300, hideLonely=False, databaseFlag=True, nosqlFlag=True, mqFlag=True,
                        externalFlag=True, maxCount=100, timePeriod=period, endTime=end, lang="zh_CN")
        elif variant == "problems":
            body = dict(paging, timePeriod=0, endTime=end, targetIds=[str(wire["targetId"])],
                        targetType=wire["targetType"], status=[1])
        elif variant == "logs":
            app = str(wire["applicationId"])
            body = dict(timePeriod=period, pageNum=page, pageSize=size, content="", endTime=end,
                        filterData=[dict(code="resource.application.id", name="application.id",
                                         label="application.id:" + app, value=[app], mode=3)])
        else:
            raise ValueError("INVALID_SOURCE_OPTION")
    request = dict(endpoint_id=route_id(path), method="POST", path=path, body_kind=encoding,
                   body=body, runtime_surface="ADVANCED_SOURCE")
    keys = {
        "db_list": ("bizSystemId",), "app_settings": ("bizSystemId", "applicationId"),
        "log_overview": ("applicationId",), "global_problems": ("targetType", "targetId"),
        "global_topo": ("nodeId",), "host_processes": ("hostId", "processName"),
    }.get(kind, wire)
    meta = dict(capability=kind, variant=variant, bound_identity={k: wire[k] for k in keys if k in wire})
    if kind in PAGED:
        meta.update(page=page, page_size=size)
    if kind == "global_problems":
        meta.update(origin="TINGYUN_PLATFORM_OBSERVATION", timePeriod=0)
    if kind == "process_chart":
        meta.update(env=body["env"])
    return request, kind + ".json", kind, meta
