import json
import os
from pathlib import Path

from tingyun_cli.commands import run_source_capability
from tingyun_cli.config import Config
from tingyun_cli.local_navigation import show_item
from tingyun_cli.storage import RunStore


FIXTURES = Path(__file__).parent / "fixtures" / "capture_2026_07_15"
SEMANTIC_FIXTURES = Path(__file__).parent / "fixtures" / "semantic_polish"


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


def test_source_capability_alarm_events_creates_immutable_run_without_source_item(tmp_path):
    store = RunStore(tmp_path)
    transport = FakeTransport([{"status": 200, "data": {"content": [{
        "id": "alarm-1",
        "level": "CRITICAL",
        "target": {"value": "findRelation"},
        "parentGroup": [{"key": "$biz_system_id", "value": "1061"}, {"key": "$application_id", "value": "1626"}],
    }]}}])

    receipt = run_source_capability(
        store=store,
        config=_config(tmp_path),
        capability="alarm_events",
        time_context_value="last_30m",
        transport=transport,
        clock=FakeClock(),
    )

    run_path = tmp_path / "runs" / receipt["run_id"]
    artifact = json.loads((run_path / "evidence" / "alarm_events.json").read_text())
    assert receipt["status"] == "SUCCESS"
    assert transport.requests[0]["path"] == "/nalarm-api/event/traceList"
    assert artifact["kind"] == "alarm_events"
    item = artifact["data"]["items"][0]
    assert item["item_type"] == "alarm_event"
    assert item["scope"] == {"type": "alarm", "alarm_id": "alarm-1"}
    assert item["identity"]["business_system_id"] == "1061"
    assert item["identity"]["application_id"] == "1626"
    assert item["wire_identity"]["alarmEventId"] == "alarm-1"
    assert item["source_run_id"] == receipt["run_id"]
    assert item["source_refs"] == ["raw/response-0001.json"]


def test_source_capability_recent_requests_is_identity_gated_and_ranking_specific(tmp_path):
    store = RunStore(tmp_path)
    source_run_id = _write_item_run(store, {
        "item_ref": "item-0001",
        "kind": "business_system_candidate",
        "wire_identity": {"bizSystemId": "1061"},
    })
    transport = FakeTransport([{"status": 200, "data": {"content": [{
        "applicationId": 1626,
        "applicationName": "app",
        "actionId": 13172,
        "actionName": "findRelation",
        "requestType": "WEB",
        "responseTimeMillisecondAvg": 129000,
        "errorRate": 0.5,
    }]}}])

    receipt = run_source_capability(
        store=store,
        config=_config(tmp_path),
        capability="recent_requests",
        source_run_id=source_run_id,
        source_item_ref="item-0001",
        time_context_value="last_30m",
        ranking="error",
        transport=transport,
        clock=FakeClock(),
    )

    run_path = tmp_path / "runs" / receipt["run_id"]
    artifact = json.loads((run_path / "evidence" / "recent_requests.json").read_text())
    assert transport.requests[0]["path"] == "/server-api/webaction/list/errorList"
    assert artifact["source"]["capability"] == "list_recent_requests"
    assert artifact["source"]["ranking"] == "error"
    item = artifact["data"]["items"][0]
    assert item["item_type"] == "request_candidate"
    assert item["scope"] == {
        "type": "transaction",
        "business_system_id": "1061",
        "application_id": 1626,
        "action_id": 13172,
    }
    assert item["source"] == {"capability": "list_recent_requests", "ranking": "error"}
    assert item["selection_provenance"] == {"strategy": "error_rank", "rank": 1, "candidate_count": 1}
    assert item["metrics"]["response_avg"]["value"] == 129000
    assert item["wire_identity"]["bizSystemId"] == "1061"
    assert "investigate_trace" not in item["available_actions"]
    assert {"source_application_info", "source_error_traces", "source_recent_requests"} <= set(
        item["available_actions"]
    )
    blocker = next(
        row for row in item["action_blockers"] if row["action"] == "investigate_trace"
    )
    assert blocker["reason_code"] == "RANKING_LINEAGE_NOT_INHERITED"
    assert blocker["input"] == {"from": f'{receipt["run_id"]}/request-candidate-0001'}
    assert item["source_run_id"] == receipt["run_id"]
    assert item["source_refs"] == ["raw/response-0001.json"]


