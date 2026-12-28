"""Bounded projections of the three distinct response envelopes in the capture."""
from .normalize_database import database_attributes, database_row, pick
from .projection import bounded_projection
from .runtime_sources import PROCESS

SETTINGS = ("monitoringEnabled systemTraceEnabled traceEnabled samplingRate requestSampleMode "
            "requestSampleRatio requestSampleCount globalRequestSampleEnabled captureParams "
            "systemExceptionStackEnabled exceptionStackEnabled slowCalltreeEnabled slowCalltreeThreshold "
            "obfuscatedSqlEnabled transactionTracerEnabled hotspotEnabled").split()


def _chart(data):
    axes = data.get("yAxis", [])
    rows = []
    for series in data["series"]:
        points = [pick(p, ("x", "y")) for p in series["data"]]
        values = [p["y"] for p in points if type(p.get("y")) in (float, int)]
        index = series.get("yAxis")
        unit = axes[index].get("tickUnit") if type(index) is int and 0 <= index < len(axes) else None
        if points:
            rows.append(dict(name=series.get("name"), unit=unit, points=points, count=len(values),
                             minimum=min(values, default=None), maximum=max(values, default=None),
                             last=values[-1] if values else None))
    return rows


def _rows(variant, response, extra):
    if variant == "logs":
        page = response["result"]["contentList"]
        extra["total"] = page.get("total")
        return page["list"]
    if variant == "metrics":
        return response["result"]["hostProcessMetricBeanList"]
    data = response["data"]
    if variant == "settings":
        if data and not any(key in data for key in SETTINGS):
            raise ValueError
        return [data] if data else []
    if variant in (*PROCESS, "database", "pool"):
        return _chart(data)
    if variant in ("cross", "vertical"):
        graph = data["topos"] if variant == "cross" else data
        extra["edges"] = [pick(e, ("fromId", "toId", "live", "typeStatus")) for e in graph["edges"]]
        if variant == "cross":
            return graph["nodes"]
        return [node for layer in data["layers"].values() for node in layer["nodes"]]
    extra["total"] = data.get("totalElements")
    return data["content"]


def _project(variant, row, parent):
    if variant in (*PROCESS, "database", "pool"):
        kind = "process_chart" if variant in PROCESS else "database_chart"
        return kind, parent, row["name"] or variant, row
    if variant == "hosts":
        return "deploy_host", {"hostId": row["id"]}, row.get("name"), pick(
            row, "name ip os version cpu memory systemVersion status lastUpdateTime idc".split())
    if variant in ("instances", "metrics"):
        if str(row["hostId"]) != str(parent["hostId"]):
            raise ValueError
        if variant == "metrics" and row.get("processName") != parent["processName"]:
            raise ValueError
        wire = pick(row, ("hostId", "id", "instanceId", "processName", "containerName", "env", "pid"))
        attrs = pick(row, ("processName pid hostPid bootType status runFlag agentVersion instanceName "
                           "appName processUptime processCpu processMemory processMemoryRatio processNum "
                           "processDiskRead processDiskWrite processOpenfile processOpenfileRatio "
                           "processSwap majorPageFault").split())
        return "host_process", wire, row.get("processName"), attrs
    if variant in ("cross", "vertical"):
        wire = pick(row, ("nodeId", "targetType", "targetId"))
        if wire.get("targetType") == "$$sapp":
            wire["applicationId"] = (row.get("labels") or {}).get("application_id")
        attrs = pick(row, ("target", "nodeType", "layerId", "live", "status", "merged"))
        return "topology_node", wire, row.get("target"), attrs
    if variant == "settings":
        if any(str(row[k]) != str(parent[k]) for k in ("bizSystemId", "applicationId") if k in row):
            raise ValueError
        return "app_settings", pick(parent, ("bizSystemId", "applicationId")), None, pick(row, SETTINGS)
    if variant == "problems":
        return "platform_problem", parent, None, dict(row, origin="TINGYUN_PLATFORM_OBSERVATION")
    if variant == "logs":
        return "log_overview", parent, None, row
    return (*database_row(variant, row, parent), database_attributes(variant, row))


def normalize_runtime(kind, response, source, run_id, raw_ref):
    variant = source["variant"]
    parent = source["bound_identity"]
    extra = {}
    try:
        if (response.get("statusCode", 200) != 200 or response.get("success") is False
                or response.get("code", 200) not in (0, 200, "0", "200")):
            return [], {"protocol_mismatch": {"reason_code": "BUSINESS_ERROR"}}
        rows = _rows(variant, response, extra)
        if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
            raise ValueError
        items = []
        for index, row in enumerate(rows[:source.get("page_size", 1000)], 1):
            item_kind, wire, name, attrs = _project(variant, row, parent)
            ref = f"{item_kind}-{index:04d}"
            items.append({
                "item_ref": ref, "item_type": item_kind, "kind": item_kind,
                "name": str(name or ref)[:256], "source_run_id": run_id, "source_refs": [raw_ref],
                "source": {"capability": kind, "variant": variant},
                "wire_identity": wire, "identity": wire,
                "attributes": attrs if item_kind in ("process_chart", "database_chart") else bounded_projection(attrs),
            })
    except (KeyError, TypeError, ValueError, AttributeError):
        return [], {"protocol_mismatch": {"reason_code": "PROTOCOL_SHAPE_MISMATCH"}}
    return items, dict(extra, item_count=len(items), completeness="BOUNDED" if items else "EMPTY")
