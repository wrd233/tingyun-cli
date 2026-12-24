import json
import re
from pathlib import Path

from tingyun_cli.commands import run_source_capability
from tingyun_cli.config import Config
from tingyun_cli.local_navigation import show_item
from tingyun_cli.source_capabilities import jvm_chart_request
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


def test_alarm_events_request_matches_capture_verified_shape(tmp_path):
    store = RunStore(tmp_path)
    transport = FakeTransport([_fixture("alarm_trace_list_trigger.json")])

    receipt = run_source_capability(
        store=store,
        config=_config(tmp_path),
        capability="alarm_events",
        time_context_value="last_30m",
        transport=transport,
        clock=FakeClock(),
    )

    body = transport.requests[0]["body"]
    assert transport.requests[0]["path"] == "/nalarm-api/event/traceList"
    assert body["eventType"] == "1,4,7"
    assert body["frequent"] == "0"
    assert body["pageSize"] == "10"
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}", body["endTime"])
    assert receipt["status"] == "SUCCESS"

    artifact = _read_artifact(tmp_path, receipt, "alarm_events.json")
    item = artifact["data"]["items"][0]
    assert item["item_type"] == "alarm_event"
    assert item["identity"]["business_system_id"] == "1060"
    assert item["identity"]["application_id"] == "1615"
    assert item["scope"]["alarm_id"] == 90000000000001
    assert item["wire_identity"]["alarmEventId"] == 90000000000001


def test_alarm_events_resolve_event_type_matches_recovery_list(tmp_path):
    store = RunStore(tmp_path)
    transport = FakeTransport([_fixture("alarm_trace_list_resolve.json")])

    receipt = run_source_capability(
        store=store,
        config=_config(tmp_path),
        capability="alarm_events",
        time_context_value="last_60m",
        event_type="2,3,5,6",
        transport=transport,
        clock=FakeClock(),
    )

    assert transport.requests[0]["body"]["eventType"] == "2,3,5,6"
    assert receipt["status"] == "SUCCESS"
    artifact = _read_artifact(tmp_path, receipt, "alarm_events.json")
    item = artifact["data"]["items"][0]
    assert item["identity"]["business_system_id"] == "1060"
    assert item["identity"]["application_id"] == "1615"
    assert artifact["data"]["raw_shape"] == {"data_type": "object", "keys": ["content", "pageNumber", "pageSize", "totalElements"]}


def test_alarm_detail_summary_consumes_capture_verified_nested_event_shape():
    trigger_items, _ = normalize_source(
        "alarm_detail",
        _fixture("alarm_trace_list_trigger.json"),
        {"capability": "read_alarm_event_detail"},
        run_id="run-alarm-trigger",
        raw_ref="raw/response-0001.json",
    )
    resolve_items, _ = normalize_source(
        "alarm_detail",
        _fixture("alarm_trace_list_resolve.json"),
        {"capability": "read_alarm_event_detail"},
        run_id="run-alarm-resolve",
        raw_ref="raw/response-0001.json",
    )

    trigger = trigger_items[0]
    resolved = resolve_items[0]
    assert trigger["target"] == {
        "type": "INSTANCE",
        "display": "sps-KylinV10SP3-Zgt-10-190-61-21-GFGS:8767(10.190.61.21)",
    }
    assert trigger["alarm"] == {
        "name": "浙港通-JVM",
        "metric": "jvm_mem_utilization",
        "code_index": "A",
        "threshold": 0.6,
        "value_scale": "RAW_UNSPECIFIED",
        "observed_value": 0.6378,
        "policy_id": 135,
        "policy_check_mode": 1,
        "product": "$$apm",
        "severity": 1,
        "trigger_time": 1785840780000,
    }
    assert trigger["wire_identity"]["codeIndex"] == "A"
    assert "source_alarm_metric_series" in trigger["available_actions"]
    assert "recovery_time" not in trigger["alarm"]
    assert resolved["alarm"]["observed_value"] == 0.192
    assert resolved["alarm"]["recovery_time"] == 1785840290000
    assert "trigger_time" not in resolved["alarm"]