def test_source_capability_blocks_missing_identity_before_http(tmp_path):
    store = RunStore(tmp_path)
    source_run_id = _write_item_run(store, {
        "item_ref": "item-0001",
        "kind": "candidate",
        "wire_identity": {"applicationId": "1626"},
    })
    transport = FakeTransport([])

    receipt = run_source_capability(
        store=store,
        config=_config(tmp_path),
        capability="recent_requests",
        source_run_id=source_run_id,
        source_item_ref="item-0001",
        time_context_value="last_30m",
        ranking="error",
        transport=transport,
        clock=FakeClock(),
    )

    assert receipt["status"] == "BLOCKED"
    assert receipt["reason_code"] == "SOURCE_IDENTITY_INCOMPLETE"
    assert transport.requests == []


def test_source_capability_alarm_detail_uses_alarm_identity_and_normalizes_detail(tmp_path):
    store = RunStore(tmp_path)
    source_run_id = _write_item_run(store, {
        "item_ref": "alarm-event-0001",
        "kind": "alarm_event",
        "wire_identity": {"alarmEventId": "alarm-1", "bizSystemId": "1061", "applicationId": "1626"},
    })
    transport = FakeTransport([_fixture("alarm_detail.json")])

    receipt = run_source_capability(
        store=store,
        config=_config(tmp_path),
        capability="alarm_detail",
        source_run_id=source_run_id,
        source_item_ref="alarm-event-0001",
        time_context_value="last_30m",
        transport=transport,
        clock=FakeClock(),
    )

    run_path = tmp_path / "runs" / receipt["run_id"]
    artifact = json.loads((run_path / "evidence" / "alarm_detail.json").read_text())
    item = artifact["data"]["items"][0]

    assert transport.requests[0]["path"] == "/nalarm-api/event/trace"
    assert transport.requests[0]["body"]["id"] == "alarm-1"
    assert item["item_type"] == "alarm_detail"
    assert item["scope"] == {"type": "alarm", "alarm_id": "alarm-fake-1"}
    assert item["identity"]["event_trace_ids"] == ["event-fake-1"]
    assert item["identity"]["business_system_id"] == "biz-fake-1"
    assert item["identity"]["application_id"] == "app-fake-1"
    assert item["identity"]["action_id"] == "action-fake-1"
    assert item["wire_identity"]["targetType"] == "$$transaction"
    assert item["wire_identity"]["metric"] == "response_time"
    assert len(artifact["data"]["items"]) == 1
    assert item["source_run_id"] == receipt["run_id"]


def test_alarm_detail_instance_target_projects_exact_instance_identity(tmp_path):
    store = RunStore(tmp_path)
    source_run_id = _write_item_run(store, {
        "item_ref": "alarm-event-0001",
        "kind": "alarm_event",
        "wire_identity": {
            "alarmEventId": "alarm-instance-1",
            "bizSystemId": "biz-1",
            "applicationId": "app-1",
        },
    })
    response = json.loads(
        (SEMANTIC_FIXTURES / "alarm_detail_instance.json").read_text()
    )

    receipt = run_source_capability(
        store=store,
        config=_config(tmp_path),
        capability="alarm_detail",
        source_run_id=source_run_id,
        source_item_ref="alarm-event-0001",
        time_context_value="last_30m",
        transport=FakeTransport([response]),
        clock=FakeClock(),
    )

    run_path = tmp_path / "runs" / receipt["run_id"]
    item = json.loads(
        (run_path / "evidence" / "alarm_detail.json").read_text()
    )["data"]["items"][0]

    assert item["identity"]["instance_id"] == "instance-2670"
    assert item["wire_identity"]["instanceId"] == "instance-2670"
    assert item["wire_identity"]["targetType"] == "$$application_instance"
    assert item["target"] == {
        "type": "INSTANCE",
        "display": "example-instance",
    }
    assert item["alarm"] == {
        "name": "heap-threshold",
        "metric": "heap_used",
        "code_index": "avg",
        "threshold": 80,
        "value_scale": "RAW_UNSPECIFIED",
        "observed_value": 92,
        "policy_id": "policy-1",
        "policy_check_mode": 1,
        "product": "SERVER",
        "severity": "WARNING",
        "trigger_time": 1000,
        "recovery_time": 2000,
    }
    shown = show_item(
        tmp_path, f"{receipt['run_id']}/alarm-detail-0001"
    )
    assert shown["identity"]["instanceId"] == "instance-2670"
    assert set(shown["available_transition_ids"]) >= {
        "source_agent_version",
        "source_instance_cpu_chart",
        "source_jvm_chart",
    }
    assert shown["facts"] == {
        "alarm": item["alarm"],
        "target": item["target"],
    }

    jvm_transport = FakeTransport([{"status": 200, "data": {}}])
    jvm_receipt = run_source_capability(
        store=store,
        config=_config(tmp_path),
        capability="jvm_chart",
        source_run_id=receipt["run_id"],
        source_item_ref="alarm-detail-0001",
        time_context_value="last_30m",
        transport=jvm_transport,
        clock=FakeClock(),
    )
    assert jvm_receipt["status"] == "SUCCESS"
    assert jvm_transport.requests[0]["body"]["instanceId"] == "instance-2670"


