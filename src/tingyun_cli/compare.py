from __future__ import annotations

import math
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple


_SCOPE_IDENTITY_KEYS = (
    "type",
    "bizSystemId",
    "business_system_id",
    "applicationId",
    "application_id",
    "actionId",
    "action_id",
    "instanceId",
    "instance_id",
    "componentName",
)


def _finite_number(value: Any) -> Optional[float]:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return value if math.isfinite(value) else None
    return None


def _extract_metric_spec(name: str, raw: Any) -> Tuple[Optional[float], str, Optional[str]]:
    if isinstance(raw, Mapping):
        value = _finite_number(raw.get("value"))
        unit = str(raw.get("unit") or _unit_from_metric(name))
        aggregation = str(raw.get("aggregation")) if raw.get("aggregation") is not None else None
        return value, unit, aggregation
    return _finite_number(raw), _unit_from_metric(name), None


def _normalized_scope(record: Mapping[str, Any]) -> Dict[str, Any]:
    raw_scope = record.get("scope")
    scope = dict(raw_scope) if isinstance(raw_scope, Mapping) else {}
    for key in _SCOPE_IDENTITY_KEYS:
        if key not in scope and record.get(key) not in (None, ""):
            scope[key] = record[key]
    return {k: v for k, v in scope.items() if v not in (None, "")}


def _scopes_compatible(before_scope: Mapping[str, Any], incident_scope: Mapping[str, Any]) -> Tuple[bool, bool]:
    """Return `(compatible, scope_verified)`."""
    if not before_scope and not incident_scope:
        return True, False
    if bool(before_scope) != bool(incident_scope):
        return False, False
    # Every identity key present on either side must match across both sides.
    all_keys = set(before_scope.keys()) | set(incident_scope.keys())
    for key in all_keys:
        if str(before_scope.get(key)) != str(incident_scope.get(key)):
            return False, False
    return True, True


def compare_windows(*, before: Mapping[str, Any], incident: Mapping[str, Any]) -> Dict[str, Any]:
    before_scope = _normalized_scope(before)
    incident_scope = _normalized_scope(incident)
    compatible, scope_verified = _scopes_compatible(before_scope, incident_scope)

    metrics: Dict[str, Dict[str, Any]] = {}
    before_metrics = before.get("metrics", {}) if isinstance(before.get("metrics"), Mapping) else {}
    incident_metrics = incident.get("metrics", {}) if isinstance(incident.get("metrics"), Mapping) else {}
    for name in sorted(set(before_metrics) | set(incident_metrics)):
        b_val, b_unit, b_agg = _extract_metric_spec(name, before_metrics.get(name))
        i_val, i_unit, i_agg = _extract_metric_spec(name, incident_metrics.get(name))
        unit_match = (b_unit == i_unit) or (b_val is None) or (i_val is None)
        agg_match = (b_agg == i_agg) or (b_val is None) or (i_val is None)
        unit = i_unit if i_val is not None else b_unit
        if not compatible or not unit_match or not agg_match:
            delta = None
            completeness = "INCOMPARABLE"
        elif b_val is not None and i_val is not None:
            delta = i_val - b_val
            completeness = "FULL"
        else:
            delta = None
            completeness = "PARTIAL"
        entry: Dict[str, Any] = {
            "before": b_val,
            "incident": i_val,
            "delta": delta,
            "unit": unit,
            "completeness": completeness,
        }
        if unit == "percent":
            entry["delta_unit"] = "percentage_points"
        metrics[name] = entry
    return {
        "schema_version": 1,
        "scope": dict(incident_scope or before_scope or {}),
        "scope_verified": scope_verified,
        "source_refs": _source_refs(before, incident),
        "metrics": metrics,
    }


def compare_instances(items: Iterable[Mapping[str, Any]]) -> Dict[str, Any]:
    output = []
    complete = True
    for item in items:
        metrics = dict(item.get("metrics", {}))
        complete = complete and not any(value is None for value in metrics.values())
        output.append({"scope": {"type": "instance", "instance_id": item.get("instance_id")}, "source_refs": _source_refs(item), "metrics": metrics})
    return {"schema_version": 1, "completeness": "FULL" if complete else "PARTIAL", "items": output}


def diff_call_trees(baseline: Mapping[str, Any], abnormal: Mapping[str, Any], *, stable_paths=False) -> Dict[str, Any]:
    baseline_nodes = _flatten(baseline, stable_paths)
    abnormal_nodes = _flatten(abnormal, stable_paths)
    common_keys = [key for key in abnormal_nodes if key in baseline_nodes]
    abnormal_only = [dict(node) for key, node in abnormal_nodes.items() if key not in baseline_nodes]
    baseline_only = [dict(node) for key, node in baseline_nodes.items() if key not in abnormal_nodes]
    amplification = {}
    for key in common_keys:
        before = float(baseline_nodes[key].get("duration_ms") or 0)
        after = float(abnormal_nodes[key].get("duration_ms") or 0)
        label = key if stable_paths else str(abnormal_nodes[key].get("name") or key)
        amplification[label if label not in amplification else key] = None if before == 0 else after / before
    return {"schema_version": 1, "source_refs": _source_refs(baseline, abnormal), "common_path": [str(abnormal_nodes[key].get("name") or key) for key in common_keys], "abnormal_only": abnormal_only, "baseline_only": baseline_only, "duration_amplification": amplification}


def _flatten(node: Mapping[str, Any], stable_paths=False) -> Dict[str, Mapping[str, Any]]:
    found: Dict[str, Mapping[str, Any]] = {}

    def visit(current: Mapping[str, Any], path: str) -> None:
        name = str(current.get("name") or "<unnamed>")
        key = current["path_key"] if stable_paths else f"{path}/{name}"
        found[key] = current
        for index, child in enumerate(current.get("children") or []):
            if isinstance(child, Mapping):
                visit(child, "" if stable_paths else f"{key}[{index}]")

    visit(node, "root")
    return found


def _source_refs(*items: Mapping[str, Any]) -> List[str]:
    refs: List[str] = []
    for item in items:
        values = [item.get("source_run_id"), *(item.get("source_refs") or [])]
        for value in values:
            if value and value not in refs:
                refs.append(str(value))
    return refs


def _unit_from_metric(name: str) -> str:
    if name.endswith("_ms"):
        return "ms"
    if name.endswith("_pct"):
        return "percent"
    if name.endswith("_count"):
        return "count"
    return "unknown"
