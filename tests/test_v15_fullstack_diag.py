"""Captured contracts, exact parent lineage, and zero-write Gateway v2 analysis."""
import copy
import json
from pathlib import Path
from threading import Thread
from unittest.mock import patch

import pytest

from tingyun_cli.commands import run_investigate, run_source_capability
from tingyun_cli.diag_sources import CHARTS, DIAG_ROUTES, diag_route_endpoints
from tingyun_cli.gateway import Gateway, command_args
from tingyun_cli.gateway_catalog import recipe_spec
from tingyun_cli.local_analytics import run_local_analysis
from tingyun_cli.safety import ADVANCED_SOURCE_READ_ENDPOINTS, assert_source_read_endpoint
from tingyun_cli.source_normalization import normalize_source
from tingyun_cli.storage import RunStore
from tingyun_cli.transitions import transition_policy_for_kind
from tingyun_cli.upstream_governor import UpstreamGovernor
from test_new_sources_2026_08_05 import FakeTransport, _config, _write_item_run, _read_artifact
from test_v2_efficiency_and_analytics import _post

HERE = Path(__file__).parent
CAPTURE = json.loads((HERE / "fixtures/capture_2026_12_29_diag_deep/contracts.json").read_text())
C = CAPTURE["contracts"]
INDEX = json.loads((HERE.parent / "research/protocol/endpoint-contracts.yaml").read_text())
WINDOW = "2026-12-29 14:00..2026-12-29 15:00"
APP = dict(bizSystemId="101", applicationId="201")
INSTANCE = dict(APP, instanceId="301", hostId="501", processName="java-orders-svc", ip="192.0.2.11", env="prod-dc1")
EDGE = dict(bizSystemId="101", callerBizSystemId="101", calleeBizSystemId="102")
DATABASE = dict(bizSystemId="101", componentSubtype="PostgreSQL", componentType="Database",
                componentName="db.example.invalid:5432", dataType="COMP", applicationId="201",
                opName=C["db_info"]["request_body"]["opName"])
NOSQL = dict(DATABASE, componentType="NoSQL", componentSubtype="Redis")
LINE = dict(EDGE, callerApplicationId="201", calleeApplicationId="202", callerActionId="401",
            callerActionType="TX", calleeActionId="402", calleeActionType="IF")
ACTION = dict(APP, actionId="401", actionType="TX")
SOURCES = {
    "instance_metrics": ("application", APP), "instance_meta": ("instance", INSTANCE),
    "host_info": ("instance", INSTANCE), "host_chart": ("instance", INSTANCE),
    "process_remote_chart": ("instance", INSTANCE), "jvm_thread_pools": ("instance", INSTANCE),
    "app_backtrace": ("candidate", APP), "app_service_flow": ("candidate", APP),
    "topo_line": ("topology_edge", LINE), "edge_traces": ("business_system", EDGE),
    "background_list": ("background_action", dict(ACTION, actionType="BG")),
    "db_deep": ("database_component", DATABASE), "nosql_deep": ("nosql_component", NOSQL),
    "request_deep": ("candidate", ACTION),
}
# Match each variant to independent capture names. The last nine routes have session evidence.
CASES = {
    "instance_metrics": "instance_metrics", "instance_meta": "instance_meta host_by_ip_env",
    "jvm_thread_pools": "jvm_thread_pools thread_state_diagram cpu_state_diagram",
    "host_info": "host_info host_up host_devices host_log_paths",
    "host_chart": " ".join(k for k in C if k.startswith(("host_druid_", "host_remote_"))),
    "process_remote_chart": " ".join(k for k in C if k.startswith("process_remote_")),
    "app_backtrace": "app_backtrace", "app_service_flow": "app_service_flow",
    "topo_line": "topo_app_up_list topo_app_down_list topo_app_up_chart topo_app_down_chart "
                 "topo_app_edge_overview topo_app_edge_response topo_app_edge_throughput topo_app_edge_error",
    "edge_traces": "edge_action_trace_biz",
    "background_list": "background_list action_graph top_response_time_ms top_error top_throughput",
    "db_deep": "db_info db_graph db_action_names db_app_names db_idc db_chart_resp_throughput db_chart_error",
    "nosql_deep": "nosql_components nosql_overview nosql_analysis nosql_graph nosql_action_names "
                  "nosql_app_names nosql_chart_resp_throughput nosql_trace",
    "request_deep": "response_time_breakdown_table response_time_breakdown_trend database_nosql_external_metric "
                    "request_instance_overview request_host_overview action_affect_users",
}
OBSERVED = [(k, mode, name) for k, names in CASES.items() for mode, name in zip(DIAG_ROUTES[k], names.split())]
SESSION = [(k, mode) for k in DIAG_ROUTES for mode in DIAG_ROUTES[k] if not any(
    (k, mode) == pair[:2] for pair in OBSERVED)]


