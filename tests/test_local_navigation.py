import json
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO

import pytest

from tingyun_cli.cli import main
from tingyun_cli.refs import EvidenceRef, EvidenceRefError
from tingyun_cli.storage import RunStore


def _run_cli(args):
    stdout = StringIO()
    with redirect_stdout(stdout):
        code = main(args)
    return code, json.loads(stdout.getvalue())


def _finalize(store, *, command="collect", run_type="COLLECT", overall="SUCCESS", items=None, artifact_status=None):
    run = store.begin_run(command=command, run_type=run_type)
    artifact_status = artifact_status or overall
    if items is not None:
        store.write_json(run.path / "evidence" / "items.json", {
            "schema_version": 1,
            "kind": "items",
            "status": artifact_status,
            "time_context": {"kind": "relative", "value": "last_30m"},
            "data": {"items": items},
        })
    artifacts = [] if items is None else [{"kind": "items", "path": "evidence/items.json", "status": artifact_status}]
    store.write_json(run.path / "preflight.json", {"schema_version": 1, "command": command})
    store.finalize_run(
        run,
        manifest={
            "schema_version": 1,
            "run_id": run.run_id,
            "run_type": run_type,
            "command": command,
            "overall": overall,
            "artifacts": artifacts,
            "coverage_ref": "coverage.json",
            "live_request_count": 0,
        },
        coverage={"schema_version": 1, "overall": overall, "artifacts": {}},
    )
    return run


def test_evidence_ref_is_strict_and_canonical():
    ref = EvidenceRef.parse("run-20260810-123/item-0001")
    assert ref.run_id == "run-20260810-123"
    assert ref.item_ref == "item-0001"
    assert str(ref) == "run-20260810-123/item-0001"
    for invalid in ("item-0001", "run-a/", "run-a/item/extra", "other/item", "run-a/../secret"):
        with pytest.raises(EvidenceRefError):
            EvidenceRef.parse(invalid)


def test_from_normalizes_to_legacy_identity_and_cannot_be_mixed(tmp_path):
    store = RunStore(tmp_path)
    run = _finalize(store, items=[{
        "item_ref": "item-0001",
        "kind": "business_system_candidate",
        "wire_identity": {"bizSystemId": "biz-1"},
    }])
    code, output = _run_cli([
        "--data-root", str(tmp_path), "collect",
        "--from", f"{run.run_id}/item-0001",
        "--time-context", "last_30m", "--plan-only",
    ])
    assert code == 0
    assert output["status"] == "READY"
    assert output["source"] == {"run_id": run.run_id, "item_ref": "item-0001", "kind": "business_system_candidate"}

    with pytest.raises(SystemExit) as exc, redirect_stderr(StringIO()):
        main([
            "--data-root", str(tmp_path), "collect",
            "--from", f"{run.run_id}/item-0001",
            "--source-run-id", run.run_id,
            "--source-item-ref", "item-0001",
            "--time-context", "last_30m", "--plan-only",
        ])
    assert exc.value.code == 2


def test_from_reaches_live_preflight_for_investigate_and_source_without_http(tmp_path, monkeypatch):
    monkeypatch.delenv("TINGYUN_AUTHORIZATION", raising=False)
    store = RunStore(tmp_path)
    run = _finalize(store, items=[{
        "item_ref": "item-0001",
        "kind": "candidate",
        "semantic_kind": "WEB_TRANSACTION",
        "available_actions": ["investigate_trace"],
        "wire_identity": {
            "bizSystemId": "biz-1", "applicationId": "app-1",
            "actionId": "action-1", "requestType": "WEB",
        },
    }])
    typed = f"{run.run_id}/item-0001"

    _, investigate = _run_cli([
        "--data-root", str(tmp_path), "investigate",
        "--from", typed, "--action", "investigate_trace",
    ])
    _, source = _run_cli([
        "--data-root", str(tmp_path), "source", "recent-requests",
        "--from", typed, "--time-context", "last_30m",
    ])
    assert investigate["reason_code"] == "AUTH_NOT_CONFIGURED"
    assert source["reason_code"] == "AUTH_NOT_CONFIGURED"
    assert investigate["status"] == source["status"] == "BLOCKED"


