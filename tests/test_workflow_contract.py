import json

from tingyun_cli.commands import (
    plan_collect,
    run_collect,
    run_investigate,
    run_source_capability,
)
from tingyun_cli.config import Config
from tingyun_cli.local_navigation import show_item, show_run
from tingyun_cli.storage import RunStore


class FakeTransport:
    def __init__(self, responses):
        self.responses = list(responses)
        self.requests = []

    def send(self, request):
        self.requests.append(request)
        response = self.responses.pop(0)
        if isinstance(response, BaseException):
            raise response
        return response


class FakeClock:
    def __init__(self):
        self.now = 1_783_430_000.0
        self.sleeps = []

    def time(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


def _write_discovery_run(store):
    run = store.begin_run(command="discover", run_type="DISCOVERY")
    target = {
        "item_ref": "item-0001",
        "kind": "business_system_candidate",
        "display_name": "redacted business system",
        "wire_identity": {"bizSystemId": "biz-1"},
    }
    store.write_json(run.path / "evidence" / "targets.json", {
        "schema_version": 1,
        "kind": "targets",
        "status": "SUCCESS",
        "data": {"items": [target]},
    })
    store.finalize_run(
        run,
        manifest={
            "schema_version": 1,
            "run_id": run.run_id,
            "run_type": "DISCOVERY",
            "overall": "SUCCESS",
            "artifacts": [{"kind": "targets", "path": "evidence/targets.json", "status": "SUCCESS"}],
            "coverage_ref": "coverage.json",
            "live_request_count": 1,
        },
        coverage={"schema_version": 1, "overall": "SUCCESS", "artifacts": {"targets": {"status": "SUCCESS"}}},
    )
    return run.run_id


def _config(tmp_path):
    return Config(base_url="https://tingyun.example", data_root=tmp_path, min_request_interval_seconds=0)


def test_plan_collect_resolves_source_without_writing_new_run(tmp_path):
    store = RunStore(tmp_path)
    source_run_id = _write_discovery_run(store)
    before = sorted(str(path.relative_to(tmp_path)) for path in tmp_path.rglob("*"))

    plan = plan_collect(store, source_run_id, "item-0001", "last_30m")

    after = sorted(str(path.relative_to(tmp_path)) for path in tmp_path.rglob("*"))
    assert before == after
    assert plan["status"] == "READY"
    assert plan["expected_logical_request_count"] == 3
    assert plan["source"]["item_ref"] == "item-0001"


def test_collect_creates_core_evidence_run_with_request_overview_candidates(tmp_path):
    store = RunStore(tmp_path)
    source_run_id = _write_discovery_run(store)
    transport = FakeTransport([
        {"status": 200, "data": {"nodes": [{"id": "app-1"}], "edges": [{"response": 12, "throught": 2, "error": 0}]}},
        {"status": 200, "data": {"avg": [10], "p50": [8], "p80": [12], "p95": [20], "p99": [30]}},
        {"status": 200, "data": [{
            "applicationId": 1,
            "actionId": 2,
            "actionName": "SpringController/synthetic/slow",
            "applicationName": "app",
            "requestType": "WEB",
            "responseTimeMillisecondAvg": 100,
            "responseP99": 300,
            "throughput": 4,
            "totalCount": 5,
            "errorRate": 0.2,
        }]},
    ])

    receipt = run_collect(
        store=store,
        config=_config(tmp_path),
        source_run_id=source_run_id,
        source_item_ref="item-0001",
        time_context_value="last_30m",
        transport=transport,
        clock=FakeClock(),
    )

    run_path = tmp_path / "runs" / receipt["run_id"]
    assert receipt["status"] == "SUCCESS"
    assert json.loads((run_path / "manifest.json").read_text())["overall"] == "SUCCESS"
    assert (run_path / "raw" / "request-0001.json").exists()
    assert (run_path / "raw" / "response-0003.json").exists()
    candidates = json.loads((run_path / "evidence" / "candidates.json").read_text())
    assert "investigate_trace" in candidates["data"]["items"][0]["available_actions"]
    assert transport.requests[2]["path"] == "/server-api/graph/query/overview"
    assert transport.requests[2]["query"] == {"request_overview": "", "lang": "zh_CN"}
    assert transport.requests[2]["body"]["metric"] == "request_overview"
    assert transport.requests[2]["body"]["labels"] == {"systemIds": ["biz-1"]}


def test_investigate_trace_then_call_tree_are_separate_child_runs(tmp_path):
    store = RunStore(tmp_path)
    source_run_id = _write_discovery_run(store)
    collect_transport = FakeTransport([
        {"status": 200, "data": {"nodes": [], "edges": []}},
        {"status": 200, "data": {}},
        {"status": 200, "data": [{
            "applicationId": 1,
            "actionId": 2,
            "actionName": "SpringController/synthetic/slow",
            "applicationName": "app",
            "requestType": "WEB",
            "responseP99": 300,
        }]},
    ])
    collect_receipt = run_collect(
        store=store,
        config=_config(tmp_path),
        source_run_id=source_run_id,
        source_item_ref="item-0001",
        time_context_value="last_30m",
        transport=collect_transport,
        clock=FakeClock(),
    )

    trace_receipt = run_investigate(
        store=store,
        config=_config(tmp_path),
        source_run_id=collect_receipt["run_id"],
        source_item_ref="item-0001",
        action="investigate_trace",
        transport=FakeTransport([{"status": 200, "data": {"id": "trace-1", "actionGuid": "ag-1", "bizSystemId": "biz-1", "timestamp": 1000}}]),
        clock=FakeClock(),
    )
    trace_run = tmp_path / "runs" / trace_receipt["run_id"]
    trace = json.loads((trace_run / "evidence" / "trace.json").read_text())
    candidate = json.loads(
        (
            tmp_path
            / "runs"
            / collect_receipt["run_id"]
            / "evidence"
            / "candidates.json"
        ).read_text()
    )["data"]["items"][0]
    assert candidate["kind"] == "candidate"
    assert "trace_sample" not in candidate
    assert trace["data"]["items"][0]["kind"] == "trace"
    assert trace["data"]["items"][0]["trace_sample"]["trace_id"] == "trace-1"
    assert trace["data"]["items"][0]["available_actions"] == ["inspect_call_tree", "source_trace_snapshot", "source_trace_logs"]
    assert trace["data"]["items"][0]["action_contracts"][0]["input"] == {
        "from": f"{trace_receipt['run_id']}/item-0001",
    }
    assert trace["data"]["items"][0]["wire_identity"]["traceId"] == "trace-1"
    assert trace["data"]["items"][0]["wire_identity"]["queryTimestamp"] == 1000
    assert trace["requested_time_context"] == trace["time_context"]
    assert trace["data"]["items"][0]["observed_time"] == {
        "timestamp_epoch_ms": 1000,
    }
    shown_trace = show_item(
        tmp_path, f"{trace_receipt['run_id']}/item-0001"
    )
    assert shown_trace["requested_time_context"]["resolved"]["start_epoch_ms"] != 1000
    assert shown_trace["observed_time"] == {"timestamp_epoch_ms": 1000}
    assert shown_trace["time_context"] == shown_trace["requested_time_context"]
    assert json.loads((trace_run / "manifest.json").read_text())["source"] == {
        "run_id": collect_receipt["run_id"],
        "item_ref": "item-0001",
    }

    call_tree_receipt = run_investigate(
        store=store,
        config=_config(tmp_path),
        source_run_id=trace_receipt["run_id"],
        source_item_ref="item-0001",
        action="inspect_call_tree",
        transport=FakeTransport([{
            "status": 200,
            "data": {
                "treeNode": [{
                    "id": "tree-root",
                    "method": "root",
                    "child": [{"id": "tree-error", "method": "call", "child": []}],
                }],
                "nodeMap": {
                    "tree-root": {
                        "metricType": "WEB",
                        "metricName": "SpringController/synthetic/slow",
                        "clazz": "example.Controller",
                        "method": "root",
                        "totalTime": 50.0,
                        "exclTime": 7.5,
                        "exclRatio": 15.0,
                    },
                    "tree-error": {
                        "metricType": "DATABASE",
                        "metricName": "PostgreSQL/example",
                        "clazz": "example.Repository",
                        "method": "query",
                        "sql": "select example from synthetic_table where id = ?",
                        "totalTime": 42.5,
                        "exclTime": 40.25,
                        "exclRatio": 94.71,
                        "instanceId": "instance-1",
                    },
                },
            },
        }]),
        clock=FakeClock(),
    )
    call_tree_run = tmp_path / "runs" / call_tree_receipt["run_id"]
    call_tree = json.loads((call_tree_run / "evidence" / "call_tree.json").read_text())
    assert call_tree["execution"]["outcome"] == "SUCCESS"
    assert [item["item_ref"] for item in call_tree["data"]["items"]] == ["trace-node-0001", "trace-node-0002"]
    assert call_tree["data"]["items"][1]["wire_identity"] == {
        "bizSystemId": "biz-1",
        "applicationId": 1,
        "actionId": 2,
        "actionGuid": "ag-1",
        "actionType": "WEB",
        "requestType": "WEB",
        "traceId": "trace-1",
        "treeId": "tree-error",
        "queryTimestamp": 1000,
    }
    assert call_tree["data"]["items"][1]["source_run_id"] == call_tree_receipt["run_id"]
    assert call_tree["data"]["items"][1]["source_refs"] == ["raw/response-0001.json"]
    assert call_tree["data"]["items"][1]["timing"] == {
        "duration": {"value": 42.5, "unit": "ms", "wire_field": "totalTime"},
        "exclusive_duration": {"value": 40.25, "unit": "ms", "wire_field": "exclTime"},
        "exclusive_share": {"value": 94.71, "unit": "percent", "wire_field": "exclRatio"},
    }
    assert call_tree["data"]["items"][1]["node"] == {
        "type": "DATABASE",
        "metric_name": "PostgreSQL/example",
        "class": "example.Repository",
        "method": "query",
        "sql": "select example from synthetic_table where id = ?",
        "instance_id": "instance-1",
    }
    assert call_tree["data"]["items"][1]["relationships"] == {
        "parent_tree_id": "tree-root",
        "child_tree_ids": [],
    }
    assert call_tree["data"]["items"][1]["trace_sample"] == {
        "trace_id": "trace-1",
        "trace_sample_ref": f"{trace_receipt['run_id']}/item-0001",
        "observed_time": {"timestamp_epoch_ms": 1000},
        "action_identity": {
            "applicationId": 1,
            "actionId": 2,
            "actionGuid": "ag-1",
            "actionType": "WEB",
            "requestType": "WEB",
        },
    }
    shown_call_tree = show_run(tmp_path, call_tree_receipt["run_id"])
    preview = shown_call_tree["artifacts"][0]["preview"][1]
    assert preview["trace_sample"]["trace_sample_ref"] == (
        f"{trace_receipt['run_id']}/item-0001"
    )
    assert preview["identity"]["actionId"] == 2
    shown_node = show_item(
        tmp_path, f"{call_tree_receipt['run_id']}/trace-node-0002"
    )
    assert shown_node["lineage"]["trace_sample"]["trace_id"] == "trace-1"
    assert shown_node["observed_time"] == {"timestamp_epoch_ms": 1000}
    assert call_tree["data"]["items"][1]["available_actions"] == ["source_trace_exceptions", "source_trace_stack", "source_trace_sql"]
    node_contracts = call_tree["data"]["items"][1]["action_contracts"]
    assert [row["action"] for row in node_contracts] == [
        "source_trace_exceptions",
        "source_trace_stack",
        "source_trace_sql",
    ]
    assert [row["cli"]["capability"] for row in node_contracts] == [
        "trace-exceptions",
        "trace-stack",
        "trace-sql-info",
    ]
    assert all(
        row["input"] == {"from": f"{call_tree_receipt['run_id']}/trace-node-0002"}
        for row in node_contracts
    )
    assert all(row["required_parameters"] == ["time_context"] for row in node_contracts)
    exception_transport = FakeTransport([{"status": 200, "data": [{"type": "ExampleException", "msg": "example failure", "stack": ["example.Frame.call(Frame.java:1)"]}]}])
    exception_receipt = run_source_capability(
        store=store,
        config=_config(tmp_path),
        capability="trace_exceptions",
        source_run_id=call_tree_receipt["run_id"],
        source_item_ref="trace-node-0002",
        time_context_value="last_30m",
        transport=exception_transport,
        clock=FakeClock(),
    )
    assert exception_receipt["status"] == "SUCCESS"
    assert exception_transport.requests[0]["body"]["treeId"] == "tree-error"
    assert exception_transport.requests[0]["body"]["traceId"] == "trace-1"
    assert exception_transport.requests[0]["body"]["queryTimestamp"] == 1000
    assert not (call_tree_run / "evidence" / "stack.json").exists()
