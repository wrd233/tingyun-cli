import json
from pathlib import Path

import pytest

from tingyun_cli.commands import run_investigate, run_source_capability
from tingyun_cli.gateway import command_args
from tingyun_cli.investigation_sources import PATHS
from tingyun_cli.safety import assert_source_read_endpoint
from tingyun_cli.source_normalization import normalize_source
from tingyun_cli.transitions import evaluate_item_transitions
from tingyun_cli.storage import RunStore
from test_new_sources_2026_08_05 import FakeTransport, _config, _write_item_run, _read_artifact

FIX = json.loads((Path(__file__).parent / "fixtures/capture_2026_12_24/recipes.json").read_text())
APP = {"bizSystemId": 1, "applicationId": 2}
BIZ = {"bizSystemId": 1, "bizSystemName": "sample"}
IF = dict(APP, actionId=4, requestType="TX,IF")


def actions(item):
    projection = evaluate_item_transitions(item, "run-a/item-1")
    return {r["transition_id"] for r in projection["transitions"]}


@pytest.mark.parametrize("kind", PATHS)
def test_projection(kind):
    items, extra = normalize_source(kind, FIX[kind], {"business_system_id": 1, "application_id": 2},
                                    run_id="run-a", raw_ref="raw/a")
    assert extra["item_count"] == len(items)
    assert bool(items) == (kind != "app_problem_detail")
    assert "tooltip" not in json.dumps(items)
    for item in items:
        assert item["source_run_id"] == "run-a" and item["source_refs"] == ["raw/a"]
        assert item["attributes"]
    if kind == "app_problems":
        assert items[0]["attributes"]["origin"] == "TINGYUN_PLATFORM_OBSERVATION"
    if kind == "action_response_quantile":
        assert [i["name"] for i in items] == [f"{p}分位值" for p in (50, 80, 95, 99)]


@pytest.fixture
def chain(tmp_path):
    store = RunStore(tmp_path)

    def start(kind, wire):
        item = {"item_ref": "seed", "kind": kind, "wire_identity": wire,
                "semantic_kind": "DUBBO_PROVIDER_INTERFACE"}
        return _write_item_run(store, item), item

    def follow(parent, kind, **kwargs):
        run, item = parent
        assert "source_" + kind in actions(item)
        tx = FakeTransport([FIX[kind]])
        result = run_source_capability(store=store, config=_config(tmp_path), capability=kind,
                                       source_run_id=run, source_item_ref=item["item_ref"],
                                       time_context_value="last_30m", transport=tx, **kwargs)
        assert len(tx.requests) == 1, result
        artifact = _read_artifact(tmp_path, result, kind + ".json")
        assert artifact["source"]["continuation_from"] == {"run_id": run, "item_ref": item["item_ref"]}
        assert artifact["status"] == "SUCCESS", artifact
        return (result["run_id"], artifact["data"]["items"][0]), tx.requests[0]["body"]

    return start, follow


def test_external_chain(chain):
    start, follow = chain
    component, _ = follow(start("candidate", IF), "app_components")
    assert actions(component[1]) == {"source_external_" + x for x in
                                     ["calls", "traces", "response_chart", "time_percentage"]}
    database = dict(component[1], wire_identity=dict(component[1]["wire_identity"], componentType="Database"))
    assert not actions(database)
    _, body = follow(component, "external_traces", page=2, page_size=7)
    assert body["componentSubtype"] == "dubbo" and "opName" not in body
    assert (body["pageNumber"], body["pageSize"]) == ("2", "7")
    peer, uri = follow(component, "external_calls")
    _, body = follow(peer, "external_traces")
    assert body["opName"] == "example.invalid:20880"
    assert body["componentName"] == uri["componentName"] == "/example.Service/read"


