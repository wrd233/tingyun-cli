from tingyun_cli.action_contracts import action_contracts_for_item


def test_legacy_adapter_never_fabricates_a_missing_typed_ref():
    item = {
        "item_ref": "item-0001",
        "kind": "business_system_candidate",
        "wire_identity": {"bizSystemId": "biz-1"},
    }

    actions = action_contracts_for_item(item)

    assert actions == {
        "available_actions": [],
        "action_contracts": [],
        "action_blockers": [],
    }


def test_candidate_action_contract_explains_available_live_action_and_input_source():
    item = {
        "item_ref": "item-0001",
        "kind": "candidate",
        "semantic_kind": "WEB_TRANSACTION",
        "wire_identity": {
            "bizSystemId": "biz-1",
            "applicationId": "app-1",
            "actionId": "action-1",
            "requestType": "TX,IF",
        },
    }

    actions = action_contracts_for_item(item, source_run_id="run-collect")

    assert {"investigate_trace", "source_application_instances", "source_application_info", "source_health_windows", "source_request_info", "source_action_chart", "source_error_traces"} <= set(actions["available_actions"])
    assert [contract["action"] for contract in actions["action_contracts"]] == actions["available_actions"]
    assert actions["action_contracts"][0] == {
        "action": "investigate_trace",
        "surface": "CORE_LIVE",
        "status": "AVAILABLE",
        "logical_request_budget": 1,
        "required_parameters": [],
        "cli": {"command": "investigate", "action": "investigate_trace"},
        "input": {"from": "run-collect/item-0001"},
    }
    # --- v1.5 Track A ---
    assert {r["action"] for r in actions["action_blockers"]} == {"source_topo_line", "source_edge_traces"}


def test_unresolved_candidate_action_contract_is_machine_explainable():
    item = {
        "item_ref": "item-0002",
        "kind": "candidate",
        "semantic_kind": "DUBBO_PROVIDER_INTERFACE",
        "wire_identity": {
            "bizSystemId": "biz-1",
            "applicationId": "app-1",
            "actionId": "action-2",
            "requestType": "TX,IF",
        },
    }

    actions = action_contracts_for_item(item, source_run_id="run-collect")

    assert "investigate_trace" not in actions["available_actions"]
    assert {"source_application_info", "source_health_windows", "source_request_info", "source_action_chart"} <= set(actions["available_actions"])
    blocker = next(row for row in actions["action_blockers"] if row["action"] == "investigate_trace")
    assert blocker["reason_code"] == "UNRESOLVED_TRACE_ACTION_TYPE"
    assert blocker["missing_identity_fields"] == []
    assert blocker["input"] == {"from": "run-collect/item-0002"}


def test_alarm_bridge_exposes_proven_sources_and_blocks_unproven_trace_jump():
    item = {
        "item_ref": "alarm-detail-0001",
        "kind": "alarm_detail",
        "wire_identity": {
            "alarmEventId": "alarm-1",
            "bizSystemId": "biz-1",
            "applicationId": "app-1",
            "actionId": "action-1",
            "metric": "response_time",
            "codeIndex": "avg",
            "policyId": "policy-1",
            "policyCheckMode": 1,
            "product": "SERVER",
            "targetType": "$$transaction",
            "eventItems": [{"eventTraceId": "event-1"}],
        },
    }

    actions = action_contracts_for_item(item, source_run_id="run-alarm-detail")

    assert set(actions["available_actions"]) == {"source_alarm_metric_series", "source_application_instances",
        "source_instance_metrics", "source_app_backtrace", "source_app_service_flow",
        "source_interface_list",
        "source_app_components",
        "source_app_callers",
        "source_app_callees",
        "source_app_problems",
        "source_app_problem_detail",
        "source_app_events",
        "source_app_settings",
        # --- v1.5 Track B ---
        "source_collection_settings",
        "source_data_items", "source_error_config",
    }
    assert actions["action_contracts"][0]["surface"] == "ADVANCED_READ_ONLY"
    blocker = next(row for row in actions["action_blockers"] if row["action"] == "investigate_trace")
    assert blocker["reason_code"] == "TRACE_CANDIDATE_REQUIRED"
    assert blocker["missing_identity_fields"] == []
    assert blocker["input"] == {"from": "run-alarm-detail/alarm-detail-0001"}
