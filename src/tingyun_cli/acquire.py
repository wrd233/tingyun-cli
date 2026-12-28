from __future__ import annotations

from typing import Any, Dict
from .config import Config
from .core_artifacts import _call_tree_artifact, _collect_artifacts, _targets_artifact, _trace_artifact
from .core_requests import (
    _business_tree_request,
    _call_tree_request,
    _candidate_request,
    _performance_request,
    _topology_request,
    _trace_detail_request,
)
from .http import HttpExecutor
from .preflight import (
    Blocked,
    _local_blocked_plan,
    _read_manifest,
    _validate_collect_inputs,
    _validate_investigate_inputs,
)
from .run_results import (
    _auth_required_but_missing,
    _blocked_run,
    _coverage_from_artifacts,
    _manifest,
    _receipt,
)
from .storage import RunStore
from .time_context import resolve_time_context
from .transitions import transition_spec
from .upstream_governor import classify_request


def plan_collect(store: RunStore, source_run_id: str, source_item_ref: str, time_context_value: str) -> Dict[str, Any]:
    try:
        source, time_context = _validate_collect_inputs(store, source_run_id, source_item_ref, time_context_value)
    except Blocked as exc:
        return _local_blocked_plan("collect", str(exc))
    if source["kind"] != "business_system_candidate":
        return _local_blocked_plan("collect", "INVALID_SOURCE_KIND")
    return {
        "schema_version": 1,
        "command": "collect",
        "status": "READY",
        "source": {"run_id": source_run_id, "item_ref": source_item_ref, "kind": source["kind"]},
        "time_context": time_context,
        "planned_steps": ["identity", "topology", "performance", "candidates"],
        "expected_logical_request_count": transition_spec(
            "business_system_candidate", "collect"
        ).logical_request_budget,
    }


def run_collect(
    *,
    store: RunStore,
    config: Config,
    source_run_id: str,
    source_item_ref: str,
    time_context_value: str,
    transport=None,
    clock=None,
) -> Dict[str, Any]:
    requested_intent = {
        "source_run_id": source_run_id,
        "source_item_ref": source_item_ref,
        "time_context": time_context_value,
    }
    try:
        source, time_context = _validate_collect_inputs(store, source_run_id, source_item_ref, time_context_value, clock=clock)
    except Blocked as exc:
        return _blocked_run(store, "collect", "COLLECT", str(exc), requested_intent=requested_intent)
    if source["kind"] != "business_system_candidate":
        return _blocked_run(store, "collect", "COLLECT", "INVALID_SOURCE_KIND", requested_intent=requested_intent)
    biz_system_id = source.get("wire_identity", {}).get("bizSystemId")
    if not biz_system_id:
        return _blocked_run(store, "collect", "COLLECT", "MISSING_WIRE_IDENTITY", requested_intent=requested_intent)
    if _auth_required_but_missing(config, transport):
        return _blocked_run(store, "collect", "COLLECT", "AUTH_NOT_CONFIGURED", requested_intent=requested_intent)
    topology_req = _topology_request(biz_system_id, time_context)
    performance_req = _performance_request(biz_system_id, time_context)
    candidate_req = _candidate_request(biz_system_id, time_context)
    governor = config.upstream_governor
    reservation = (
        governor.reserve(
            config.base_url,
            (classify_request(topology_req), classify_request(performance_req), classify_request(candidate_req)),
        )
        if governor is not None
        else None
    )
    if not store.acquire_live_lock():
        if governor is not None:
            governor.release(reservation)
        return _blocked_run(store, "collect", "COLLECT", "LIVE_EXECUTION_BUSY", requested_intent=requested_intent)
    try:
        run = store.begin_run(command="collect", run_type="COLLECT")
        preflight = {
            "schema_version": 1,
            "command": "collect",
            "source": {"run_id": source_run_id, "item_ref": source_item_ref},
            "resolved_item_kind": source["kind"],
            "target": {"display_name": source.get("display_name"), "wire_identity": source.get("wire_identity")},
            "time_context": time_context,
            "recipe": "core_collect",
            "safety": {"result": "ALLOW_READ_ONLY"},
            "expected_logical_request_count": transition_spec(
                "business_system_candidate", "collect"
            ).logical_request_budget,
            "requested_intent": requested_intent,
        }
        store.write_json(run.path / "preflight.json", preflight)
        executor = HttpExecutor(
            store=store,
            run=run,
            config=config,
            transport=transport,
            clock=clock or __import__("time"),
            reservation=reservation,
        )
        scope = {"bizSystemId": biz_system_id}
        topology_result = executor.execute(topology_req)
        performance_result = executor.execute(performance_req)
        candidates_result = executor.execute(candidate_req)

        artifacts = _collect_artifacts(source, source_run_id, run.run_id, scope, time_context, topology_result, performance_result, candidates_result)
        for filename, artifact in artifacts.items():
            store.write_json(run.path / "evidence" / filename, artifact)
        coverage = _coverage_from_artifacts(artifacts)
        manifest = _manifest(
            run_id=run.run_id,
            run_type="COLLECT",
            command="collect",
            source={"run_id": source_run_id, "item_ref": source_item_ref},
            time_context=time_context,
            artifacts=artifacts,
            coverage=coverage,
            live_request_count=executor.sequence,
        )
        path = store.finalize_run(run, manifest=manifest, coverage=coverage)
        return _receipt("collect", manifest["overall"], run.run_id, path / "manifest.json", artifacts)
    finally:
        if governor is not None:
            governor.release(reservation)
        store.release_live_lock()