def test_run_recent_tolerates_bad_index_and_missing_directory(tmp_path):
    store = RunStore(tmp_path)
    first = _finalize(store, command="discover", run_type="DISCOVERY", items=[])
    second = _finalize(store, overall="PARTIAL", artifact_status="FAILED", items=[])
    with store.index_path.open("a", encoding="utf-8") as handle:
        handle.write("not-json\n")
        handle.write(json.dumps({"run_id": "../../unsafe", "status": "SUCCESS"}) + "\n")
        handle.write(json.dumps({"run_id": "run-missing", "status": "INTERRUPTED", "command": "collect"}) + "\n")

    _, output = _run_cli(["--data-root", str(tmp_path), "run", "recent", "--limit", "2"])
    assert [row["run_id"] for row in output["runs"]] == ["run-missing", second.run_id]
    assert output["runs"][0]["available"] is False
    assert output["runs"][1]["overall"] == "PARTIAL"
    assert first.run_id not in [row["run_id"] for row in output["runs"]]
    assert {warning["reason_code"] for warning in output["warnings"]} == {"MALFORMED_INDEX_ENTRY", "UNSAFE_INDEX_RUN_REF", "MISSING_RUN_DIRECTORY"}


def test_run_recent_empty_root_is_read_only(tmp_path):
    root = tmp_path / "absent"
    _, output = _run_cli(["--data-root", str(root), "run", "recent"])
    assert output["runs"] == []
    assert not root.exists()


def test_run_recent_reports_unindexed_old_run_without_scanning_raw(tmp_path):
    run_path = tmp_path / "runs" / "run-old"
    run_path.mkdir(parents=True)
    (run_path / "manifest.json").write_text("{}", encoding="utf-8")
    _, output = _run_cli(["--data-root", str(tmp_path), "run", "recent"])
    assert output["runs"] == []
    assert output["warnings"] == [{"reason_code": "UNINDEXED_RUN_DIRECTORY", "run_id": "run-old"}]


@pytest.mark.parametrize("kind", ["business_system_candidate", "candidate", "trace", "trace_tree_node", "instance", "alarm_event", "source_item"])
def test_item_show_supports_declared_evidence_item_kinds(tmp_path, kind):
    store = RunStore(tmp_path)
    item = {
        "item_ref": "item-0001",
        "item_type": kind,
        "name": f"display-{kind}",
        "source_run_id": "run-parent",
        "source_refs": ["raw/response-0001.json"],
        "identity": {"business_system_id": "biz-1", "token": "must-not-print"},
        "wire_identity": {"bizSystemId": "biz-1"},
        "available_actions": ["investigate_trace"],
        "action_contracts": [{"action": "investigate_trace", "surface": "CORE_LIVE", "logical_request_budget": 1, "input": {"token": "must-not-print"}}],
        "action_blockers": [{"action": "source_trace_stack", "reason_code": "NODE_REQUIRED"}],
        "links": {"trace_detail": "https://example.invalid/trace"},
    }
    run = _finalize(store, items=[item])

    _, output = _run_cli(["--data-root", str(tmp_path), "item", "show", "--from", f"{run.run_id}/item-0001"])
    assert output["status"] == "SUCCESS"
    assert output["item"]["kind"] == kind
    assert output["item"]["evidence_ref"] == "evidence/items.json"
    assert "token" not in output["item"]["identity"]
    assert output["item"]["source_lineage"]["declaring_run_id"] == run.run_id
    assert "must-not-print" not in json.dumps(output)

    _, can = _run_cli(["--data-root", str(tmp_path), "can", "--from", f"{run.run_id}/item-0001"])
    assert can["can"] == [{
        "action": "investigate_trace",
        "surface": "CORE_LIVE",
        "logical_request_budget": 1,
        "input": {"from": f"{run.run_id}/item-0001"},
    }]
    assert can["blocked"][0]["input"] == {"from": f"{run.run_id}/item-0001"}


