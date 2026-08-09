from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

from . import __version__
from .config import Config
from .refs import EvidenceRef, EvidenceRefError


class LocalNavigationError(ValueError):
    def __init__(self, reason_code: str, message: str):
        super().__init__(message)
        self.reason_code = reason_code


def recent_runs(data_root: Path, *, limit: int = 20) -> Dict[str, Any]:
    if limit < 1 or limit > 1000:
        raise LocalNavigationError("INVALID_LIMIT", "limit must be between 1 and 1000")
    index_path = Path(data_root) / "runs.jsonl"
    warnings: List[Dict[str, Any]] = []
    entries: List[Dict[str, Any]] = []
    if not index_path.exists():
        warnings.extend(_unindexed_run_warnings(Path(data_root), set()))
        return _local_result("run recent", runs=[], warnings=warnings)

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
        try:
            entries.append(_recent_entry(Path(data_root), entry, warnings))
        except LocalNavigationError:
            warnings.append({"reason_code": "UNSAFE_INDEX_RUN_REF", "line": line_number})

    warnings.extend(_unindexed_run_warnings(Path(data_root), {entry["run_id"] for entry in entries}))
    return _local_result("run recent", runs=list(reversed(entries[-limit:])), warnings=warnings)


def show_run(data_root: Path, run_id: str) -> Dict[str, Any]:
    run_path = _safe_run_path(data_root, run_id)
    manifest_path = run_path / "manifest.json"
    if not manifest_path.is_file():
        raise LocalNavigationError("RUN_NOT_FOUND", f"Run manifest not found: {run_id}")
    manifest = _read_object(manifest_path, "MALFORMED_MANIFEST")
    warnings: List[Dict[str, Any]] = []
    artifacts: List[Dict[str, Any]] = []
    for declaration in _artifact_declarations(manifest):
        evidence_path = _declared_artifact_path(run_path, declaration)
        summary = {
            "name": declaration.get("kind") or evidence_path.stem,
            "status": declaration.get("status", "UNKNOWN"),
            "evidence_ref": str(evidence_path.relative_to(run_path)),
        }
        if not evidence_path.is_file():
            summary["available"] = False
            warnings.append({"reason_code": "MISSING_DECLARED_ARTIFACT", "evidence_ref": summary["evidence_ref"]})
        else:
            summary["available"] = True
            try:
                artifact = _read_object(evidence_path, "MALFORMED_ARTIFACT")
            except LocalNavigationError as exc:
                summary["read_error"] = exc.reason_code
                warnings.append({"reason_code": exc.reason_code, "evidence_ref": summary["evidence_ref"]})
            else:
                items = _artifact_items(artifact)
                summary["item_count"] = len(items)
                if artifact.get("status") and artifact.get("status") != summary["status"]:
                    warnings.append({
                        "reason_code": "ARTIFACT_STATUS_MISMATCH",
                        "evidence_ref": summary["evidence_ref"],
                        "manifest_status": summary["status"],
                        "artifact_status": artifact.get("status"),
                    })
                summary["status"] = artifact.get("status", summary["status"])
        artifacts.append(summary)

    coverage_ref = manifest.get("coverage_ref")
    if coverage_ref and not (run_path / str(coverage_ref)).is_file():
        warnings.append({"reason_code": "MISSING_COVERAGE", "coverage_ref": coverage_ref})
    return {
        "schema_version": 1,
        "command": "run show",
        "status": "SUCCESS",
        "run": {
            "run_id": manifest.get("run_id", run_id),
            "run_type": manifest.get("run_type"),
            "command": manifest.get("command"),
            "overall": manifest.get("overall", "UNKNOWN"),
            "source": manifest.get("source"),
            "action": manifest.get("action"),
            "time_context": manifest.get("time_context"),
            "live_request_count": manifest.get("live_request_count", 0),
            "manifest_path": str(manifest_path),
            "coverage_path": str(run_path / str(coverage_ref)) if coverage_ref else None,
        },
        "artifacts": artifacts,
        "warnings": warnings,
        "actual_request_count": 0,
    }


