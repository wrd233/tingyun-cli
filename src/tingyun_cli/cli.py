from __future__ import annotations

import argparse
import json
from pathlib import Path

from .candidate_matching import match_candidates
from .candidates import inspect_candidates_all, inspect_candidates_filter, inspect_candidates_top, load_candidates_artifact
from .compare import compare_windows, diff_call_trees
from .commands import export_sanitized_run, plan_collect, run_collect, run_discover, run_investigate, run_source_capability
from .config import load_config
from .evidence_adapter import adapt_evidence
from .evidence_composition import CompositionError, compile_evidence
from .evidence_validation import validate_compiled_dir
from .item_catalog import safe_run_path
from .local_navigation import LocalNavigationError, can_item, local_status, recent_runs, show_item, show_run
from .projection import display_for_item, navigation_for_item, sanitize_projection
from .narrowing import adaptive_window_narrow, locate_peak
from .promotion import promotion_matrix
from .refs import EvidenceRef, EvidenceRefError
from .transitions import runtime_source_capability
from .selection import select_trace, trace_candidates_from_rows
from .storage import RunStore
from .triage import analyze_external_dependencies, classify_request_path, cluster_error_signatures
from .trace_sample_assessment import assess_trace_sample, candidate_from_evidence
from .system_model import SystemModelError, compile_system_model, diff_system_models, validate_system_model
from .trace_url import build_trace_detail_url
from .workflows import workflow_plan


