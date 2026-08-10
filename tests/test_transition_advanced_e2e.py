import json
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

from tingyun_cli.cli import main
from tingyun_cli.commands import run_investigate, run_source_capability
from tingyun_cli.config import Config
from tingyun_cli.storage import RunStore
from tingyun_cli.transitions import runtime_source_capability


FIXTURES_0715 = Path(__file__).parent / "fixtures" / "capture_2026_07_15"
FIXTURES_0804 = Path(__file__).parent / "fixtures" / "capture_2026_08_04"
FIXTURES_0805 = Path(__file__).parent / "fixtures" / "capture_2026_08_05"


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


def _config(root):
    return Config(
        base_url="https://tingyun.example",
        data_root=root,
        min_request_interval_seconds=0,
    )


def _fixture(root, name):
    return json.loads((root / name).read_text(encoding="utf-8"))


def _run_cli(root, *args):
    stdout = StringIO()
    with redirect_stdout(stdout):
        assert main(["--data-root", str(root), *args]) == 0
    return json.loads(stdout.getvalue())


def _write_item_run(root, item):
    store = RunStore(root)
    run = store.begin_run(command="fixture", run_type="SOURCE")
    store.write_json(
        run.path / "evidence" / "items.json",
        {
            "schema_version": 1,
            "kind": "items",
            "status": "SUCCESS",
            "data": {"items": [item]},
        },
    )
    store.finalize_run(
        run,
        manifest={
            "schema_version": 1,
            "run_id": run.run_id,
            "run_type": "SOURCE",
            "command": "fixture",
            "overall": "SUCCESS",
            "artifacts": [
                {"kind": "items", "path": "evidence/items.json", "status": "SUCCESS"}
            ],
            "coverage_ref": "coverage.json",
            "live_request_count": 0,
        },
        coverage={"schema_version": 1, "overall": "SUCCESS", "artifacts": {}},
    )
    return f'{run.run_id}/{item["item_ref"]}'


def _transition(root, ref, transition_id):
    output = _run_cli(root, "can", "--from", ref)
    row = next(
        value for value in output["transitions"] if value["transition_id"] == transition_id
    )
    assert output["actual_request_count"] == 0
    return row


def _source_from_transition(root, row, response, **parameters):
    ref = row["invocation"]["input"]["from"]
    run_id, item_ref = ref.split("/", 1)
    transport = FakeTransport([response])
    receipt = run_source_capability(
        store=RunStore(root),
        config=_config(root),
        capability=runtime_source_capability(row["invocation"]["capability"]),
        source_run_id=run_id,
        source_item_ref=item_ref,
        time_context_value="last_60m",
        transport=transport,
        clock=FakeClock(),
        **parameters,
    )
    assert receipt["status"] == "SUCCESS"
    assert len(transport.requests) == row["logical_request_budget"] == 1
    preflight = json.loads(
        (root / "runs" / receipt["run_id"] / "preflight.json").read_text(
            encoding="utf-8"
        )
    )
    assert preflight["expected_logical_request_count"] == row["logical_request_budget"]
    return receipt


def _first_preview_ref(root, run_id, artifact_name):
    shown = _run_cli(root, "run", "show", run_id)
    artifact = next(row for row in shown["artifacts"] if row["name"] == artifact_name)
    return artifact["preview"][0]["ref"]


def test_instance_to_jvm_consumes_each_projected_edge(tmp_path):
    candidate_ref = _write_item_run(
        tmp_path,
        {
            "item_ref": "item-0001",
            "kind": "candidate",
            "wire_identity": {"bizSystemId": "1060", "applicationId": "1615"},
        },
    )
    instances = _source_from_transition(
        tmp_path,
        _transition(tmp_path, candidate_ref, "source_application_instances"),
        {
            "status": 200,
            "data": {
                "nodes": [
                    {"type": "INSTANCE", "instanceId": "2751", "name": "server-1"}
                ]
            },
        },
    )
    instance_ref = _first_preview_ref(tmp_path, instances["run_id"], "instance_context")
    jvm = _source_from_transition(
        tmp_path,
        _transition(tmp_path, instance_ref, "source_jvm_chart"),
        _fixture(FIXTURES_0804, "jvm_heap_chart.json"),
        chart="heap",
    )

    assert _first_preview_ref(tmp_path, jvm["run_id"], "jvm_chart").endswith(
        "/jvm-chart-0001"
    )


