"""Track B: synthetic responses and verified shapes, never a live tenant."""
import copy
import http.client
import json
import secrets
from pathlib import Path
from threading import Thread

import pytest

from tingyun_cli.commands import export_sanitized_run, run_source_capability
from tingyun_cli.config import Config
from tingyun_cli.config_sources import CONFIG_ROUTES, IDENTITIES, PROBLEM_PATH, config_route_endpoints
from tingyun_cli.gateway import Gateway
from tingyun_cli.http import HttpExecutor, UrlLibTransport
from tingyun_cli.local_analytics import CONFIG_ANALYSES, run_local_analysis
from tingyun_cli.local_navigation import show_item
from tingyun_cli.normalize_config import normalize_config
from tingyun_cli.privacy import scrub
from tingyun_cli.safety import assert_read_endpoint, assert_source_read_endpoint
from tingyun_cli.source_normalization import normalize_source
from tingyun_cli.storage import RunStore
from tingyun_cli.time_context import resolve_time_context
from tingyun_cli.transitions import evaluate_item_transitions, transition_policy_for_kind
from tingyun_cli.upstream_governor import UpstreamGovernor

ROOT = Path(__file__).parents[1]
FIXTURE = json.loads((ROOT / "tests/fixtures/capture_2026_12_29_mgmt_config/contracts.json").read_text())["contracts"]
LEDGER = json.loads((ROOT / "research/protocol/endpoint-contracts.yaml").read_text())["endpoints"]
DELTA = json.loads((ROOT / "research/protocol/deltas/v15-track-b.json").read_text())
TIME = "2026-12-29 14:00..2026-12-29 15:00"
WIRE = dict(bizSystemId=101, applicationId=201, instanceId=301, id=1, channelType="sample-str-1", problemId=42)
CASES = [(kind, mode) for kind, modes in CONFIG_ROUTES.items() for mode in modes]


def seed(root, run, kind, items, parent=None, status="SUCCESS", source=None, **extra):
    path = root / "runs" / run
    (path / "evidence").mkdir(parents=True)
    (path / "raw").mkdir()
    (path / "raw/response-0001.json").write_text("{}")
    art = dict(kind=kind, status=status, data=dict(items=items, **extra), source=source or {},
               derived_from=["raw/response-0001.json"])
    (path / "evidence/items.json").write_text(json.dumps(art))
    manifest = dict(run_id=run, overall="SUCCESS", time_context=resolve_time_context(TIME),
                    artifacts=[dict(kind=kind, status=status, path="evidence/items.json")])
    if parent:
        manifest["source"] = dict(run_id=parent, item_ref="i")
    (path / "manifest.json").write_text(json.dumps(manifest))
    return run + "/i"


def bind(root, kind, **changes):
    wire = {key: WIRE[key] for key in IDENTITIES[kind]}
    wire.update(changes)
    return seed(root, secrets.token_hex(6), "items", [dict(kind=kind, item_ref="i", wire_identity=wire)])


def acquire(root, kind, mode, response, ref=None, **opts):
    calls = []

    class Fake:
        def send(self, request):
            calls.append(request)
            return copy.deepcopy(response)

    if ref:
        opts["source_run_id"], opts["source_item_ref"] = ref.split("/")
    if mode != "default":
        opts["mode"] = mode
    receipt = run_source_capability(store=RunStore(root), config=Config("", root), capability=kind,
                                    transport=Fake(), time_context_value=TIME, **opts)
    if receipt["status"] == "BLOCKED":
        assert not calls
        return receipt, None
    assert len(calls) == 1
    path = root / "runs" / receipt["run_id"] / "evidence" / (kind + ".json")
    return json.loads(path.read_text()), calls[0]