def parent(store, kind, wire):
    return _write_item_run(store, dict(kind=kind, item_ref="sample", wire_identity=wire)), "sample"


def invoke(store, ref, recipe, response, **options):
    tx = FakeTransport([response])
    result = run_source_capability(store=store, config=_config(store.root), transport=tx, capability=recipe,
                                   source_run_id=ref[0], source_item_ref=ref[1], time_context_value=WINDOW, **options)
    assert len(tx.requests) == 1, result
    return tx.requests[0], _read_artifact(store.root, result, recipe + ".json"), result["run_id"]


def params(recipe, mode):
    if mode == "default":
        return {}
    return {"chart" if recipe in CHARTS else "mode": mode}


def assert_shape(actual, expected):
    if isinstance(expected, dict):
        assert actual.keys() == expected.keys()
        for k, v in expected.items():
            assert_shape(actual[k], v)
    elif isinstance(expected, list):
        assert len(actual) == len(expected)
        for a, b in zip(actual, expected):
            assert_shape(a, b)
    elif isinstance(expected, str) and expected.startswith("sample-"):
        assert isinstance(actual, str) and not actual.startswith("sample-")
    else:
        assert type(actual) is type(expected) and actual == expected


@pytest.mark.parametrize("recipe,mode,name", OBSERVED)
def test_capture(tmp_path, recipe, mode, name):
    store = RunStore(tmp_path)
    kind, wire = SOURCES[recipe]
    if name == "nosql_components":
        kind, wire = "business_system_candidate", {"bizSystemId": "101"}
    response = C[name]["response_body"]
    request, art, run = invoke(store, parent(store, kind, wire), recipe, response, **params(recipe, mode))
    assert art["source"]["variant"] == mode
    assert request["runtime_surface"] == "ADVANCED_SOURCE"
    assert_source_read_endpoint(request["method"], request["path"])
    for key in ("path", "method", "body_kind", "query", "body"):
        expected = copy.deepcopy(C[name]["request_body" if key == "body" else key])
        if isinstance(expected, dict) and expected.get("timePeriod") == "30":
            expected["timePeriod"] = "60"
        if name.startswith("top_") and key == "body":
            expected["labels"]["applicationIds"] = [201]
        assert_shape(request[key], expected)
    if recipe in ("app_service_flow", "app_backtrace", "instance_metrics"):
        assert request["body"]["labels"]["applicationIds"] == ["201"]
    if recipe == "process_remote_chart":
        assert request["body"]["name"] == INSTANCE["processName"]
    command_args(dict(command="source", recipe=recipe.replace("_", "-"), time_context=WINDOW,
                      **{"from": "run/sample"}, **params(recipe, mode)))
    if name == "nosql_trace":
        assert art["status"] == "EMPTY"
    else:
        assert art["status"] == "SUCCESS" and art["data"]["items"], art
    for item in art["data"]["items"]:
        assert item["source_run_id"] == run and transition_policy_for_kind(item["kind"]) != "UNSUPPORTED"
    key = "result" if "result" in response else "data"
    _, empty, _ = invoke(store, parent(store, kind, wire), recipe, {key: []}, **params(recipe, mode))
    assert empty["status"] == "EMPTY" and empty["data"]["items"] == []


@pytest.mark.parametrize("recipe,mode", SESSION)
def test_verified_session_contracts(tmp_path, recipe, mode):
    store = RunStore(tmp_path)
    source = ("candidate", ACTION)
    if mode.startswith("ext-"):
        source = ("external_dependency", dict(ACTION, componentType="External", componentSubtype="https", opName="GET"))
    data = {"content": [{"count": 2, "userId": "private", "logAk": "secret-test"}]}
    if mode.endswith(("-chart", "-decompose")):
        data = {"series": [{"name": "response", "data": [{"x": 1, "y": 2}]}]}
    req, art, _ = invoke(store, parent(store, *source), recipe, {"code": 200, "data": data}, mode=mode)
    entry = next(e for e in INDEX["endpoints"] if e["path"] == req["path"])
    assert (entry["method"], entry["access"], entry["verification"]) == (req["method"], "READ", "VERIFIED")
    assert req["body_kind"] == ("form" if entry["request"]["body_kinds"] else "none")
    for key in ("body", "query"):
        assert set(req[key] or {}) == {x["name"] for x in entry["request"][key + "_parameters"]}
    assert art["status"] == "SUCCESS"
    assert "secret-test" not in json.dumps(art) and "private" not in json.dumps(art)
    data = req["body"] or req["query"]
    if mode.startswith("ext-"):
        assert data["txBizSystemId"] == "101" and data["txActionId"] == data["txApplicationId"] == "0"
        if mode == "ext-down-chart":
            assert data["actionId"] == "0" and data["opName"] == "GET"
    elif mode.endswith("-data"):
        assert data["errorFilter"] == "0" and data["groupByActionId"] == "false"
        assert data.get("dataItem", data.get("groupByUserId")) == "true"
    _, empty, _ = invoke(store, parent(store, *source), recipe, {"code": 200, "data": []}, mode=mode)
    assert empty["status"] == "EMPTY"


