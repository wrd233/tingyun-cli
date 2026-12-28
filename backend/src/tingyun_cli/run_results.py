from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional
from .config import Config
from .http import ExecutionResult
from .storage import RunStore


def _auth_required_but_missing(config: Config, transport) -> bool:
    return transport is None and not config.auth_value


def _blocked_run(
    store: RunStore,
    command: str,
    run_type: str,
    reason_code: str,
    *,
    requested_intent: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    run = store.begin_run(command=command, run_type=run_type)
    preflight = {
        "schema_version": 1,
        "command": command,
        "result": "BLOCKED",
        "reason_code": reason_code,
        "live_request_count": 0,
    }
    if requested_intent:
        preflight["requested_intent"] = requested_intent
    store.write_json(run.path / "preflight.json", preflight)
    coverage = {"schema_version": 1, "overall": "BLOCKED", "artifacts": {}, "reason_code": reason_code}
    manifest = {
        "schema_version": 1,
        "run_id": run.run_id,
        "run_type": run_type,
        "overall": "BLOCKED",
        "reason_code": reason_code,
        "artifacts": [],
        "coverage_ref": "coverage.json",
        "live_request_count": 0,
    }
    if requested_intent:
        manifest["requested_intent"] = requested_intent
    path = store.finalize_run(run, manifest=manifest, coverage=coverage)
    receipt = _receipt(command, "BLOCKED", run.run_id, path / "manifest.json")
    receipt["reason_code"] = reason_code
    return receipt


def _failed_artifact(
    kind: str,
    scope: Optional[Dict[str, Any]],
    time_context: Dict[str, Any],
    result: ExecutionResult,
    *,
    data: Dict[str, Any],
) -> Dict[str, Any]:
    artifact: Dict[str, Any] = {
        "schema_version": 1,
        "kind": kind,
        "status": "FAILED",
        "time_context": time_context,
        "derived_from": _derived_from(result),
        "execution": _execution_metadata(result),
        "error": _execution_error(result),
        "data": data,
    }
    if scope is not None:
        artifact["scope"] = scope
    return artifact


def _execution_metadata(result: ExecutionResult) -> Dict[str, Any]:
    data = {
        "outcome": result.outcome,
        "attempt_count": result.attempt_count,
        "attempt_refs": list(result.attempt_refs),
        "transient_retried": result.transient_retried,
        "auth_recovered": result.auth_recovered,
    }
    if result.reason_code:
        data["reason_code"] = result.reason_code
    if result.final_response_ref:
        data["final_response_ref"] = result.final_response_ref
    if result.final_error_ref:
        data["final_error_ref"] = result.final_error_ref
    return data


def _execution_error(result: ExecutionResult) -> Dict[str, Any]:
    error = {"reason_code": result.reason_code or "EXECUTION_FAILED"}
    response = result.response or {}
    status = response.get("transport_status", response.get("status"))
    if status is not None:
        error["status"] = status
    message = response.get("message") or response.get("msg")
    if message:
        error["message"] = message
    if result.final_error_ref:
        error["raw_error_ref"] = result.final_error_ref
    if result.final_response_ref:
        error["raw_response_ref"] = result.final_response_ref
    return error


def _derived_from(result: ExecutionResult) -> List[str]:
    ref = _final_ref(result)
    return [ref] if ref else []


def _final_ref(result: ExecutionResult) -> str:
    return result.final_response_ref or result.final_error_ref or ""


def _coverage_from_artifacts(artifacts: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    entries = {}
    for filename, artifact in artifacts.items():
        kind = filename.removesuffix(".json")
        step = {
            "capability": _capability_for_kind(kind),
            "status": artifact["status"],
            "evidence_refs": artifact.get("derived_from", []),
        }
        execution = artifact.get("execution")
        if execution:
            step.update({
                "attempt_count": execution.get("attempt_count"),
                "attempt_refs": execution.get("attempt_refs", []),
                "transient_retried": execution.get("transient_retried", False),
                "auth_recovered": execution.get("auth_recovered", False),
            })
            if execution.get("reason_code"):
                step["reason_code"] = execution["reason_code"]
        entries[kind] = {
            "status": artifact["status"],
            "steps": [step],
        }
    overall = _overall_from_statuses([artifact["status"] for artifact in artifacts.values()])
    return {"schema_version": 1, "overall": overall, "artifacts": entries}


def _manifest(
    *,
    run_id,
    run_type,
    command,
    source,
    time_context,
    artifacts,
    coverage,
    live_request_count,
    action=None,
):
    manifest = {
        "schema_version": 1,
        "run_id": run_id,
        "run_type": run_type,
        "command": command,
        "overall": coverage["overall"],
        "source": source,
        "time_context": time_context,
        "artifacts": [
            {"kind": filename.removesuffix(".json"), "path": f"evidence/{filename}", "status": artifact["status"]}
            for filename, artifact in artifacts.items()
        ],
        "coverage_ref": "coverage.json",
        "live_request_count": live_request_count,
    }
    if action:
        manifest["action"] = action
    return manifest


def _overall_from_statuses(statuses: List[str]) -> str:
    if all(status in {"SUCCESS", "EMPTY", "SKIPPED"} for status in statuses):
        return "SUCCESS"
    return "PARTIAL"


def _capability_for_kind(kind: str) -> str:
    return {
        "targets": "list_business_systems",
        "identity": "resolve_source_identity",
        "topology": "read_business_topology",
        "performance": "read_performance_timeseries",
        "candidates": "list_request_overview_candidates",
        "trace": "get_trace_detail",
        "call_tree": "get_trace_call_tree",
        "performance_error_series": "read_error_timeseries",
        "performance_throughput_series": "read_throughput_timeseries",
        "alarm_events": "list_alarm_events",
        "alarm_detail": "read_alarm_event_detail",
        "alarm_metric_series": "read_alarm_metric_series",
        "recent_requests": "list_recent_requests",
        "instance_context": "read_application_overview",
        "external_calls": "list_external_calls",
        "trace_exceptions": "list_trace_exceptions",
        "trace_stack": "get_trace_stack",
    }.get(kind, kind)


def _receipt(command: str, status: str, run_id: str, manifest_path: Path, artifacts=None) -> Dict[str, Any]:
    return {
        "schema_version": 1,
        "command": command,
        "status": status,
        "run_id": run_id,
        "manifest_path": manifest_path.as_posix(),
        "artifact_summary": [
            {
                "name": filename.removesuffix(".json"),
                "status": artifact["status"],
                "item_count": len(artifact["data"].get("items", [])),
                "reason_code": (artifact.get("error") or {}).get("reason_code") or artifact["data"].get("reason_code"),
            }
            for filename, artifact in (artifacts or {}).items()
        ],
    }