def response_for(kind, mode):
    path = CONFIG_ROUTES[kind][mode].path
    for row in FIXTURE.values():
        if path == row["path"]:
            return copy.deepcopy(row["response_body"])
    entry = {"id": 42, "status": 1}
    page = dict(content=[entry], totalElements=1)
    if mode in ("list", "error-list"):
        return dict(code=200, pageResult=page)
    if mode == "source-list":
        return dict(code=200, list=[entry])
    if mode.endswith(("-on", "-off")):
        return dict(status=200, data={"result": page})
    if kind == "error_config":
        return dict(status=200, data={"content": entry} if mode == "basic" else {"items": [entry]})
    key = {"action-naming": "actionNamingList", "custom-indicators": "customIndicatorsList",
           "app-items": "dataItemList", "logback-global": "logPlatForms", "logback-biz": "logRepos"}.get(mode)
    if key:
        return dict(status=200, data={key: [entry]})
    return dict(status=200, data={"reset-time": 0, "app-scores": {"showscore": True},
                                  "resolve-chart": {"series": [{"data": [{"y": 1}]}]},
                                  "status": {"key": 1, "value": 2}}.get(mode, [entry] if mode.startswith("c") else entry))


@pytest.mark.parametrize("kind,mode", CASES)
def test_single_read_contract_and_empty(tmp_path, kind, mode):
    route = CONFIG_ROUTES[kind][mode]
    parent = route.parents[0]
    ref = bind(tmp_path, parent) if parent else None
    art, req = acquire(tmp_path, kind, mode, response_for(kind, mode), ref)
    assert art["status"] == "SUCCESS" and art["data"]["items"]
    assert req["runtime_surface"] == "ADVANCED_SOURCE"
    assert_source_read_endpoint(req["method"], req["path"])
    with pytest.raises(ValueError):
        assert_read_endpoint(req["method"], req["path"])
    assert transition_policy_for_kind(art["data"]["items"][0]["item_type"]) in ("EVIDENCE_ONLY", "HAS_TRANSITIONS")
    fixture = next((row for row in FIXTURE.values() if row["path"] == req["path"]), None)
    if fixture:
        assert req["method"] == fixture["method"] and req["body_kind"] == fixture["body_kind"]
        expected = dict(fixture["request_body"] or {})
        if mode in ("biz-list", "warn-critical"):
            expected["timePeriod"] = "60"
        if mode == "warn-critical":
            expected.update(parentTargetId="101", targetId="101")
        assert req["body"] == (expected or None)
    else:
        endpoint = next(e for e in LEDGER if e["path"] == req["path"] or
                        (kind == "problem_detail" and e["path"].startswith(PROBLEM_PATH)))
        assert endpoint["method"] == req["method"] == "POST"
        assert (endpoint["access"], endpoint["verification"]) == ("READ", "VERIFIED")
        assert req["body_kind"] in endpoint["request"]["body_kinds"]
        fields = {f["name"] for f in endpoint["request"]["body_parameters"]}
        assert set(req["body"]) == fields - {"condition"}
    body = req["body"]
    if mode in ("recipients", "recipient-groups"):
        assert art["data"]["totalElements"] == fixture["response_body"]["totalElements"]
    if mode in ("application", "global"):
        assert len(art["data"]["items"][0]["attributes"]) == (95 if mode == "application" else 49)
    if mode == "default-policies":
        assert {i["attributes"]["product"] for i in art["data"]["items"]} == set(fixture["response_body"]["data"])
    if mode.endswith(("-on", "-off")):
        assert body["ecStatus"] == (2 if mode.endswith("-on") else 1)
        assert body["applicationId"] == (201 if mode.startswith("app") else 0)
    if kind == "error_config":
        assert body == dict(scope="1", requestId="101", lang="zh_CN", agentLanguageId="1")
    if kind == "problem_detail":
        assert req["path"] == PROBLEM_PATH + "42"
        assert body == dict(beginTime="2026-12-29 14:00:00", endTime="2026-12-29 15:00:00")
    if route.size:
        _, paged = acquire(tmp_path, kind, mode, response_for(kind, mode), ref, page=2, page_size=3)
        assert int(paged["body"]["pageSize"]) == 3
        assert int(paged["body"].get("pageNumber", paged["body"].get("pageNum"))) == 2
    empty = {"data": []}
    if mode in ("recipients", "recipient-groups"):
        empty = {"content": [], "totalElements": 0}
    if mode in ("list", "error-list"):
        empty = {"pageResult": {"content": []}}
    if mode == "source-list":
        empty = {"list": None}
    if mode == "web-profile":
        empty = {"transport_status": 200}
    blank, _ = acquire(tmp_path, kind, mode, empty, ref)
    assert blank["status"] == "EMPTY" and not blank["data"]["items"]


