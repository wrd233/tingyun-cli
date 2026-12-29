"""Deterministic local governance analysis over explicit finalized Runs only."""
from collections import Counter, defaultdict
import json
import re
from pathlib import Path

from . import evidence_composition as composition
from .config_sources import CONFIG_ROUTES, IDENTITIES, valid_identity
from .item_catalog import ItemCatalogError, artifact_declarations, artifact_items, declared_artifact_path
from .local_analytics import (
    LocalAnalyticsError, MAX_ANALYZE_ARTIFACTS, _BoundedReader,
    _check_output_budget, _error_response, parse_run_ids,
)
from .normalize_config import redact_config
from .privacy import scrub
from .refs import EvidenceRef
from .system_model import compile_loaded_model


def _load(root, ids):
    reader = _BoundedReader(root)
    manifests, artifacts, items = {}, [], {}
    runs = Path(root) / "runs"
    if runs.is_symlink():
        raise LocalAnalyticsError("REF_UNAVAILABLE")
    for run in sorted(ids):
        base = runs / EvidenceRef(run, "item").run_id
        if base.is_symlink():
            raise LocalAnalyticsError("REF_UNAVAILABLE")
        manifest = reader._read_json(base / "manifest.json")
        declarations = artifact_declarations(manifest)
        if (manifest.get("run_id") != run or manifest.get("overall") not in
                ("SUCCESS", "PARTIAL", "EMPTY", "FAILED", "BLOCKED", "INTERRUPTED")
                or declarations != manifest.get("artifacts")):
            raise LocalAnalyticsError("REF_UNAVAILABLE")
        manifests[run] = manifest
        if len(artifacts) + len(declarations) > MAX_ANALYZE_ARTIFACTS:
            raise LocalAnalyticsError("INPUT_BUDGET")
        for decl in declarations:
            rel = Path(decl["path"])
            if (len(rel.parts) != 2 or rel.parts[0] != "evidence" or rel.suffix != ".json"
                    or (base / "evidence").is_symlink() or (base / rel).is_symlink()):
                raise LocalAnalyticsError("REF_UNAVAILABLE")
            art = reader._read_json(declared_artifact_path(base, decl))
            if art.get("status") != decl["status"] or art.get("kind") != decl["kind"]:
                raise LocalAnalyticsError("REF_UNAVAILABLE")
            artifacts.append((run, decl["path"], art))
            if art["status"] == "SUCCESS":
                for item in artifact_items(art):
                    ref = str(EvidenceRef(run, item["item_ref"]))
                    if ref in items:
                        raise LocalAnalyticsError("REF_UNAVAILABLE")
                    items[ref] = (item, art)
    return manifests, artifacts, items


def analyze_config(root, options):
    name = options["analysis"]
    try:
        if name == "diff_app_configs":
            if set(options) != {"analysis", "before", "incident"}:
                raise ValueError
            refs = [options["before"], options["incident"]]
            ids = {EvidenceRef.parse(ref).run_id for ref in refs}
        else:
            if set(options) != {"analysis", "run_ids"}:
                raise ValueError
            ids = parse_run_ids(options["run_ids"])
        manifests, artifacts, items = _load(root, ids)
        if name == "diff_app_configs":
            result = _diff([items[ref] for ref in refs])
            result["source_refs"] = refs
        elif name == "evidence_readiness":
            result = _readiness(root, manifests, artifacts, items)
        else:
            result = _audit(artifacts, items)
        return _check_output_budget(dict(schema_version=2, command="analyze", analysis=name,
                                         status="SUCCESS", actual_request_count=0, **result), name)
    except LocalAnalyticsError as exc:
        return _error_response(name, exc.reason_code)
    except (ItemCatalogError, OSError, KeyError, TypeError, ValueError, AttributeError,
            RecursionError, OverflowError, IndexError):
        return _error_response(name, "REF_UNAVAILABLE")


def analyze_audit_observability_config(data_root, *, run_ids):
    return analyze_config(data_root, dict(analysis="audit_observability_config", run_ids=run_ids))


def analyze_evidence_readiness(data_root, *, run_ids):
    return analyze_config(data_root, dict(analysis="evidence_readiness", run_ids=run_ids))


def analyze_diff_app_configs(data_root, *, before_ref, incident_ref):
    return analyze_config(data_root, dict(analysis="diff_app_configs", before=before_ref, incident=incident_ref))


def _variant(item, art):
    return (art.get("source") or {}).get("variant") or (item.get("source") or {}).get("variant")


