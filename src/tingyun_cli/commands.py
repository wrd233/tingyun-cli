from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Set, Tuple

from .candidates import (
    candidate_semantic_kind,
    is_inspect_call_tree_eligible,
    is_investigate_trace_eligible,
    normalize_candidates,
    resolve_verified_trace_action_type,
)
from .config import Config
from .http import ExecutionResult, HttpExecutor
from .source_capabilities import (
    action_chart_request,
    agent_version_request,
    alarm_config_catalog_request,
    alarm_rules_request,
    alarm_summary_request,
    alarm_event_detail_request,
    alarm_events_request,
    alarm_metric_series_request,
    apdex_series_request,
    application_info_request,
    application_instances_request,
    apm_profiles_request,
    error_smart_request,
    error_traces_request,
    external_traces_request,
    external_uri_request,
    health_level_statistics_request,
    health_windows_request,
    instance_agent_check_request,
    instance_cpu_chart_request,
    jvm_chart_request,
    performance_timeseries_requests,
    recent_request_ranking_request,
    request_info_request,
    trace_logs_request,
    trace_locate_request,
    trace_snapshot_request,
    trace_sql_request,
    trace_exceptions_request,
    trace_stack_request,
)
from .action_contracts import apply_action_contracts
from .item_catalog import ItemCatalogError, resolve_item
from .source_normalization import normalize_source
from .storage import RunStore
from .time_context import resolve_time_context
from .transitions import (
    evaluate_item_transitions,
    source_command_for_runtime_capability,
    transition_spec,
)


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
    if not store.acquire_live_lock():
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
        executor = HttpExecutor(store=store, run=run, config=config, transport=transport, clock=clock or __import__("time"))
        scope = {"bizSystemId": biz_system_id}
        topology_result = executor.execute(_topology_request(biz_system_id, time_context))
        performance_result = executor.execute(_performance_request(biz_system_id, time_context))
        candidates_result = executor.execute(_candidate_request(biz_system_id, time_context))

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
        return _receipt("collect", manifest["overall"], run.run_id, path / "manifest.json")
    finally:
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
    if not store.acquire_live_lock():
        return _blocked_run(store, "discover", "DISCOVERY", "LIVE_EXECUTION_BUSY", requested_intent={"query": query})
    try:
        time_context = resolve_time_context("last_60m", clock or __import__("time"))
        run = store.begin_run(command="discover", run_type="DISCOVERY")
        store.write_json(run.path / "preflight.json", {
            "schema_version": 1,
            "command": "discover",
            "query": query,
            "time_context": time_context,
            "safety": {"result": "ALLOW_READ_ONLY"},
            "expected_logical_request_count": 1,
        })
        executor = HttpExecutor(store=store, run=run, config=config, transport=transport, clock=clock or __import__("time"))
        result = executor.execute(_business_tree_request(time_context))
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
        return _receipt("discover", manifest["overall"], run.run_id, path / "manifest.json")
    finally:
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
    if not store.acquire_live_lock():
        return _blocked_run(store, "investigate", "INVESTIGATION", "LIVE_EXECUTION_BUSY", requested_intent=requested_intent)
    try:
        source_manifest = _read_manifest(store, source_run_id)
        time_context = source_manifest.get("time_context") or resolve_time_context("last_30m", clock or __import__("time"))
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
        executor = HttpExecutor(store=store, run=run, config=config, transport=transport, clock=clock or __import__("time"))
        if action == "investigate_trace":
            result = executor.execute(_trace_detail_request(source, time_context))
            artifact_name = "trace.json"
            artifact = _trace_artifact(result, source, source_run_id, run.run_id, time_context)
        else:
            result = executor.execute(_call_tree_request(source, time_context))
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
        return _receipt("investigate", manifest["overall"], run.run_id, path / "manifest.json")
    finally:
        store.release_live_lock()


def run_source_capability(
    *,
    store: RunStore,
    config: Config,
    capability: str,
    time_context_value: str,
    source_run_id: Optional[str] = None,
    source_item_ref: Optional[str] = None,
    ranking: str = "response",
    event_type: str = "1,4,7",
    chart: str = "heap",
    error_name: Optional[str] = None,
    transport=None,
    clock=None,
) -> Dict[str, Any]:
    requested_intent = {
        "capability": capability,
        "source_run_id": source_run_id,
        "source_item_ref": source_item_ref,
        "time_context": time_context_value,
        "ranking": ranking,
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
            event_type=event_type,
            chart=chart,
            error_name=error_name,
            clock=clock,
        )
    except Blocked as exc:
        return _blocked_run(store, "source", "SOURCE", str(exc), requested_intent=requested_intent)
    if _auth_required_but_missing(config, transport):
        return _blocked_run(store, "source", "SOURCE", "AUTH_NOT_CONFIGURED", requested_intent=requested_intent)
    if not store.acquire_live_lock():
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
        executor = HttpExecutor(store=store, run=run, config=config, transport=transport, clock=clock or __import__("time"))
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
        return _receipt("source", manifest["overall"], run.run_id, path / "manifest.json")
    finally:
        store.release_live_lock()