def test_interface_trace_chain(chain, tmp_path):
    start, follow = chain
    interface, _ = follow(start("business_system_candidate", BIZ), "interface_list")
    for parent in (interface, start("candidate", IF)):
        trace, body = follow(parent, "trace_search")
        assert body["labels"] == {"systemIds": ["1"], "applicationIds": ["2"],
                                  "actionIds": ["4"], "actionTypes": ["IF"]}
        assert body["page"] == {"number": 1, "size": 15}
    assert actions(trace[1]) == {"inspect_call_tree", "source_trace_snapshot", "source_trace_logs"}
    for kind in ("trace_snapshot", "trace_logs"):
        tx = FakeTransport([{"status": 200, "data": [{"tranceId": "82", "timestamp": 1000}]}])
        result = run_source_capability(store=RunStore(tmp_path), config=_config(tmp_path), capability=kind,
                                       source_run_id=trace[0], source_item_ref=trace[1]["item_ref"],
                                       time_context_value="last_30m", transport=tx)
        assert tx.requests[0]["body"]["traceId"] == "82"
        item = _read_artifact(tmp_path, result, kind + ".json")["data"]["items"][0]
        assert item["trace_sample"]["trace_sample_ref"] == trace[0] + "/item-0001"
    tx = FakeTransport([{"status": 200, "data": {"treeNode": [{"id": "n1"}]}}])
    result = run_investigate(store=RunStore(tmp_path), config=_config(tmp_path), action="inspect_call_tree",
                             source_run_id=trace[0], source_item_ref=trace[1]["item_ref"], transport=tx)
    assert result["status"] == "SUCCESS"
    body = tx.requests[0]["body"]
    assert (body["traceId"], body["actionGuid"], body["queryTimestamp"]) == ("82", "guid-a", 1000)


def test_error_chain(chain):
    start, follow = chain
    error, _ = follow(start("business_system_candidate", BIZ), "error_smart_exceptions")
    for kind in ("error_messages", "error_trend", "error_impact_detail"):
        result, body = follow(error, kind)
        assert body["errorName"] == "ZXhhbXBsZS5GYXVsdA"
        assert body["errorLevel"] == "ER" and body["errorMode"] == "Uncaught Exception"
        assert ("actionType" in body) == (kind != "error_trend")
    assert result[1]["attributes"]["percent"] == 1


def test_filtered_search(chain):
    start, follow = chain
    _, body = follow(start("instance", dict(APP, instanceId=3)), "trace_search", page=20, page_size=50,
                     trace_status="2", timeframe="12000-13000", request_id="r123", sort_direction="ASC")
    assert body["labels"] == dict(systemIds=["1"], applicationIds=["2"], instanceIds=["3"],
                                  traceStatus=["2"], timeframe="12000-13000", requestId="r123")
    assert body["page"] == {"number": 20, "size": 50}
    items, extra = normalize_source("trace_search", FIX["filtered_search"], {}, run_id="a", raw_ref="b")
    assert not items and extra["completeness"] == "EMPTY"


@pytest.mark.parametrize("opts", [
    {"page": True}, {"page_size": 51}, {"page_size": False}, {"timeframe": "10-2"},
    {"trace_status": "99"}, {"request_id": "a/b"}, {"request_id": "a"*129},
    {"sort_direction": "down"}, {"sort_field": "response"}, {"action_type": "TX,IF"},
    {"action_name": "wrong-recipe"}, {"recipe": "interface-list", "action_name": "a?b"},
    {"recipe": "error-messages", "error_name": "unsafe&name"},
])
def test_gateway_filters(opts):
    data = {"command": "source", "recipe": "trace-search", "from": "r/i", "time_context": "last_30m"}
    assert command_args(dict(data, action_type="IF", page_size=50)).page_size == 50
    with pytest.raises(ValueError):
        command_args(dict(data, **opts))


def test_rejected():
    contracts = json.loads(Path("research/protocol/endpoint-contracts.yaml").read_text())
    for path in contracts["capture_v1_3"]["REJECTED_WRITE"] + [
        "/server-api/application/business/overview/../save", "/server-api/application/business/overview/%2F"
    ]:
        with pytest.raises(ValueError):
            assert_source_read_endpoint("POST", path)


def test_conflicting_filter_stops_before_http(chain, tmp_path):
    start, _ = chain
    run, item = start("candidate", IF)
    tx = FakeTransport([])
    result = run_source_capability(store=RunStore(tmp_path), config=_config(tmp_path),
                                   capability="trace_search", time_context_value="last_30m",
                                   source_run_id=run, source_item_ref=item["item_ref"],
                                   transport=tx, action_type="TX")
    assert result["status"] == "BLOCKED"
    assert not tx.requests


def test_mismatched_trace_is_never_rebound():
    items, extra = normalize_source("trace_search", FIX["trace_search"],
                                    {"bound_identity": {"actionId": 999}}, run_id="run-a", raw_ref="raw/a")
    assert not items and "protocol_mismatch" in extra


def test_impact_hides_users_and_preserves_counts():
    row = {"key": "user123", "value": "person", "count": 8, "percent": 0.5}
    response = dict(FIX["error_impact_detail"], userItems=[row])
    items, extra = normalize_source("error_impact_detail", response, {}, run_id="r", raw_ref="raw")
    assert extra["userItems"] == 1 and items[-1]["attributes"]["count"] == 8
    assert "user123" not in json.dumps(items) and "person" not in json.dumps(items)