DEPRECATED_DEPTH_COMMANDS = {
    "trace-candidates": "Use normalized acquisition Evidence Items and item show.",
    "select-trace": "Let the Agent select from bounded Evidence candidates.",
    "narrow-window": "Let the Agent choose follow-up windows from explicit evidence.",
    "triage-path": "Move request-path triage into Agent guidance.",
    "locate-peak": "Let the Agent choose a peak while preserving metric semantics.",
    "cluster-errors": "Move candidate clustering into Agent analysis.",
    "analyze-external": "Move external-dependency candidate analysis into Agent guidance.",
    "workflow-plan": "Use the Golden Chain guides; the CLI is not a workflow planner.",
}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="tingyun")
    parser.add_argument("--config", type=Path)
    parser.add_argument("--data-root", type=Path)
    sub = parser.add_subparsers(dest="command", required=True)

    discover = sub.add_parser("discover", help="Core Live read-only discovery")
    discover.add_argument("--query", default="")

    collect = sub.add_parser("collect", help="Core Live read-only evidence collection")
    _add_source_identity_args(collect)
    collect.add_argument("--time-context", required=True)
    collect.add_argument("--plan-only", action="store_true")

    investigate = sub.add_parser("investigate", help="Core Live read-only investigation")
    _add_source_identity_args(investigate)
    investigate.add_argument("--action", required=True)

    inspect = sub.add_parser("inspect", help="Local-only Candidate inspection")
    inspect_sub = inspect.add_subparsers(dest="inspect_command", required=True)
    candidates = inspect_sub.add_parser("candidates")
    candidates.add_argument("mode", choices=["all", "top", "filter", "match"])
    candidates.add_argument("--run-id", required=True)
    candidates.add_argument("--metric")
    candidates.add_argument("--limit", type=int, default=10)
    candidates.add_argument("--operator")
    candidates.add_argument("--value", type=float)
    candidates.add_argument("--name")
    candidates.add_argument("--application")
    candidates.add_argument("--route-fragment")
    candidates.add_argument("--request-type")

    export = sub.add_parser("sanitized-export", help="Local-only identity-sanitized handoff")
    export.add_argument("--run-id", required=True)
    export.add_argument("--output", type=Path, required=True)

    status_parser = sub.add_parser("status", help="Local-only runtime and data-root status")

    run_parser = sub.add_parser("run", help="Local-only Run navigation")
    run_sub = run_parser.add_subparsers(dest="run_command", required=True)
    run_recent = run_sub.add_parser("recent")
    run_recent.add_argument("--limit", type=int, default=20)
    run_recent.add_argument("--run-type")
    run_recent.add_argument("--status")
    run_recent.add_argument("--since")
    run_show = run_sub.add_parser("show")
    run_show.add_argument("run_id")
    run_show.add_argument("--item-preview", type=int, default=3)

    item_parser = sub.add_parser("item", help="Local-only Evidence Item navigation")
    item_sub = item_parser.add_subparsers(dest="item_command", required=True)
    item_show = item_sub.add_parser("show")
    item_show.add_argument("--from", dest="typed_ref", required=True)

    can_parser = sub.add_parser("can", help="Local-only executable action projection")
    can_parser.add_argument("--from", dest="typed_ref", required=True)

    depth = sub.add_parser("depth", help="Local-only deterministic investigation primitives")
    depth_sub = depth.add_subparsers(
        dest="depth_command",
        required=True,
        metavar="{promotion-matrix,trace-url,compare-windows,diff-call-trees,trace-sample-assess,evidence-compile,evidence-validate,system-model-compile,system-model-validate,system-model-diff}",
    )
    depth_sub.add_parser("promotion-matrix")
    trace_candidates = depth_sub.add_parser("trace-candidates", help=argparse.SUPPRESS)
    trace_candidates.add_argument("--input", type=Path, required=True)
    trace_candidates.add_argument("--scope", required=True)
    trace_candidates.add_argument("--source", required=True)
    trace_candidates.add_argument("--time-window", required=True)
    select = depth_sub.add_parser("select-trace", help=argparse.SUPPRESS)
    select.add_argument("--input", type=Path, required=True)
    select.add_argument("--strategy", required=True, choices=["slowest", "error", "exact", "newest", "oldest"])
    select.add_argument("--trace-id")
    narrow = depth_sub.add_parser("narrow-window", help=argparse.SUPPRESS)
    narrow.add_argument("--input", type=Path, required=True)
    narrow.add_argument("--signal", required=True)
    narrow.add_argument("--min-window-minutes", type=int, required=True)
    narrow.add_argument("--max-steps", type=int, required=True)
    narrow.add_argument("--request-budget", type=int, required=True)
    triage = depth_sub.add_parser("triage-path", help=argparse.SUPPRESS)
    triage.add_argument("--path", required=True)
    peak = depth_sub.add_parser("locate-peak", help=argparse.SUPPRESS)
    peak.add_argument("--input", type=Path, required=True)
    peak.add_argument("--metric-semantic-status", required=True, choices=["VERIFIED", "AMBIGUOUS", "UNKNOWN"])
    peak.add_argument("--request-budget", type=int, default=3)
    cluster = depth_sub.add_parser("cluster-errors", help=argparse.SUPPRESS)
    cluster.add_argument("--input", type=Path, required=True)
    trace_url = depth_sub.add_parser("trace-url")
    trace_url.add_argument("--trace-id", required=True)
    trace_url.add_argument("--biz-system-id", required=True)
    trace_url.add_argument("--application-id")
    trace_url.add_argument("--action-guid")
    trace_url.add_argument("--time-period", type=int)
    trace_url.add_argument("--end-time")
    trace_url.add_argument("--tab", default="log")
    trace_url.add_argument("--host")
    compare = depth_sub.add_parser("compare-windows")
    compare.add_argument("--before", type=Path, required=True)
    compare.add_argument("--incident", type=Path, required=True)
    diff = depth_sub.add_parser("diff-call-trees")
    diff.add_argument("--baseline", type=Path, required=True)
    diff.add_argument("--abnormal", type=Path, required=True)
    external = depth_sub.add_parser("analyze-external", help=argparse.SUPPRESS)
    external.add_argument("--input", type=Path, required=True)
    workflow = depth_sub.add_parser("workflow-plan", help=argparse.SUPPRESS)
    workflow.add_argument("--workflow", required=True, choices=["slow_transaction", "external_dependency_timeout", "instance_anomaly", "transaction_error", "alarm_to_trace"])
    workflow.add_argument("--source", type=Path, required=True)
    workflow.add_argument("--max-live-requests", type=int, default=20)
    sample = depth_sub.add_parser("trace-sample-assess")
    sample.add_argument("--candidate", type=Path, required=True)
    sample.add_argument("--candidate-item-ref")
    sample.add_argument("--trace", type=Path, required=True)
    sample.add_argument("--alarm-metric")
    compile_parser = depth_sub.add_parser("evidence-compile")
    compile_parser.add_argument("--manifest", type=Path, required=True)
    compile_parser.add_argument("--output-dir", type=Path, required=True)
    validate_parser = depth_sub.add_parser("evidence-validate")
    validate_parser.add_argument("--compiled-dir", type=Path, required=True)
    model_compile = depth_sub.add_parser("system-model-compile")
    model_compile.add_argument("--manifest", type=Path, required=True)
    model_compile.add_argument("--output-dir", type=Path, required=True)
    model_validate = depth_sub.add_parser("system-model-validate")
    model_validate.add_argument("--compiled-dir", type=Path, required=True)
    model_diff = depth_sub.add_parser("system-model-diff")
    model_diff.add_argument("--before", type=Path, required=True)
    model_diff.add_argument("--after", type=Path, required=True)
    depth_sub._choices_actions = [
        action
        for action in depth_sub._choices_actions
        if action.dest not in DEPRECATED_DEPTH_COMMANDS
    ]

    source = sub.add_parser("source", help="Advanced explicit read-only acquisition")
    source_sub = source.add_subparsers(dest="source_command", required=True)
    alarm_events = source_sub.add_parser("alarm-events")
    alarm_events.add_argument("--time-context", required=True)
    alarm_events.add_argument("--event-type", default="1,4,7", help="Comma-separated alarm event types: 1,4,7 trigger; 2,3,5,6 resolve/recovery")
    for name in ("performance-error-series", "performance-throughput-series", "alarm-detail", "alarm-metric-series", "application-instances", "external-calls", "trace-exceptions", "trace-stack", "jvm-chart", "application-info", "agent-version", "instance-cpu-chart", "health-windows", "trace-sql-info", "trace-snapshot-info", "request-info", "action-charts", "apdex-series", "external-traces", "error-smart-actions", "error-smart-exceptions", "instance-agent-check", "health-level-statistics", "trace-logs", "error-traces", "trace-locate"):
        source_parser = source_sub.add_parser(name)
        _add_source_identity_args(source_parser)
        source_parser.add_argument("--time-context", required=True)
        if name == "error-traces":
            source_parser.add_argument("--error-name", required=True, help="Exact error signature name, e.g. HTTP ERROR CODE: 500")
        if name == "jvm-chart":
            source_parser.add_argument("--chart", choices=["heap", "gc", "threads", "session"], required=True)
        if name == "action-charts":
            source_parser.add_argument("--chart", choices=["request_trace_type", "response_time_breakdown", "throughput_diagram"], required=True)
    for name in ("alarm-rules", "alarm-config-catalog", "apm-profiles", "alarm-summary"):
        source_parser = source_sub.add_parser(name)
        source_parser.add_argument("--time-context", required=True)
        if name == "alarm-summary":
            source_parser.add_argument("--chart", choices=["trigger", "count"], required=True)
    recent_requests = source_sub.add_parser("recent-requests")
    _add_source_identity_args(recent_requests)
    recent_requests.add_argument("--time-context", required=True)
    recent_requests.add_argument("--ranking", choices=["response", "error", "throughput"], default="response")

    args = parser.parse_args(argv)
    if args.command in {"collect", "investigate"} or (
        args.command == "source" and hasattr(args, "source_run_id")
    ):
        _normalize_source_identity(parser, args)
    if args.command == "depth":
        data_root = None
        if args.depth_command in {"evidence-compile", "system-model-compile"}:
            data_root = load_config(args.config, data_root=args.data_root).data_root
        try:
            result = _run_depth_command(args, data_root=data_root)
            if args.depth_command in DEPRECATED_DEPTH_COMMANDS:
                result["deprecation"] = {
                    "status": "DEPRECATED_COMPATIBILITY_ENTRY",
                    "replacement": DEPRECATED_DEPTH_COMMANDS[args.depth_command],
                    "removal_target": "v2",
                }
        except (CompositionError, SystemModelError) as exc:
            result = {"schema_version": 1, "command": f"depth {args.depth_command}", "status": "BLOCKED", "reason_code": exc.code, "message": str(exc), "actual_request_count": 0}
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
        return 0
    config = load_config(args.config, data_root=args.data_root)
    if args.command in {"status", "run", "item", "can"}:
        try:
            if args.command == "status":
                result = local_status(config)
            elif args.command == "run" and args.run_command == "recent":
                result = recent_runs(
                    config.data_root,
                    limit=args.limit,
                    run_type=args.run_type,
                    status=args.status,
                    since=args.since,
                )
            elif args.command == "run":
                result = show_run(config.data_root, args.run_id, item_preview=args.item_preview)
            elif args.command == "item":
                result = show_item(config.data_root, args.typed_ref)
            else:
                result = can_item(config.data_root, args.typed_ref)
        except LocalNavigationError as exc:
            result = {
                "schema_version": 1,
                "command": "item show" if args.command == "item" else args.command if args.command != "run" else f"run {args.run_command}",
                "status": "LOCAL_ERROR",
                "reason_code": exc.reason_code,
                "message": str(exc),
                "actual_request_count": 0,
            }
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
        return 0
    if args.command == "inspect":
        try:
            run_path = safe_run_path(config.data_root, args.run_id)
            if args.mode == "all":
                result = _inspect_candidates_result(
                    inspect_candidates_all(run_path), mode=args.mode, run_id=args.run_id
                )
            elif args.mode == "top":
                result = _inspect_candidates_result(
                    inspect_candidates_top(run_path, metric=args.metric, limit=args.limit),
                    mode=args.mode,
                    run_id=args.run_id,
                )
            elif args.mode == "filter":
                result = _inspect_candidates_result(
                    inspect_candidates_filter(run_path, metric=args.metric, operator=args.operator, value=args.value),
                    mode=args.mode,
                    run_id=args.run_id,
                )
            else:
                if not args.name:
                    raise ValueError("candidate name is required")
                artifact = load_candidates_artifact(run_path)
                matched = match_candidates(artifact, run_id=args.run_id, name=args.name, application=args.application, route_fragment=args.route_fragment, request_type=args.request_type)
                result = _inspect_match_result(
                    matched, artifact=artifact, run_id=args.run_id
                )
        except ValueError as exc:
            result = {"schema_version": 2, "command": f"inspect candidates {args.mode}", "status": "LOCAL_ERROR", "reason_code": getattr(exc, "reason_code", _inspect_reason_code(str(exc))), "message": str(exc), "actual_request_count": 0}
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
        return 0
    store = RunStore(config.data_root)
    store.freeze_stale_inflight()
    if args.command == "discover":
        result = run_discover(store=store, config=config, query=args.query)
    elif args.command == "collect":
        if args.plan_only:
            result = plan_collect(store, args.source_run_id, args.source_item_ref, args.time_context)
        else:
            result = run_collect(
                store=store,
                config=config,
                source_run_id=args.source_run_id,
                source_item_ref=args.source_item_ref,
                time_context_value=args.time_context,
            )
    elif args.command == "investigate":
        result = run_investigate(
            store=store,
            config=config,
            source_run_id=args.source_run_id,
            source_item_ref=args.source_item_ref,
            action=args.action,
        )
    elif args.command == "source":
        result = run_source_capability(
            store=store,
            config=config,
            capability=_source_capability_name(args.source_command),
            source_run_id=getattr(args, "source_run_id", None),
            source_item_ref=getattr(args, "source_item_ref", None),
            time_context_value=args.time_context,
            ranking=getattr(args, "ranking", "response"),
            event_type=getattr(args, "event_type", "1,4,7"),
            chart=getattr(args, "chart", "heap"),
            error_name=getattr(args, "error_name", None),
        )
    else:
        result = export_sanitized_run(store, args.run_id, args.output)
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0


