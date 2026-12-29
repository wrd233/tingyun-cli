from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Mapping, Optional, Tuple

from .investigation_sources import ERROR_PATHS, PATHS, action_type
# --- v1.5 Track A ---
from .diag_sources import DIAG_ROUTES
# --- v1.5 Track B ---
from .config_sources import CONFIG_ROUTES, IDENTITIES, parent_modes, valid_identity
from .runtime_sources import ROUTES, DB_KEYS, POOL_KEYS
from .safety import valid_business_id
from .candidates import candidate_semantic_kind, resolve_verified_trace_action_type


TRANSITION_CONTRACT_VERSION = 1


_SOURCE_COMMAND_TO_RUNTIME_CAPABILITY = {
    # --- v1.5 Track A ---
    **{name.replace("_", "-"): name for name in DIAG_ROUTES},
    # --- v1.5 Track B ---
    **{name.replace("_", "-"): name for name in CONFIG_ROUTES},
    **{name.replace("_", "-"): name for name in ROUTES},
    **{name.replace("_", "-"): name for name in PATHS},
    "performance-error-series": "performance_error_series",
    "performance-throughput-series": "performance_throughput_series",
    "alarm-events": "alarm_events",
    "alarm-detail": "alarm_detail",
    "alarm-metric-series": "alarm_metric_series",
    "recent-requests": "recent_requests",
    "application-instances": "application_instances",
    "external-calls": "external_calls",
    "trace-exceptions": "trace_exceptions",
    "trace-stack": "trace_stack",
    "jvm-chart": "jvm_chart",
    "application-info": "application_info",
    "agent-version": "agent_version",
    "instance-cpu-chart": "instance_cpu_chart",
    "health-windows": "health_windows",
    "trace-sql-info": "trace_sql",
    "trace-snapshot-info": "trace_snapshot",
    "request-info": "request_info",
    "action-charts": "action_chart",
    "apdex-series": "apdex_series",
    "external-traces": "external_traces",
    "error-smart-actions": "error_smart_actions",
    "error-smart-exceptions": "error_smart_exceptions",
    "instance-agent-check": "instance_agent_check",
    "health-level-statistics": "health_level_statistics",
    "trace-logs": "trace_logs",
    "error-traces": "error_traces",
    "trace-locate": "trace_locate",
    "alarm-rules": "alarm_rules",
    "alarm-config-catalog": "alarm_config_catalog",
    "apm-profiles": "apm_profiles",
    "alarm-summary": "alarm_summary",
}


@dataclass(frozen=True)
class TransitionSpec:
    transition_id: str
    consumes_kind: str
    surface: str
    command: str
    required_identity: Tuple[str, ...] = ()
    required_parameters: Tuple[str, ...] = ()
    logical_request_budget: int = 1
    action: Optional[str] = None
    capability: Optional[str] = None
    missing_identity_reason: str = "SOURCE_IDENTITY_INCOMPLETE"
    predicate: Optional[str] = None

    def project(
        self,
        ref: str,
        *,
        status: str,
        missing: Tuple[str, ...] = (),
        reason_code: Optional[str] = None,
    ) -> Dict[str, Any]:
        invocation: Dict[str, Any] = {
            "command": self.command,
            "input": {"from": ref},
        }
        if self.action:
            invocation["action"] = self.action
        if self.capability:
            invocation["capability"] = self.capability
        result: Dict[str, Any] = {
            "transition_id": self.transition_id,
            "consumes_kind": self.consumes_kind,
            "surface": self.surface,
            "status": status,
            "invocation": invocation,
            "required_parameters": list(self.required_parameters),
            "logical_request_budget": self.logical_request_budget,
        }
        # --- v1.5 Track B ---
        if self.predicate == "config":
            runtime = _SOURCE_COMMAND_TO_RUNTIME_CAPABILITY[self.capability]
            if runtime != "problem_detail":
                result["allowed_modes"] = parent_modes(runtime, self.consumes_kind)
                invocation["input"]["mode"] = result["allowed_modes"][0]
        if status == "BLOCKED":
            result["reason_code"] = reason_code or self.missing_identity_reason
            result["missing_identity_fields"] = list(missing)
        return result