def test_allowlist_and_coverage():
    assert len(CASES) == len(DIAG_ROUTES) == 14 and len(SESSION) == 9
    assert {name for _, _, name in OBSERVED} == set(C) - {
        "edge_action_trace_app", "search_log_trace_nonempty", "jvm_thread_pool_chart", "call_tree_if", "trace_detail_if"}
    pairs = {(C[n]["method"], C[n]["path"]) for _, _, n in OBSERVED}
    for e in INDEX["endpoints"]:
        if e["path"] in {DIAG_ROUTES[k][m] for k, m in SESSION}:
            pairs.add((e["method"], e["path"]))
    assert pairs == diag_route_endpoints() <= ADVANCED_SOURCE_READ_ENDPOINTS
    for method, path in pairs:
        with pytest.raises(ValueError):
            assert_source_read_endpoint("GET" if method == "POST" else "POST", path)
        if "//" in path:
            with pytest.raises(ValueError):
                assert_source_read_endpoint(method, path.replace("//", "/"))


@pytest.mark.parametrize("recipe", SOURCES)
def test_block_before_http(tmp_path, recipe):
    store = RunStore(tmp_path)
    kind, wire = SOURCES[recipe]
    tx = FakeTransport([])
    valid = params(recipe, next(iter(DIAG_ROUTES[recipe])))
    for identity, opts in [({}, valid), (wire, {"mode": "invalid"}), (wire, {"chart": "bogus"})]:
        run, item = parent(store, kind, identity)
        result = run_source_capability(store=store, config=_config(tmp_path), capability=recipe, transport=tx,
                                       source_run_id=run, source_item_ref=item, time_context_value=WINDOW, **opts)
        assert result["status"] == "BLOCKED" and not tx.requests


def test_instance_multi_hop(tmp_path):
    store = RunStore(tmp_path)
    start = parent(store, "application", APP)
    _, art, run = invoke(store, start, "instance_metrics", C["instance_metrics"]["response_body"])
    item = art["data"]["items"][0]
    assert item["wire_identity"]["instanceId"] == 501 and item["wire_identity"]["hostId"] == 501
    assert item["metrics"]["p99"]["value"] == 12.5
    ref = run, item["item_ref"]
    req, art, run = invoke(store, ref, "instance_meta", C["instance_meta"]["response_body"])
    assert req["body"]["labels"]["instanceIds"] == ["501"]
    item = art["data"]["items"][0]
    assert item["attributes"]["tabs"] and item["wire_identity"]["instanceId"] == 501
    ref = run, item["item_ref"]
    for recipe, key, opts in (("host_info", "host_info", {}), ("host_chart", "host_remote_cpu", {"chart": "remote_cpu"}),
                              ("process_remote_chart", "process_remote_cpu", {"chart": "cpu"})):
        req, art, _ = invoke(store, ref, recipe, C[key]["response_body"], **opts)
        assert art["status"] == "SUCCESS" and req["body"]["id"] == "501"
        if recipe == "process_remote_chart":
            assert req["body"]["name"] == "java-orders-svc" and "containerName" not in req["body"]
    pools = copy.deepcopy(C["jvm_thread_pools"]["response_body"])
    # These contracts were independently anonymized. A stale pool response must not rebind the instance.
    assert invoke(store, ref, "jvm_thread_pools", pools)[1]["status"] == "FAILED"
    for row in pools["data"]:
        row["instanceId"] = 501
    _, art, run = invoke(store, ref, "jvm_thread_pools", pools)
    pool = art["data"]["items"][0]
    category = pool["wire_identity"]["metricCategory"]
    req, chart, _ = invoke(store, (run, pool["item_ref"]), "jvm_chart", C["jvm_thread_pool_chart"]["response_body"],
                            chart="thread_pool")
    assert req["body"] == dict(C["jvm_thread_pool_chart"]["request_body"], instanceId="501")
    assert chart["data"]["items"][0]["charts"][0]["chart"] == category
    tx = FakeTransport([])
    blocked = run_source_capability(store=store, config=_config(tmp_path), capability="jvm_chart", transport=tx,
                                    chart="thread_pool", source_run_id=ref[0], source_item_ref=ref[1],
                                    time_context_value=WINDOW)
    assert blocked["status"] == "BLOCKED" and not tx.requests


