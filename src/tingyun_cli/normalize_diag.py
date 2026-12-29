"""Explicit evidence projections for full-stack diagnostics."""
from .action_contracts import apply_action_contracts
from .diag_sources import CHARTS
from .privacy import scrub

APP = "bizSystemId applicationId"
INSTANCE = APP + " instanceId hostId processName instanceIp ip env os"
EDGE = ("callerBizSystemId calleeBizSystemId callerApplicationId calleeApplicationId callerActionId "
        "calleeActionId callerActionType calleeActionType txBizSystemId txApplicationId txActionId txActionType")
COMP = "componentName componentType componentSubtype opName"
TRACE = APP + " actionId actionType instanceId actionGuid requestId traceGuid traceId queryTimestamp"
METRICS = {
    "responseTimeP50": ("p50", "ms"), "responseTimeP95": ("p95", "ms"), "responseTimeP99": ("p99", "ms"),
    "responseTimeAvg": ("response_avg", "ms"), "errorRequestRate": ("error_rate", "percent"),
    "errorRate": ("error_rate", "percent"), "throughput": ("throughput", "rpm"),
    "cpuUsage": ("cpu", "percent"), "usedCpu": ("cpu", "percent"),
    "memoryRate": ("memory", "percent"), "usedMemory": ("memory", "unknown"),
    "memoryUsage": ("memory", "percent"), "requestCount": ("request_count", "count"),
    "errorRequestCount": ("error_count", "count"), "throughputSecond": ("throughput_second", "rps"),
}
FACTS = ("id name instanceName hostName hostIp ip os idc instanceIp processName hostId container k8sNamespace "
         "k8sPod k8sId responseTime env exporterDesc aliasname upTime kernel arc coreNum coreversion netcardNum "
         "diskNum memoryTotal memoryUsed diskUsage netIo hasDocker logPath day code value metricCategory "
         "percentageUsed avgValue newThreadPool response throught error actionName actionAlias applicationName "
         "componentName componentType componentSubtype opName appName count countTotal slowCount slowCountTotal "
         "errorCountTotal errorCountPerSecond responseTimeTotal totalCount affectUsers callCountTotal countSum "
         "avgExclusiveTime exclusiveTimeTotal totalResponseTimeRate successCountTotal exclusiveTimeAvg "
         "exceptionCountTotal traceCount avgRespTime maxRespTime errorCount exceptionCount actionCount "
         "respTime maxExecTime totalRespTime execCount callerActionCount maxConnTime avgConnTime currentPoolUsed "
         "maxPool maxThrought totalResptime connTime connUsed health timestamp requestId durationUs hasError "
         "isSlowTrace isSnapshot durationAvg durationTotal requestTotalCount callTotalCount hasProblem serviceName "
         "serviceId serviceType serviceVendor cross currentCross parentCross level parentApplicationId ipCountTotal "
         "incomingCountTotal outgoingCountTotal incomingErrorCountTotal outgoingErrorCountTotal from to type "
         "errorLevel errorMode requestCount percent tracePercent exceptionClass") + " " + " ".join(METRICS)


def pick(row, names):
    return {k: row[k] for k in names.split() if k in row and type(row[k]) in (str, int, float, bool, type(None))}


def wire_fields(row, names):
    return {k: v for k, v in pick(row, names).items() if type(v) in (str, int) and v != ""}


def metrics(row):
    return {name: dict(value=row[key], unit=unit) for key, (name, unit) in METRICS.items()
            if type(row.get(key)) in (int, float)}


def _rows(rows):
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        raise ValueError
    return rows


def _verify(parent, row, keys):
    for k in keys.split():
        if k in parent and row.get(k) not in (None, "") and str(parent[k]) != str(row[k]):
            raise ValueError


def _chart(data, add):
    axes = data.get("yAxis") or []
    for s in _rows(data["series"]):
        points = [pick(p, "x y value") if isinstance(p, dict) else p for p in s.get("data") or []
                  if p is None or type(p) in (int, float, dict)]
        axis = s.get("yAxis", 0)
        unit = (s.get("yaxisProperties") or {}).get("tickUnit")
        if not unit and axes:
            unit = axes[axis if type(axis) is int and 0 <= axis < len(axes) else 0].get("tickUnit")
        if points:
            add("diag_series", {}, dict(pick(s, "name type"), unit=unit, points=points[:1000],
                                        point_count=len(points), truncated=len(points) > 1000))


