from __future__ import annotations

from typing import Any, Dict, List, Mapping, Tuple
# --- v1.5 Track A ---
from .diag_sources import DIAG_ROUTES
from .normalize_diag import normalize_diag
# --- v1.5 Track B ---
from .config_sources import CONFIG_ROUTES
from .normalize_config import normalize_config, problem_refs
from .runtime_sources import ROUTES
from .normalize_infra import normalize_runtime
from .investigation_sources import PATHS
from .normalize_investigation import normalize_investigation
from .normalize_alarm import _alarm_config_catalog, _alarm_detail, _alarm_events, _alarm_summary
from .normalize_error import _error_traces, _exceptions, classify_exception_signal
from .normalize_instance import (
    _agent_version,
    _application_info,
    _instance_agent_check,
    _instance_cpu_chart,
    _instances,
    _jvm_chart,
)
from .normalize_metrics import (
    alarm_legend,
    _apm_profiles,
    _chart_item,
    _external,
    _health_level_statistics,
    _health_windows,
    _recent_requests,
    _request_info,
)
from .normalize_shared import _bounded_completeness, _extract_rows, _graph_nodes, _rows_items, _series
from .normalize_trace import _trace_locate, _trace_snapshot, _trace_sql, _trace_stack

__all__ = ['normalize_source', 'classify_exception_signal']


def normalize_source(kind: str, response: Mapping[str, Any], source: Mapping[str, Any], *, run_id: str, raw_ref: str) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    # --- v1.5 Track A ---
    if kind in DIAG_ROUTES:
        return normalize_diag(kind, response, source, run_id, raw_ref)
    # --- v1.5 Track B ---
    if kind in CONFIG_ROUTES:
        return normalize_config(kind, response, source, run_id, raw_ref)
    if kind in ("global_problems", "app_problems", "app_problem_detail"):
        normalizer = normalize_runtime if kind in ROUTES else normalize_investigation
        return problem_refs(kind, normalizer(kind, response, source, run_id, raw_ref))
    if kind in ROUTES:
        return normalize_runtime(kind, response, source, run_id, raw_ref)
    if kind in PATHS:
        return normalize_investigation(kind, response, source, run_id, raw_ref)
    rows = _extract_rows(response)
    if kind == "alarm_events":
        return _alarm_events(rows, source, run_id, raw_ref), {"completeness": _bounded_completeness(response, len(rows))}
    if kind == "alarm_detail":
        return _alarm_detail(rows, source, run_id, raw_ref)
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
        if frames is None or frames == []:
            return [], {"completeness": "EMPTY", "reason_code": "EMPTY_STACK_DATA"}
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
        if kind == "alarm_metric_series":
            unit = alarm_legend(response, series, unit)
        items = [{"item_ref": f"series-point-{index:04d}", "item_type": "metric_series_point", "source_run_id": run_id, "source_refs": [raw_ref], **dict(point)} for index, point in enumerate(series, 1)]
        return items, {"metric": {"semantic": metric, "unit": unit, "aggregation": source.get("aggregation", "series"), "semantic_status": source.get("semantic_status", "UNKNOWN")}, "completeness": "BOUNDED" if items else "UNKNOWN"}
    if kind == "jvm_chart":
        items = _jvm_chart(response, source, run_id, raw_ref)
        if not items or not items[0]["charts"]:
            return [], {"chart": source.get("chart"), "completeness": "EMPTY", "reason_code": "EMPTY_JVM_CHARTS"}
        return items, {"chart": source.get("chart"), "completeness": "BOUNDED"}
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