def export_sanitized_run(store: RunStore, run_id: str, output_dir: Path) -> Dict[str, Any]:
    source = store.run_path(run_id)
    if not source.exists():
        raise FileNotFoundError(run_id)
    if output_dir.exists():
        shutil.rmtree(output_dir)
    output_dir.mkdir(parents=True)
    export_files = _exportable_json_files(source)
    pseudonyms = _PseudonymState()
    loaded = []
    for path, rel in export_files:
        data = json.loads(path.read_text(encoding="utf-8"))
        _collect_identity_values(data, pseudonyms)
        loaded.append((rel, data))
    for rel, data in loaded:
        sanitized = _sanitize(data, root=store.root, pseudonyms=pseudonyms)
        target = output_dir / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(sanitized, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    return {"schema_version": 1, "command": "sanitized_export", "status": "SUCCESS", "output_path": str(output_dir)}


class Blocked(Exception):
    pass


def _local_blocked_plan(command: str, reason_code: str) -> Dict[str, Any]:
    return {
        "schema_version": 1,
        "command": command,
        "status": "BLOCKED",
        "reason_code": reason_code,
        "live_request_count": 0,
    }


def _validate_collect_inputs(
    store: RunStore,
    source_run_id: str,
    source_item_ref: str,
    time_context_value: str,
    *,
    clock=None,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    try:
        source = _resolve_source(store, source_run_id, source_item_ref)
    except ItemCatalogError as exc:
        raise Blocked(exc.reason_code) from exc
    except (FileNotFoundError, KeyError) as exc:
        raise Blocked("INVALID_SOURCE_REF") from exc
    try:
        time_context = resolve_time_context(time_context_value, clock or __import__("time"))
    except ValueError as exc:
        raise Blocked("UNSUPPORTED_TIME_SHAPE") from exc
    return source, time_context


def _validate_investigate_inputs(store: RunStore, source_run_id: str, source_item_ref: str, action: str) -> Dict[str, Any]:
    try:
        source = _resolve_source(store, source_run_id, source_item_ref)
    except ItemCatalogError as exc:
        raise Blocked(exc.reason_code) from exc
    except (FileNotFoundError, KeyError) as exc:
        raise Blocked("INVALID_SOURCE_REF") from exc
    projection = evaluate_item_transitions(source, f"{source_run_id}/{source_item_ref}")
    available = {row["transition_id"] for row in projection["transitions"]}
    if action not in available:
        blocker = next(
            (
                row
                for row in projection["blocked_transitions"]
                if row.get("transition_id") == action
            ),
            None,
        )
        raise Blocked(str(blocker.get("reason_code")) if blocker else "INVALID_ACTION")
    if action not in {"investigate_trace", "inspect_call_tree"}:
        raise Blocked("ACTION_NOT_STABLE")
    if not _action_identity_complete(source, action):
        raise Blocked("ACTION_IDENTITY_INCOMPLETE")
    return source


def _validate_source_inputs(
    store: RunStore,
    capability: str,
    source_run_id: Optional[str],
    source_item_ref: Optional[str],
    time_context_value: str,
    *,
    ranking: str,
    event_type: str = "1,4,7",
    chart: str = "heap",
    error_name: Optional[str] = None,
    clock=None,
) -> Tuple[Optional[Dict[str, Any]], Dict[str, Any], Dict[str, Any], str, str, Dict[str, Any], int]:
    if capability not in {
        "performance_error_series",
        "performance_throughput_series",
        "alarm_events",
        "alarm_detail",
        "alarm_metric_series",
        "recent_requests",
        "application_instances",
        "external_calls",
        "trace_exceptions",
        "trace_stack",
        "jvm_chart",
        "application_info",
        "agent_version",
        "instance_cpu_chart",
        "health_windows",
        "trace_sql",
        "trace_snapshot",
        "alarm_rules",
        "alarm_config_catalog",
        "request_info",
        "action_chart",
        "apdex_series",
        "external_traces",
        "error_smart_actions",
        "error_smart_exceptions",
        "apm_profiles",
        "instance_agent_check",
        "health_level_statistics",
        "alarm_summary",
        "trace_logs",
        "error_traces",
        "trace_locate",
    }:
        raise Blocked("CAPABILITY_NOT_EXPOSED")
    try:
        time_context = resolve_time_context(time_context_value, clock or __import__("time"))
    except ValueError as exc:
        raise Blocked("UNSUPPORTED_TIME_SHAPE") from exc
    source = None
    request_budget = 1
    if capability not in {"alarm_events", "alarm_rules", "alarm_config_catalog", "apm_profiles", "alarm_summary"}:
        if not source_run_id or not source_item_ref:
            raise Blocked("SOURCE_IDENTITY_INCOMPLETE")
        try:
            source = _resolve_source(store, source_run_id, source_item_ref)
        except ItemCatalogError as exc:
            raise Blocked(exc.reason_code) from exc
        except (FileNotFoundError, KeyError) as exc:
            raise Blocked("INVALID_SOURCE_REF") from exc
        projection = evaluate_item_transitions(
            source, f"{source_run_id}/{source_item_ref}"
        )
        try:
            public_capability = source_command_for_runtime_capability(capability)
        except KeyError as exc:
            raise Blocked("CAPABILITY_NOT_EXPOSED") from exc
        available = next(
            (
                row
                for row in projection["transitions"]
                if row.get("invocation", {}).get("capability") == public_capability
            ),
            None,
        )
        if available is None:
            blocker = next(
                (
                    row
                    for row in projection["blocked_transitions"]
                    if row.get("invocation", {}).get("capability") == public_capability
                ),
                None,
            )
            raise Blocked(
                str(blocker.get("reason_code"))
                if blocker
                else "SOURCE_TRANSITION_NOT_AVAILABLE"
            )
        request_budget = int(available["logical_request_budget"])
    try:
        request, artifact_name, artifact_kind, metadata = _source_request_for_capability(
            capability,
            source,
            time_context,
            ranking=ranking,
            event_type=event_type,
            chart=chart,
            error_name=error_name,
        )
    except ValueError as exc:
        code = str(exc)
        raise Blocked(code if code.isupper() else "SOURCE_IDENTITY_INCOMPLETE") from exc
    if source is not None:
        metadata["continuation_from"] = {"run_id": source_run_id, "item_ref": source_item_ref}
    return source, time_context, request, artifact_name, artifact_kind, metadata, request_budget


def _source_request_for_capability(
    capability: str,
    source: Optional[Dict[str, Any]],
    time_context: Dict[str, Any],
    *,
    ranking: str,
    event_type: str = "1,4,7",
    chart: str = "heap",
    error_name: Optional[str] = None,
) -> Tuple[Dict[str, Any], str, str, Dict[str, Any]]:
    identity = (source or {}).get("wire_identity", {})
    parent = {"source_run_id": (source or {}).get("source_run_id"), "source_item_ref": (source or {}).get("item_ref")}
    if isinstance((source or {}).get("trace_sample"), Mapping):
        parent["trace_sample"] = dict(source["trace_sample"])
    if capability == "alarm_events":
        return alarm_events_request(time_context, event_type=event_type), "alarm_events.json", "alarm_events", {"capability": "list_alarm_events", "page_size": 10, "event_type": event_type}
    if capability in {"performance_error_series", "performance_throughput_series"}:
        biz_id = identity.get("bizSystemId")
        if not biz_id:
            raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
        requests = performance_timeseries_requests(str(biz_id), time_context)
        is_error = capability == "performance_error_series"
        return requests[1 if is_error else 2], f"{capability}.json", capability, {"capability": capability, "business_system_id": str(biz_id), "metric": "error_rate" if is_error else "throughput", "unit": "percent" if is_error else "per_second", "aggregation": "series", "semantic_status": "VERIFIED", **parent}
    if capability == "alarm_detail":
        alarm_id = identity.get("alarmEventId")
        if not alarm_id:
            raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
        return alarm_event_detail_request(str(alarm_id), time_context), "alarm_detail.json", "alarm_detail", {"capability": "read_alarm_event_detail", "alarm_id": str(alarm_id), "business_system_id": identity.get("bizSystemId"), "application_id": identity.get("applicationId"), **parent}
    if capability == "alarm_metric_series":
        required = ("alarmEventId", "metric", "codeIndex", "policyId", "policyCheckMode", "product", "targetType", "eventItems")
        if any(identity.get(field) in (None, "", []) for field in required):
            raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
        return alarm_metric_series_request(identity, time_context), "alarm_metric_series.json", "alarm_metric_series", {"capability": "read_alarm_metric_series", "alarm_id": str(identity["alarmEventId"]), "metric": identity["metric"], "unit": "UNKNOWN", "semantic_status": "UNKNOWN", **parent}
    if capability == "recent_requests":
        biz_id = identity.get("bizSystemId")
        if not biz_id:
            raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
        return recent_request_ranking_request(str(biz_id), time_context, ranking=ranking), "recent_requests.json", "recent_requests", {"capability": "list_recent_requests", "ranking": ranking, "business_system_id": str(biz_id), **parent}
    if capability in {"application_instances", "external_calls"}:
        biz_id, app_id = identity.get("bizSystemId"), identity.get("applicationId")
        if not biz_id or not app_id:
            raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
        metadata = {"capability": "read_application_overview" if capability == "application_instances" else "list_external_calls", "business_system_id": str(biz_id), "application_id": str(app_id), **parent}
        if capability == "application_instances":
            return application_instances_request(str(biz_id), str(app_id), time_context), "instance_context.json", "instance_context", metadata
        return external_uri_request(str(biz_id), str(app_id), time_context), "external_calls.json", "external_calls", metadata
    if capability in {"trace_exceptions", "trace_stack"}:
        if (source or {}).get("kind") != "trace_tree_node":
            raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
        required = ("bizSystemId", "treeId", "traceId", "queryTimestamp")
        if any(identity.get(field) in (None, "") for field in required):
            raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
        metadata = {"capability": "list_trace_exceptions" if capability == "trace_exceptions" else "get_trace_stack", "business_system_id": str(identity["bizSystemId"]), "tree_id": str(identity["treeId"]), "trace_id": str(identity["traceId"]), "query_timestamp": identity["queryTimestamp"], **parent}
        if capability == "trace_exceptions":
            return trace_exceptions_request(identity, time_context), "trace_exceptions.json", "trace_exceptions", metadata
        return trace_stack_request(identity, time_context), "trace_stack.json", "trace_stack", metadata
    if capability == "jvm_chart":
        if not _is_verified_instance_source(source):
            raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
        required = ("bizSystemId", "applicationId", "instanceId")
        if any(identity.get(field) in (None, "") for field in required):
            raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
        return jvm_chart_request(chart, identity, time_context), "jvm_chart.json", "jvm_chart", {"capability": "read_jvm_chart", "chart": chart, "business_system_id": str(identity["bizSystemId"]), "application_id": str(identity["applicationId"]), "instance_id": str(identity["instanceId"]), **parent}
    if capability == "application_info":
        application_id = identity.get("applicationId")
        if application_id in (None, ""):
            raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
        return application_info_request(str(application_id)), "application_info.json", "application_info", {"capability": "read_application_info", "application_id": str(application_id), "business_system_id": identity.get("bizSystemId"), **parent}
    if capability == "health_windows":
        biz_id, app_id = identity.get("bizSystemId"), identity.get("applicationId")
        if not biz_id or not app_id:
            raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
        return health_windows_request(str(biz_id), str(app_id), time_context), "health_windows.json", "health_windows", {"capability": "read_health_windows", "business_system_id": str(biz_id), "application_id": str(app_id), **parent}
    if capability == "agent_version":
        if not _is_verified_instance_source(source) or identity.get("instanceId") in (None, ""):
            raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
        return agent_version_request(str(identity["instanceId"])), "agent_version.json", "agent_version", {"capability": "read_agent_version", "business_system_id": identity.get("bizSystemId"), "application_id": identity.get("applicationId"), "instance_id": str(identity["instanceId"]), **parent}
    if capability == "instance_cpu_chart":
        if not _is_verified_instance_source(source):
            raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
        required = ("bizSystemId", "applicationId", "instanceId")
        if any(identity.get(field) in (None, "") for field in required):
            raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
        return instance_cpu_chart_request(identity, time_context), "instance_cpu_chart.json", "instance_cpu_chart", {"capability": "read_instance_cpu_chart", "business_system_id": str(identity["bizSystemId"]), "application_id": str(identity["applicationId"]), "instance_id": str(identity["instanceId"]), **parent}
    if capability == "trace_sql":
        if (source or {}).get("kind") != "trace_tree_node":
            raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
        required = ("bizSystemId", "treeId", "traceId", "queryTimestamp")
        if any(identity.get(field) in (None, "") for field in required):
            raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
        return trace_sql_request(identity, time_context), "trace_sql.json", "trace_sql", {"capability": "read_trace_sql", "business_system_id": str(identity["bizSystemId"]), "trace_id": str(identity["traceId"]), "tree_id": str(identity["treeId"]), "query_timestamp": identity["queryTimestamp"], **parent}
    if capability == "trace_snapshot":
        if (source or {}).get("kind") not in {"trace", "trace_locate"}:
            raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
        required = ("bizSystemId", "traceId")
        if any(identity.get(field) in (None, "") for field in required):
            raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
        return trace_snapshot_request(identity, time_context), "trace_snapshot.json", "trace_snapshot", {"capability": "read_trace_snapshot", "business_system_id": str(identity["bizSystemId"]), "trace_id": str(identity["traceId"]), **parent}
    if capability in {"alarm_rules", "alarm_config_catalog", "apm_profiles"}:
        if capability == "alarm_rules":
            return alarm_rules_request(), "alarm_rules.json", "alarm_rules", {"capability": "read_alarm_rules"}
        if capability == "alarm_config_catalog":
            return alarm_config_catalog_request(), "alarm_config_catalog.json", "alarm_config_catalog", {"capability": "read_alarm_config_catalog"}
        return apm_profiles_request(), "apm_profiles.json", "apm_profiles", {"capability": "read_apm_profiles"}
    if capability == "request_info":
        required = ("applicationId", "actionId")
        if any(identity.get(field) in (None, "") for field in required):
            raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
        return request_info_request(identity, time_context), "request_info.json", "request_info", {"capability": "read_request_info", "business_system_id": identity.get("bizSystemId"), "application_id": str(identity["applicationId"]), "action_id": str(identity["actionId"]), **parent}
    if capability == "action_chart":
        required = ("applicationId", "actionId")
        if any(identity.get(field) in (None, "") for field in required):
            raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
        return action_chart_request(chart, identity, time_context), "action_chart.json", "action_chart", {"capability": "read_action_chart", "chart": chart, "business_system_id": identity.get("bizSystemId"), "application_id": str(identity["applicationId"]), "action_id": str(identity["actionId"]), **parent}
    if capability == "apdex_series":
        biz_id = identity.get("bizSystemId")
        if not biz_id:
            raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
        return apdex_series_request(str(biz_id), time_context), "apdex_series.json", "apdex_series", {"capability": "read_apdex_series", "business_system_id": str(biz_id), **parent}
    if capability == "external_traces":
        if (source or {}).get("kind") != "external_dependency":
            raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
        required = ("bizSystemId", "applicationId", "componentName")
        if any(identity.get(field) in (None, "") for field in required):
            raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
        return external_traces_request(identity, time_context), "external_traces.json", "external_traces", {"capability": "read_external_traces", "business_system_id": str(identity["bizSystemId"]), "application_id": str(identity["applicationId"]), "component_name": str(identity["componentName"]), **parent}
    if capability in {"error_smart_actions", "error_smart_exceptions"}:
        biz_id = identity.get("bizSystemId")
        if not biz_id:
            raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
        kind = "actions" if capability == "error_smart_actions" else "exceptions"
        request = error_smart_request(kind, str(biz_id), str(identity.get("bizSystemName") or ""), identity.get("applicationId"), time_context)
        return request, f"{capability}.json", capability, {"capability": "read_error_smart_actions" if capability == "error_smart_actions" else "read_error_smart_exceptions", "business_system_id": str(biz_id), **parent}
    if capability == "instance_agent_check":
        application_id = identity.get("applicationId")
        if application_id in (None, ""):
            raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
        return instance_agent_check_request(str(application_id)), "instance_agent_check.json", "instance_agent_check", {"capability": "read_instance_agent_check", "application_id": str(application_id), "business_system_id": identity.get("bizSystemId"), **parent}
    if capability == "health_level_statistics":
        biz_id = identity.get("bizSystemId")
        if not biz_id:
            raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
        return health_level_statistics_request(str(biz_id), time_context), "health_level_statistics.json", "health_level_statistics", {"capability": "read_health_level_statistics", "business_system_id": str(biz_id), **parent}
    if capability == "alarm_summary":
        return alarm_summary_request(chart, time_context), "alarm_summary.json", "alarm_summary", {"capability": "read_alarm_summary", "chart": chart}
    if capability == "trace_logs":
        if (source or {}).get("kind") not in {"trace", "trace_locate"} or identity.get("traceId") in (None, ""):
            raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
        return trace_logs_request(identity, time_context), "trace_logs.json", "trace_logs", {"capability": "read_trace_logs", "business_system_id": identity.get("bizSystemId"), "trace_id": str(identity["traceId"]), **parent}
    if capability == "error_traces":
        biz_id, app_id = identity.get("bizSystemId"), identity.get("applicationId")
        if not biz_id or not app_id:
            raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
        if not error_name:
            raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
        return error_traces_request(str(biz_id), str(app_id), error_name, time_context), "error_traces.json", "error_traces", {"capability": "read_error_traces", "business_system_id": str(biz_id), "application_id": str(app_id), "error_name": error_name, **parent}
    if capability == "trace_locate":
        if (source or {}).get("kind") != "error_trace":
            raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
        required = ("traceGuid", "timestampTrace")
        if any(identity.get(field) in (None, "") for field in required):
            raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
        metadata = {
            "capability": "read_trace_locate",
            "business_system_id": identity.get("bizSystemId"),
            "application_id": identity.get("applicationId"),
            "trace_guid": str(identity["traceGuid"]),
            "query_timestamp": identity["timestampTrace"],
            "time_period": time_context["endpoint"]["timePeriod"],
            "end_time": time_context["endpoint"]["endTime"],
            **parent,
        }
        return trace_locate_request(identity, time_context), "trace_locate.json", "trace_locate", metadata
    raise ValueError("CAPABILITY_NOT_EXPOSED")


def _is_verified_instance_source(source: Optional[Mapping[str, Any]]) -> bool:
    if not isinstance(source, Mapping):
        return False
    if source.get("kind") == "instance":
        return True
    identity = source.get("wire_identity")
    return (
        source.get("kind") == "alarm_detail"
        and isinstance(identity, Mapping)
        and identity.get("targetType") == "$$application_instance"
    )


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
    if protocol_mismatch:
        artifact["error"] = protocol_mismatch
    return artifact


def _source_shape(response: Dict[str, Any]) -> Dict[str, Any]:
    data = response.get("data")
    if isinstance(data, dict):
        return {"data_type": "object", "keys": sorted(str(key) for key in data)}
    if isinstance(data, list):
        return {"data_type": "list", "length": len(data)}
    return {"data_type": type(data).__name__}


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


def _resolve_source(store: RunStore, run_id: str, item_ref: str) -> Dict[str, Any]:
    try:
        return resolve_item(store.root, f"{run_id}/{item_ref}").item
    except ItemCatalogError as exc:
        invalid_but_non_path_legacy_pair = (
            exc.reason_code == "INVALID_TYPED_REF"
            and "/" not in run_id
            and "\\" not in run_id
            and "/" not in item_ref
            and "\\" not in item_ref
        )
        if exc.reason_code in {"RUN_NOT_FOUND", "ITEM_NOT_FOUND"} or invalid_but_non_path_legacy_pair:
            raise KeyError(item_ref) from exc
        raise


def _read_manifest(store: RunStore, run_id: str) -> Dict[str, Any]:
    path = store.run_path(run_id) / "manifest.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def _topology_request(biz_system_id: str, time_context: Dict[str, Any]) -> Dict[str, Any]:
    endpoint = time_context["endpoint"]
    return {
        "endpoint_id": "ep_post_server_api_graph_querybizdetailgraph",
        "method": "POST",
        "path": "/server-api/graph/queryBizDetailGraph",
        "body_kind": "form",
        "body": {
            "bizSystemId": biz_system_id,
            "timePeriod": str(endpoint["timePeriod"]),
            "endTime": endpoint["endTime"],
            "mergeGraph": "1",
            "cascadingDisplay": "1",
            "lang": "zh_CN",
        },
    }


def _performance_request(biz_system_id: str, time_context: Dict[str, Any]) -> Dict[str, Any]:
    endpoint = time_context["endpoint"]
    return {
        "endpoint_id": "ep_post_server_api_application_charts_response",
        "method": "POST",
        "path": "/server-api/application/charts/response",
        "body_kind": "form",
        "body": {
            "bizSystemId": biz_system_id,
            "businessType": "BIZ_SYSTEM",
            "timePeriod": str(endpoint["timePeriod"]),
            "endTime": endpoint["endTime"],
            "lang": "zh_CN",
        },
    }


def _candidate_request(biz_system_id: str, time_context: Dict[str, Any]) -> Dict[str, Any]:
    endpoint = time_context["endpoint"]
    return {
        "endpoint_id": "ep_post_server_api_graph_query_overview",
        "variant_id": "variant_metric_request_overview",
        "method": "POST",
        "path": "/server-api/graph/query/overview",
        "query": {"request_overview": "", "lang": "zh_CN"},
        "body_kind": "json",
        "body": {
            "endTime": endpoint["endTime"],
            "timePeriod": endpoint["timePeriod"],
            "metric": "request_overview",
            "autoMetrics": [
                "actionName",
                "requestType",
                "applicationName",
                "responseP50",
                "responseP75",
                "responseP95",
                "responseP99",
                "responseTimeMillisecondAvg",
                "throughput",
                "totalCount",
                "errorRate",
                "errorTotalCount",
                "slowCount",
                "exceptionCountTotal",
                "apdex",
                "option",
            ],
            "zoomTime": False,
            "labels": {"systemIds": [biz_system_id]},
            "lang": "zh_CN",
        },
    }


def _business_tree_request(time_context: Dict[str, Any]) -> Dict[str, Any]:
    endpoint = time_context["endpoint"]
    return {
        "endpoint_id": "ep_get_server_api_data_business_getbusinesstree",
        "method": "GET",
        "path": "/server-api/data/business/getBusinessTree",
        "query": {
            "timePeriod": str(endpoint["timePeriod"]),
            "endTime": endpoint["endTime"],
            "hidden7dNoDataApp": "true",
            "random": "0",
            "lang": "zh_CN",
        },
    }


def _trace_detail_request(source: Dict[str, Any], time_context: Dict[str, Any]) -> Dict[str, Any]:
    identity = source.get("wire_identity", {})
    endpoint = time_context["endpoint"]
    request_type = str(identity.get("requestType") or identity.get("actionType") or "")
    semantic_kind = source.get("semantic_kind") or candidate_semantic_kind(str(source.get("name") or ""), request_type)
    action_type = resolve_verified_trace_action_type(str(semantic_kind), request_type)
    return {
        "endpoint_id": "ep_post_server_api_action_trace_detail",
        "method": "POST",
        "path": "/server-api/action/trace/detail",
        "body_kind": "form",
        "body": {
            "bizSystemId": identity.get("bizSystemId"),
            "applicationId": identity.get("applicationId"),
            "actionId": identity.get("actionId"),
            "actionType": action_type,
            "timePeriod": str(endpoint["timePeriod"]),
            "endTime": endpoint["endTime"],
            "lang": "zh_CN",
        },
    }


def _call_tree_request(source: Dict[str, Any], time_context: Dict[str, Any]) -> Dict[str, Any]:
    identity = source.get("wire_identity", {})
    endpoint = time_context["endpoint"]
    return {
        "endpoint_id": "ep_post_server_api_action_trace_calltree",
        "method": "POST",
        "path": "/server-api/action/trace/callTree",
        "body_kind": "form",
        "body": {
            "bizSystemId": identity.get("bizSystemId"),
            "applicationId": identity.get("applicationId"),
            "actionGuid": identity.get("actionGuid"),
            "traceId": identity.get("traceId"),
            "actionId": identity.get("actionId"),
            "actionType": identity.get("actionType") or resolve_verified_trace_action_type(str(source.get("semantic_kind") or "UNKNOWN"), str(identity.get("requestType") or "")),
            "queryTimestamp": identity.get("queryTimestamp"),
            "timePeriod": str(endpoint["timePeriod"]),
            "endTime": endpoint["endTime"],
            "lang": "zh_CN",
        },
    }


def _collect_artifacts(
    source,
    source_run_id,
    collect_run_id,
    scope,
    time_context,
    topology_result: ExecutionResult,
    performance_result: ExecutionResult,
    candidates_result: ExecutionResult,
):
    return {
        "identity.json": {
            "schema_version": 1,
            "kind": "identity",
            "status": "SUCCESS",
            "scope": scope,
            "time_context": time_context,
            "derived_from": [],
            "data": {"source_item": source, "wire_identity": source.get("wire_identity", {})},
        },
        "topology.json": _topology_artifact(topology_result, scope, time_context),
        "performance.json": _performance_artifact(performance_result, scope, time_context),
        "candidates.json": _candidates_artifact(candidates_result, collect_run_id, scope, time_context),
    }


def _targets_artifact(result: ExecutionResult, query: str, time_context: Dict[str, Any]) -> Dict[str, Any]:
    if result.outcome == "FAILED":
        return _failed_artifact("targets", None, time_context, result, data={"query": query, "items": []})
    response = result.response or {}
    candidates = _business_candidates(response.get("data", []), query=query)
    return {
        "schema_version": 1,
        "kind": "targets",
        "status": "SUCCESS" if candidates else "EMPTY",
        "time_context": time_context,
        "derived_from": _derived_from(result),
        "execution": _execution_metadata(result),
        "data": {"query": query, "items": candidates},
    }


def _business_candidates(value: Any, *, query: str) -> List[Dict[str, Any]]:
    found: List[Tuple[str, str]] = []

    def visit(node: Any) -> None:
        if isinstance(node, dict):
            name = node.get("bizSystemName") or node.get("name") or node.get("displayName") or node.get("title")
            identity = node.get("bizSystemId") or node.get("id") or node.get("businessId")
            if name and identity and (not query or query.lower() in str(name).lower()):
                found.append((str(identity), str(name)))
            for child_key in ("children", "childList", "items", "data"):
                if child_key in node:
                    visit(node[child_key])
        elif isinstance(node, list):
            for item in node:
                visit(item)

    visit(value)
    items = []
    for index, (identity, name) in enumerate(found, 1):
        items.append({
            "item_ref": f"item-{index:04d}",
            "kind": "business_system_candidate",
            "display_name": name,
            "wire_identity": {"bizSystemId": identity},
        })
    return items


def _topology_artifact(result: ExecutionResult, scope: Dict[str, Any], time_context: Dict[str, Any]) -> Dict[str, Any]:
    if result.outcome == "FAILED":
        return _failed_artifact("topology", scope, time_context, result, data={"structural_nodes": [], "runtime_edges": []})
    response = result.response or {}
    data = response.get("data") if isinstance(response.get("data"), dict) else {}
    nodes = data.get("nodes") or data.get("nodeList") or data.get("nodeDataArray") or []
    edges = data.get("edges") or data.get("lines") or data.get("linkeDataArray") or []
    no_data = data.get("noData")
    has_content = bool(nodes or edges)
    if no_data is True and not has_content:
        has_content = False
    return {
        "schema_version": 1,
        "kind": "topology",
        "status": "SUCCESS" if has_content else "EMPTY",
        "scope": scope,
        "time_context": time_context,
        "derived_from": _derived_from(result),
        "execution": _execution_metadata(result),
        "data": {"structural_nodes": nodes, "runtime_edges": edges},
    }


def _performance_artifact(result: ExecutionResult, scope: Dict[str, Any], time_context: Dict[str, Any]) -> Dict[str, Any]:
    if result.outcome == "FAILED":
        return _failed_artifact("performance", scope, time_context, result, data={"metrics": {}})
    response = result.response or {}
    data = response.get("data") if isinstance(response.get("data"), dict) else {}
    _SERIES_NAME_MAP = {
        "响应时间": "response_avg",
        "50分位值": "p50",
        "80分位值": "p80",
        "95分位值": "p95",
        "99分位值": "p99",
    }
    metrics = {
        "response_avg": {"semantic": "response_time", "aggregation": "average", "unit": "ms", "series": data.get("avg") or data.get("average") or []},
        "p50": {"semantic": "response_time", "aggregation": "p50", "unit": "ms", "series": data.get("p50") or data.get("P50") or []},
        "p80": {"semantic": "response_time", "aggregation": "p80", "unit": "ms", "series": data.get("p80") or data.get("P80") or []},
        "p95": {"semantic": "response_time", "aggregation": "p95", "unit": "ms", "series": data.get("p95") or data.get("P95") or []},
        "p99": {"semantic": "response_time", "aggregation": "p99", "unit": "ms", "series": data.get("p99") or data.get("P99") or []},
    }
    overview_data = data.get("overviews")
    if isinstance(overview_data, dict):
        metrics["overview"] = {
            "avg": {"value": overview_data.get("avg"), "unit": "ms"} if overview_data.get("avg") is not None else None,
            "max": {"value": overview_data.get("max"), "unit": "ms"} if overview_data.get("max") is not None else None,
        }
    series_array = data.get("series")
    if isinstance(series_array, list):
        for s in series_array:
            if not isinstance(s, dict):
                continue
            name = s.get("name", "")
            metric_key = _SERIES_NAME_MAP.get(name)
            if metric_key is None:
                continue
            points = s.get("data") or s.get("points") or []
            if isinstance(points, list):
                extracted = []
                for pt in points:
                    if isinstance(pt, dict) and "y" in pt:
                        extracted.append({"timestamp": pt.get("x"), "value": pt["y"]})
                if extracted:
                    metrics[metric_key]["series"] = extracted
    has_series = any(
        (isinstance(metric.get("series"), list) and len(metric["series"]) > 0)
        for metric in metrics.values()
        if isinstance(metric, dict)
    )
    return {
        "schema_version": 1,
        "kind": "performance",
        "status": "SUCCESS" if has_series else "EMPTY",
        "scope": scope,
        "time_context": time_context,
        "derived_from": _derived_from(result),
        "execution": _execution_metadata(result),
        "data": {"metrics": metrics},
    }


def _candidates_artifact(result: ExecutionResult, source_run_id: str, scope: Dict[str, Any], time_context: Dict[str, Any]) -> Dict[str, Any]:
    if result.outcome == "FAILED":
        return _failed_artifact("candidates", scope, time_context, result, data={"items": [], "row_count": 0})
    artifact = normalize_candidates(
        response=result.response or {},
        source_run_id=source_run_id,
        scope=scope,
        time_context=time_context,
        raw_ref=_final_ref(result),
    )
    artifact["execution"] = _execution_metadata(result)
    return artifact


def _trace_artifact(result: ExecutionResult, source: Dict[str, Any], source_run_id: str, current_run_id: str, time_context: Dict[str, Any]) -> Dict[str, Any]:
    if result.outcome == "FAILED":
        return _failed_artifact("trace", None, time_context, result, data={"items": []})
    response = result.response or {}
    data = response.get("data") if isinstance(response.get("data"), dict) else {}
    nested = data.get("data") if isinstance(data.get("data"), dict) else {}
    identity = dict(source.get("wire_identity", {}))
    for key in ("bizSystemId", "applicationId", "actionId", "actionType"):
        if data.get(key) not in (None, ""):
            identity[key] = data[key]
    semantic_kind = source.get("semantic_kind") or candidate_semantic_kind(str(source.get("name") or ""), str(identity.get("requestType") or ""))
    if identity.get("requestType") and not identity.get("actionType"):
        resolved_action_type = resolve_verified_trace_action_type(str(semantic_kind), str(identity["requestType"]))
        if resolved_action_type:
            identity["actionType"] = resolved_action_type
    if data.get("actionGuid"):
        identity["actionGuid"] = data["actionGuid"]
    trace_id = data.get("id") or data.get("traceId") or nested.get("id")
    if trace_id:
        identity["traceId"] = trace_id
    if data.get("timestamp") not in (None, ""):
        identity["queryTimestamp"] = data["timestamp"]
    observed_time = (
        {"timestamp_epoch_ms": data["timestamp"]}
        if data.get("timestamp") not in (None, "")
        else None
    )
    action_identity = _trace_action_identity(identity)
    trace_sample = {
        "trace_id": trace_id,
        "trace_sample_ref": f"{current_run_id}/item-0001",
        **({"observed_time": observed_time} if observed_time else {}),
        **({"action_identity": action_identity} if action_identity else {}),
    }
    summary = {k: data.get(k) for k in ("duration", "respTime", "actionName", "actionAlias", "applicationName", "bizSystemName") if k in data}
    item = {
        "item_ref": "item-0001",
        "kind": "trace",
        "source_run_id": source_run_id,
        "source_item_ref": source.get("item_ref"),
        "semantic_kind": semantic_kind,
        "wire_identity": identity,
        "source_refs": _derived_from(result),
        "summary": summary,
        "trace_sample": trace_sample,
        **({"observed_time": observed_time} if observed_time else {}),
    }
    apply_action_contracts(item, source_run_id=current_run_id)
    return {
        "schema_version": 1,
        "kind": "trace",
        "status": "SUCCESS" if data else "EMPTY",
        "time_context": time_context,
        "requested_time_context": time_context,
        "derived_from": _derived_from(result),
        "execution": _execution_metadata(result),
        "data": {
            "summary": summary,
            "timeline": data.get("timeLine") or {},
            "trace_topology": data.get("topology") or {},
            "service_flow": data.get("serviceFlow") or {},
            "request_service_flow": data.get("requestServiceFlow") or {},
            "exceptions": data.get("exceptions") or [],
            "embedded_stack": _embedded_stack(data),
            "context": _trace_context(data),
            "items": [item] if data else [],
        },
    }


def _trace_node_items(
    tree_nodes,
    *,
    node_map,
    identity,
    query_timestamp,
    source,
    source_run_id,
    source_refs,
    semantic_kind,
    trace_sample_ref,
):
    business_system_id = identity.get("bizSystemId")
    trace_id = identity.get("traceId")
    if business_system_id in (None, "") or trace_id in (None, "") or query_timestamp in (None, ""):
        return []
    roots = tree_nodes if isinstance(tree_nodes, list) else [tree_nodes]
    nodes = []

    def visit(node, parent_tree_id=None):
        if not isinstance(node, dict):
            return
        tree_id = node.get("id") or node.get("treeId")
        children = node.get("child") or node.get("children") or []
        child_tree_ids = [
            child.get("id") or child.get("treeId")
            for child in children
            if isinstance(child, dict)
            and (child.get("id") or child.get("treeId")) not in (None, "")
        ] if isinstance(children, list) else []
        nodes.append((node, parent_tree_id, child_tree_ids))
        if isinstance(children, list):
            for child in children:
                visit(child, tree_id)

    for root in roots:
        visit(root)
    items = []
    node_details = node_map if isinstance(node_map, Mapping) else {}
    for node, parent_tree_id, child_tree_ids in nodes:
        tree_id = node.get("id") or node.get("treeId")
        if tree_id in (None, ""):
            continue
        detail = node_details.get(tree_id) or node_details.get(str(tree_id)) or {}
        if not isinstance(detail, Mapping):
            detail = {}
        timing = _trace_node_timing(detail)
        node_facts = _trace_node_facts(node, detail)
        action_identity = _trace_action_identity(identity)
        trace_sample = {
            "trace_id": trace_id,
            "trace_sample_ref": trace_sample_ref,
            "observed_time": {"timestamp_epoch_ms": query_timestamp},
            **({"action_identity": action_identity} if action_identity else {}),
        }
        node_identity = {
            key: identity[key]
            for key in (
                "bizSystemId",
                "applicationId",
                "actionId",
                "actionGuid",
                "actionType",
                "requestType",
            )
            if identity.get(key) not in (None, "")
        }
        node_identity.update({
            "traceId": trace_id,
            "treeId": tree_id,
            "queryTimestamp": query_timestamp,
        })
        items.append(apply_action_contracts({
            "item_ref": f"trace-node-{len(items) + 1:04d}",
            "item_type": "trace_tree_node",
            "kind": "trace_tree_node",
            "name": detail.get("metricName") or node.get("name") or detail.get("method") or node.get("method") or str(tree_id),
            "source_run_id": source_run_id,
            "source_item_ref": source.get("item_ref"),
            "semantic_kind": semantic_kind,
            "scope": {"type": "trace_node", "trace_id": trace_id, "tree_id": tree_id},
            "wire_identity": node_identity,
            "source_refs": source_refs,
            "trace_sample": trace_sample,
            "observed_time": trace_sample["observed_time"],
            "relationships": {
                "parent_tree_id": parent_tree_id,
                "child_tree_ids": child_tree_ids,
            },
            **({"timing": timing} if timing else {}),
            **({"node": node_facts} if node_facts else {}),
        }, source_run_id=source_run_id))
    return items


def _trace_action_identity(identity: Mapping[str, Any]) -> Dict[str, Any]:
    return {
        key: identity[key]
        for key in (
            "applicationId",
            "actionId",
            "actionGuid",
            "actionType",
            "requestType",
        )
        if identity.get(key) not in (None, "")
    }


def _trace_node_timing(detail: Mapping[str, Any]) -> Dict[str, Any]:
    fields = (
        ("duration", "totalTime", "ms"),
        ("exclusive_duration", "exclTime", "ms"),
        ("exclusive_share", "exclRatio", "percent"),
    )
    return {
        name: {"value": detail[wire_field], "unit": unit, "wire_field": wire_field}
        for name, wire_field, unit in fields
        if isinstance(detail.get(wire_field), (int, float))
        and not isinstance(detail.get(wire_field), bool)
    }


def _trace_node_facts(node: Mapping[str, Any], detail: Mapping[str, Any]) -> Dict[str, Any]:
    values = {
        "type": detail.get("metricType") or node.get("metricType"),
        "metric_name": detail.get("metricName"),
        "class": detail.get("clazz") or node.get("clazz"),
        "method": detail.get("method") or node.get("method"),
        "sql": detail.get("sql") or node.get("sql"),
        "external_target": detail.get("externalTarget") or detail.get("target"),
        "instance_id": detail.get("instanceId") or node.get("instanceId"),
    }
    return {key: value for key, value in values.items() if value not in (None, "")}


def _call_tree_artifact(result: ExecutionResult, source: Dict[str, Any], source_run_id: str, current_run_id: str, time_context: Dict[str, Any]) -> Dict[str, Any]:
    if result.outcome == "FAILED":
        return _failed_artifact("call_tree", None, time_context, result, data={"source_item": {"run_id": source_run_id, "item_ref": source.get("item_ref")}, "call_tree": {}, "items": []})
    response = result.response or {}
    data = response.get("data") if isinstance(response.get("data"), dict) else {}
    identity = dict(source.get("wire_identity", {}))
    node_items = _trace_node_items(
        data.get("treeNode") or [],
        node_map=data.get("nodeMap") or {},
        identity=identity,
        query_timestamp=identity.get("queryTimestamp"),
        source=source,
        source_run_id=current_run_id,
        source_refs=_derived_from(result),
        semantic_kind=source.get("semantic_kind"),
        trace_sample_ref=f"{source_run_id}/{source.get('item_ref')}",
    )
    return {
        "schema_version": 1,
        "kind": "call_tree",
        "status": "SUCCESS" if data else "EMPTY",
        "time_context": time_context,
        "requested_time_context": time_context,
        "derived_from": _derived_from(result),
        "execution": _execution_metadata(result),
        "data": {"source_item": {"run_id": source_run_id, "item_ref": source.get("item_ref")}, "call_tree": data, "items": node_items},
    }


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


def _trace_context(data: Dict[str, Any]) -> Dict[str, Any]:
    keys = (
        "applicationName",
        "bizSystemName",
        "instanceId",
        "instanceName",
        "requestId",
        "refId",
        "actionType",
    )
    return {key: data.get(key) for key in keys if key in data}


def _embedded_stack(data: Dict[str, Any]) -> Dict[str, Any]:
    stacks: List[Any] = []

    def visit(value: Any) -> None:
        if isinstance(value, dict):
            for key, nested in value.items():
                if key == "stack" and isinstance(nested, list):
                    stacks.append(nested)
                else:
                    visit(nested)
        elif isinstance(value, list):
            for item in value:
                visit(item)

    visit({"exceptions": data.get("exceptions"), "timeLine": data.get("timeLine")})
    return {"source": "trace_detail_embedded", "stacks": stacks}


def _action_identity_complete(source: Dict[str, Any], action: str) -> bool:
    if action == "investigate_trace":
        return is_investigate_trace_eligible(source)
    if action == "inspect_call_tree":
        return is_inspect_call_tree_eligible(source)
    return False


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


def _receipt(command: str, status: str, run_id: str, manifest_path: Path) -> Dict[str, Any]:
    return {
        "schema_version": 1,
        "command": command,
        "status": status,
        "run_id": run_id,
        "manifest_path": str(manifest_path),
    }


def _exportable_json_files(source: Path) -> List[Tuple[Path, Path]]:
    safe_files = {"manifest.json", "preflight.json", "coverage.json", "run-meta.json"}
    files: List[Tuple[Path, Path]] = []
    for path in sorted(source.rglob("*.json")):
        rel = path.relative_to(source)
        if rel.parts[0] == "raw" and not rel.name.startswith("request-"):
            continue
        if rel.parts[0] == "evidence" or rel.parts[0] == "raw" or rel.name in safe_files:
            files.append((path, rel))
    return files


def _sanitize(value: Any, *, root: Path, pseudonyms: Optional["_PseudonymState"] = None) -> Any:
    secret_parts = ("authorization", "cookie", "token", "password", "secret")
    identity_keys = {
        "identity",
        "wire_identity",
        "actionId",
        "actionGuid",
        "traceId",
        "bizSystemId",
        "applicationId",
        "systemId",
        "instanceId",
        "instanceName",
        "available_actions",
        "action_contracts",
        "action_blockers",
        "transitions",
        "blocked_transitions",
        "links",
        "url",
        "dependency_uri",
        "business_system_id",
        "application_id",
        "action_id",
        "action_guid",
        "trace_id",
        "instance_id",
        "alarm_id",
        "dependency",
    }
    name_label_keys = {
        "display_name",
        "name",
        "applicationName",
        "bizSystemName",
        "actionName",
    }
    pseudonyms = pseudonyms or _PseudonymState()
    return _sanitize_with_state(value, root=root, secret_parts=secret_parts, identity_keys=identity_keys,
                               name_label_keys=name_label_keys, pseudonyms=pseudonyms)


class _PseudonymState:
    def __init__(self):
        self.name_map: Dict[str, str] = {}
        self.id_map: Dict[str, str] = {}
        self._name_counter = 0
        self._id_counter = 0

    def pseudonym_for_name(self, original: str, prefix: str) -> str:
        key = (prefix, original)
        if key not in self.name_map:
            self._name_counter += 1
            self.name_map[key] = f"{prefix}_{self._name_counter:03d}"
        return self.name_map[key]

    def pseudonym_for_id(self, original: str) -> str:
        if original not in self.id_map:
            self._id_counter += 1
            self.id_map[original] = f"ID_{self._id_counter:03d}"
        return self.id_map[original]


def _collect_identity_values(value: Any, state: _PseudonymState) -> None:
    id_value_keys = {
        "bizSystemId", "applicationId", "actionId", "systemId", "instanceId", "actionGuid", "traceId",
        "business_system_id", "application_id", "action_id", "action_guid", "trace_id", "instance_id",
        "alarm_id", "dependency",
    }
    name_label_keys = {"display_name", "name", "applicationName", "bizSystemName", "actionName"}
    if isinstance(value, dict):
        for key, nested in value.items():
            if key in id_value_keys:
                if isinstance(nested, (str, int)) and nested not in (None, ""):
                    state.pseudonym_for_id(str(nested))
            if key in name_label_keys:
                if isinstance(nested, str) and nested:
                    prefix_map = {
                        "display_name": "BS",
                        "bizSystemName": "BS",
                        "applicationName": "APP",
                        "actionName": "ACTION",
                        "name": "NAME",
                    }
                    state.pseudonym_for_name(nested, prefix_map.get(key, "NAME"))
            _collect_identity_values(nested, state)
    elif isinstance(value, list):
        for item in value:
            _collect_identity_values(item, state)


def _sanitize_with_state(value: Any, *, root: Path, secret_parts: Tuple[str, ...],
                         identity_keys: Set[str], name_label_keys: Set[str],
                         pseudonyms: _PseudonymState) -> Any:
    if isinstance(value, dict):
        result = {}
        for key, nested in value.items():
            if key in identity_keys or any(part in key.lower() for part in secret_parts):
                continue
            if key in name_label_keys and isinstance(nested, str) and nested:
                prefix_map = {
                    "display_name": "BS",
                    "bizSystemName": "BS",
                    "applicationName": "APP",
                    "actionName": "ACTION",
                    "name": "NAME",
                }
                prefix = prefix_map.get(key, "NAME")
                result[key] = pseudonyms.pseudonym_for_name(nested, prefix)
            else:
                result[key] = _sanitize_with_state(nested, root=root, secret_parts=secret_parts,
                                                   identity_keys=identity_keys, name_label_keys=name_label_keys,
                                                   pseudonyms=pseudonyms)
        return result
    if isinstance(value, list):
        return [_sanitize_with_state(item, root=root, secret_parts=secret_parts,
                                     identity_keys=identity_keys, name_label_keys=name_label_keys,
                                     pseudonyms=pseudonyms) for item in value]
    if isinstance(value, str):
        text = value.replace(str(root), "<local-path>")
        if any(part in text.lower() for part in secret_parts):
            return "<redacted>"
        if "/web/" in text or text.startswith("http://") or text.startswith("https://"):
            return "<redacted-internal-url>"
        for original, pseudonym in sorted(pseudonyms.id_map.items(), key=lambda item: len(item[0]), reverse=True):
            text = text.replace(original, pseudonym)
        return text
    if isinstance(value, (int, float)):
        return value
    return value
