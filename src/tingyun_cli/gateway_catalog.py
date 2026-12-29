"""Registry-backed v2 field diagnostics and 0-HTTP static help/recipes catalog.

All parameter rules, allowed enums, and recipe metadata are derived directly
from the live runtime registries (`transitions`, `investigation_sources`,
`runtime_sources`, `item_catalog`). Never touches RunStore or upstream HTTP,
never echoes unknown field names/values/paths, and never claims a runtime
transition is AVAILABLE.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from .investigation_sources import ERROR_PATHS, OPTIONS, PATTERNS
from .item_catalog import SORT_FIELDS
from .refs import EvidenceRef, EvidenceRefError
# --- v1.5 Track A ---
from .diag_sources import DIAG_ROUTES, DIAG_PAGED, CHARTS
# --- v1.5 Track B ---
from .config_sources import CONFIG_ROUTES, CONFIG_PAGED
from .local_analytics import CONFIG_ANALYSES, parse_run_ids
from .runtime_sources import PAGED, PROCESS, ROUTES
from .time_context import resolve_time_context
from .transitions import (
    item_kind_policies,
    source_runtime_capabilities,
    transition_specs,
)


INDEPENDENT_RECIPES = frozenset({
    "alarm-events",
    "deploy-hosts",
    "alarm-rules",
    "alarm-config-catalog",
    "apm-profiles",
    "alarm-summary",
    # --- v1.5 Track B ---
    "anomaly-policies",
})
OPTIONAL_FROM_RECIPES = frozenset({"global-topo", "collection-settings", "data-items", "alarm-delivery", "event-center", "system-catalog"})

V2_INLINE_PREVIEW_MODES = ("top", "single")
V2_ANALYZE_MODES = (
    "compare_windows",
    "assess_trace",
    "summarize_call_tree",
    "diff_call_trees",
    "compare_instances",
    *CONFIG_ANALYSES,
)
RUN_IDS_PATTERN = r"^[A-Za-z0-9_.,-]{1,1024}$"
V2_ACQUIRE_COMMANDS = frozenset({"discover", "collect", "investigate", "source"})
V2_LOCAL_EXTRA_COMMANDS = frozenset({"help", "recipes", "analyze"})
V2_ACQUIRE_EXTRA_FIELDS = frozenset({"inline_preview", "sort", "fresh", "as_of_run"})
V2_EXTRA_COMMAND_FIELDS: Dict[str, Tuple[str, ...]] = {
    "help": ("recipe", "target", "mode", "chart"),
    "recipes": ("cursor", "limit", "consumes_kind", "view", "query"),
    "analyze": ("analysis", "before", "incident", "candidate", "trace", "alarm", "run_id", "run_ids"),
}

VIEW_COMMANDS = frozenset({"can", "item show", "run show", "recipes"})
VIEWS = ("compact", "full")

V2_CAPABILITIES = (
    "v2",
    "help",
    "recipes",
    "inline_preview",
    "analyze",
    "scoped_reuse",
    "field_diagnostics",
    "compact_views",
    "rate_limit",
)

MAX_DIAGNOSTIC_ISSUES = 3
MAX_RECIPES_PAGE_SIZE = 12


class FieldValidationError(ValueError):
    """Structured v2 validation failure (subclasses ValueError for v1 compatibility)."""

    def __init__(
        self,
        issues: Sequence[Mapping[str, Any]],
        *,
        help_hint: Optional[Dict[str, Any]] = None,
        code: str = "INVALID_FIELD",
    ) -> None:
        self.code = code
        self.issues = [dict(item) for item in list(issues)[:MAX_DIAGNOSTIC_ISSUES]]
        self.help_hint = dict(help_hint) if help_hint else None
        super().__init__("invalid request")

    def to_payload(self) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "error": "invalid request",
            "code": self.code,
            "issues": self.issues,
        }
        if self.help_hint is not None:
            payload["help"] = self.help_hint
        return payload


def _recipe_consumes_kinds() -> Dict[str, List[str]]:
    kinds: Dict[str, Set[str]] = {}
    for spec in transition_specs():
        if spec.command == "source" and spec.capability:
            kinds.setdefault(spec.capability, set()).add(spec.consumes_kind)
    return {name: sorted(values) for name, values in kinds.items()}


def recipe_spec(recipe: str) -> Dict[str, Any]:
    """Build static parameter & constraint spec for one registered source recipe."""
    caps = source_runtime_capabilities()
    if recipe not in caps:
        raise KeyError(recipe)
    runtime = caps[recipe]
    consumes_map = _recipe_consumes_kinds()
    consumes = consumes_map.get(recipe, [])
    requires_from = recipe not in INDEPENDENT_RECIPES and recipe not in OPTIONAL_FROM_RECIPES
    required_params: List[str] = ["time_context"]
    if requires_from:
        required_params.insert(0, "from")

    optional_params: Set[str] = set()
    if recipe in OPTIONAL_FROM_RECIPES:
        optional_params.add("from")
    allowed: Dict[str, Any] = {}

    # Paging
    if recipe == "alarm-events" or runtime in ("trace_search", "external_traces", *PAGED, *DIAG_PAGED, *CONFIG_PAGED):
        optional_params.add("page")
        allowed["page"] = {"type": "integer", "min": 1, "max": 20}
    if recipe == "alarm-events":
        optional_params.add("event_type")
        allowed["event_type"] = {"pattern": "[1-7](,[1-7]){0,6}"}
    if recipe == "recent-requests":
        optional_params.add("ranking")
        allowed["ranking"] = ["response", "error", "throughput"]

    # Chart options
    if runtime in CHARTS:
        required_params.append("chart")
        allowed["chart"] = sorted(DIAG_ROUTES[runtime])
    elif runtime == "process_chart":
        required_params.append("chart")
        allowed["chart"] = sorted(PROCESS.keys())
    elif runtime == "db_connection_pool":
        optional_params.add("chart")
        allowed["chart"] = sorted(ROUTES[runtime].keys())
    elif recipe == "jvm-chart":
        required_params.append("chart")
        allowed["chart"] = ["heap", "gc", "threads", "session", "thread_pool"]
    elif recipe == "action-charts":
        required_params.append("chart")
        allowed["chart"] = ["request_trace_type", "response_time_breakdown", "throughput_diagram"]
    elif recipe == "alarm-summary":
        required_params.append("chart")
        allowed["chart"] = ["trigger", "count"]

    # Error-name options
    if recipe == "error-traces":
        required_params.append("error_name")
        allowed["error_name"] = {"type": "string", "max_length": 512}
    elif runtime in ERROR_PATHS:
        optional_params.add("error_name")
        allowed["error_name"] = {"type": "string", "max_length": 256}

    # Additional recipe-specific options from investigation_sources.OPTIONS
    for opt in OPTIONS.get(runtime, ()):
        optional_params.add(opt)
        if opt == "page_size":
            allowed["page_size"] = {"type": "integer", "min": 1, "max": 50}
        elif opt == "mode":
            allowed["mode"] = sorted(
                (DIAG_ROUTES if runtime in DIAG_ROUTES else CONFIG_ROUTES if runtime in CONFIG_ROUTES else ROUTES)[runtime]
            )
        elif opt == "sort_field":
            allowed["sort_field"] = ["timestamp"] if runtime in ("trace_search", "edge_traces") else ["response"]
        elif opt == "trace_status":
            allowed["trace_status"] = ["2"]
        elif opt == "action_type":
            allowed["action_type"] = ["TX", "IF", "BG"]
        elif opt == "sort_direction":
            allowed["sort_direction"] = ["asc", "desc", "ASC", "DESC"]
        elif opt == "timeframe":
            allowed["timeframe"] = {"pattern": "LOW-HIGH (LOW < HIGH)"}
        elif opt in PATTERNS:
            allowed[opt] = {"type": "string"}

    example: Dict[str, Any] = {"command": "source", "recipe": recipe, "time_context": "last_30m"}
    # --- v1.5 Track B ---
    if runtime in CONFIG_ROUTES and runtime != "problem_detail":
        example["mode"] = next(iter(CONFIG_ROUTES[runtime]))
    if requires_from:
        example["from"] = "$item.ref"
    if "chart" in required_params and isinstance(allowed.get("chart"), list) and allowed["chart"]:
        example["chart"] = allowed["chart"][0]
    if "error_name" in required_params:
        example["error_name"] = "$error_name"

    return {
        # --- v1.5 Track B ---
        **({"modes": {
            mode: {"requires_from": None not in route.parents, "consumes_kinds": [p for p in route.parents if p],
                   "paged": bool(route.size)} for mode, route in CONFIG_ROUTES[runtime].items()
        }} if runtime in CONFIG_ROUTES and runtime != "problem_detail" else {}),
        "recipe": recipe,
        "uses_upstream": True,
        "this_help_upstream_count": 0,
        "logical_request_budget": 1,
        "requires_from": requires_from,
        "requires_current_transition": requires_from,
        "consumes_kinds": consumes,
        "required_params": sorted(required_params),
        "optional_params": sorted(optional_params - set(required_params)),
        "allowed": allowed,
        "example": example,
    }


def _validate_query(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", value):
        raise FieldValidationError([{"field": "query", "reason": "INVALID_FORMAT"}],
                                   help_hint={"command": "help", "target": "recipes"})


def _variant_inputs(spec, value):
    """Static parent-kind constraints only. Identity-dependent checks stay in preflight."""
    if "modes" in spec:
        return spec["modes"][value]
    parents = spec["consumes_kinds"]
    recipe = spec["recipe"]
    if recipe == "jvm-chart":
        parents = [k for k in parents if (k == "jvm_thread_pool") == (value == "thread_pool")]
    elif recipe == "db-connection-pool":
        parents = [k for k in parents if (k == "database_pool") == (value == "pool")]
    elif recipe == "nosql-deep":
        if value == "components":
            parents = [k for k in parents if k != "nosql_component"]
        elif value != "overview":
            parents = [k for k in parents if k == "nosql_component"]
    elif recipe == "topo-line" and not value.startswith("ext-"):
        parents = [k for k in parents if k != "external_dependency"]
    return {"consumes_kinds": parents, "requires_from": spec["requires_from"]}


def _matches_parent(rule, kind):
    if kind == "independent":
        return not rule["requires_from"]
    return kind in rule["consumes_kinds"]


def list_recipes(
    *,
    cursor: str = "0",
    limit: int = MAX_RECIPES_PAGE_SIZE,
    consumes_kind: Optional[str] = None,
    view: str = "full",
    query: Optional[str] = None,
) -> Dict[str, Any]:
    """Return either the bounded legacy page or the compact variant index (0 HTTP)."""
    if type(limit) is not int or not 1 <= limit <= MAX_RECIPES_PAGE_SIZE:
        raise FieldValidationError(
            [{"field": "limit", "reason": "OUT_OF_RANGE", "min": 1, "max": MAX_RECIPES_PAGE_SIZE}],
            help_hint={"command": "help", "target": "recipes"},
        )
    if not isinstance(cursor, str) or not re.fullmatch(r"0|[1-9][0-9]{0,5}", cursor):
        raise FieldValidationError(
            [{"field": "cursor", "reason": "INVALID_FORMAT"}],
            help_hint={"command": "help", "target": "recipes"},
        )
    offset = int(cursor)

    valid_kinds = set(item_kind_policies().keys()) | {"independent"}
    if consumes_kind is not None:
        if not isinstance(consumes_kind, str) or consumes_kind not in valid_kinds:
            raise FieldValidationError(
                [{"field": "consumes_kind", "reason": "INVALID_ENUM"}],
                help_hint={"command": "help", "target": "recipes"},
            )

    if view not in VIEWS:
        raise FieldValidationError([{"field": "view", "reason": "INVALID_ENUM", "allowed": list(VIEWS)}])
    if query is not None:
        _validate_query(query)
    needle = (query or "").lower().replace("_", "-")
    index = {"plain": [], "mode": {}, "chart": {}}
    all_names = sorted(source_runtime_capabilities().keys())
    rows: List[Dict[str, Any]] = []
    for name in all_names:
        spec = recipe_spec(name)
        if consumes_kind is not None and not _matches_parent(spec, consumes_kind):
            continue
        selector = next((k for k in ("mode", "chart") if k in spec["allowed"]), None)
        variants = spec["allowed"].get(selector, [])
        if consumes_kind and selector:
            variants = [v for v in variants if _matches_parent(_variant_inputs(spec, v), consumes_kind)]
            if not variants:
                continue
        if needle not in name:
            variants = [v for v in variants if needle in v.replace("_", "-")]
            if not variants:
                continue
        if view == "compact":
            if selector:
                index[selector][name] = variants
            else:
                index["plain"].append(name)
            continue
        rows.append({
            "recipe": spec["recipe"],
            "requires_from": spec["requires_from"],
            "consumes_kinds": spec["consumes_kinds"],
            "required_params": spec["required_params"],
            "optional_params": spec["optional_params"],
            "uses_upstream": True,
            **({"modes": list(spec["modes"])} if "modes" in spec else {}),
            "requires_current_transition": spec["requires_current_transition"],
        })

    if view == "compact":
        return {
            "schema_version": 2, "command": "recipes", "status": "SUCCESS", "view": view,
            "total": sum(map(len, index.values())), **index,
            "hint": "Static matches only. Use help + recipe (+ mode or chart) for fields and can for availability.",
            "uses_upstream": False, "actual_request_count": 0,
        }
    page = rows[offset : offset + limit]
    next_cursor = str(offset + limit) if offset + limit < len(rows) else None
    return {
        "schema_version": 2,
        "command": "recipes",
        "status": "SUCCESS",
        "total": len(rows),
        "cursor": str(offset),
        "next_cursor": next_cursor,
        "limit": limit,
        "recipes": page,
        "uses_upstream": False,
        "actual_request_count": 0,
    }


def describe_help(*, recipe: Optional[str] = None, target: Optional[str] = None,
                  mode: Optional[str] = None, chart: Optional[str] = None) -> Dict[str, Any]:
    """Return static 0-HTTP help for a recipe, command target, or top-level summary."""
    if mode is not None or chart is not None:
        if recipe is None or (mode is not None and chart is not None):
            raise FieldValidationError([{"field": "recipe" if recipe is None else "chart",
                                         "reason": "REQUIRED" if recipe is None else "MUTUALLY_EXCLUSIVE_WITH_MODE"}],
                                       help_hint={"command": "help", "target": "help"})
    if recipe is not None and target is not None:
        raise FieldValidationError(
            [{"field": "target", "reason": "MUTUALLY_EXCLUSIVE_WITH_RECIPE"}],
            help_hint={"command": "help"},
        )
    if recipe is not None:
        if not isinstance(recipe, str) or recipe not in source_runtime_capabilities():
            raise FieldValidationError(
                [{"field": "recipe", "reason": "UNKNOWN_RECIPE"}],
                help_hint={"command": "recipes", "cursor": "0", "limit": 12},
            )
        spec = recipe_spec(recipe)
        if mode is not None or chart is not None:
            field, value = ("mode", mode) if mode is not None else ("chart", chart)
            choices = spec["allowed"].get(field, [])
            if value not in choices:
                raise FieldValidationError([{"field": field, "reason": "NOT_ALLOWED_FOR_RECIPE", "allowed": choices}],
                                           help_hint={"command": "help", "recipe": recipe})
            spec["allowed"][field] = [value]
            spec["example"][field] = value
            rule = _variant_inputs(spec, value)
            spec["consumes_kinds"] = rule["consumes_kinds"]
            if "modes" in spec:
                spec["modes"] = {value: rule}
                spec["requires_from"] = spec["requires_current_transition"] = rule["requires_from"]
                optional = set(spec["optional_params"])
                optional.discard("from")
                if rule["requires_from"]:
                    spec["required_params"] = sorted(set(spec["required_params"]) | {"from"})
                    spec["example"]["from"] = "$item.ref"
                elif rule["consumes_kinds"]:
                    optional.add("from")
                if not rule["paged"]:
                    for key in ("page", "page_size"):
                        optional.discard(key)
                        spec["allowed"].pop(key, None)
                spec["optional_params"] = sorted(optional)
        return {
            "schema_version": 2,
            "command": "help",
            "status": "SUCCESS",
            **spec,
            "actual_request_count": 0,
        }

    command_docs: Dict[str, Dict[str, Any]] = {
        "status": {
            "target": "status",
            "uses_upstream": False,
            "required_params": [],
            "optional_params": [],
            "example": {"command": "status"},
        },
        "discover": {
            "target": "discover",
            "uses_upstream": True,
            "logical_request_budget": 1,
            "required_params": [],
            "optional_params": ["query", "inline_preview", "sort", "fresh", "as_of_run"],
            "allowed": {"inline_preview": list(V2_INLINE_PREVIEW_MODES), "sort": sorted(SORT_FIELDS.keys())},
            "example": {"command": "discover", "query": "$name", "inline_preview": "top"},
        },
        "collect": {
            "target": "collect",
            "uses_upstream": True,
            "logical_request_budget": 3,
            "requires_current_transition": True,
            "consumes_kinds": ["business_system_candidate"],
            "required_params": ["from", "time_context"],
            "optional_params": ["inline_preview", "sort", "fresh", "as_of_run"],
            "allowed": {"inline_preview": list(V2_INLINE_PREVIEW_MODES), "sort": sorted(SORT_FIELDS.keys())},
            "example": {"command": "collect", "from": "$target.ref", "time_context": "last_30m", "inline_preview": "top"},
        },
        "investigate": {
            "target": "investigate",
            "uses_upstream": True,
            "logical_request_budget": 1,
            "requires_current_transition": True,
            "consumes_kinds": ["candidate", "trace", "trace_locate"],
            "required_params": ["from", "action"],
            "optional_params": ["inline_preview", "sort", "fresh", "as_of_run"],
            "allowed": {
                "action": ["investigate_trace", "inspect_call_tree"],
                "inline_preview": list(V2_INLINE_PREVIEW_MODES),
                "sort": sorted(SORT_FIELDS.keys()),
            },
            "example": {"command": "investigate", "from": "$item.ref", "action": "inspect_call_tree", "inline_preview": "top", "sort": "excl_time_desc"},
        },
        "source": {
            "target": "source",
            "uses_upstream": True,
            "logical_request_budget": 1,
            "required_params": ["recipe", "time_context"],
            "optional_params": ["from", "inline_preview", "sort", "fresh", "as_of_run"],
            "hint": "Call command:'recipes' to browse recipes or command:'help' with recipe:'<name>' for exact options.",
            "example": {"command": "source", "recipe": "alarm-events", "time_context": "last_60m", "inline_preview": "top"},
        },
        "run recent": {
            "target": "run recent",
            "uses_upstream": False,
            "required_params": [],
            "optional_params": ["limit", "run_type", "status", "since"],
            "allowed": {"limit": {"type": "integer", "min": 1, "max": 20}},
            "example": {"command": "run recent", "limit": 10},
        },
        "run show": {
            "target": "run show",
            "uses_upstream": False,
            "required_params": ["run_id"],
            "optional_params": ["item_preview", "offset", "sort"],
            "allowed": {
                "item_preview": {"type": "integer", "min": 1, "max": 20},
                "offset": {"type": "integer", "min": 0},
                "sort": sorted(SORT_FIELDS.keys()),
            },
            "example": {"command": "run show", "run_id": "$run_id", "sort": "excl_time_desc"},
        },
        "item show": {
            "target": "item show",
            "uses_upstream": False,
            "required_params": ["from"],
            "optional_params": ["with_transitions"],
            "example": {"command": "item show", "from": "$run_id/$item_ref"},
        },
        "can": {
            "target": "can",
            "uses_upstream": False,
            "required_params": ["from"],
            "optional_params": [],
            "example": {"command": "can", "from": "$run_id/$item_ref"},
        },
        "analyze": {
            "target": "analyze",
            "uses_upstream": False,
            "required_params": ["analysis"],
            "optional_params": ["before", "incident", "candidate", "trace", "alarm", "run_id", "run_ids"],
            "allowed": {
                "analysis": list(V2_ANALYZE_MODES),
                "run_ids": {"pattern": RUN_IDS_PATTERN, "min_runs": 1, "max_runs": 8},
            },
            "modes": {
                # --- v1.5 Track A ---
                "summarize_call_tree": {"one_of": ["run_id", "trace"]},
                "diff_call_trees": {"required_params": ["before", "incident"], "format": "run_id or ref"},
                "compare_instances": {"one_of": ["run_id", "run_ids"], "run_ids_count": [2, 8]},
                # --- v1.5 Track B ---
                **{key: {"required_params": ["before", "incident"] if key == "diff_app_configs" else ["run_ids"],
                         "optional_params": []} for key in CONFIG_ANALYSES},
                "compare_windows": {"required_params": ["before", "incident"], "optional_params": []},
                "assess_trace": {"required_params": ["candidate", "trace"], "optional_params": ["alarm"]},
            },
            "example": {"command": "analyze", "analysis": "assess_trace", "candidate": "$candidate.ref", "trace": "$trace.ref"},
        },
        "recipes": {
            "target": "recipes",
            "uses_upstream": False,
            "required_params": [],
            "optional_params": ["cursor", "limit", "consumes_kind", "query"],
            "hint": "query matches recipe/mode/chart names. Compact index excludes cursor and limit.",
            "allowed": {"limit": {"type": "integer", "min": 1, "max": MAX_RECIPES_PAGE_SIZE}},
            "example": {"command": "recipes", "cursor": "0", "limit": 12},
        },
        "help": {
            "target": "help",
            "uses_upstream": False,
            "required_params": [],
            "optional_params": ["recipe", "target", "mode", "chart"],
            "hint": "target or recipe. With recipe, optionally select one mode or chart.",
            "example": {"command": "help", "recipe": "trace-search"},
        },
    }

    for key in VIEW_COMMANDS:
        doc = command_docs[key]
        doc["optional_params"].append("view")
        doc.setdefault("allowed", {})["view"] = list(VIEWS)
    if target is not None:
        if not isinstance(target, str) or target not in command_docs:
            raise FieldValidationError(
                [{"field": "target", "reason": "INVALID_ENUM", "allowed": sorted(command_docs.keys())}],
                help_hint={"command": "help"},
            )
        return {
            "schema_version": 2,
            "command": "help",
            "status": "SUCCESS",
            "this_help_upstream_count": 0,
            **command_docs[target],
            "actual_request_count": 0,
        }

    return {
        "schema_version": 2,
        "command": "help",
        "status": "SUCCESS",
        "this_help_upstream_count": 0,
        "commands": sorted(command_docs.keys()),
        "recipe_count": len(source_runtime_capabilities()),
        "analyses": list(V2_ANALYZE_MODES),
        "hint": "Pass target:'<command>' or recipe:'<name>' to inspect exact fields, or command:'recipes' to browse source recipes.",
        "actual_request_count": 0,
    }


def validate_v2_envelope(
    data: Any,
    v1_fields: Mapping[str, Tuple[str, ...]],
) -> Tuple[str, Dict[str, Any], Dict[str, Any]]:
    """Validate a v2 gateway request with structured, non-reflecting field diagnostics.

    Returns `(command, base_v1_payload, v2_options)` where `base_v1_payload` is
    ready for existing `command_args(...)` when `command in v1_fields`, or
    `v2_options` holds validated v2-only command/extension parameters.
    """
    if not isinstance(data, dict):
        raise FieldValidationError([{"field": "$", "reason": "INVALID_BODY"}])

    command = data.get("command")
    all_commands = sorted(set(v1_fields.keys()) | V2_LOCAL_EXTRA_COMMANDS)
    if not isinstance(command, str) or command not in set(all_commands):
        raise FieldValidationError(
            [{"field": "command", "reason": "INVALID_ENUM", "allowed": all_commands}],
            help_hint={"command": "help"},
        )

    # Determine allowed keys for this command (v1 + v2 extensions).
    if command in v1_fields:
        allowed_keys = {"command", *v1_fields[command]}
        if command in V2_ACQUIRE_COMMANDS:
            allowed_keys |= V2_ACQUIRE_EXTRA_FIELDS
    else:
        allowed_keys = {"command", *V2_EXTRA_COMMAND_FIELDS[command]}

    if command in VIEW_COMMANDS:
        allowed_keys.add("view")
    known_all_keys = (
        {"command"}
        | set().union(*v1_fields.values())
        | V2_ACQUIRE_EXTRA_FIELDS
        | set().union(*V2_EXTRA_COMMAND_FIELDS.values())
    )

    help_hint: Dict[str, Any] = {"command": "help", "target": command}
    if command == "source" and isinstance(data.get("recipe"), str) and data["recipe"] in source_runtime_capabilities():
        help_hint = {"command": "help", "recipe": data["recipe"]}

    issues: List[Dict[str, Any]] = []
    for key in data.keys():
        if key not in allowed_keys:
            if key in known_all_keys:
                issues.append({"field": key, "reason": "NOT_ALLOWED_FOR_COMMAND"})
            else:
                # Never echo unknown field names (RFC §3.3 / A02).
                issues.append({"field": "$", "reason": "UNKNOWN_FIELD"})
            if len(issues) >= MAX_DIAGNOSTIC_ISSUES:
                raise FieldValidationError(issues, help_hint=help_hint)
    if issues:
        raise FieldValidationError(issues, help_hint=help_hint)

    if "view" in data and data["view"] not in VIEWS:
        raise FieldValidationError([{"field": "view", "reason": "INVALID_ENUM", "allowed": list(VIEWS)}],
                                   help_hint=help_hint)
    # Validate v2-only commands (`help`, `recipes`, `analyze`).
    if command == "help":
        opts: Dict[str, Any] = {}
        for k in V2_EXTRA_COMMAND_FIELDS["help"]:
            if k in data:
                val = data[k]
                if not isinstance(val, str) or not 0 < len(val) <= 128 or not val.isprintable():
                    raise FieldValidationError([{"field": k, "reason": "INVALID_TYPE", "expected": "string"}], help_hint=help_hint)
                opts[k] = val
        return command, {}, opts

    if command == "recipes":
        opts = {}
        if "view" in data:
            opts["view"] = data["view"]
        if data.get("view") == "compact":
            for key in ("cursor", "limit"):
                if key in data:
                    raise FieldValidationError([{"field": key, "reason": "REQUIRES_FULL_VIEW"}], help_hint=help_hint)
        if "query" in data:
            _validate_query(data["query"])
            opts["query"] = data["query"]
        if "cursor" in data:
            val = data["cursor"]
            if not isinstance(val, str) or not re.fullmatch(r"0|[1-9][0-9]{0,5}", val):
                raise FieldValidationError([{"field": "cursor", "reason": "INVALID_FORMAT"}], help_hint=help_hint)
            opts["cursor"] = val
        if "limit" in data:
            val = data["limit"]
            if type(val) is not int or not 1 <= val <= MAX_RECIPES_PAGE_SIZE:
                raise FieldValidationError(
                    [{"field": "limit", "reason": "OUT_OF_RANGE", "min": 1, "max": MAX_RECIPES_PAGE_SIZE}],
                    help_hint=help_hint,
                )
            opts["limit"] = val
        if "consumes_kind" in data:
            val = data["consumes_kind"]
            if not isinstance(val, str) or not 0 < len(val) <= 64 or not val.isprintable():
                raise FieldValidationError([{"field": "consumes_kind", "reason": "INVALID_TYPE", "expected": "string"}], help_hint=help_hint)
            opts["consumes_kind"] = val
        return command, {}, opts

    if command == "analyze":
        return command, {}, _validate_analyze_fields(data, help_hint)

    # Extract & validate v2 acquire extensions before validating base v1 fields.
    v2_opts: Dict[str, Any] = {}
    base_data: Dict[str, Any] = dict(data)
    if "view" in base_data:
        v2_opts["view"] = base_data.pop("view")
    if command in V2_ACQUIRE_COMMANDS:
        if "inline_preview" in base_data:
            val = base_data.pop("inline_preview")
            if not isinstance(val, str) or val not in V2_INLINE_PREVIEW_MODES:
                raise FieldValidationError(
                    [{"field": "inline_preview", "reason": "INVALID_ENUM", "allowed": list(V2_INLINE_PREVIEW_MODES)}],
                    help_hint=help_hint,
                )
            v2_opts["inline_preview"] = val
        if "sort" in base_data:
            val = base_data.pop("sort")
            if not isinstance(val, str) or val not in SORT_FIELDS:
                raise FieldValidationError(
                    [{"field": "sort", "reason": "INVALID_ENUM", "allowed": sorted(SORT_FIELDS.keys())}],
                    help_hint=help_hint,
                )
            if "inline_preview" not in v2_opts:
                raise FieldValidationError(
                    [{"field": "sort", "reason": "REQUIRES_INLINE_PREVIEW"}],
                    help_hint=help_hint,
                )
            v2_opts["sort"] = val
        if "fresh" in base_data:
            val = base_data.pop("fresh")
            if type(val) is not bool:
                raise FieldValidationError(
                    [{"field": "fresh", "reason": "INVALID_TYPE", "expected": "boolean"}],
                    help_hint=help_hint,
                )
            v2_opts["fresh"] = val
        if "as_of_run" in base_data:
            val = base_data.pop("as_of_run")
            if not isinstance(val, str) or not val:
                raise FieldValidationError(
                    [{"field": "as_of_run", "reason": "INVALID_TYPE", "expected": "string"}],
                    help_hint=help_hint,
                )
            try:
                EvidenceRef(val, "item-placeholder")
            except EvidenceRefError:
                raise FieldValidationError(
                    [{"field": "as_of_run", "reason": "INVALID_FORMAT"}],
                    help_hint=help_hint,
                ) from None
            v2_opts["as_of_run"] = val

    # Validate v1 command fields with detailed field-level diagnostics.
    _validate_v1_fields_structured(command, base_data, help_hint)
    return command, base_data, v2_opts


def _validate_analyze_fields(data: Mapping[str, Any], help_hint: Dict[str, Any]) -> Dict[str, Any]:
    analysis = data.get("analysis")
    if not isinstance(analysis, str) or analysis not in V2_ANALYZE_MODES:
        raise FieldValidationError(
            [{"field": "analysis", "reason": "INVALID_ENUM", "allowed": list(V2_ANALYZE_MODES)}],
            help_hint=help_hint,
        )
    # --- v1.5 Track A ---
    if analysis in ("summarize_call_tree", "compare_instances"):
        choices = ("run_id", "trace" if analysis == "summarize_call_tree" else "run_ids")
        required = tuple(k for k in choices if k in data)
        if len(required) != 1:
            raise FieldValidationError([{"field": choices[0], "reason": "EXACTLY_ONE", "allowed": list(choices)}],
                                       help_hint=help_hint)
        allowed = {"command", "analysis", *choices}
    # --- v1.5 Track B ---
    elif analysis in ("audit_observability_config", "evidence_readiness"):
        required = ("run_ids",)
        allowed = {"command", "analysis", "run_ids"}
    elif analysis in ("compare_windows", "diff_call_trees", "diff_app_configs"):
        required = ("before", "incident")
        allowed = {"command", "analysis", "before", "incident"}
    else:
        required = ("candidate", "trace")
        allowed = {"command", "analysis", "candidate", "trace", "alarm"}

    issues: List[Dict[str, Any]] = []
    for k in data:
        if k not in allowed:
            issues.append({"field": k, "reason": "NOT_ALLOWED_FOR_ANALYSIS"})
            if len(issues) >= MAX_DIAGNOSTIC_ISSUES:
                raise FieldValidationError(issues, help_hint=help_hint)
    for k in required:
        if k not in data:
            issues.append({"field": k, "reason": "REQUIRED"})
            if len(issues) >= MAX_DIAGNOSTIC_ISSUES:
                raise FieldValidationError(issues, help_hint=help_hint)
    if issues:
        raise FieldValidationError(issues, help_hint=help_hint)

    opts: Dict[str, Any] = {"analysis": analysis}
    for k in ("before", "incident", "candidate", "trace", "alarm", "run_id", "run_ids"):
        if k not in data:
            continue
        val = data[k]
        if not isinstance(val, str) or not 0 < len(val) <= (1024 if k == "run_ids" else 512) or not val.isprintable():
            issues.append({"field": k, "reason": "INVALID_TYPE", "expected": "string"})
            continue
        try:
            if k == "run_ids":
                if analysis in CONFIG_ANALYSES:
                    parse_run_ids(val)
                else:
                    ids = val.split(",")
                    if not re.fullmatch(RUN_IDS_PATTERN, val) or not 2 <= len(ids) <= 8 or len(set(ids)) != len(ids):
                        raise EvidenceRefError()
                    for run_id in ids:
                        EvidenceRef(run_id, "item")
            elif k == "run_id" or (analysis == "diff_call_trees" and "/" not in val):
                EvidenceRef(val, "item")
            else:
                EvidenceRef.parse(val)
        except (EvidenceRefError, ValueError):
            issues.append({"field": k, "reason": "INVALID_FORMAT"})
            continue
        opts[k] = val
    if issues:
        raise FieldValidationError(issues, help_hint=help_hint)
    return opts


def _validate_v1_fields_structured(command: str, data: Mapping[str, Any], help_hint: Dict[str, Any]) -> None:
    issues: List[Dict[str, Any]] = []

    def add(issue: Dict[str, Any]) -> None:
        issues.append(issue)
        if len(issues) >= MAX_DIAGNOSTIC_ISSUES:
            raise FieldValidationError(issues, help_hint=help_hint)

    # Required fields per command
    if command == "run show" and "run_id" not in data:
        add({"field": "run_id", "reason": "REQUIRED"})
    if command in {"item show", "can"} and "from" not in data:
        add({"field": "from", "reason": "REQUIRED"})
    if command == "collect":
        if "from" not in data:
            add({"field": "from", "reason": "REQUIRED"})
        if "time_context" not in data:
            add({"field": "time_context", "reason": "REQUIRED"})
    if command == "investigate":
        if "from" not in data:
            add({"field": "from", "reason": "REQUIRED"})
        if "action" not in data:
            add({"field": "action", "reason": "REQUIRED"})
    if command == "source":
        recipe = data.get("recipe")
        if "recipe" not in data:
            add({"field": "recipe", "reason": "REQUIRED"})
        elif not isinstance(recipe, str) or recipe not in source_runtime_capabilities():
            raise FieldValidationError(
                [{"field": "recipe", "reason": "UNKNOWN_RECIPE"}],
                help_hint={"command": "recipes", "cursor": "0", "limit": 12},
            )
        else:
            spec = recipe_spec(recipe)
            allowed_recipe_keys = {"command", "recipe", *spec["required_params"], *spec["optional_params"]}
            for req_field in spec["required_params"]:
                if req_field not in data:
                    add({"field": req_field, "reason": "REQUIRED"})
            for k in data:
                if k not in allowed_recipe_keys:
                    issue: Dict[str, Any] = {"field": k, "reason": "NOT_ALLOWED_FOR_RECIPE"}
                    add(issue)
            if issues:
                raise FieldValidationError(issues, help_hint=help_hint)
            # Validate recipe-specific allowed values/enums.
            for k, rule in spec["allowed"].items():
                if k not in data:
                    continue
                val = data[k]
                if isinstance(rule, list):
                    if not isinstance(val, str) or val not in rule:
                        add({"field": k, "reason": "NOT_ALLOWED_FOR_RECIPE", "allowed": rule})
                elif isinstance(rule, dict) and rule.get("type") == "integer":
                    if type(val) is not int:
                        add({"field": k, "reason": "INVALID_TYPE", "expected": "integer"})
                    elif not rule["min"] <= val <= rule["max"]:
                        add({"field": k, "reason": "OUT_OF_RANGE", "min": rule["min"], "max": rule["max"]})
            if "timeframe" in data:
                val = data["timeframe"]
                if not isinstance(val, str) or not re.fullmatch(PATTERNS["timeframe"], val):
                    add({"field": "timeframe", "reason": "INVALID_FORMAT"})
                else:
                    low, high = map(int, val.split("-"))
                    if low >= high:
                        add({"field": "timeframe", "reason": "INVALID_RANGE"})
            runtime = source_runtime_capabilities()[recipe]
            # --- v1.5 Track B ---
            if runtime in CONFIG_ROUTES:
                modes = spec.get("modes", {})
                mode = data.get("mode")
                if mode is None and "from" not in data and modes:
                    mode = next(iter(modes))
                if isinstance(mode, str) and mode in modes:
                    constraint = modes[mode]
                    if constraint["requires_from"] and "from" not in data:
                        add({"field": "from", "reason": "REQUIRED"})
                    if not constraint["consumes_kinds"] and "from" in data:
                        add({"field": "from", "reason": "NOT_ALLOWED_FOR_RECIPE"})
                    for field in ("page", "page_size"):
                        if field in data and not constraint["paged"]:
                            add({"field": field, "reason": "NOT_ALLOWED_FOR_RECIPE"})
            for pat_key in ("request_id", "action_name", "error_name"):
                if pat_key not in data:
                    continue
                if pat_key == "error_name" and runtime not in ERROR_PATHS:
                    continue
                val = data[pat_key]
                if not isinstance(val, str) or not re.fullmatch(PATTERNS[pat_key], val):
                    add({"field": pat_key, "reason": "INVALID_FORMAT"})

    if issues:
        raise FieldValidationError(issues, help_hint=help_hint)

    # Generic scalar type / range / format checks across v1 keys
    for key, value in data.items():
        if key in {"command", "recipe"}:
            continue
        if key == "run_id":
            if not isinstance(value, str) or not value:
                add({"field": "run_id", "reason": "INVALID_TYPE", "expected": "string"})
            else:
                try:
                    EvidenceRef(value, "item")
                except EvidenceRefError:
                    add({"field": "run_id", "reason": "INVALID_FORMAT"})
            continue
        if key == "with_transitions":
            if type(value) is not bool:
                add({"field": key, "reason": "INVALID_TYPE", "expected": "boolean"})
            continue
        if key == "offset":
            if type(value) is not int:
                add({"field": key, "reason": "INVALID_TYPE", "expected": "integer"})
            elif value < 0:
                add({"field": key, "reason": "OUT_OF_RANGE", "min": 0})
            continue
        if key in {"limit", "item_preview", "page", "page_size"}:
            max_v = 50 if key == "page_size" else 20
            if type(value) is not int:
                add({"field": key, "reason": "INVALID_TYPE", "expected": "integer"})
            elif not 1 <= value <= max_v:
                add({"field": key, "reason": "OUT_OF_RANGE", "min": 1, "max": max_v})
            continue
        if not isinstance(value, str) or not 0 < len(value) <= 512 or not value.isprintable():
            add({"field": key, "reason": "INVALID_TYPE", "expected": "string"})
            continue
        if key == "from":
            try:
                EvidenceRef.parse(value)
            except EvidenceRefError:
                add({"field": "from", "reason": "INVALID_FORMAT"})
        elif key == "time_context":
            try:
                resolve_time_context(value)
            except ValueError:
                add({"field": "time_context", "reason": "INVALID_FORMAT"})
        elif key == "action" and value not in {"investigate_trace", "inspect_call_tree"}:
            add({"field": "action", "reason": "INVALID_ENUM", "allowed": ["investigate_trace", "inspect_call_tree"]})
        elif key == "sort" and value not in SORT_FIELDS:
            add({"field": "sort", "reason": "INVALID_ENUM", "allowed": sorted(SORT_FIELDS.keys())})
        elif key == "event_type" and not re.fullmatch(r"[1-7](,[1-7]){0,6}", value):
            add({"field": "event_type", "reason": "INVALID_FORMAT"})

    if issues:
        raise FieldValidationError(issues, help_hint=help_hint)
