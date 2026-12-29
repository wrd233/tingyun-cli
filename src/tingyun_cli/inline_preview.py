"""Opt-in bounded inline preview attachment for finalized acquire receipts.

Reads strictly finalized Runs within hard artifact and decode-byte budgets,
builds a purpose-allowlisted preview (`top` or `single`), applies equal-strength
secret scrubbing and projection sanitization, and enforces the exact gateway
ASCII-escaped wire budget (<=2048 B extra, <=262144 B total) with graceful
degradation back to the unmodified receipt.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from .compact_views import analysis_options
from .item_catalog import (
    ItemCatalogError,
    SORT_FIELDS,
    _sort_value,
    artifact_declarations,
    artifact_items,
    declared_artifact_path,
    safe_run_path,
    validate_manifest_run_id,
)
from .privacy import scrub
from .projection import display_for_item, facts_for_item, sanitize_projection
from .refs import EvidenceRef, EvidenceRefError
from .transitions import evaluate_item_transitions


MAX_PREVIEW_ITEMS = 3
MAX_PREVIEW_ARTIFACTS = 16
MAX_PREVIEW_DECODE_BYTES = 4 * 1024 * 1024
MAX_PREVIEW_EXTRA_WIRE_BYTES = 2048
MAX_GATEWAY_WIRE_BYTES = 262144

_DEFAULT_SORT_UNITS = {
    "total_time_desc": "ms",
    "excl_time_desc": "ms",
    "response_desc": "ms",
    "error_rate_desc": "percent",
}


def _wire_length(obj: Any) -> int:
    """Measure exact bytes produced by Gateway Handler.reply (ASCII-escaped JSON)."""
    return len(json.dumps(obj, allow_nan=False).encode("utf-8"))


def _sort_metric_unit(item: Mapping[str, Any], sort: str) -> Optional[str]:
    if sort not in SORT_FIELDS or sort == "default":
        return None
    group, *keys = SORT_FIELDS[sort]
    fields = item.get(group)
    if isinstance(fields, Mapping):
        for key in keys:
            metric = fields.get(key)
            if isinstance(metric, Mapping):
                val = metric.get("value")
                if type(val) is int or (type(val) is float and math.isfinite(val)):
                    unit = metric.get("unit")
                    if isinstance(unit, str) and unit:
                        return unit
                    return _DEFAULT_SORT_UNITS.get(sort)
    return _DEFAULT_SORT_UNITS.get(sort)


def _preview_row(
    artifact_name: str,
    run_id: str,
    item: Mapping[str, Any],
    *,
    sort: str,
) -> Optional[Dict[str, Any]]:
    raw_ref = item.get("item_ref")
    if not isinstance(raw_ref, str) or not raw_ref:
        return None
    try:
        ref = EvidenceRef(run_id, raw_ref)
    except EvidenceRefError:
        return None
    kind = item.get("kind") or item.get("item_type")
    row: Dict[str, Any] = {
        "artifact": artifact_name,
        "ref": str(ref),
        "kind": str(kind) if kind else "unknown",
        "display": display_for_item(item),
    }
    if sort != "default":
        val = _sort_value(item, sort)
        if val != -math.inf and math.isfinite(val):
            row["sort_value"] = val
            unit = _sort_metric_unit(item, sort)
            if unit:
                row["unit"] = unit
    return row


def _read_bounded_json(path: Path, remaining_bytes: int) -> Tuple[Optional[Dict[str, Any]], int, bool, bool]:
    """Read regular non-symlink JSON within remaining_bytes.

    Returns `(parsed_dict, bytes_read, budget_exceeded, verified)`.
    """
    try:
        if path.is_symlink() or not path.is_file():
            return None, 0, False, False
        size = path.stat().st_size
        if size > remaining_bytes:
            return None, 0, True, True
        raw = path.read_bytes()
        if len(raw) > remaining_bytes:
            return None, 0, True, True
        parsed = json.loads(raw.decode("utf-8"))
        if not isinstance(parsed, dict):
            return None, len(raw), False, False
        return parsed, len(raw), False, True
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None, 0, False, False


def build_inline_preview(
    data_root: Path,
    run_id: str,
    *,
    mode: str = "top",
    sort: str = "default",
) -> Dict[str, Any]:
    """Build an unscrubbed purpose-allowlisted inline_preview object from a finalized Run."""
    next_hint = {"command": "run show", "run_id": run_id}
    if mode not in {"top", "single"} or sort not in SORT_FIELDS:
        return {"state": "NOT_VERIFIED", "sort": "default", "items": [], "omitted_count": 0, "next": next_hint}

    try:
        run_path = safe_run_path(data_root, run_id)
    except ItemCatalogError:
        return {"state": "NOT_VERIFIED", "sort": sort, "items": [], "omitted_count": 0, "next": next_hint}

    remaining = MAX_PREVIEW_DECODE_BYTES
    manifest_path = run_path / "manifest.json"
    manifest, used, over_budget, ok = _read_bounded_json(manifest_path, remaining)
    remaining -= used
    if over_budget:
        return {"state": "BUDGET", "sort": sort, "items": [], "omitted_count": 0, "next": next_hint}
    if not ok or manifest is None:
        return {"state": "NOT_VERIFIED", "sort": sort, "items": [], "omitted_count": 0, "next": next_hint}
    try:
        validate_manifest_run_id(manifest, run_id)
    except ItemCatalogError:
        return {"state": "NOT_VERIFIED", "sort": sort, "items": [], "omitted_count": 0, "next": next_hint}

    declarations = artifact_declarations(manifest)
    if len(declarations) > MAX_PREVIEW_ARTIFACTS:
        return {"state": "BUDGET", "sort": sort, "items": [], "omitted_count": 0, "next": next_hint}

    all_verified = True
    budget_exceeded = False
    total_eligible = 0
    kept_rows: List[Dict[str, Any]] = []
    single_candidate_item: Optional[Tuple[str, Dict[str, Any], Dict[str, Any]]] = None

    for decl in declarations:
        try:
            evidence_path = declared_artifact_path(run_path, decl)
        except ItemCatalogError:
            all_verified = False
            continue
        artifact, used, over, parsed_ok = _read_bounded_json(evidence_path, remaining)
        remaining -= used
        if over:
            budget_exceeded = True
            break
        if not parsed_ok or artifact is None:
            all_verified = False
            continue

        artifact_name = str(decl.get("kind") or evidence_path.stem)
        items = artifact_items(artifact)
        if sort != "default":
            items.sort(key=lambda item: _sort_value(item, sort), reverse=True)

        valid_pairs: List[Tuple[Dict[str, Any], Dict[str, Any]]] = []
        for item in items:
            row = _preview_row(artifact_name, run_id, item, sort=sort)
            if row is not None:
                valid_pairs.append((item, row))

        total_eligible += len(valid_pairs)
        if len(valid_pairs) == 1 and single_candidate_item is None:
            single_candidate_item = (artifact_name, valid_pairs[0][0], valid_pairs[0][1])

        slots = MAX_PREVIEW_ITEMS - len(kept_rows)
        if slots > 0:
            for _item, row in valid_pairs[:slots]:
                kept_rows.append(row)

    if budget_exceeded:
        return {
            "state": "BUDGET",
            "sort": sort,
            "items": [],
            "omitted_count": total_eligible,
            "next": next_hint,
        }

    if mode == "single":
        if not all_verified:
            return {
                "state": "NOT_VERIFIED",
                "sort": sort,
                "items": [],
                "omitted_count": total_eligible,
                "next": next_hint,
            }
        if total_eligible == 0:
            return {
                "state": "NO_ITEMS",
                "sort": sort,
                "items": [],
                "omitted_count": 0,
                "next": next_hint,
            }
        if total_eligible > 1 or single_candidate_item is None:
            return {
                "state": "MULTIPLE",
                "sort": sort,
                "items": kept_rows,
                "omitted_count": max(0, total_eligible - len(kept_rows)),
                "next": next_hint,
            }
        _art_name, raw_item, row = single_candidate_item
        enriched = dict(row)
        enriched["facts"] = facts_for_item(raw_item)
        transitions = evaluate_item_transitions(raw_item, row["ref"])
        enriched["available_transition_ids"] = [t["transition_id"] for t in transitions["transitions"]]
        return {
            "state": "OK",
            "sort": sort,
            "items": [enriched],
            "omitted_count": 0,
            "next": next_hint,
        }

    # mode == "top"
    if not all_verified and not kept_rows:
        state = "NOT_VERIFIED"
    elif total_eligible == 0:
        state = "NO_ITEMS"
    else:
        state = "OK"
    return {
        "state": state,
        "sort": sort,
        "items": kept_rows,
        "omitted_count": max(0, total_eligible - len(kept_rows)),
        "next": next_hint,
    }


def attach_inline_preview(
    base_public_receipt: Dict[str, Any],
    *,
    data_root: Path,
    mode: str,
    sort: str = "default",
    private_values: Sequence[Any] = (),
    max_extra_bytes: int = MAX_PREVIEW_EXTRA_WIRE_BYTES,
    max_total_bytes: int = MAX_GATEWAY_WIRE_BYTES,
) -> Dict[str, Any]:
    """Attach a scrubbed, wire-budget-enforced `inline_preview` to a sanitized receipt.

    Guarantees:
    - Original receipt fields are never mutated or dropped.
    - Extra wire bytes (ASCII-escaped `json.dumps`) <= `max_extra_bytes` (2048 B).
    - Total wire bytes <= `max_total_bytes` (262144 B) whenever base itself fits.
    - Degrades gracefully (`single` facts -> shrink items -> omit preview) rather
      than turning a valid receipt into HTTP 413.
    """
    run_id = base_public_receipt.get("run_id")
    if not isinstance(run_id, str) or not run_id:
        return base_public_receipt
    base_wire = _wire_length(base_public_receipt)
    if base_wire > max_total_bytes:
        return base_public_receipt

    raw_preview = build_inline_preview(data_root, run_id, mode=mode, sort=sort)
    preview = sanitize_projection(scrub(raw_preview, *private_values))

    def fits(candidate_preview: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        merged = {**base_public_receipt, "inline_preview": candidate_preview}
        total = _wire_length(merged)
        if total <= max_total_bytes and (total - base_wire) <= max_extra_bytes:
            return merged
        return None

    def with_hints(candidate):
        # Hints must never evict a verified ref, facts, or a transition.
        rows = candidate["items"]
        if rows:
            modes = analysis_options([r["artifact"] for r in rows], [r["kind"] for r in rows])
            if len(modes) > 1:
                hinted = fits({**candidate, "analysis_options": sanitize_projection(scrub(modes, *private_values))})
                if hinted is not None:
                    return hinted
        return fits(candidate)

    checked = with_hints(preview)
    if checked is not None:
        return checked

    # Step 1: If single-mode expansion carried facts/transitions, drop expansion first.
    items = list(preview.get("items") or [])
    if mode == "single" and items:
        stripped_items = []
        changed = False
        for item in items:
            if isinstance(item, dict) and ("facts" in item or "available_transition_ids" in item):
                changed = True
                stripped_items.append({k: v for k, v in item.items() if k not in {"facts", "available_transition_ids"}})
            else:
                stripped_items.append(item)
        if changed:
            preview = {**preview, "state": "BUDGET", "items": stripped_items}
            checked = with_hints(preview)
            if checked is not None:
                return checked
            items = stripped_items

    # Step 2: Shrink items one-by-one from the tail and update omitted_count honestly.
    omitted = int(preview.get("omitted_count") or 0)
    while items:
        items.pop()
        omitted += 1
        candidate_preview = {**preview, "state": "BUDGET", "items": list(items), "omitted_count": omitted}
        checked = with_hints(candidate_preview)
        if checked is not None:
            return checked

    # Step 3: Even empty preview doesn't fit remaining budget -> return base receipt untouched.
    return base_public_receipt