def test_protocol_delta_and_negative_surface():
    assert len(CASES) == len(config_route_endpoints()) == 53
    assert set(DELTA["capabilities"]) == set(CONFIG_ROUTES)
    assert set(DELTA["analyses"]) == set(CONFIG_ANALYSES)
    assert {(e["method"], e["path"]) for e in DELTA["endpoints"] if e["access"] == "READ"} == config_route_endpoints()
    assert {e["fixture"] for e in DELTA["endpoints"] if e["fixture"]} == set(FIXTURE)
    for path in ("/nalarm-api/event/read", "/server-api/data/business/updateGlobalSetting",
                 "/server-api/config/dataitem/delete", "/server-config/data/business/queryGlobalSetting"):
        with pytest.raises(ValueError):
            assert_source_read_endpoint("POST", path)


@pytest.mark.parametrize("invalid", [None, False, 0, -1, 1.2, "01", "x", "４", "1/2", "1?token", "..", 2**63])
def test_problem_validation_pre_http(tmp_path, invalid):
    ref = bind(tmp_path, "global_problem", problemId=invalid)
    assert acquire(tmp_path, "problem_detail", "default", {}, ref)[0]["status"] == "BLOCKED"
    with pytest.raises(ValueError):
        assert_source_read_endpoint("POST", PROBLEM_PATH + str(invalid))


@pytest.mark.parametrize("kind", CONFIG_ROUTES)
def test_invalid_mode_never_sent(tmp_path, kind):
    assert acquire(tmp_path, kind, "write", {})[0]["status"] == "BLOCKED"


def test_lineage_and_scope(tmp_path):
    app = bind(tmp_path, "candidate")
    biz = bind(tmp_path, "business_system_candidate")
    for kind, mode, ref in (("collection_settings", "instance", app), ("collection_settings", "application", biz),
                            ("alarm_delivery", "notify-template-init", bind(tmp_path, "notify_template", channelType=None)),
                            ("data_items", "status", None), ("event_center", "warn-critical", None),
                            ("problem_detail", "default", app), ("collection_settings", "global", biz)):
        assert acquire(tmp_path, kind, mode, {}, ref)[0]["status"] == "BLOCKED"
    assert acquire(tmp_path, "data_items", "list", {}, page_size=51)[0]["status"] == "BLOCKED"
    assert acquire(tmp_path, "error_config", "basic", {"data": {}}, app)[1]["body"]["scope"] == "2"
    for kind, data in (("global_problems", {"content": [{"id": 42}]}),
                       ("app_problems", [{"problemInfo": [{"problemId": 42}]}])):
        result, _ = normalize_source(kind, {"data": data}, dict(variant="problems", bound_identity={}),
                                     run_id="r", raw_ref="raw/r.json")
        item = result[-1]
        assert item["wire_identity"] == {"problemId": 42}
        assert evaluate_item_transitions(item, "r/i")["transitions"][0]["invocation"]["capability"] == "problem-detail"
    templates, _ = acquire(tmp_path, "alarm_delivery", "notify-templates", FIXTURE["notify_tmpl_list"]["response_body"])
    item = templates["data"]["items"][0]
    ref = item["source_run_id"] + "/" + item["item_ref"]
    assert item["wire_identity"] == {"id": 501, "channelType": 10004}
    assert acquire(tmp_path, "alarm_delivery", "notify-template-init", {"data": {}}, ref)[1]["body"] == dict(
        id="501", channelType="10004", lang="zh_CN")