def _inspect_reason_code(message: str) -> str:
    if message.startswith("unavailable metric:"):
        return "UNAVAILABLE_METRIC"
    if message.startswith("unsupported metric:"):
        return "UNSUPPORTED_METRIC"
    if message.startswith("unsupported operator:"):
        return "UNSUPPORTED_OPERATOR"
    return "LOCAL_INSPECT_ERROR"


def _add_source_identity_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--from", dest="typed_ref")
    parser.add_argument("--source-run-id", help=argparse.SUPPRESS)
    parser.add_argument("--source-item-ref", help=argparse.SUPPRESS)


def _normalize_source_identity(parser: argparse.ArgumentParser, args) -> None:
    typed_ref = getattr(args, "typed_ref", None)
    source_run_id = getattr(args, "source_run_id", None)
    source_item_ref = getattr(args, "source_item_ref", None)
    if typed_ref and (source_run_id or source_item_ref):
        parser.error("--from cannot be combined with --source-run-id or --source-item-ref")
    if typed_ref:
        try:
            ref = EvidenceRef.parse(typed_ref)
        except EvidenceRefError as exc:
            parser.error(str(exc))
        args.source_run_id = ref.run_id
        args.source_item_ref = ref.item_ref
        return
    if not source_run_id or not source_item_ref:
        parser.error("provide --from or both --source-run-id and --source-item-ref")


