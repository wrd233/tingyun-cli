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
    legacy = EvidenceRef.parse("2024-legacy-import/item-0001")
    assert legacy.run_id == "2024-legacy-import"
    for invalid in ("item-0001", "run-a/", "run-a/item/extra", "run-a/../secret", "/absolute/item"):
        with pytest.raises(EvidenceRefError):
            EvidenceRef.parse(invalid)


def test_nonstandard_legacy_run_id_supports_safe_local_navigation(tmp_path):
    store = RunStore(tmp_path)
    run = _finalize(store, items=[{
        "item_ref": "item-0001",
        "kind": "candidate",
        "name": "legacy candidate",
        "wire_identity": {
            "bizSystemId": "biz-1",
            "applicationId": "app-1",
            "actionId": "action-1",
            "requestType": "WEB",
        },
    }])
    legacy_run_id = "2024-legacy-import"
    legacy_path = tmp_path / "runs" / legacy_run_id
    (tmp_path / "runs" / run.run_id).rename(legacy_path)
    manifest_path = legacy_path / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["run_id"] = legacy_run_id
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    _, shown_run = _run_cli([
        "--data-root", str(tmp_path), "run", "show", legacy_run_id,
    ])
    _, shown_item = _run_cli([
        "--data-root", str(tmp_path), "item", "show",
        "--from", f"{legacy_run_id}/item-0001",
    ])
    _, can = _run_cli([
        "--data-root", str(tmp_path), "can",
        "--from", f"{legacy_run_id}/item-0001",
    ])

    assert shown_run["status"] == "SUCCESS"
    assert shown_item["ref"] == f"{legacy_run_id}/item-0001"
    assert can["status"] == "SUCCESS"
    assert can["actual_request_count"] == 0


def test_run_show_exposes_stable_created_at_from_control_plane_index(tmp_path):
    store = RunStore(tmp_path)
    run = _finalize(store, items=[])
    indexed = json.loads(store.index_path.read_text(encoding="utf-8").splitlines()[-1])

    _, shown = _run_cli([
        "--data-root", str(tmp_path), "run", "show", run.run_id,
    ])

    assert shown["run"]["created_at"] == indexed["timestamp"]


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


def test_run_recent_filters_only_the_control_plane_index(tmp_path):
    store = RunStore(tmp_path)
    first = _finalize(store, command="discover", run_type="DISCOVERY", overall="SUCCESS", items=[])
    second = _finalize(store, command="collect", run_type="COLLECT", overall="PARTIAL", items=[])
    third = _finalize(store, command="source", run_type="SOURCE", overall="BLOCKED", items=[])
    lines = [json.loads(line) for line in store.index_path.read_text().splitlines()]
    for row, timestamp in zip(
        lines,
        ["2026-08-01T00:00:00Z", "2026-08-05T00:00:00Z", "2026-08-10T00:00:00Z"],
    ):
        row["timestamp"] = timestamp
    store.index_path.write_text("".join(json.dumps(row) + "\n" for row in lines))

    _, output = _run_cli(
        [
            "--data-root",
            str(tmp_path),
            "run",
            "recent",
            "--run-type",
            "COLLECT",
            "--status",
            "PARTIAL",
            "--since",
            "2026-08-04T00:00:00Z",
            "--limit",
            "1",
        ]
    )

    assert [row["run_id"] for row in output["runs"]] == [second.run_id]
    assert first.run_id not in json.dumps(output)
    assert third.run_id not in json.dumps(output)


@pytest.mark.parametrize(
    ("args", "reason_code"),
    [
        (["run", "recent", "--since", "2026-08-10T00:00:00"], "INVALID_SINCE"),
        (["run", "recent", "--limit", "0"], "INVALID_LIMIT"),
        (["run", "show", "run-missing", "--item-preview", "21"], "INVALID_ITEM_PREVIEW"),
    ],
)
def test_bounded_navigation_options_fail_locally_without_side_effects(
    tmp_path, args, reason_code
):
    _, output = _run_cli(["--data-root", str(tmp_path), *args])

    assert output["status"] == "LOCAL_ERROR"
    assert output["schema_version"] == 2
    assert output["reason_code"] == reason_code
    assert output["actual_request_count"] == 0
    assert not (tmp_path / ".inflight").exists()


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
    assert output["schema_version"] == 2
    assert output["kind"] == kind
    assert output["evidence_ref"] == "evidence/items.json"
    assert "token" not in output["identity"]
    assert output["lineage"]["declaring_run_id"] == run.run_id
    assert "must-not-print" not in json.dumps(output)

    _, can = _run_cli(["--data-root", str(tmp_path), "can", "--from", f"{run.run_id}/item-0001"])
    assert can["schema_version"] == 2
    assert "transitions" not in output and "blocked_transitions" not in output
    assert [t["transition_id"] for t in can["transitions"]] == output["available_transition_ids"]
    assert len(can["blocked_transitions"]) == output["blocked_transition_count"]
    assert "must-not-print" not in json.dumps(can)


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


