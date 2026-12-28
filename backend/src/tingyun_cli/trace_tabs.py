"""Compact local views. Never copy raw parameter values out of a trace."""
from .normalize_database import pick
from .projection import bounded_projection


def trace_tabs(data):
    tabs = {}
    if isinstance(data.get("methodTotalParam"), dict):
        tabs["method_counts"] = pick(data["methodTotalParam"], ("methodTotal", "filterMethodTotal"))
    problems = data.get("suspectedProblemList")
    if isinstance(problems, list):
        tabs["platform_suspicions"] = [pick(p, ("type", "actionGuid", "seq", "metricType", "count", "exclusiveTime"))
                                       for p in problems[:10] if isinstance(p, dict)]
    table = data.get("nodeTableList")
    if isinstance(table, list):
        tabs["method_statistics"] = [pick(r, ("fullName", "count", "exclTime", "avgExclTime", "maxExclTime", "timeRatio"))
                                     for r in table[:10] if isinstance(r, dict)]
    nodes = data.get("nodeMap")
    if isinstance(nodes, dict):
        rows = [n for n in nodes.values() if isinstance(n, dict)]
        tabs["parameterized_nodes"] = sum(bool(n.get("param")) for n in rows)
        tabs["sql_statistics"] = [
            {**pick(n, ("actionGuid", "seq", "execCount", "totalTime", "exclTime")),
             **pick(n["param"], ("operation", "vendor"))}
            for n in rows if n.get("metricType") == "Database" and isinstance(n.get("param"), dict)
        ][:10]
    return {"trace_tabs": bounded_projection(tabs)} if tabs else {}
