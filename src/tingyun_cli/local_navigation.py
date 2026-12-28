from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

from . import __version__, platform_compat
from .config import Config
from .item_catalog import (
    ItemCatalogError,
    catalog_run,
    declared_run_file_path,
    resolve_item as catalog_resolve_item,
)
from .projection import (
    bounded_projection,
    display_for_item,
    facts_for_item,
    navigation_for_item,
    sanitize_projection,
)
from .refs import EvidenceRef, EvidenceRefError
from .transitions import TRANSITION_CONTRACT_VERSION, evaluate_item_transitions


class LocalNavigationError(ValueError):
    def __init__(self, reason_code: str, message: str):
        super().__init__(message)
        self.reason_code = reason_code


def recent_runs(
    data_root: Path,
    *,
    limit: int = 20,
    run_type: Optional[str] = None,
    status: Optional[str] = None,
    since: Optional[str] = None,
) -> Dict[str, Any]:
    if limit < 1 or limit > 1000:
        raise LocalNavigationError("INVALID_LIMIT", "limit must be between 1 and 1000")
    index_path = Path(data_root) / "runs.jsonl"
    warnings: List[Dict[str, Any]] = []
    entries: List[Dict[str, Any]] = []
    indexed_run_ids = set()
    since_value = _parse_utc_timestamp(since, reason_code="INVALID_SINCE") if since else None
    if not index_path.exists():
        warnings.extend(_unindexed_run_warnings(Path(data_root), set()))
        return _local_result("run recent", runs=[], warnings=_recent_warnings(warnings))

    for line_number, line in enumerate(index_path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
        if not line.strip():
            continue
        try:
            entry = json.loads(line)
        except (json.JSONDecodeError, UnicodeDecodeError):
            warnings.append({"reason_code": "MALFORMED_INDEX_ENTRY", "line": line_number})
            continue
        if not isinstance(entry, dict) or not isinstance(entry.get("run_id"), str):
            warnings.append({"reason_code": "MALFORMED_INDEX_ENTRY", "line": line_number})
            continue
        indexed_run_ids.add(entry["run_id"])
        if run_type and entry.get("run_type") != run_type:
            continue
        if status and entry.get("status") != status:
            continue
        if since_value is not None:
            try:
                entry_timestamp = _parse_utc_timestamp(
                    entry.get("timestamp"), reason_code="MALFORMED_INDEX_TIMESTAMP"
                )
            except LocalNavigationError:
                warnings.append(
                    {"reason_code": "MALFORMED_INDEX_TIMESTAMP", "line": line_number}
                )
                continue
            if entry_timestamp < since_value:
                continue
        try:
            entries.append(_recent_entry(Path(data_root), entry, warnings))
        except LocalNavigationError:
            warnings.append({"reason_code": "UNSAFE_INDEX_RUN_REF", "line": line_number})

    warnings.extend(_unindexed_run_warnings(Path(data_root), indexed_run_ids))
    return _local_result("run recent", runs=list(reversed(entries[-limit:])), warnings=_recent_warnings(warnings))


def _recent_warnings(warnings):
    for code in ("INDEX_PATH_MISMATCH", "UNINDEXED_RUN_DIRECTORY"):
        matches = [w for w in warnings if w["reason_code"] == code]
        if len(matches) > 1:
            warnings = [w for w in warnings if w["reason_code"] != code]
            warnings.append({"reason_code": code, "count": len(matches), "examples": matches[:5]})
    return warnings


def show_run(data_root: Path, run_id: str, *, item_preview: int = 3, offset: int = 0, sort: str = "default") -> Dict[str, Any]:
    try:
        catalog = catalog_run(data_root, run_id, preview_limit=item_preview, offset=offset, sort=sort)
    except ItemCatalogError as exc:
        raise LocalNavigationError(exc.reason_code, str(exc)) from exc
    run_path = catalog["run_path"]
    manifest_path = catalog["manifest_path"]
    manifest = catalog["manifest"]
    warnings = catalog["warnings"]

    coverage_ref = manifest.get("coverage_ref")
    coverage_path = None
    if coverage_ref is not None:
        try:
            coverage_path = declared_run_file_path(
                run_path, coverage_ref, reason_code="UNSAFE_COVERAGE_REF"
            )
        except ItemCatalogError as exc:
            raise LocalNavigationError(exc.reason_code, str(exc)) from exc
        if not coverage_path.is_file():
            warnings.append({"reason_code": "MISSING_COVERAGE", "coverage_ref": coverage_ref})
    return sanitize_projection({
        "schema_version": 2,
        "command": "run show",
        "status": "SUCCESS",
        "run": {
            "run_id": manifest.get("run_id", run_id),
            "run_type": manifest.get("run_type"),
            "command": manifest.get("command"),
            "overall": manifest.get("overall", "UNKNOWN"),
            "created_at": manifest.get("created_at") or _indexed_run_timestamp(
                Path(data_root), run_id
            ),
            "source": bounded_projection(manifest.get("source")),
            "action": bounded_projection(manifest.get("action")),
            "time_context": bounded_projection(manifest.get("time_context")),
            "requested_time_context": bounded_projection(
                manifest.get("requested_time_context") or manifest.get("time_context")
            ),
            "live_request_count": manifest.get("live_request_count", 0),
            "manifest_path": manifest_path.as_posix(),
            "coverage_path": coverage_path.as_posix() if coverage_path else None,
        },
        "runtime_version": __version__,
        "transition_contract_version": TRANSITION_CONTRACT_VERSION,
        "offset": offset, "sort": sort,
        "artifacts": catalog["artifacts"],
        "warnings": warnings,
        "actual_request_count": 0,
    })


def show_item(data_root: Path, typed_ref: str, *, with_transitions: bool = False) -> Dict[str, Any]:
    ref, item, artifact, evidence_ref, manifest = resolve_item(data_root, typed_ref)
    projection = evaluate_item_transitions(item, str(ref))
    if not with_transitions:
        projection = {
            "transition_policy": projection["transition_policy"],
            "available_transition_ids": [row["transition_id"] for row in projection["transitions"]],
            "blocked_transition_count": len(projection["blocked_transitions"]),
        }
    identity = dict(item.get("wire_identity") or {})
    if isinstance(identity.get("eventItems"), list):
        identity["eventItems"] = {"count": len(identity["eventItems"])}
    requested_time_context = (
        item.get("requested_time_context")
        or artifact.get("requested_time_context")
        or item.get("time_context")
        or artifact.get("time_context")
    )
    return sanitize_projection({
        "schema_version": 2,
        "command": "item show",
        "status": "SUCCESS",
        "ref": str(ref),
        "kind": item.get("kind") or item.get("item_type"),
        "identity": bounded_projection(identity),
        "display": display_for_item(item),
        "facts": facts_for_item(item),
        "lineage": bounded_projection(_source_lineage(item, artifact, manifest, ref)),
        "requested_time_context": bounded_projection(requested_time_context),
        "observed_time": bounded_projection(_observed_time(item)),
        # Compatibility alias for pre-v2 consumers. It always means the requested window.
        "time_context": bounded_projection(requested_time_context),
        "navigation": bounded_projection(_navigation(item)),
        "evidence_ref": evidence_ref,
        "runtime_version": __version__,
        "transition_contract_version": TRANSITION_CONTRACT_VERSION,
        **projection,
        "actual_request_count": 0,
    })


def can_item(data_root: Path, typed_ref: str) -> Dict[str, Any]:
    ref, item, _artifact, _evidence_ref, _manifest = resolve_item(data_root, typed_ref)
    projection = evaluate_item_transitions(item, str(ref))
    return sanitize_projection({
        "schema_version": 2,
        "command": "can",
        "status": "SUCCESS",
        "ref": str(ref),
        "runtime_version": __version__,
        "transition_contract_version": TRANSITION_CONTRACT_VERSION,
        **projection,
        "actual_request_count": 0,
    })


def local_status(config: Config) -> Dict[str, Any]:
    root = config.data_root
    runs_dir = root / "runs"
    inflight_dir = root / ".inflight"
    run_ids = sorted(path.name for path in runs_dir.iterdir() if path.is_dir()) if runs_dir.is_dir() else []
    inflight = sorted(path for path in inflight_dir.iterdir() if path.is_dir()) if inflight_dir.is_dir() else []
    stale = [path.name for path in inflight if _inflight_is_stale(path)]
    recent = recent_runs(root, limit=1)["runs"] if (root / "runs.jsonl").exists() else []
    return {
        "schema_version": 1,
        "command": "status",
        "status": "SUCCESS",
        "runtime_version": __version__,
        "base_url": "CONFIGURED" if config.base_url else "NOT_CONFIGURED",
        "auth": "CONFIGURED" if config.auth_value else "NOT_CONFIGURED",
        "data_root": {
            "path": str(root),
            "exists": root.exists(),
            "readable": os.access(root, os.R_OK) if root.exists() else False,
            "writable": _path_is_writable(root),
        },
        "runs": {"count": len(run_ids), "recent": recent[0] if recent else None},
        "inflight": {"count": len(inflight), "stale_count": len(stale), "stale_run_ids": stale},
        "actual_request_count": 0,
    }


def resolve_item(data_root: Path, typed_ref: str) -> Tuple[EvidenceRef, Dict[str, Any], Dict[str, Any], str, Dict[str, Any]]:
    try:
        resolved = catalog_resolve_item(data_root, typed_ref)
    except ItemCatalogError as exc:
        raise LocalNavigationError(exc.reason_code, str(exc)) from exc
    return (
        resolved.ref,
        resolved.item,
        resolved.artifact,
        resolved.evidence_ref,
        resolved.manifest,
    )


def _recent_entry(data_root: Path, entry: Mapping[str, Any], warnings: List[Dict[str, Any]]) -> Dict[str, Any]:
    run_id = str(entry["run_id"])
    run_path = _safe_run_path(data_root, run_id)
    actual_manifest_path = run_path / "manifest.json"
    indexed_manifest_path = entry.get("manifest_path")
    result = {
        "run_id": run_id,
        "command": entry.get("command"),
        "run_type": entry.get("run_type"),
        "overall": entry.get("status"),
        "timestamp": entry.get("timestamp"),
        "source": _compact({"run_id": entry.get("source_run_id"), "item_ref": entry.get("source_item_ref")}),
        "action": entry.get("requested_action"),
        "live_request_count": entry.get("live_request_count", 0),
        "manifest_path": actual_manifest_path.as_posix(),
        "available": run_path.is_dir(),
    }
    # Older Windows indexes used native separators. Both spellings identify this path.
    if indexed_manifest_path and str(indexed_manifest_path) not in (str(actual_manifest_path), actual_manifest_path.as_posix()):
        result["index_manifest_path"] = indexed_manifest_path
        warnings.append({"reason_code": "INDEX_PATH_MISMATCH", "run_id": run_id})
    manifest_path = run_path / "manifest.json"
    if not run_path.is_dir():
        warnings.append({"reason_code": "MISSING_RUN_DIRECTORY", "run_id": run_id})
    elif manifest_path.is_file():
        try:
            manifest = _read_object(manifest_path, "MALFORMED_MANIFEST")
        except LocalNavigationError:
            warnings.append({"reason_code": "MALFORMED_MANIFEST", "run_id": run_id})
        else:
            declarations = _artifact_declarations(manifest)
            result["artifact_summary"] = {
                "count": len(declarations),
                "statuses": _status_counts(declarations),
            }
            result["overall"] = manifest.get("overall", result["overall"])
    else:
        warnings.append({"reason_code": "MISSING_MANIFEST", "run_id": run_id})
    return result


def _indexed_run_timestamp(data_root: Path, run_id: str) -> Any:
    index_path = data_root / "runs.jsonl"
    if not index_path.is_file():
        return None
    for line in reversed(index_path.read_text(encoding="utf-8").splitlines()):
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(entry, Mapping) and entry.get("run_id") == run_id:
            return entry.get("timestamp")
    return None


def _safe_run_path(data_root: Path, run_id: str) -> Path:
    try:
        EvidenceRef(run_id, "item-placeholder")
    except EvidenceRefError as exc:
        raise LocalNavigationError(exc.reason_code, str(exc)) from exc
    runs_root = (Path(data_root) / "runs").resolve()
    candidate = Path(data_root) / "runs" / run_id
    resolved = candidate.resolve()
    if resolved != runs_root and runs_root not in resolved.parents:
        raise LocalNavigationError("UNSAFE_RUN_REF", f"Run path escapes data root: {run_id}")
    return candidate


def _artifact_declarations(manifest: Mapping[str, Any]) -> List[Dict[str, Any]]:
    values = manifest.get("artifacts", [])
    return [dict(value) for value in values if isinstance(value, dict) and isinstance(value.get("path"), str)] if isinstance(values, list) else []


def _read_object(path: Path, reason_code: str) -> Dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise LocalNavigationError(reason_code, f"Cannot read JSON object: {path}") from exc
    if not isinstance(value, dict):
        raise LocalNavigationError(reason_code, f"Expected JSON object: {path}")
    return value


def _source_lineage(item: Mapping[str, Any], artifact: Mapping[str, Any], manifest: Mapping[str, Any], ref: EvidenceRef) -> Dict[str, Any]:
    lineage = {
        "declaring_run_id": ref.run_id,
        "item_source_run_id": item.get("source_run_id"),
        "source_item_ref": item.get("source_item_ref"),
        "source_refs": item.get("source_refs", []),
    }
    if isinstance(item.get("trace_sample"), Mapping):
        lineage["trace_sample"] = dict(item["trace_sample"])
    source = artifact.get("source")
    if isinstance(source, dict):
        lineage["artifact_source"] = source
    run_source = manifest.get("source")
    if isinstance(run_source, dict):
        lineage["run_source"] = run_source
    return lineage


def _observed_time(item: Mapping[str, Any]) -> Any:
    observed = item.get("observed_time")
    if observed not in (None, {}):
        return observed
    trace_sample = item.get("trace_sample")
    if isinstance(trace_sample, Mapping) and trace_sample.get("observed_time") not in (None, {}):
        return trace_sample["observed_time"]
    identity = item.get("wire_identity")
    if isinstance(identity, Mapping):
        for field in ("queryTimestamp", "timestampTrace"):
            if identity.get(field) not in (None, ""):
                return {"timestamp_epoch_ms": identity[field]}
    return None


def _navigation(item: Mapping[str, Any]) -> Any:
    return navigation_for_item(item)


def _status_counts(declarations: Iterable[Mapping[str, Any]]) -> Dict[str, int]:
    counts: Dict[str, int] = {}
    for declaration in declarations:
        status = str(declaration.get("status", "UNKNOWN"))
        counts[status] = counts.get(status, 0) + 1
    return counts


def _unindexed_run_warnings(data_root: Path, indexed_run_ids: set) -> List[Dict[str, Any]]:
    runs_dir = data_root / "runs"
    if not runs_dir.is_dir():
        return []
    return [
        {"reason_code": "UNINDEXED_RUN_DIRECTORY", "run_id": path.name}
        for path in sorted(runs_dir.iterdir())
        if path.is_dir() and path.name not in indexed_run_ids
    ]


def _compact(value: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    result = {key: child for key, child in value.items() if child is not None}
    return result or None


def _local_result(command: str, **values: Any) -> Dict[str, Any]:
    return {"schema_version": 1, "command": command, "status": "SUCCESS", **values, "actual_request_count": 0}


def _path_is_writable(path: Path) -> bool:
    current = path
    while not current.exists() and current != current.parent:
        current = current.parent
    return current.exists() and os.access(current, os.W_OK)


def _inflight_is_stale(path: Path) -> bool:
    meta_path = path / "run-meta.json"
    if not meta_path.is_file():
        return True
    try:
        meta = _read_object(meta_path, "MALFORMED_RUN_META")
        pid = int(meta.get("pid", 0))
    except (LocalNavigationError, TypeError, ValueError):
        return True
    return not platform_compat.pid_is_alive(pid)


def _parse_utc_timestamp(value: Any, *, reason_code: str) -> datetime:
    if not isinstance(value, str):
        raise LocalNavigationError(reason_code, "timestamp must be an ISO-8601 UTC string")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise LocalNavigationError(reason_code, f"invalid ISO-8601 timestamp: {value}") from exc
    if parsed.tzinfo is None:
        raise LocalNavigationError(reason_code, "timestamp must include a UTC offset")
    return parsed.astimezone(timezone.utc)
