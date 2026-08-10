from pathlib import Path

from tingyun_cli.transition_reference import render_transition_reference


def test_committed_transition_reference_is_generated_from_registry():
    root = Path(__file__).resolve().parents[1]
    reference = root / "docs" / "reference" / "transitions.md"

    assert reference.read_text(encoding="utf-8") == render_transition_reference()
