from __future__ import annotations

from typing import Any, Dict, List, Mapping, Tuple
# --- v1.5 Track A ---
from .normalize_diag import topology_items
from .trace_tabs import trace_tabs
from .action_contracts import apply_action_contracts
from .candidates import (
    candidate_semantic_kind,
    normalize_candidates,
    resolve_verified_trace_action_type,
)
from .http import ExecutionResult
from .run_results import _derived_from, _execution_metadata, _failed_artifact, _final_ref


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
    nodes = [
        {**node, "info": {**node["info"], "health": None}}
        if isinstance(node, dict) and isinstance(node.get("info"), dict) and node["info"].get("health") == -1
        else node for node in nodes
    ]
    edges = data.get("edges") or data.get("lines") or data.get("linkeDataArray") or []
    line_items = []
    for edge in edges:
        if not isinstance(edge, dict):
            continue
        try:
            _, wire, attrs = next(topology_items({"edges": [edge]}))
        except (ValueError, TypeError, AttributeError):
            continue
        if wire.get("callerBizSystemId") and wire.get("calleeBizSystemId"):
            line_items.append(dict(item_ref=f"topology-edge-{len(line_items)+1:04d}", kind="topology_edge",
                                   item_type="topology_edge", wire_identity=wire, attributes=attrs))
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
        "data": {"structural_nodes": nodes, "runtime_edges": edges, **({"items": line_items} if line_items else {})},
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
    expected = source.get("wire_identity", {})
    if source.get("kind") == "trace" and data and (
            str(trace_id) != str(expected["traceId"]) or any(
                str(expected[k]) != str(identity[k]) for k in ("bizSystemId", "applicationId", "actionId", "actionGuid")
                if k in expected and k in identity)):
        return dict(schema_version=1, kind="trace", status="FAILED", time_context=time_context,
                    derived_from=_derived_from(result), execution=_execution_metadata(result),
                    error={"reason_code": "TRACE_SAMPLE_IDENTITY_MISMATCH"}, data={"items": []})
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
            **trace_tabs(data),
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
        "data": {"source_item": {"run_id": source_run_id, "item_ref": source.get("item_ref")}, "call_tree": data, "wire_identity": identity, **trace_tabs(data), "items": node_items},
    }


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