def _scope(item):
    wire = item.get("wire_identity") or {}
    return tuple(str(wire.get(k) or "") for k in ("bizSystemId", "applicationId", "instanceId"))


def _facts(item):
    return redact_config(scrub(item["attributes"]))


def _canonical(value):
    return json.dumps(value, sort_keys=True, allow_nan=False, ensure_ascii=False)


def _flatten(obj, prefix=""):
    for key, value in sorted(obj.items()):
        path = prefix + key
        if isinstance(value, dict) and value and "configured" not in value:
            yield from _flatten(value, path + ".")
            continue
        if key.lower().endswith(("ignoredexceptionclasses", "ignoredstatuscodes", "ignoredparams")) and isinstance(value, str):
            value = re.split(r"[,;\s]+", value.strip()) if value.strip() else []
        if isinstance(value, list) and (key == "entries" or key.lower().endswith(
                ("ignoredexceptionclasses", "ignoredstatuscodes", "ignoredparams"))):
            unique = {_canonical(v): v for v in value}
            value = [unique[k] for k in sorted(unique)]
        yield path, value


def _impact(kind, path):
    switches = r"(?:trace|monitoring|stack|slowcalltree|hotspot|log|error|sql|collector|snapshot|resource).*enable"
    if kind == "error_config" or re.search(r"ignored(Exception|Status|Param)|" + switches, path, re.I):
        return "HIGH"
    if kind == "data_items" or re.search(r"threshold|sampl|itemdata|dataitem|interval|period", path, re.I):
        return "MEDIUM"
    return "LOW"


def _diff(pair):
    (left, a), (right, b) = pair
    kind, mode = a["kind"], _variant(left, a)
    x, y = _scope(left), _scope(right)
    if (kind not in ("collection_settings", "app_settings", "error_config", "data_items")
            or b["kind"] != kind or mode != _variant(right, b) or x[0] != y[0]
            or x[2] != y[2] or (x[1] != y[1] and not (x[0] and x[1] and y[1] and not x[2]))
            or any((a.get("source") or {}).get(k) != (b.get("source") or {}).get(k)
                   for k in ("page", "page_size", "agent_language_id", "scope"))):
        raise LocalAnalyticsError("INCOMPARABLE")
    if kind == "app_settings":
        scopes = [("bizSystemId", "applicationId")]
    else:
        route = CONFIG_ROUTES[kind].get(mode)
        if not route:
            raise LocalAnalyticsError("INCOMPARABLE")
        scopes = [IDENTITIES[p] for p in route.parents]
    for item, art in pair:
        wire = item.get("wire_identity") or {}
        scope_keys = tuple(k for k in ("bizSystemId", "applicationId", "instanceId") if wire.get(k) is not None)
        if (scope_keys not in scopes or not all(valid_identity(k, wire[k]) for k in scope_keys)
                or any(str(wire.get(k)) != str(v) for k, v in (art.get("source") or {}).get("bound_identity", {}).items())
                or any(str(wire[k]) != str(item["attributes"].get(k, wire[k])) for k in scope_keys)):
            raise LocalAnalyticsError("INCOMPARABLE")
    before, after = [dict(_flatten(_facts(i))) for i in (left, right)]
    groups = {level: [] for level in ("HIGH", "MEDIUM", "LOW")}
    for path in sorted(before.keys() | after.keys()):
        if path in before and path in after and _canonical(before[path]) == _canonical(after[path]):
            continue
        row = dict(field=path)
        if path in before:
            row["before"] = before[path]
        if path in after:
            row["incident"] = after[path]
        if (isinstance(before.get(path), list) and isinstance(after.get(path), list)
                and (path == "entries" or "ignored" in path.lower())):
            old, new = ({_canonical(v): v for v in d[path]} for d in (before, after))
            row = dict(field=path, added=[new[k] for k in sorted(new.keys() - old.keys())],
                       removed=[old[k] for k in sorted(old.keys() - new.keys())])
        groups[_impact(kind, path)].append(row)
    return dict(comparison="CROSS_APPLICATION" if x != y else "SAME_SCOPE", diagnostic_impact=groups,
                summary={k: len(v) for k, v in groups.items()}, coverage="OBSERVED_FIELDS_ONLY")


