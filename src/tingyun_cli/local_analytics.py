"""Zero-HTTP, zero-write deterministic local analysis commands for gateway v2.

Consumes strictly finalized Runs and declared typed EvidenceRefs under the
active data root without ever instantiating RunStore (0 mkdir, 0 touch,
0 writes, 0 `.inflight` access, 0 upstream HTTP).
"""
from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Set, Tuple

from .item_catalog import (
    ItemCatalogError,
    artifact_declarations,
    artifact_items,
    declared_artifact_path,
    safe_run_path,
    validate_manifest_run_id,
)
from .refs import EvidenceRef, EvidenceRefError
from .trace_sample_assessment import assess_trace_sample


# --- v1.5 Track B ---
CONFIG_ANALYSES = ("audit_observability_config", "diff_app_configs", "evidence_readiness")


def parse_run_ids(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_.,-]{1,1024}", value):
        raise ValueError("INVALID_RUN_IDS")
    ids = value.split(",")
    if not 1 <= len(ids) <= 8 or len(set(ids)) != len(ids):
        raise ValueError("INVALID_RUN_IDS")
    return [EvidenceRef(run, "item").run_id for run in ids]


MAX_ANALYZE_RUNS = 8
MAX_ANALYZE_ARTIFACTS = 16
MAX_ANALYZE_DECODE_BYTES = 4 * 1024 * 1024
MAX_ANALYZE_OUTPUT_ROWS = 32
MAX_ANALYZE_OUTPUT_BYTES = 16 * 1024

_ENTITY_IDENTITY_KEYS = (
    "bizSystemId",
    "applicationId",
    "actionId",
    "instanceId",
    "componentName",
    "alarmEventId",
    "hostId",
    "processName",
)

_COUNT_METRIC_NAMES = frozenset({
    "total_count",
    "request_count",
    "error_count",
    "slow_count",
    "exception_count",
    "count",
})


class LocalAnalyticsError(ValueError):
    """Conservative public error for local analytics (no cross-scope existence leaks)."""

    def __init__(self, reason_code: str, message: str = "") -> None:
        self.reason_code = reason_code
        super().__init__(message or reason_code)


