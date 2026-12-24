#!/usr/bin/env python3
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from tingyun_cli.runtime_sources import PAGED, ROUTES
from tingyun_cli.transitions import source_command_for_runtime_capability, transition_specs
from tingyun_cli.transition_reference import render_transition_reference


DEFAULT_OUTPUT = ROOT / "docs" / "reference" / "transitions.md"


def source_reference(path):
    marker = "<!-- runtime-source-table -->"
    prefix, _, suffix = path.read_text(encoding="utf-8").split(marker)
    lines = ["", "| 命令 | 来源 | 选项 |", "| --- | --- | --- |"]
    for kind, variants in ROUTES.items():
        command = source_command_for_runtime_capability(kind)
        sources = [spec.consumes_kind for spec in transition_specs() if spec.capability == command]
        if kind in ("deploy_hosts", "global_topo"):
            sources.insert(0, "无需来源")
        options = ""
        if kind in PAGED:
            options = "`--page` 1–20、`--page-size` 1–50，默认 1、10"
        if kind in ("db_sql_list", "db_connection_pool", "process_chart"):
            flag = "--mode" if kind == "db_sql_list" else "--chart"
            options = f"`{flag}` " + "、".join(variants)
        lines.append(f"| `{command}` | {', '.join(sources)} | {options} |")
    return prefix + marker + "\n".join(lines) + "\n" + marker + suffix


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Generate the Runtime Transition reference")
    parser.add_argument("--check", action="store_true", help="fail if the committed reference is stale")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args(argv)
    expected = render_transition_reference()
    if args.output == DEFAULT_OUTPUT:
        path = DEFAULT_OUTPUT.with_name("source-commands.md")
        reference = source_reference(path)
        if args.check and reference != path.read_text(encoding="utf-8"):
            print(f"stale source reference: {path}", file=sys.stderr)
            return 1
        if not args.check:
            path.write_text(reference, encoding="utf-8")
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
