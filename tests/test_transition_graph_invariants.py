import pytest
from contextlib import redirect_stdout
from io import StringIO

from tingyun_cli.cli import _source_capability_name, main
from tingyun_cli.refs import EvidenceRef
from tingyun_cli.storage import RunStore
from tingyun_cli.transitions import (
    evaluate_item_transitions,
    source_runtime_capabilities,
    transition_policy_for_kind,
    transition_specs,
)


def test_every_mature_evidence_item_kind_has_an_explicit_transition_policy():
    has_transitions = {
        # --- v1.5 Track A ---
        "request_info", "error_smart_actions", "topo_line_item", "topology_edge", "jvm_thread_pool",
        "instance_meta", "host_info", "nosql_component", "request_host", "application", "business_system",
        "background_action",
        "application_info", "error_smart_exceptions", "app_component", "service_interface", "interface_item",
        "business_system_candidate",
        "candidate",
        "trace",
        "trace_locate",
        "trace_tree_node",
        "error_trace",
        "instance",
        "external_dependency",
        "alarm_event",
        "alarm_detail",
    }
    evidence_only = {
        "diag_series", "diag_graph_node", "service_flow_node", "upstream_action", "upstream_ip", "request_fact", "nosql_sample",
        "metric_series_point",
        "jvm_chart",
        "agent_version",
        "instance_cpu_chart",
        "health_window",
        "trace_sql",
        "trace_snapshot_span",
        "trace_exception",
        "trace_stack",
        "alarm_rules",
        "alarm_target_group",
        "external_traces",
        "trace_logs",
        "action_chart",
        "apdex_series",
        "apm_profiles",
        "instance_agent_check",
        "health_level_statistics",
        "alarm_summary",
    }

    assert {kind: transition_policy_for_kind(kind) for kind in has_transitions} == {
        kind: "HAS_TRANSITIONS" for kind in has_transitions
    }
    assert {kind: transition_policy_for_kind(kind) for kind in evidence_only} == {
        kind: "EVIDENCE_ONLY" for kind in evidence_only
    }


@pytest.mark.parametrize(
    ("item", "available", "blocked"),
    [
        (
            {
                "kind": "instance",
                "wire_identity": {
                    "bizSystemId": "biz-1",
                    "applicationId": "app-1",
                    "instanceId": "instance-1",
                },
            },
            {
                "source_agent_version",
                # --- v1.5 Track B ---
                "source_collection_settings",
                "source_instance_cpu_chart",
                "source_jvm_chart",
                "source_trace_search",
                "source_interface_list", "source_instance_meta", "source_jvm_thread_pools",
            },
            {"source_host_info", "source_host_chart", "source_process_remote_chart"},
        ),
        (
            {"kind": "alarm_event", "wire_identity": {"alarmEventId": "alarm-1"}},
            {"source_alarm_detail"},
            set(),
        ),
        (
            {
                "kind": "alarm_detail",
                "wire_identity": {
                    "alarmEventId": "alarm-1",
                    "bizSystemId": "biz-1",
                    "applicationId": "app-1",
                    "metric": "response_time",
                    "codeIndex": "avg",
                    "policyId": "policy-1",
                    "policyCheckMode": 1,
                    "product": "SERVER",
                    "targetType": "$$transaction",
                    "eventItems": [{"eventTraceId": "event-1"}],
                },
            },
            {
                "source_alarm_metric_series", "source_application_instances",
                "source_instance_metrics", "source_app_backtrace", "source_app_service_flow",
                "source_app_settings", "source_interface_list", "source_app_components", "source_app_callers",
                # --- v1.5 Track B ---
                "source_collection_settings",
                "source_data_items", "source_error_config",
                "source_app_callees", "source_app_problems", "source_app_problem_detail", "source_app_events",
            },
            {"investigate_trace"},
        ),
        (
            {
                "kind": "trace_tree_node",
                "wire_identity": {
                    "bizSystemId": "biz-1",
                    "treeId": "tree-1",
                    "traceId": "trace-1",
                    "queryTimestamp": 1234,
                },
            },
            {"source_trace_exceptions", "source_trace_stack", "source_trace_sql"},
            set(),
        ),
        (
            {
                "kind": "error_trace",
                "wire_identity": {
                    "bizSystemId": "biz-1",
                    "applicationId": "app-1",
                    "traceGuid": "guid-1",
                    "timestampTrace": 1234,
                },
            },
            {"source_trace_locate"},
            set(),
        ),
        (
            {
                "kind": "trace_locate",
                "wire_identity": {
                    "bizSystemId": "biz-1",
                    "applicationId": "app-1",
                    "actionGuid": "guid-1",
                    "traceId": "trace-1",
                },
            },
            {"inspect_call_tree", "source_trace_snapshot", "source_trace_logs"},
            set(),
        ),
        (
            {
                "kind": "external_dependency",
                "wire_identity": {
                    "bizSystemId": "biz-1",
                    "applicationId": "app-1",
                    "value": "https://example.invalid",
                },
            },
            set(),
            {"source_external_traces", "source_topo_line"},
        ),
    ],
)
def test_advanced_closure_edges_are_projected_from_current_runtime(item, available, blocked):
    projection = evaluate_item_transitions(item, "run-old/item-0001")

    assert {row["transition_id"] for row in projection["transitions"]} == available
    assert {row["transition_id"] for row in projection["blocked_transitions"]} == blocked