class _BoundedReader:
    """Tracks hard read budgets across all Runs/artifacts touched by one analyze call."""

    def __init__(self, data_root: Path) -> None:
        self.data_root = Path(data_root)
        self.runs_seen: Set[str] = set()
        self.artifacts_read: int = 0
        self.bytes_decoded: int = 0
        self.cache = {}
        self.index = None

    # --- v1.5 Track A ---
    def read_bytes(self, path: Path) -> bytes:
        if path.is_symlink() or not path.is_file():
            raise LocalAnalyticsError("REF_UNAVAILABLE")
        try:
            size = path.stat().st_size
        except OSError:
            raise LocalAnalyticsError("REF_UNAVAILABLE") from None
        if self.bytes_decoded + size > MAX_ANALYZE_DECODE_BYTES:
            raise LocalAnalyticsError("INPUT_BUDGET")
        try:
            with path.open("rb") as handle:
                raw = handle.read(MAX_ANALYZE_DECODE_BYTES - self.bytes_decoded + 1)
        except OSError:
            raise LocalAnalyticsError("REF_UNAVAILABLE") from None
        self.bytes_decoded += len(raw)
        if self.bytes_decoded > MAX_ANALYZE_DECODE_BYTES:
            raise LocalAnalyticsError("INPUT_BUDGET")
        return raw

    def _read_json(self, path: Path) -> Dict[str, Any]:
        try:
            parsed = json.loads(self.read_bytes(path).decode("utf-8"))
            json.dumps(parsed, allow_nan=False)
        except LocalAnalyticsError:
            raise
        except RecursionError:
            raise LocalAnalyticsError("INPUT_BUDGET") from None
        except (ValueError, OverflowError):
            raise LocalAnalyticsError("REF_UNAVAILABLE") from None
        if not isinstance(parsed, dict):
            raise LocalAnalyticsError("REF_UNAVAILABLE")
        return parsed

    def read_run(self, run_id):
        if run_id in self.cache:
            return self.cache[run_id]
        if len(self.runs_seen) >= MAX_ANALYZE_RUNS:
            raise LocalAnalyticsError("INPUT_BUDGET")
        self.runs_seen.add(run_id)
        try:
            EvidenceRef(run_id, "item")
            root = self.data_root / "runs"
            if root.is_symlink() or (root / run_id).is_symlink():
                raise LocalAnalyticsError("REF_UNAVAILABLE")
            run_path = safe_run_path(self.data_root, run_id)
            manifest = self._read_json(run_path / "manifest.json")
            validate_manifest_run_id(manifest, run_id)
            if manifest.get("run_id") != run_id or manifest.get("overall") not in ("SUCCESS", "PARTIAL", "EMPTY"):
                raise LocalAnalyticsError("REF_UNAVAILABLE")
            artifacts = []
            declarations = artifact_declarations(manifest)
            if len(declarations) + self.artifacts_read > MAX_ANALYZE_ARTIFACTS:
                raise LocalAnalyticsError("INPUT_BUDGET")
            for decl in declarations:
                rel = Path(decl["path"])
                if (len(rel.parts) != 2 or rel.parts[0] != "evidence" or rel.suffix != ".json"
                        or (run_path / "evidence").is_symlink() or (run_path / rel).is_symlink()):
                    raise LocalAnalyticsError("REF_UNAVAILABLE")
                path = declared_artifact_path(run_path, decl)
                if decl.get("status") in ("FAILED", "SKIPPED"):
                    continue
                self.artifacts_read += 1
                artifact = self._read_json(path)
                if decl.get("status", artifact.get("status")) != artifact.get("status"):
                    raise LocalAnalyticsError("REF_UNAVAILABLE")
                if artifact.get("status") in ("SUCCESS", "EMPTY"):
                    artifacts.append(artifact)
        except (EvidenceRefError, ItemCatalogError, OSError):
            raise LocalAnalyticsError("REF_UNAVAILABLE") from None
        self.cache[run_id] = manifest, artifacts
        return manifest, artifacts

    def resolve_item(self, typed_ref: str) -> Tuple[EvidenceRef, Dict[str, Any], Dict[str, Any], Dict[str, Any]]:
        try:
            ref = EvidenceRef.parse(typed_ref)
        except EvidenceRefError:
            raise LocalAnalyticsError("REF_UNAVAILABLE") from None
        manifest, artifacts = self.read_run(ref.run_id)
        matches = [(item, art) for art in artifacts for item in artifact_items(art)
                   if item.get("item_ref") == ref.item_ref]
        if len(matches) != 1:
            raise LocalAnalyticsError("REF_UNAVAILABLE")
        item, artifact = matches[0]
        return ref, item, artifact, manifest


def _error_response(analysis: str, reason_code: str, source_refs: Optional[List[str]] = None) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        "schema_version": 2,
        "command": "analyze",
        "analysis": analysis,
        "status": "LOCAL_ERROR",
        "reason_code": reason_code,
        "actual_request_count": 0,
    }
    if source_refs:
        out["source_refs"] = source_refs
    return out


def _check_output_budget(payload: Dict[str, Any], analysis: str) -> Dict[str, Any]:
    try:
        encoded = json.dumps(payload, allow_nan=False).encode("utf-8")
    except (ValueError, OverflowError):
        return _error_response(analysis, "INCOMPARABLE")
    if len(encoded) > MAX_ANALYZE_OUTPUT_BYTES:
        return _error_response(analysis, "INPUT_BUDGET")
    return payload


def _entity_identity(item: Mapping[str, Any]) -> Dict[str, str]:
    wire = item.get("wire_identity")
    if not isinstance(wire, Mapping):
        wire = {}
    identity: Dict[str, str] = {}
    for key in _ENTITY_IDENTITY_KEYS:
        val = wire.get(key)
        if val not in (None, ""):
            identity[key] = str(val)
    return identity


