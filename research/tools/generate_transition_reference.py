#!/usr/bin/env python3
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from tingyun_cli.transition_reference import render_transition_reference


DEFAULT_OUTPUT = ROOT / "docs" / "reference" / "transitions.md"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Generate the Runtime Transition reference")
    parser.add_argument("--check", action="store_true", help="fail if the committed reference is stale")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args(argv)
    expected = render_transition_reference()
    if args.check:
        if not args.output.is_file() or args.output.read_text(encoding="utf-8") != expected:
            print(f"stale transition reference: {args.output}", file=sys.stderr)
            return 1
        print(f"transition reference is current: {args.output}")
        return 0
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(expected, encoding="utf-8")
    print(f"wrote {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