_SIGNALS = {
    "monitoringEnabled": "MONITORING_DISABLED", "traceEnabled": "EMPTY_TRACE",
    "exceptionStackEnabled": "EMPTY_STACK_DATA", "slowCalltreeEnabled": "EMPTY_CALL_TREE",
    "hotspotEnabled": "EMPTY_HOTSPOT", "logTraceEnabled": "EMPTY_TRACE_LOGS",
    "obfuscatedSqlEnabled": "SQL_MASKED", "errorCollectorEnabled": "ERROR_SUPPRESSED",
    "errorCollectorEnable": "ERROR_SUPPRESSED", "errorCollectorStackEnable": "EMPTY_STACK_DATA",
}
_OFF = (0, "0", "false", "OFF", "DISABLED")
_ON = (1, "1", "true", "ON", "ENABLED")


def _suppression(obj, mode):
    for key, val in obj.items():
        if isinstance(val, list):
            for entry in val:
                if isinstance(entry, dict):
                    yield from _suppression(entry, mode)
            if key not in ("ignoredStatusCodes", "ignoredExceptionClasses", "ignoredParams"):
                continue
        if key == "ignoredExceptionClasses" or (mode == "ignore-class" and key in ("className", "matchValue", "content", "name", "exceptionClass")):
            if re.search(r"(?<!\w)(?:RuntimeException|Exception|Throwable)(?!\w)|^\.?\*$", str(val)):
                yield key
        if key == "ignoredStatusCodes" or (mode == "codes" and key in ("code", "statusCode", "matchValue", "content")):
            if re.search(r"(?<!\d)5[0-9xX*]{2}(?!\d)", str(val)):
                yield key
        if key == "ignoredParams" and re.search(r"(?:^|[,;\s])\.?\*(?:$|[,;\s])", str(val)):
            yield key
    if mode == "codes" and str(obj.get("rangeFrom")).isdigit():
        lo = int(obj["rangeFrom"])
        if lo <= 599 and int(obj.get("rangeTo") or lo) >= 500:
            yield "rangeFrom"


def _audit(artifacts, items):
    accepted = {"collection_settings", "data_items", "error_config", "alarm_rules", "app_settings",
                "alarm_delivery", "anomaly_policies"}
    if not artifacts or any(a["kind"] not in accepted for _, _, a in artifacts):
        raise LocalAnalyticsError("INCOMPARABLE")
    findings, signals = [], defaultdict(set)
    settings, policies, inventory = [], [], defaultdict(list)
    disabled_items = 0
    empty = {a["source"]["variant"]: run for run, _, a in artifacts
             if a["kind"] == "alarm_delivery" and a["status"] == "EMPTY" and a["source"].get("page", 1) == 1
             and not a["data"].get("totalElements")}

    def flag(level, code, field, refs, signal=None):
        if len(findings) >= 256:
            raise LocalAnalyticsError("INPUT_BUDGET")
        findings.append(dict(severity=level, code=code, field=field, evidence_refs=refs))
        if signal:
            signals[signal].update(refs)

    for ref, (item, art) in sorted(items.items()):
        attrs, mode = _facts(item), _variant(item, art)
        if art["kind"] in ("collection_settings", "app_settings", "error_config"):
            settings.append((ref, _scope(item), attrs))
            for key in sorted(set(_suppression(attrs, mode))):
                flag("HIGH", "BROAD_IGNORE", key, [ref], "ERROR_SUPPRESSED")
        if art["kind"] == "data_items":
            entries = attrs.get("entries", [])
            off = sum(mode in ("app-off", "biz-off") or row.get("enable") in _OFF for row in entries)
            if off:
                disabled_items += off
                flag("MEDIUM", "DATA_ITEMS_DISABLED", "entries", [ref], "EMPTY_DATA_ITEMS")
        if art["kind"] == "alarm_rules" or mode == "response-policies":
            if attrs.get("status", attrs.get("enabled")) in _ON:
                policies.append((ref, attrs))
        elif art["kind"] == "alarm_delivery":
            inventory[mode].append((ref, attrs))
    for ref, scope, attrs in settings:
        for key, tag in _SIGNALS.items():
            masked = key == "obfuscatedSqlEnabled"
            if attrs.get(key) not in (_ON if masked else _OFF):
                continue
            flag("LOW" if masked else "HIGH", tag, key, [ref], tag)
            if masked:
                continue
            inherited = [attrs.get(p + key[0].upper() + key[1:]) for p in ("global", "system", "application")]
            inherited.append((attrs.get("upSetting") or {}).get(key))
            parents = [r for r, ids, other in settings if ids != scope and other.get(key) in _ON
                       and all(not val or val == scope[n] for n, val in enumerate(ids))]
            if parents or any(v in _ON for v in inherited):
                flag("HIGH", "LAYER_OVERRIDE", key, [ref, *parents], tag)
        for key, test, tag in (("samplingRate", lambda n: 0 <= n < 1, "LOW_SAMPLING"),
                               ("slowCalltreeThreshold", lambda n: n >= 10000, "HIGH_SLOW_THRESHOLD")):
            value = attrs.get(key)
            if isinstance(value, (int, float, str)) and re.fullmatch(r"\d+(?:\.\d+)?", str(value)) and test(float(value)):
                flag("MEDIUM", tag, key, [ref], "EMPTY_TRACE" if key == "samplingRate" else "EMPTY_CALL_TREE")
    gaps = _delivery(policies, inventory, empty, flag)
    counts = Counter(row["severity"] for row in findings)
    findings.sort(key=lambda row: (("HIGH", "MEDIUM", "LOW").index(row["severity"]), row["code"], row["evidence_refs"]))
    result = dict(findings=findings, summary={k: counts[k] for k in ("HIGH", "MEDIUM", "LOW")},
                  explains_empty_signals={k: sorted(v) for k, v in signals.items()},
                  disabled_data_items=disabled_items, delivery_gaps=sorted(gaps),
                  unusable_artifacts=sum(a["status"] not in ("SUCCESS", "EMPTY") for _, _, a in artifacts),
                  thresholds={"samplingRate_below": 1, "slowCalltreeThreshold_at_least": 10000})
    return result