def _flow(data, add, upstream):
    pending = [(row if upstream else row["root"], None, 0) for row in reversed(_rows(data))]
    while pending:
        node, parent, depth = pending.pop()
        if not isinstance(node, dict) or depth > 64:
            raise ValueError
        if not any(v is not None for v in node.values()):
            continue
        wire = wire_fields(node, APP + " serviceId componentType")
        if node.get("systemId") is not None:
            wire["bizSystemId"] = node["systemId"]
        attrs = pick(node, FACTS)
        if isinstance(node.get("crossList"), list):
            attrs["crossList"] = [x for x in node["crossList"] if isinstance(x, str)]
        item = add("application" if upstream else "service_flow_node", wire, attrs,
                   parent_item_ref=parent, depth=depth)
        ref = item["item_ref"]
        pending.extend((child, ref, depth + 1) for child in reversed(_rows(node.get("children") or [])))
        for key, name in (("actionBacktrace", "upstream_action"), ("instanceBacktrace", "instance"),
                          ("ipBacktrace", "upstream_ip")):
            for row in _rows(node.get(key) or []):
                child_wire = wire_fields(row, TRACE + " ip " + EDGE)
                if row.get("systemId") is not None:
                    child_wire["bizSystemId"] = row["systemId"]
                elif str(row.get("applicationId")) == str(wire.get("applicationId")) and "bizSystemId" in wire:
                    child_wire["bizSystemId"] = wire["bizSystemId"]
                add("trace" if child_wire.get("traceId") else name, child_wire, pick(row, FACTS),
                    parent_item_ref=ref, depth=depth + 1, relation=key)


def topology_items(data):
    """Keep opaque graph keys separate from verified chart parameter IDs."""
    for node in _rows(data.get("nodeDataArray") or []):
        info = node.get("info") or {}
        yield "diag_graph_node", wire_fields(info, APP + " actionId actionType"), {
            **pick(node, "id type"), **pick(info, "name health subType")}
    for edge in _rows(data.get("linkeDataArray") or data.get("edges") or data.get("lines") or []):
        wire = wire_fields(edge, APP + " actionId actionType " + EDGE + " " + COMP)
        for tip in (edge.get("tips") or {}).values():
            if isinstance(tip, dict):
                params = wire_fields(tip.get("chartParams") or {}, APP + " actionId actionType " + EDGE + " " + COMP)
                _verify(wire, params, " ".join(params))
                wire.update(params)
        yield "topology_edge", wire, pick(edge, FACTS + " fromId toId lineType")


def _project(kind, mode, row, parent):
    attrs = pick(row, FACTS)
    if kind in ("instance_metrics", "instance_meta") or (kind == "request_deep" and mode == "instances"):
        _verify(parent, row, APP + (" instanceId hostId processName" if kind == "instance_meta" else ""))
        wire = wire_fields(parent, INSTANCE if kind == "instance_meta" else APP)
        wire.update(wire_fields(row, INSTANCE))
        if kind == "instance_meta":
            if mode == "by-ip" and row.get("id") is not None:
                _verify(parent, row, "env ip")
                if parent.get("instanceIp") and not parent.get("ip"):
                    _verify({"ip": parent["instanceIp"]}, row, "ip")
                _verify(parent, {"hostId": row["id"]}, "hostId")
                wire["hostId"] = row["id"]
            if "tabs" in row:
                attrs["tabs"] = [pick(t, "type displayName status") for t in _rows(row["tabs"] or [])]
            return "instance_meta", wire, attrs
        if kind == "instance_metrics" and "instanceId" not in wire:
            wire["instanceId"] = row["id"]
        if not wire.get("instanceId"):
            raise ValueError
        return "instance", wire, attrs
    if kind == "jvm_thread_pools":
        _verify(parent, row, APP + " instanceId")
        if not isinstance(row.get("metricCategory"), str) or not row["metricCategory"].strip():
            raise ValueError
        wire = wire_fields(parent, APP + " instanceId")
        return "jvm_thread_pool", dict(wire, metricCategory=row["metricCategory"]), attrs
    if kind == "host_info":
        for key in ("id", "targetId"):
            if key in row:
                _verify(parent, {"hostId": row[key]}, "hostId")
        if mode == "up":
            attrs["segment"] = [pick(s, "startTime endTime up") for s in _rows(row.get("segment") or [])]
        return "host_info", wire_fields(parent, "hostId"), attrs
    if kind == "topo_line":
        _verify(parent, row, "callerBizSystemId calleeBizSystemId")
        wire = wire_fields(parent, "bizSystemId " + EDGE + " " + COMP)
        if mode.startswith("ext-"):
            wire.update(wire_fields(parent, "applicationId"), componentType="External")
        wire.update(wire_fields(row, APP + " actionId actionType id metricStr chartQueryType " + EDGE + " " + COMP))
        return "topo_line_item", wire, attrs
    if kind == "edge_traces" or (kind == "nosql_deep" and mode == "traces"):
        _verify(parent, row, "bizSystemId callerBizSystemId callerApplicationId")
        wire = wire_fields(parent, "bizSystemId callerBizSystemId callerApplicationId calleeBizSystemId calleeApplicationId")
        wire.update(wire_fields(row, TRACE + " " + EDGE))
        if row.get("id") and kind == "edge_traces":
            wire["traceId"] = row["id"]
        if row.get("timestamp") is not None:
            wire["queryTimestamp"] = row["timestamp"]
        if kind == "edge_traces" and not all(wire.get(k) for k in ("applicationId", "traceId", "queryTimestamp", "actionGuid")):
            raise ValueError
        if not wire.get("traceId"):
            return "nosql_sample", wire, attrs
        return "trace", wire, attrs
    if kind == "background_list":
        wire = wire_fields(parent, APP)
        wire.update(wire_fields(row, APP + " actionId"))
        return "background_action", dict(wire, actionType="BG"), attrs
    if kind in ("db_deep", "nosql_deep"):
        if mode == "idc":
            attrs = pick(row.get("environmentInfo") or {}, "idc agentVendor ip language instanceName appName")
        _verify(parent, row, "bizSystemId componentName componentSubtype")
        wire = wire_fields(parent, APP + " " + COMP)
        wire.update(wire_fields(row, APP + " actionId " + COMP))
        wire["componentType"] = "Database" if kind == "db_deep" else "NoSQL"
        wire["dataType"] = "COMP"
        return ("database_component" if kind == "db_deep" else "nosql_component"), wire, attrs
    if mode == "hosts":
        attrs["diskList"] = [pick(r, "mountPoint usedDisk freeDisk usedRatio total") for r in _rows(row.get("diskList") or [])]
        attrs["netList"] = [pick(r, "netInterface netIn netOut netInRatio netOutRatio") for r in _rows(row.get("netList") or [])]
        return "request_host", wire_fields(row, "hostId ip env os"), attrs
    if mode in ("components", "breakdown-table"):
        wire = wire_fields(parent, APP)
        wire.update(wire_fields(row, COMP))
        if mode == "components":
            wire.setdefault("componentType", "Database")
        wire["dataType"] = "COMP"
        target = {"Database": "database_component", "NoSQL": "nosql_component"}.get(wire.get("componentType"))
        return target or "request_fact", wire, attrs
    if mode in ("error-apm-data", "error-user-data"):
        # Keep aggregates only. Never persist a user identifier or arbitrary DataItem payload.
        attrs = pick(row, "count requestCount errorCount percent traceCount tracePercent")
        attrs["has_data"] = bool(row)
    return "request_fact", wire_fields(parent, APP + " actionId"), attrs