def _source_capability_name(command_name: str) -> str:
    return runtime_source_capability(command_name)


def _run_depth_command(args, *, data_root=None) -> dict:
    if args.depth_command == "promotion-matrix":
        return {"schema_version": 1, "command": "depth promotion-matrix", "status": "SUCCESS", "actual_request_count": 0, "capabilities": promotion_matrix()}
    if args.depth_command == "trace-url":
        return {
            "schema_version": 1,
            "command": "depth trace-url",
            "status": "SUCCESS",
            "actual_request_count": 0,
            "trace_detail_url": build_trace_detail_url(
                trace_id=args.trace_id,
                biz_system_id=args.biz_system_id,
                application_id=args.application_id,
                action_guid=args.action_guid,
                time_period=args.time_period,
                end_time=args.end_time,
                tab=args.tab,
                host=args.host,
            ),
        }
    if args.depth_command == "trace-candidates":
        rows = adapt_evidence(_read_json(args.input), "candidate_items")
        items = trace_candidates_from_rows(rows, scope=json.loads(args.scope), source=json.loads(args.source), time_window=json.loads(args.time_window))
        return {"schema_version": 1, "command": "depth trace-candidates", "status": "SUCCESS", "actual_request_count": 0, "candidate_count": len(items), "items": items}
    if args.depth_command == "select-trace":
        selected = select_trace(_items_from_json(_read_json(args.input)), strategy=args.strategy, trace_id=args.trace_id)
        return {"schema_version": 1, "command": "depth select-trace", "status": "SUCCESS", "actual_request_count": 0, "selected": selected}
    if args.depth_command == "narrow-window":
        windows = adapt_evidence(_read_json(args.input), "performance_windows")
        result = adaptive_window_narrow(windows, signal=args.signal, min_window_minutes=args.min_window_minutes, max_steps=args.max_steps, request_budget=args.request_budget)
        return {"schema_version": 1, "command": "depth narrow-window", "status": result["status"], "actual_request_count": 0, "result": result}
    if args.depth_command == "triage-path":
        return {"schema_version": 1, "command": "depth triage-path", "status": "SUCCESS", "actual_request_count": 0, "classification": classify_request_path(args.path)}
    if args.depth_command == "locate-peak":
        windows = adapt_evidence(_read_json(args.input), "performance_windows")
        result = locate_peak(windows=windows, metric_semantic_status=args.metric_semantic_status, candidates=[], request_budget=args.request_budget)
        return {"schema_version": 1, "command": "depth locate-peak", "status": result["status"], "actual_request_count": 0, "result": result}
    if args.depth_command == "cluster-errors":
        events = adapt_evidence(_read_json(args.input), "error_events")
        return {"schema_version": 1, "command": "depth cluster-errors", "status": "SUCCESS", "actual_request_count": 0, "clusters": cluster_error_signatures(events)}
    if args.depth_command == "compare-windows":
        return {"schema_version": 1, "command": "depth compare-windows", "status": "SUCCESS", "actual_request_count": 0, "comparison": compare_windows(before=_read_json(args.before), incident=_read_json(args.incident))}
    if args.depth_command == "diff-call-trees":
        baseline = adapt_evidence(_read_json(args.baseline), "call_tree")
        abnormal = adapt_evidence(_read_json(args.abnormal), "call_tree")
        return {"schema_version": 1, "command": "depth diff-call-trees", "status": "SUCCESS", "actual_request_count": 0, "diff": diff_call_trees(baseline, abnormal)}
    if args.depth_command == "analyze-external":
        return {"schema_version": 1, "command": "depth analyze-external", "status": "SUCCESS", "actual_request_count": 0, "analysis": analyze_external_dependencies(_read_json(args.input))}
    if args.depth_command == "workflow-plan":
        plan = workflow_plan(args.workflow, source=_read_json(args.source), max_live_requests=args.max_live_requests)
        return {"schema_version": 1, "command": "depth workflow-plan", "status": plan["status"], "actual_request_count": 0, "plan": plan}
    if args.depth_command == "trace-sample-assess":
        candidate = candidate_from_evidence(_read_json(args.candidate), args.candidate_item_ref)
        assessment = assess_trace_sample(candidate, _read_json(args.trace), alarm_metric=args.alarm_metric)
        return {"schema_version": 1, "command": "depth trace-sample-assess", "status": "SUCCESS", "actual_request_count": 0, "assessment": assessment}
    if args.depth_command == "evidence-compile":
        if data_root is None:
            raise CompositionError("INVALID_INVESTIGATION_MANIFEST", "data root is required")
        result = compile_evidence(args.manifest, data_root=data_root, output_dir=args.output_dir)
        result["actual_request_count"] = 0
        return result
    if args.depth_command == "evidence-validate":
        result = validate_compiled_dir(args.compiled_dir)
        return {**result, "command": "depth evidence-validate", "actual_request_count": 0}
    if args.depth_command == "system-model-compile":
        if data_root is None:
            raise SystemModelError("INVALID_SYSTEM_MODEL_MANIFEST", "data root is required")
        return compile_system_model(args.manifest, data_root=data_root, output_dir=args.output_dir)
    if args.depth_command == "system-model-validate":
        return {**validate_system_model(args.compiled_dir), "command": "depth system-model-validate", "actual_request_count": 0}
    if args.depth_command == "system-model-diff":
        return {**diff_system_models(args.before, args.after), "command": "depth system-model-diff", "actual_request_count": 0}
    raise ValueError(f"unsupported depth command: {args.depth_command}")