def _restricted_hours(row):
    week = str(row.get("weekEnable", "1111111"))
    return (str(row.get("hourBegin", 0)) != "0" or str(row.get("hourEnd", 24)) != "24"
            or str(row.get("minuteBegin", 0)) != "0"
            or (re.fullmatch("[01]{7}", week) and "0" in week))


def _linked_values(obj, keys):
    # Only typed fields count. Free-text notification descriptions do not prove a link.
    if isinstance(obj, dict):
        for key, value in obj.items():
            if key in keys and value is not None:
                yield value
            elif isinstance(value, (list, dict)):
                yield from _linked_values(value, keys)
    elif isinstance(obj, list):
        for row in obj:
            yield from _linked_values(row, keys)


def _delivery_risk(mode, row):
    disabled = row.get("status", row.get("enabled")) in _OFF or row.get("notificationStatus") in _OFF
    if mode == "push-channels" and disabled:
        return "DISABLED_PUSH_CHANNEL"
    if mode == "notify-templates" and disabled:
        return "DISABLED_TEMPLATE"
    if mode == "recipient-groups" and row.get("recipientNumber") in (0, "0"):
        return "EMPTY_RECIPIENT_GROUP"
    if mode == "worktimes" and (disabled or _restricted_hours(row)):
        return "WORKTIME_GAP"
    return None


def _delivery(policies, inventory, empty, flag):
    gaps = set()
    links = {
        "push-channels": ("pushId", "pushIds", "channelId", "channelIds", "pushChannelId", "pushChannelIds"),
        "recipient-groups": ("recipientGroupId", "recipientGroupIds", "groupIds"),
        "notify-templates": ("templateId", "templateIds", "notifyTemplateId", "notificationTemplateId"),
        "worktimes": ("workTimeId", "workTimeIds"),
    }
    for mode, keys in links.items():
        by_id = defaultdict(list)
        for ref, row in inventory[mode]:
            if row.get("id") is not None:
                by_id[str(row["id"])].append((ref, row))
        if mode == "push-channels":
            for ref, row in inventory["push-summary"]:
                if row.get("pushId") is not None:
                    by_id[str(row["pushId"])].append((ref, row))
        linked, incomplete = set(), False
        for policy, attrs in policies:
            values = list(_linked_values(attrs, keys))
            ids = {str(v).strip() for val in values for v in (val if isinstance(val, list) else str(val).split(","))
                   if type(v) in (str, int) and str(v).strip()}
            if mode == "push-channels" and (mode in empty or (values and not ids)):
                flag("HIGH", "NO_PUSH_CHANNEL", mode, [policy] + ([empty[mode]] if mode in empty else []))
                continue
            if not ids or ids - by_id.keys():
                gaps.add(mode + "_link_unverified")
                incomplete |= not ids
            for key in sorted(ids & by_id.keys()):
                for ref, row in by_id[key]:
                    linked.add(ref)
                    risk = _delivery_risk(mode, row)
                    if risk:
                        flag("MEDIUM" if mode == "worktimes" else "HIGH", risk, mode, [policy, ref])
        # A template name in free text is insufficient evidence of a specific broken policy.
        if incomplete:
            for rows in by_id.values():
                for ref, row in rows:
                    risk = _delivery_risk(mode, row)
                    if risk and ref not in linked:
                        flag("LOW", "UNLINKED_" + risk, mode, [ref])
    return gaps


