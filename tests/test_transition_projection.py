import json
from contextlib import redirect_stdout
from io import StringIO

import pytest

from tingyun_cli.cli import main
from tingyun_cli.action_contracts import action_contracts_for_item
from tingyun_cli.commands import export_sanitized_run
from tingyun_cli.projection import navigation_for_item
from tingyun_cli.storage import RunStore


def _run_cli(args):
    stdout = StringIO()
    with redirect_stdout(stdout):
        assert main(args) == 0
    return json.loads(stdout.getvalue())


def _historical_item_run(root, item):
    return _historical_items_run(root, [item])


def _historical_items_run(root, items):
    store = RunStore(root)
    run = store.begin_run(command="discover", run_type="DISCOVERY")
    store.write_json(
        run.path / "evidence" / "items.json",
        {
            "schema_version": 1,
            "kind": "items",
            "status": "SUCCESS",
            "data": {"items": items},
        },
    )
    store.finalize_run(
        run,
        manifest={
            "schema_version": 1,
            "run_id": run.run_id,
            "run_type": "DISCOVERY",
            "command": "discover",
            "overall": "SUCCESS",
            "artifacts": [
                {"kind": "items", "path": "evidence/items.json", "status": "SUCCESS"}
            ],
            "coverage_ref": "coverage.json",
            "live_request_count": 1,
        },
        coverage={"schema_version": 1, "overall": "SUCCESS", "artifacts": {}},
    )
    return run.run_id


def test_verified_navigation_filters_each_nested_link():
    item = {
        "navigation": {
            "status": "SUCCESS",
            "verification": "DERIVED_FROM_VERIFIED_ROUTE",
            "links": [
                {
                    "url": "/verified",
                    "verification": "DERIVED_FROM_VERIFIED_ROUTE",
                },
                {"url": "/unverified", "verification": "UNVERIFIED"},
            ],
        }
    }

    assert navigation_for_item(item) == {
        "status": "AVAILABLE",
        "verification": "DERIVED_FROM_VERIFIED_ROUTE",
        "links": [
            {
                "url": "/verified",
                "verification": "DERIVED_FROM_VERIFIED_ROUTE",
            }
        ],
    }


def test_can_projects_current_collect_transition_for_historical_discovery_item(tmp_path):
    run_id = _historical_item_run(
        tmp_path,
        {
            "item_ref": "item-0001",
            "kind": "business_system_candidate",
            "display_name": "集团法务",
            "wire_identity": {"bizSystemId": "biz-1"},
        },
    )
    ref = f"{run_id}/item-0001"

    output = _run_cli(["--data-root", str(tmp_path), "can", "--from", ref])

    assert output["schema_version"] == 2
    assert output["transition_policy"] == "HAS_TRANSITIONS"
    transitions = {row["transition_id"]: row for row in output["transitions"]}
    assert set(transitions) == {
        "collect",
        "source_performance_error_series",
        "source_performance_throughput_series",
        "source_recent_requests",
        "source_apdex_series",
        "source_error_smart_actions",
        "source_error_smart_exceptions",
        "source_health_level_statistics",
        "source_db_list",
        "source_nosql_deep",
        "source_biz_overview",
        "source_interface_list",
        "source_trace_search",
        "source_error_impact_detail",
        "source_error_messages",
        "source_error_trend",
        # --- v1.5 Track B ---
        "source_collection_settings",
        "source_data_items", "source_error_config",
        "source_event_center", "source_system_catalog",
    }
    assert transitions["collect"] == {
        "transition_id": "collect",
        "consumes_kind": "business_system_candidate",
        "surface": "CORE_LIVE",
        "status": "AVAILABLE",
        "invocation": {"command": "collect", "input": {"from": ref}},
        "required_parameters": ["time_context"],
        "logical_request_budget": 3,
    }
    assert {r["transition_id"] for r in output["blocked_transitions"]} == {"source_topo_line", "source_edge_traces"}
    serialized = json.dumps(output)
    assert "source_run_id" not in serialized
    assert "source_item_ref" not in serialized
    assert output["actual_request_count"] == 0