def normalize_diag(kind, response, source, run_id, raw_ref):
    items, extra = [], {}
    mode, parent = source["variant"], source["bound_identity"]

    def add(target, wire, attrs, **relations):
        ref = f"item-{len(items)+1:04d}"
        name = next((attrs.get(k) for k in ("name", "actionName", "serviceName", "applicationName",
                                           "metricCategory", "hostName", "componentName") if attrs.get(k)), target)
        if target == "diag_series":
            wire = dict(parent)
        item = dict(item_ref=ref, item_type=target, kind=target, name=name,
                    source_run_id=run_id, source_refs=[raw_ref], source=dict(capability=kind, variant=mode),
                    attributes=attrs, wire_identity=wire, metrics=metrics(attrs), **relations)
        if target == "trace":
            item["trace_sample"] = dict(trace_id=wire["traceId"], trace_sample_ref=run_id + "/" + ref)
            if "queryTimestamp" in wire:
                item["observed_time"] = dict(timestamp_epoch_ms=wire["queryTimestamp"])
                item["trace_sample"]["observed_time"] = item["observed_time"]
        items.append(apply_action_contracts(item))
        return item

    try:
        if any(response.get(k, 200) not in (200, "200") for k in ("code", "status", "statusCode")):
            raise ValueError
        data = response["result"] if "result" in response else response["data"]
        if data in (None, {}, []):
            return [], {"completeness": "EMPTY", "item_count": 0}
        if isinstance(data, dict) and "content" in data:
            extra.update(pick(data, "pageNumber pageSize totalElements"))
            data = _rows(data["content"])
        if kind in ("app_backtrace", "app_service_flow"):
            _flow(data, add, kind == "app_backtrace")
        elif mode == "graph":
            for entry in topology_items(data):
                add(*entry)
        elif mode == "devices":
            for group in ("netInterfaceList", "diskList", "mountPointList"):
                for row in _rows(data.get(group) or []):
                    wire = dict(hostId=parent["hostId"], deviceName=row["value"])
                    add("host_info", wire, dict(pick(row, "code value"), device_type=group))
        elif mode == "edge-overview":
            for entry in _rows(data):
                _chart(entry["data"], add)
        elif (kind in CHARTS or mode.endswith(("-chart", "-state", "-trend", "-decompose"))
              or mode.startswith(("edge-", "chart-")) or mode == "chart"):
            _chart(data, add)
        else:
            rows = _rows(data if isinstance(data, list) else [data])
            limit = source.get("page_size", 1000)
            extra.update(returned_rows=len(rows), truncated=len(rows) > limit)
            for row in rows[:limit]:
                add(*_project(kind, mode, row, parent))
    except (ValueError, KeyError, TypeError, AttributeError, IndexError):
        return [], {"protocol_mismatch": {"reason_code": "PROTOCOL_SHAPE_MISMATCH"}}
    extra.update(item_count=len(items), completeness="BOUNDED" if items else "EMPTY")
    return scrub(items), extra
