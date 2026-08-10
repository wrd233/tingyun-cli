import json
from pathlib import Path

from tingyun_cli.commands import run_source_capability
from tingyun_cli.config import Config
from tingyun_cli.source_capabilities import (
    agent_version_request,
    application_info_request,
    health_windows_request,
    instance_cpu_chart_request,
    trace_snapshot_request,
    trace_sql_request,
)
from tingyun_cli.source_normalization import normalize_source
from tingyun_cli.storage import RunStore


FIXTURES = Path(__file__).parent / "fixtures" / "capture_2026_08_04"


def _fixture(name):
    return json.loads((FIXTURES / name).read_text())


class FakeClock:
    def __init__(self):
        self.now = 1_783_430_000.0

    def time(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class FakeTransport:
    def __init__(self, responses):
        self.responses = list(responses)
        self.requests = []

    def send(self, request):
        self.requests.append(request)
        return self.responses.pop(0)


def _config(tmp_path):
    return Config(base_url="https://tingyun.example", data_root=tmp_path, min_request_interval_seconds=0)


def _write_item_run(store, item):
    run = store.begin_run(command="collect", run_type="COLLECT")
    store.write_json(run.path / "evidence" / "items.json", {
        "schema_version": 1,
        "kind": "items",
        "status": "SUCCESS",
        "data": {"items": [item]},
    })
    store.finalize_run(
        run,
        manifest={
            "schema_version": 1,
            "run_id": run.run_id,
            "run_type": "COLLECT",
            "overall": "SUCCESS",
            "artifacts": [{"kind": "items", "path": "evidence/items.json", "status": "SUCCESS"}],
            "coverage_ref": "coverage.json",
            "live_request_count": 0,
        },
        coverage={"schema_version": 1, "overall": "SUCCESS", "artifacts": {"items": {"status": "SUCCESS"}}},
    )
    return run.run_id


def _read_artifact(tmp_path, receipt, name):
    run_path = tmp_path / "runs" / receipt["run_id"]
    return json.loads((run_path / "evidence" / name).read_text())


TIME_CONTEXT = {
    "endpoint": {"timePeriod": 60, "endTime": "2026-08-04 18:58"},
    "resolved": {"end_epoch_ms": 1785841080000},
}


def test_application_info_request_matches_capture_and_normalizes(tmp_path):
    request = application_info_request("1615")
    assert request["path"] == "/server-api/graph/information"
    assert request["query"] == {"metric": "application_info", "lang": "zh_CN"}
    assert request["body"] == {"metric": "application_info", "labels": {"applicationIds": ["1615"]}, "lang": "zh_CN"}
    assert request["body_kind"] == "json"

    store = RunStore(tmp_path)
    source_run_id = _write_item_run(store, {
        "item_ref": "item-0001",
        "kind": "candidate",
        "wire_identity": {"bizSystemId": "1060", "applicationId": "1615"},
    })
    transport = FakeTransport([_fixture("application_info.json")])
    receipt = run_source_capability(
        store=store, config=_config(tmp_path), capability="application_info",
        source_run_id=source_run_id, source_item_ref="item-0001",
        time_context_value="last_60m", transport=transport, clock=FakeClock(),
    )
    assert receipt["status"] == "SUCCESS"
    artifact = _read_artifact(tmp_path, receipt, "application_info.json")
    item = artifact["data"]["items"][0]
    assert item["attributes"]["language"] == "Java"
    assert item["attributes"]["technology"] == "Apache Tomcat"
    assert item["attributes"]["tech_description"] == "Apache Tomcat(9.0.29),Java"
    assert item["identity"]["application_id"] == "1615"


def test_agent_version_request_matches_capture_and_normalizes(tmp_path):
    request = agent_version_request("2751")
    assert request["path"] == "/server-api/action/trace/detail/queryAgentVersionInfo"
    assert request["body"] == {"instanceId": "2751", "lang": "zh_CN"}

    store = RunStore(tmp_path)
    source_run_id = _write_item_run(store, {
        "item_ref": "instance-0001",
        "kind": "instance",
        "wire_identity": {"bizSystemId": "1060", "applicationId": "1615", "instanceId": "2751"},
    })
    transport = FakeTransport([_fixture("agent_version.json")])
    receipt = run_source_capability(
        store=store, config=_config(tmp_path), capability="agent_version",
        source_run_id=source_run_id, source_item_ref="instance-0001",
        time_context_value="last_60m", transport=transport, clock=FakeClock(),
    )
    assert receipt["status"] == "SUCCESS"
    item = _read_artifact(tmp_path, receipt, "agent_version.json")["data"]["items"][0]
    assert item["agent"]["java_agent_version"] == "3.7.2"
    assert item["agent"]["one_agent_version"] == "2.6.6.0"
    assert item["agent"]["stack_snapshot_enabled"] is False
    assert item["agent"]["os"] == "linux"


def test_instance_cpu_chart_request_matches_capture_and_normalizes(tmp_path):
    identity = {"bizSystemId": "1060", "applicationId": "1615", "instanceId": "2751"}
    request = instance_cpu_chart_request(identity, TIME_CONTEXT)
    assert request["path"] == "/server-api/instance/cpu/chart"
    assert request["body"] == {
        "name": "Tyapm3ad6e1fc",
        "data": "",
        "timePeriod": "60",
        "endTime": "2026-08-04 18:58:00",
        "bizSystemId": "1060",
        "applicationId": "1615",
        "instanceId": "2751",
        "lang": "zh_CN",
    }

    store = RunStore(tmp_path)
    source_run_id = _write_item_run(store, {
        "item_ref": "instance-0001",
        "kind": "instance",
        "wire_identity": {"bizSystemId": "1060", "applicationId": "1615", "instanceId": "2751"},
    })
    transport = FakeTransport([_fixture("instance_cpu_chart.json")])
    receipt = run_source_capability(
        store=store, config=_config(tmp_path), capability="instance_cpu_chart",
        source_run_id=source_run_id, source_item_ref="instance-0001",
        time_context_value="last_60m", transport=transport, clock=FakeClock(),
    )
    assert receipt["status"] == "SUCCESS"
    item = _read_artifact(tmp_path, receipt, "instance_cpu_chart.json")["data"]["items"][0]
    series = item["series"][0]
    assert series["name"] == "CPU使用率"
    assert series["unit"] == "percent"
    assert series["summary"] == {"min": 0, "max": 3, "avg": 1.5, "point_count": 4}


def test_health_windows_request_matches_capture_and_normalizes(tmp_path):
    request = health_windows_request("1060", "1615", TIME_CONTEXT)
    assert request["path"] == "/server-api/health/simpleTrace"
    assert request["body"] == {
        "endTime": "2026-08-04 18:58",
        "timePeriod": "60",
        "targetName": "1615",
        "targetType": "SAPP",
        "bizSystemId": "1060",
        "lang": "zh_CN",
    }

    store = RunStore(tmp_path)
    source_run_id = _write_item_run(store, {
        "item_ref": "item-0001",
        "kind": "candidate",
        "wire_identity": {"bizSystemId": "1060", "applicationId": "1615"},
    })
    transport = FakeTransport([_fixture("health_windows.json")])
    receipt = run_source_capability(
        store=store, config=_config(tmp_path), capability="health_windows",
        source_run_id=source_run_id, source_item_ref="item-0001",
        time_context_value="last_60m", transport=transport, clock=FakeClock(),
    )
    assert receipt["status"] == "SUCCESS"
    artifact = _read_artifact(tmp_path, receipt, "health_windows.json")
    assert artifact["data"]["window_count"] == 3
    assert artifact["data"]["event_level_counts"] == {"0": 2, "1": 1}
    assert artifact["data"]["items"][1]["window"]["event_level"] == 1


def test_trace_sql_request_matches_capture_and_normalizes(tmp_path):
    identity = {"bizSystemId": "1064", "treeId": "97dbc5d56f93e8f4_8", "traceId": "339020080", "queryTimestamp": 1783247157844}
    request = trace_sql_request(identity, TIME_CONTEXT)
    assert request["path"] == "/server-api/action/trace/detail/traceSqlInfo"
    assert request["body"] == {
        "treeId": "97dbc5d56f93e8f4_8",
        "traceId": "339020080",
        "bizSystemId": "1064",
        "queryTimestamp": 1783247157844,
        "timePeriod": "60",
        "endTime": "2026-08-04 18:58",
        "lang": "zh_CN",
    }

    store = RunStore(tmp_path)
    source_run_id = _write_item_run(store, {
        "item_ref": "trace-node-0001",
        "kind": "trace_tree_node",
        "wire_identity": {"bizSystemId": "1064", "treeId": "97dbc5d56f93e8f4_8", "traceId": "339020080", "queryTimestamp": 1783247157844},
        "trace_sample": {
            "trace_id": "339020080",
            "trace_sample_ref": "run-trace-a/item-0001",
            "observed_time": {"timestamp_epoch_ms": 1783247157844},
        },
    })
    transport = FakeTransport([_fixture("trace_sql.json")])
    receipt = run_source_capability(
        store=store, config=_config(tmp_path), capability="trace_sql",
        source_run_id=source_run_id, source_item_ref="trace-node-0001",
        time_context_value="last_60m", transport=transport, clock=FakeClock(),
    )
    assert receipt["status"] == "SUCCESS"
    artifact = _read_artifact(tmp_path, receipt, "trace_sql.json")
    item = artifact["data"]["items"][0]
    assert "SELECT COUNT( ? ) FROM POR_USER" in item["sql"]
    assert item["wire_identity"]["treeId"] == "97dbc5d56f93e8f4_8"
    assert artifact["requested_time_context"] == artifact["time_context"]
    assert item["observed_time"] == {"timestamp_epoch_ms": 1783247157844}
    assert item["trace_sample"] == {
        "trace_id": "339020080",
        "trace_sample_ref": "run-trace-a/item-0001",
        "observed_time": {"timestamp_epoch_ms": 1783247157844},
    }


def test_trace_snapshot_request_matches_capture_and_normalizes(tmp_path):
    identity = {"bizSystemId": "1062", "traceId": "337759079", "queryTimestamp": 1783243386425}
    request = trace_snapshot_request(identity, TIME_CONTEXT)
    assert request["path"] == "/server-api/action/trace/detail/snapshotTimeInfo"
    assert request["body"] == {
        "timePeriod": "60",
        "endTime": "2026-08-04 18:58",
        "traceId": "337759079",
        "bizSystemId": "1062",
        "lang": "zh_CN",
        "traceIds": "",
        "queryTimestamp": 1783243386425,
    }

    store = RunStore(tmp_path)
    source_run_id = _write_item_run(store, {
        "item_ref": "item-0001",
        "kind": "trace",
        "wire_identity": {"bizSystemId": "1062", "traceId": "337759079", "queryTimestamp": 1783243386425},
        "trace_sample": {
            "trace_id": "337759079",
            "trace_sample_ref": "run-trace-b/item-0001",
            "observed_time": {"timestamp_epoch_ms": 1783243386425},
        },
    })
    transport = FakeTransport([_fixture("trace_snapshot.json")])
    receipt = run_source_capability(
        store=store, config=_config(tmp_path), capability="trace_snapshot",
        source_run_id=source_run_id, source_item_ref="item-0001",
        time_context_value="last_60m", transport=transport, clock=FakeClock(),
    )
    assert receipt["status"] == "SUCCESS"
    artifact = _read_artifact(tmp_path, receipt, "trace_snapshot.json")
    assert artifact["data"]["span_count"] == 1
    span = artifact["data"]["items"][0]
    assert span["span"]["url"] == "http://www.npedi.com/matou/wenzhou/import/statistics"
    assert span["span"]["response_time"] == 2841.978
    assert span["span"]["params"] == {"type": "jy", "shipCode": "ZS389", "voyage": "26209S"}
    assert span["observed_time"] == {
        "start_epoch_ms": 1783243386425,
        "end_epoch_ms": 1783243389267.149,
    }
    assert span["trace_sample"]["trace_sample_ref"] == "run-trace-b/item-0001"
    assert span["trace_sample"]["trace_id"] == "337759079"


def test_trace_child_evidence_keeps_each_parent_sample_distinct():
    sql_items, _ = normalize_source(
        "trace_sql",
        _fixture("trace_sql.json"),
        {
            "capability": "read_trace_sql",
            "business_system_id": "1064",
            "trace_id": "trace-a",
            "tree_id": "tree-a",
            "query_timestamp": 1000,
            "trace_sample": {
                "trace_id": "trace-a",
                "trace_sample_ref": "run-trace-a/item-0001",
                "observed_time": {"timestamp_epoch_ms": 1000},
            },
        },
        run_id="run-sql-a",
        raw_ref="raw/response-0001.json",
    )
    snapshot_items, _ = normalize_source(
        "trace_snapshot",
        _fixture("trace_snapshot.json"),
        {
            "capability": "read_trace_snapshot",
            "business_system_id": "1062",
            "trace_id": "337759079",
            "query_timestamp": 2000,
            "trace_sample": {
                "trace_id": "337759079",
                "trace_sample_ref": "run-trace-b/item-0001",
                "observed_time": {"timestamp_epoch_ms": 2000},
            },
        },
        run_id="run-snapshot-b",
        raw_ref="raw/response-0001.json",
    )

    sql_sample = sql_items[0]["trace_sample"]
    snapshot_sample = snapshot_items[0]["trace_sample"]
    assert sql_sample["trace_sample_ref"] == "run-trace-a/item-0001"
    assert snapshot_sample["trace_sample_ref"] == "run-trace-b/item-0001"
    assert sql_sample["trace_id"] != snapshot_sample["trace_id"]
    assert sql_sample["observed_time"] != snapshot_sample["observed_time"]


def test_trace_snapshot_fails_closed_when_response_trace_differs_from_parent_sample():
    items, extra = normalize_source(
        "trace_snapshot",
        _fixture("trace_snapshot.json"),
        {
            "capability": "read_trace_snapshot",
            "business_system_id": "1062",
            "trace_id": "trace-a",
            "query_timestamp": 1000,
            "trace_sample": {
                "trace_id": "trace-a",
                "trace_sample_ref": "run-trace-a/item-0001",
                "observed_time": {"timestamp_epoch_ms": 1000},
            },
        },
        run_id="run-snapshot",
        raw_ref="raw/response-0001.json",
    )

    assert items == []
    assert extra["protocol_mismatch"] == {
        "reason_code": "TRACE_SAMPLE_IDENTITY_MISMATCH",
        "expected_trace_id": "trace-a",
        "observed_trace_ids": ["337759079"],
    }


def test_health_windows_empty_is_emphatic_empty(tmp_path):
    store = RunStore(tmp_path)
    source_run_id = _write_item_run(store, {
        "item_ref": "item-0001",
        "kind": "candidate",
        "wire_identity": {"bizSystemId": "1060", "applicationId": "1615"},
    })
    transport = FakeTransport([_fixture("health_windows_empty.json")])
    receipt = run_source_capability(
        store=store, config=_config(tmp_path), capability="health_windows",
        source_run_id=source_run_id, source_item_ref="item-0001",
        time_context_value="last_60m", transport=transport, clock=FakeClock(),
    )
    artifact = _read_artifact(tmp_path, receipt, "health_windows.json")
    assert artifact["status"] == "EMPTY"
    assert artifact["data"]["window_count"] == 0


def test_instance_cpu_chart_empty_is_emphatic_empty(tmp_path):
    store = RunStore(tmp_path)
    source_run_id = _write_item_run(store, {
        "item_ref": "instance-0001",
        "kind": "instance",
        "wire_identity": {"bizSystemId": "1060", "applicationId": "1615", "instanceId": "2751"},
    })
    transport = FakeTransport([_fixture("instance_cpu_chart_empty.json")])
    receipt = run_source_capability(
        store=store, config=_config(tmp_path), capability="instance_cpu_chart",
        source_run_id=source_run_id, source_item_ref="instance-0001",
        time_context_value="last_60m", transport=transport, clock=FakeClock(),
    )
    artifact = _read_artifact(tmp_path, receipt, "instance_cpu_chart.json")
    assert artifact["status"] == "EMPTY"


def test_trace_sql_empty_is_emphatic_empty(tmp_path):
    store = RunStore(tmp_path)
    source_run_id = _write_item_run(store, {
        "item_ref": "trace-node-0001",
        "kind": "trace_tree_node",
        "wire_identity": {"bizSystemId": "1064", "treeId": "t_1", "traceId": "339020080", "queryTimestamp": 1783247157844},
    })
    transport = FakeTransport([_fixture("trace_sql_empty.json")])
    receipt = run_source_capability(
        store=store, config=_config(tmp_path), capability="trace_sql",
        source_run_id=source_run_id, source_item_ref="trace-node-0001",
        time_context_value="last_60m", transport=transport, clock=FakeClock(),
    )
    artifact = _read_artifact(tmp_path, receipt, "trace_sql.json")
    assert artifact["status"] == "EMPTY"


def test_instance_identity_gates_agent_and_cpu(tmp_path):
    store = RunStore(tmp_path)
    source_run_id = _write_item_run(store, {
        "item_ref": "item-0001",
        "kind": "candidate",
        "wire_identity": {"bizSystemId": "1060", "applicationId": "1615"},
    })
    for capability in ("agent_version", "instance_cpu_chart"):
        receipt = run_source_capability(
            store=store, config=_config(tmp_path), capability=capability,
            source_run_id=source_run_id, source_item_ref="item-0001",
            time_context_value="last_60m", transport=FakeTransport([]), clock=FakeClock(),
        )
        assert receipt["status"] == "BLOCKED"
        assert receipt["reason_code"] == "SOURCE_TRANSITION_NOT_AVAILABLE"


def test_health_windows_requires_application_identity(tmp_path):
    store = RunStore(tmp_path)
    source_run_id = _write_item_run(store, {
        "item_ref": "item-0001",
        "kind": "candidate",
        "wire_identity": {"bizSystemId": "1060"},
    })
    receipt = run_source_capability(
        store=store, config=_config(tmp_path), capability="health_windows",
        source_run_id=source_run_id, source_item_ref="item-0001",
        time_context_value="last_60m", transport=FakeTransport([]), clock=FakeClock(),
    )
    assert receipt["status"] == "BLOCKED"
    assert receipt["reason_code"] == "SOURCE_IDENTITY_INCOMPLETE"


def test_trace_node_identity_gates_sql_and_snapshot(tmp_path):
    store = RunStore(tmp_path)
    source_run_id = _write_item_run(store, {
        "item_ref": "item-0001",
        "kind": "trace",
        "wire_identity": {"bizSystemId": "1062", "traceId": "337759079"},
    })
    receipt = run_source_capability(
        store=store, config=_config(tmp_path), capability="trace_sql",
        source_run_id=source_run_id, source_item_ref="item-0001",
        time_context_value="last_60m", transport=FakeTransport([]), clock=FakeClock(),
    )
    assert receipt["status"] == "BLOCKED"
    assert receipt["reason_code"] == "SOURCE_TRANSITION_NOT_AVAILABLE"

    store2 = RunStore(tmp_path)
    node_run_id = _write_item_run(store2, {
        "item_ref": "node-0001",
        "kind": "trace_tree_node",
        "wire_identity": {"bizSystemId": "1062", "treeId": "t_1", "traceId": "337759079", "queryTimestamp": 1},
    })
    receipt2 = run_source_capability(
        store=store2, config=_config(tmp_path), capability="trace_snapshot",
        source_run_id=node_run_id, source_item_ref="node-0001",
        time_context_value="last_60m", transport=FakeTransport([]), clock=FakeClock(),
    )
    assert receipt2["status"] == "BLOCKED"
    assert receipt2["reason_code"] == "SOURCE_TRANSITION_NOT_AVAILABLE"


def test_application_info_requires_application_id(tmp_path):
    store = RunStore(tmp_path)
    source_run_id = _write_item_run(store, {
        "item_ref": "item-0001",
        "kind": "candidate",
        "wire_identity": {"bizSystemId": "1060"},
    })
    receipt = run_source_capability(
        store=store, config=_config(tmp_path), capability="application_info",
        source_run_id=source_run_id, source_item_ref="item-0001",
        time_context_value="last_60m", transport=FakeTransport([]), clock=FakeClock(),
    )
    assert receipt["status"] == "BLOCKED"
    assert receipt["reason_code"] == "SOURCE_IDENTITY_INCOMPLETE"