def _source_spec(
    transition_id: str,
    consumes_kind: str,
    capability: str,
    required_identity: Tuple[str, ...],
    required_parameters: Tuple[str, ...] = ("time_context",),
    predicate: Optional[str] = None,
) -> TransitionSpec:
    return TransitionSpec(
        transition_id=transition_id,
        consumes_kind=consumes_kind,
        surface="ADVANCED_READ_ONLY",
        command="source",
        capability=capability,
        required_identity=required_identity,
        required_parameters=required_parameters,
        predicate=predicate,
    )


# --- v1.5 Track A ---
def _diag_edges():
    biz = ("bizSystemId",)
    app = biz + ("applicationId",)
    inst = app + ("instanceId",)
    chart = ("time_context", "chart")

    def edge(name, kind, keys, params=("time_context",), predicate=None):
        return _source_spec("source_" + name, kind, name.replace("_", "-"), keys, params, predicate)

    applications = ("application", "application_info", "candidate")
    systems = ("business_system", "business_system_candidate")
    for kind in (*applications, "alarm_detail"):
        yield edge("instance_metrics", kind, ("applicationId",))
        yield edge("app_backtrace", kind, app)
        yield edge("app_service_flow", kind, app)
    for kind in (*applications, "background_action"):
        yield edge("background_list", kind, app)
    for kind in (*applications, "request_info", "error_smart_actions", "background_action", "service_interface"):
        yield edge("request_deep", kind, app + ("actionId",))
    for kind in ("instance", "instance_meta"):
        yield edge("instance_meta", kind, ("applicationId", "instanceId"), predicate="instance_or_ip")
        yield edge("jvm_thread_pools", kind, inst)
        yield edge("process_remote_chart", kind, ("hostId", "processName"), chart)
    yield edge("jvm_chart", "jvm_thread_pool", inst + ("metricCategory",), chart)
    for kind in ("instance", "instance_meta", "deploy_host", "request_host", "host_info"):
        if kind != "host_info":
            yield edge("host_info", kind, ("hostId",))
        yield edge("host_chart", kind, ("hostId",), chart)
    for kind in (*systems, *applications, "topology_edge", "topo_line_item"):
        yield edge("topo_line", kind, biz + ("callerBizSystemId", "calleeBizSystemId"), predicate="line")
        yield edge("edge_traces", kind, biz + ("callerBizSystemId",))
    yield edge("topo_line", "external_dependency", app + ("componentSubtype",))
    component = biz + ("componentSubtype", "componentName")
    yield edge("db_deep", "database_component", component, predicate="db_component")
    for kind in systems:
        yield edge("nosql_deep", kind, biz)
    yield edge("nosql_deep", "nosql_component", component)
    yield TransitionSpec("investigate_trace", "trace", "CORE_LIVE", "investigate",
                         ("bizSystemId", "traceId", "queryTimestamp"), action="investigate_trace",
                         predicate="edge_sample")