def test_edge_to_trace(tmp_path):
    store = RunStore(tmp_path)
    start = parent(store, "business_system", EDGE)
    _, art, run = invoke(store, start, "topo_line", C["topo_app_up_list"]["response_body"])
    edge = art["data"]["items"][0]
    assert all(str(edge["wire_identity"][k]) == v for k, v in EDGE.items())
    req, traces, run = invoke(store, (run, edge["item_ref"]), "edge_traces",
                              C["edge_action_trace_app"]["response_body"], page=2, page_size=5,
                              sort_field="timestamp", sort_direction="ASC")
    assert req["body"]["callerApplicationId"] == "201" and req["body"]["pageNumber"] == "2"
    assert req["body"]["pageSize"] == "5" and req["body"]["sortDirection"] == "asc"
    trace = traces["data"]["items"][0]
    assert trace["wire_identity"]["traceId"] == "501"
    assert {"inspect_call_tree", "investigate_trace"} <= set(trace["available_actions"])
    for action, fixture in (("inspect_call_tree", "call_tree_if"), ("investigate_trace", "trace_detail_if")):
        tx = FakeTransport([C[fixture]["response_body"]])
        result = run_investigate(store=store, config=_config(tmp_path), action=action, source_run_id=run,
                                 source_item_ref=trace["item_ref"], transport=tx)
        assert result["status"] == "SUCCESS"
        assert tx.requests[0]["body"]["traceId"] == "501"
        expected = dict(C[fixture]["request_body"], traceId="501", queryTimestamp=str(trace["wire_identity"]["queryTimestamp"]))
        assert_shape(tx.requests[0]["body"], expected)
        assert tx.requests[0]["path"] == C[fixture]["path"]
    summary = run_local_analysis(tmp_path, dict(analysis="summarize_call_tree", trace=run + "/" + trace["item_ref"]))
    assert summary["status"] == "SUCCESS" and summary["node_count"] > 1


def test_trees_and_polish(tmp_path):
    store = RunStore(tmp_path)
    start = parent(store, "application", APP)
    data = copy.deepcopy(C["app_backtrace"]["response_body"])
    data["data"][0]["actionBacktrace"][0]["traceId"] = "sample-trace"
    _, art, _ = invoke(store, start, "app_backtrace", data)
    items = art["data"]["items"]
    assert {"application", "instance", "upstream_ip", "trace"} <= {x["kind"] for x in items}
    assert next(x for x in items if x["kind"] == "trace")["wire_identity"]["traceId"] == "sample-trace"
    _, art, _ = invoke(store, start, "app_service_flow", C["app_service_flow"]["response_body"])
    root, child = art["data"]["items"][:2]
    assert child["parent_item_ref"] == root["item_ref"] and "hasProblem" in child["attributes"]
    trace = parent(store, "trace", dict(APP, traceId="9000000001"))
    contract = C["search_log_trace_nonempty"]
    req, art, _ = invoke(store, trace, "trace_logs", contract["response_body"])
    assert req["query"] == contract["query"]
    assert req["body"] == dict(contract["request_body"], startTime=art["time_context"]["resolved"]["start_epoch_ms"],
                               endTime=art["time_context"]["resolved"]["end_epoch_ms"])
    log = art["data"]["items"][0]
    assert log["attributes"]["severityText"] == "ERROR" and log["observed_time"]["timestamp"] == "sample-str-1"
    assert log["match_scope"] == "APPLICATION_WINDOW"
    alarm = json.loads((HERE / "fixtures/semantic_polish/alarm_detail_instance.json").read_text())
    alarm["data"]["metrics"].append({"metric": "missing-code"})
    _, art, _ = invoke(store, parent(store, "alarm_event", {"alarmEventId": "evt"}), "alarm_detail", alarm)
    assert art["chartable_item_refs"] == ["alarm-detail-0001"]
    assert [x["has_metric_series"] for x in art["data"]["items"]] == [True, False]

    def normalize(kind, data, **source):
        return normalize_source(kind, {"data": data}, source, run_id="run", raw_ref="raw")
    rows, extra = normalize("alarm_metric_series", {"chart": {"yAxis": [{"tickUnit": "ms"}],
                            "series": [{"name": "i18n.legend." + key, "data": [{"y": 9}]}
                                       for key in ("actual", "threshold")]}})
    assert [x["series_name"] for x in rows] == ["actual", "threshold"]
    assert rows[0]["raw_series_key"] == "i18n.legend.actual" and extra["metric"]["unit"] == "ms"
    rows, _ = normalize("trace_sql", {"sql": "SELECT ? ..[123 more chars]"})
    assert rows[0]["truncated"] and rows[0]["truncated_more_chars"] == 123
    rows, _ = normalize("jvm_chart", {"GC": {"data": {"series": [
        {"name": "GC", "data": [{"y": 2}]}, {"name": "GC", "data": [{"y": 20}]}]}}}, chart="gc")
    assert [s["name"] for s in rows[0]["charts"][0]["series"]] == ["GC / count", "GC / duration"]


