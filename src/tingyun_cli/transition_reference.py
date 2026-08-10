from __future__ import annotations

from typing import Iterable

from .transitions import (
    TRANSITION_CONTRACT_VERSION,
    TransitionSpec,
    item_kind_policies,
    transition_specs,
)


def render_transition_reference() -> str:
    lines = [
        "# Runtime Transition Reference",
        "",
        "This file is generated from the plain-Python Runtime Registry. Do not edit it by hand.",
        f"Transition contract version: `{TRANSITION_CONTRACT_VERSION}`.",
        "",
        "`AVAILABLE` means executable under the current Runtime contract; it is not a recommendation.",
        "Every canonical invocation uses one strict `--from <run/item>` reference.",
        "",
        "## Evidence kind policies",
        "",
        "| Evidence kind | Policy |",
        "| --- | --- |",
    ]
    for kind, policy in sorted(item_kind_policies().items()):
        lines.append(f"| `{kind}` | `{policy}` |")
    lines.extend(
        [
            "",
            "## Transition contracts",
            "",
            "| Consumes | Transition | Surface | Invocation | Required identity | Required parameters | Budget | Predicate |",
            "| --- | --- | --- | --- | --- | --- | ---: | --- |",
        ]
    )
    for spec in sorted(transition_specs(), key=lambda row: (row.consumes_kind, row.transition_id)):
        lines.append(_transition_row(spec))
    lines.extend(
        [
            "",
            "Blocked transitions use the same contract and add a stable `reason_code` plus exact missing identity fields.",
            "Legacy persisted `available_actions`, `action_contracts`, and `action_blockers` remain readable compatibility data; views and execution derive current truth from this Registry.",
            "",
        ]
    )
    return "\n".join(lines)


def _transition_row(spec: TransitionSpec) -> str:
    invocation = spec.command
    if spec.action:
        invocation += f" --action {spec.action}"
    if spec.capability:
        invocation += f" {spec.capability}"
    invocation += " --from <run/item>"
    return "| {} | {} | {} | {} | {} | {} | {} | {} |".format(
        _code(spec.consumes_kind),
        _code(spec.transition_id),
        _code(spec.surface),
        _code(invocation),
        _codes(spec.required_identity),
        _codes(spec.required_parameters),
        spec.logical_request_budget,
        _code(spec.predicate or "none"),
    )


def _codes(values: Iterable[str]) -> str:
    rendered = ", ".join(_code(value) for value in values)
    return rendered or "none"


def _code(value: str) -> str:
    return f"`{value}`"
