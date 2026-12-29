from __future__ import annotations

from typing import Mapping
from .privacy import scrub
from .projection import bounded_projection
from .normalize_trace import _trace_sample_from_source


def _rows_items(kind, rows, source, run_id, raw_ref):
    items = []
    if kind == "external_traces":
        rows = rows[:source.get("page_size", 20)]
    elif kind == "error_smart_exceptions":
        rows = rows[:100]
    for index, row in enumerate(rows, 1):
        if kind == "error_smart_exceptions":
            row = {key: None if value == "NULL" else value for key, value in row.items()}
        item = {
            "item_ref": f"{kind}-{index:04d}",
            "item_type": kind,
            "kind": kind,
            "name": row.get("name") or row.get("actionName") or row.get("traceId") or f"{kind}-{index:04d}",
            "source_run_id": run_id,
            "source_refs": [raw_ref],
            "source": {"capability": source.get("capability")},
            "identity": _row_identity(kind, row, source),
            "wire_identity": _row_wire(kind, row, source),
            "attributes": bounded_projection(row) if kind in ("error_smart_exceptions", "external_traces") else dict(row),
            "available_actions": [],
            "action_contracts": [],
            "action_blockers": [],
        }
        if kind == "alarm_rules" and row.get("id") is not None:
            item["scope"] = {"type": "alarm_rule", "rule_id": row.get("id"), "business_system_id": row.get("targetParentId"), "business_system_name": row.get("targetParentName")}
        if kind == "trace_logs":
            if any(row.get(k) and expected and str(row[k]) != str(expected) for k, expected in (
                    ("applicationId", source.get("application_id")), ("traceId", source.get("trace_id")))):
                return [], {"protocol_mismatch": {"reason_code": "TRACE_SAMPLE_IDENTITY_MISMATCH"}}
            item["attributes"] = scrub({k: row[k] for k in ("timestamp", "severityText", "content", "level")
                                        if isinstance(row.get(k), (str, int, float))})
            item["name"] = row.get("severityText") or row.get("level") or "log"
            item["match_scope"] = "TRACE" if source.get("trace_filter") else "APPLICATION_WINDOW"
            observed_time = _observed_timestamp(row.get("timestamp"))
            if observed_time:
                item["observed_time"] = observed_time
            item["trace_sample"] = _trace_sample_from_source(
                source, source.get("trace_id"), observed_time
            )
        items.append(item)
    return items, {"item_count": len(items), "completeness": "BOUNDED" if items else "EMPTY"}


def _row_identity(kind, row, source):
    if kind == "alarm_rules":
        return {"rule_id": row.get("id"), "business_system_id": row.get("targetParentId"), "business_system_name": row.get("targetParentName"), "name": row.get("name")}
    if kind == "external_traces":
        return {"trace_id": row.get("id") or row.get("traceId"), "business_system_id": row.get("bizSystemId"), "application_id": row.get("applicationId"), "instance_id": row.get("instanceId")}
    if kind == "error_smart_actions":
        return {"business_system_id": source.get("business_system_id"), "action_id": row.get("actionId") or row.get("actionCode"), "name": row.get("actionName") or row.get("name")}
    if kind == "error_smart_exceptions":
        return {"business_system_id": source.get("business_system_id"), "name": row.get("exceptionName") or row.get("errorName") or row.get("name"), "begin_time": row.get("beginTime")}
    if kind == "trace_logs":
        return {"trace_id": source.get("trace_id"), "business_system_id": source.get("business_system_id"), "timestamp": row.get("timestamp")}
    return {}


def _row_wire(kind, row, source):
    if kind == "error_smart_exceptions":
        return {"bizSystemId": source.get("business_system_id"), "bizSystemName": source.get("business_system_name", ""),
                **{key: row.get(key) for key in ("errorName", "errorLevel", "errorMode")}}
    if kind == "external_traces":
        return {k: row[k] for k in ("id", "bizSystemId", "applicationId", "instanceId", "actionType",
                                     "actionId", "actionGuid", "timestampTrace", "componentType",
                                     "componentSubtype", "componentName", "opName") if k in row}
    if kind == "error_smart_actions":
        return {"bizSystemId": source.get("business_system_id"), "actionId": row.get("actionId") or row.get("actionCode"),
                "applicationId": row.get("applicationId") or source.get("application_id"),
                **{k: row[k] for k in ("actionType", "actionName", "errorLevel", "errorName", "errorMode")
                   if row.get(k)}}
    if kind == "trace_logs":
        return {"traceId": source.get("trace_id"), "bizSystemId": source.get("business_system_id"), "applicationId": row.get("applicationId") or source.get("application_id")}
    return {}