def test_can_projects_current_candidate_transitions_without_historical_action_fields(tmp_path):
    run_id = _historical_item_run(
        tmp_path,
        {
            "item_ref": "item-0007",
            "kind": "candidate",
            "name": "SpringController/serverapi/example",
            "semantic_kind": "WEB_TRANSACTION",
            "wire_identity": {
                "bizSystemId": "biz-1",
                "applicationId": "app-1",
                "actionId": "action-1",
                "requestType": "WEB",
            },
        },
    )
    ref = f"{run_id}/item-0007"

    output = _run_cli(["--data-root", str(tmp_path), "can", "--from", ref])

    transitions = {row["transition_id"]: row for row in output["transitions"]}
    assert set(transitions) == {
        "investigate_trace",
        "source_performance_error_series",
        "source_performance_throughput_series",
        "source_recent_requests",
        "source_application_instances",
        "source_external_calls",
        "source_application_info",
        "source_health_windows",
        "source_request_info",
        "source_action_chart",
        "source_apdex_series",
        "source_error_smart_actions",
        "source_error_smart_exceptions",
        "source_instance_agent_check",
        "source_health_level_statistics",
        "source_error_traces",
        "source_trace_search",
        "source_action_decompose",
        "source_action_response_quantile",
        "source_interface_list",
        "source_app_components",
        "source_app_callers",
        "source_app_callees",
        "source_app_problems",
        "source_app_problem_detail",
        "source_app_events",
        "source_app_settings",
        "source_instance_metrics", "source_app_backtrace", "source_app_service_flow",
        "source_request_deep", "source_background_list",
        # --- v1.5 Track B ---
        "source_collection_settings",
        "source_data_items", "source_error_config",
    }
    assert transitions["investigate_trace"]["invocation"] == {
        "command": "investigate",
        "action": "investigate_trace",
        "input": {"from": ref},
    }
    assert transitions["source_action_chart"]["required_parameters"] == [
        "time_context",
        "chart",
    ]
    assert transitions["source_error_traces"]["required_parameters"] == [
        "time_context",
        "error_name",
    ]
    assert {r["transition_id"] for r in output["blocked_transitions"]} == {"source_topo_line", "source_edge_traces"}


@pytest.mark.parametrize("ranking", ["error", "throughput"])
def test_candidate_transition_projection_preserves_non_inherited_trace_ranking(
    tmp_path, ranking
):
    run_id = _historical_item_run(
        tmp_path,
        {
            "item_ref": "request-candidate-0001",
            "kind": "candidate",
            "name": "SpringController/serverapi/example",
            "semantic_kind": "WEB_TRANSACTION",
            "source": {"capability": "list_recent_requests", "ranking": ranking},
            "wire_identity": {
                "bizSystemId": "biz-1",
                "applicationId": "app-1",
                "actionId": "action-1",
                "requestType": "WEB",
            },
        },
    )
    output = _run_cli(
        [
            "--data-root",
            str(tmp_path),
            "can",
            "--from",
            f"{run_id}/request-candidate-0001",
        ]
    )

    assert "investigate_trace" not in {
        row["transition_id"] for row in output["transitions"]
    }
    blocker = next(
        row
        for row in output["blocked_transitions"]
        if row["transition_id"] == "investigate_trace"
    )
    assert blocker["reason_code"] == "RANKING_LINEAGE_NOT_INHERITED"
    assert "source_error_traces" in {
        row["transition_id"] for row in output["transitions"]
    }