def test_alarm_detail_application_target_does_not_invent_instance_identity(tmp_path):
    store = RunStore(tmp_path)
    source_run_id = _write_item_run(store, {
        "item_ref": "alarm-event-0001",
        "kind": "alarm_event",
        "wire_identity": {"alarmEventId": "alarm-application-1"},
    })
    response = json.loads(
        (SEMANTIC_FIXTURES / "alarm_detail_application.json").read_text()
    )

    receipt = run_source_capability(
        store=store,
        config=_config(tmp_path),
        capability="alarm_detail",
        source_run_id=source_run_id,
        source_item_ref="alarm-event-0001",
        time_context_value="last_30m",
        transport=FakeTransport([response]),
        clock=FakeClock(),
    )

    run_path = tmp_path / "runs" / receipt["run_id"]
    item = json.loads(
        (run_path / "evidence" / "alarm_detail.json").read_text()
    )["data"]["items"][0]

    assert item["target"] == {
        "type": "APPLICATION",
        "display": "example-application",
    }
    assert item["identity"]["instance_id"] is None
    assert "instanceId" not in item["wire_identity"]


def test_alarm_item_show_bounds_large_event_payload_to_key_summary(tmp_path):
    store = RunStore(tmp_path)
    source_run_id = _write_item_run(store, {
        "item_ref": "alarm-event-0001",
        "kind": "alarm_event",
        "wire_identity": {"alarmEventId": "alarm-large-1"},
    })
    response = json.loads(
        (SEMANTIC_FIXTURES / "alarm_detail_instance.json").read_text()
    )
    response["data"]["id"] = "alarm-large-1"
    response["data"]["headers"] = {
        "Authorization": "Bearer should-never-project",
        "Cookie": "session=should-never-project",
    }
    response["data"]["alarmEventItems"] = [
        {
            "eventTraceId": f"event-{index}",
            "beginTime": 1000 + index,
            "ctime": 2000 + index,
            **({"triggerType": True} if index == 0 else {}),
            **({"resolveType": True} if index == 999 else {}),
        }
        for index in range(1000)
    ]

    receipt = run_source_capability(
        store=store,
        config=_config(tmp_path),
        capability="alarm_detail",
        source_run_id=source_run_id,
        source_item_ref="alarm-event-0001",
        time_context_value="last_30m",
        transport=FakeTransport([response]),
        clock=FakeClock(),
    )

    shown = show_item(
        tmp_path, f"{receipt['run_id']}/alarm-detail-0001"
    )
    assert shown["facts"]["alarm"]["trigger_time"] == 1000
    assert shown["facts"]["alarm"]["recovery_time"] == 2999
    assert shown["identity"]["eventItems"]["count"] == 1000
    serialized = json.dumps(shown)
    assert "should-never-project" not in serialized
    assert len(serialized) < 10000


def test_source_capability_alarm_metric_series_requires_detail_identity_and_preserves_series(tmp_path):
    store = RunStore(tmp_path)
    source_run_id = _write_item_run(store, {
        "item_ref": "alarm-detail-0001",
        "kind": "alarm_detail",
        "wire_identity": {
            "alarmEventId": 123,
            "metric": "response_time",
            "codeIndex": "avg",
            "policyId": 456,
            "policyCheckMode": 1,
            "product": "SERVER",
            "targetType": "ACTION",
            "eventItems": [{"eventTraceId": "event-trace-1"}],
        },
    })
    transport = FakeTransport([_fixture("alarm_metric_chart.json")])

    receipt = run_source_capability(
        store=store,
        config=_config(tmp_path),
        capability="alarm_metric_series",
        source_run_id=source_run_id,
        source_item_ref="alarm-detail-0001",
        time_context_value="last_30m",
        transport=transport,
        clock=FakeClock(),
    )

    run_path = tmp_path / "runs" / receipt["run_id"]
    artifact = json.loads((run_path / "evidence" / "alarm_metric_series.json").read_text())

    assert transport.requests[0]["path"] == "/nalarm-api/event/metric/chart"
    assert transport.requests[0]["body"]["metric"] == "response_time"
    assert artifact["kind"] == "alarm_metric_series"
    assert artifact["source"]["capability"] == "read_alarm_metric_series"
    assert artifact["data"]["items"][0] == {"item_ref": "series-point-0001", "item_type": "metric_series_point", "source_run_id": receipt["run_id"], "source_refs": ["raw/response-0001.json"], "series_name": "current", "x": 1000, "y": 42}
    assert artifact["data"]["items"][0]["source_refs"] == ["raw/response-0001.json"]