@pytest.mark.parametrize("kind,mode", [
    ("collection_settings", "global"), ("collection_settings", "application"),
    *(("alarm_delivery", m) for m in ("recipient-groups", "recipients", "push-channels", "push-platforms", "push-summary")),
])
def test_pii_before_raw_evidence_preview_and_export(tmp_path, kind, mode):
    secrets_in = ["ak-canary", "sk-canary", "ops@example.invalid", "13900000001", "im-private-7",
                  "webhook-secret", "query-secret", "header-secret", "member-private"]
    response = response_for(kind, mode)
    data = response.get("data", response)
    if mode in ("global", "application"):
        row = data if mode == "global" else data["upSetting"]["upSetting"]
        row.update(logAk=secrets_in[0], logSk=secrets_in[1], customHeaders=secrets_in[7])
    elif mode in ("recipients", "recipient-groups"):
        row = data["content"][0]
        row.update(name=secrets_in[8], email=secrets_in[2], recipientEmail=secrets_in[2], mobileNo=secrets_in[3],
                   recipientSms=secrets_in[3], enterpriseWechatId=secrets_in[4])
    else:
        row = data[0] if isinstance(data, list) else data["content"][0]
        row.update(url="https://user:pass@example.invalid/api/webhook-secret?token=query-secret",
                   hookUrlOrKey="webhook-secret", header=secrets_in[7])
    parent = bind(tmp_path, "candidate") if mode == "application" else None
    art, _ = acquire(tmp_path, kind, mode, response, parent)
    item = art["data"]["items"][0]
    attrs, run = item["attributes"], item["source_run_id"]
    if mode == "application":
        attrs = attrs["upSetting"]["upSetting"]
    if mode in ("global", "application"):
        assert attrs["logAk"] == attrs["logSk"] == {"configured": True, "value": "<redacted>"}
    elif mode in ("recipients", "recipient-groups"):
        assert attrs["has_email"] and attrs["has_mobile"] and attrs["has_im"]
    else:
        assert attrs["url"] == "https://example.invalid/<redacted>"
    preview = show_item(tmp_path, run + "/" + item["item_ref"])
    export_sanitized_run(RunStore(tmp_path), run, tmp_path / "exported")
    assert (tmp_path / "exported/evidence" / (kind + ".json")).is_file()
    direct = normalize_config(kind, response, art["source"], run, "raw/r.json")
    text = json.dumps([scrub(art), preview, direct]) + "".join(p.read_text() for p in tmp_path.rglob("*.json"))
    for value in secrets_in:
        assert value not in text


def analyze(root, name, *runs, **opts):
    if runs:
        opts["run_ids"] = ",".join(runs)
    out = run_local_analysis(root, dict(analysis=name, **opts))
    assert out["actual_request_count"] == 0 and len(json.dumps(out, allow_nan=False).encode()) <= 16384
    return out


def snapshot(root, run, kind, mode, attrs, **wire):
    return seed(root, run, kind, [dict(kind=CONFIG_ROUTES[kind][mode].item, item_ref="i", attributes=attrs,
                                       wire_identity=wire)], source={"variant": mode})


def test_audit_config_and_linked_delivery(tmp_path):
    app = response_for("collection_settings", "application")["data"]
    app.update(monitoringEnabled=0, samplingRate=0.01, slowCalltreeThreshold=30000, ignoredParams="*",
               ignoredExceptionClasses="java.lang.RuntimeException", ignoredStatusCodes="401,503")
    snapshot(tmp_path, "app", "collection_settings", "application", app, bizSystemId=101, applicationId=201)
    snapshot(tmp_path, "codes", "error_config", "codes", {"entries": [{"rangeFrom": 499, "rangeTo": 502}]})
    for run, mode, attrs in (
        ("policy", "response-policies", dict(status=1, pushId=7, recipientGroupIds=[8], templateId=9, workTimeIds=[10])),
        ("push", "push-channels", dict(id=7, status=0)), ("recipient", "recipient-groups", dict(id=8, recipientNumber=0)),
        ("template", "notify-templates", dict(id=9, status=0)), ("hours", "worktimes", dict(id=10, hourBegin=9, hourEnd=18)),
    ):
        snapshot(tmp_path, run, "alarm_delivery", mode, attrs)
    runs = ["policy", "app", "codes", "push", "recipient", "template", "hours"]
    out = analyze(tmp_path, "audit_observability_config", *runs)
    assert out == analyze(tmp_path, "audit_observability_config", *reversed(runs))
    assert set(out["explains_empty_signals"]) >= {"EMPTY_STACK_DATA", "EMPTY_HOTSPOT", "EMPTY_TRACE_LOGS",
                                                  "SQL_MASKED", "ERROR_SUPPRESSED", "EMPTY_CALL_TREE"}
    assert out["explains_empty_signals"]["ERROR_SUPPRESSED"] == ["app/i", "codes/i"]
    assert all(out["summary"].values())
    assert {f["code"] for f in out["findings"]} >= {
        "MONITORING_DISABLED", "LAYER_OVERRIDE", "BROAD_IGNORE", "LOW_SAMPLING", "HIGH_SLOW_THRESHOLD",
        "DISABLED_PUSH_CHANNEL", "EMPTY_RECIPIENT_GROUP", "DISABLED_TEMPLATE", "WORKTIME_GAP"}
    assert not out["delivery_gaps"]
    snapshot(tmp_path, "other", "alarm_delivery", "push-channels", dict(id=8, status=0))
    partial = analyze(tmp_path, "audit_observability_config", "policy", "other")
    assert not partial["findings"] and "push-channels_link_unverified" in partial["delivery_gaps"]
    seed(tmp_path, "empty", "alarm_delivery", [], status="EMPTY", source={"variant": "push-channels"})
    seed(tmp_path, "rule", "alarm_rules", [dict(item_ref="i", attributes=dict(status=1))])
    assert analyze(tmp_path, "audit_observability_config", "rule", "empty")["findings"][0]["code"] == "NO_PUSH_CHANNEL"


