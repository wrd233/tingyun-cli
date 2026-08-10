import json
from pathlib import Path

from tingyun_cli.commands import run_source_capability
from tingyun_cli.config import Config
from tingyun_cli.source_capabilities import (
    action_chart_request,
    alarm_summary_request,
    apdex_series_request,
    error_smart_request,
    external_traces_request,
    health_level_statistics_request,
    request_info_request,
    trace_logs_request,
)
from tingyun_cli.storage import RunStore


FIXTURES = Path(__file__).parent / "fixtures" / "capture_2026_08_05"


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


TC = {
    "endpoint": {"timePeriod": 60, "endTime": "2026-08-05 12:00"},
    "resolved": {"start_epoch_ms": 1785819600000, "end_epoch_ms": 1785823200000},
}


def _run(tmp_path, capability, source=None, *, transport=None, chart="heap", event_type="1,4,7", expect_blocked=False):
    store = RunStore(tmp_path)
    source_run_id = None
    if source is not None:
        source_run_id = _write_item_run(store, source)
    receipt = run_source_capability(
        store=store, config=_config(tmp_path), capability=capability,
        source_run_id=source_run_id, source_item_ref=source.get("item_ref") if source else None,
        time_context_value="last_60m", transport=transport or FakeTransport([]), clock=FakeClock(),
        chart=chart, event_type=event_type,
    )
    return store, receipt


CANDIDATE = {"item_ref": "item-0001", "kind": "candidate", "wire_identity": {"bizSystemId": "1061", "applicationId": "1626", "actionId": "13166", "requestType": "TX,IF"}}


def test_alarm_rules_lists_all_configured_rules(tmp_path):
    store, receipt = _run(tmp_path, "alarm_rules", transport=FakeTransport([_fixture("alarm_rules.json")]))
    assert receipt["status"] == "SUCCESS"
    artifact = _read_artifact(tmp_path, receipt, "alarm_rules.json")
    items = artifact["data"]["items"]
    assert len(items) == 3
    first = items[0]
    assert first["scope"] == {"type": "alarm_rule", "rule_id": 135, "business_system_id": 1060, "business_system_name": "浙港通"}
    assert first["attributes"]["metrics"] == "堆内存使用率,CPU使用率"
    assert first["attributes"]["duration"] == 5


def test_alarm_config_catalog_lists_target_groups(tmp_path):
    store, receipt = _run(tmp_path, "alarm_config_catalog", transport=FakeTransport([_fixture("alarm_config_catalog.json")]))
    artifact = _read_artifact(tmp_path, receipt, "alarm_config_catalog.json")
    items = artifact["data"]["items"]
    assert items[0]["identity"]["target_code"] == "$$app_ue"
    assert any(group["groupCode"] == "$user_id" for group in items[0]["attributes"]["groups"])


def test_request_info_normalizes_transaction_context(tmp_path):
    transport = FakeTransport([_fixture("request_info.json")])
    store, receipt = _run(tmp_path, "request_info", source=CANDIDATE, transport=transport)
    artifact = _read_artifact(tmp_path, receipt, "request_info.json")
    item = artifact["data"]["items"][0]
    assert item["attributes"]["action_display_name"] == "SpringController/news/tmyNews"
    assert item["wire_identity"]["actionId"] == "13166"


def test_action_chart_request_shape_and_normalization(tmp_path):
    request = action_chart_request("response_time_breakdown", {"applicationId": "1633", "actionId": "13385", "requestType": "TX,IF"}, TC)
    assert request["body"]["metric"] == "response_time_breakdown"
    assert request["body"]["seriesType"] == "pie"
    assert request["body"]["labels"] == {"applicationIds": ["1633"], "actionTypes": ["TX,IF"], "actionIds": ["13385"]}
    assert request["body"]["timePeriod"] == "60"
    store, receipt = _run(tmp_path, "action_chart", source=CANDIDATE, transport=FakeTransport([_fixture("action_chart_breakdown.json")]), chart="response_time_breakdown")
    artifact = _read_artifact(tmp_path, receipt, "action_chart.json")
    item = artifact["data"]["items"][0]
    assert item["series"][0]["name"] == "总耗时占比"
    assert item["series"][0]["summary"]["point_count"] > 0


def test_apdex_series_request_and_normalization(tmp_path):
    request = apdex_series_request("1064", TC)
    assert request["body"] == {"timePeriod": "60", "endTime": "2026-08-05 12:00", "businessType": "BIZ_SYSTEM", "bizSystemId": "1064", "lang": "zh_CN"}
    store, receipt = _run(tmp_path, "apdex_series", source=CANDIDATE, transport=FakeTransport([_fixture("apdex_series.json")]))
    artifact = _read_artifact(tmp_path, receipt, "apdex_series.json")
    assert artifact["data"]["items"][0]["series"][0]["name"] == "Apdex"


