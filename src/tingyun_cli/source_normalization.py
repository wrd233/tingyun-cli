from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Mapping, Optional, Tuple

from .candidates import candidate_semantic_kind
from .action_contracts import apply_action_contracts
from .trace_url import build_trace_detail_url


def normalize_source(kind: str, response: Mapping[str, Any], source: Mapping[str, Any], *, run_id: str, raw_ref: str) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    rows = _extract_rows(response)
    if kind == "alarm_events":
        return _alarm_events(rows, source, run_id, raw_ref), {"completeness": _bounded_completeness(response, len(rows))}
    if kind == "alarm_detail":
        return _alarm_detail(rows, source, run_id, raw_ref), {}
    if kind == "recent_requests":
        return _recent_requests(rows, source, run_id, raw_ref), {"completeness": _bounded_completeness(response, len(rows))}
    if kind == "instance_context":
        nodes = _graph_nodes(response)
        items = _instances(nodes, source, run_id, raw_ref)
        return items, {"instance_count": len(items), "node_count": len(nodes), "completeness": "UNKNOWN"}
    if kind == "external_calls":
        return _external(rows, source, run_id, raw_ref), {"completeness": _bounded_completeness(response, len(rows))}
    if kind == "trace_exceptions":
        return _exceptions(rows, source, run_id, raw_ref), {"completeness": _bounded_completeness(response, len(rows))}
    if kind == "trace_stack":
        frames = response.get("data")
        if not isinstance(frames, list) or not all(isinstance(frame, str) for frame in frames):
            return [], {
                "completeness": "UNKNOWN",
                "protocol_mismatch": {
                    "reason_code": "PROTOCOL_SHAPE_MISMATCH",
                    "expected": "data: array[string]",
                    "actual_data_type": type(frames).__name__,
                },
            }
        items = _trace_stack(response, source, run_id, raw_ref)
        return items, {"completeness": "BOUNDED" if items else "UNKNOWN"}
    if kind in {"performance_error_series", "performance_throughput_series", "alarm_metric_series"}:
        series = _series(response)
        metric = source.get("metric")
        unit = source.get("unit")
        items = [{"item_ref": f"series-point-{index:04d}", "item_type": "metric_series_point", "source_run_id": run_id, "source_refs": [raw_ref], **dict(point)} for index, point in enumerate(series, 1)]
        return items, {"metric": {"semantic": metric, "unit": unit, "aggregation": source.get("aggregation", "series"), "semantic_status": source.get("semantic_status", "UNKNOWN")}, "completeness": "BOUNDED" if items else "UNKNOWN"}
    if kind == "jvm_chart":
        return _jvm_chart(response, source, run_id, raw_ref), {"chart": source.get("chart"), "completeness": "BOUNDED"}
    if kind == "application_info":
        return _application_info(response, source, run_id, raw_ref), {"completeness": "BOUNDED"}
    if kind == "agent_version":
        return _agent_version(response, source, run_id, raw_ref), {"completeness": "BOUNDED"}
    if kind == "instance_cpu_chart":
        return _instance_cpu_chart(response, source, run_id, raw_ref), {"metric": "cpu_usage", "unit": "percent", "completeness": "BOUNDED"}
    if kind == "health_windows":
        return _health_windows(_extract_rows(response), source, run_id, raw_ref)
    if kind == "trace_sql":
        return _trace_sql(response, source, run_id, raw_ref), {"completeness": "BOUNDED" if response.get("data") else "EMPTY"}
    if kind == "trace_snapshot":
        return _trace_snapshot(_extract_rows(response), source, run_id, raw_ref)
    if kind in {"alarm_rules", "external_traces", "error_smart_actions", "error_smart_exceptions", "trace_logs"}:
        return _rows_items(kind, _extract_rows(response), source, run_id, raw_ref)
    if kind == "error_traces":
        return _error_traces(_extract_rows(response), source, run_id, raw_ref)
    if kind == "trace_locate":
        return _trace_locate(response, source, run_id, raw_ref)
    if kind == "alarm_config_catalog":
        return _alarm_config_catalog(response, run_id, raw_ref), {"target_type_count": len((response.get("data") or {}).get("targetGroup") or []), "completeness": "BOUNDED"}
    if kind == "request_info":
        return _request_info(response, source, run_id, raw_ref), {"completeness": "BOUNDED"}
    if kind == "action_chart":
        return _chart_item(response, source, run_id, raw_ref, "action_chart", source.get("chart")), {"completeness": "BOUNDED"}
    if kind == "apdex_series":
        return _chart_item(response, source, run_id, raw_ref, "apdex_series", "apdex"), {"metric": "apdex", "completeness": "BOUNDED"}
    if kind == "apm_profiles":
        return _apm_profiles(response, source, run_id, raw_ref), {"completeness": "BOUNDED"}
    if kind == "instance_agent_check":
        return _instance_agent_check(response, source, run_id, raw_ref), {"completeness": "BOUNDED"}
    if kind == "health_level_statistics":
        return _health_level_statistics(response, source, run_id, raw_ref), {"completeness": "BOUNDED"}
    if kind == "alarm_summary":
        return _alarm_summary(response, source, run_id, raw_ref), {"chart": source.get("chart"), "completeness": "BOUNDED"}
    return [], {"completeness": "UNKNOWN"}


