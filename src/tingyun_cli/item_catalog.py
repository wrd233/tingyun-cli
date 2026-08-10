from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Mapping, Tuple

from .projection import bounded_projection, display_for_item
from .refs import EvidenceRef, EvidenceRefError
from .transitions import evaluate_item_transitions


class ItemCatalogError(ValueError):
    def __init__(self, reason_code: str, message: str):
        super().__init__(message)
        self.reason_code = reason_code


@dataclass(frozen=True)
class ResolvedItem:
    ref: EvidenceRef
    item: Dict[str, Any]
    artifact: Dict[str, Any]
    evidence_ref: str
    manifest: Dict[str, Any]


def catalog_run(data_root: Path, run_id: str, *, preview_limit: int = 3) -> Dict[str, Any]:
    if preview_limit < 0 or preview_limit > 10:
        raise ItemCatalogError("INVALID_ITEM_PREVIEW", "item preview must be between 0 and 10")
    run_path = safe_run_path(data_root, run_id)
    manifest_path = run_path / "manifest.json"
    if not manifest_path.is_file():
        raise ItemCatalogError("RUN_NOT_FOUND", f"Run manifest not found: {run_id}")
    manifest = read_object(manifest_path, "MALFORMED_MANIFEST")
    validate_manifest_run_id(manifest, run_id)
    warnings: List[Dict[str, Any]] = []
    artifacts: List[Dict[str, Any]] = []
    for declaration in artifact_declarations(manifest):
        evidence_path = declared_artifact_path(run_path, declaration)
        evidence_ref = str(evidence_path.relative_to(run_path))
        summary: Dict[str, Any] = {
            "name": declaration.get("kind") or evidence_path.stem,
            "status": declaration.get("status", "UNKNOWN"),
            "evidence_ref": evidence_ref,
        }
        if not evidence_path.is_file():
            summary["available"] = False
            warnings.append(
                {"reason_code": "MISSING_DECLARED_ARTIFACT", "evidence_ref": evidence_ref}
            )
        else:
            summary["available"] = True
            try:
                artifact = read_object(evidence_path, "MALFORMED_ARTIFACT")
            except ItemCatalogError as exc:
                summary["read_error"] = exc.reason_code
                warnings.append({"reason_code": exc.reason_code, "evidence_ref": evidence_ref})
            else:
                items = artifact_items(artifact)
                summary["item_count"] = len(items)
                preview = []
                for item in items:
                    if len(preview) >= preview_limit:
                        break
                    if not isinstance(item.get("item_ref"), str):
                        continue
                    try:
                        ref = EvidenceRef(run_id, str(item["item_ref"]))
                    except EvidenceRefError:
                        warnings.append(
                            {
                                "reason_code": "MALFORMED_ITEM_REF",
                                "evidence_ref": evidence_ref,
                            }
                        )
                        continue
                    preview.append(item_header(item, ref))
                summary["preview"] = preview
                if artifact.get("status") and artifact.get("status") != summary["status"]:
                    warnings.append(
                        {
                            "reason_code": "ARTIFACT_STATUS_MISMATCH",
                            "evidence_ref": evidence_ref,
                            "manifest_status": summary["status"],
                            "artifact_status": artifact.get("status"),
                        }
                    )
                summary["status"] = artifact.get("status", summary["status"])
        artifacts.append(summary)
    return {
        "run_path": run_path,
        "manifest_path": manifest_path,
        "manifest": manifest,
        "artifacts": artifacts,
        "warnings": warnings,
    }


def resolve_item(data_root: Path, typed_ref: str) -> ResolvedItem:
    try:
        ref = EvidenceRef.parse(typed_ref)
    except EvidenceRefError as exc:
        raise ItemCatalogError(exc.reason_code, str(exc)) from exc
    run_path = safe_run_path(data_root, ref.run_id)
    manifest_path = run_path / "manifest.json"
    if not manifest_path.is_file():
        raise ItemCatalogError("RUN_NOT_FOUND", f"Run manifest not found: {ref.run_id}")
    manifest = read_object(manifest_path, "MALFORMED_MANIFEST")
    validate_manifest_run_id(manifest, ref.run_id)
    matches: List[Tuple[Dict[str, Any], Dict[str, Any], str]] = []
    for declaration in artifact_declarations(manifest):
        path = declared_artifact_path(run_path, declaration)
        if not path.is_file():
            continue
        artifact = read_object(path, "MALFORMED_ARTIFACT")
        for item in artifact_items(artifact):
            if item.get("item_ref") == ref.item_ref:
                matches.append((item, artifact, str(path.relative_to(run_path))))
    if not matches:
        raise ItemCatalogError(
            "ITEM_NOT_FOUND", f"Item not found in declared Run artifacts: {ref}"
        )
    if len(matches) > 1:
        artifact_refs = [match[2] for match in matches]
        raise ItemCatalogError(
            "AMBIGUOUS_ITEM_REF",
            f"Item ref occurs in multiple declared artifacts: {ref}; artifacts={artifact_refs}",
        )
    item, artifact, evidence_ref = matches[0]
    return ResolvedItem(ref, item, artifact, evidence_ref, manifest)


