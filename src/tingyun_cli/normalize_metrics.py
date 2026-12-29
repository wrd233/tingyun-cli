from __future__ import annotations

from typing import Mapping
from .action_contracts import apply_action_contracts
from .candidates import candidate_semantic_kind
from .normalize_shared import _candidate_metrics, _external_metrics, _friendly_identity, _recent_scope


def alarm_legend(response, series, unit):
    data = response.get("data") or {}
    chart = (data.get("chart") or data) if isinstance(data, Mapping) else {}
    if not isinstance(chart, Mapping):
        return unit
    axes = chart.get("yAxis") or []
    if isinstance(axes, Mapping):
        axes = [axes]
    axis_unit = axes[0].get("tickUnit") if isinstance(axes, list) and axes and isinstance(axes[0], Mapping) else None
    unit = chart.get("unit") or data.get("unit") or axis_unit or unit
    for point in series:
        key = "series_name" if "series_name" in point else "name"
        raw = point.get(key)
        if isinstance(raw, str) and raw not in ("threshold", "current", "actual"):
            tag = raw.lower()
            point["raw_series_key"] = raw
            if any(s in tag for s in ("threshold", "limit", "阈值")):
                point[key] = "threshold"
            elif any(s in tag for s in ("actual", "current", "realvalue", "metricvalue", "real_value", "metric_value", "实际", "当前")):
                point[key] = "actual"
        if unit and unit != "UNKNOWN":
            point.setdefault("unit", unit)
    return unit


def _recent_requests(rows, source, run_id, raw_ref):
    items = []
    for index, row in enumerate(rows, 1):
        identity = {field: row[field] for field in ("applicationId", "actionId", "systemId", "requestType") if row.get(field) not in (None, "")}
        identity["bizSystemId"] = source["business_system_id"]
        name = row.get("actionName") or row.get("name") or ""
        semantic_kind = candidate_semantic_kind(str(name), str(row.get("requestType") or ""))
        metrics = _candidate_metrics(row, source["ranking"])
        ranking_metric = {"response": ("ranking_response", "response"), "error": ("ranking_error", "error"), "throughput": ("ranking_throughput", "throught")}[source["ranking"]]
        ranking_value = metrics.get(ranking_metric[0], {}).get("value")
        selection_provenance = {"strategy": f"{source['ranking']}_rank", "rank": index, "candidate_count": len(rows)}
        if ranking_value is not None:
            selection_provenance.update({"ranking_value": ranking_value, "wire_field": ranking_metric[1]})
        item = {"item_ref": f"request-candidate-{index:04d}", "item_type": "request_candidate", "kind": "candidate", "name": name, "semantic_kind": semantic_kind, "source_run_id": run_id, "source_refs": [raw_ref], "labels": {"applicationName": row.get("applicationName"), "requestType": row.get("requestType")}, "scope": _recent_scope(identity), "source": {"capability": source["capability"], "ranking": source["ranking"]}, "selection_provenance": selection_provenance, "metrics": metrics, "identity": _friendly_identity(identity), "wire_identity": identity}
        apply_action_contracts(item)
        items.append(item)
    return items


def _health_windows(rows, source, run_id, raw_ref):
    items = []
    level_counts = {}
    for index, row in enumerate(rows, 1):
        level = row.get("eventLevel")
        level_counts[str(level)] = level_counts.get(str(level), 0) + 1
        items.append({
            "item_ref": f"health-window-{index:04d}",
            "item_type": "health_window",
            "kind": "health_window",
            "name": f"window-{index:04d}",
            "source_run_id": run_id,
            "source_refs": [raw_ref],
            "scope": {"type": "application", "business_system_id": source.get("business_system_id"), "application_id": source.get("application_id")},
            "source": {"capability": "read_health_windows"},
            "identity": {"business_system_id": source.get("business_system_id"), "application_id": source.get("application_id"), "begin_time": row.get("beginTime"), "end_time": row.get("endTime")},
            "wire_identity": {"bizSystemId": source.get("business_system_id"), "applicationId": source.get("application_id")},
            "window": {
                "begin_time": row.get("beginTime"),
                "end_time": row.get("endTime"),
                "actual_begin_time": row.get("actualBeginTime"),
                "event_level": level,
                "event_type": row.get("eventType"),
            },
            "available_actions": [],
            "action_contracts": [],
            "action_blockers": [],
        })
    return items, {"window_count": len(items), "event_level_counts": level_counts, "completeness": "BOUNDED" if items else "EMPTY"}


