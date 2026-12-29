"""Bounded, read-only analysis of finalized Tingyun evidence."""
from bisect import bisect_left
import json
import math
import re
from collections import Counter, defaultdict

from .compare import compare_instances, diff_call_trees
from .item_catalog import artifact_items
from .local_analytics import (
    LocalAnalyticsError, MAX_ANALYZE_OUTPUT_BYTES, _BoundedReader, _check_output_budget,
    _error_response, _item_metrics,
)
from .refs import EvidenceRef
from .privacy import scrub

MAX_NODES = 2048
MAX_DEPTH = 32
SCOPE = ("bizSystemId", "applicationId", "actionId", "actionType")
LITERAL = re.compile(r"'(?:''|[^'])*'|\b(?:0x[0-9a-f]+|\d+(?:\.\d+)?)\b", re.I)


def _require(ok, reason="INCOMPARABLE"):
    if not ok:
        raise LocalAnalyticsError(reason)


def _resolve_tree(reader, value):
    trace = None
    if "/" in value:
        ref, item, art, _ = reader.resolve_item(value)
        if art.get("kind") == "call_tree" and item.get("kind") == "trace_tree_node":
            return ref.run_id, art
        _require((item.get("kind") or item.get("item_type")) in ("trace", "trace_locate"))
        trace = item["wire_identity"]
        _require(trace.get("traceId"))
        if reader.index is None:
            raw = reader.read_bytes(reader.data_root / "runs.jsonl")
            reader.index = [json.loads(line) for line in raw.splitlines() if line.strip()]
            json.dumps(reader.index, allow_nan=False)
        candidates = {row["run_id"] for row in reader.index
                      if row.get("requested_action") == "inspect_call_tree"
                      and row.get("status") in ("SUCCESS", "PARTIAL")
                      and row.get("source_run_id") == ref.run_id and row.get("source_item_ref") == ref.item_ref}
        _require(len(candidates) == 1, "REF_UNAVAILABLE")
        value = candidates.pop()
    manifest, artifacts = reader.read_run(value)
    trees = [a for a in artifacts if a.get("kind") == "call_tree" and a["status"] == "SUCCESS"]
    _require(len(trees) == 1, "REF_UNAVAILABLE")
    art = trees[0]
    if trace:
        parent = dict(run_id=ref.run_id, item_ref=ref.item_ref)
        _require(manifest.get("source") == parent and art["data"].get("source_item") == parent)
        tree_identity = _identity(art)
        _require(tree_identity.get("traceId") == str(trace["traceId"]))
        _require(all(str(trace[k]) == tree_identity.get(k) for k in SCOPE if trace.get(k)))
    return value, art


def _identity(art):
    result = {}
    data = art["data"]
    sources = [art.get("scope") or {}, art.get("wire_identity") or {}, data.get("wire_identity") or {},
               data.get("call_tree") or {}]
    sources.extend(item.get("wire_identity") or {} for item in artifact_items(art))
    for source in sources:
        for key in (*SCOPE, "traceId"):
            val = source.get(key)
            if val not in ("", None):
                _require(type(val) in (int, str) and result.setdefault(key, str(val)) == str(val))
    return result


def _category(metric):
    lower = metric.lower()
    for category, tokens in (("NoSQL", ("nosql", "redis", "mongo")), ("Database", ("database", "sql", "jdbc")),
                             ("External", ("external", "http", "rpc")), ("Async", ("async", "queue"))):
        if any(token in lower for token in tokens):
            return category
    return "Code"


def _ms(value):
    _require(type(value) in (int, float) and math.isfinite(value) and value >= 0)
    return value


def _signature(raw, category):
    name = raw.get("sql") or raw.get("metricName") or raw.get("method") or raw.get("name") or "<unnamed>"
    if category == "External":
        name = name.split("?", 1)[0]
    if category == "Code" and raw.get("clazz"):
        name = raw["clazz"] + "." + name
    name = " ".join(LITERAL.sub("?", name).split())
    return scrub(name.lower() if category == "Database" else name)