def test_application_instances_uses_instance_select_and_normalizes_rows(tmp_path):
    store = RunStore(tmp_path)
    source_run_id = _write_item_run(store, {
        "item_ref": "item-0001",
        "kind": "candidate",
        "wire_identity": {"bizSystemId": "1060", "applicationId": "1615"},
    })
    transport = FakeTransport([_fixture("instance_select.json")])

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

    assert transport.requests[0]["path"] == "/server-api/application/instance/select"
    assert transport.requests[0]["body"]["bizSystemId"] == "1060"
    assert transport.requests[0]["body"]["applicationId"] == "1615"
    assert receipt["status"] == "SUCCESS"

    artifact = _read_artifact(tmp_path, receipt, "instance_context.json")
    items = artifact["data"]["items"]
    assert len(items) == 4
    assert items[0]["kind"] == "instance"
    assert items[0]["wire_identity"]["instanceId"] == 2751
    assert "10.190.61.21" in items[0]["name"]


def test_jvm_chart_request_variants_match_capture_evidence():
    identity = {"bizSystemId": "1060", "applicationId": "1615", "instanceId": "2751"}
    time_context = {
        "endpoint": {"timePeriod": 60, "endTime": "2026-08-04 18:58"},
        "resolved": {"end_epoch_ms": 1785841080000},
    }

    heap = jvm_chart_request("heap", identity, time_context)
    gc = jvm_chart_request("gc", identity, time_context)
    threads = jvm_chart_request("threads", identity, time_context)

    assert heap["path"] == "/server-api/instance/jvm/chart"
    assert heap["body"] == {
        "name": "Heap Usage",
        "metricScope": "Memory",
        "metricCategory": "Heap",
        "metricName": "Used,Committed,Max",
        "onlyQueryType": "false",
        "timePeriod": "60",
        "endTime": "2026-08-04 18:58:00",
        "bizSystemId": "1060",
        "applicationId": "1615",
        "instanceId": "2751",
        "lang": "zh_CN",
    }
    assert gc["body"]["name"] == "GC"
    assert gc["body"]["metricScope"] == "GC"
    assert gc["body"]["metricName"] == "Count,Time"
    assert "metricCategory" not in gc["body"]
    assert threads["body"]["metricCategory"] == "NULL"
    assert threads["body"]["metricName"] == "Count"


def test_jvm_chart_heap_normalization_builds_deterministic_summary(tmp_path):
    store = RunStore(tmp_path)
    source_run_id = _write_item_run(store, {
        "item_ref": "instance-0001",
        "kind": "instance",
        "wire_identity": {"bizSystemId": "1060", "applicationId": "1615", "instanceId": "2751"},
    })
    transport = FakeTransport([_fixture("jvm_heap_chart.json")])

    receipt = run_source_capability(
        store=store,
        config=_config(tmp_path),
        capability="jvm_chart",
        source_run_id=source_run_id,
        source_item_ref="instance-0001",
        time_context_value="last_60m",
        chart="heap",
        transport=transport,
        clock=FakeClock(),
    )

    assert receipt["status"] == "SUCCESS"
    artifact = _read_artifact(tmp_path, receipt, "jvm_chart.json")
    assert artifact["data"]["chart"] == "heap"
    item = artifact["data"]["items"][0]
    assert item["kind"] == "jvm_chart"
    assert item["scope"]["instance_id"] == "2751"
    heap = next(chart for chart in item["charts"] if chart["chart"] == "Heap")
    used = next(series for series in heap["series"] if series["name"] == "Used Heap")
    assert used["summary"] == {"min": 349.3, "max": 909.2, "avg": 479.88, "point_count": 5}
    committed = next(series for series in heap["series"] if series["name"] == "Committed Heap")
    assert committed["summary"] == {"min": 2048.0, "max": 2048.0, "avg": 2048.0, "point_count": 5}
    used_summary = next(
        summary
        for summary in item["metric_summaries"]
        if summary["metric"] == "Used Heap"
    )
    assert used_summary == {
        "chart": "Heap",
        "metric": "Used Heap",
        "unit": "MB",
        "window": {
            "start_epoch_ms": 1785838500000,
            "end_epoch_ms": 1785840120000,
        },
        "min": 349.3,
        "max": 909.2,
        "avg": 479.88,
        "latest": 383.5,
        "point_count": 5,
    }
    shown = show_item(tmp_path, f"{receipt['run_id']}/jvm-chart-0001")
    assert shown["facts"] == {"metric_summaries": item["metric_summaries"]}
    assert "points" not in json.dumps(shown["facts"])