def _raw_backed(root, run, art):
    """Check reference existence only. Never decode Raw payloads or follow links."""
    base = Path(root) / "runs" / run / "raw"
    refs = set(art.get("derived_from") or [])
    for item in artifact_items(art):
        refs.update(item.get("source_refs") or [])
    if not refs or base.is_symlink():
        return False
    for value in refs:
        if not isinstance(value, str) or not re.fullmatch(r"raw/[A-Za-z0-9][A-Za-z0-9_.-]*\.json", value):
            return False
        path = base / value[4:]
        if path.is_symlink() or not path.is_file():
            return False
    return True


def _source_ref(manifest):
    parent = manifest.get("source") or {}
    if parent.get("run_id") and parent.get("item_ref"):
        return str(EvidenceRef(parent["run_id"], parent["item_ref"]))
    return None


def _trace_matches(manifest, art, candidate, parent):
    binding = {"collect_run_id": parent.run_id, "item_ref": parent.item_ref}
    matches = composition.matching_trace_targets(binding, artifact_items(art))
    if (composition.trace_target_check(binding, manifest)["status"] != "EXACT_TARGET" or
            len(matches) != 1 or len(artifact_items(art)) != 1):
        return False
    wire = matches[0].get("wire_identity") or {}
    expected = candidate.get("wire_identity") or {}
    return (bool(wire.get("traceId")) and all(expected.get(k) not in ("", None)
            and str(wire.get(k)) == str(expected[k]) for k in ("bizSystemId", "applicationId", "actionId")))


def _tree_matches(manifest, art, trace, parent):
    data = art["data"]
    source = data.get("source_item") or {}
    tree = data.get("call_tree") or {}
    wire = trace["wire_identity"]
    if (not composition.tree_sources_match(manifest["source"], source, parent.run_id)
            or source.get("item_ref") != parent.item_ref or not isinstance(tree, dict) or not tree):
        return False
    if str(tree.get("traceId", wire["traceId"])) != str(wire["traceId"]):
        return False
    for item in artifact_items(art):
        if str((item.get("wire_identity") or {}).get("traceId")) != str(wire["traceId"]):
            return False
    # A nodeMap may refer back to a subtree. Validate uniqueness before recursive extraction.
    nodes = tree.get("treeNode", tree)
    stack = [(n, 0) for n in (nodes if isinstance(nodes, list) else [nodes])]
    seen = set()
    while stack:
        node, depth = stack.pop()
        if not isinstance(node, dict) or depth > 128:
            return False
        key = str(node.get("id") or node.get("nodeId") or "")
        if not key or key in seen:
            return False
        seen.add(key)
        merged = {**node, **(tree.get("nodeMap") or {}).get(key, {})}
        stack.extend((child, depth + 1) for child in merged.get("child") or merged.get("children") or [])
    return bool(seen)