def _observed_timestamp(value):
    if value in (None, ""):
        return {}
    if isinstance(value, bool):
        return {}
    if isinstance(value, (int, float)):
        return {"timestamp_epoch_ms": value}
    if isinstance(value, str) and value.isdigit():
        return {"timestamp_epoch_ms": int(value)}
    if isinstance(value, str):
        return {"timestamp": value}
    return {}


def _extract_rows(response):
    data = response.get("data")
    if isinstance(data, list):
        return [dict(item) for item in data if isinstance(item, Mapping)]
    if isinstance(data, Mapping):
        for key in ("content", "items", "rows", "data"):
            if isinstance(data.get(key), list):
                return [dict(item) for item in data[key] if isinstance(item, Mapping)]
        return [dict(data)] if data else []
    return []


def _series(response):
    data = response.get("data")
    if isinstance(data, Mapping) and isinstance(data.get("series"), list):
        return [dict(point) for point in data["series"] if isinstance(point, Mapping)]
    chart = data.get("chart") if isinstance(data, Mapping) and isinstance(data.get("chart"), Mapping) else None
    if isinstance(chart, Mapping) and isinstance(chart.get("series"), list):
        points = []
        for series in chart["series"]:
            if not isinstance(series, Mapping):
                continue
            series_points = series.get("data") or series.get("points") or []
            if isinstance(series_points, list):
                for point in series_points:
                    if isinstance(point, Mapping):
                        points.append({"series_name": series.get("name"), **dict(point)})
            if not series_points:
                points.append(dict(series))
        return points
    return _extract_rows(response)


def _parent_group(value):
    if isinstance(value, Mapping):
        return dict(value)
    if isinstance(value, list):
        return {str(item["key"]): item.get("value") for item in value if isinstance(item, Mapping) and item.get("key") not in (None, "")}
    return {}


def _graph_nodes(response):
    data = response.get("data")
    if isinstance(data, Mapping) and isinstance(data.get("nodes"), list):
        return [dict(node) for node in data["nodes"] if isinstance(node, Mapping)]
    return _extract_rows(response)


def _target_name(row, fallback):
    target = row.get("target")
    if not isinstance(target, Mapping):
        return str(fallback)
    return str(
        target.get("valueText")
        or target.get("displayName")
        or target.get("label")
        or target.get("value")
        or fallback
    )


def _first_present(*candidates):
    for mapping, key in candidates:
        value = mapping.get(key)
        if value not in (None, ""):
            return value
    return None


def _recent_scope(identity):
    if identity.get("applicationId") and identity.get("actionId"):
        return {"type": "transaction", "business_system_id": identity.get("bizSystemId"), "application_id": identity.get("applicationId"), "action_id": identity.get("actionId")}
    return {"type": "business_system", "business_system_id": identity.get("bizSystemId")}


def _friendly_identity(identity):
    names = {"bizSystemId": "business_system_id", "applicationId": "application_id", "actionId": "action_id", "requestType": "request_type"}
    return {names[key]: value for key, value in identity.items() if key in names}


def _candidate_metrics(row, ranking):
    mapping = {"responseTimeMillisecondAvg": ("response_avg", "ms"), "responseP95": ("p95", "ms"), "responseP99": ("p99", "ms"), "throughput": ("throughput", "per_second"), "totalCount": ("total_count", "count"), "errorRate": ("error_rate", "percent"), "errorTotalCount": ("error_count", "count")}
    metrics = {metric: {"value": row[field], "unit": unit} for field, (metric, unit) in mapping.items() if row.get(field) is not None}
    ranking_fields = {"response": ("response", "ranking_response"), "error": ("error", "ranking_error"), "throughput": ("throught", "ranking_throughput")}
    wire_field, metric = ranking_fields[ranking]
    if row.get(wire_field) is not None:
        metrics[metric] = {"value": row[wire_field], "unit": "UNKNOWN", "semantic_status": "UNKNOWN", "wire_field": wire_field}
    return metrics


def _external_metrics(row):
    mapping = {"callCount": ("call_count", "count"), "count": ("call_count", "count"), "errorCount": ("error_count", "count"), "errorTotalCount": ("error_count", "count"), "errorRate": ("error_rate", "percent"), "responseTimeMillisecondAvg": ("response_avg", "ms"), "avgResponseTime": ("response_avg", "ms"), "responseP95": ("p95", "ms"), "responseP99": ("p99", "ms")}
    metrics = {}
    for field, (metric, unit) in mapping.items():
        if row.get(field) is not None and metric not in metrics:
            metrics[metric] = {"value": row[field], "unit": unit}
    return metrics


def _bounded_completeness(response, count):
    data = response.get("data")
    total = data.get("totalElements", data.get("total")) if isinstance(data, Mapping) else None
    if isinstance(total, int) and count >= total:
        return "FULL"
    return "BOUNDED" if count else "UNKNOWN"