def _alarm_events(rows, source, run_id, raw_ref):
    items = []
    for index, row in enumerate(rows, 1):
        alarm_id = row.get("id") or row.get("eventId") or row.get("eventTraceId")
        parent = _parent_group(row.get("parentGroup"))
        business_id = parent.get("$biz_system_id") or parent.get("bizSystemId")
        application_id = parent.get("$application_id") or parent.get("applicationId")
        items.append(apply_action_contracts({"item_ref": f"alarm-event-{index:04d}", "item_type": "alarm_event", "kind": "alarm_event", "name": _target_name(row, alarm_id), "source_run_id": run_id, "source_refs": [raw_ref], "scope": {"type": "alarm", "alarm_id": alarm_id}, "source": {"capability": source["capability"]}, "identity": {"alarm_id": alarm_id, "business_system_id": business_id, "application_id": application_id}, "wire_identity": {"alarmEventId": alarm_id, "bizSystemId": business_id, "applicationId": application_id}}))
    return items


def _alarm_detail(rows, source, run_id, raw_ref):
    items = []
    item_index = 0
    for row in rows:
        parent = _parent_group(row.get("parentGroup"))
        alarm_id = row.get("id") or source.get("alarm_id")
        business_id = parent.get("$biz_system_id") or parent.get("bizSystemId") or source.get("business_system_id")
        application_id = parent.get("$application_id") or parent.get("applicationId") or source.get("application_id")
        event_items = row.get("eventItems") or row.get("alarmEventItems") or []
        event_trace_ids = [item.get("eventTraceId") for item in event_items if isinstance(item, Mapping) and item.get("eventTraceId") not in (None, "")]
        target = row.get("target") if isinstance(row.get("target"), Mapping) else {}
        metrics = _alarm_event_details(event_items)
        if not metrics:
            metrics = [metric for metric in row.get("metrics", []) if isinstance(metric, Mapping)]
        if not metrics:
            metrics = [row]
        for metric in metrics:
            item_index += 1
            wire = {"alarmEventId": alarm_id, "bizSystemId": business_id, "applicationId": application_id}
            if metric.get("metric") not in (None, ""):
                wire["metric"] = metric["metric"]
            code_index = metric.get("codeIndex") or metric.get("conditionName")
            if code_index not in (None, ""):
                wire["codeIndex"] = code_index
            for field in ("policyId", "policyCheckMode", "product"):
                if row.get(field) not in (None, ""):
                    wire[field] = row[field]
            if target.get("key") not in (None, ""):
                wire["targetType"] = target["key"]
            elif row.get("targetType") not in (None, ""):
                wire["targetType"] = row["targetType"]
            if target.get("key") == "$$transaction" and target.get("value") not in (None, ""):
                wire["actionId"] = target["value"]
            if target.get("key") == "$$application_instance" and target.get("value") not in (None, ""):
                wire["instanceId"] = target["value"]
            if event_items:
                wire["eventItems"] = event_items
            target_summary = _alarm_target_summary(target)
            alarm_summary = _alarm_detail_summary(row, metric, event_items)
            items.append(apply_action_contracts({"item_ref": f"alarm-detail-{item_index:04d}", "item_type": "alarm_detail", "kind": "alarm_detail", "name": _target_name(row, alarm_id), "source_run_id": run_id, "source_refs": [raw_ref], "scope": {"type": "alarm", "alarm_id": alarm_id}, "source": {"capability": source["capability"]}, "identity": {"alarm_id": alarm_id, "business_system_id": business_id, "application_id": application_id, "action_id": wire.get("actionId"), "instance_id": wire.get("instanceId"), "event_trace_ids": event_trace_ids}, "wire_identity": wire, **({"target": target_summary} if target_summary else {}), **({"alarm": alarm_summary} if alarm_summary else {})}))
    return items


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
        items.append(apply_action_contracts({"item_ref": f"instance-{len(items)+1:04d}", "item_type": "instance", "kind": "instance", "name": node.get("name") or str(instance_id), "source_run_id": run_id, "source_refs": [raw_ref], "scope": {"type": "instance", "business_system_id": source["business_system_id"], "application_id": source["application_id"], "instance_id": instance_id}, "source": {"capability": source["capability"]}, "identity": {"business_system_id": source["business_system_id"], "application_id": source["application_id"], "instance_id": instance_id}, "wire_identity": {"bizSystemId": source["business_system_id"], "applicationId": source["application_id"], "instanceId": instance_id}}))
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
    return items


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
            observations = _jvm_point_observations(point, base_name, default_unit)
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


