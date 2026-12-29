from __future__ import annotations

import json
from typing import Mapping
from .action_contracts import apply_action_contracts
from .normalize_diag import metrics


def _instances(nodes, source, run_id, raw_ref):
    items = []
    for node in nodes:
        instance_id = node.get("instanceId") or node.get("id")
        name = node.get("name") or str(instance_id) if instance_id is not None else None
        node_type = str(node.get("type") or node.get("nodeType") or "").upper()
        has_explicit_type = node.get("type") or node.get("nodeType")
        is_content_row = not has_explicit_type and instance_id not in (None, "") and name not in (None, "")
        if "INSTANCE" not in node_type and not is_content_row and not any(node.get(field) not in (None, "") for field in ("serverName", "agentId")):
            continue
        identity = dict(business_system_id=source["business_system_id"],
                        application_id=source["application_id"], instance_id=instance_id)
        wire = dict(bizSystemId=source["business_system_id"], applicationId=source["application_id"],
                    instanceId=instance_id)
        wire.update({k: node[k] for k in ("hostId", "processName", "ip", "env", "instanceIp")
                     if node.get(k) not in (None, "")})
        item = dict(item_ref=f"instance-{len(items)+1:04d}", item_type="instance", kind="instance",
                    name=node.get("name") or str(instance_id), source_run_id=run_id, source_refs=[raw_ref],
                    scope=dict(type="instance", **identity), source={"capability": source["capability"]},
                    identity=identity, wire_identity=wire, metrics=metrics(node))
        items.append(apply_action_contracts(item))
    return items


def _jvm_chart(response, source, run_id, raw_ref):
    data = response.get("data")
    charts = []
    metric_summaries = []
    if isinstance(data, Mapping):
        for chart_key, chart_body in data.items():
            if not isinstance(chart_body, Mapping):
                continue
            chart_data = chart_body.get("data")
            if not isinstance(chart_data, Mapping) or not isinstance(chart_data.get("series"), list):
                continue
            if source.get("chart") == "thread_pool" and chart_key != source.get("metricCategory"):
                continue
            chart_data = _named_series(chart_key, chart_data, source.get("chart"))
            chart_body = dict(chart_body, data=chart_data)
            series = []
            for raw_series in chart_data["series"]:
                if not isinstance(raw_series, Mapping):
                    continue
                points = raw_series.get("data") or raw_series.get("points") or []
                if not isinstance(points, list):
                    points = []
                numeric = [point.get("y") for point in points if isinstance(point, Mapping) and isinstance(point.get("y"), (int, float))]
                summary = {}
                if numeric:
                    summary = {
                        "min": min(numeric),
                        "max": max(numeric),
                        "avg": round(sum(numeric) / len(numeric), 4),
                        "point_count": len(numeric),
                    }
                series.append({
                    "name": raw_series.get("name"),
                    "raw_name": raw_series.get("raw_name"),
                    "point_count": len(points),
                    "summary": summary,
                    "points": points,
                })
            charts.append({"chart": chart_key, "series": series, "series_count": len(series)})
            metric_summaries.extend(_jvm_metric_summaries(chart_key, chart_body))
    items = [{
        "item_ref": "jvm-chart-0001",
        "item_type": "jvm_chart",
        "kind": "jvm_chart",
        "name": source.get("chart"),
        "source_run_id": run_id,
        "source_refs": [raw_ref],
        "scope": {"type": "instance", "business_system_id": source.get("business_system_id"), "application_id": source.get("application_id"), "instance_id": source.get("instance_id"), "chart": source.get("chart")},
        "source": {"capability": "read_jvm_chart", "chart": source.get("chart")},
        "identity": {"business_system_id": source.get("business_system_id"), "application_id": source.get("application_id"), "instance_id": source.get("instance_id"), "chart": source.get("chart")},
        "wire_identity": {"bizSystemId": source.get("business_system_id"), "applicationId": source.get("application_id"), "instanceId": source.get("instance_id")},
        "charts": charts,
        "metric_summaries": metric_summaries,
        "available_actions": [],
        "action_contracts": [],
        "action_blockers": [],
    }]
    if source.get("metricCategory"):
        items[0]["wire_identity"]["metricCategory"] = source["metricCategory"]
    return items