def test_source_capability_application_instances_normalizes_complete_instance_list(tmp_path):
    store = RunStore(tmp_path)
    source_run_id = _write_item_run(store, {
        "item_ref": "item-0001",
        "kind": "candidate",
        "wire_identity": {"bizSystemId": "1061", "applicationId": "1626"},
    })
    transport = FakeTransport([{"status": 200, "data": {
        "nodes": [
            {"id": "app-1626", "type": "APPLICATION", "name": "group-legal"},
            {"id": "server1", "type": "INSTANCE", "instanceId": "server1", "name": "server1", "ip": "10.0.0.1"},
            {"id": "server2", "type": "INSTANCE", "instanceId": "server2", "name": "server2", "ip": "10.0.0.2"},
        ],
        "edges": [],
    }}])

    receipt = run_source_capability(
        store=store,
        config=_config(tmp_path),
        capability="application_instances",
        source_run_id=source_run_id,
        source_item_ref="item-0001",
        time_context_value="last_30m",
        transport=transport,
        clock=FakeClock(),
    )

    run_path = tmp_path / "runs" / receipt["run_id"]
    artifact = json.loads((run_path / "evidence" / "instance_context.json").read_text())

    assert transport.requests[0]["path"] == "/server-api/application/instance/select"
    assert artifact["source"]["capability"] == "read_application_overview"
    assert artifact["data"]["instance_count"] == 2
    assert [item["identity"]["instance_id"] for item in artifact["data"]["items"]] == ["server1", "server2"]
    assert artifact["data"]["items"][0]["scope"] == {
        "type": "instance",
        "business_system_id": "1061",
        "application_id": "1626",
        "instance_id": "server1",
    }
    assert artifact["data"]["items"][0]["source_run_id"] == receipt["run_id"]
    assert set(artifact["data"]["items"][0]["available_actions"]) == {
        "source_agent_version",
        "source_instance_meta", "source_jvm_thread_pools",
        "source_instance_cpu_chart",
        "source_jvm_chart",
        "source_trace_search",
        "source_interface_list",
        # --- v1.5 Track B ---
        "source_collection_settings",
    }
    assert artifact["data"]["items"][0]["action_contracts"][0]["input"] == {
        "from": f'{receipt["run_id"]}/instance-0001'
    }


def test_source_capability_external_calls_normalizes_dependency_items(tmp_path):
    store = RunStore(tmp_path)
    source_run_id = _write_item_run(store, {
        "item_ref": "item-0001",
        "kind": "candidate",
        "wire_identity": {"bizSystemId": "1061", "applicationId": "1626"},
    })
    transport = FakeTransport([{"status": 200, "data": {"content": [{
        "host": "file-open.tianyancha.com",
        "uri": "https://file-open.tianyancha.com/open",
        "callCount": 17,
        "errorCount": 9,
        "responseTimeMillisecondAvg": 129000,
    }]}}])

    receipt = run_source_capability(
        store=store,
        config=_config(tmp_path),
        capability="external_calls",
        source_run_id=source_run_id,
        source_item_ref="item-0001",
        time_context_value="last_30m",
        transport=transport,
        clock=FakeClock(),
    )

    run_path = tmp_path / "runs" / receipt["run_id"]
    artifact = json.loads((run_path / "evidence" / "external_calls.json").read_text())
    item = artifact["data"]["items"][0]

    assert transport.requests[0]["path"] == "/server-api/application/ext/uriList"
    assert item["item_type"] == "external_dependency"
    assert item["scope"] == {
        "type": "external_dependency",
        "business_system_id": "1061",
        "application_id": "1626",
        "dependency": "file-open.tianyancha.com",
    }
    assert item["metrics"]["call_count"]["value"] == 17
    assert item["metrics"]["error_count"]["value"] == 9
    assert item["metrics"]["response_avg"]["unit"] == "ms"
    assert item["dependency_uri"] == "https://file-open.tianyancha.com/open"
    assert item["source_refs"] == ["raw/response-0001.json"]
    assert item.get("available_actions") in (None, [])
    blocker = next(
        row for row in item["action_blockers"] if row["action"] == "source_external_traces"
    )
    assert blocker["reason_code"] == "SOURCE_IDENTITY_INCOMPLETE"
    assert "componentName" in blocker["missing_identity_fields"]