def _trace_sql(response, source, run_id, raw_ref):
    data = response.get("data")
    if not isinstance(data, Mapping) or not data.get("sql"):
        return []
    observed_time = {"timestamp_epoch_ms": source.get("query_timestamp")}
    return [{
        "item_ref": "trace-sql-0001",
        "item_type": "trace_sql",
        "kind": "trace_sql",
        "name": "sql-node",
        "source_run_id": run_id,
        "source_refs": [raw_ref],
        "scope": {"type": "trace_node", "trace_id": source.get("trace_id"), "tree_id": source.get("tree_id")},
        "source": {"capability": "read_trace_sql"},
        "identity": {"business_system_id": source.get("business_system_id"), "trace_id": source.get("trace_id"), "tree_id": source.get("tree_id"), "query_timestamp": source.get("query_timestamp")},
        "wire_identity": {"bizSystemId": source.get("business_system_id"), "traceId": source.get("trace_id"), "treeId": source.get("tree_id"), "queryTimestamp": source.get("query_timestamp")},
        "observed_time": observed_time,
        "trace_sample": _trace_sample_from_source(
            source, source.get("trace_id"), observed_time
        ),
        "sql": data.get("sql"),
        "available_actions": [],
        "action_contracts": [],
        "action_blockers": [],
    }]


def _trace_snapshot(rows, source, run_id, raw_ref):
    parent_sample = source.get("trace_sample")
    expected_trace_id = (
        parent_sample.get("trace_id")
        if isinstance(parent_sample, Mapping)
        else source.get("trace_id")
    )
    observed_trace_ids = sorted({
        str(row.get("tranceId"))
        for row in rows
        if isinstance(row, Mapping) and row.get("tranceId") not in (None, "")
    })
    if (
        expected_trace_id not in (None, "")
        and observed_trace_ids
        and any(value != str(expected_trace_id) for value in observed_trace_ids)
    ):
        return [], {
            "span_count": 0,
            "completeness": "UNKNOWN",
            "protocol_mismatch": {
                "reason_code": "TRACE_SAMPLE_IDENTITY_MISMATCH",
                "expected_trace_id": str(expected_trace_id),
                "observed_trace_ids": observed_trace_ids,
            },
        }
    items = []
    for index, row in enumerate(rows, 1):
        observed_time = {
            key: value
            for key, value in (
                ("start_epoch_ms", row.get("startTime")),
                ("end_epoch_ms", row.get("endTime")),
            )
            if value not in (None, "")
        }
        trace_id = row.get("tranceId") or source.get("trace_id")
        items.append({
            "item_ref": f"snapshot-span-{index:04d}",
            "item_type": "trace_snapshot_span",
            "kind": "trace_snapshot_span",
            "name": row.get("actionName") or f"span-{index:04d}",
            "source_run_id": run_id,
            "source_refs": [raw_ref],
            "scope": {"type": "trace", "trace_id": trace_id, "business_system_id": row.get("bizSystemId") or source.get("business_system_id")},
            "source": {"capability": "read_trace_snapshot"},
            "identity": {"trace_id": trace_id, "business_system_id": row.get("bizSystemId") or source.get("business_system_id"), "span_id": row.get("spanId"), "action_id": row.get("actionId"), "instance_id": row.get("instanceId")},
            "wire_identity": {"bizSystemId": row.get("bizSystemId"), "traceId": row.get("tranceId"), "applicationId": row.get("applicationId"), "actionId": row.get("actionId"), "instanceId": row.get("instanceId"), "spanId": row.get("spanId")},
            "observed_time": observed_time,
            "trace_sample": _trace_sample_from_source(source, trace_id, observed_time),
            "span": {
                "url": row.get("url"),
                "method_name": row.get("methodName"),
                "status_code": row.get("statusCode"),
                "action_name": row.get("actionName"),
                "application_name": row.get("applicationName"),
                "instance_name": row.get("instanceName"),
                "biz_system_name": row.get("bizSystemName"),
                "thread_id": row.get("threadId"),
                "thread_name": row.get("threadName"),
                "is_async": row.get("isAsync"),
                "response_time": row.get("responseTime"),
                "duration": row.get("duration"),
                "exclusive_time": row.get("exclusiveTime"),
                "exclusive_time_percentage": row.get("exclusiveTimePercentage"),
                "error_names": row.get("errorNames") or [],
                "client_ip": row.get("clientIp"),
                "external_ids": row.get("externalId") or [],
                "snapshot": row.get("snapshot"),
                "params": row.get("params"),
            },
            "available_actions": [],
            "action_contracts": [],
            "action_blockers": [],
        })
    return items, {"span_count": len(items), "completeness": "BOUNDED" if items else "EMPTY"}