def _investigation_edges():
    biz = ("bizSystemId",)
    app = biz + ("applicationId",)
    action = app + ("actionId",)
    component = app + ("componentName", "componentType", "componentSubtype")

    def edge(recipe, kind, fields, predicate=None, parameters=("time_context",)):
        return _source_spec("source_" + recipe, kind, recipe.replace("_", "-"), fields, parameters, predicate)

    system = "business_system_candidate"
    yield edge("db_list", system, biz)
    for recipe in ("db_sql_list", "db_operations", "db_errors", "db_connection_pool"):
        yield edge(recipe, "database_component", DB_KEYS, "database")
    yield edge("db_connection_pool", "database_pool", DB_KEYS + POOL_KEYS, "database")
    yield edge("db_sql_traces", "database_sql", DB_KEYS + ("actionId", "actionType"), "database")
    yield edge("host_processes", "deploy_host", ("hostId",))
    yield edge("host_processes", "host_process", ("hostId", "processName"))
    yield edge("process_chart", "host_process", ("hostId", "processName", "containerName"),
               parameters=("time_context", "chart"))
    yield edge("global_topo", "topology_node", ("nodeId",))
    yield edge("global_problems", "topology_node", ("targetId", "targetType"), "problem_target")
    yield edge("log_overview", "topology_node", ("applicationId",))
    yield edge("biz_overview", system, biz, "business_path")
    yield edge("interface_list", system, biz)
    yield edge("trace_search", system, biz)
    yield edge("trace_search", "instance", app + ("instanceId",))
    for kind in ("candidate", "service_interface", "interface_item"):
        yield edge("trace_search", kind, action)
        for recipe in ("action_decompose", "action_response_quantile"):
            yield edge(recipe, kind, action, "action_type")
    yield edge("interface_list", "instance", app)
    for kind in ("candidate", "alarm_detail", "application_info"):
        yield edge("app_settings", kind, app)
        yield edge("interface_list", kind, app)
        for recipe in ("app_components", "app_callers", "app_callees", "app_problems",
                       "app_problem_detail", "app_events"):
            yield edge(recipe, kind, app)
    for recipe in ("external_calls", "external_traces", "external_response_chart", "external_time_percentage"):
        yield edge(recipe, "app_component", component, "external_component")
    for recipe in ERROR_PATHS:
        yield edge(recipe, system, biz, parameters=("time_context", "error_name"))
        yield edge(recipe, "error_smart_exceptions", biz + ("errorName", "errorLevel", "errorMode"))


