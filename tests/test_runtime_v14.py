import json
from pathlib import Path

import pytest

from tingyun_cli.commands import run_source_capability
from tingyun_cli.gateway import command_args
from tingyun_cli.runtime_sources import PROCESS, ROUTES
from tingyun_cli.safety import assert_source_read_endpoint
from tingyun_cli.storage import RunStore
from tingyun_cli.trace_tabs import trace_tabs
from tingyun_cli.transitions import evaluate_item_transitions
from test_new_sources_2026_08_05 import FakeTransport, _config, _write_item_run, _read_artifact

ROOT = Path(__file__).parents[1]
FIX = json.loads((ROOT / "tests/fixtures/capture_2026_12_24_v14/recipes.json").read_text())
LEDGER = json.loads((ROOT / "research/protocol/endpoint-contracts.yaml").read_text())["capture_v1_4"]["variants"]


def actions(item):
    return {t["invocation"].get("capability") for t in evaluate_item_transitions(item, "run-x/item")["transitions"]}


@pytest.fixture
def chain(tmp_path):
    store = RunStore(tmp_path)

    def seed(kind, **wire):
        item = {"kind": kind, "wire_identity": wire, "item_ref": "seed"}
        return _write_item_run(store, item), item

    def read(kind, variant, parent=None, status="SUCCESS", **options):
        tx = FakeTransport([FIX[variant]])
        refs = {}
        if parent:
            run, item = parent
            assert kind.replace("_", "-") in actions(item)
            refs = dict(source_run_id=run, source_item_ref=item["item_ref"])
        receipt = run_source_capability(store=store, config=_config(tmp_path), capability=kind,
                                        transport=tx, time_context_value="last_60m", **refs, **options)
        assert len(tx.requests) == 1, receipt
        req = tx.requests[0]
        contract = LEDGER.get(variant, {"path": "/server-api/graph/information", "body": "json",
                                        "keys": ["labels", "lang", "metric"]})
        assert req["method"] == "POST" and req["path"] == contract["path"]
        assert req["body_kind"] == contract["body"]
        assert sorted(req["body"]) == contract["keys"]
        artifact = _read_artifact(tmp_path, receipt, kind + ".json")
        assert artifact["status"] == status, artifact
        if parent:
            assert artifact["source"]["continuation_from"] == {"run_id": run, "item_ref": item["item_ref"]}
        items = artifact["data"]["items"]
        if items:
            assert items[0]["source_run_id"] == receipt["run_id"]
            assert items[0]["source_refs"]
            assert "tooltip" not in json.dumps(items)
        return (receipt["run_id"], items[0] if items else None), req["body"], artifact

    return seed, read


def test_database_connected(chain):
    seed, read = chain
    db, body, _ = read("db_list", "components", seed("business_system_candidate", bizSystemId=1))
    assert body["schema"] == "false" and db[1]["wire_identity"]["bizSystemId"] == 1
    sql, body, _ = read("db_sql_list", "actions", db)
    assert body["componentName"] == "db.example:3306"
    sample, body, _ = read("db_sql_traces", "samples", sql)
    assert (body["actionId"], body["actionType"]) == ("3", "BG")
    assert sample[1]["wire_identity"]["actionGuid"] == "sample-guid"
    assert not actions(sample[1])
    analysis, body, _ = read("db_sql_list", "analysis", db, mode="analysis")
    assert body["dataType"] == "OP" and body["sortField"] == "respTime"
    assert analysis[1]["wire_identity"]["opName"] == "SELECT ?" and not actions(analysis[1])
    read("db_errors", "errors", db, status="EMPTY")
    read("db_operations", "operations", db)
    pool, _, _ = read("db_connection_pool", "list", db)
    assert pool[1]["attributes"]["currentUsed"] == 0
    _, body, _ = read("db_connection_pool", "pool", pool, chart="pool")
    assert body["instanceId"] == "4" and body["metricCategory"] == pool[1]["wire_identity"]["metricCategory"]
    read("db_connection_pool", "database", db, chart="database")