def test_legacy_action_contract_adapter_is_registry_derived_and_emits_from_only():
    item = {
        "item_ref": "item-0001",
        "kind": "instance",
        "wire_identity": {
            "bizSystemId": "biz-1",
            "applicationId": "app-1",
            "instanceId": "instance-1",
        },
    }

    output = action_contracts_for_item(item, source_run_id="run-source")

    assert output["available_actions"] == [
        "source_agent_version",
        "source_instance_cpu_chart",
        "source_jvm_chart",
        "source_trace_search",
        "source_interface_list",
        "source_instance_meta", "source_jvm_thread_pools",
        # --- v1.5 Track B ---
        "source_collection_settings",
    ]
    assert output["action_contracts"][0]["input"] == {
        "from": "run-source/item-0001"
    }
    serialized = json.dumps(output)
    assert "source_run_id" not in serialized
    assert "source_item_ref" not in serialized


def test_historical_candidate_can_execute_current_investigate_transition_without_persisted_actions(
    tmp_path, monkeypatch
):
    monkeypatch.delenv("TINGYUN_AUTHORIZATION", raising=False)
    run_id = _historical_item_run(
        tmp_path,
        {
            "item_ref": "item-0001",
            "kind": "candidate",
            "name": "SpringController/serverapi/example",
            "semantic_kind": "WEB_TRANSACTION",
            "wire_identity": {
                "bizSystemId": "biz-1",
                "applicationId": "app-1",
                "actionId": "action-1",
                "requestType": "WEB",
            },
        },
    )

    output = _run_cli(
        [
            "--data-root",
            str(tmp_path),
            "investigate",
            "--from",
            f"{run_id}/item-0001",
            "--action",
            "investigate_trace",
        ]
    )

    assert output["status"] == "BLOCKED"
    assert output["reason_code"] == "AUTH_NOT_CONFIGURED"
    manifest = json.loads(
        (tmp_path / "runs" / output["run_id"] / "manifest.json").read_text()
    )
    assert manifest["live_request_count"] == 0


@pytest.mark.parametrize("source_command", ["trace-snapshot-info", "trace-logs"])
def test_trace_locate_source_transitions_match_live_preflight(
    tmp_path, monkeypatch, source_command
):
    monkeypatch.delenv("TINGYUN_AUTHORIZATION", raising=False)
    run_id = _historical_item_run(
        tmp_path,
        {
            "item_ref": "trace-locate-0001",
            "kind": "trace_locate",
            "wire_identity": {
                "bizSystemId": "biz-1",
                "applicationId": "app-1",
                "actionGuid": "guid-1",
                "traceId": "trace-1",
            },
        },
    )

    output = _run_cli(
        [
            "--data-root",
            str(tmp_path),
            "source",
            source_command,
            "--from",
            f"{run_id}/trace-locate-0001",
            "--time-context",
            "last_60m",
        ]
    )

    assert output["status"] == "BLOCKED"
    assert output["reason_code"] == "AUTH_NOT_CONFIGURED"


def test_identity_bound_source_execution_rejects_an_unregistered_kind_edge(
    tmp_path, monkeypatch
):
    monkeypatch.delenv("TINGYUN_AUTHORIZATION", raising=False)
    run_id = _historical_item_run(
        tmp_path,
        {
            "item_ref": "item-0001",
            "kind": "trace",
            "wire_identity": {
                "bizSystemId": "biz-1",
                "applicationId": "app-1",
                "actionGuid": "guid-1",
                "traceId": "trace-1",
            },
        },
    )
    ref = f"{run_id}/item-0001"
    projected = _run_cli(["--data-root", str(tmp_path), "can", "--from", ref])
    assert "source_application_info" not in {
        row["transition_id"] for row in projected["transitions"]
    }

    executed = _run_cli(
        [
            "--data-root",
            str(tmp_path),
            "source",
            "application-info",
            "--from",
            ref,
            "--time-context",
            "last_60m",
        ]
    )

    assert executed["status"] == "BLOCKED"
    assert executed["reason_code"] == "SOURCE_TRANSITION_NOT_AVAILABLE"
    manifest = json.loads(
        (tmp_path / "runs" / executed["run_id"] / "manifest.json").read_text(
            encoding="utf-8"
        )
    )
    assert manifest["live_request_count"] == 0