_TRANSITIONS = (
    TransitionSpec(
        transition_id="collect",
        consumes_kind="business_system_candidate",
        surface="CORE_LIVE",
        command="collect",
        required_identity=("bizSystemId",),
        required_parameters=("time_context",),
        logical_request_budget=3,
        missing_identity_reason="MISSING_WIRE_IDENTITY",
    ),
    _source_spec(
        "source_performance_error_series",
        "business_system_candidate",
        "performance-error-series",
        ("bizSystemId",),
    ),
    _source_spec(
        "source_performance_throughput_series",
        "business_system_candidate",
        "performance-throughput-series",
        ("bizSystemId",),
    ),
    _source_spec(
        "source_recent_requests",
        "business_system_candidate",
        "recent-requests",
        ("bizSystemId",),
        ("time_context", "ranking"),
    ),
    _source_spec(
        "source_apdex_series",
        "business_system_candidate",
        "apdex-series",
        ("bizSystemId",),
    ),
    _source_spec(
        "source_error_smart_actions",
        "business_system_candidate",
        "error-smart-actions",
        ("bizSystemId",),
    ),
    _source_spec(
        "source_error_smart_exceptions",
        "business_system_candidate",
        "error-smart-exceptions",
        ("bizSystemId",),
    ),
    _source_spec(
        "source_health_level_statistics",
        "business_system_candidate",
        "health-level-statistics",
        ("bizSystemId",),
    ),
    TransitionSpec(
        transition_id="investigate_trace",
        consumes_kind="candidate",
        surface="CORE_LIVE",
        command="investigate",
        action="investigate_trace",
        required_identity=("bizSystemId", "applicationId", "actionId", "requestType"),
        missing_identity_reason="ACTION_IDENTITY_INCOMPLETE",
        predicate="verified_trace_action",
    ),
    _source_spec(
        "source_performance_error_series",
        "candidate",
        "performance-error-series",
        ("bizSystemId",),
    ),
    _source_spec(
        "source_performance_throughput_series",
        "candidate",
        "performance-throughput-series",
        ("bizSystemId",),
    ),
    _source_spec(
        "source_recent_requests",
        "candidate",
        "recent-requests",
        ("bizSystemId",),
        ("time_context", "ranking"),
    ),
    _source_spec(
        "source_application_instances",
        "candidate",
        "application-instances",
        ("bizSystemId", "applicationId"),
    ),
    _source_spec(
        "source_external_calls",
        "candidate",
        "external-calls",
        ("bizSystemId", "applicationId"),
    ),
    _source_spec(
        "source_application_info",
        "candidate",
        "application-info",
        ("applicationId",),
    ),
    _source_spec(
        "source_health_windows",
        "candidate",
        "health-windows",
        ("bizSystemId", "applicationId"),
    ),
    _source_spec(
        "source_request_info",
        "candidate",
        "request-info",
        ("applicationId", "actionId"),
    ),
    _source_spec(
        "source_action_chart",
        "candidate",
        "action-charts",
        ("applicationId", "actionId"),
        ("time_context", "chart"),
    ),
    _source_spec(
        "source_apdex_series",
        "candidate",
        "apdex-series",
        ("bizSystemId",),
    ),
    _source_spec(
        "source_error_smart_actions",
        "candidate",
        "error-smart-actions",
        ("bizSystemId",),
    ),
    _source_spec(
        "source_error_smart_exceptions",
        "candidate",
        "error-smart-exceptions",
        ("bizSystemId",),
    ),
    _source_spec(
        "source_instance_agent_check",
        "candidate",
        "instance-agent-check",
        ("applicationId",),
    ),
    _source_spec(
        "source_health_level_statistics",
        "candidate",
        "health-level-statistics",
        ("bizSystemId",),
    ),
    _source_spec(
        "source_error_traces",
        "candidate",
        "error-traces",
        ("bizSystemId", "applicationId"),
        ("time_context", "error_name"),
    ),
    TransitionSpec(
        transition_id="inspect_call_tree",
        consumes_kind="trace",
        surface="CORE_LIVE",
        command="investigate",
        action="inspect_call_tree",
        required_identity=("bizSystemId", "applicationId", "actionGuid", "traceId"),
        missing_identity_reason="ACTION_IDENTITY_INCOMPLETE",
    ),
    _source_spec(
        "source_trace_snapshot",
        "trace",
        "trace-snapshot-info",
        ("bizSystemId", "traceId"),
    ),
    _source_spec(
        "source_trace_logs",
        "trace",
        "trace-logs",
        ("traceId", "applicationId"),
    ),
    TransitionSpec(
        transition_id="inspect_call_tree",
        consumes_kind="trace_locate",
        surface="CORE_LIVE",
        command="investigate",
        action="inspect_call_tree",
        required_identity=("bizSystemId", "applicationId", "actionGuid", "traceId"),
        missing_identity_reason="ACTION_IDENTITY_INCOMPLETE",
    ),
    _source_spec(
        "source_trace_snapshot",
        "trace_locate",
        "trace-snapshot-info",
        ("bizSystemId", "traceId"),
    ),
    _source_spec(
        "source_trace_logs",
        "trace_locate",
        "trace-logs",
        ("traceId", "applicationId"),
    ),
    _source_spec(
        "source_trace_exceptions",
        "trace_tree_node",
        "trace-exceptions",
        ("bizSystemId", "treeId", "traceId", "queryTimestamp"),
    ),
    _source_spec(
        "source_trace_stack",
        "trace_tree_node",
        "trace-stack",
        ("bizSystemId", "treeId", "traceId", "queryTimestamp"),
    ),
    _source_spec(
        "source_trace_sql",
        "trace_tree_node",
        "trace-sql-info",
        ("bizSystemId", "treeId", "traceId", "queryTimestamp"),
    ),
    _source_spec(
        "source_trace_locate",
        "error_trace",
        "trace-locate",
        ("bizSystemId", "applicationId", "traceGuid", "timestampTrace"),
    ),
    _source_spec(
        "source_agent_version",
        "instance",
        "agent-version",
        ("bizSystemId", "applicationId", "instanceId"),
    ),
    _source_spec(
        "source_instance_cpu_chart",
        "instance",
        "instance-cpu-chart",
        ("bizSystemId", "applicationId", "instanceId"),
    ),
    _source_spec(
        "source_jvm_chart",
        "instance",
        "jvm-chart",
        ("bizSystemId", "applicationId", "instanceId"),
        ("time_context", "chart"),
    ),
    _source_spec(
        "source_external_traces",
        "external_dependency",
        "external-traces",
        ("bizSystemId", "applicationId", "componentName"),
    ),
    _source_spec(
        "source_alarm_detail",
        "alarm_event",
        "alarm-detail",
        ("alarmEventId",),
    ),
    _source_spec(
        "source_alarm_metric_series",
        "alarm_detail",
        "alarm-metric-series",
        (
            "alarmEventId",
            "metric",
            "codeIndex",
            "policyId",
            "policyCheckMode",
            "product",
            "targetType",
            "eventItems",
        ),
    ),
    _source_spec(
        "source_application_instances",
        "alarm_detail",
        "application-instances",
        ("bizSystemId", "applicationId"),
    ),
    _source_spec(
        "source_agent_version",
        "alarm_detail",
        "agent-version",
        ("bizSystemId", "applicationId", "instanceId"),
        predicate="verified_instance_target",
    ),
    _source_spec(
        "source_instance_cpu_chart",
        "alarm_detail",
        "instance-cpu-chart",
        ("bizSystemId", "applicationId", "instanceId"),
        predicate="verified_instance_target",
    ),
    _source_spec(
        "source_jvm_chart",
        "alarm_detail",
        "jvm-chart",
        ("bizSystemId", "applicationId", "instanceId"),
        ("time_context", "chart"),
        predicate="verified_instance_target",
    ),
    TransitionSpec(
        transition_id="investigate_trace",
        consumes_kind="alarm_detail",
        surface="CORE_LIVE",
        command="investigate",
        action="investigate_trace",
        predicate="candidate_required",
    ),
    *_investigation_edges(),
    # --- v1.5 Track A ---
    *_diag_edges(),
    # --- v1.5 Track B ---
    *(_source_spec("source_" + recipe, parent, recipe.replace("_", "-"), keys, predicate="config")
      for recipe in CONFIG_ROUTES for parent, keys in IDENTITIES.items()
      if parent and parent_modes(recipe, parent)),
)