def _rows_items(kind, rows, source, run_id, raw_ref):
    items = []
    for index, row in enumerate(rows, 1):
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
            "attributes": dict(row),
            "available_actions": [],
            "action_contracts": [],
            "action_blockers": [],
        }
        if kind == "alarm_rules" and row.get("id") is not None:
            item["scope"] = {"type": "alarm_rule", "rule_id": row.get("id"), "business_system_id": row.get("targetParentId"), "business_system_name": row.get("targetParentName")}
        if kind == "trace_logs":
            observed_time = _observed_timestamp(row.get("timestamp"))
            if observed_time:
                item["observed_time"] = observed_time
            item["trace_sample"] = _trace_sample_from_source(
                source, source.get("trace_id"), observed_time
            )
        items.append(item)
    return items, {"item_count": len(items), "completeness": "BOUNDED" if items else "EMPTY"}


def _error_traces(rows, source, run_id, raw_ref):
    items = []
    for index, row in enumerate(rows, 1):
        trace_guid = row.get("traceGuid") or row.get("actionGuid")
        business_system_id = source.get("business_system_id") or row.get("bizSystemId")
        application_id = source.get("application_id") or row.get("applicationId")
        timestamp_trace = row.get("timestampTrace")
        message = row.get("message") or ""
        identity = {
            "business_system_id": business_system_id,
            "application_id": application_id,
            "error_trace_id": row.get("id"),
            "trace_guid": trace_guid,
            "timestamp_trace": timestamp_trace,
            "action_id": row.get("actionId"),
            "instance_id": row.get("instanceId"),
            "error_name": row.get("errorName"),
        }
        wire_identity = {
            "bizSystemId": business_system_id,
            "applicationId": application_id,
            "actionType": row.get("actionType"),
            "actionId": row.get("actionId"),
            "traceGuid": trace_guid,
            "timestampTrace": timestamp_trace,
            "instanceId": row.get("instanceId"),
        }
        item = {
            "item_ref": f"error-trace-{index:04d}",
            "item_type": "error_trace",
            "kind": "error_trace",
            "name": row.get("actionName") or row.get("errorName") or trace_guid or f"error-trace-{index:04d}",
            "source_run_id": run_id,
            "source_refs": [raw_ref],
            "scope": {
                "type": "error_trace",
                "business_system_id": business_system_id,
                "application_id": application_id,
                "trace_guid": trace_guid,
            },
            "source": {"capability": source.get("capability"), "error_name": source.get("error_name")},
            "identity": identity,
            "wire_identity": wire_identity,
            "error": {
                "name": row.get("errorName"),
                "level": row.get("errorLevel"),
                "mode": row.get("errorMode"),
                "message": message,
                "message_lose": row.get("messageLose"),
                "cause_by": row.get("causeByMessage"),
                "stacktrace_md5": row.get("stacktraceMd5"),
                "client_ip": row.get("clientIp"),
                "error_url": _error_url_from_message(message),
            },
            "attributes": dict(row),
        }
        apply_action_contracts(item)
        items.append(item)
    return items, {"item_count": len(items), "completeness": "BOUNDED" if items else "EMPTY"}


