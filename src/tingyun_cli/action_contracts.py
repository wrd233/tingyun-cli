from __future__ import annotations

from typing import Any, Dict, Mapping, Optional

from .transitions import evaluate_item_transitions


def action_contracts_for_item(
    item: Mapping[str, Any], *, source_run_id: Optional[str] = None
) -> Dict[str, Any]:
    """Adapt the current Transition projection to legacy serialized action fields."""
    run_id = source_run_id or item.get("source_run_id")
    item_ref = item.get("item_ref")
    if not run_id or not item_ref:
        return {
            "available_actions": [],
            "action_contracts": [],
            "action_blockers": [],
        }
    ref = f"{run_id}/{item_ref}"
    projection = evaluate_item_transitions(item, ref)
    available = [_legacy_contract(row) for row in projection["transitions"]]
    blocked = [_legacy_contract(row) for row in projection["blocked_transitions"]]
    return {
        "available_actions": [row["action"] for row in available],
        "action_contracts": available,
        "action_blockers": blocked,
    }


def apply_action_contracts(
    item: Dict[str, Any], *, source_run_id: Optional[str] = None
) -> Dict[str, Any]:
    """Keep legacy Evidence fields readable while deriving new writes from one registry."""
    contracts = action_contracts_for_item(item, source_run_id=source_run_id)
    if contracts["available_actions"]:
        item["available_actions"] = contracts["available_actions"]
    else:
        item.pop("available_actions", None)
    item["action_contracts"] = contracts["action_contracts"]
    item["action_blockers"] = contracts["action_blockers"]
    return item


def _legacy_contract(transition: Mapping[str, Any]) -> Dict[str, Any]:
    invocation = transition.get("invocation")
    invocation = dict(invocation) if isinstance(invocation, Mapping) else {}
    cli = {key: invocation[key] for key in ("command", "action", "capability") if key in invocation}
    contract: Dict[str, Any] = {
        "action": transition.get("transition_id"),
        "surface": transition.get("surface"),
        "status": transition.get("status"),
        "logical_request_budget": transition.get("logical_request_budget"),
        "required_parameters": list(transition.get("required_parameters") or []),
        "cli": cli,
        "input": dict(invocation.get("input") or {}),
    }
    for key in ("reason_code", "missing_identity_fields"):
        if key in transition:
            contract[key] = transition[key]
    return contract