def test_alarm_event_to_detail_to_metric_consumes_each_projected_edge(tmp_path):
    events_transport = FakeTransport(
        [
            {
                "status": 200,
                "data": {
                    "content": [
                        {
                            "id": "alarm-1",
                            "parentGroup": {
                                "$biz_system_id": "1061",
                                "$application_id": "1626",
                            },
                        }
                    ]
                },
            }
        ]
    )
    events = run_source_capability(
        store=RunStore(tmp_path),
        config=_config(tmp_path),
        capability="alarm_events",
        time_context_value="last_60m",
        transport=events_transport,
        clock=FakeClock(),
    )
    event_ref = _first_preview_ref(tmp_path, events["run_id"], "alarm_events")
    detail = _source_from_transition(
        tmp_path,
        _transition(tmp_path, event_ref, "source_alarm_detail"),
        _fixture(FIXTURES_0715, "alarm_detail.json"),
    )
    detail_ref = _first_preview_ref(tmp_path, detail["run_id"], "alarm_detail")
    metric = _source_from_transition(
        tmp_path,
        _transition(tmp_path, detail_ref, "source_alarm_metric_series"),
        _fixture(FIXTURES_0715, "alarm_metric_chart.json"),
    )

    assert _first_preview_ref(tmp_path, metric["run_id"], "alarm_metric_series").endswith(
        "/series-point-0001"
    )


def test_trace_to_call_tree_node_to_stack_consumes_each_projected_edge(tmp_path):
    trace_ref = _write_item_run(
        tmp_path,
        {
            "item_ref": "item-0001",
            "kind": "trace",
            "wire_identity": {
                "bizSystemId": "1061",
                "applicationId": "1626",
                "actionGuid": "guid-1",
                "traceId": "trace-1",
                "queryTimestamp": 1785855162661,
            },
        },
    )
    call_tree_edge = _transition(tmp_path, trace_ref, "inspect_call_tree")
    run_id, item_ref = call_tree_edge["invocation"]["input"]["from"].split("/", 1)
    call_tree_transport = FakeTransport(
        [_fixture(FIXTURES_0715, "trace_call_tree.json")]
    )
    call_tree = run_investigate(
        store=RunStore(tmp_path),
        config=_config(tmp_path),
        source_run_id=run_id,
        source_item_ref=item_ref,
        action=call_tree_edge["invocation"]["action"],
        transport=call_tree_transport,
        clock=FakeClock(),
    )
    node_ref = _first_preview_ref(tmp_path, call_tree["run_id"], "call_tree")
    stack = _source_from_transition(
        tmp_path,
        _transition(tmp_path, node_ref, "source_trace_stack"),
        _fixture(FIXTURES_0715, "trace_stack.json"),
    )

    assert _first_preview_ref(tmp_path, stack["run_id"], "trace_stack").endswith(
        "/trace-stack-0001"
    )


def test_error_trace_to_locate_consumes_each_projected_edge(tmp_path):
    candidate_ref = _write_item_run(
        tmp_path,
        {
            "item_ref": "item-0001",
            "kind": "candidate",
            "wire_identity": {"bizSystemId": "1061", "applicationId": "1626"},
        },
    )
    errors = _source_from_transition(
        tmp_path,
        _transition(tmp_path, candidate_ref, "source_error_traces"),
        _fixture(FIXTURES_0805, "error_traces.json"),
        error_name="HTTP ERROR CODE: 500",
    )
    error_ref = _first_preview_ref(tmp_path, errors["run_id"], "error_traces")
    located = _source_from_transition(
        tmp_path,
        _transition(tmp_path, error_ref, "source_trace_locate"),
        _fixture(FIXTURES_0805, "trace_locate.json"),
    )
    located_ref = _first_preview_ref(tmp_path, located["run_id"], "trace_locate")
    transitions = {
        row["transition_id"]
        for row in _run_cli(tmp_path, "can", "--from", located_ref)["transitions"]
    }

    assert {"inspect_call_tree", "source_trace_logs", "source_trace_snapshot"} <= transitions
