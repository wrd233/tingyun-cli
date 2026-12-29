from __future__ import annotations

from typing import Mapping
from .action_contracts import apply_action_contracts
from .normalize_shared import _first_present, _parent_group, _target_name


def _alarm_events(rows, source, run_id, raw_ref):
    items = []
    for index, row in enumerate(rows, 1):
        alarm_id = row.get("id") or row.get("eventId") or row.get("eventTraceId")
        parent = _parent_group(row.get("parentGroup"))
        business_id = parent.get("$biz_system_id") or parent.get("bizSystemId")
        application_id = parent.get("$application_id") or parent.get("applicationId")
        summary = {
            "event_type": row.get("eventType"), "event_level": row.get("eventLevel"),
            "event_status": row.get("eventStatus"), "policy_name": row.get("policyName"),
            "description": row.get("description"), "target": _alarm_target_summary(row.get("target")),
            "begin_time": row.get("beginTime"), "duration": row.get("duration"),
        }
        items.append(apply_action_contracts({
            **summary,
            "item_ref": f"alarm-event-{index:04d}", "item_type": "alarm_event", "kind": "alarm_event",
            "name": _target_name(row, alarm_id), "source_run_id": run_id, "source_refs": [raw_ref],
            "scope": {"type": "alarm", "alarm_id": alarm_id},
            "source": {"capability": source["capability"]},
            "identity": {"alarm_id": alarm_id, "business_system_id": business_id, "application_id": application_id},
            "wire_identity": {"alarmEventId": alarm_id, "bizSystemId": business_id, "applicationId": application_id},
        }))
    return items


def _alarm_detail(rows, source, run_id, raw_ref):
    items = []
    event_groups = {}
    for index, row in enumerate(rows):
        parent = _parent_group(row.get("parentGroup"))
        alarm_id = row.get("id") or source.get("alarm_id")
        business_id = parent.get("$biz_system_id") or parent.get("bizSystemId") or source.get("business_system_id")
        application_id = parent.get("$application_id") or parent.get("applicationId") or source.get("application_id")
        event_items = row.get("eventItems") or row.get("alarmEventItems") or []
        if event_items:
            event_groups[str(index)] = event_items
        target = row.get("target") if isinstance(row.get("target"), Mapping) else {}
        if not application_id and target.get("key") in ("$$sapp", "$$application") and target.get("value") not in (None, ""):
            application_id = target["value"]
        common = _alarm_times(row, event_items)
        single_trace = event_items[0].get("eventTraceId") if len(event_items) == 1 and isinstance(event_items[0], Mapping) else None
        metrics = _alarm_event_details(event_items)
        if not metrics:
            metrics = [(metric, single_trace) for metric in row.get("metrics", []) if isinstance(metric, Mapping)]
        if not metrics:
            metrics = [(row, single_trace)]
        for metric, trace_id in metrics:
            item_index = len(items) + 1
            event_trace_ids = [trace_id] if trace_id not in (None, "") else []
            wire = {"alarmEventId": alarm_id, "bizSystemId": business_id, "applicationId": application_id}
            if metric.get("metric") not in (None, ""):
                wire["metric"] = metric["metric"]
            if metric.get("unit") or row.get("unit"):
                wire["unit"] = metric.get("unit") or row["unit"]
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
            target_summary = _alarm_target_summary(target)
            alarm_summary = _alarm_detail_summary(row, metric, common)
            item = {
                "item_ref": f"alarm-detail-{item_index:04d}",
                "item_type": "alarm_detail", "kind": "alarm_detail",
                "name": _target_name(row, alarm_id), "source_run_id": run_id, "source_refs": [raw_ref],
                "scope": {"type": "alarm", "alarm_id": alarm_id},
                "source": {"capability": source["capability"]},
                "identity": {
                    "alarm_id": alarm_id, "business_system_id": business_id, "application_id": application_id,
                    "action_id": wire.get("actionId"), "instance_id": wire.get("instanceId"),
                    "event_trace_ids": event_trace_ids,
                },
                "wire_identity": wire,
                **({"target": target_summary} if target_summary else {}),
                "alarm": alarm_summary,
            }
            # Compute legacy actions with the complete identity, persist the group only once.
            if event_items:
                item["event_group"] = str(index)
                item["wire_identity"] = {**wire, "eventItems": event_items}
            apply_action_contracts(item)
            item["has_metric_series"] = "source_alarm_metric_series" in item.get("available_actions", [])
            item["wire_identity"] = wire
            items.append(item)
    return items, {"event_groups": event_groups,
                   "chartable_item_refs": [item["item_ref"] for item in items if item["has_metric_series"]]}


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


def _alarm_target_summary(target):
    if not isinstance(target, Mapping):
        return {}
    semantic_types = {
        "$$transaction": "TRANSACTION",
        "$$application_instance": "INSTANCE",
        "$$sapp": "APPLICATION",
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


def _alarm_times(row, event_items):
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
    severity = _first_present((row, "severity"), (row, "eventLevel"), (row, "level"))
    if severity in (None, "") and event_levels:
        severity = event_levels[0]
    return {
        "trigger_time": min(trigger_times) if trigger_times else row.get("triggerTime"),
        "recovery_time": max(recovery_times) if recovery_times else row.get("recoveryTime"),
        "severity": severity,
    }


def _alarm_detail_summary(row, metric, common):
    values = {
        **common,
        "value_scale": "RATIO_0_TO_1" if metric.get("metric") == "action_error_ratio" else "RAW_UNSPECIFIED",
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
    }
    return {key: value for key, value in values.items() if value not in (None, "")}


def _alarm_event_details(event_items):
    details = []
    for event in event_items:
        if not isinstance(event, Mapping):
            continue
        rows = event.get("alarmEventDetails")
        if isinstance(rows, list):
            details.extend((row, event.get("eventTraceId")) for row in rows if isinstance(row, Mapping))
    return details