def test_every_transition_consumes_known_kind_and_maps_real_runtime_contract():
    specs = transition_specs()
    keys = {(spec.consumes_kind, spec.transition_id) for spec in specs}

    assert len(keys) == len(specs)
    for spec in specs:
        assert transition_policy_for_kind(spec.consumes_kind) == "HAS_TRANSITIONS"
        assert spec.command in {"collect", "investigate", "source"}
        assert spec.logical_request_budget == (3 if spec.command == "collect" else 1)
        if spec.command == "source":
            assert _source_capability_name(spec.capability) is not None

        item = {
            "kind": spec.consumes_kind,
            "semantic_kind": "WEB_TRANSACTION",
            "wire_identity": {field: f"value-{field}" for field in spec.required_identity},
        }
        if spec.predicate == "edge_sample":
            item["source"] = {"capability": "edge_traces"}
        if spec.predicate == "verified_instance_target":
            item["wire_identity"]["targetType"] = "$$application_instance"
        projection = evaluate_item_transitions(item, "run-proof/item-0001")
        rows = projection["transitions"] + projection["blocked_transitions"]
        row = next(value for value in rows if value["transition_id"] == spec.transition_id)
        assert EvidenceRef.parse(row["invocation"]["input"]["from"])
        assert "source_run_id" not in row["invocation"]["input"]
        assert "source_item_ref" not in row["invocation"]["input"]


def test_every_identity_bound_runtime_source_has_a_registry_edge():
    global_commands = {
        "deploy-hosts", "alarm-events",
        "alarm-rules",
        "alarm-config-catalog",
        "apm-profiles",
        "alarm-summary",
        # --- v1.5 Track B ---
        "anomaly-policies",
    }
    identity_bound_commands = set(source_runtime_capabilities()) - global_commands
    registered_commands = {
        str(spec.capability) for spec in transition_specs() if spec.command == "source"
    }

    assert identity_bound_commands == registered_commands


def test_every_canonical_transition_invocation_roundtrips_through_cli_parser(tmp_path):
    for spec in transition_specs():
        args = ["--data-root", str(tmp_path)]
        if spec.command == "collect":
            args += ["collect", "--from", "run-proof/item-0001", "--time-context", "last_60m"]
        elif spec.command == "investigate":
            args += [
                "investigate",
                "--from",
                "run-proof/item-0001",
                "--action",
                str(spec.action),
            ]
        else:
            args += [
                "source",
                str(spec.capability),
                "--from",
                "run-proof/item-0001",
                "--time-context",
                "last_60m",
            ]
            if "chart" in spec.required_parameters:
                args += [
                    "--chart",
                    {"jvm-chart": "heap", "process-chart": "cpu", "process-remote-chart": "cpu", "host-chart": "remote_cpu"}.get(spec.capability, "request_trace_type"),
                ]
            if "ranking" in spec.required_parameters:
                args += ["--ranking", "response"]
            if "error_name" in spec.required_parameters:
                args += ["--error-name", "HTTP ERROR CODE: 500"]

        stdout = StringIO()
        with redirect_stdout(stdout):
            assert main(args) == 0
        assert '"reason_code": "INVALID_SOURCE_REF"' in stdout.getvalue()