_ITEM_KIND_POLICIES = {
    # --- v1.5 Track B ---
    **dict.fromkeys((route.item for modes in CONFIG_ROUTES.values() for route in modes.values()), "EVIDENCE_ONLY"),
    **dict.fromkeys((k for k in IDENTITIES if k), "HAS_TRANSITIONS"),
    **dict.fromkeys(("database_component", "database_pool", "database_sql", "deploy_host",
                     "host_process", "topology_node"), "HAS_TRANSITIONS"),
    **dict.fromkeys(("database_sample", "database_operation", "database_error", "database_chart",
                     "process_chart", "platform_problem", "app_settings", "log_overview"), "EVIDENCE_ONLY"),
    **dict.fromkeys(PATHS.keys() - {"app_components", "interface_list", "trace_search"}, "EVIDENCE_ONLY"),
    "service_interface": "HAS_TRANSITIONS",
    "interface_item": "HAS_TRANSITIONS",
    "app_component": "HAS_TRANSITIONS",
    "business_system_candidate": "HAS_TRANSITIONS",
    "candidate": "HAS_TRANSITIONS",
    "trace": "HAS_TRANSITIONS",
    "trace_locate": "HAS_TRANSITIONS",
    "trace_tree_node": "HAS_TRANSITIONS",
    "error_trace": "HAS_TRANSITIONS",
    "instance": "HAS_TRANSITIONS",
    "external_dependency": "HAS_TRANSITIONS",
    "alarm_event": "HAS_TRANSITIONS",
    "alarm_detail": "HAS_TRANSITIONS",
    "metric_series_point": "EVIDENCE_ONLY",
    "jvm_chart": "EVIDENCE_ONLY",
    "application_info": "HAS_TRANSITIONS",
    "agent_version": "EVIDENCE_ONLY",
    "instance_cpu_chart": "EVIDENCE_ONLY",
    "health_window": "EVIDENCE_ONLY",
    "trace_sql": "EVIDENCE_ONLY",
    "trace_snapshot_span": "EVIDENCE_ONLY",
    "trace_exception": "EVIDENCE_ONLY",
    "trace_stack": "EVIDENCE_ONLY",
    "alarm_rules": "EVIDENCE_ONLY",
    "alarm_target_group": "EVIDENCE_ONLY",
    "external_traces": "EVIDENCE_ONLY",
    "error_smart_actions": "HAS_TRANSITIONS",
    "error_smart_exceptions": "HAS_TRANSITIONS",
    "trace_logs": "EVIDENCE_ONLY",
    "request_info": "HAS_TRANSITIONS",
    **dict.fromkeys(("application", "business_system", "instance_meta", "host_info", "jvm_thread_pool",
                     "topo_line_item", "topology_edge", "nosql_component", "background_action",
                     "request_host"), "HAS_TRANSITIONS"),
    **dict.fromkeys(("service_flow_node", "diag_series", "diag_graph_node", "upstream_action",
                     "upstream_ip", "request_fact", "nosql_sample"), "EVIDENCE_ONLY"),
    "action_chart": "EVIDENCE_ONLY",
    "apdex_series": "EVIDENCE_ONLY",
    "apm_profiles": "EVIDENCE_ONLY",
    "instance_agent_check": "EVIDENCE_ONLY",
    "health_level_statistics": "EVIDENCE_ONLY",
    "alarm_summary": "EVIDENCE_ONLY",
}


