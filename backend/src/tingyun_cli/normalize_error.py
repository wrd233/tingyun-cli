from __future__ import annotations

import re
from typing import Any, Mapping, Optional
from .action_contracts import apply_action_contracts
from .normalize_trace import _trace_sample_from_source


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
    guids = [item["identity"]["trace_guid"] for item in items if item["identity"]["trace_guid"]]
    distinct = len(set(guids))
    return items, {"distinct_trace_guid_count": distinct, "duplicate_count": len(guids) - distinct, "item_count": len(items), "completeness": "BOUNDED" if items else "EMPTY"}


def _error_url_from_message(message: str) -> Optional[str]:
    if not message:
        return None
    match = re.search(r"url:\s*(\S+)", message)
    if match:
        return match.group(1)
    match = re.search(r"https?://\S+", message)
    return match.group(0) if match else None


def _caused_by(stack):
    lines = stack.splitlines() if isinstance(stack, str) else stack
    if isinstance(lines, list):
        for line in reversed(lines):
            if isinstance(line, str):
                match = re.match(r"\s*caused by:?\s+(.+)", line, re.I)
                if match:
                    return match.group(1)[:256]
    return None


def _exceptions(rows, source, run_id, raw_ref):
    items = []
    for index, row in enumerate(rows, 1):
        exception_class = row.get("exceptionClass") or row.get("exception_class") or row.get("class") or row.get("type") or row.get("name")
        observed_time = {"timestamp_epoch_ms": source["query_timestamp"]}
        items.append({"item_ref": f"trace-exception-{index:04d}", "item_type": "trace_exception", "kind": "trace_exception", "source_run_id": run_id, "source_refs": [raw_ref], "scope": {"type": "trace_node", "trace_id": source["trace_id"], "tree_id": source["tree_id"]}, "source": {"capability": source["capability"]}, "identity": {"business_system_id": source["business_system_id"], "trace_id": source["trace_id"], "tree_id": source["tree_id"], "query_timestamp": source["query_timestamp"], "exception_class": exception_class}, "observed_time": observed_time, "trace_sample": _trace_sample_from_source(source, source["trace_id"], observed_time), "message": row.get("message") or row.get("errorMessage") or row.get("msg"), "stack": row.get("stack") or [], "signal_type": classify_exception_signal(row), "caused_by": _caused_by(row.get("stack")), "wire_signal": dict(row), "available_actions": []})
    return items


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