def _window_summary(item: Mapping[str, Any], artifact: Mapping[str, Any], manifest: Mapping[str, Any]) -> Tuple[str, Optional[int]]:
    tc = (
        item.get("requested_time_context")
        or artifact.get("requested_time_context")
        or item.get("time_context")
        or artifact.get("time_context")
        or manifest.get("requested_time_context")
        or manifest.get("time_context")
    )
    if not isinstance(tc, Mapping):
        return "UNKNOWN", None
    endpoint = tc.get("endpoint") if isinstance(tc.get("endpoint"), Mapping) else {}
    resolved = tc.get("resolved") if isinstance(tc.get("resolved"), Mapping) else {}
    requested = tc.get("requested") if isinstance(tc.get("requested"), Mapping) else {}
    period = endpoint.get("timePeriod")
    period_int = int(period) if isinstance(period, int) and not isinstance(period, bool) and period > 0 else None
    start = resolved.get("start_time")
    end = resolved.get("end_time") or endpoint.get("endTime")
    if isinstance(start, str) and isinstance(end, str) and start and end:
        return f"{start}..{end}", period_int
    req_val = requested.get("value")
    if isinstance(req_val, str) and req_val:
        if isinstance(end, str) and end:
            return f"{req_val}@{end}", period_int
        return req_val, period_int
    return "UNKNOWN", period_int


def _finite(value: Any) -> Optional[float]:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return value if math.isfinite(value) else None
    return None


def _item_metrics(item: Mapping[str, Any]) -> Dict[str, Tuple[Optional[float], str, Optional[str]]]:
    """Extract normalized `(finite_value, unit, aggregation)` tuples from item metrics & timing."""
    out: Dict[str, Tuple[Optional[float], str, Optional[str]]] = {}
    for group_key in ("metrics", "timing"):
        group = item.get(group_key)
        if not isinstance(group, Mapping):
            continue
        for name, raw in group.items():
            if not isinstance(name, str) or name in out:
                continue
            if isinstance(raw, Mapping):
                val = _finite(raw.get("value"))
                unit = str(raw.get("unit") or _guess_unit(name))
                agg = str(raw.get("aggregation")) if raw.get("aggregation") is not None else None
                out[name] = (val, unit, agg)
            else:
                val = _finite(raw)
                if val is not None:
                    out[name] = (val, _guess_unit(name), None)
    return out


def _guess_unit(name: str) -> str:
    lower = name.lower()
    if lower in {"p50", "p75", "p95", "p99", "duration", "exclusive_duration", "response_avg", "ranking_response"} or lower.endswith("_ms"):
        return "ms"
    if lower in {"error_rate"} or lower.endswith("_pct") or lower.endswith("_rate"):
        return "percent"
    if lower in _COUNT_METRIC_NAMES or lower.endswith("_count"):
        return "count"
    if lower == "apdex":
        return "ratio"
    if lower == "throughput":
        return "rpm"
    return "unknown"


def _is_count_metric(name: str, unit: str) -> bool:
    return unit == "count" or name in _COUNT_METRIC_NAMES or name.endswith("_count")