def evaluate_item_transitions(item: Mapping[str, Any], ref: str) -> Dict[str, Any]:
    """Project current Runtime continuation contracts for one immutable item."""
    kind = str(item.get("kind") or item.get("item_type") or "")
    identity = item.get("wire_identity")
    wire_identity = identity if isinstance(identity, Mapping) else {}
    available = []
    blocked = []
    for spec in _TRANSITIONS:
        if spec.consumes_kind != kind:
            continue
        if (
            spec.predicate == "verified_instance_target"
            and wire_identity.get("targetType") != "$$application_instance"
        ):
            continue
        missing = tuple(
            field for field in spec.required_identity
            if wire_identity.get(field) in (None, "", [])
            and not (field == "containerName" and wire_identity.get(field) == "")
        )
        if spec.predicate == "edge_sample" and (item.get("source") or {}).get("capability") != "edge_traces":
            continue
        if spec.predicate == "instance_or_ip" and wire_identity.get("env") and (
                wire_identity.get("ip") or wire_identity.get("instanceIp")):
            missing = ()
        if spec.predicate == "line" and wire_identity.get("componentType") == "External" and all(
                wire_identity.get(k) for k in ("bizSystemId", "applicationId", "componentSubtype")):
            missing = ()
        if missing:
            blocked.append(spec.project(ref, status="BLOCKED", missing=missing))
        # --- v1.5 Track A ---
        elif spec.predicate == "db_component" and wire_identity.get("componentType", "Database") != "Database":
            blocked.append(spec.project(ref, status="BLOCKED", reason_code="INVALID_DATABASE_SOURCE"))
        # --- v1.5 Track B ---
        elif spec.predicate == "config" and not all(
            valid_identity(key, wire_identity[key]) for key in spec.required_identity
        ):
            blocked.append(spec.project(ref, status="BLOCKED", reason_code="INVALID_SOURCE_IDENTITY"))
        elif spec.predicate == "database" and (
            wire_identity["componentType"] != "Database" or wire_identity["dataType"] != "COMP"
        ):
            blocked.append(spec.project(ref, status="BLOCKED", reason_code="INVALID_DATABASE_SOURCE"))
        elif spec.predicate == "problem_target" and wire_identity["targetType"] not in ("$$sapp", "$$application_instance"):
            blocked.append(spec.project(ref, status="BLOCKED", reason_code="UNSUPPORTED_PROBLEM_TARGET"))
        elif spec.predicate == "external_component" and wire_identity["componentType"] != "External":
            blocked.append(spec.project(ref, status="BLOCKED", reason_code="NOT_EXTERNAL_COMPONENT"))
        elif spec.predicate == "business_path" and not valid_business_id(wire_identity["bizSystemId"]):
            blocked.append(spec.project(ref, status="BLOCKED", reason_code="INVALID_BUSINESS_ID"))
        elif spec.predicate == "action_type" and action_type(item) not in ("TX", "IF", "BG", "WEB"):
            blocked.append(spec.project(ref, status="BLOCKED", reason_code="UNRESOLVED_TRACE_ACTION_TYPE"))
        elif spec.predicate == "verified_trace_action":
            ranking_blocker = _candidate_ranking_blocker(item)
            if ranking_blocker:
                blocked.append(
                    spec.project(ref, status="BLOCKED", reason_code=ranking_blocker)
                )
            elif not _verified_trace_action(item, wire_identity):
                blocked.append(
                    spec.project(
                        ref,
                        status="BLOCKED",
                        reason_code="UNRESOLVED_TRACE_ACTION_TYPE",
                    )
                )
            else:
                available.append(spec.project(ref, status="AVAILABLE"))
        elif spec.predicate == "candidate_required":
            blocked.append(
                spec.project(
                    ref,
                    status="BLOCKED",
                    reason_code="TRACE_CANDIDATE_REQUIRED",
                )
            )
        else:
            available.append(spec.project(ref, status="AVAILABLE"))
    return {
        "transition_policy": transition_policy_for_kind(kind),
        "transitions": available,
        "blocked_transitions": blocked,
    }