def finalized(root, run, kind, data):
    directory = root / "runs" / run
    evidence = directory / "evidence"
    evidence.mkdir(parents=True)
    artifact = dict(kind=kind, status="SUCCESS", data=data)
    (evidence / "sample.json").write_text(json.dumps(artifact))
    decl = dict(kind=kind, status="SUCCESS", path="evidence/sample.json")
    manifest = dict(run_id=run, overall="SUCCESS", artifacts=[decl],
                    time_context=dict(endpoint=dict(timePeriod=60, endTime="2026-12-29 15:00")))
    (directory / "manifest.json").write_text(json.dumps(manifest))
    return directory


def call_tree(root, run, *, factor=1, action="401", tree=None):
    old = factor == 1
    if tree is None:
        children = [dict(id=str(i), method=f"select demo where id = {i}", totalTime=10 * factor,
                         metricType="Database", hasException=i == 1) for i in range(1, 4)]
        children += [dict(id="4", method="cache" if old else "payment", metricType="External", totalTime=4)]
        tree = dict(id="0", method="handler", totalTime=40 * factor, exclTime=6, child=children, errorCount=1)
    nodes = [dict(kind="trace_tree_node", item_ref=f"n{i}", wire_identity=dict(ACTION, treeId=str(i),
                  traceId=run, actionId=action)) for i in range(5)]
    return finalized(root, run, "call_tree", dict(call_tree=dict(treeNode=[tree], nodeMap={}), items=nodes))


def fleet(root, run, latencies, start=0):
    rows = [dict(kind="instance", item_ref=f"i{i}", wire_identity=dict(APP, instanceId=str(i)),
                 metrics=dict(p50=p/2, p95=p, p99=p*1.1, error_rate=1, throughput=120, cpu=35, memory=50))
            for i, p in enumerate(latencies, start)]
    return finalized(root, run, "instance_metrics", dict(items=rows))


@pytest.fixture
def readonly(monkeypatch):
    def reject(*args, **kw):
        raise AssertionError("unexpected write, RunStore or upstream HTTP")
    from tingyun_cli.http import HttpExecutor
    monkeypatch.setattr(HttpExecutor, "execute", reject)
    monkeypatch.setattr(RunStore, "__init__", reject)

    def check(root, fn):
        def snapshot():
            return {p: (p.stat().st_mtime_ns, p.stat().st_size) for p in root.rglob("*")}
        before = snapshot()
        original_open = Path.open

        def observe(path, mode="r", *args, **kwargs):
            assert ".inflight" not in path.parts and mode in ("rb", "r")
            return original_open(path, mode, *args, **kwargs)

        with patch.object(Path, "mkdir", reject), patch.object(Path, "touch", reject), patch.object(Path, "open", observe):
            result = fn()
        assert before == snapshot() and not (root / ".inflight").exists()
        return result
    return check


def local(root, readonly, name, **kwargs):
    result = readonly(root, lambda: run_local_analysis(root, dict(analysis=name, **kwargs)))
    assert result["actual_request_count"] == 0 and len(json.dumps(result, allow_nan=False).encode()) <= 16384
    return result