def _trace_locate(response, source, run_id, raw_ref):
    data = response.get("data")
    if not isinstance(data, Mapping) or data.get("id") in (None, ""):
        return [], {
            "completeness": "UNKNOWN",
            "protocol_mismatch": {
                "reason_code": "PROTOCOL_SHAPE_MISMATCH",
                "expected": "data.id (numeric traceId)",
                "actual_data_type": type(data).__name__,
            },
        }
    trace_id = str(data["id"])
    business_system_id = data.get("bizSystemId") or source.get("business_system_id")
    application_id = data.get("applicationId") or source.get("application_id")
    action_guid = data.get("actionGuid") or data.get("traceGuid") or source.get("trace_guid")
    trace_detail_url = build_trace_detail_url(
        trace_id=trace_id,
        biz_system_id=business_system_id,
        application_id=application_id,
        action_guid=action_guid,
        time_period=source.get("time_period"),
        end_time=source.get("end_time"),
        tab="log",
    )
    item = {
        "item_ref": "trace-locate-0001",
        "item_type": "trace_locate",
        "kind": "trace_locate",
        "name": data.get("actionName") or data.get("actionAlias") or trace_id,
        "source_run_id": run_id,
        "source_refs": [raw_ref],
        "scope": {
            "type": "trace",
            "business_system_id": business_system_id,
            "application_id": application_id,
            "trace_id": trace_id,
            "action_guid": action_guid,
        },
        "source": {"capability": source.get("capability"), "query_timestamp": source.get("query_timestamp")},
        "identity": {
            "business_system_id": business_system_id,
            "application_id": application_id,
            "trace_id": trace_id,
            "trace_guid": action_guid,
            "action_id": data.get("actionId"),
            "instance_id": data.get("instanceId"),
        },
        "wire_identity": {
            "bizSystemId": business_system_id,
            "applicationId": application_id,
            "actionGuid": action_guid,
            "traceId": trace_id,
            "actionId": data.get("actionId"),
            "actionType": data.get("actionType"),
            "queryTimestamp": source.get("query_timestamp"),
            "instanceId": data.get("instanceId"),
        },
        "resolved_trace": {
            "status": data.get("status"),
            "url": data.get("url") or data.get("uri"),
            "instance_id": data.get("instanceId"),
            "instance_name": data.get("instanceName"),
            "application_name": data.get("applicationName"),
            "action_name": data.get("actionName"),
            "timestamp": data.get("timestamp"),
            "resp_time_ms": data.get("respTime") or data.get("duration"),
            "trace_detail_url": trace_detail_url,
        },
        "navigation": {"status": "SUCCESS", "verification": "CAPTURE_VERIFIED_TRACE_DETAIL_TEMPLATE", "url": trace_detail_url},
        "attributes": dict(data),
    }
    apply_action_contracts(item)
    return [item], {"completeness": "BOUNDED"}


def _error_url_from_message(message: str) -> Optional[str]:
    if not message:
        return None
    match = re.search(r"url:\s*(\S+)", message)
    if match:
        return match.group(1)
    match = re.search(r"https?://\S+", message)
    return match.group(0) if match else None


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
    if kind == "external_traces":
        return {"bizSystemId": row.get("bizSystemId"), "applicationId": row.get("applicationId"), "instanceId": row.get("instanceId"), "actionType": row.get("actionType")}
    if kind == "error_smart_actions":
        return {"bizSystemId": source.get("business_system_id"), "actionId": row.get("actionId") or row.get("actionCode")}
    if kind == "trace_logs":
        return {"traceId": source.get("trace_id"), "bizSystemId": source.get("business_system_id"), "applicationId": row.get("applicationId")}
    return {}


def _alarm_config_catalog(response, run_id, raw_ref):
    data = response.get("data") or {}
    items = []
    for index, target in enumerate(data.get("targetGroup") or [], 1):
        items.append({
            "item_ref": f"alarm-target-{index:04d}",
            "item_type": "alarm_target_group",
            "kind": "alarm_target_group",
            "name": target.get("targetCode"),
            "source_run_id": run_id,
            "source_refs": [raw_ref],
            "source": {"capability": "read_alarm_config_catalog"},
            "identity": {"target_code": target.get("targetCode"), "product": target.get("product")},
            "attributes": {"target_code": target.get("targetCode"), "groups": target.get("groups") or [], "product": target.get("product")},
            "available_actions": [],
            "action_contracts": [],
            "action_blockers": [],
        })
    return items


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
        "wire_identity": {"bizSystemId": data.get("systemId") or source.get("business_system_id"), "applicationId": data.get("applicationId") or source.get("application_id"), "actionId": data.get("actionId") or source.get("action_id")},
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


