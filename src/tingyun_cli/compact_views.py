"""Pure views over existing public projections. No evidence reads or acquisition decisions."""
from itertools import groupby

from .config_sources import CONFIG_ROUTES

_CONFIG_ITEMS = {route.item for key in ("collection_settings", "error_config", "data_items")
                 for route in CONFIG_ROUTES[key].values()}
_DELIVERY_ITEMS = {route.item for key in ("alarm_delivery", "anomaly_policies")
                   for route in CONFIG_ROUTES[key].values()}


def analysis_options(artifacts=(), kinds=(), *, metrics=False):
    """Input families only. The analyzer still checks actual lineage, shape and budgets."""
    names = {name for name in artifacts if isinstance(name, str)}
    items = {kind for kind in kinds if isinstance(kind, str)}
    modes = []
    if "call_tree" in names or "trace_tree_node" in items:
        modes.extend(("summarize_call_tree", "diff_call_trees"))
    if names & {"instance_context", "instance_metrics", "application_instances"} or "instance" in items:
        modes.append("compare_instances")
    if metrics:
        modes.append("compare_windows")
    if items & {"candidate", "trace", "trace_locate", "alarm_event", "alarm_detail"}:
        modes.append("assess_trace")
    settings = names & {"collection_settings", "data_items", "error_config", "app_settings"} or (
        items & (_CONFIG_ITEMS | {"app_settings"}))
    if settings or names & {"alarm_rules", "alarm_delivery", "anomaly_policies"} or items & (_DELIVERY_ITEMS | {"alarm_rules"}):
        modes.append("audit_observability_config")
    if settings:
        modes.append("diff_app_configs")
    if names or items:
        modes.append("evidence_readiness")
    return modes


def _groups(rows):
    # Preserve registry order, including exceptions to source_<recipe> naming.
    groups = []
    for command, batch in groupby(rows, key=lambda row: row["invocation"]["command"]):
        members = list(batch)
        if command != "source":
            groups.extend(members)
            continue
        first = members[0]
        shared = {key: first[key] for key in ("surface", "logical_request_budget", "required_parameters")}
        recipes = []
        for row in members:
            recipe = row["invocation"]["capability"]
            extra = {key: row[key] for key in shared if row[key] != shared[key]}
            if row["transition_id"] != "source_" + recipe.replace("-", "_"):
                extra["transition_id"] = row["transition_id"]
            for key in ("allowed_modes", "reason_code", "missing_identity_fields"):
                if key in row:
                    extra[key] = row[key]
            if "mode" in row["invocation"]["input"]:
                extra["mode"] = row["invocation"]["input"]["mode"]
            recipes.append({"recipe": recipe, **extra} if extra else recipe)
        groups.append({"command": command, **shared, "recipes": recipes})
    return groups


def compact_navigation(result):
    if result.get("status") != "SUCCESS":
        return result
    out = {**result, "view": "compact"}
    if "transitions" in out:
        available = out.pop("transitions")
        blocked = out.pop("blocked_transitions")
        if available or blocked:
            out["kind"] = (available or blocked)[0]["consumes_kind"]
        out["AVAILABLE"] = _groups(available)
        out["BLOCKED"] = _groups(blocked)
    if out["command"] == "item show":
        out.pop("time_context")  # compatibility alias of requested_time_context
        out["lineage"] = {k: v for k, v in out["lineage"].items() if v not in (None, [], {})}
        facts = out["facts"]
        out["analysis_options"] = analysis_options(kinds=[out["kind"]],
                                                   metrics=bool(facts.get("metrics") or facts.get("timing")))
        attrs = facts.get("attributes")
        if isinstance(attrs, dict) and attrs.get("_omitted_key_count"):
            out["facts"] = {k: v for k, v in facts.items() if k != "attributes"}
            groups = out["facts"].get("groups")
            if out["kind"] == "collection_setting" and isinstance(groups, dict):
                out["facts"].pop("groups")
                out["nonempty_group_count"] = sum(bool(values) for values in groups.values())
            out["attributes"] = {"bounded_preview": "view:full",
                                 "omitted_from_preview": attrs["_omitted_key_count"]}
    if out["command"] == "run show":
        run = dict(out["run"])
        if run["time_context"] == run["requested_time_context"]:
            run.pop("time_context")
        out["run"] = run
        artifacts, kinds = [], []
        for art in out["artifacts"]:
            row = dict(art)
            if "preview" in art:
                row["preview"] = []
                for item in art["preview"]:
                    header = dict(item)
                    header["available_count"] = len(header.pop("transition_ids"))
                    row["preview"].append(header)
                    kinds.append(header["kind"])
            artifacts.append(row)
        out["artifacts"] = artifacts
        out["analysis_options"] = analysis_options([a["name"] for a in artifacts], kinds)
    return out