def _request_info(response, source, run_id, raw_ref):
    data = response.get("data")
    if not isinstance(data, Mapping) or not data.get("actionName"):
        return []
    return [{
        "item_ref": "request-info-0001",
        "item_type": "request_info",
        "kind": "request_info",
        "name": data.get("actionName"),
        "source_run_id": run_id,
        "source_refs": [raw_ref],
        "source": {"capability": "read_request_info"},
        "identity": {"business_system_id": data.get("systemId") or source.get("business_system_id"), "application_id": data.get("applicationId") or source.get("application_id"), "action_id": data.get("actionId") or source.get("action_id")},
        "wire_identity": {"bizSystemId": data.get("systemId") or source.get("business_system_id"),
                          "applicationId": data.get("applicationId") or source.get("application_id"),
                          "actionId": data.get("actionId") or source.get("action_id"),
                          **{k: data[k] for k in ("actionType", "requestType", "actionName") if data.get(k)}},
        "attributes": {
            "action_name": data.get("actionName"),
            "action_display_name": data.get("actionDisplayName"),
            "application_name": data.get("applicationName"),
            "biz_system_name": data.get("bizSystemName"),
            "labels": data.get("labelDtoList") or [],
        },
        "available_actions": [],
        "action_contracts": [],
        "action_blockers": [],
    }]


def _chart_item(response, source, run_id, raw_ref, kind, chart_name):
    data = response.get("data")
    series = []
    if isinstance(data, Mapping) and isinstance(data.get("series"), list):
        for raw_series in data["series"]:
            if not isinstance(raw_series, Mapping):
                continue
            points = raw_series.get("data") or raw_series.get("points") or []
            if not isinstance(points, list):
                points = []
            numeric = [point.get("y") for point in points if isinstance(point, Mapping) and isinstance(point.get("y"), (int, float))]
            summary = {}
            if numeric:
                summary = {"min": min(numeric), "max": max(numeric), "avg": round(sum(numeric) / len(numeric), 4), "point_count": len(numeric)}
            series.append({"name": raw_series.get("name"), "type": raw_series.get("type"), "point_count": len(points), "summary": summary, "points": points})
    if not series:
        return []
    return [{
        "item_ref": f"{kind}-0001",
        "item_type": kind,
        "kind": kind,
        "name": chart_name,
        "source_run_id": run_id,
        "source_refs": [raw_ref],
        "source": {"capability": source.get("capability"), "chart": source.get("chart")},
        "identity": {"business_system_id": source.get("business_system_id"), "application_id": source.get("application_id"), "action_id": source.get("action_id")},
        "scope": {"type": "chart", "chart": chart_name, "business_system_id": source.get("business_system_id")},
        "series": series,
        "available_actions": [],
        "action_contracts": [],
        "action_blockers": [],
    }]


def _apm_profiles(response, source, run_id, raw_ref):
    data = response.get("data")
    if not isinstance(data, Mapping):
        return []
    return [{
        "item_ref": "apm-profiles-0001",
        "item_type": "apm_profiles",
        "kind": "apm_profiles",
        "name": "profile-settings",
        "source_run_id": run_id,
        "source_refs": [raw_ref],
        "source": {"capability": "read_apm_profiles"},
        "identity": {},
        "attributes": dict(data),
        "available_actions": [],
        "action_contracts": [],
        "action_blockers": [],
    }]


def _health_level_statistics(response, source, run_id, raw_ref):
    data = response.get("data")
    if not isinstance(data, Mapping):
        return []
    return [{
        "item_ref": "health-level-statistics-0001",
        "item_type": "health_level_statistics",
        "kind": "health_level_statistics",
        "name": "health-levels",
        "source_run_id": run_id,
        "source_refs": [raw_ref],
        "source": {"capability": "read_health_level_statistics"},
        "identity": {"business_system_id": source.get("business_system_id")},
        "wire_identity": {"bizSystemId": source.get("business_system_id")},
        "attributes": {"biz_system": data.get("bizSystem") or {}, "application": data.get("application") or {}, "instance": data.get("instance") or {}, "action": data.get("action") or {}},
        "available_actions": [],
        "action_contracts": [],
        "action_blockers": [],
    }]


def _external(rows, source, run_id, raw_ref):
    items = []
    for index, row in enumerate(rows[:100], 1):
        name = row.get("name") or row.get("text") or row.get("host") or row.get("domain") or row.get("value")
        dependency_uri = row.get("uri") or row.get("url") or row.get("value")
        dependency = name or dependency_uri
        identity = {"business_system_id": source["business_system_id"],
                    "application_id": source["application_id"], "dependency": dependency}
        wire = {"bizSystemId": source["business_system_id"], "applicationId": source["application_id"],
                "text": row.get("text"), "value": row.get("value")}
        if source.get("component") and row.get("value"):
            wire.update(source["component"], opName=row["value"])
        items.append(apply_action_contracts({
            "item_ref": f"external-dependency-{index:04d}",
            "item_type": "external_dependency", "kind": "external_dependency",
            "name": str(name or ""), "dependency_uri": dependency_uri,
            "source_run_id": run_id, "source_refs": [raw_ref],
            "scope": {"type": "external_dependency", **identity},
            "source": {"capability": source["capability"]},
            "identity": identity, "wire_identity": wire, "metrics": _external_metrics(row),
        }))
    return items