def test_source_capability_trace_exceptions_normalizes_exception_items(tmp_path):
    store = RunStore(tmp_path)
    source_run_id = _write_item_run(store, {
        "item_ref": "item-0001",
        "kind": "trace_tree_node",
        "wire_identity": {
            "bizSystemId": "1061",
            "treeId": "tree-error-1",
            "traceId": "trace-129s",
            "queryTimestamp": 1000,
        },
        "trace_sample": {
            "trace_id": "trace-129s",
            "trace_sample_ref": "run-trace-a/item-0001",
            "observed_time": {"timestamp_epoch_ms": 1000},
        },
    })
    transport = FakeTransport([_fixture("trace_exceptions.json")])

    receipt = run_source_capability(
        store=store,
        config=_config(tmp_path),
        capability="trace_exceptions",
        source_run_id=source_run_id,
        source_item_ref="item-0001",
        time_context_value="last_30m",
        transport=transport,
        clock=FakeClock(),
    )

    run_path = tmp_path / "runs" / receipt["run_id"]
    artifact = json.loads((run_path / "evidence" / "trace_exceptions.json").read_text())
    item = artifact["data"]["items"][0]

    assert transport.requests[0]["path"] == "/server-api/action/trace/detail/exceptions"
    assert transport.requests[0]["body"]["treeId"] == "tree-error-1"
    assert transport.requests[0]["body"]["queryTimestamp"] == 1000
    assert "actionGuid" not in transport.requests[0]["body"]
    assert item["item_type"] == "trace_exception"
    assert item["scope"] == {"type": "trace_node", "trace_id": "trace-129s", "tree_id": "tree-error-1"}
    assert item["identity"]["exception_class"] == "ExampleException"
    assert item["message"] == "example failure"
    assert item["stack"] == ["example.Service.call(Service.java:1)"]
    assert item["source_run_id"] == receipt["run_id"]
    assert item["observed_time"] == {"timestamp_epoch_ms": 1000}
    assert item["trace_sample"]["trace_sample_ref"] == "run-trace-a/item-0001"


def test_source_capability_trace_stack_is_exact_node_scoped_and_bounded(tmp_path):
    store = RunStore(tmp_path)
    source_run_id = _write_item_run(store, {
        "item_ref": "trace-node-0002",
        "kind": "trace_tree_node",
        "wire_identity": {
            "bizSystemId": "1061",
            "treeId": "tree-error-1",
            "traceId": "trace-129s",
            "queryTimestamp": 1000,
        },
        "trace_sample": {
            "trace_id": "trace-129s",
            "trace_sample_ref": "run-trace-a/item-0001",
            "observed_time": {"timestamp_epoch_ms": 1000},
        },
    })
    transport = FakeTransport([_fixture("trace_stack.json")])

    receipt = run_source_capability(
        store=store,
        config=_config(tmp_path),
        capability="trace_stack",
        source_run_id=source_run_id,
        source_item_ref="trace-node-0002",
        time_context_value="last_30m",
        transport=transport,
        clock=FakeClock(),
    )

    run_path = tmp_path / "runs" / receipt["run_id"]
    artifact = json.loads((run_path / "evidence" / "trace_stack.json").read_text())
    item = artifact["data"]["items"][0]

    assert receipt["status"] == "SUCCESS"
    assert len(transport.requests) == 1
    assert transport.requests[0]["path"] == "/server-api/action/trace/detail/stackTraces"
    assert transport.requests[0]["body"]["treeId"] == "tree-error-1"
    assert transport.requests[0]["body"]["traceId"] == "trace-129s"
    assert transport.requests[0]["body"]["queryTimestamp"] == 1000
    assert item["item_type"] == "trace_stack"
    assert item["scope"] == {"type": "trace_node", "trace_id": "trace-129s", "tree_id": "tree-error-1"}
    assert item["frames"] == ["example.Service.call(Service.java:1)", "example.Controller.run(Controller.java:2)"]
    assert item["observed_time"] == {"timestamp_epoch_ms": 1000}
    assert item["trace_sample"]["trace_sample_ref"] == "run-trace-a/item-0001"
    assert artifact["execution"]["attempt_count"] == 1


def test_trace_stack_requires_exact_node_identity_before_http(tmp_path):
    store = RunStore(tmp_path)
    source_run_id = _write_item_run(store, {
        "item_ref": "trace-1",
        "kind": "trace",
        "wire_identity": {"bizSystemId": "biz-1", "traceId": "trace-1", "treeId": "tree-1", "queryTimestamp": 1000},
    })
    transport = FakeTransport([])

    receipt = run_source_capability(
        store=store, config=_config(tmp_path), capability="trace_stack",
        source_run_id=source_run_id, source_item_ref="trace-1",
        time_context_value="last_30m", transport=transport, clock=FakeClock(),
    )

    assert receipt["status"] == "BLOCKED"
    assert receipt["reason_code"] == "SOURCE_TRANSITION_NOT_AVAILABLE"
    assert transport.requests == []