def test_item_show_reports_missing_and_ambiguous_refs(tmp_path):
    store = RunStore(tmp_path)
    run = _finalize(store, items=[{"item_ref": "item-0001", "kind": "candidate"}])
    _, missing = _run_cli(["--data-root", str(tmp_path), "item", "show", "--from", f"{run.run_id}/item-9999"])
    assert missing["status"] == "LOCAL_ERROR"
    assert missing["reason_code"] == "ITEM_NOT_FOUND"

    run_path = tmp_path / "runs" / run.run_id
    (run_path / "evidence" / "duplicate.json").write_text((run_path / "evidence" / "items.json").read_text(), encoding="utf-8")
    manifest = json.loads((run_path / "manifest.json").read_text())
    manifest["artifacts"].append({"kind": "duplicate", "path": "evidence/duplicate.json", "status": "SUCCESS"})
    (run_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    _, ambiguous = _run_cli(["--data-root", str(tmp_path), "item", "show", "--from", f"{run.run_id}/item-0001"])
    assert ambiguous["reason_code"] == "AMBIGUOUS_ITEM_REF"


def test_run_show_bounds_candidate_output_and_exposes_partial_status(tmp_path):
    store = RunStore(tmp_path)
    items = [{"item_ref": f"item-{index:04d}", "kind": "candidate", "name": "x" * 1000} for index in range(200)]
    run = _finalize(store, overall="PARTIAL", artifact_status="FAILED", items=items)
    _, output = _run_cli(["--data-root", str(tmp_path), "run", "show", run.run_id])
    assert output["run"]["overall"] == "PARTIAL"
    assert output["artifacts"][0]["status"] == "FAILED"
    assert output["artifacts"][0]["item_count"] == 200
    assert "x" * 100 not in json.dumps(output)


@pytest.mark.parametrize("overall", ["SUCCESS", "BLOCKED", "INTERRUPTED"])
def test_run_show_preserves_run_status_semantics(tmp_path, overall):
    store = RunStore(tmp_path)
    run = _finalize(store, overall=overall, artifact_status="EMPTY" if overall == "SUCCESS" else overall, items=[])
    _, output = _run_cli(["--data-root", str(tmp_path), "run", "show", run.run_id])
    assert output["run"]["overall"] == overall


def test_can_projects_old_evidence_without_inventing_contract(tmp_path):
    store = RunStore(tmp_path)
    run = _finalize(store, items=[{
        "item_ref": "item-0001",
        "kind": "candidate",
        "available_actions": ["investigate_trace"],
    }])
    _, output = _run_cli(["--data-root", str(tmp_path), "can", "--from", f"{run.run_id}/item-0001"])
    assert output["can"][0]["action"] == "investigate_trace"
    assert output["can"][0]["surface"] == "UNKNOWN"
    assert output["can"][0]["contract_status"] == "LEGACY_UNDECLARED"


def test_status_is_local_secret_safe_and_does_not_freeze_stale_inflight(tmp_path, monkeypatch):
    store = RunStore(tmp_path)
    _finalize(store, items=[])
    stale = store.begin_run(command="collect", run_type="COLLECT", pid=99999999)
    monkeypatch.setenv("TINGYUN_AUTHORIZATION", "Bearer never-print-this")
    _, output = _run_cli(["--data-root", str(tmp_path), "status"])
    assert output["auth"] == "CONFIGURED"
    assert output["runs"]["count"] == 1
    assert output["inflight"]["stale_run_ids"] == [stale.run_id]
    assert stale.path.exists()
    assert "never-print-this" not in json.dumps(output)


def test_finalized_runs_drop_inflight_only_meta_but_old_layout_remains_readable(tmp_path):
    store = RunStore(tmp_path)
    run = _finalize(store, items=[])
    run_path = tmp_path / "runs" / run.run_id
    assert not (run_path / "run-meta.json").exists()
    (run_path / "run-meta.json").write_text(json.dumps({"pid": 1}), encoding="utf-8")
    _, output = _run_cli(["--data-root", str(tmp_path), "run", "show", run.run_id])
    assert output["status"] == "SUCCESS"
