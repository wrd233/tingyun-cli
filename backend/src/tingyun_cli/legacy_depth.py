"""Legacy heuristic entry points. Never used to authorize a transition."""
import json

from .evidence_adapter import adapt_evidence
from .narrowing import adaptive_window_narrow, locate_peak
from .selection import select_trace, trace_candidates_from_rows
from .triage import analyze_external_dependencies, classify_request_path, cluster_error_signatures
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


def run_legacy_depth(args, _read_json):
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
    if args.depth_command == "analyze-external":
        return {"schema_version": 1, "command": "depth analyze-external", "status": "SUCCESS", "actual_request_count": 0, "analysis": analyze_external_dependencies(_read_json(args.input))}
    if args.depth_command == "workflow-plan":
        plan = workflow_plan(args.workflow, source=_read_json(args.source), max_live_requests=args.max_live_requests)
        return {"schema_version": 1, "command": "depth workflow-plan", "status": plan["status"], "actual_request_count": 0, "plan": plan}
    raise ValueError("unknown legacy command")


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