@pytest.mark.parametrize("chart", PROCESS)
def test_host_process_connected(chain, chart):
    _, read = chain
    host, body, _ = read("deploy_hosts", "hosts", page=2, page_size=3)
    assert body == {"lastWeek": 1, "pageNumber": 2, "pageSize": 3}
    process, body, _ = read("host_processes", "instances", host)
    assert body == {"hostId": 5}
    series, body, _ = read("process_chart", chart, process, chart=chart)
    assert body["name"] == "java: example.jar" and body["id"] == "5" and body["containerName"] == ""
    attrs = series[1]["attributes"]
    assert attrs["points"] and attrs["count"] == 2 and attrs["minimum"] <= attrs["maximum"]
    if chart == "cpu":
        metric, body, _ = read("host_processes", "metrics", process)
        assert body["filterData"][0]["value"] == ["java: example.jar"]
        read("process_chart", chart, metric, chart=chart)


def test_topo_connected(chain):
    _, read = chain
    node, body, graph = read("global_topo", "cross")
    assert body["maxCount"] == 100 and graph["data"]["edges"][0]["fromId"] == "app-node"
    _, body, _ = read("global_topo", "vertical", node)
    assert body["filterNodeId"] == "app-node"
    _, body, failed = read("global_problems", "problems", node, status="FAILED", page=2, page_size=4)
    assert body["targetIds"] == ["2"] and body["pageNumber"] == 2
    assert failed["source"]["origin"] == "TINGYUN_PLATFORM_OBSERVATION"
    _, body, _ = read("log_overview", "logs", node, status="EMPTY", page=2, page_size=4)
    assert body["pageNum"] == 2 and body["filterData"][0]["value"] == ["2"]


@pytest.mark.parametrize("kind", ["application_info", "candidate", "alarm_detail"])
def test_app_settings(chain, kind):
    seed, read = chain
    settings, body, _ = read("app_settings", "settings", seed(kind, bizSystemId=1, applicationId=2))
    assert body == dict(applicationId="2", bizSystemId="1", lang="zh_CN")
    assert settings[1]["attributes"]["exceptionStackEnabled"] == 0
    assert settings[1]["attributes"]["samplingRate"] == 50


def test_local_trace_tabs():
    assert trace_tabs({}) == {}
    assert trace_tabs(FIX["detail"])["trace_tabs"]["platform_suspicions"][0]["seq"] == 3
    tree = trace_tabs(FIX["tree"])["trace_tabs"]
    assert tree["method_statistics"][0]["count"] == 4 and tree["parameterized_nodes"] == 1
    assert tree["sql_statistics"][0]["vendor"] == "PostgreSQL"


@pytest.mark.parametrize("kind", ROUTES)
def test_gateway_recipe_scope(kind):
    data = dict(command="source", recipe=kind.replace("_", "-"), time_context="last_60m")
    if kind not in ("deploy_hosts", "global_topo"):
        data["from"] = "run-proof/item-1"
    if kind == "process_chart":
        data["chart"] = "cpu"
    if kind == "db_sql_list":
        data["mode"] = "analysis"
    command_args(data)
    for invalid in (dict(path="/anything"), dict(hostId="5"), dict(page_size=51), dict(page=0),
                    dict(chart="other"), dict(mode="bad" if kind == "db_sql_list" else "analysis")):
        with pytest.raises(ValueError):
            command_args({**data, **invalid})


@pytest.mark.parametrize("path", ["/nalarm-api/topo/saveTopoLayout", "/nalarm-api/topo/saveTopoScale",
                                  "/server-api/graph/updateGraphSettingList", "/platform-api/msg/list",
                                  "/sys-api/resource/getCustomHeader/infra/process_group"])
def test_never_promote_writes_or_ui(path):
    with pytest.raises(ValueError):
        assert_source_read_endpoint("POST", path)


def test_application_info_to_settings(chain):
    seed, read = chain
    app, _, _ = read("application_info", "application_info", seed("candidate", bizSystemId=1, applicationId=2))
    read("app_settings", "settings", app)


def test_block_wrong_component_and_missing_container():
    db = dict(bizSystemId=1, componentType="External", componentSubtype="MySQL", componentName="x", dataType="COMP")
    assert not actions(dict(kind="database_component", wire_identity=db))
    process = dict(hostId=5, processName="java")
    assert "process-chart" not in actions(dict(kind="host_process", wire_identity=process))
    process["containerName"] = ""
    assert "process-chart" in actions(dict(kind="host_process", wire_identity=process))


def test_reject_cross_host_result():
    from tingyun_cli.source_normalization import normalize_source

    items, extra = normalize_source("host_processes", FIX["instances"],
                                    dict(variant="instances", bound_identity={"hostId": 99}),
                                    run_id="run-a", raw_ref="raw/a")
    assert not items and extra["protocol_mismatch"]["reason_code"] == "PROTOCOL_SHAPE_MISMATCH"