def _named_series(key, data, chart):
    axes = data.get("yAxis") or []
    rows = [s for s in data["series"] if isinstance(s, Mapping)]
    names = [s.get("name") for s in rows]
    out = []
    for i, s in enumerate(rows):
        name = names[i]
        axis = s.get("yAxis", 0)
        unit = axes[axis].get("tickUnit") if type(axis) is int and 0 <= axis < len(axes) else None
        label = name
        if not name or name == "NULL" or names.count(name) > 1:
            if chart == "gc":
                role = "duration" if unit in ("ms", "s", "us") or (not unit and i == 1) else "count"
                label = f"{name or key} / {role}"
            elif chart == "thread_pool":
                from .diag_sources import POOL_METRICS
                labels = (POOL_METRICS + ",MaxThreads").split(",")
                label = labels[i] if i < len(labels) else f"thread_pool_{i+1}"
            else:
                label = "thread_count" if chart == "threads" else str(name or key)
            if any(row["name"] == label for row in out):
                label += f" #{i+1}"
        out.append(dict(s, name=label, raw_name=name, unit=unit))
    return dict(data, series=out)


def _jvm_metric_summaries(chart_name, chart_body):
    chart_data = chart_body.get("data") if isinstance(chart_body, Mapping) else None
    if not isinstance(chart_data, Mapping):
        return []
    axes = chart_data.get("yAxis") if isinstance(chart_data.get("yAxis"), list) else []
    default_unit = ""
    if axes and isinstance(axes[0], Mapping):
        default_unit = axes[0].get("tickUnit") or ""
    groups = {}
    order = []
    for raw_series in chart_data.get("series") or []:
        if not isinstance(raw_series, Mapping):
            continue
        base_name = str(raw_series.get("name") or chart_name)
        points = raw_series.get("data") or raw_series.get("points") or []
        if not isinstance(points, list):
            continue
        for point_index, point in enumerate(points):
            if not isinstance(point, Mapping):
                continue
            observations = _jvm_point_observations(point, base_name, raw_series.get("unit") or default_unit)
            for metric, unit, value in observations:
                if not isinstance(value, (int, float)) or isinstance(value, bool):
                    continue
                key = (metric, unit)
                if key not in groups:
                    groups[key] = []
                    order.append(key)
                groups[key].append((point.get("x"), point_index, value))
    summaries = []
    for metric, unit in order:
        observations = groups[(metric, unit)]
        values = [value for _timestamp, _index, value in observations]
        numeric_timestamps = [
            timestamp
            for timestamp, _index, _value in observations
            if isinstance(timestamp, (int, float)) and not isinstance(timestamp, bool)
        ]
        latest = sorted(
            observations,
            key=lambda row: (
                row[0] if isinstance(row[0], (int, float)) else float("-inf"),
                row[1],
            ),
        )[-1][2]
        summary = {
            "chart": chart_name,
            "metric": metric,
            "unit": unit,
            "min": min(values),
            "max": max(values),
            "avg": round(sum(values) / len(values), 4),
            "latest": latest,
            "point_count": len(values),
        }
        if numeric_timestamps:
            summary["window"] = {
                "start_epoch_ms": min(numeric_timestamps),
                "end_epoch_ms": max(numeric_timestamps),
            }
        summaries.append(summary)
    return summaries


def _jvm_point_observations(point, base_name, default_unit):
    tooltip = point.get("tooltip")
    if isinstance(tooltip, str):
        try:
            decoded = json.loads(tooltip)
        except json.JSONDecodeError:
            decoded = None
        tooltip_data = decoded.get("data") if isinstance(decoded, Mapping) else None
        if isinstance(tooltip_data, list):
            observations = []
            for row in tooltip_data:
                if not isinstance(row, Mapping) or row.get("value") is None:
                    continue
                title = row.get("title")
                metric = f"{base_name} / {title}" if title not in (None, "") else base_name
                observations.append((metric, row.get("unit") or "", row.get("value")))
            if observations:
                return observations
    return [(base_name, default_unit, point.get("y"))]