def _tree(reader, value):
    run, artifact = _resolve_tree(reader, value)
    data = artifact["data"]["call_tree"]
    _require(isinstance(data, dict) and any(k in data for k in ("treeNode", "name", "method", "metricName")))
    roots = data.get("treeNode", [data])
    if isinstance(roots, dict):
        roots = [roots]
    details = data.get("nodeMap") or {}
    _require(isinstance(roots, list) and roots and isinstance(details, dict))
    _require(len(details) <= MAX_NODES and len(artifact_items(artifact)) <= MAX_NODES, "INPUT_BUDGET")
    refs = defaultdict(list)
    for item in artifact_items(artifact):
        tree_id = (item.get("wire_identity") or {}).get("treeId")
        if tree_id is not None:
            refs[str(tree_id)].append(str(EvidenceRef(run, item["item_ref"])))
    flat = {}

    def visit(children, path):
        _require(isinstance(children, list))
        _require(len(flat) + len(children) <= MAX_NODES and (not children or len(path) < MAX_DEPTH), "INPUT_BUDGET")
        siblings = Counter()
        nodes = []
        for row in children:
            _require(isinstance(row, dict))
            _require(len(flat) < MAX_NODES, "INPUT_BUDGET")
            key = str(row.get("id", row.get("treeId", "")))
            raw = {**row, **details.get(key, {})}
            metric = str(raw.get("metricType") or raw.get("metric_type") or "Method")
            category = _category(metric)
            name = _signature(raw, category)
            signature = metric, name
            node_path = path + ((metric, name, siblings[signature]),)
            siblings[signature] += 1
            node = dict(path_key=node_path, name=name, metric_type=metric, category=category, depth=len(node_path),
                        ref=refs[key].pop(0) if refs[key] else None, tree_id=key or None)
            flat[node_path] = node
            nodes.append(node)
            sub = visit(row.get("child") or row.get("children") or [], node_path)
            child_time = sum(c["duration_ms"] or 0 for c in sub)
            total = raw.get("totalTime", raw.get("duration_ms", raw.get("duration")))
            excl = raw.get("exclTime", raw.get("exclusive_ms"))
            complete_children = all(c["duration_ms"] is not None for c in sub)
            duration = _ms(total) if total is not None else None
            exclusive = _ms(excl) if excl is not None else None
            if complete_children and duration is not None and exclusive is None:
                exclusive = max(0, duration - child_time)
            if complete_children and duration is None and exclusive is not None:
                duration = child_time + exclusive
            error = any(raw.get(k) for k in ("exception", "exceptions", "error", "errorCount", "hasError",
                                           "exceptionCount", "errorName", "exceptionClass", "hasException", "abnormal"))
            error = error or bool(re.fullmatch(r"[45][0-9]{2}", str(raw.get("status"))))
            count = raw.get("execCount") or raw.get("count") or 1
            node.update(duration_ms=duration, exclusive_ms=exclusive, children=sub, exception=error,
                        count=count if type(count) is int and count > 0 else 1,
                        error_below=any(c["exception"] or c["error_below"] for c in sub),
                        cost=(exclusive or 0) + max((c["cost"] for c in sub), default=0))
        return nodes

    children = visit(roots, ())
    duration = data.get("totalTime")
    if duration is None and all(c["duration_ms"] is not None for c in children):
        duration = sum(c["duration_ms"] for c in children)
    tree = dict(path_key=(), name="root", children=children,
                duration_ms=_ms(duration) if duration is not None else None)
    return tree, flat, _identity(artifact)


def _span(node):
    return {**{key: node[key] for key in ("ref", "tree_id", "metric_type", "duration_ms", "exclusive_ms", "depth")},
            "name": node["name"][:120]}


def _summary(reader, value):
    tree, flat, identity = _tree(reader, value)
    critical = []
    node = tree
    while node["children"]:
        node = max(node["children"], key=lambda c: c["cost"])
        critical.append(_span(node))
    totals, groups = Counter(), defaultdict(list)
    for node in flat.values():
        if node["exclusive_ms"] is not None:
            totals[node["category"]] += node["exclusive_ms"]
        if node["category"] != "Async" and node["name"] != "<unnamed>":
            groups[node["metric_type"], node["name"]].append(node)
    repeated = []
    for (metric, name), nodes in groups.items():
        count = sum(n["count"] for n in nodes)
        if count >= 3:
            total = sum(n["duration_ms"] for n in nodes) if all(n["duration_ms"] is not None for n in nodes) else None
            excl = sum(n["exclusive_ms"] for n in nodes) if all(n["exclusive_ms"] is not None for n in nodes) else None
            repeated.append(dict(metric_type=metric, normalized_signature=name[:120], count=count,
                                 total_ms=total, exclusive_ms=excl,
                                 mean_ms=total / count if total is not None else None, representative_ref=nodes[0]["ref"],
                                 tree_id=nodes[0]["tree_id"]))
    ranked = sorted((n for n in flat.values() if n["exclusive_ms"] is not None), key=lambda n: -n["exclusive_ms"])
    errors = sorted((n for n in flat.values() if n["exception"]), key=lambda n: -n["depth"])
    total = sum(totals.values())
    return dict(node_count=len(flat), duration_ms=tree["duration_ms"], identity=identity,
                missing_exclusive_count=len(flat) - len(ranked), critical_path=critical if ranked else [], top_exclusive=[_span(n) for n in ranked[:10]],
                categories={k: dict(exclusive_ms=v, percent=100*v/total if total else None)
                            for k, v in sorted(totals.items())},
                n_plus_one=sorted(repeated, key=lambda n: -(n["total_ms"] or 0))[:10],
                exceptions=[_span(n) for n in errors[:10]],
                root_cause_spans=[_span(n) for n in errors if not n["error_below"]][:10])