def test_run_show_uses_bounded_item_catalog_preview_with_current_transition_ids(tmp_path):
    run_id = _historical_items_run(
        tmp_path,
        [
            {
                "item_ref": f"item-{index:04d}",
                "kind": "business_system_candidate",
                "display_name": f"业务系统-{index}",
                "wire_identity": {"bizSystemId": f"biz-{index}"},
                "large_fact": "x" * 2000,
            }
            for index in range(1, 6)
        ],
    )

    output = _run_cli(
        [
            "--data-root",
            str(tmp_path),
            "run",
            "show",
            run_id,
            "--item-preview",
            "2",
        ]
    )

    assert output["schema_version"] == 2
    artifact = output["artifacts"][0]
    assert artifact["item_count"] == 5
    assert artifact["preview"] == [
        {
            "ref": f"{run_id}/item-0001",
            "kind": "business_system_candidate",
            "display": {"name": "业务系统-1"},
            "transition_policy": "HAS_TRANSITIONS",
            "transition_ids": [
                "collect",
                "source_performance_error_series",
                "source_performance_throughput_series",
                "source_recent_requests",
                "source_apdex_series",
                "source_error_smart_actions",
                "source_error_smart_exceptions",
                "source_health_level_statistics",
                "source_db_list",
                "source_biz_overview",
                "source_interface_list",
                "source_trace_search",
                "source_error_impact_detail",
                "source_error_messages",
                "source_error_trend",
                "source_nosql_deep",
                # --- v1.5 Track B ---
                "source_collection_settings",
                "source_data_items", "source_error_config",
                "source_event_center", "source_system_catalog",
            ],
        },
        {
            "ref": f"{run_id}/item-0002",
            "kind": "business_system_candidate",
            "display": {"name": "业务系统-2"},
            "transition_policy": "HAS_TRANSITIONS",
            "transition_ids": [
                "collect",
                "source_performance_error_series",
                "source_performance_throughput_series",
                "source_recent_requests",
                "source_apdex_series",
                "source_error_smart_actions",
                "source_error_smart_exceptions",
                "source_health_level_statistics",
                "source_db_list",
                "source_biz_overview",
                "source_interface_list",
                "source_trace_search",
                "source_error_impact_detail",
                "source_error_messages",
                "source_error_trend",
                "source_nosql_deep",
                # --- v1.5 Track B ---
                "source_collection_settings",
                "source_data_items", "source_error_config",
                "source_event_center", "source_system_catalog",
            ],
        },
    ]
    serialized = json.dumps(output)
    assert "业务系统-3" not in serialized
    assert "x" * 100 not in serialized
    assert output["actual_request_count"] == 0


def test_item_show_is_a_secret_safe_node_view_using_the_same_transition_projection(tmp_path):
    run_id = _historical_item_run(
        tmp_path,
        {
            "item_ref": "item-0001",
            "kind": "business_system_candidate",
            "display_name": "集团法务",
            "identity": {"business_system_id": "biz-1", "token": "legacy-token"},
            "wire_identity": {"bizSystemId": "biz-1", "access_token": "wire-token"},
            "metrics": {"response": {"value": 12, "unit": "ms"}},
            "extra": {
                "headers": {
                    "Authorization": "Bearer header-secret",
                    "Cookie": "session=secret",
                },
                "note": "request used Bearer nested-secret",
            },
            "source_refs": ["raw/response-0001.json"],
            "navigation": {
                "status": "SUCCESS",
                "verification": "CAPTURE_VERIFIED",
                "url": "https://example.invalid/verified",
                "oversized": [f"entry-{index}" for index in range(30)],
            },
        },
    )
    ref = f"{run_id}/item-0001"

    shown = _run_cli(["--data-root", str(tmp_path), "item", "show", "--with-transitions", "--from", ref])
    projected = _run_cli(["--data-root", str(tmp_path), "can", "--from", ref])

    assert shown["schema_version"] == 2
    assert shown["ref"] == ref
    assert shown["kind"] == "business_system_candidate"
    assert shown["identity"] == {"bizSystemId": "biz-1"}
    assert shown["display"] == {"name": "集团法务"}
    assert shown["facts"]["metrics"]["response"] == {"value": 12, "unit": "ms"}
    assert shown["navigation"]["status"] == "AVAILABLE"
    assert shown["navigation"]["oversized"]["count"] == 30
    assert len(shown["navigation"]["oversized"]["preview"]) == 5
    assert shown["transition_policy"] == "HAS_TRANSITIONS"
    assert shown["transitions"] == projected["transitions"]
    assert shown["blocked_transitions"] == projected["blocked_transitions"]
    serialized = json.dumps(shown)
    for secret in (
        "legacy-token",
        "wire-token",
        "header-secret",
        "session=secret",
        "nested-secret",
    ):
        assert secret not in serialized
    assert shown["actual_request_count"] == 0


