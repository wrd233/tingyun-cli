from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple
from .storage import RunStore
from .privacy import scrub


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
        sanitized = _sanitize(scrub(data), root=store.root, pseudonyms=pseudonyms)
        target = output_dir / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(sanitized, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    return {"schema_version": 1, "command": "sanitized_export", "status": "SUCCESS", "output_path": str(output_dir)}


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