@pytest.mark.parametrize("app", [201, 202])
def test_diff_grouping_and_hidden_credentials(tmp_path, app):
    a = response_for("collection_settings", "application")["data"]
    b = copy.deepcopy(a)
    b.update(applicationId=app, samplingRate=12, hotspotEnabled=1, name="changed")
    b["upSetting"]["upSetting"]["logSk"] = "sk-canary"
    x = snapshot(tmp_path, "before", "collection_settings", "application", a, bizSystemId=101, applicationId=201)
    y = snapshot(tmp_path, "after", "collection_settings", "application", b, bizSystemId=101, applicationId=app)
    out = analyze(tmp_path, "diff_app_configs", before=x, incident=y)
    assert "sk-canary" not in json.dumps(out)
    assert out["comparison"] == ("SAME_SCOPE" if app == 201 else "CROSS_APPLICATION")
    assert all(out["summary"].values())
    assert out["diagnostic_impact"]["HIGH"][0]["field"] == "hotspotEnabled"
    z = snapshot(tmp_path, "other", "collection_settings", "application", b, bizSystemId=102, applicationId=app)
    assert analyze(tmp_path, "diff_app_configs", before=x, incident=z)["reason_code"] == "INCOMPARABLE"


@pytest.mark.parametrize("kind,mode,impact", [("data_items", "app-off", "MEDIUM"), ("error_config", "codes", "HIGH")])
def test_set_diff(tmp_path, kind, mode, impact):
    refs = [snapshot(tmp_path, run, kind, mode, {"entries": [{"id": i} for i in values]}, bizSystemId=101, applicationId=201)
            for run, values in [("one", [1, 2]), ("two", [2, 1]), ("three", [2, 3])]]
    assert not any(analyze(tmp_path, "diff_app_configs", before=refs[0], incident=refs[1])["summary"].values())
    changes = analyze(tmp_path, "diff_app_configs", before=refs[0], incident=refs[2])["diagnostic_impact"][impact]
    assert changes == [{"field": "entries", "added": [{"id": 3}], "removed": [{"id": 1}]}]


def investigation(root):
    wire = dict(bizSystemId=101, applicationId=201, actionId=42)
    seed(root, "collect", "candidates", [dict(kind="candidate", item_ref="i", source_run_id="collect", wire_identity=wire)])
    seed(root, "trace", "trace", [dict(kind="trace", item_ref="i", source_run_id="collect", source_item_ref="i",
                                       wire_identity=dict(wire, traceId="T1"))], parent="collect")
    seed(root, "tree", "call_tree", [dict(kind="trace_tree_node", item_ref="i", wire_identity=dict(wire, traceId="T1"))],
         parent="trace", source_item=dict(run_id="trace", item_ref="i"),
         call_tree=dict(treeNode={"id": "root", "child": [{"id": "child"}]}))
    seed(root, "stack", "trace_stack", [], parent="tree", status="EMPTY", reason_code="EMPTY_STACK_DATA")
    seed(root, "alarm", "alarm_detail", [dict(kind="alarm_detail", item_ref="i", wire_identity=dict(wire, alarmEventId=51))])
    seed(root, "metrics", "alarm_metric_series", [dict(item_ref="i", y=2)], parent="alarm", source={"alarm_id": "51"})
    snapshot(root, "app", "collection_settings", "application", {"exceptionStackEnabled": 0}, **wire)
    snapshot(root, "app2", "collection_settings", "application", {"exceptionStackEnabled": 1}, **wire)


