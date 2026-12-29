from __future__ import annotations

import re
from typing import Mapping
from .action_contracts import apply_action_contracts
from .trace_url import build_trace_detail_url


def _trace_sql(response, source, run_id, raw_ref):
    data = response.get("data")
    if not isinstance(data, Mapping) or not data.get("sql"):
        return []
    cut = re.search(r"\.\.\[(\d{1,12}) more chars\]", str(data["sql"]))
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
        **({"truncated": True, "truncated_more_chars": int(cut[1])} if cut else {}),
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