@pytest.mark.parametrize("escape_mode", ["traversal", "symlink"])
def test_item_catalog_rejects_declared_artifact_path_escape(tmp_path, escape_mode):
    store = RunStore(tmp_path)
    run = _finalize(store, items=[{"item_ref": "item-0001", "kind": "candidate"}])
    run_path = tmp_path / "runs" / run.run_id
    manifest_path = run_path / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if escape_mode == "traversal":
        manifest["artifacts"][0]["path"] = "evidence/../secret.json"
    else:
        outside = tmp_path / "outside.json"
        outside.write_text('{"data":{"items":[]}}', encoding="utf-8")
        escaped = run_path / "evidence" / "escaped.json"
        escaped.symlink_to(outside)
        manifest["artifacts"][0]["path"] = "evidence/escaped.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    _, output = _run_cli(["--data-root", str(tmp_path), "run", "show", run.run_id])

    assert output["status"] == "LOCAL_ERROR"
    assert output["reason_code"] == "UNSAFE_ARTIFACT_REF"


def test_item_catalog_rejects_manifest_run_identity_mismatch(tmp_path):
    store = RunStore(tmp_path)
    run = _finalize(store, items=[{"item_ref": "item-0001", "kind": "candidate"}])
    manifest_path = tmp_path / "runs" / run.run_id / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["run_id"] = "run-different"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    _, output = _run_cli(["--data-root", str(tmp_path), "run", "show", run.run_id])

    assert output["status"] == "LOCAL_ERROR"
    assert output["reason_code"] == "RUN_ID_MISMATCH"


@pytest.mark.parametrize("escape_mode", ["absolute", "traversal", "symlink"])
def test_run_show_rejects_coverage_ref_path_escape(tmp_path, escape_mode):
    store = RunStore(tmp_path)
    run = _finalize(store, items=[])
    run_path = tmp_path / "runs" / run.run_id
    manifest_path = run_path / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if escape_mode == "absolute":
        manifest["coverage_ref"] = "/etc/passwd"
    elif escape_mode == "traversal":
        manifest["coverage_ref"] = "../../outside.json"
    else:
        outside = tmp_path / "outside-coverage.json"
        outside.write_text("{}", encoding="utf-8")
        link = run_path / "coverage-link.json"
        link.symlink_to(outside)
        manifest["coverage_ref"] = "coverage-link.json"
    store.write_json(manifest_path, manifest)

    _, output = _run_cli(["--data-root", str(tmp_path), "run", "show", run.run_id])

    assert output["status"] == "LOCAL_ERROR"
    assert output["reason_code"] == "UNSAFE_COVERAGE_REF"


def test_run_show_sanitizes_every_manifest_and_artifact_projection(tmp_path):
    store = RunStore(tmp_path)
    run = _finalize(
        store,
        items=[
            {
                "item_ref": "item-0001",
                "kind": "business_system_candidate",
                "display_name": "Bearer item-secret",
                "wire_identity": {"bizSystemId": "biz-1"},
            }
        ],
    )
    run_path = tmp_path / "runs" / run.run_id
    manifest_path = run_path / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["coverage_ref"] = "Bearer coverage-secret"
    manifest["artifacts"][0]["kind"] = "Bearer artifact-secret"
    manifest["artifacts"][0]["status"] = "X-API-Key: manifest-secret"
    store.write_json(manifest_path, manifest)
    artifact_path = run_path / "evidence" / "items.json"
    artifact = json.loads(artifact_path.read_text(encoding="utf-8"))
    artifact["status"] = "sessionToken=artifact-status-secret"
    store.write_json(artifact_path, artifact)

    _, output = _run_cli(["--data-root", str(tmp_path), "run", "show", run.run_id])
    serialized = json.dumps(output)

    for secret in (
        "item-secret",
        "coverage-secret",
        "artifact-secret",
        "manifest-secret",
        "artifact-status-secret",
    ):
        assert secret not in serialized


def test_run_show_bounds_candidate_output_and_exposes_partial_status(tmp_path):
    store = RunStore(tmp_path)
    items = [{"item_ref": f"item-{index:04d}", "kind": "candidate", "name": "x" * 1000} for index in range(200)]
    run = _finalize(store, overall="PARTIAL", artifact_status="FAILED", items=items)
    _, output = _run_cli(["--data-root", str(tmp_path), "run", "show", run.run_id])
    assert output["run"]["overall"] == "PARTIAL"
    assert output["artifacts"][0]["status"] == "FAILED"
    assert output["artifacts"][0]["item_count"] == 200
    assert "x" * 100 not in json.dumps(output)