def test_summary_and_diff(tmp_path, readonly):
    call_tree(tmp_path, "a")
    call_tree(tmp_path, "b", factor=5)
    call_tree(tmp_path, "c", action="402")
    result = local(tmp_path, readonly, "summarize_call_tree", run_id="a")
    assert [x["ref"] for x in result["critical_path"]] == ["a/n0", "a/n1"]
    assert result["top_exclusive"][0]["exclusive_ms"] == 10
    assert result["categories"]["Database"] == {"percent": 75, "exclusive_ms": 30}
    assert result["n_plus_one"] == [dict(metric_type="Database", normalized_signature="select demo where id = ?",
                                        count=3, total_ms=30, exclusive_ms=30, mean_ms=10,
                                        representative_ref="a/n1", tree_id="1")]
    assert len(result["exceptions"]) == 2 and [s["ref"] for s in result["root_cause_spans"]] == ["a/n1"]
    diff = local(tmp_path, readonly, "diff_call_trees", before="a/n0", incident="b")
    assert diff["delta_ms"] == 160 and diff["top_amplified"][0]["amplification"] == 5
    assert diff["added_subtrees"][0]["name"] == "payment" and diff["missing_subtrees"][0]["name"] == "cache"
    assert local(tmp_path, readonly, "diff_call_trees", before="a", incident="c")["reason_code"] == "INCOMPARABLE"


@pytest.mark.parametrize("depth,width,allowed", [(32, 0, True), (33, 0, False), (1, 2047, True), (1, 2048, False)])
def test_node_budgets(tmp_path, readonly, depth, width, allowed):
    tree = dict(method="root", totalTime=12, child=[dict(method="work", totalTime=1)] * width)
    for _ in range(1, depth):
        tree = dict(method="parent", totalTime=12, child=[tree])
    call_tree(tmp_path, "a")
    call_tree(tmp_path, "b", tree=tree)
    summary = local(tmp_path, readonly, "summarize_call_tree", run_id="b")
    diff = local(tmp_path, readonly, "diff_call_trees", before="a", incident="b")
    for result in (summary, diff):
        if allowed:
            assert result["status"] == "SUCCESS", result
        else:
            assert result["reason_code"] == "INPUT_BUDGET"


@pytest.mark.parametrize("values,verdict", [([100, 120, 850], "SINGLE_INSTANCE_SKEW"),
                                             ([2100, 2400, 2500], "FLEET_WIDE_DEGRADATION"),
                                             ([200, 210, 205], "BALANCED"), ([25], "INSUFFICIENT_DATA")])
def test_instances(tmp_path, readonly, values, verdict):
    fleet(tmp_path, "all", values)
    result = local(tmp_path, readonly, "compare_instances", run_id="all")
    assert result["verdict"] == verdict
    assert set(result["common_metrics"]) == {"p50", "p95", "p99", "cpu", "memory", "error_rate", "throughput"}
    if len(values) > 1:
        fleet(tmp_path, "left", values[:1])
        fleet(tmp_path, "right", values[1:], start=1)
        pair = local(tmp_path, readonly, "compare_instances", run_ids="left,right")
        assert pair["verdict"] == verdict
    if verdict == "SINGLE_INSTANCE_SKEW":
        assert result["outliers"][0]["instance_id"] == "2"


def test_input_budgets_and_invalid_evidence(tmp_path, readonly):
    directory = call_tree(tmp_path, "large")
    (directory / "evidence/sample.json").write_bytes(b" " * (4194304 + 1))
    directory = call_tree(tmp_path, "many")
    file = directory / "manifest.json"
    manifest = json.loads(file.read_text())
    manifest["artifacts"] *= 17
    file.write_text(json.dumps(manifest))
    for run in ("large", "many"):
        assert local(tmp_path, readonly, "summarize_call_tree", run_id=run)["reason_code"] == "INPUT_BUDGET"
    call_tree(tmp_path, "nan", tree=dict(totalTime=float("nan")))
    for run in ("nan", ".inflight", "../raw", "missing"):
        assert local(tmp_path, readonly, "summarize_call_tree", run_id=run)["status"] == "LOCAL_ERROR"
    for i in range(8):
        fleet(tmp_path, "run" + str(i), [100], start=i)
    runs = ",".join("run" + str(i) for i in range(8))
    assert local(tmp_path, readonly, "compare_instances", run_ids=runs)["instance_count"] == 8
    assert local(tmp_path, readonly, "compare_instances", run_ids=runs + ",nine")["reason_code"] == "INPUT_BUDGET"


