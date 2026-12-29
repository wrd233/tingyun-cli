from __future__ import annotations

from typing import Any, Dict, Optional
# --- v1.5 Track A ---
from .diag_sources import DIAG_ROUTES, DIAG_PAGED
# --- v1.5 Track B ---
from .config_sources import CONFIG_PAGED, CONFIG_ROUTES
from .runtime_sources import PAGED, ROUTES
from .config import Config
from .http import ExecutionResult, HttpExecutor
from .privacy import scrub
from .preflight import Blocked, _validate_source_inputs
from .run_results import (
    _auth_required_but_missing,
    _blocked_run,
    _coverage_from_artifacts,
    _derived_from,
    _execution_metadata,
    _failed_artifact,
    _final_ref,
    _manifest,
    _receipt,
)
from .source_normalization import normalize_source
from .storage import RunStore
from .upstream_governor import classify_request


def run_source_capability(
    *,
    store: RunStore,
    config: Config,
    capability: str,
    time_context_value: str,
    source_run_id: Optional[str] = None,
    source_item_ref: Optional[str] = None,
    ranking: str = "response",
    page: int = 1,
    event_type: str = "1,4,7",
    chart: Optional[str] = None,
    error_name: Optional[str] = None,
    transport=None,
    clock=None,
    **options,
) -> Dict[str, Any]:
    if chart is None and capability not in ROUTES and capability not in DIAG_ROUTES and capability not in CONFIG_ROUTES:
        chart = "heap"
    requested_intent = {
        "capability": capability,
        "source_run_id": source_run_id,
        "source_item_ref": source_item_ref,
        "time_context": time_context_value,
        "ranking": ranking,
        **({"page": page} if capability in ("alarm_events", "trace_search", "external_traces", *PAGED, *DIAG_PAGED, *CONFIG_PAGED) else {}),
        **scrub(options, config.auth_value, *config.private_values),
        "event_type": event_type,
        "chart": chart,
        "error_name": error_name,
    }
    try:
        source, time_context, request, artifact_name, artifact_kind, metadata, request_budget = _validate_source_inputs(
            store,
            capability,
            source_run_id,
            source_item_ref,
            time_context_value,
            ranking=ranking,
            page=page,
            event_type=event_type,
            chart=chart,
            error_name=error_name,
            clock=clock,
            options=options,
        )
    except Blocked as exc:
        return _blocked_run(store, "source", "SOURCE", str(exc), requested_intent=requested_intent)
    if _auth_required_but_missing(config, transport):
        return _blocked_run(store, "source", "SOURCE", "AUTH_NOT_CONFIGURED", requested_intent=requested_intent)
    governor = config.upstream_governor
    reservation = (
        governor.reserve(config.base_url, (classify_request(request),))
        if governor is not None
        else None
    )
    if not store.acquire_live_lock():
        if governor is not None:
            governor.release(reservation)
        return _blocked_run(store, "source", "SOURCE", "LIVE_EXECUTION_BUSY", requested_intent=requested_intent)
    try:
        run = store.begin_run(command="source", run_type="SOURCE")
        parent = {"run_id": source_run_id, "item_ref": source_item_ref} if source is not None else None
        store.write_json(run.path / "preflight.json", {
            "schema_version": 1,
            "command": "source",
            "capability": capability,
            "source": parent,
            "time_context": time_context,
            "recipe": f"advanced_source:{capability}",
            "safety": {"result": "ALLOW_READ_ONLY", "runtime_surface": "ADVANCED_SOURCE"},
            "expected_logical_request_count": request_budget,
            "requested_intent": requested_intent,
        })
        executor = HttpExecutor(
            store=store,
            run=run,
            config=config,
            transport=transport,
            clock=clock or __import__("time"),
            reservation=reservation,
        )
        result = executor.execute(request)
        artifact = _source_artifact(result, artifact_kind, metadata, time_context, run_id=run.run_id)
        artifacts = {artifact_name: artifact}
        store.write_json(run.path / "evidence" / artifact_name, artifact)
        coverage = _coverage_from_artifacts(artifacts)
        manifest = _manifest(
            run_id=run.run_id,
            run_type="SOURCE",
            command="source",
            source=parent,
            time_context=time_context,
            artifacts=artifacts,
            coverage=coverage,
            live_request_count=executor.sequence,
            action=capability,
        )
        manifest["promotion_status"] = "PORTED_ADVANCED_READ_ONLY"
        path = store.finalize_run(run, manifest=manifest, coverage=coverage)
        return _receipt("source", manifest["overall"], run.run_id, path / "manifest.json", artifacts)
    finally:
        if governor is not None:
            governor.release(reservation)
        store.release_live_lock()


def _source_artifact(
    result: ExecutionResult,
    kind: str,
    source_metadata: Dict[str, Any],
    time_context: Dict[str, Any],
    *,
    run_id: str,
) -> Dict[str, Any]:
    if result.outcome == "FAILED":
        artifact = _failed_artifact(kind, None, time_context, result, data={"items": []})
        artifact["source"] = source_metadata
        return artifact
    raw_ref = _final_ref(result)
    items, extra = normalize_source(kind, result.response or {}, source_metadata, run_id=run_id, raw_ref=raw_ref)
    protocol_mismatch = extra.pop("protocol_mismatch", None)
    data = {"items": items, "raw_shape": _source_shape(result.response or {})}
    data.update(extra)
    artifact = {
        "schema_version": 1,
        "kind": kind,
        "status": "FAILED" if protocol_mismatch else "SUCCESS" if items else "EMPTY",
        "time_context": time_context,
        "requested_time_context": time_context,
        "source": source_metadata,
        "derived_from": _derived_from(result),
        "execution": _execution_metadata(result),
        "data": data,
    }
    if kind == "alarm_detail":
        artifact["chartable_item_refs"] = extra["chartable_item_refs"]
    if protocol_mismatch:
        artifact["error"] = protocol_mismatch
    return artifact


def _source_shape(response: Dict[str, Any]) -> Dict[str, Any]:
    data = response.get("data", response.get("result"))
    if isinstance(data, dict):
        return {"data_type": "object", "keys": sorted(str(key) for key in data)}
    if isinstance(data, list):
        return {"data_type": "list", "length": len(data)}
    return {"data_type": type(data).__name__}