def analyze_compare_windows(data_root: Path, *, before_ref: str, incident_ref: str) -> Dict[str, Any]:
    """Deterministically compare two finalized item refs for the same verified entity."""
    reader = _BoundedReader(data_root)
    try:
        b_ref, b_item, b_art, b_man = reader.resolve_item(before_ref)
        i_ref, i_item, i_art, i_man = reader.resolve_item(incident_ref)
    except LocalAnalyticsError as exc:
        return _error_response("compare_windows", exc.reason_code)

    b_kind = str(b_item.get("kind") or b_item.get("item_type") or "")
    i_kind = str(i_item.get("kind") or i_item.get("item_type") or "")
    b_id = _entity_identity(b_item)
    i_id = _entity_identity(i_item)

    if not b_kind or b_kind != i_kind or not b_id or b_id != i_id:
        return _error_response("compare_windows", "INCOMPARABLE", [str(b_ref), str(i_ref)])

    b_win, b_period = _window_summary(b_item, b_art, b_man)
    i_win, i_period = _window_summary(i_item, i_art, i_man)
    unequal_window_lengths = (b_period is not None and i_period is not None and b_period != i_period)

    b_metrics = _item_metrics(b_item)
    i_metrics = _item_metrics(i_item)
    metric_names = sorted(set(b_metrics) | set(i_metrics))
    if len(metric_names) > MAX_ANALYZE_OUTPUT_ROWS:
        return _error_response("compare_windows", "INPUT_BUDGET", [str(b_ref), str(i_ref)])

    rows: List[Dict[str, Any]] = []
    for name in metric_names:
        b_val, b_unit, b_agg = b_metrics.get(name, (None, _guess_unit(name), None))
        i_val, i_unit, i_agg = i_metrics.get(name, (None, _guess_unit(name), None))
        unit = i_unit if i_val is not None else b_unit
        unit_mismatch = (b_val is not None and i_val is not None and b_unit != i_unit)
        agg_mismatch = (b_val is not None and i_val is not None and b_agg != i_agg)
        count_window_mismatch = unequal_window_lengths and _is_count_metric(name, unit)

        if unit_mismatch or agg_mismatch or count_window_mismatch:
            delta = None
            completeness = "INCOMPARABLE"
        elif b_val is not None and i_val is not None:
            delta = i_val - b_val
            completeness = "FULL"
        else:
            delta = None
            completeness = "PARTIAL"

        row: Dict[str, Any] = {
            "metric": name,
            "unit": unit,
            "before": b_val,
            "incident": i_val,
            "delta": delta,
            "completeness": completeness,
        }
        if unit == "percent":
            row["delta_unit"] = "percentage_points"
        rows.append(row)

    result = {
        "schema_version": 2,
        "command": "analyze",
        "analysis": "compare_windows",
        "status": "SUCCESS",
        "source_refs": [str(b_ref), str(i_ref)],
        "window_pair": [b_win, i_win],
        "scope_verified": True,
        "metrics": rows,
        "actual_request_count": 0,
    }
    return _check_output_budget(result, "compare_windows")


