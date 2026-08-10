import json
from pathlib import Path

from tingyun_cli import cli
from tingyun_cli.commands import run_source_capability
from tingyun_cli.config import Config
from tingyun_cli.source_capabilities import error_traces_request, trace_locate_request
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


def _run(tmp_path, capability, source=None, *, transport=None, error_name=None):
    store = RunStore(tmp_path)
    source_run_id = None
    if source is not None:
        source_run_id = _write_item_run(store, source)
    receipt = run_source_capability(
        store=store, config=_config(tmp_path), capability=capability,
        source_run_id=source_run_id, source_item_ref=source.get("item_ref") if source else None,
        time_context_value="last_60m", transport=transport or FakeTransport([]), clock=FakeClock(),
        error_name=error_name,
    )
    return store, receipt


SOURCE = {"item_ref": "item-0001", "kind": "candidate", "wire_identity": {"bizSystemId": "1061", "applicationId": "1626"}}
ERROR_TRACE = {
    "item_ref": "error-trace-0001",
    "kind": "error_trace",
    "wire_identity": {
        "bizSystemId": "1061",
        "applicationId": "1626",
        "actionType": "TX",
        "actionId": "13643",
        "traceGuid": "95431ca18a408cc6",
        "timestampTrace": 1785855162661,
    },
}


def test_error_traces_request_shape():
    request = error_traces_request("1061", "1626", "HTTP ERROR CODE: 500", {
        "endpoint": {"timePeriod": 60, "endTime": "2026-08-05 12:00"},
        "resolved": {"end_epoch_ms": 1785823200000},
    })
    assert request["method"] == "POST"
    assert request["path"] == "/server-api/errorTrace"
    assert request["runtime_surface"] == "ADVANCED_SOURCE"
    assert request["body"]["errorName"] == "HTTP ERROR CODE: 500"
    assert request["body"]["pageSize"] == "100"


def test_error_traces_requires_explicit_error_name(tmp_path):
    store, receipt = _run(tmp_path, "error_traces", source=SOURCE)
    assert receipt["status"] == "BLOCKED"
    assert receipt["reason_code"] == "SOURCE_IDENTITY_INCOMPLETE"


def test_error_traces_normalizes_rows_with_locate_contract(tmp_path):
    transport = FakeTransport([_fixture("error_traces.json")])
    store, receipt = _run(tmp_path, "error_traces", source=SOURCE, transport=transport, error_name="HTTP ERROR CODE: 500")
    assert receipt["status"] == "SUCCESS"
    assert transport.requests[0]["body"]["errorName"] == "HTTP ERROR CODE: 500"
    artifact = _read_artifact(tmp_path, receipt, "error_traces.json")
    items = artifact["data"]["items"]
    assert len(items) == 3
    first = items[0]
    assert first["kind"] == "error_trace"
    assert first["wire_identity"]["traceGuid"] == "95431ca18a408cc6"
    assert first["wire_identity"]["timestampTrace"] == 1785855162661
    assert first["identity"]["error_name"] == "HTTP ERROR CODE: 500"
    assert first["error"]["error_url"].startswith("http://10.190.22.23/")
    assert "source_trace_locate" in first["available_actions"]
    locate_contract = next(row for row in first["action_contracts"] if row["action"] == "source_trace_locate")
    assert locate_contract["cli"] == {"command": "source", "capability": "trace-locate"}


def test_trace_locate_request_shape():
    request = trace_locate_request(ERROR_TRACE["wire_identity"], {
        "endpoint": {"timePeriod": 60, "endTime": "2026-08-05 12:00"},
        "resolved": {"end_epoch_ms": 1785823200000},
    })
    assert request["path"] == "/server-api/action/trace/detail"
    assert request["body"]["traceGuid"] == "95431ca18a408cc6"
    assert request["body"]["queryTimestamp"] == 1785855162661
    assert request["variant_id"] == "locate_by_guid"


def test_trace_locate_requires_error_trace_identity(tmp_path):
    store, receipt = _run(tmp_path, "trace_locate", source=SOURCE)
    assert receipt["status"] == "BLOCKED"
    assert receipt["reason_code"] == "SOURCE_TRANSITION_NOT_AVAILABLE"


def test_trace_locate_resolves_trace_id_and_detail_url(tmp_path):
    transport = FakeTransport([_fixture("trace_locate.json")])
    store, receipt = _run(tmp_path, "trace_locate", source=ERROR_TRACE, transport=transport)
    assert receipt["status"] == "SUCCESS"
    artifact = _read_artifact(tmp_path, receipt, "trace_locate.json")
    items = artifact["data"]["items"]
    assert len(items) == 1
    item = items[0]
    assert item["identity"]["trace_id"] == "1606079152"
    assert item["resolved_trace"]["status"] == "500"
    assert item["resolved_trace"]["instance_id"] == 2692
    assert item["resolved_trace"]["url"].startswith("http://10.190.22.23/")
    url = item["resolved_trace"]["trace_detail_url"]
    assert url.startswith("http://10.190.11.88:8080/web/server/trace-detail/tx/1061/1606079152?")
    assert "applicationId=1626" in url
    assert "actionGuid=95431ca18a408cc6" in url
    assert "traceGuid=95431ca18a408cc6" in url
    assert "timePeriod=60" in url
    assert "endTime=" in url
    assert "tab=log" in url
    for action in ("inspect_call_tree", "source_trace_snapshot", "source_trace_logs"):
        assert action in item["available_actions"]


def test_depth_trace_url_renders_captured_template_without_http(tmp_path, capsys):
    rc = cli.main([
        "--data-root", str(tmp_path),
        "depth", "trace-url",
        "--trace-id", "339020080",
        "--biz-system-id", "1064",
        "--application-id", "1633",
        "--action-guid", "11334d8e0b9aefed",
        "--time-period", "1106",
        "--end-time", "2026-07-05 18:26",
        "--tab", "log",
    ])
    assert rc == 0
    output = json.loads(capsys.readouterr().out)
    assert output["command"] == "depth trace-url"
    assert output["status"] == "SUCCESS"
    assert output["actual_request_count"] == 0
    assert output["trace_detail_url"] == (
        "http://10.190.11.88:8080/web/server/trace-detail/tx/1064/339020080"
        "?applicationId=1633&actionGuid=11334d8e0b9aefed&traceGuid=11334d8e0b9aefed"
        "&timePeriod=1106&endTime=2026-07-05%2018%3A26&tab=log"
    )
    assert not (tmp_path / "runs").exists()