def test_run_show_skips_malformed_historical_item_ref_with_warning(tmp_path):
    store = RunStore(tmp_path)
    run = _finalize(
        store,
        items=[
            {"item_ref": "bad/ref", "kind": "candidate"},
            {"item_ref": "item-0002", "kind": "application_info"},
        ],
    )

    _, output = _run_cli(["--data-root", str(tmp_path), "run", "show", run.run_id])

    assert output["status"] == "SUCCESS"
    assert output["artifacts"][0]["item_count"] == 2
    assert [row["ref"] for row in output["artifacts"][0]["preview"]] == [
        f"{run.run_id}/item-0002"
    ]
    assert {warning["reason_code"] for warning in output["warnings"]} == {
        "MALFORMED_ITEM_REF"
    }


@pytest.mark.parametrize("overall", ["SUCCESS", "BLOCKED", "INTERRUPTED"])
def test_run_show_preserves_run_status_semantics(tmp_path, overall):
    store = RunStore(tmp_path)
    run = _finalize(store, overall=overall, artifact_status="EMPTY" if overall == "SUCCESS" else overall, items=[])
    _, output = _run_cli(["--data-root", str(tmp_path), "run", "show", run.run_id])
    assert output["run"]["overall"] == overall


def test_can_prioritizes_current_registry_over_unverifiable_historical_declaration(tmp_path):
    store = RunStore(tmp_path)
    run = _finalize(store, items=[{
        "item_ref": "item-0001",
        "kind": "candidate",
        "available_actions": ["investigate_trace"],
    }])
    _, output = _run_cli(["--data-root", str(tmp_path), "can", "--from", f"{run.run_id}/item-0001"])
    assert output["schema_version"] == 2
    assert output["transitions"] == []
    investigate = next(
        row for row in output["blocked_transitions"] if row["transition_id"] == "investigate_trace"
    )
    assert investigate["reason_code"] == "ACTION_IDENTITY_INCOMPLETE"


def test_status_is_local_secret_safe_and_does_not_freeze_stale_inflight(tmp_path, monkeypatch):
    store = RunStore(tmp_path)
    _finalize(store, items=[])
    stale = store.begin_run(command="collect", run_type="COLLECT", pid=99999999)
    monkeypatch.setenv("TINGYUN_AUTHORIZATION", "Bearer never-print-this")
    _, output = _run_cli(["--data-root", str(tmp_path), "status"])
    assert output["auth"] == "CONFIGURED"
    assert output["runs"]["count"] == 1
    assert output["inflight"]["stale_run_ids"] == [stale.run_id]
    assert "research_index" not in output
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


def test_sorted_preview_preserves_refs_and_evidence(tmp_path):
    items = [{"item_ref": f"node-{i}", "kind": "trace_tree_node",
              "timing": {"duration": {"value": i}, "exclusive_duration": {"value": 419-i}},
              "metrics": {"response_avg": {"value": i}, "error_rate": {"value": 419-i}},
              "points": [{"x": i, "y": 0, "tooltip": "duplicate"}]} for i in range(420)]
    run = _finalize(RunStore(tmp_path), items=[{"item_ref": "missing"}, *items])
    path = tmp_path / "runs" / run.run_id / "evidence/items.json"
    before = path.read_bytes()
    for sort, expected in [("total_time_desc", 418), ("excl_time_desc", 1),
                           ("response_desc", 418), ("error_rate_desc", 1)]:
        _, result = _run_cli(["--data-root", str(tmp_path), "run", "show", run.run_id,
                              "--sort", sort, "--offset", "1", "--item-preview", "20"])
        preview = result["artifacts"][0]["preview"]
        assert len(preview) == 20 and preview[0]["sort_value"] == 418
        assert preview[0]["ref"] == f"{run.run_id}/node-{expected}"
    _, shown = _run_cli(["--data-root", str(tmp_path), "item", "show", "--from", preview[0]["ref"]])
    assert shown["facts"]["points"] == [{"x": 1, "y": 0}]
    assert before == path.read_bytes()


def test_recent_groups_unindexed_warnings(tmp_path):
    for i in range(15):
        (tmp_path / "runs" / f"run-{i}").mkdir(parents=True)
    _, result = _run_cli(["--data-root", str(tmp_path), "run", "recent"])
    warning, = result["warnings"]
    assert warning["count"] == 15 and len(warning["examples"]) == 5