def _diff(reader, before, incident):
    left, old, a = _tree(reader, before)
    right, new, b = _tree(reader, incident)
    _require(all(k in a for k in SCOPE[:3]) and all(a.get(k) == b.get(k) for k in SCOPE))
    _require(left["duration_ms"] is not None and right["duration_ms"] is not None)
    compared = diff_call_trees(left, right, stable_paths=True)
    amplified = []
    for key, ratio in compared["duration_amplification"].items():
        if not key or new[key]["duration_ms"] is None or old[key]["duration_ms"] is None:
            continue
        delta = new[key]["duration_ms"] - old[key]["duration_ms"]
        if delta > 0:
            amplified.append(dict(_span(new[key]), before_ms=old[key]["duration_ms"],
                                  before_ref=old[key]["ref"], delta_ms=delta, amplification=ratio))

    def subtrees(nodes, other):
        return [_span(n) for n in nodes if len(n["path_key"]) == 1 or n["path_key"][:-1] in other][:10]

    return dict(scope_verified=True, before_ms=left["duration_ms"], incident_ms=right["duration_ms"],
                delta_ms=right["duration_ms"] - left["duration_ms"],
                top_amplified=sorted(amplified, key=lambda n: -n["delta_ms"])[:10],
                added_subtrees=subtrees(compared["abnormal_only"], old),
                missing_subtrees=subtrees(compared["baseline_only"], new))


ALIASES = {
    "p50": ("p50", "responseTimeP50"), "p95": ("p95", "responseTimeP95"),
    "p99": ("p99", "responseTimeP99"), "error_rate": ("error_rate", "errorRate", "errorRequestRate"),
    "throughput": ("throughput", "rpm"), "cpu": ("cpu", "cpu_usage", "cpu_pct", "cpuUsage", "usedCpu"),
    "memory": ("memory", "memory_usage", "memory_pct", "memoryUsage", "memoryRate", "usedMemory"),
}
# Explicit triage thresholds, in milliseconds or percentage points. Not an SLA.
LIMITS = dict(p50=1000, p95=1000, p99=2000, error_rate=5, cpu=90, memory=90)


def _peer_median(ordered, value):
    # Remove exactly one occurrence, without sorting a new peer list for each instance.
    skip = bisect_left(ordered, value)
    size = len(ordered) - 1
    a, b = (size - 1) // 2, size // 2
    return (ordered[a + (a >= skip)] + ordered[b + (b >= skip)]) / 2


def _instance_window(item, art, manifest):
    # A relative expression alone (e.g. last_60m) is not a shared window.
    for record in (item, art, manifest):
        context = record.get("time_context") or record.get("requested_time_context")
        if not isinstance(context, dict):
            continue
        resolved = context.get("resolved") or {}
        endpoint = context.get("endpoint") or {}
        start = resolved.get("start_time")
        end = resolved.get("end_time") or endpoint.get("endTime")
        period = endpoint.get("timePeriod")
        if end and (start or type(period) is int and period > 0):
            return start, end, period
    return None