def _alarm_summary(response, source, run_id, raw_ref):
    data = response.get("data")
    attributes = {}
    series = []
    if isinstance(data, Mapping) and isinstance(data.get("series"), list):
        series = [{"name": raw.get("name"), "type": raw.get("type"), "points": raw.get("data") or []} for raw in data["series"] if isinstance(raw, Mapping)]
        attributes["series"] = series
    elif isinstance(data, Mapping):
        counts = {key: value for key, value in data.items() if key not in {"series", "success", "code", "status", "msg", "noTran"}}
        attributes["counts"] = counts
    if not attributes:
        return []
    return [{
        "item_ref": "alarm-summary-0001",
        "item_type": "alarm_summary",
        "kind": "alarm_summary",
        "name": source.get("chart"),
        "source_run_id": run_id,
        "source_refs": [raw_ref],
        "source": {"capability": "read_alarm_summary", "chart": source.get("chart")},
        "identity": {"chart": source.get("chart")},
        "attributes": attributes,
        "available_actions": [],
        "action_contracts": [],
        "action_blockers": [],
    }]


def _external(rows, source, run_id, raw_ref):
    items = []
    for index, row in enumerate(rows, 1):
        name = row.get("name") or row.get("text") or row.get("host") or row.get("domain") or row.get("value")
        dependency_uri = row.get("uri") or row.get("url") or row.get("value")
        dependency = name or dependency_uri
        items.append(apply_action_contracts({"item_ref": f"external-dependency-{index:04d}", "item_type": "external_dependency", "kind": "external_dependency", "name": str(name or ""), "dependency_uri": dependency_uri, "source_run_id": run_id, "source_refs": [raw_ref], "scope": {"type": "external_dependency", "business_system_id": source["business_system_id"], "application_id": source["application_id"], "dependency": dependency}, "source": {"capability": source["capability"]}, "identity": {"business_system_id": source["business_system_id"], "application_id": source["application_id"], "dependency": dependency}, "wire_identity": {"text": row.get("text"), "value": row.get("value")}, "metrics": _external_metrics(row)}))
    return items


def _exceptions(rows, source, run_id, raw_ref):
    items = []
    for index, row in enumerate(rows, 1):
        exception_class = row.get("exceptionClass") or row.get("exception_class") or row.get("class") or row.get("type")
        observed_time = {"timestamp_epoch_ms": source["query_timestamp"]}
        items.append({"item_ref": f"trace-exception-{index:04d}", "item_type": "trace_exception", "kind": "trace_exception", "source_run_id": run_id, "source_refs": [raw_ref], "scope": {"type": "trace_node", "trace_id": source["trace_id"], "tree_id": source["tree_id"]}, "source": {"capability": source["capability"]}, "identity": {"business_system_id": source["business_system_id"], "trace_id": source["trace_id"], "tree_id": source["tree_id"], "query_timestamp": source["query_timestamp"], "exception_class": exception_class}, "observed_time": observed_time, "trace_sample": _trace_sample_from_source(source, source["trace_id"], observed_time), "message": row.get("message") or row.get("errorMessage") or row.get("msg"), "stack": row.get("stack") or [], "signal_type": classify_exception_signal(row), "wire_signal": dict(row), "available_actions": []})
    return items


def _trace_stack(response, source, run_id, raw_ref):
    frames = response.get("data")
    if not isinstance(frames, list) or not all(isinstance(frame, str) for frame in frames):
        return []
    observed_time = {"timestamp_epoch_ms": source["query_timestamp"]}
    return [{
        "item_ref": "trace-stack-0001",
        "item_type": "trace_stack",
        "kind": "trace_stack",
        "source_run_id": run_id,
        "source_refs": [raw_ref],
        "scope": {"type": "trace_node", "trace_id": source["trace_id"], "tree_id": source["tree_id"]},
        "source": {"capability": source["capability"]},
        "identity": {"business_system_id": source["business_system_id"], "trace_id": source["trace_id"], "tree_id": source["tree_id"], "query_timestamp": source["query_timestamp"]},
        "observed_time": observed_time,
        "trace_sample": _trace_sample_from_source(
            source, source["trace_id"], observed_time
        ),
        "frames": list(frames),
        "frame_count": len(frames),
        "available_actions": [],
        "action_contracts": [],
        "action_blockers": [],
    }] if frames else []