def test_jvm_chart_gc_and_threads_normalize_collector_keys(tmp_path):
    store = RunStore(tmp_path)
    source_run_id = _write_item_run(store, {
        "item_ref": "instance-0001",
        "kind": "instance",
        "wire_identity": {"bizSystemId": "1060", "applicationId": "1615", "instanceId": "2751"},
    })
    transport = FakeTransport([_fixture("jvm_gc_chart.json")])

    receipt = run_source_capability(
        store=store,
        config=_config(tmp_path),
        capability="jvm_chart",
        source_run_id=source_run_id,
        source_item_ref="instance-0001",
        time_context_value="last_60m",
        chart="gc",
        transport=transport,
        clock=FakeClock(),
    )
    artifact = _read_artifact(tmp_path, receipt, "jvm_chart.json")
    item = artifact["data"]["items"][0]
    assert [chart["chart"] for chart in item["charts"]] == ["G1 Young Generation", "SafePoint-Sync"]
    assert {
        (summary["metric"], summary["unit"], summary["latest"])
        for summary in item["metric_summaries"]
    } >= {
        ("G1 Young Generation Minor / 次数", "", 1.0),
        ("G1 Young Generation Minor / 总时间", "ms", 6.0),
    }

    transport2 = FakeTransport([_fixture("jvm_threads_chart.json")])
    receipt2 = run_source_capability(
        store=store,
        config=_config(tmp_path),
        capability="jvm_chart",
        source_run_id=source_run_id,
        source_item_ref="instance-0001",
        time_context_value="last_60m",
        chart="threads",
        transport=transport2,
        clock=FakeClock(),
    )
    artifact2 = _read_artifact(tmp_path, receipt2, "jvm_chart.json")
    item2 = artifact2["data"]["items"][0]
    threads_chart = item2["charts"][0]
    assert threads_chart["chart"] == "NULL"
    assert threads_chart["series"][0]["summary"]["min"] == 161.0
    assert threads_chart["series"][0]["summary"]["max"] == 164.2


def test_jvm_item_show_keeps_large_series_bounded_to_metric_summary(tmp_path):
    store = RunStore(tmp_path)
    source_run_id = _write_item_run(store, {
        "item_ref": "instance-0001",
        "kind": "instance",
        "wire_identity": {
            "bizSystemId": "biz-1",
            "applicationId": "app-1",
            "instanceId": "instance-1",
        },
    })
    points = [
        {"x": 1_780_000_000_000 + index * 60_000, "y": float(index)}
        for index in range(1000)
    ]
    response = {
        "status": 200,
        "data": {
            "Heap": {
                "data": {
                    "series": [{"name": "Used Heap", "data": points}],
                    "yAxis": [{"tickUnit": "MB"}],
                }
            }
        },
    }

    receipt = run_source_capability(
        store=store,
        config=_config(tmp_path),
        capability="jvm_chart",
        source_run_id=source_run_id,
        source_item_ref="instance-0001",
        time_context_value="last_60m",
        chart="heap",
        transport=FakeTransport([response]),
        clock=FakeClock(),
    )

    shown = show_item(tmp_path, f"{receipt['run_id']}/jvm-chart-0001")
    summary = shown["facts"]["metric_summaries"][0]
    assert summary["point_count"] == 1000
    assert summary["latest"] == 999.0
    serialized = json.dumps(shown)
    assert "points" not in serialized
    assert len(serialized) < 5000


def test_jvm_chart_requires_instance_identity(tmp_path):
    store = RunStore(tmp_path)
    source_run_id = _write_item_run(store, {
        "item_ref": "item-0001",
        "kind": "candidate",
        "wire_identity": {"bizSystemId": "1060", "applicationId": "1615"},
    })

    receipt = run_source_capability(
        store=store,
        config=_config(tmp_path),
        capability="jvm_chart",
        source_run_id=source_run_id,
        source_item_ref="item-0001",
        time_context_value="last_60m",
        chart="heap",
        transport=FakeTransport([]),
        clock=FakeClock(),
    )

    assert receipt["status"] == "BLOCKED"
    assert receipt["reason_code"] == "SOURCE_TRANSITION_NOT_AVAILABLE"