def test_trace_stack_protocol_shape_mismatch_is_failed_not_empty(tmp_path):
    store = RunStore(tmp_path)
    source_run_id = _write_item_run(store, {
        "item_ref": "trace-node-0002",
        "kind": "trace_tree_node",
        "wire_identity": {"bizSystemId": "1061", "treeId": "tree-error-1", "traceId": "trace-129s", "queryTimestamp": 1000},
    })

    receipt = run_source_capability(
        store=store, config=_config(tmp_path), capability="trace_stack",
        source_run_id=source_run_id, source_item_ref="trace-node-0002", time_context_value="last_30m",
        transport=FakeTransport([{"status": 200, "data": {"frames": ["unexpected"]}}]), clock=FakeClock(),
    )

    artifact = json.loads((tmp_path / "runs" / receipt["run_id"] / "evidence" / "trace_stack.json").read_text())
    assert receipt["status"] == "PARTIAL"
    assert artifact["status"] == "FAILED"
    assert artifact["error"]["reason_code"] == "PROTOCOL_SHAPE_MISMATCH"
    assert artifact["data"]["items"] == []


def test_trace_exceptions_requires_exact_node_identity_before_http(tmp_path):
    store = RunStore(tmp_path)
    source_run_id = _write_item_run(store, {"item_ref": "trace-1", "kind": "trace", "wire_identity": {"bizSystemId": "biz-1", "traceId": "trace-1", "treeId": "tree-1", "queryTimestamp": 1000}})
    transport = FakeTransport([])

    receipt = run_source_capability(store=store, config=_config(tmp_path), capability="trace_exceptions", source_run_id=source_run_id, source_item_ref="trace-1", time_context_value="last_30m", transport=transport, clock=FakeClock())

    assert receipt["status"] == "BLOCKED"
    assert receipt["reason_code"] == "SOURCE_TRANSITION_NOT_AVAILABLE"
    assert transport.requests == []


def test_response_ranking_alone_can_expose_main_verified_trace_action(tmp_path):
    store = RunStore(tmp_path)
    source_run_id = _write_item_run(store, {
        "item_ref": "item-0001",
        "kind": "business_system_candidate",
        "wire_identity": {"bizSystemId": "1061"},
    })
    row = {"applicationId": "1626", "actionId": "13172", "requestType": "TX,IF", "actionName": "SpringController/example/work"}

    receipt = run_source_capability(
        store=store, config=_config(tmp_path), capability="recent_requests",
        source_run_id=source_run_id, source_item_ref="item-0001", time_context_value="last_30m",
        ranking="response", transport=FakeTransport([{"status": 200, "data": {"content": [row]}}]), clock=FakeClock(),
    )

    item = json.loads((tmp_path / "runs" / receipt["run_id"] / "evidence" / "recent_requests.json").read_text())["data"]["items"][0]
    assert "investigate_trace" in item["available_actions"]
    assert {"source_application_info", "source_health_windows", "source_recent_requests"} <= set(item["available_actions"])
    assert item["source_run_id"] == receipt["run_id"]
    assert item["wire_identity"]["requestType"] == "TX,IF"


def test_optional_performance_series_are_one_request_source_runs(tmp_path):
    store = RunStore(tmp_path)
    source_run_id = _write_item_run(store, {"item_ref": "item-0001", "kind": "business_system_candidate", "wire_identity": {"bizSystemId": "1061"}})

    for capability, expected_path, unit in [
        ("performance_error_series", "/server-api/application/charts/error", "percent"),
        ("performance_throughput_series", "/server-api/application/charts/throught", "per_second"),
    ]:
        transport = FakeTransport([{"status": 200, "data": {"series": [{"time": "08:45", "value": 3}]}}])
        receipt = run_source_capability(
            store=store, config=_config(tmp_path), capability=capability,
            source_run_id=source_run_id, source_item_ref="item-0001", time_context_value="last_30m",
            transport=transport, clock=FakeClock(),
        )
        run_path = tmp_path / "runs" / receipt["run_id"]
        manifest = json.loads((run_path / "manifest.json").read_text())
        artifact = json.loads(next((run_path / "evidence").glob("performance_*.json")).read_text())
        assert transport.requests[0]["path"] == expected_path
        assert manifest["live_request_count"] == 1
        assert json.loads((run_path / "preflight.json").read_text())["expected_logical_request_count"] == 1
        assert artifact["data"]["metric"]["unit"] == unit