def test_readiness_rejects_false_lineage(tmp_path):
    investigation(tmp_path)
    name = "evidence_readiness"
    partial = analyze(tmp_path, name, "collect", "alarm", "stack")
    assert set(partial["missing_evidence_gaps"]) >= {
        "ALARM_WITHOUT_METRICS", "CANDIDATE_WITHOUT_TRACE", "EMPTY_STACK_CONFIG_UNCHECKED"}
    runs = ["collect", "trace", "tree", "stack", "alarm", "metrics", "app"]
    full = analyze(tmp_path, name, *runs)
    assert full["readiness"] == "READY" and full["call_edge_count"] == 1
    assert full["entity_count"] == 7 and all(v["verified"] == 1 for v in full["lineage"].values())
    path = tmp_path / "runs/trace/evidence/items.json"
    data = json.loads(path.read_text())
    data["data"]["items"][0]["source_item_ref"] = "wrong"
    path.write_text(json.dumps(data))
    broken = analyze(tmp_path, name, *runs)
    assert broken["lineage"]["candidate_to_trace"]["status"] == "REJECTED"
    assert broken["call_edge_count"] == 0 and "BROKEN_TRACE_TO_CALL_TREE" in broken["missing_evidence_gaps"]
    (tmp_path / "runs/collect/raw/response-0001.json").unlink()
    assert "MISSING_RAW_EVIDENCE" in analyze(tmp_path, name, *runs)["missing_evidence_gaps"]


def test_real_v2_gateway_no_writes_no_store_or_upstream(tmp_path, monkeypatch):
    investigation(tmp_path)
    key = secrets.token_hex(32)

    def deny(*args, **kwargs):
        pytest.fail("local operation attempted a write, RunStore, inflight access or upstream HTTP")

    def post(**payload):
        conn = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
        conn.request("POST", "/v1/command", json.dumps(payload),
                     {"Authorization": "Bearer " + key, "Content-Type": "application/json", "X-Ty-Features": "v2"})
        res = conn.getresponse()
        value = json.loads(res.read())
        conn.close()
        return res.status, value

    with Gateway(("127.0.0.1", 0), key, lambda *a, **kw: Config("", tmp_path),
                 governor=UpstreamGovernor(enabled=False)) as server:
        worker = Thread(target=server.serve_forever, args=(0.01,), daemon=True)
        worker.start()
        try:
            with monkeypatch.context() as m:
                for cls, method in [(RunStore, "__init__"), (UrlLibTransport, "send"), (HttpExecutor, "execute"),
                                    (Path, "mkdir"), (Path, "touch"), (Path, "write_text"), (Path, "write_bytes")]:
                    m.setattr(cls, method, deny)
                original, stat = Path.open, Path.stat

                def read(path, mode="r", *a, **kw):
                    if ".inflight" in path.parts or any(c in mode for c in "wax+"):
                        deny()
                    return original(path, mode, *a, **kw)

                m.setattr(Path, "open", read)
                m.setattr(Path, "stat", lambda p, *a, **kw: deny() if ".inflight" in p.parts else stat(p, *a, **kw))
                code, help_doc = post(command="help", target="analyze")
                assert code == 200 and set(CONFIG_ANALYSES) <= help_doc["modes"].keys()
                seen, cursor = set(), "0"
                while cursor is not None:
                    code, page = post(command="recipes", cursor=cursor)
                    assert code == 200 and page["actual_request_count"] == 0
                    seen.update(r["recipe"] for r in page["recipes"])
                    cursor = page["next_cursor"]
                for name, modes in CONFIG_ROUTES.items():
                    recipe = name.replace("_", "-")
                    assert recipe in seen
                    code, doc = post(command="help", recipe=recipe)
                    assert code == 200 and doc["actual_request_count"] == 0
                    if name != "problem_detail":
                        assert set(doc["allowed"]["mode"]) == modes.keys()
                for name, fields in [
                    ("audit_observability_config", dict(run_ids="app,app2")),
                    ("diff_app_configs", dict(before="app/i", incident="app2/i")),
                    ("evidence_readiness", dict(run_ids="collect,trace,tree,stack,alarm,metrics,app,app2")),
                ]:
                    code, out = post(command="analyze", analysis=name, **fields)
                    assert code == 200 and out["status"] == "SUCCESS" and out["actual_request_count"] == 0
                    assert out == analyze(tmp_path, name, **fields)
                for payload in [
                    *(dict(command="analyze", analysis="evidence_readiness", run_ids=bad)
                      for bad in ("", "a,,b", "../a", "a,a", "a,b,c,d,e,f,g,h,i", "a" * 1025, ["a"])),
                    dict(command="analyze", analysis="diff_app_configs", run_ids="app"),
                    dict(command="source", recipe="data-items", mode="delete", time_context="last_30m"),
                    dict(command="source", recipe="alarm-delivery", mode="notify-template-init", time_context="last_30m"),
                ]:
                    code, err = post(**payload)
                    assert code == 400 and err["code"] == "INVALID_FIELD"
        finally:
            server.shutdown()
            worker.join()
    assert not (tmp_path / ".inflight").exists()