def test_v2_gateway(tmp_path, readonly):
    call_tree(tmp_path, "a")
    call_tree(tmp_path, "b", factor=2)
    fleet(tmp_path, "left", [100])
    fleet(tmp_path, "right", [800], start=1)
    key = "0123456789abcdef" * 4
    with Gateway(("127.0.0.1", 0), key, lambda *a, **kw: _config(tmp_path), governor=UpstreamGovernor(enabled=False)) as server:
        thread = Thread(target=server.serve_forever, args=(0.01,), daemon=True)
        thread.start()

        def post(command, **kw):
            return readonly(tmp_path, lambda: _post(server.server_port, key, dict(command=command, **kw),
                                                    headers={"X-Ty-Features": "v2"}))
        try:
            modes = dict(summarize_call_tree=dict(run_id="a"), diff_call_trees=dict(before="a", incident="b"),
                         compare_instances=dict(run_ids="left,right"))
            status, help_info = post("help", target="analyze")
            assert status == 200 and set(modes) <= help_info["modes"].keys()
            for name, kwargs in modes.items():
                status, data = post("analyze", analysis=name, **kwargs)
                assert status == 200 and data["status"] == "SUCCESS" and data["actual_request_count"] == 0
            seen, cursor = set(), "0"
            while cursor is not None:
                status, data = post("recipes", cursor=cursor)
                assert status == 200 and data["actual_request_count"] == 0
                seen.update(r["recipe"] for r in data["recipes"])
                cursor = data["next_cursor"]
            for recipe in CASES:
                name = recipe.replace("_", "-")
                status, data = post("help", recipe=name)
                assert status == 200 and name in seen and data["allowed"] == recipe_spec(name)["allowed"]
                if len(DIAG_ROUTES[recipe]) > 1:
                    assert set(data["allowed"]["chart" if recipe in CHARTS else "mode"]) == set(DIAG_ROUTES[recipe])
            bad = [dict(analysis="compare_instances", run_ids=bad_ids) for bad_ids in
                   ("a", "a,a", "a,,b", "a,../x", "a,b,c,d,e,f,g,h,i", "a," + "b"*1023)]
            bad += [dict(analysis="summarize_call_tree", trace="a/n0", run_id="a"),
                    dict(analysis="diff_call_trees", before="a", incident=".inflight")]
            for kwargs in bad:
                code, data = post("analyze", **kwargs)
                assert code == 400 and data["code"] == "INVALID_FIELD"
            for recipe, opts in (("host-chart", dict(chart="cpu")), ("request-deep", dict(mode="actions")),
                                 ("db-sql-list", dict(mode="by-ip")), ("edge-traces", dict(page_size=99))):
                code, data = post("source", recipe=recipe, **{"from": "run/item"}, time_context=WINDOW, **opts)
                assert code == 400 and data["code"] == "INVALID_FIELD"
        finally:
            server.shutdown()
            thread.join()


def test_component_to_operation_and_trace(tmp_path):
    store = RunStore(tmp_path)
    start = parent(store, "business_system_candidate", dict(bizSystemId=101))
    _, art, run = invoke(store, start, "nosql_deep", C["nosql_components"]["response_body"])
    component = art["data"]["items"][0]
    ref = run, component["item_ref"]
    tx = FakeTransport([])
    blocked = run_source_capability(store=store, config=_config(tmp_path), capability="nosql_deep",
                                    source_run_id=run, source_item_ref=ref[1], transport=tx, mode="traces",
                                    time_context_value=WINDOW)
    assert blocked["status"] == "BLOCKED" and not tx.requests
    _, art, run = invoke(store, ref, "nosql_deep", C["nosql_analysis"]["response_body"], mode="analysis")
    op = art["data"]["items"][0]
    req, empty, _ = invoke(store, (run, op["item_ref"]), "nosql_deep", C["nosql_trace"]["response_body"],
                            mode="traces")
    assert req["body"]["opName"] == op["wire_identity"]["opName"] and empty["status"] == "EMPTY"
    sample = dict(traceId="sample", timestamp=1000, actionGuid="guid", applicationId=201, bizSystemId=101)
    _, art, _ = invoke(store, (run, op["item_ref"]), "nosql_deep",
                        {"data": {"content": [sample]}}, mode="traces")
    assert art["data"]["items"][0]["kind"] == "trace"