def test_source_failed_and_empty_are_separate_with_dynamic_provenance(tmp_path):
    store = RunStore(tmp_path)
    source_run_id = _write_item_run(store, {"item_ref": "item-0001", "kind": "business_system_candidate", "wire_identity": {"bizSystemId": "1061"}})

    failed = run_source_capability(
        store=store, config=_config(tmp_path), capability="recent_requests", source_run_id=source_run_id,
        source_item_ref="item-0001", time_context_value="last_30m", ranking="response",
        transport=FakeTransport([{"transport_status": 500, "status": 500, "message": "failure"}]), clock=FakeClock(),
    )
    empty = run_source_capability(
        store=store, config=_config(tmp_path), capability="recent_requests", source_run_id=source_run_id,
        source_item_ref="item-0001", time_context_value="last_30m", ranking="response",
        transport=FakeTransport([{"status": 200, "data": {"content": []}}]), clock=FakeClock(),
    )

    failed_artifact = json.loads((tmp_path / "runs" / failed["run_id"] / "evidence" / "recent_requests.json").read_text())
    empty_artifact = json.loads((tmp_path / "runs" / empty["run_id"] / "evidence" / "recent_requests.json").read_text())
    assert failed_artifact["status"] == "FAILED"
    assert failed_artifact["derived_from"] == ["raw/response-0001.json"]
    assert failed_artifact["error"]["reason_code"] == "UPSTREAM_HTTP_ERROR"
    assert empty_artifact["status"] == "EMPTY"


def test_source_validation_and_auth_happen_before_live_lock(tmp_path, monkeypatch):
    monkeypatch.delenv("TINGYUN_AUTHORIZATION", raising=False)
    store = RunStore(tmp_path)
    source_run_id = _write_item_run(store, {"item_ref": "item-0001", "kind": "candidate", "wire_identity": {}})
    (tmp_path / "live.lock").write_text(json.dumps({"pid": os.getpid()}), encoding="utf-8")

    invalid = run_source_capability(
        store=store, config=_config(tmp_path), capability="recent_requests", source_run_id=source_run_id,
        source_item_ref="item-0001", time_context_value="last_30m", transport=FakeTransport([]), clock=FakeClock(),
    )
    auth_missing = run_source_capability(
        store=store, config=_config(tmp_path), capability="alarm_events", time_context_value="last_30m", clock=FakeClock(),
    )

    assert invalid["reason_code"] == "SOURCE_IDENTITY_INCOMPLETE"
    assert auth_missing["reason_code"] == "AUTH_NOT_CONFIGURED"


def test_sapp_shared_events_and_exact_continuations(tmp_path):
    from tingyun_cli.local_navigation import can_item, show_run

    store = RunStore(tmp_path)
    parent = _write_item_run(store, {
        "item_ref": "alarm-event-0001", "kind": "alarm_event",
        "wire_identity": {"alarmEventId": "alarm-app"},
    })
    response = json.loads((SEMANTIC_FIXTURES / "alarm_detail_sapp.json").read_text())
    events = response["data"]["alarmEventItems"]
    events[:0] = [{"eventTraceId": str(i), "alarmEventDetails": [{}]} for i in range(23)]
    transport = FakeTransport([response, {"code": 200, "data": {"series": []}},
                               {"code": 200, "data": {"content": []}}])
    args = dict(store=store, config=_config(tmp_path), transport=transport,
                time_context_value="last_30m", clock=FakeClock())
    receipt = run_source_capability(**args, capability="alarm_detail", source_run_id=parent,
                                    source_item_ref="alarm-event-0001")
    run = receipt["run_id"]
    data = json.loads((tmp_path / "runs" / run / "evidence/alarm_detail.json").read_text())["data"]
    assert data["event_groups"] == {"0": events}
    assert all("eventItems" not in item["wire_identity"] for item in data["items"])
    last = data["items"][-1]
    assert last["identity"]["application_id"] == "app-2"
    assert last["identity"]["event_trace_ids"] == ["last"]
    assert last["target"] == {"type": "APPLICATION", "display": "example-app"}
    assert last["alarm"]["value_scale"] == "RATIO_0_TO_1"
    assert last["alarm"]["observed_value"] == 0.9966
    preview = show_run(tmp_path, run, offset=22)["artifacts"][0]["preview"]
    assert [p["display"]["has_metric"] for p in preview] == [False, True]
    assert "source_alarm_metric_series" not in preview[0]["transition_ids"]
    available = can_item(tmp_path, preview[1]["ref"])["transitions"]
    assert {t["transition_id"] for t in available if t["status"] == "AVAILABLE"} >= {
        "source_application_instances", "source_alarm_metric_series"}
    for capability in ("alarm_metric_series", "application_instances"):
        run_source_capability(**args, capability=capability, source_run_id=run,
                              source_item_ref="alarm-detail-0024")
    assert transport.requests[1]["body"]["eventItems"] == events
    assert transport.requests[2]["body"]["applicationId"] == "app-2"


