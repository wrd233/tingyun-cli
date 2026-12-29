"""Offline, reproducible model payload sample. Run with PYTHONPATH=src from repo root."""
import copy
import json
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import test_v2_efficiency_and_analytics as replay
import test_v15_fullstack_diag as diag
import test_v15_config_governance as config
from tingyun_cli import gateway
from tingyun_cli.gateway_catalog import V2_CAPABILITIES, list_recipes
from tingyun_cli.inline_preview import attach_inline_preview


def size(value):
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode())


def seed(root):
    for kind, identity in {
        "candidate": dict(diag.ACTION, requestType="TX"),
        "business_system_candidate": {"bizSystemId": "101"},
        "instance": diag.INSTANCE, "topology_edge": diag.LINE,
        "database_component": diag.DATABASE,
        "trace": dict(diag.ACTION, actionGuid="1", traceId="2", queryTimestamp=1783430000000),
        "alarm_detail": dict(diag.INSTANCE, targetType="$$application_instance", alarmEventId="1",
                             metric="response", codeIndex=1, policyId="2", policyCheckMode="1",
                             product="apm", eventItems=[{"id": i} for i in range(30)]),
    }.items():
        item = dict(kind=kind, item_ref="i", wire_identity=identity)
        if kind == "candidate":
            item["semantic_kind"] = "WEB_TRANSACTION"
        config.seed(root, kind, kind, [item])
    diag.fleet(root, "fleet", list(range(100, 119)) + [900])
    nodes = [dict(id=str(i), method="work", totalTime=1, exclTime=1) for i in range(1, 400)]
    items = [dict(kind="trace_tree_node", item_ref=f"n{i}", wire_identity=dict(
        diag.ACTION, treeId=str(i), traceId="tree", queryTimestamp=1783430000000)) for i in range(400)]
    tree = dict(id="0", method="root", totalTime=400, exclTime=1, child=nodes)
    diag.finalized(root, "tree", "call_tree", dict(call_tree=dict(treeNode=[tree], nodeMap={}), items=items))
    attrs = config.response_for("collection_settings", "application")["data"]
    assert len(attrs) == 95
    for run, value in (("base", 1), ("app", 0)):
        source = dict(variant="application", bound_identity=dict(bizSystemId=101, applicationId=201))
        rows, _ = diag.normalize_source("collection_settings", {"data": dict(attrs, monitoringEnabled=value)},
                                       source, run_id=run, raw_ref="raw")
        assert len(rows[0]["attributes"]) == 95
        config.seed(root, run, "collection_settings", rows, source=source)
    series = copy.deepcopy(diag.C["host_remote_cpu"]["response_body"])
    series["data"]["series"][0]["data"] = [dict(x=1767000060000 + i * 60000, y=i % 90) for i in range(600)]
    rows, _ = diag.normalize_source("host_chart", series, {"variant": "remote_cpu", "bound_identity": diag.INSTANCE},
                                    run_id="series", raw_ref="raw")
    diag.finalized(root, "series", "host_chart", dict(items=rows))


def parent_pairs(compact):
    """Compare exposed configuration modes to the independent runtime route parents."""
    expected = {(parent or "independent", kind.replace("_", "-"), mode)
                for kind, routes in config.CONFIG_ROUTES.items() if kind != "problem_detail"
                for mode, route in routes.items() for parent in route.parents}
    offered = set()
    for parent in sorted({row[0] for row in expected}):
        if compact:
            choices = list_recipes(view="compact", consumes_kind=parent)["mode"]
        else:
            cursor, choices = "0", {}
            while cursor is not None:
                page = list_recipes(cursor=cursor, consumes_kind=parent)
                choices.update({r["recipe"]: r["modes"] for r in page["recipes"] if "modes" in r})
                cursor = page["next_cursor"]
        offered.update((parent, name, mode) for name, modes in choices.items()
                       if name.replace("-", "_") in config.CONFIG_ROUTES for mode in modes)
    return offered, expected


def replay_chains(root, compact):
    """Observe the existing RFC fixture chains. Only re-project local reads for comparison."""
    execute = gateway.Handler.execute_command
    traces = []

    def observe(handler, args, data, **kwargs):
        original = execute(handler, args, data, **kwargs)
        command = data["command"]
        if command == "status":
            traces.append([])
        measured = original
        if compact and command in ("can", "item show"):
            _, base, opts = gateway.validate_v2_envelope(dict(data, view="compact"), gateway.FIELDS)
            measured = execute(handler, args, base, v2=True, v2_opts=opts)
            assert measured[0] == 200 and measured[1]["actual_request_count"] == 0
        traces[-1].append(size(data) + size(measured[1]))
        return original

    with patch.object(gateway.Handler, "execute_command", observe):
        replay.test_p04_inline_preview_rfc_golden_chains_reduce_calls_without_losing_evidence(root)
    for name, calls in zip(("slow", "alarm"), traces):
        print("RFC", name, len(calls), sum(calls))