def analyze_assess_trace(
    data_root: Path,
    *,
    candidate_ref: str,
    trace_ref: str,
    alarm_ref: Optional[str] = None,
) -> Dict[str, Any]:
    """Deterministically assess whether one finalized Trace sample aligns with its Candidate."""
    reader = _BoundedReader(data_root)
    try:
        c_ref, c_item, c_art, c_man = reader.resolve_item(candidate_ref)
        t_ref, t_item, t_art, t_man = reader.resolve_item(trace_ref)
        alarm_item = None
        a_ref_str: Optional[str] = None
        if alarm_ref is not None:
            a_ref, alarm_item, _a_art, _a_man = reader.resolve_item(alarm_ref)
            a_ref_str = str(a_ref)
    except LocalAnalyticsError as exc:
        return _error_response("assess_trace", exc.reason_code)

    source_refs = [str(c_ref), str(t_ref)] + ([a_ref_str] if a_ref_str else [])
    c_kind = str(c_item.get("kind") or c_item.get("item_type") or "")
    t_kind = str(t_item.get("kind") or t_item.get("item_type") or "")
    if c_kind != "candidate" or t_kind not in {"trace", "trace_locate"}:
        return _error_response("assess_trace", "INCOMPARABLE", source_refs)

    # Check entity / action alignment between candidate and trace.
    c_wire = c_item.get("wire_identity") if isinstance(c_item.get("wire_identity"), Mapping) else {}
    t_wire = t_item.get("wire_identity") if isinstance(t_item.get("wire_identity"), Mapping) else {}
    for key in ("bizSystemId", "applicationId", "actionId"):
        cv = c_wire.get(key)
        tv = t_wire.get(key)
        if cv not in (None, "") and tv not in (None, "") and str(cv) != str(tv):
            return _error_response("assess_trace", "INCOMPARABLE", source_refs)

    # Check declaring lineage when trace explicitly records a parent candidate ref.
    t_source = t_man.get("source") if isinstance(t_man.get("source"), Mapping) else {}
    t_src_run = t_item.get("source_run_id") or t_source.get("run_id")
    t_src_item = t_item.get("source_item_ref") or t_source.get("item_ref")
    if t_src_run and t_src_item and (str(t_src_run) != c_ref.run_id or str(t_src_item) != c_ref.item_ref):
        return _error_response("assess_trace", "INCOMPARABLE", source_refs)

    # Optional authorized alarm ref provides metric context without trusting free strings.
    alarm_metric: Optional[str] = None
    if alarm_item is not None:
        a_kind = str(alarm_item.get("kind") or alarm_item.get("item_type") or "")
        if a_kind not in {"alarm_detail", "alarm_event"}:
            return _error_response("assess_trace", "INCOMPARABLE", source_refs)
        a_wire = alarm_item.get("wire_identity") if isinstance(alarm_item.get("wire_identity"), Mapping) else {}
        a_alarm = alarm_item.get("alarm") if isinstance(alarm_item.get("alarm"), Mapping) else {}
        raw_metric = a_wire.get("metric") or a_alarm.get("metric")
        if isinstance(raw_metric, str) and raw_metric:
            alarm_metric = raw_metric

    # Assemble bounded in-memory trace input (without reading raw/).
    trace_payload: Dict[str, Any] = dict(t_item)
    art_data = t_art.get("data") if isinstance(t_art.get("data"), Mapping) else {}
    if "summary" not in trace_payload and isinstance(art_data.get("summary"), Mapping):
        trace_payload["summary"] = art_data["summary"]
    if "exceptions" not in trace_payload and isinstance(art_data.get("exceptions"), list):
        trace_payload["exceptions"] = art_data["exceptions"]

    assessment = assess_trace_sample(c_item, trace_payload, alarm_metric=alarm_metric)
    result = {
        "schema_version": 2,
        "command": "analyze",
        "analysis": "assess_trace",
        "status": "SUCCESS",
        "source_refs": source_refs,
        "sample_assessment": assessment["sample_assessment"],
        "reasons": list(assessment["reasons"]),
        "trace_duration": assessment["trace_duration"],
        "unit": "ms",
        "candidate_p50": assessment["candidate_p50"],
        "candidate_p95": assessment["candidate_p95"],
        "candidate_p99": assessment["candidate_p99"],
        "duration_position": assessment["duration_position"],
        "trace_error_signal": assessment["trace_error_signal"],
        "trace_exception_signal_types": list(assessment["trace_exception_signal_types"]),
        "alarm_context": list(assessment["alarm_context"]),
        "actual_request_count": 0,
    }
    return _check_output_budget(result, "assess_trace")


def run_local_analysis(data_root: Path, options: Mapping[str, Any]) -> Dict[str, Any]:
    analysis = options.get("analysis")
    # --- v1.5 Track A ---
    if analysis in ("summarize_call_tree", "diff_call_trees", "compare_instances"):
        from .call_tree_analytics import analyze
        return analyze(data_root, options)
    # --- v1.5 Track B ---
    if analysis in CONFIG_ANALYSES:
        from .config_analytics import analyze_config
        return analyze_config(data_root, options)
    if analysis == "compare_windows":
        return analyze_compare_windows(
            data_root,
            before_ref=str(options["before"]),
            incident_ref=str(options["incident"]),
        )
    if analysis == "assess_trace":
        return analyze_assess_trace(
            data_root,
            candidate_ref=str(options["candidate"]),
            trace_ref=str(options["trace"]),
            alarm_ref=options.get("alarm"),
        )
    return _error_response(str(analysis or "unknown"), "INCOMPARABLE")