def show_item(data_root: Path, typed_ref: str) -> Dict[str, Any]:
    ref, item, artifact, evidence_ref, manifest = resolve_item(data_root, typed_ref)
    return {
        "schema_version": 1,
        "command": "item show",
        "status": "SUCCESS",
        "ref": str(ref),
        "item": {
            "run_id": ref.run_id,
            "item_ref": ref.item_ref,
            "kind": item.get("item_type") or item.get("kind"),
            "display_name": _display_name(item),
            "summary": _stable_summary(item),
            "identity": _redact_secrets(item.get("identity", {})),
            "wire_identity": _redact_secrets(item.get("wire_identity", {})),
            "source_lineage": _source_lineage(item, artifact, manifest, ref),
            "time_context": item.get("time_context") or artifact.get("time_context"),
            "available_actions": item.get("available_actions", []),
            "action_contracts": _redact_secrets(item.get("action_contracts", [])),
            "action_blockers": _redact_secrets(item.get("action_blockers", [])),
            "navigation": _navigation(item),
            "evidence_ref": evidence_ref,
        },
        "actual_request_count": 0,
    }


def can_item(data_root: Path, typed_ref: str) -> Dict[str, Any]:
    ref, item, _artifact, _evidence_ref, _manifest = resolve_item(data_root, typed_ref)
    contracts = {
        value.get("action"): value
        for value in item.get("action_contracts", [])
        if isinstance(value, dict) and isinstance(value.get("action"), str)
    }
    can: List[Dict[str, Any]] = []
    for action in item.get("available_actions", []):
        if not isinstance(action, str):
            continue
        contract = contracts.get(action, {})
        projected = {
            "action": action,
            "surface": contract.get("surface", "UNKNOWN"),
            "logical_request_budget": contract.get("logical_request_budget"),
            "input": {"from": str(ref)},
        }
        if not contract:
            projected["contract_status"] = "LEGACY_UNDECLARED"
        can.append(projected)
    blocked = []
    for value in item.get("action_blockers", []):
        if not isinstance(value, dict):
            continue
        blocker = _redact_secrets(dict(value))
        blocker["input"] = {"from": str(ref)}
        blocked.append(blocker)
    return {
        "schema_version": 1,
        "command": "can",
        "status": "SUCCESS",
        "ref": str(ref),
        "can": can,
        "blocked": blocked,
        "actual_request_count": 0,
    }


def local_status(config: Config) -> Dict[str, Any]:
    root = config.data_root
    runs_dir = root / "runs"
    inflight_dir = root / ".inflight"
    run_ids = sorted(path.name for path in runs_dir.iterdir() if path.is_dir()) if runs_dir.is_dir() else []
    inflight = sorted(path for path in inflight_dir.iterdir() if path.is_dir()) if inflight_dir.is_dir() else []
    stale = [path.name for path in inflight if _inflight_is_stale(path)]
    recent = recent_runs(root, limit=1)["runs"] if (root / "runs.jsonl").exists() else []
    research_path = Path(__file__).resolve().parents[2] / "research" / "generated" / "research-index.json"
    research: Dict[str, Any] = {"path": str(research_path), "available": research_path.is_file()}
    if research_path.is_file():
        try:
            index = _read_object(research_path, "MALFORMED_RESEARCH_INDEX")
            research.update({"health": index.get("health"), "summary": index.get("summary")})
        except LocalNavigationError as exc:
            research["reason_code"] = exc.reason_code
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
        "research_index": research,
        "actual_request_count": 0,
    }