def _read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _inspect_match_result(result, *, artifact, run_id):
    data = artifact.get("data") if isinstance(artifact, dict) else None
    items = data.get("items") if isinstance(data, dict) else []
    by_ref = {
        item.get("item_ref"): item
        for item in items
        if isinstance(item, dict) and isinstance(item.get("item_ref"), str)
    }
    matches = []
    for match in result.get("matches", []):
        item = by_ref.get(match.get("item_ref"), {})
        item_ref = match.get("item_ref")
        safe_match = {
            key: value
            for key, value in match.items()
            if key not in {"links", "navigation"}
        }
        matches.append({
            **safe_match,
            "ref": f"{run_id}/{item_ref}",
            "kind": item.get("kind") or item.get("item_type") or "candidate",
            "identity": item.get("wire_identity", {}),
            "display": display_for_item(item),
            "evidence_ref": "evidence/candidates.json",
            "navigation": navigation_for_item(item),
        })
    return sanitize_projection({
        **result,
        "schema_version": 2,
        "command": "inspect candidates match",
        "status": "SUCCESS",
        "source": {
            "run_id": run_id,
            "evidence_ref": "evidence/candidates.json",
            "kind": artifact.get("kind", "candidates"),
        },
        "matches": matches,
        "actual_request_count": 0,
    })


