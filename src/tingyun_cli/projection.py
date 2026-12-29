from __future__ import annotations

import re
from typing import Any, Dict, Mapping, Optional


_SECRET_KEY_PARTS = (
    "authorization",
    "cookie",
    "password",
    "secret",
    "token",
    "apikey",
    "credential",
    "session",
)
_CREDENTIAL_VALUE = re.compile(
    r"(?i)(?:\b(?:bearer|basic)\s+[^\s,;]+|"
    r"\b(?:authorization|cookie|set-cookie|access[-_]?token|x[-_]?api[-_]?key|"
    r"api[-_]?key|password|secret|credential|session(?:id|key|token)?)"
    r"\s*[:=]\s*[^\s,;]+)"
)


def sanitize_projection(value: Any) -> Any:
    """Remove secrets from every local machine projection without mutating Evidence."""
    if isinstance(value, Mapping):
        return {
            str(key): sanitize_projection(child)
            for key, child in value.items()
            if not _is_secret_key(key)
        }
    if isinstance(value, list):
        return [sanitize_projection(child) for child in value]
    if isinstance(value, tuple):
        return [sanitize_projection(child) for child in value]
    if isinstance(value, str):
        return _CREDENTIAL_VALUE.sub("<redacted>", value)
    return value


def _is_secret_key(key: Any) -> bool:
    normalized = re.sub(r"[^a-z0-9]", "", str(key).lower())
    return any(part in normalized for part in _SECRET_KEY_PARTS)


def display_for_item(item: Mapping[str, Any]) -> Dict[str, Any]:
    display: Dict[str, Any] = {}
    name = _first_scalar(item, "display_name", "name", "title", "action_name")
    if name is not None:
        display["name"] = name
    labels = item.get("labels") if isinstance(item.get("labels"), Mapping) else {}
    application = labels.get("applicationName") or item.get("application_name")
    if application not in (None, ""):
        display["application"] = str(application)
    semantic_kind = item.get("semantic_kind")
    if semantic_kind not in (None, ""):
        display["semantic_kind"] = str(semantic_kind)
    if item.get("kind") == "alarm_detail":
        metric = (item.get("wire_identity") or {}).get("metric")
        display["has_metric"] = bool(metric)
        if "has_metric_series" in item:
            display["has_metric_series"] = item["has_metric_series"]
        if metric:
            display["metric"] = metric
    return sanitize_projection(display)


def facts_for_item(item: Mapping[str, Any]) -> Dict[str, Any]:
    kind = item.get("kind") or item.get("item_type")
    if kind == "jvm_chart":
        return bounded_projection({
            "metric_summaries": item.get("metric_summaries", []),
        })
    if kind == "alarm_detail":
        return bounded_projection({
            key: item[key]
            for key in ("alarm", "target")
            if item.get(key) not in (None, {})
        })
    excluded = {
        "item_ref",
        "item_type",
        "kind",
        "name",
        "display_name",
        "title",
        "action_name",
        "application_name",
        "labels",
        "identity",
        "wire_identity",
        "source_run_id",
        "source_item_ref",
        "source_refs",
        "available_actions",
        "action_contracts",
        "action_blockers",
        "transitions",
        "blocked_transitions",
        "navigation",
        "links",
        "url",
        "trace_detail_url",
    }
    values = {key: value for key, value in item.items() if key not in excluded}
    if kind == "trace_exception":
        values["exception_class"] = item.get("identity", {}).get("exception_class")
        values.pop("wire_signal", None)
    return bounded_projection(values)


def navigation_for_item(item: Mapping[str, Any]) -> Dict[str, Any]:
    """Project verified Evidence navigation into one stable machine status."""
    navigation = item.get("navigation")
    if isinstance(navigation, Mapping) and _verified_navigation(navigation):
        result = {
            str(key): value
            for key, value in navigation.items()
            if key not in {"status", "reason", "links"}
        }
        links = _verified_links(navigation.get("links")) + _verified_links(
            item.get("links")
        )
        if links:
            result["links"] = links
        if result.get("url") or result.get("links"):
            return sanitize_projection({"status": "AVAILABLE", **result})
    links = _verified_links(item.get("links"))
    if links:
        return sanitize_projection({"status": "AVAILABLE", "links": links})
    return {"status": "NOT_AVAILABLE", "reason": "NO_VERIFIED_ROUTE"}


def _verified_navigation(value: Mapping[str, Any]) -> bool:
    return value.get("status") in {"SUCCESS", "AVAILABLE"} and value.get(
        "verification"
    ) in {
        "LIVE_OBSERVED",
        "DERIVED_FROM_VERIFIED_ROUTE",
        "CAPTURE_VERIFIED",
        "CAPTURE_VERIFIED_TRACE_DETAIL_TEMPLATE",
    }


def _verified_links(value: Any) -> list[Dict[str, Any]]:
    rows = value if isinstance(value, list) else [value]
    return [
        dict(row)
        for row in rows
        if isinstance(row, Mapping)
        and row.get("url")
        and row.get("verification")
        in {"LIVE_OBSERVED", "DERIVED_FROM_VERIFIED_ROUTE", "CAPTURE_VERIFIED"}
    ]


def bounded_projection(value: Any) -> Any:
    """Return one recursively redacted and size-bounded local projection."""
    return _bounded(sanitize_projection(value), depth=0)


def _bounded(value: Any, *, depth: int) -> Any:
    if depth >= 5:
        return {"truncated": True}
    if isinstance(value, Mapping):
        keys = sorted((k for k in value if str(k).lower() != "tooltip"), key=str)
        selected = keys[:24]
        result = {str(key): _bounded(value[key], depth=depth + 1) for key in selected}
        if len(keys) > len(selected):
            result["_omitted_key_count"] = len(keys) - len(selected)
        return result
    if isinstance(value, list):
        if len(value) <= 12:
            return [_bounded(child, depth=depth + 1) for child in value]
        return {
            "count": len(value),
            "preview": [_bounded(child, depth=depth + 1) for child in value[:5]],
        }
    if isinstance(value, str) and len(value) > 500:
        return f"{value[:497]}..."
    return value


def _first_scalar(item: Mapping[str, Any], *keys: str) -> Optional[str]:
    for key in keys:
        value = item.get(key)
        if isinstance(value, (str, int, float)) and str(value):
            text = str(value)
            return text if len(text) <= 80 else f"{text[:77]}..."
    return None