def test_no_unverified_rebinding(tmp_path):
    store = RunStore(tmp_path)
    wire = dict(LINE, id="501", metricStr="observed")
    ref = parent(store, "topo_line_item", wire)
    contract = C["edge_action_trace_app"]
    req, _, _ = invoke(store, ref, "edge_traces", contract["response_body"])
    assert_shape(req["body"], contract["request_body"])
    assert req["body"]["id"] == wire["id"] and req["body"]["metricStr"] == wire["metricStr"]
    wrong = copy.deepcopy(contract["response_body"])
    wrong["data"]["content"][0]["callerBizSystemId"] = 999
    assert invoke(store, ref, "edge_traces", wrong)[1]["status"] == "FAILED"
    bad = parent(store, "instance", dict(APP, hostId="501", instanceId="301"))
    tx = FakeTransport([])
    for recipe, opts in (("process_remote_chart", {"chart": "cpu"}), ("instance_meta", {"mode": "by-ip"})):
        result = run_source_capability(store=store, config=_config(tmp_path), capability=recipe, transport=tx,
                                       source_run_id=bad[0], source_item_ref=bad[1], time_context_value=WINDOW, **opts)
        assert result["status"] == "BLOCKED" and not tx.requests


def test_log_and_host_hygiene(tmp_path):
    store = RunStore(tmp_path)
    log = {"timestamp": 123, "severityText": "ERROR",
           "content": "logAk=private1 logSk=private2 https://example.invalid/hook/private3?token=private4",
           "cookie": "private5"}
    _, art, _ = invoke(store, parent(store, "trace", dict(APP, traceId="t")), "trace_logs",
                       {"data": {"content": [log]}})
    assert "private" not in json.dumps(art)
    _, art, _ = invoke(store, parent(store, "instance", INSTANCE), "host_info",
                       {"result": {"id": 501, "kernel": "example", "logAk": "private", "logSk": "private"}})
    assert "private" not in json.dumps(art) and art["data"]["items"][0]["attributes"]["kernel"] == "example"


def test_missing_timings_and_bounded_output(tmp_path, readonly):
    call_tree(tmp_path, "missing", tree={"method": "handler"})
    result = local(tmp_path, readonly, "summarize_call_tree", run_id="missing")
    assert result["missing_exclusive_count"] == 1 and result["duration_ms"] is None and not result["critical_path"]
    call_tree(tmp_path, "full")
    assert local(tmp_path, readonly, "diff_call_trees", before="full", incident="missing")["reason_code"] == "INCOMPARABLE"
    call_tree(tmp_path, "long", tree=dict(method="root", totalTime=300, child=[
        dict(method=chr(0x4e00 + i) * 500, totalTime=5, errorCount=1, execCount=4) for i in range(30)]))
    result = local(tmp_path, readonly, "summarize_call_tree", run_id="long")
    assert result["status"] == "SUCCESS" and result["truncated"] and result["n_plus_one"]


def test_node_map_and_reordered_siblings(tmp_path, readonly):
    for run, order in (("before", "abc"), ("after", "cab")):
        nodes = {k: dict(metricType="External", metricName="/" + k, totalTime=12, exclTime=10) for k in order}
        data = dict(wire_identity=ACTION, call_tree=dict(treeNode=[dict(id=k) for k in order], nodeMap=nodes))
        finalized(tmp_path, run, "call_tree", data)
    diff = local(tmp_path, readonly, "diff_call_trees", before="before", incident="after")
    assert diff["delta_ms"] == 0 and not diff["added_subtrees"] and not diff["missing_subtrees"]
    assert local(tmp_path, readonly, "summarize_call_tree", run_id="after")["categories"]["External"]["percent"] == 100


def test_application_instances_and_relative_windows(tmp_path, readonly):
    rows, _ = normalize_source("instance_context", {"data": {"nodes": [
        dict(id=i, name="instance", responseTimeP95=p95, cpuUsage=25, memoryUsage=40)
        for i, p95 in enumerate((50, 55, 450), 1)]}},
        dict(business_system_id=101, application_id=201, capability="instance_context"),
        run_id="app", raw_ref="raw")
    finalized(tmp_path, "app", "instance_context", dict(items=rows))
    result = local(tmp_path, readonly, "compare_instances", run_id="app")
    assert result["verdict"] == "SINGLE_INSTANCE_SKEW"
    assert result["outliers"][0]["instance_id"] == "3"
    assert result["units"] == {"p95": "ms", "cpu": "percent", "memory": "percent"}
    assert local(tmp_path, readonly, "compare_instances", run_ids="app")["status"] == "LOCAL_ERROR"
    for i in range(2):
        path = fleet(tmp_path, f"relative{i}", [90], start=i) / "manifest.json"
        manifest = json.loads(path.read_text())
        manifest["time_context"] = {"requested": {"value": "last_60m"}}
        path.write_text(json.dumps(manifest))
    pair = local(tmp_path, readonly, "compare_instances", run_ids="relative0,relative1")
    assert pair["reason_code"] == "INCOMPARABLE"