def _trace_sample_from_source(source, trace_id, observed_time):
    existing = source.get("trace_sample")
    sample = dict(existing) if isinstance(existing, Mapping) else {}
    sample.setdefault("trace_id", trace_id)
    continuation = source.get("continuation_from")
    if "trace_sample_ref" not in sample and isinstance(continuation, Mapping):
        parent_run_id = continuation.get("run_id")
        parent_item_ref = continuation.get("item_ref")
        if parent_run_id not in (None, "") and parent_item_ref not in (None, ""):
            sample["trace_sample_ref"] = f"{parent_run_id}/{parent_item_ref}"
    if observed_time and "observed_time" not in sample:
        sample["observed_time"] = observed_time
    return sample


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


def _alarm_target_summary(target):
    if not isinstance(target, Mapping):
        return {}
    semantic_types = {
        "$$transaction": "TRANSACTION",
        "$$application_instance": "INSTANCE",
        "$$application": "APPLICATION",
        "$$server": "SERVER",
    }
    semantic_type = semantic_types.get(target.get("key"))
    if semantic_type is None:
        return {}
    summary = {"type": semantic_type}
    display = target.get("valueText") or target.get("displayName") or target.get("label") or target.get("name")
    if display not in (None, ""):
        summary["display"] = display
    return summary


def _alarm_detail_summary(row, metric, event_items):
    trigger_times = [
        item.get("beginTime")
        for item in event_items
        if isinstance(item, Mapping)
        and item.get("triggerType") is True
        and item.get("beginTime") not in (None, "")
    ]
    recovery_times = [
        item.get("ctime")
        for item in event_items
        if isinstance(item, Mapping)
        and item.get("resolveType") is True
        and item.get("ctime") not in (None, "")
    ]
    event_levels = [
        item.get("eventLevel")
        for item in event_items
        if isinstance(item, Mapping) and item.get("eventLevel") not in (None, "")
    ]
    values = {
        "name": row.get("name") or row.get("alarmName") or row.get("policyName"),
        "metric": metric.get("metric"),
        "code_index": metric.get("codeIndex") or metric.get("conditionName"),
        "threshold": _first_present((metric, "threshold"), (row, "threshold")),
        "observed_value": _first_present(
            (metric, "currentValue"),
            (metric, "value"),
            (row, "currentValue"),
        ),
        "policy_id": row.get("policyId"),
        "policy_check_mode": row.get("policyCheckMode"),
        "product": row.get("product"),
        "severity": _first_present(
            (row, "severity"), (row, "eventLevel"), (row, "level")
        ),
        "trigger_time": min(trigger_times) if trigger_times else row.get("triggerTime"),
        "recovery_time": max(recovery_times) if recovery_times else row.get("recoveryTime"),
    }
    if values["severity"] in (None, "") and event_levels:
        values["severity"] = event_levels[0]
    return {key: value for key, value in values.items() if value not in (None, "")}


def _alarm_event_details(event_items):
    details = []
    for event in event_items:
        if not isinstance(event, Mapping):
            continue
        rows = event.get("alarmEventDetails")
        if isinstance(rows, list):
            details.extend(dict(row) for row in rows if isinstance(row, Mapping))
    return details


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


def classify_exception_signal(row: Mapping[str, Any]) -> str:
    stack = row.get("stack") or row.get("stackTrace") or row.get("stack_trace")
    exception_class = row.get("exceptionClass") or row.get("exception_class") or row.get("class")
    exception_object = row.get("exception")
    explicit_error = row.get("error")
    message = row.get("message") or row.get("errorMessage") or row.get("msg")
    signal_name = str(row.get("type") or row.get("name") or row.get("eventType") or "").lower()
    if explicit_error is False and message and not (exception_class or stack or exception_object):
        return "ERROR_FLAG_FALSE_LOG_EVENT"
    if exception_class or stack or exception_object or explicit_error is True:
        return "THROWN_EXCEPTION"
    if "logged error" in signal_name and message:
        return "LOGGED_ERROR_EVENT"
    return "UNKNOWN_EXCEPTION_SIGNAL"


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