def test_every_available_transition_passes_real_runtime_identity_validation(
    tmp_path, monkeypatch
):
    monkeypatch.delenv("TINGYUN_AUTHORIZATION", raising=False)
    app = {"bizSystemId": "biz-1", "applicationId": "app-1"}
    items = {
        "application_info": app,
        "application": app,
        "business_system": dict(app, callerBizSystemId="biz-1", calleeBizSystemId="biz-2"),
        "topo_line_item": dict(app, callerBizSystemId="biz-1", calleeBizSystemId="biz-2"),
        "instance_meta": dict(app, hostId="5", processName="java", instanceId="3"),
        "host_info": {"hostId": "5"},
        "jvm_thread_pool": dict(app, instanceId="3", metricCategory="pool/hash"),
        "nosql_component": dict(app, componentName="db", componentSubtype="Redis"),
        "request_host": {"hostId": "5"},
        "background_action": dict(app, actionId="4", actionType="BG"),
        "service_interface": dict(app, actionId="4", actionType="IF"),
        "interface_item": dict(app, actionId="4", actionType="IF"),
        "app_component": dict(app, componentType="External", componentSubtype="dubbo", componentName="/example"),
        "error_smart_exceptions": dict(app, errorName="sample.Error", errorMode="Code Exception", errorLevel="EX"),
        "business_system_candidate": {"bizSystemId": "biz-1"},
        "candidate": {
            "bizSystemId": "biz-1",
            "applicationId": "app-1",
            "actionId": "action-1",
            "requestType": "WEB",
        },
        "trace": {
            "bizSystemId": "biz-1",
            "applicationId": "app-1",
            "actionGuid": "guid-1",
            "traceId": "trace-1",
        },
        "trace_locate": {
            "bizSystemId": "biz-1",
            "applicationId": "app-1",
            "actionGuid": "guid-1",
            "traceId": "trace-1",
        },
        "trace_tree_node": {
            "bizSystemId": "biz-1",
            "treeId": "tree-1",
            "traceId": "trace-1",
            "queryTimestamp": 1234,
        },
        "error_trace": {
            "bizSystemId": "biz-1",
            "applicationId": "app-1",
            "traceGuid": "guid-1",
            "timestampTrace": 1234,
        },
        "instance": {
            "bizSystemId": "biz-1",
            "applicationId": "app-1",
            "instanceId": "instance-1",
        },
        "external_dependency": {
            "bizSystemId": "biz-1",
            "applicationId": "app-1",
            "componentName": "dependency-1",
        },
        "alarm_event": {"alarmEventId": "alarm-1"},
        "alarm_detail": {
            "alarmEventId": "alarm-1",
            "bizSystemId": "biz-1",
            "applicationId": "app-1",
            "metric": "response_time",
            "codeIndex": "avg",
            "policyId": "policy-1",
            "policyCheckMode": 1,
            "product": "SERVER",
            "targetType": "$$transaction",
            "eventItems": [{"eventTraceId": "event-1"}],
        },
    }

    for index, (kind, identity) in enumerate(items.items(), 1):
        item = {
            "item_ref": f"item-{index:04d}",
            "kind": kind,
            "semantic_kind": "WEB_TRANSACTION",
            "wire_identity": identity,
        }
        store = RunStore(tmp_path)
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
        ref = f"{run.run_id}/{item['item_ref']}"
        projection = evaluate_item_transitions(item, ref)
        for transition in projection["transitions"]:
            invocation = transition["invocation"]
            args = ["--data-root", str(tmp_path), invocation["command"]]
            if invocation["command"] == "collect":
                args += ["--from", ref, "--time-context", "last_60m"]
            elif invocation["command"] == "investigate":
                args += ["--from", ref, "--action", invocation["action"]]
            else:
                args += [
                    invocation["capability"],
                    "--from",
                    ref,
                    "--time-context",
                    "last_60m",
                ]
                if "chart" in transition["required_parameters"]:
                    args += [
                        "--chart",
                        {"jvm-chart": "thread_pool" if kind == "jvm_thread_pool" else "heap",
                         "host-chart": "remote_cpu", "process-remote-chart": "cpu"}.get(
                             invocation["capability"], "request_trace_type"),
                    ]
                if "ranking" in transition["required_parameters"]:
                    args += ["--ranking", "response"]
                if "error_name" in transition["required_parameters"]:
                    args += ["--error-name", "HTTP ERROR CODE: 500"]
            stdout = StringIO()
            with redirect_stdout(stdout):
                assert main(args) == 0
            assert '"reason_code": "AUTH_NOT_CONFIGURED"' in stdout.getvalue(), (
                kind,
                transition["transition_id"],
                stdout.getvalue(),
            )