def test_budgets_and_non_finite(tmp_path):
    name = "audit_observability_config"
    snapshot(tmp_path, "app", "collection_settings", "global", {"samplingRate": float("nan")})
    assert analyze(tmp_path, name, "app")["status"] == "LOCAL_ERROR"
    path = tmp_path / "runs/app/manifest.json"
    manifest = json.loads(path.read_text())
    manifest["artifacts"] *= 17
    path.write_text(json.dumps(manifest))
    assert analyze(tmp_path, name, "app")["reason_code"] == "INPUT_BUDGET"
    path.write_text(" " * (4 * 1024 * 1024 + 1))
    assert analyze(tmp_path, name, "app")["reason_code"] == "INPUT_BUDGET"
    a = snapshot(tmp_path, "a", "collection_settings", "global", {"quantile": "x" * 17000})
    b = snapshot(tmp_path, "b", "collection_settings", "global", {"quantile": "y"})
    assert analyze(tmp_path, "diff_app_configs", before=a, incident=b)["reason_code"] == "INPUT_BUDGET"


def test_real_cli_runs_feed_readiness_and_empty_stack_audit(tmp_path, monkeypatch, capsys):
    from tingyun_cli import cli
    from tingyun_cli.item_catalog import catalog_run

    queue = [
        {"status": 200, "data": [{"bizSystemId": 101, "bizSystemName": "Demo"}]},
        {"status": 200, "data": {"nodes": [{"id": "app-1"}], "edges": []}},
        {"status": 200, "data": {"avg": [10]}},
        {"status": 200, "data": [{"applicationId": 201, "actionId": 42, "actionName": "SpringController/synthetic/root", "requestType": "WEB"}]},
        {"status": 200, "data": {"actionGuid": "guid-1", "data": {"id": "trace-1"},
                                 "timestamp": 1798530000000, "duration": 1200}},
        json.loads((ROOT / "tests/fixtures/capture_2026_07_15/trace_call_tree.json").read_text()),
        {"status": 200, "data": []},
        response_for("collection_settings", "application"),
    ]
    monkeypatch.setenv("TINGYUN_AUTHORIZATION", "test-only")
    monkeypatch.setattr(UrlLibTransport, "send", lambda self, req: queue.pop(0))
    monkeypatch.setattr(HttpExecutor, "_pace", lambda self: None)

    def call(*args):
        assert cli.main(["--data-root", str(tmp_path), *args]) == 0
        out = json.loads(capsys.readouterr().out)
        assert out["status"] == "SUCCESS", out
        return out

    def ref(run, artifact):
        return next(a["preview"][0]["ref"] for a in catalog_run(tmp_path, run)["artifacts"] if a["name"] == artifact)

    discover = call("discover")["run_id"]
    collect = call("collect", "--from", ref(discover, "targets"), "--time-context", TIME)["run_id"]
    candidate = ref(collect, "candidates")
    trace = call("investigate", "--from", candidate, "--action", "investigate_trace")["run_id"]
    tree = call("investigate", "--from", ref(trace, "trace"), "--action", "inspect_call_tree")["run_id"]
    stack = call("source", "trace-stack", "--from", ref(tree, "call_tree"), "--time-context", TIME)["run_id"]
    config = call("source", "collection-settings", "--from", candidate, "--mode", "application", "--time-context", TIME)["run_id"]
    assert not queue
    ids = ",".join((discover, collect, trace, tree, stack))
    partial = call("analyze", "--analysis", "evidence_readiness", "--run-ids", ids)
    assert "EMPTY_STACK_CONFIG_UNCHECKED" in partial["missing_evidence_gaps"]
    ready = call("analyze", "--analysis", "evidence_readiness", "--run-ids", ids + "," + config)
    assert ready["missing_evidence_gaps"] == []
    assert ready["call_edge_count"] == 1 and ready["lineage"]["candidate_to_trace"]["verified"] == 1
    audit = call("analyze", "--analysis", "audit_observability_config", "--run-ids", config)
    assert audit["explains_empty_signals"]["EMPTY_STACK_DATA"] == [ref(config, "collection_settings")]