def test_external_traces_requires_dependency_identity_and_normalizes(tmp_path):
    store, receipt = _run(tmp_path, "external_traces", source=CANDIDATE)
    assert receipt["status"] == "BLOCKED"
    dep = {"item_ref": "external-0001", "kind": "external_dependency", "wire_identity": {"bizSystemId": "1062", "applicationId": "1619", "componentType": "External", "componentSubtype": "http", "componentName": "10.120.2.108:9988", "opName": "/ctos/jy/import/statistics"}}
    store2, receipt2 = _run(tmp_path, "external_traces", source=dep, transport=FakeTransport([_fixture("external_traces.json")]))
    artifact = _read_artifact(tmp_path, receipt2, "external_traces.json")
    assert artifact["data"]["items"][0]["identity"]["trace_id"] == "908835"


def test_error_smart_actions_and_exceptions(tmp_path):
    request = error_smart_request("actions", "1062", "EDI", "1619", TC)
    assert request["body"]["errorLevel"] == "ER"
    import re
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}", request["body"]["beginTime"])
    store, receipt = _run(tmp_path, "error_smart_actions", source=CANDIDATE, transport=FakeTransport([_fixture("error_smart_actions.json")]))
    artifact = _read_artifact(tmp_path, receipt, "error_smart_actions.json")
    assert artifact["data"]["items"][0]["attributes"]["errorCount"] == 31
    store2, receipt2 = _run(tmp_path, "error_smart_exceptions", source=CANDIDATE, transport=FakeTransport([_fixture("error_smart_exceptions.json")]))
    artifact2 = _read_artifact(tmp_path, receipt2, "error_smart_exceptions.json")
    assert artifact2["data"]["items"][0]["attributes"]["traceCount"] == 46


def test_apm_profiles_and_instance_agent_check(tmp_path):
    store, receipt = _run(tmp_path, "apm_profiles", transport=FakeTransport([_fixture("apm_profiles.json")]))
    artifact = _read_artifact(tmp_path, receipt, "apm_profiles.json")
    assert artifact["data"]["items"][0]["attributes"]["enableMetricAbbr"] is False
    store2, receipt2 = _run(tmp_path, "instance_agent_check", source=CANDIDATE, transport=FakeTransport([_fixture("instance_agent_check.json")]))
    artifact2 = _read_artifact(tmp_path, receipt2, "instance_agent_check.json")
    assert artifact2["data"]["items"][0]["attributes"]["agent_present"] is True


def test_health_level_statistics_normalizes_counts(tmp_path):
    store, receipt = _run(tmp_path, "health_level_statistics", source=CANDIDATE, transport=FakeTransport([_fixture("health_level_statistics.json")]))
    artifact = _read_artifact(tmp_path, receipt, "health_level_statistics.json")
    item = artifact["data"]["items"][0]
    assert item["attributes"]["biz_system"]["normal"] == 1
    assert item["attributes"]["instance"]["normal"] == 42


def test_alarm_summary_trigger_and_count(tmp_path):
    request = alarm_summary_request("trigger", TC)
    assert request["path"] == "/nalarm-api/event/trace/triggerChartState"
    assert request["body"]["eventType"] == "1,4,7"
    store, receipt = _run(tmp_path, "alarm_summary", transport=FakeTransport([_fixture("alarm_summary_trigger.json")]), chart="trigger")
    artifact = _read_artifact(tmp_path, receipt, "alarm_summary.json")
    assert artifact["data"]["items"][0]["attributes"]["series"][0]["name"] == "apm.alarm.event.status.warn"
    store2, receipt2 = _run(tmp_path, "alarm_summary", transport=FakeTransport([_fixture("alarm_summary_count.json")]), chart="count")
    artifact2 = _read_artifact(tmp_path, receipt2, "alarm_summary.json")
    assert artifact2["data"]["items"][0]["attributes"]["counts"]["2"] == 4


def test_trace_logs_requires_trace_and_normalizes_log_rows(tmp_path):
    store, receipt = _run(tmp_path, "trace_logs", source={"item_ref": "node-0001", "kind": "trace_tree_node", "wire_identity": {"traceId": "t", "bizSystemId": "b"}})
    assert receipt["status"] == "BLOCKED"
    trace = {
        "item_ref": "item-0001",
        "kind": "trace",
        "wire_identity": {
            "bizSystemId": "1062",
            "applicationId": "1619",
            "traceId": "e9b9fb1470323495",
        },
        "trace_sample": {
            "trace_id": "e9b9fb1470323495",
            "trace_sample_ref": "run-trace-log/item-0001",
            "observed_time": {"timestamp_epoch_ms": 1784117245000},
        },
    }
    store2, receipt2 = _run(tmp_path, "trace_logs", source=trace, transport=FakeTransport([_fixture("trace_logs.json")]))
    artifact = _read_artifact(tmp_path, receipt2, "trace_logs.json")
    item = artifact["data"]["items"][0]
    assert "[onesite-web]" in item["attributes"]["content"]
    assert item["identity"]["trace_id"] == "e9b9fb1470323495"
    assert item["observed_time"] == {"timestamp_epoch_ms": 1784117245181}
    assert item["trace_sample"]["trace_sample_ref"] == "run-trace-log/item-0001"