def _inspect_candidates_result(result, *, mode, run_id):
    items = result.get("items") if isinstance(result, dict) else None
    adapted_items = [
        _inspect_candidate_item(item, run_id=run_id)
        for item in items or []
        if isinstance(item, dict)
    ]
    return sanitize_projection({
        **result,
        "schema_version": 2,
        "command": f"inspect candidates {mode}",
        "status": "SUCCESS",
        "source": {
            "run_id": run_id,
            "evidence_ref": "evidence/candidates.json",
            "kind": "candidates",
        },
        "items": adapted_items,
        "actual_request_count": 0,
    })


def _inspect_candidate_item(item, *, run_id):
    item_ref = item.get("item_ref")
    return {
        **{
            key: value
            for key, value in item.items()
            if key not in {"links", "navigation"}
        },
        "ref": f"{run_id}/{item_ref}",
        "kind": item.get("kind") or item.get("item_type") or "candidate",
        "identity": item.get("wire_identity", {}),
        "display": display_for_item(item),
        "evidence_ref": "evidence/candidates.json",
        "navigation": navigation_for_item(item),
    }


def _items_from_json(data):
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        nested = data.get("data", {})
        if isinstance(nested, dict) and isinstance(nested.get("items"), list):
            return nested["items"]
        if isinstance(data.get("items"), list):
            return data["items"]
    raise ValueError("input JSON must be an item list or contain data.items")