def test_all_local_transition_views_and_sanitized_export_remove_secrets_and_executable_refs(
    tmp_path,
):
    run_id = _historical_item_run(
        tmp_path,
        {
            "item_ref": "item-0001",
            "kind": "business_system_candidate",
            "display_name": "Bearer display-secret Cookie: session=display-cookie-secret",
            "wire_identity": {
                "bizSystemId": "biz-1",
                "authorization": "Bearer identity-secret",
            },
            "nested": {
                "Cookie": "session=nested-secret",
                "body": {"api_key": "body-secret"},
            },
            "action_contracts": [
                {
                    "action": "collect",
                    "input": {"from": "private-run/private-item"},
                }
            ],
            "transitions": [
                {
                    "transition_id": "collect",
                    "invocation": {
                        "command": "collect",
                        "input": {"from": "private-run/private-item"},
                    },
                }
            ],
        },
    )
    ref = f"{run_id}/item-0001"
    manifest_path = tmp_path / "runs" / run_id / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["source"] = {
        "headers": {
            "X-API-Key": "manifest-api-secret",
            "accessToken": "manifest-access-secret",
            "credential": "manifest-credential-secret",
            "sessionId": "manifest-session-secret",
        }
    }
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    outputs = [
        _run_cli(["--data-root", str(tmp_path), "run", "show", run_id]),
        _run_cli(["--data-root", str(tmp_path), "item", "show", "--from", ref]),
        _run_cli(["--data-root", str(tmp_path), "can", "--from", ref]),
    ]
    for output in outputs:
        serialized = json.dumps(output)
        for secret in (
            "display-secret",
            "display-cookie-secret",
            "identity-secret",
            "nested-secret",
            "body-secret",
            "manifest-api-secret",
            "manifest-access-secret",
            "manifest-credential-secret",
            "manifest-session-secret",
        ):
            assert secret not in serialized
    assert "private-run/private-item" not in json.dumps(outputs[1])

    output_dir = tmp_path / "safe-export"
    export_sanitized_run(RunStore(tmp_path), run_id, output_dir)
    exported = "\n".join(
        path.read_text(encoding="utf-8") for path in output_dir.rglob("*.json")
    )
    assert "action_contracts" not in exported
    assert "transitions" not in exported
    assert "private-run/private-item" not in exported


def test_item_show_withholds_unverified_navigation_urls(tmp_path):
    run_id = _historical_item_run(
        tmp_path,
        {
            "item_ref": "item-0001",
            "kind": "application_info",
            "wire_identity": {},
            "url": "https://example.invalid/unverified",
            "links": [
                {
                    "url": "https://example.invalid/also-unverified",
                    "verification": "UNVERIFIED",
                }
            ],
            "navigation": {"status": "MISSING", "reason": "URL_NOT_VERIFIED"},
        },
    )

    output = _run_cli(
        [
            "--data-root",
            str(tmp_path),
            "item",
            "show",
            "--from",
            f"{run_id}/item-0001",
        ]
    )

    assert output["navigation"] == {
        "status": "NOT_AVAILABLE",
        "reason": "NO_VERIFIED_ROUTE",
    }
    assert "example.invalid" not in json.dumps(output)