def _application_info(response, source, run_id, raw_ref):
    data = response.get("data")
    if not isinstance(data, Mapping) or not data.get("applicationId"):
        return []
    return [{
        "item_ref": "application-info-0001",
        "item_type": "application_info",
        "kind": "application_info",
        "name": data.get("applicationName") or data.get("applicationDisplayName"),
        "source_run_id": run_id,
        "source_refs": [raw_ref],
        "scope": {"type": "application", "business_system_id": str(data.get("systemId") or source.get("business_system_id")), "application_id": str(data.get("applicationId"))},
        "source": {"capability": "read_application_info"},
        "identity": {"business_system_id": str(data.get("systemId") or source.get("business_system_id")), "application_id": str(data.get("applicationId")), "biz_system_name": data.get("bizSystemName"), "application_name": data.get("applicationName")},
        "wire_identity": {"bizSystemId": data.get("systemId"), "applicationId": data.get("applicationId")},
        "attributes": {
            "language": data.get("language"),
            "language_id": data.get("languageId"),
            "technology": data.get("technology"),
            "tech_description": data.get("techDesc"),
            "application_display_name": data.get("applicationDisplayName"),
        },
        "available_actions": [],
        "action_contracts": [],
        "action_blockers": [],
    }]


def _agent_version(response, source, run_id, raw_ref):
    instance_id = response.get("instanceId")
    if instance_id in (None, ""):
        return []
    return [{
        "item_ref": "agent-version-0001",
        "item_type": "agent_version",
        "kind": "agent_version",
        "name": response.get("instanceName"),
        "source_run_id": run_id,
        "source_refs": [raw_ref],
        "scope": {"type": "instance", "business_system_id": source.get("business_system_id"), "application_id": source.get("application_id"), "instance_id": str(instance_id)},
        "source": {"capability": "read_agent_version"},
        "identity": {"business_system_id": source.get("business_system_id"), "application_id": source.get("application_id"), "instance_id": str(instance_id)},
        "wire_identity": {"bizSystemId": source.get("business_system_id"), "applicationId": source.get("application_id"), "instanceId": str(instance_id)},
        "agent": {
            "java_agent_version": response.get("agentVersion"),
            "one_agent_version": response.get("oneAgentVersion"),
            "stack_snapshot_enabled": response.get("stackSnapshotEnabled"),
            "os": response.get("os"),
            "host_name": response.get("hostName"),
            "host_ip": response.get("hostIp"),
            "idc": response.get("idc"),
            "instance_name": response.get("instanceName"),
        },
        "available_actions": [],
        "action_contracts": [],
        "action_blockers": [],
    }]


def _instance_cpu_chart(response, source, run_id, raw_ref):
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
            series.append({"name": raw_series.get("name"), "unit": "percent", "point_count": len(points), "summary": summary, "points": points})
    if not series:
        return []
    return [{
        "item_ref": "instance-cpu-chart-0001",
        "item_type": "instance_cpu_chart",
        "kind": "instance_cpu_chart",
        "name": "CPU使用率",
        "source_run_id": run_id,
        "source_refs": [raw_ref],
        "scope": {"type": "instance", "business_system_id": source.get("business_system_id"), "application_id": source.get("application_id"), "instance_id": source.get("instance_id"), "metric": "cpu_usage"},
        "source": {"capability": "read_instance_cpu_chart"},
        "identity": {"business_system_id": source.get("business_system_id"), "application_id": source.get("application_id"), "instance_id": source.get("instance_id")},
        "wire_identity": {"bizSystemId": source.get("business_system_id"), "applicationId": source.get("application_id"), "instanceId": source.get("instance_id")},
        "series": series,
        "available_actions": [],
        "action_contracts": [],
        "action_blockers": [],
    }]


def _instance_agent_check(response, source, run_id, raw_ref):
    data = response.get("data")
    message = data.get("message") if isinstance(data, Mapping) else None
    if message is None:
        return []
    return [{
        "item_ref": "instance-agent-check-0001",
        "item_type": "instance_agent_check",
        "kind": "instance_agent_check",
        "name": "agent-check",
        "source_run_id": run_id,
        "source_refs": [raw_ref],
        "source": {"capability": "read_instance_agent_check"},
        "identity": {"application_id": source.get("application_id"), "business_system_id": source.get("business_system_id")},
        "wire_identity": {"applicationId": source.get("application_id"), "bizSystemId": source.get("business_system_id")},
        "attributes": {"agent_present": str(message).lower() == "true", "message": message},
        "available_actions": [],
        "action_contracts": [],
        "action_blockers": [],
    }]