def test_stack_empty_and_failed_receipts(tmp_path):
    store = RunStore(tmp_path)
    parent = _write_item_run(store, {
        "item_ref": "trace-node-0002", "kind": "trace_tree_node",
        "wire_identity": {"bizSystemId": "1", "treeId": "node", "traceId": "trace", "queryTimestamp": 1000},
    })
    for fields in ({}, {"data": None}, {"data": []}, {"data": [1]}):
        receipt = run_source_capability(
            store=store, config=_config(tmp_path), capability="trace_stack",
            source_run_id=parent, source_item_ref="trace-node-0002", time_context_value="last_30m",
            transport=FakeTransport([{"code": 200, "transport_status": 200, **fields}]), clock=FakeClock())
        bad = fields.get("data") == [1]
        assert receipt["status"] == ("PARTIAL" if bad else "SUCCESS")
        assert receipt["artifact_summary"] == [{
            "name": "trace_stack", "status": "FAILED" if bad else "EMPTY", "item_count": 0,
            "reason_code": "PROTOCOL_SHAPE_MISMATCH" if bad else "EMPTY_STACK_DATA"}]


def test_single_alarm_page_and_event_summary(tmp_path):
    row = {"id": "a", "eventType": 1, "eventLevel": 2, "eventStatus": 0, "duration": 9,
           "policyName": "test", "description": ["missing"], "beginTime": 100,
           "target": {"key": "$$application_instance", "valueText": "example"}}
    transport = FakeTransport([{"code": 200, "data": {"content": [row], "totalElements": 11}}])
    receipt = run_source_capability(store=RunStore(tmp_path), config=_config(tmp_path),
                                    capability="alarm_events", time_context_value="last_30m",
                                    page=2, transport=transport, clock=FakeClock())
    assert [req["body"]["pageNumber"] for req in transport.requests] == ["2"]
    facts = show_item(tmp_path, receipt["run_id"] + "/alarm-event-0001")["facts"]
    assert facts.items() >= {"event_type": 1, "event_level": 2, "event_status": 0, "duration": 9,
                             "policy_name": "test", "description": ["missing"], "begin_time": 100,
                             "target": {"type": "INSTANCE", "display": "example"}}.items()


def test_audit_normalization_preserves_wire_and_counts():
    from tingyun_cli.source_normalization import normalize_source
    from tingyun_cli.transitions import evaluate_item_transitions

    def normalize(kind, data):
        source = {"business_system_id": "biz", "application_id": "app", "trace_id": "t",
                  "tree_id": "node", "query_timestamp": 1, "capability": kind}
        return normalize_source(kind, {"data": data}, source, run_id="run-a", raw_ref="raw/ref")

    items, _ = normalize("external_calls", [{"text": "external", "value": "/external"}])
    blocked = evaluate_item_transitions(items[0], "run-a/external-dependency-0001")["blocked_transitions"]
    assert next(t for t in blocked if t["transition_id"] == "source_external_traces")["missing_identity_fields"] == ["componentName"]
    row = {"name": "Top", "stack": ["Caused by: First", " caused by Last: detail", "  at line"]}
    items, _ = normalize("trace_exceptions", [row])
    assert items[0]["identity"]["exception_class"] == "Top"
    assert items[0]["caused_by"] == "Last: detail" and items[0]["wire_signal"] == row
    items, _ = normalize("error_smart_exceptions", [{"instanceName": "NULL"}])
    assert items[0]["attributes"]["instanceName"] is None
    items, summary = normalize("error_traces", [{"traceGuid": guid} for guid in "abab"])
    assert len(items) == 4 and summary["duplicate_count"] == summary["distinct_trace_guid_count"] == 2
    items, summary = normalize("jvm_chart", {})
    assert items == [] and summary["reason_code"] == "EMPTY_JVM_CHARTS"


def test_topology_health_sentinel_keeps_raw_and_zero_values():
    from tingyun_cli.core_artifacts import _topology_artifact
    from tingyun_cli.http import ExecutionResult

    nodes = [{"info": {"health": -1, "response": 0}}, {"info": {"health": 0}}]
    result = ExecutionResult("SUCCESS", {"data": {"nodes": nodes}}, "raw/response.json",
                             None, ("raw/response.json",), 1, False, False)
    normalized = _topology_artifact(result, {}, {})["data"]["structural_nodes"]
    assert normalized == [{"info": {"health": None, "response": 0}}, {"info": {"health": 0}}]
    assert nodes[0]["info"]["health"] == -1