def transition_policy_for_kind(kind: str) -> str:
    return _ITEM_KIND_POLICIES.get(kind, "UNSUPPORTED")


def transition_specs() -> Tuple[TransitionSpec, ...]:
    return _TRANSITIONS


def transition_spec(consumes_kind: str, transition_id: str) -> TransitionSpec:
    for spec in _TRANSITIONS:
        if spec.consumes_kind == consumes_kind and spec.transition_id == transition_id:
            return spec
    raise KeyError((consumes_kind, transition_id))


def item_kind_policies() -> Dict[str, str]:
    """Return a copy of the explicit mature Evidence-kind policy registry."""
    return dict(_ITEM_KIND_POLICIES)


def runtime_source_capability(command_name: str) -> str:
    return _SOURCE_COMMAND_TO_RUNTIME_CAPABILITY[command_name]


def source_command_for_runtime_capability(capability: str) -> str:
    for command_name, runtime_name in _SOURCE_COMMAND_TO_RUNTIME_CAPABILITY.items():
        if runtime_name == capability:
            return command_name
    raise KeyError(capability)


def source_runtime_capabilities() -> Dict[str, str]:
    return dict(_SOURCE_COMMAND_TO_RUNTIME_CAPABILITY)


def _verified_trace_action(item: Mapping[str, Any], identity: Mapping[str, Any]) -> bool:
    request_type = str(identity.get("requestType") or "")
    semantic_kind = str(
        item.get("semantic_kind")
        or candidate_semantic_kind(str(item.get("name") or ""), request_type)
    )
    return resolve_verified_trace_action_type(semantic_kind, request_type) is not None


def _candidate_ranking_blocker(item: Mapping[str, Any]) -> Optional[str]:
    source = item.get("source")
    if not isinstance(source, Mapping):
        return None
    ranking = source.get("ranking")
    if ranking in {"error", "throughput"}:
        return "RANKING_LINEAGE_NOT_INHERITED"
    return None