def _instances(reader, ids):
    _require(1 <= len(ids) <= 8 and len(set(ids)) == len(ids), "INPUT_BUDGET")
    records, scope, units = {}, set(), {}
    for run in ids:
        manifest, artifacts = reader.read_run(run)
        matches = [a for a in artifacts if a["kind"] in ("instance_context", "instance_metrics", "application_instances")]
        _require(len(matches) == 1)
        art = matches[0]
        for item in artifact_items(art):
            _require((item.get("kind") or item.get("item_type")) == "instance")
            wire = item["wire_identity"]
            _require(all(wire.get(k) for k in ("bizSystemId", "applicationId", "instanceId")))
            window = _instance_window(item, art, manifest)
            _require(len(ids) == 1 or window is not None)
            scope.add((str(wire["bizSystemId"]), str(wire["applicationId"]), window))
            _require(len(scope) == 1)
            instance = str(wire["instanceId"])
            _require(instance not in records)
            values = _item_metrics(item)
            metrics = dict.fromkeys(ALIASES)
            for key, aliases in ALIASES.items():
                for alias in aliases:
                    if alias in values and values[alias][0] is not None:
                        val, unit, agg = values[alias]
                        if unit == "unknown" and key.startswith("p"):
                            unit = "ms"
                        if unit == "unknown" and key in ("cpu", "memory") and alias != "usedMemory" and not isinstance(
                                item["metrics"].get(alias), dict):
                            unit = "percent"
                        _require(val >= 0 and units.setdefault(key, (unit, agg)) == (unit, agg))
                        metrics[key] = val
                        break
            records[instance] = dict(instance_id=instance, source_refs=[str(EvidenceRef(run, item["item_ref"]))],
                                     metrics=metrics)
    compared = compare_instances(records.values())
    rows = compared["items"]
    common = [k for k in ALIASES if rows and all(row["metrics"][k] is not None for row in rows)]
    high = [k for k in common if k in LIMITS and units[k][0] == ("ms" if k.startswith("p") else "percent")
            and all(row["metrics"][k] >= LIMITS[k] for row in rows)]
    ordered = {k: sorted(r["metrics"][k] for r in rows) for k in common}
    outliers = []
    for row in rows:
        reasons = []
        for k in common:
            if len(rows) < 2:
                continue
            val = row["metrics"][k]
            peers = _peer_median(ordered[k], val)
            if val > 0 and val >= 2 * peers and val - peers >= (1 if k == "error_rate" else 5):
                reasons.append(dict(metric=k, value=val, peer_median=peers))
        if reasons:
            outliers.append(dict(instance_id=row["scope"]["instance_id"], reasons=reasons))
    verdict = "BALANCED"
    if len(rows) < 2 or not common:
        verdict = "INSUFFICIENT_DATA"
    elif high:
        verdict = "FLEET_WIDE_DEGRADATION"
    elif len(outliers) == 1:
        verdict = "SINGLE_INSTANCE_SKEW"
    elif outliers:
        verdict = "INSUFFICIENT_DATA"
    return dict(verdict=verdict, instance_count=len(rows), instances=rows[:32], outliers=outliers[:10],
                truncated=len(rows) > 32 or len(outliers) > 10, common_metrics=common,
                fleet_signals=high, thresholds=LIMITS,
                units={k: u[0] for k, u in units.items()}, completeness=compared["completeness"])


def analyze(data_root, options):
    mode = options["analysis"]
    reader = _BoundedReader(data_root)
    try:
        if mode == "summarize_call_tree":
            _require(bool(options.get("run_id")) != bool(options.get("trace")))
            refs = [options.get("run_id") or options["trace"]]
            result = _summary(reader, refs[0])
        elif mode == "diff_call_trees":
            refs = [options["before"], options["incident"]]
            result = _diff(reader, *refs)
        else:
            _require(bool(options.get("run_id")) != bool(options.get("run_ids")))
            refs = [options["run_id"]] if options.get("run_id") else options["run_ids"].split(",")
            _require(not options.get("run_ids") or len(refs) >= 2)
            result = _instances(reader, refs)
        payload = dict(schema_version=2, command="analyze", analysis=mode, status="SUCCESS",
                       actual_request_count=0, source_refs=refs, **result)
        while len(json.dumps(payload, allow_nan=False).encode()) > MAX_ANALYZE_OUTPUT_BYTES:
            lists = [v for k, v in result.items() if isinstance(v, list) and len(v) > 1
                     and k not in ("common_metrics", "fleet_signals", "critical_path")]
            if not lists and len(result.get("critical_path", [])) > 1:
                lists.append(result["critical_path"])
            if not lists:
                break
            max(lists, key=len).pop()
            payload["truncated"] = True
        return _check_output_budget(payload, mode)
    except LocalAnalyticsError as exc:
        return _error_response(mode, exc.reason_code)
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError, RecursionError):
        return _error_response(mode, "INCOMPARABLE")


def analyze_summarize_call_tree(data_root, *, run_id=None, trace=None):
    return analyze(data_root, dict(analysis="summarize_call_tree", run_id=run_id, trace=trace))


def analyze_diff_call_trees(data_root, *, before, incident):
    return analyze(data_root, dict(analysis="diff_call_trees", before=before, incident=incident))


def analyze_compare_instances(data_root, *, run_id=None, run_ids=None):
    return analyze(data_root, dict(analysis="compare_instances", run_id=run_id, run_ids=run_ids))