def item_header(item: Mapping[str, Any], ref: EvidenceRef) -> Dict[str, Any]:
    projection = evaluate_item_transitions(item, str(ref))
    kind = item.get("kind") or item.get("item_type")
    header = {
        "ref": str(ref),
        "kind": kind,
        "display": display_for_item(item),
        "transition_policy": projection["transition_policy"],
        "transition_ids": [row["transition_id"] for row in projection["transitions"]],
    }
    if kind in {
        "trace",
        "trace_locate",
        "trace_tree_node",
        "trace_sql",
        "trace_snapshot_span",
        "trace_exception",
        "trace_stack",
        "trace_logs",
    }:
        header["identity"] = bounded_projection(item.get("wire_identity", {}))
    for field in ("observed_time", "trace_sample"):
        if item.get(field) not in (None, {}):
            header[field] = bounded_projection(item[field])
    return header


def safe_run_path(data_root: Path, run_id: str) -> Path:
    try:
        EvidenceRef(run_id, "item-placeholder")
    except EvidenceRefError as exc:
        raise ItemCatalogError(exc.reason_code, str(exc)) from exc
    runs_root = (Path(data_root) / "runs").resolve()
    candidate = Path(data_root) / "runs" / run_id
    resolved = candidate.resolve()
    if resolved != runs_root and runs_root not in resolved.parents:
        raise ItemCatalogError("UNSAFE_RUN_REF", f"Run path escapes data root: {run_id}")
    return candidate


def artifact_declarations(manifest: Mapping[str, Any]) -> List[Dict[str, Any]]:
    values = manifest.get("artifacts", [])
    if not isinstance(values, list):
        return []
    return [
        dict(value)
        for value in values
        if isinstance(value, dict) and isinstance(value.get("path"), str)
    ]


def validate_manifest_run_id(manifest: Mapping[str, Any], requested_run_id: str) -> None:
    declared = manifest.get("run_id")
    if declared not in (None, requested_run_id):
        raise ItemCatalogError(
            "RUN_ID_MISMATCH",
            f"Run manifest identity does not match requested Run: {requested_run_id}",
        )


def declared_artifact_path(run_path: Path, declaration: Mapping[str, Any]) -> Path:
    rel = Path(str(declaration["path"]))
    if rel.is_absolute() or ".." in rel.parts or not rel.parts or rel.parts[0] != "evidence":
        raise ItemCatalogError("UNSAFE_ARTIFACT_REF", f"Unsafe declared artifact path: {rel}")
    candidate = run_path / rel
    resolved_root = run_path.resolve()
    resolved = candidate.resolve()
    if resolved != resolved_root and resolved_root not in resolved.parents:
        raise ItemCatalogError("UNSAFE_ARTIFACT_REF", f"Declared artifact escapes Run: {rel}")
    return candidate


def declared_run_file_path(run_path: Path, value: Any, *, reason_code: str) -> Path:
    """Resolve one Manifest-declared Run file without permitting path escape."""
    if not isinstance(value, str) or not value:
        raise ItemCatalogError(reason_code, "Declared Run file reference must be relative")
    rel = Path(value)
    if rel.is_absolute() or ".." in rel.parts:
        raise ItemCatalogError(reason_code, "Declared Run file reference must stay within Run")
    candidate = run_path / rel
    resolved_root = run_path.resolve()
    resolved = candidate.resolve()
    if resolved != resolved_root and resolved_root not in resolved.parents:
        raise ItemCatalogError(reason_code, "Declared Run file reference must stay within Run")
    return candidate


def artifact_items(artifact: Mapping[str, Any]) -> List[Dict[str, Any]]:
    data = artifact.get("data", {})
    if isinstance(data, dict) and isinstance(data.get("items"), list):
        return [dict(item) for item in data["items"] if isinstance(item, dict)]
    return []


def read_object(path: Path, reason_code: str) -> Dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ItemCatalogError(reason_code, f"Cannot read JSON object: {path}") from exc
    if not isinstance(value, dict):
        raise ItemCatalogError(reason_code, f"Expected JSON object: {path}")
    return value