def resolve_item(data_root: Path, typed_ref: str) -> Tuple[EvidenceRef, Dict[str, Any], Dict[str, Any], str, Dict[str, Any]]:
    try:
        ref = EvidenceRef.parse(typed_ref)
    except EvidenceRefError as exc:
        raise LocalNavigationError(exc.reason_code, str(exc)) from exc
    run_path = _safe_run_path(data_root, ref.run_id)
    manifest_path = run_path / "manifest.json"
    if not manifest_path.is_file():
        raise LocalNavigationError("RUN_NOT_FOUND", f"Run manifest not found: {ref.run_id}")
    manifest = _read_object(manifest_path, "MALFORMED_MANIFEST")
    matches: List[Tuple[Dict[str, Any], Dict[str, Any], str]] = []
    for declaration in _artifact_declarations(manifest):
        path = _declared_artifact_path(run_path, declaration)
        if not path.is_file():
            continue
        artifact = _read_object(path, "MALFORMED_ARTIFACT")
        for item in _artifact_items(artifact):
            if item.get("item_ref") == ref.item_ref:
                matches.append((item, artifact, str(path.relative_to(run_path))))
    if not matches:
        raise LocalNavigationError("ITEM_NOT_FOUND", f"Item not found in declared Run artifacts: {ref}")
    if len(matches) > 1:
        raise LocalNavigationError("AMBIGUOUS_ITEM_REF", f"Item ref occurs in multiple declared artifacts: {ref}")
    item, artifact, evidence_ref = matches[0]
    return ref, item, artifact, evidence_ref, manifest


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
        "manifest_path": str(actual_manifest_path),
        "available": run_path.is_dir(),
    }
    if indexed_manifest_path and str(indexed_manifest_path) != str(actual_manifest_path):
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


def _declared_artifact_path(run_path: Path, declaration: Mapping[str, Any]) -> Path:
    rel = Path(str(declaration["path"]))
    if rel.is_absolute() or ".." in rel.parts or not rel.parts or rel.parts[0] != "evidence":
        raise LocalNavigationError("UNSAFE_ARTIFACT_REF", f"Unsafe declared artifact path: {rel}")
    candidate = run_path / rel
    resolved_root = run_path.resolve()
    resolved = candidate.resolve()
    if resolved != resolved_root and resolved_root not in resolved.parents:
        raise LocalNavigationError("UNSAFE_ARTIFACT_REF", f"Declared artifact escapes Run: {rel}")
    return candidate


def _artifact_items(artifact: Mapping[str, Any]) -> List[Dict[str, Any]]:
    data = artifact.get("data", {})
    if isinstance(data, dict) and isinstance(data.get("items"), list):
        return [dict(item) for item in data["items"] if isinstance(item, dict)]
    return []


def _read_object(path: Path, reason_code: str) -> Dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise LocalNavigationError(reason_code, f"Cannot read JSON object: {path}") from exc
    if not isinstance(value, dict):
        raise LocalNavigationError(reason_code, f"Expected JSON object: {path}")
    return value


def _display_name(item: Mapping[str, Any]) -> Optional[str]:
    for key in ("name", "display_name", "title", "action_name", "application_name"):
        value = item.get(key)
        if isinstance(value, (str, int, float)) and str(value):
            return str(value)
    return None


def _stable_summary(item: Mapping[str, Any]) -> Dict[str, Any]:
    summary: Dict[str, Any] = {}
    for key in ("semantic_kind", "metrics", "scope", "source", "status", "signal_type"):
        if key in item:
            summary[key] = _redact_secrets(item[key])
    return summary


def _source_lineage(item: Mapping[str, Any], artifact: Mapping[str, Any], manifest: Mapping[str, Any], ref: EvidenceRef) -> Dict[str, Any]:
    lineage = {
        "declaring_run_id": ref.run_id,
        "item_source_run_id": item.get("source_run_id"),
        "source_item_ref": item.get("source_item_ref"),
        "source_refs": item.get("source_refs", []),
    }
    source = artifact.get("source")
    if isinstance(source, dict):
        lineage["artifact_source"] = _redact_secrets(source)
    run_source = manifest.get("source")
    if isinstance(run_source, dict):
        lineage["run_source"] = _redact_secrets(run_source)
    return lineage


def _navigation(item: Mapping[str, Any]) -> Any:
    for key in ("navigation", "links", "url", "trace_detail_url"):
        if item.get(key):
            return _redact_secrets(item[key])
    return None


def _redact_secrets(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: _redact_secrets(child)
            for key, child in value.items()
            if not any(token in str(key).lower() for token in ("authorization", "cookie", "password", "secret", "token"))
        }
    if isinstance(value, list):
        return [_redact_secrets(child) for child in value]
    return value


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
    if pid <= 0:
        return True
    try:
        os.kill(pid, 0)
    except OSError:
        return True
    return False
