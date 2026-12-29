import json
from contextlib import redirect_stdout
from io import StringIO

from tingyun_cli.action_contracts import apply_action_contracts
from tingyun_cli.cli import main
from tingyun_cli.storage import RunStore


def _run_cli(args):
    stdout = StringIO()
    with redirect_stdout(stdout):
        assert main(args) == 0
    return json.loads(stdout.getvalue())


def _item_run(root, item):
    store = RunStore(root)
    run = store.begin_run(command="source", run_type="SOURCE")
    apply_action_contracts(item, source_run_id=run.run_id)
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
            "run_type": "SOURCE",
            "command": "source",
            "overall": "SUCCESS",
            "artifacts": [{"kind": "items", "path": "evidence/items.json", "status": "SUCCESS"}],
            "coverage_ref": "coverage.json",
            "live_request_count": 1,
        },
        coverage={"schema_version": 1, "overall": "SUCCESS", "artifacts": {}},
    )
    return run.run_id


def _can(root, run_id, item_ref):
    typed = f"{run_id}/{item_ref}"
    shown = _run_cli(["--data-root", str(root), "item", "show", "--from", typed])
    projected = _run_cli(["--data-root", str(root), "can", "--from", typed])
    assert shown["actual_request_count"] == projected["actual_request_count"] == 0
    assert shown["available_transition_ids"] == [row["transition_id"] for row in projected["transitions"]]
    return {row["transition_id"] for row in projected["transitions"]}


def test_business_system_understanding_chain_navigates_candidate_without_file_archaeology(tmp_path):
    run_id = _item_run(tmp_path, {
        "item_ref": "item-0001",
        "kind": "candidate",
        "semantic_kind": "WEB_TRANSACTION",
        "wire_identity": {"bizSystemId": "biz-1", "applicationId": "app-1", "actionId": "action-1", "requestType": "WEB"},
    })
    actions = _can(tmp_path, run_id, "item-0001")
    assert {"investigate_trace", "source_application_info", "source_health_windows"} <= actions


def test_alarm_to_cause_chain_navigates_alarm_contract_without_trace_guessing(tmp_path):
    run_id = _item_run(tmp_path, {
        "item_ref": "alarm-event-0001",
        "kind": "alarm_event",
        "wire_identity": {"alarmEventId": "alarm-1", "bizSystemId": "biz-1", "applicationId": "app-1"},
    })
    actions = _can(tmp_path, run_id, "alarm-event-0001")
    assert actions == {"source_alarm_detail"}
    assert "investigate_trace" not in actions


def test_trace_deep_dive_chain_exposes_only_exact_node_continuations(tmp_path):
    run_id = _item_run(tmp_path, {
        "item_ref": "trace-node-0001",
        "kind": "trace_tree_node",
        "wire_identity": {"bizSystemId": "biz-1", "treeId": "tree-1", "traceId": "trace-1", "queryTimestamp": 1234},
    })
    actions = _can(tmp_path, run_id, "trace-node-0001")
    assert actions == {"source_trace_exceptions", "source_trace_stack", "source_trace_sql"}


def test_instance_runtime_chain_keeps_instance_identity_for_all_charts(tmp_path):
    run_id = _item_run(tmp_path, {
        "item_ref": "instance-0001",
        "kind": "instance",
        "wire_identity": {"bizSystemId": "biz-1", "applicationId": "app-1", "instanceId": "instance-1"},
    })
    actions = _can(tmp_path, run_id, "instance-0001")
    assert actions == {"source_agent_version", "source_instance_cpu_chart", "source_jvm_chart",
        "source_instance_meta", "source_jvm_thread_pools",
        "source_trace_search",
        "source_interface_list",
        # --- v1.5 Track B ---
        "source_collection_settings",
    }