@pytest.mark.parametrize("mode,wire", [
    ("global", {}), ("biz-system", {"bizSystemId": 101}),
    ("instance", {"bizSystemId": 101, "applicationId": 201, "instanceId": 301}),
])
def test_layer_drift_and_override(tmp_path, mode, wire):
    a = snapshot(tmp_path, "a", "collection_settings", mode, {"traceEnabled": 1}, **wire)
    b = snapshot(tmp_path, "b", "collection_settings", mode, {"traceEnabled": 0}, **wire)
    delta = analyze(tmp_path, "diff_app_configs", before=a, incident=b)
    assert delta["diagnostic_impact"]["HIGH"] == [dict(field="traceEnabled", before=1, incident=0)]
    if mode != "global":
        snapshot(tmp_path, "global", "collection_settings", "global", {"traceEnabled": 1})
        out = analyze(tmp_path, "audit_observability_config", "global", "b")
        assert any(f["evidence_refs"] == ["b/i", "global/i"] for f in out["findings"])


def test_protocol_mismatch_and_failed_parent(tmp_path):
    ref = bind(tmp_path, "application")
    wrong, _ = acquire(tmp_path, "collection_settings", "application", dict(data=dict(applicationId=202)), ref)
    assert wrong["status"] == "FAILED"
    assert wrong["error"]["reason_code"] == "PROTOCOL_SHAPE_MISMATCH"
    bad = seed(tmp_path, "failed", "items", [dict(kind="app_problem", item_ref="i", wire_identity={"problemId": 42})],
               status="FAILED")
    assert acquire(tmp_path, "problem_detail", "default", {}, bad)[0]["status"] == "BLOCKED"
    assert acquire(tmp_path, "alarm_delivery", "recipients", {"code": 200, "data": []})[0]["status"] == "FAILED"


def test_data_item_scope_and_notification_text_is_not_a_link(tmp_path):
    snapshot(tmp_path, "disabled", "data_items", "app-off", {"entries": [{"id": 7}]},
             bizSystemId=101, applicationId=201)
    snapshot(tmp_path, "policy", "alarm_delivery", "response-policies",
             dict(status=1, notificationConditionsText=[dict(notificationActionText="7")]))
    snapshot(tmp_path, "group", "alarm_delivery", "recipient-groups", dict(id=7, recipientNumber=0))
    result = analyze(tmp_path, "audit_observability_config", "disabled", "policy", "group")
    assert result["disabled_data_items"] == 1
    assert {f["code"] for f in result["findings"]} == {"DATA_ITEMS_DISABLED", "UNLINKED_EMPTY_RECIPIENT_GROUP"}
    assert "recipient-groups_link_unverified" in result["delivery_gaps"]