def measure(root):
    seed(root)
    server = SimpleNamespace(config_factory=lambda: config.Config("", root, token_provider=lambda: None))
    handler = SimpleNamespace(server=server, reply=lambda code, obj: (code, obj))
    compact = "compact_views" in V2_CAPABILITIES
    replay_chains(root / "replay", compact)
    offered, expected = parent_pairs(compact)
    print("config parent pairs: exposed, incompatible, missing", len(offered), len(offered - expected),
          len(expected - offered))
    results, refs = {}, {}

    def call(label, command, **fields):
        payload = dict(command=command, **fields)
        request = dict(payload)
        if compact and command in ("can", "item show", "run show", "recipes"):
            request["view"] = "compact"
        cmd, base, opts = gateway.validate_v2_envelope(request, gateway.FIELDS)
        args = gateway.command_args(base) if cmd in gateway.FIELDS else None
        code, body = gateway.Handler.execute_command(handler, args, base or request, v2=True, v2_opts=opts)
        assert code == 200 and body["status"] == "SUCCESS", (label, body.get("reason_code"))
        results[label] = size(payload) + size(body)
        print(label, size(body), len(json.dumps(body).encode()), results[label])
        return body

    for run in ("candidate", "business_system_candidate", "instance", "trace", "topology_edge",
                "database_component", "alarm_detail", "tree", "app", "base", "fleet", "series"):
        overview = call("run " + run, "run show", run_id=run)
        ref = overview["artifacts"][0]["preview"][0]["ref"]
        refs[run] = ref
        call("item " + run, "item show", **{"from": ref})
        navigation = call("can " + run, "can", **{"from": ref})
        if run in ("candidate", "business_system_candidate"):
            count = (sum(len(group.get("recipes", [group])) for group in navigation["AVAILABLE"])
                     if compact else len(navigation["transitions"]))
            assert count == (35 if run == "candidate" else 21)
        if run == "candidate":
            call("expanded", "item show", with_transitions=True, **{"from": ref})
        for mode in ("top", "single"):
            receipt = dict(status="SUCCESS", run_id=run)
            preview = attach_inline_preview(receipt, data_root=root, mode=mode)
            print(mode, size(preview) - size(receipt), preview["inline_preview"]["state"])
    cursor, pages, total = "0", 0, 0
    while cursor is not None:
        page = call("catalog", "recipes", **({} if compact else {"cursor": cursor}))
        total += size(page)
        pages += 1
        cursor = page.get("next_cursor")
    print("all recipes", pages, total)
    for recipe in ("collection-settings", "data-items", "error-config", "alarm-delivery", "host-chart",
                   "process-remote-chart", "jvm-chart", "topo-line", "request-deep"):
        call(recipe, "help", recipe=recipe)
    if compact:
        call("one mode", "help", recipe="collection-settings", mode="application")
        call("one chart", "help", recipe="host-chart", chart="remote_cpu")
    call("syntax", "help", target="analyze")
    call("tree", "analyze", analysis="summarize_call_tree", run_id="tree")
    call("fleet", "analyze", analysis="compare_instances", run_id="fleet")
    call("audit", "analyze", analysis="audit_observability_config", run_ids="app")
    call("diff", "analyze", analysis="diff_app_configs", before=refs["base"], incident=refs["app"])
    # Same finalized evidence, selected contracts and analysis outputs on both sides.
    for label, common, exploratory, query in [
        ("stack", ["can candidate", "can instance", "run tree", "run fleet", "tree", "fleet", "host-chart"],
         ["jvm-chart", "process-remote-chart", "syntax"], "chart"),
        ("governance", ["can candidate", "run app", "run base", "audit", "diff", "collection-settings"],
         ["data-items", "error-config", "alarm-delivery", "syntax"], "settings"),
    ]:
        if compact:
            call("filtered", "recipes", query=query)
            exploratory = ["filtered"]
            common[-1] = "one chart" if label == "stack" else "one mode"
        steps = common + exploratory
        print(label, len(steps), sum(results[k] for k in steps))


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        measure(Path(folder))