def run_discover(
    *,
    store: RunStore,
    config: Config,
    query: str,
    transport=None,
    clock=None,
) -> Dict[str, Any]:
    if _auth_required_but_missing(config, transport):
        return _blocked_run(store, "discover", "DISCOVERY", "AUTH_NOT_CONFIGURED", requested_intent={"query": query})
    time_context = resolve_time_context("last_60m", clock or __import__("time"))
    request = _business_tree_request(time_context)
    governor = config.upstream_governor
    reservation = (
        governor.reserve(config.base_url, (classify_request(request),))
        if governor is not None
        else None
    )
    if not store.acquire_live_lock():
        if governor is not None:
            governor.release(reservation)
        return _blocked_run(store, "discover", "DISCOVERY", "LIVE_EXECUTION_BUSY", requested_intent={"query": query})
    try:
        run = store.begin_run(command="discover", run_type="DISCOVERY")
        store.write_json(run.path / "preflight.json", {
            "schema_version": 1,
            "command": "discover",
            "query": query,
            "time_context": time_context,
            "safety": {"result": "ALLOW_READ_ONLY"},
            "expected_logical_request_count": 1,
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
        artifact = _targets_artifact(result, query, time_context)
        artifacts = {"targets.json": artifact}
        store.write_json(run.path / "evidence" / "targets.json", artifact)
        coverage = _coverage_from_artifacts(artifacts)
        manifest = _manifest(
            run_id=run.run_id,
            run_type="DISCOVERY",
            command="discover",
            source=None,
            time_context=time_context,
            artifacts=artifacts,
            coverage=coverage,
            live_request_count=executor.sequence,
        )
        path = store.finalize_run(run, manifest=manifest, coverage=coverage)
        return _receipt("discover", manifest["overall"], run.run_id, path / "manifest.json", artifacts)
    finally:
        if governor is not None:
            governor.release(reservation)
        store.release_live_lock()


def run_investigate(
    *,
    store: RunStore,
    config: Config,
    source_run_id: str,
    source_item_ref: str,
    action: str,
    transport=None,
    clock=None,
) -> Dict[str, Any]:
    requested_intent = {
        "source_run_id": source_run_id,
        "source_item_ref": source_item_ref,
        "action": action,
    }
    try:
        source = _validate_investigate_inputs(store, source_run_id, source_item_ref, action)
    except Blocked as exc:
        return _blocked_run(store, "investigate", "INVESTIGATION", str(exc), requested_intent=requested_intent)
    if _auth_required_but_missing(config, transport):
        return _blocked_run(store, "investigate", "INVESTIGATION", "AUTH_NOT_CONFIGURED", requested_intent=requested_intent)
    source_manifest = _read_manifest(store, source_run_id)
    time_context = source_manifest.get("time_context") or resolve_time_context("last_30m", clock or __import__("time"))
    request = (
        _trace_detail_request(source, time_context)
        if action == "investigate_trace"
        else _call_tree_request(source, time_context)
    )
    governor = config.upstream_governor
    reservation = (
        governor.reserve(config.base_url, (classify_request(request),))
        if governor is not None
        else None
    )
    if not store.acquire_live_lock():
        if governor is not None:
            governor.release(reservation)
        return _blocked_run(store, "investigate", "INVESTIGATION", "LIVE_EXECUTION_BUSY", requested_intent=requested_intent)
    try:
        run = store.begin_run(command="investigate", run_type="INVESTIGATION")
        store.write_json(run.path / "preflight.json", {
            "schema_version": 1,
            "command": "investigate",
            "source": {"run_id": source_run_id, "item_ref": source_item_ref},
            "action": action,
            "time_context": time_context,
            "safety": {"result": "ALLOW_READ_ONLY"},
            "expected_logical_request_count": transition_spec(
                str(source.get("kind") or source.get("item_type") or ""), action
            ).logical_request_budget,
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
        if action == "investigate_trace":
            result = executor.execute(request)
            artifact_name = "trace.json"
            artifact = _trace_artifact(result, source, source_run_id, run.run_id, time_context)
        else:
            result = executor.execute(request)
            artifact_name = "call_tree.json"
            artifact = _call_tree_artifact(result, source, source_run_id, run.run_id, time_context)
        artifacts = {artifact_name: artifact}
        store.write_json(run.path / "evidence" / artifact_name, artifact)
        coverage = _coverage_from_artifacts(artifacts)
        manifest = _manifest(
            run_id=run.run_id,
            run_type="INVESTIGATION",
            command="investigate",
            source={"run_id": source_run_id, "item_ref": source_item_ref},
            time_context=time_context,
            artifacts=artifacts,
            coverage=coverage,
            live_request_count=executor.sequence,
            action=action,
        )
        path = store.finalize_run(run, manifest=manifest, coverage=coverage)
        return _receipt("investigate", manifest["overall"], run.run_id, path / "manifest.json", artifacts)
    finally:
        if governor is not None:
            governor.release(reservation)
        store.release_live_lock()