def _readiness(root, manifests, artifacts, items):
    gaps, verified, rejected = defaultdict(set), defaultdict(set), defaultdict(set)
    proofs = []
    backed, accepted = [], []
    candidates, traces, alarms, metrics, checked = set(), set(), set(), set(), set()
    for run, manifest in manifests.items():
        if not manifest["artifacts"]:
            gaps["NO_DECLARED_ARTIFACTS"].add(run)
    for record in artifacts:
        run, _, art = record
        if art["status"] not in ("SUCCESS", "EMPTY"):
            gaps["UNUSABLE_ARTIFACT"].add(run)
            continue
        # COLLECT identity is a copy of the parent evidence, not a separate HTTP observation.
        if art["kind"] == "identity" and not art.get("derived_from"):
            source = _source_ref(manifests[run])
            parent = items.get(source, ({}, {}))[0]
            if not parent or parent.get("wire_identity") != art["data"].get("wire_identity"):
                gaps["UNVERIFIED_COLLECT_PARENT"].add(run)
            continue
        if not _raw_backed(root, run, art):
            gaps["MISSING_RAW_EVIDENCE"].add(run)
            continue
        backed.append(record)
        if art["status"] != "SUCCESS":
            continue
        for item in artifact_items(art):
            ref = str(EvidenceRef(run, item["item_ref"]))
            if art["kind"] == "candidates":
                if item.get("source_run_id") != run or not manifests[run].get("time_context"):
                    gaps["INVALID_CANDIDATE_CONTEXT"].add(ref)
                    continue
                candidates.add(ref)
            if art["kind"] in ("alarm_events", "alarm_detail"):
                alarm = (item.get("wire_identity") or {}).get("alarmEventId")
                if alarm:
                    alarms.add(str(alarm))
            if art["kind"] in ("collection_settings", "app_settings") and "exceptionStackEnabled" in _facts(item):
                checked.add(_scope(item)[:2])
    backed_refs = {str(EvidenceRef(run, i["item_ref"])) for run, _, art in backed
                   if art["status"] == "SUCCESS" for i in artifact_items(art)}
    for run, path, art in sorted(backed, key=lambda row: {"trace": 1, "call_tree": 2, "trace_stack": 3}.get(row[2]["kind"], 0)):
        kind = art["kind"]
        source = _source_ref(manifests[run])
        parent = items[source][0] if source in backed_refs else {}
        if kind == "trace_stack" and art["status"] == "EMPTY":
            scope = _scope(parent)[:2]
            if (parent.get("kind") != "trace_tree_node" or not all(scope) or scope not in checked):
                gaps["EMPTY_STACK_CONFIG_UNCHECKED"].add(run)
        if not composition._artifact_status_usable(art):
            continue
        if kind == "trace":
            if source not in candidates or not _trace_matches(manifests[run], art, parent, EvidenceRef.parse(source)):
                rejected["candidate_to_trace"].add(run)
                continue
            proofs.append(dict(link="candidate_to_trace", source_ref=source, run_id=run))
            verified["candidate_to_trace"].add(source)
            traces.add(str(EvidenceRef(run, artifact_items(art)[0]["item_ref"])))
        if kind == "call_tree":
            if source not in traces or not _tree_matches(manifests[run], art, parent, EvidenceRef.parse(source)):
                rejected["trace_to_call_tree"].add(run)
                continue
            proofs.append(dict(link="trace_to_call_tree", source_ref=source, run_id=run))
            verified["trace_to_call_tree"].add(source)
        if kind == "alarm_metric_series":
            alarm = str((art.get("source") or {}).get("alarm_id") or "")
            if ((parent.get("kind") or parent.get("item_type")) == "alarm_detail"
                    and alarm in alarms and str((parent.get("wire_identity") or {}).get("alarmEventId")) == alarm
                    and artifact_items(art)):
                proofs.append(dict(link="alarm_to_metrics", source_ref=source, run_id=run))
                verified["alarm_to_metrics"].add(source)
                metrics.add(alarm)
            else:
                rejected["alarm_to_metrics"].add(run)
                continue
        accepted.append((run, path, art))
    gaps["CANDIDATE_WITHOUT_TRACE"].update(candidates - verified["candidate_to_trace"])
    gaps["TRACE_WITHOUT_CALL_TREE"].update(traces - verified["trace_to_call_tree"])
    gaps["ALARM_WITHOUT_METRICS"].update(alarms - metrics)
    snapshot, issues = compile_loaded_model(manifests, accepted)
    if not snapshot["entities"]:
        gaps["NO_VERIFIED_ENTITIES"].update(manifests)
    for issue in issues + snapshot["conflicts"]:
        gaps[issue["code"]].add("model")
    lineage = {}
    for link in ("candidate_to_trace", "trace_to_call_tree", "alarm_to_metrics"):
        if rejected[link]:
            gaps["BROKEN_" + link.upper()].update(rejected[link])
        lineage[link] = dict(verified=len(verified[link]), rejected=len(rejected[link]),
                             status="REJECTED" if rejected[link] else "VERIFIED" if verified[link] else "NOT_OBSERVED")
    missing = {code: len(values) for code, values in sorted(gaps.items()) if values}
    relations = Counter(r["relation_type"] for r in snapshot["relations"] if r["time_context"] or
                        r["time_semantics"] != "WINDOWED_RUNTIME_OBSERVATION")
    entities = Counter(e["entity_type"] for e in snapshot["entities"])
    return dict(readiness="PARTIAL" if missing else "READY", entity_count=sum(entities.values()),
                call_edge_count=relations["CALLS"], entity_types=dict(entities), relations=dict(relations),
                lineage=lineage, lineage_proofs=proofs, missing_evidence_gaps=list(missing), gap_counts=missing,
                coverage="EXPLICIT_RUNS_ONLY", run_count=len(manifests), artifact_count=len(artifacts))
