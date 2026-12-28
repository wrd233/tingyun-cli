"""Offline schema comparison. Reports contain field paths, never sample values."""
import argparse
import json
import re
from collections import defaultdict
from pathlib import Path

from .safety import ADVANCED_SOURCE_READ_ENDPOINTS, STABLE_READ_ENDPOINTS

READ = ADVANCED_SOURCE_READ_ENDPOINTS | STABLE_READ_ENDPOINTS
WRITE = re.compile(r"create|save|update|insert|remove|delete|disable|enable|modify|publish|submit|restart|acknowledge|^add|^set", re.I)


def walk(value, path="", indexed=False):
    if isinstance(value, dict):
        yield path, "object", None
        for k, v in value.items():
            yield from walk(v, (path + "." if path else "") + k, indexed)
    elif isinstance(value, list):
        yield path, "array", None
        for i, v in enumerate(value):
            yield from walk(v, path + (f"[{i}]" if indexed else "[]"), indexed)
    else:
        kind = {bool: "boolean", int: "integer", float: "number", str: "string", type(None): "null"}[type(value)]
        yield path, kind, value


def shape(obj):
    fields = defaultdict(set)
    for path, kind, _ in walk(obj):
        fields[path or "$"].add(kind)
    return fields


def changes(endpoint, req, res):
    differences = set()
    contract = endpoint.get("request", {})
    kinds = contract.get("body_kinds", {})
    if kinds and req["body_kind"] not in kinds:
        differences.add("body_kind")
    for key, where in (("query", "query_parameters"), ("request_body", "json_body_fields" if req["body_kind"] == "json" else "body_parameters"), ("response_body", "observed_fields")):
        rows = endpoint.get("response", {}).get(where, []) if key == "response_body" else contract.get(where, [])
        actual = shape((res if key == "response_body" else req)[key])
        expected = {r.get("path", r.get("name")): r.get("types", r.get("observed_types", []))
                    for r in rows if isinstance(r, dict)}
        for path, types in expected.items():
            if not path or "<" in path:
                continue
            if path not in actual:
                differences.add(f"{key}.{path} 缺失")
            elif types and actual[path] - set(types) - ({"integer"} if "number" in types else set()):
                differences.add(f"{key}.{path} 类型变化")
        for path in actual:
            if path != "$" and path not in expected and "." not in path and "[]" not in path:
                differences.add(f"{key}.{path} 新增")
    return differences


def report(folder, contracts):
    definitions = json.loads(contracts.read_text(encoding="utf-8"))["endpoints"]
    endpoints = {(e["method"], e["path"]): e for e in definitions}
    unknown, drift = defaultdict(set), defaultdict(set)
    writes, links, seen = set(), set(), {}
    for file in sorted(folder.glob("LIVE-*-request.json"), key=lambda f: int(f.name.split("-")[1])):
        req = json.loads(file.read_text(encoding="utf-8"))
        response_file = file.with_name(file.name.replace("-request", "-response"))
        res = json.loads(response_file.read_text(encoding="utf-8"))
        # Group by the complete origin-relative path, including unfamiliar API namespaces.
        path = req["path"]
        if not path.startswith("/") or path.startswith("//") or "?" in path or "#" in path:
            raise ValueError("expected origin-relative capture path without query or fragment")
        key = (req["method"].upper(), path)
        name = " ".join(key)
        ep = endpoints.get(key)
        if not ep:
            for prefix, obj in (("query", req["query"]), ("body", req["request_body"]), ("response", res["response_body"])):
                unknown[name].update(f"{prefix}.{p}={'/'.join(sorted(k))}" for p, k in shape(obj).items())
        else:
            differences = changes(ep, req, res)
            if differences:
                drift[name].update(differences)
        if ((ep and ep.get("access") == "WRITE") or key[0] in {"PUT", "DELETE", "PATCH"}
                or (key not in READ and (any(WRITE.search(seg) for seg in key[1].split("/"))
                    or (key[0] == "POST" and (not ep or ep.get("access") != "READ"))))):
            writes.add(name)
        for part in ("query", "request_body"):
            for path, _, value in walk(req[part], indexed=True):
                if str(value) in seen:
                    links.add(f"#{req['seq']} {part}.{path} ← {seen[str(value)]}")
        for path, _, value in walk(res["response_body"], indexed=True):
            if type(value) in (int, str) and str(value) not in ("", "0", "1", "<redacted>"):
                seen.setdefault(str(value), f"#{req['seq']} response_body.{path}")

    lines = ["# Capture Diff", "", "按 method + path 汇总。可选字段缺失和同值血缘需复核。报告不会修改 READ 白名单。"]
    for title, group in (("🆕 未收录", unknown), ("⚠️ 结构变化", drift), ("🛑 疑似 WRITE", writes), ("🔗 字段血缘线索", links)):
        lines.extend(["", "## " + title, ""])
        for name in sorted(group):
            detail = " · " + ", ".join(sorted(group[name])) if isinstance(group, dict) else ""
            lines.append("- `" + re.sub(r"[\x00-\x1f`]", "_", name + detail) + "`")
        if not group:
            lines.append("无")
    with (folder / "capture-diff.md").open("w", encoding="utf-8", newline="\n") as stream:
        stream.write("\n".join(lines) + "\n")
    return {"unknown": len(unknown), "drift": len(drift), "writes": len(writes)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument(
        "--contracts", type=Path,
        default=Path(__file__).resolve().parents[2] / "research" / "protocol" / "endpoint-contracts.yaml",
    )
    args = parser.parse_args()
    print(json.dumps(report(args.folder, args.contracts)))
