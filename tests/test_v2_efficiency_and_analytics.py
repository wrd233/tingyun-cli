"""Tests for P0.2, P0.3, P0.4, P1.3, and P1.5 underlying gateway upgrades."""
from __future__ import annotations

from functools import partial
import http.client
import json
import secrets
import socket
from threading import Thread
from types import SimpleNamespace as NS
from pathlib import Path
from unittest.mock import patch

import pytest

from tingyun_cli import cli, gateway
from tingyun_cli.compare import compare_windows
from tingyun_cli.config import Config
from tingyun_cli.gateway import ALL_LOCAL_COMMANDS, FIELDS, Gateway, bridge_config, private_key
from tingyun_cli.inline_preview import attach_inline_preview
from tingyun_cli.local_analytics import analyze_assess_trace, analyze_compare_windows
from tingyun_cli.read_context import ScopedRunCache, SessionStateTracker
from tingyun_cli.storage import RunStore
from tingyun_cli.trace_sample_assessment import assess_trace_sample
from tingyun_cli.transitions import source_runtime_capabilities
from tingyun_cli.upstream_governor import NS_PER_SECOND, UpstreamGovernor


FIXTURES = Path(__file__).parent / "fixtures" / "capture_2026_07_15"


class FakeClock:
    def __init__(self, now: float = 1_783_430_000.0):
        self.now = now
        self.now_ns = int(now * NS_PER_SECOND)

    def time(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds
        self.now_ns += int(round(seconds * NS_PER_SECOND))

    def monotonic_ns(self) -> int:
        return self.now_ns


class QueueTransport:
    def __init__(self, responses):
        self.responses = list(responses)
        self.count = 0

    def send(self, _req):
        self.count += 1
        return self.responses.pop(0)


def _post(port: int, key: str, payload: dict, *, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    hdrs = {"Authorization": "Bearer " + key, "Content-Type": "application/json"}
    if headers:
        hdrs.update(headers)
    conn.request("POST", "/v1/command", json.dumps(payload), hdrs)
    res = conn.getresponse()
    body = json.loads(res.read())
    conn.close()
    return res.status, body


def _start_fake_provider(home: Path, session_getter):
    secret = secrets.token_hex(32)
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    srv.listen(16)
    port = srv.getsockname()[1]
    calls = []
    stop_flag = {"stop": False}

    def loop():
        srv.settimeout(0.05)
        while not stop_flag["stop"]:
            try:
                conn, _ = srv.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            with conn:
                line = conn.makefile("rb").readline(4096)
                if not line:
                    continue
                req = json.loads(line.decode("utf-8"))
                if req.get("secret") != secret:
                    continue
                calls.append(req.get("op"))
                reply = session_getter(req.get("op"))
                conn.sendall((json.dumps(reply) + "\n").encode("utf-8"))

    desc = {
        "version": 1,
        "transport": "loopback-tcp",
        "host": "127.0.0.1",
        "port": port,
        "pid": 12345,
        "secret": secret,
    }
    (home / "provider.json").write_text(json.dumps(desc) + "\n", encoding="utf-8")
    if hasattr(Path, "chmod"):
        try:
            (home / "provider.json").chmod(0o600)
        except OSError:
            pass
    thread = Thread(target=loop, daemon=True)
    thread.start()

    def close():
        stop_flag["stop"] = True
        srv.close()
        thread.join(timeout=2)

    return calls, secret, close


# ---------------------------------------------------------------------------
# P0.2: Zero Provider IPC for local commands + equal-strength secret scrubbing
# ---------------------------------------------------------------------------

def test_p02_local_fast_path_zero_provider_ipc_and_equal_strength_redaction(tmp_path, monkeypatch):
    monkeypatch.delenv("TY_PROVIDER_PORT", raising=False)
    home = tmp_path / "home"
    runs = tmp_path / "runs"
    key = private_key(home, True)

    sentinel_tok_1 = "synthetic-sentinel-token-alpha-987654"
    sentinel_acct_1 = "synthetic-account-alpha-987654"
    sentinel_tok_2 = "synthetic-sentinel-token-beta-123456"
    state = {"session": {"base": "https://10.190.11.88:8080", "token": sentinel_tok_1, "account": sentinel_acct_1}}

    # Seed a finalized Run whose normal text field contains the synthetic sentinel!
    store = RunStore(runs)
    run = store.begin_run(command="discover", run_type="DISCOVERY")
    store.write_json(run.path / "evidence" / "targets.json", {
        "schema_version": 1, "kind": "targets", "status": "SUCCESS",
        "data": {"items": [{
            "item_ref": "item-0001",
            "kind": "business_system_candidate",
            "display_name": f"OrderService {sentinel_tok_1} {sentinel_acct_1}",
            "note": f"plain note {sentinel_tok_1}",
            "wire_identity": {"bizSystemId": "biz-1"},
        }]},
    })
    store.finalize_run(run, manifest={
        "schema_version": 1, "run_id": run.run_id, "run_type": "DISCOVERY", "overall": "SUCCESS",
        "artifacts": [{"kind": "targets", "path": "evidence/targets.json", "status": "SUCCESS"}],
        "coverage_ref": "coverage.json", "live_request_count": 1,
    }, coverage={"schema_version": 1, "overall": "SUCCESS", "artifacts": {}})
    ref = f"{run.run_id}/item-0001"

    provider_calls, _secret, close_provider = _start_fake_provider(home, lambda _op: state["session"])
    run_cache = ScopedRunCache()
    tracker = SessionStateTracker(run_cache=run_cache, fast_path_enabled=True)
    gov = UpstreamGovernor(enabled=False)
    factory = lambda command=None, epoch_tag=None: bridge_config(
        home, runs, key,
        allow_unconfigured=command in ALL_LOCAL_COMMANDS,
        tracker=tracker, governor=gov, epoch_tag=epoch_tag,
    )

    try:
        with Gateway(("127.0.0.1", 0), key, factory, governor=gov, session_tracker=tracker, run_cache=run_cache) as server:
            worker = Thread(target=server.serve_forever, args=(0.01,), daemon=True)
            worker.start()
            try:
                hdr = {"X-Ty-Features": "v2", "X-Ty-Session-Epoch": "hostA:1"}
                commands = [
                    {"command": "status"},
                    {"command": "run recent"},
                    {"command": "run show", "run_id": run.run_id},
                    {"command": "item show", "from": ref},
                    {"command": "can", "from": ref},
                ]
                # 5 x 12 = 60 local requests with stable epoch -> only 1 initial Provider IPC!
                for _ in range(12):
                    for payload in commands:
                        code, body = _post(server.server_port, key, payload, headers=hdr)
                        assert code == 200 and body["status"] == "SUCCESS"
                        serialized = json.dumps(body)
                        assert sentinel_tok_1 not in serialized
                        assert sentinel_acct_1 not in serialized
                assert len(provider_calls) == 1

                # Switch account / epoch on same origin -> immediately hits Provider again,
                # AND still scrubs previous sentinel_tok_1 from the RAM redaction vault!
                state["session"] = {
                    "base": "https://10.190.11.88:8080",
                    "token": sentinel_tok_2,
                    "account": "synthetic-account-beta-123456",
                }
                hdr2 = {"X-Ty-Features": "v2", "X-Ty-Session-Epoch": "hostA:2"}
                code, body = _post(server.server_port, key, {"command": "item show", "from": ref}, headers=hdr2)
                assert code == 200
                assert len(provider_calls) == 2
                assert sentinel_tok_1 not in json.dumps(body)
                assert sentinel_tok_2 not in json.dumps(body)

                # Explicit provider error MUST return 503, NEVER masquerade as NOT_CONFIGURED!
                state["session"] = {"_provider_error": True}
                hdr3 = {"X-Ty-Features": "v2", "X-Ty-Session-Epoch": "hostA:3"}
                code, body = _post(server.server_port, key, {"command": "status"}, headers=hdr3)
                assert code == 503
                assert body == {"error": "service unavailable"}
            finally:
                server.shutdown()
                worker.join()
    finally:
        close_provider()


# ---------------------------------------------------------------------------
# P0.3: v2 negotiation, field-level diagnostics, and 0-HTTP help / recipes
# ---------------------------------------------------------------------------

def test_p03_v1_frozen_and_v2_field_diagnostics_help_recipes(tmp_path):
    # Verify frozen v1 command/field sets + combined Track A + Track B recipes (61 + 14 + 8 = 83).
    from tingyun_cli.config_sources import CONFIG_ROUTES
    from tingyun_cli.diag_sources import DIAG_ROUTES
    recipes = 61 + len(DIAG_ROUTES) + len(CONFIG_ROUTES)
    opts = set().union(*FIELDS.values())
    assert (len(FIELDS), len(opts) + 1, len(source_runtime_capabilities())) == (9, 29, recipes)

    key = secrets.token_hex(32)
    gov = UpstreamGovernor(enabled=False)
    factory = lambda _command=None, epoch_tag=None: Config(
        "https://10.190.11.88:8080", tmp_path, token_provider=lambda: "tok", private_values=(key,)
    )
    with Gateway(("127.0.0.1", 0), key, factory, governor=gov) as server:
        worker = Thread(target=server.serve_forever, args=(0.01,), daemon=True)
        worker.start()
        try:
            # 1) v1 status has NO v2 extra fields; v2 status advertises capabilities & runtime_state.
            c1, b1 = _post(server.server_port, key, {"command": "status"})
            assert c1 == 200 and "capabilities" not in b1 and "runtime_state" not in b1

            c2, b2 = _post(server.server_port, key, {"command": "status"}, headers={"X-Ty-Features": "v2"})
            assert c2 == 200
            assert "v2" in b2["capabilities"]
            assert "help" in b2["capabilities"]
            assert "runtime_state" in b2

            # 2) v1 invalid request stays exact generic 400.
            c_old, b_old = _post(server.server_port, key, {"command": "collect", "time_context": "last_30m"})
            assert c_old == 400 and b_old == {"error": "invalid request"}

            # 3) All 6 invalid inputs under v2 yield structured INVALID_FIELD with <=3 issues, no reflection.
            v2_hdr = {"X-Ty-Features": "v2"}
            cases = [
                ({"command": "collect", "time_context": "last_30m"}, "from", "REQUIRED"),
                ({"command": "status", "limit": 5}, "limit", "NOT_ALLOWED_FOR_COMMAND"),
                ({"command": "source", "recipe": "alarm-events", "time_context": "last_30m", "page": 21}, "page", "OUT_OF_RANGE"),
                ({"command": "source", "recipe": "trace-search", "from": "run-1/item-1", "time_context": "last_30m", "sort_field": "response"}, "sort_field", "NOT_ALLOWED_FOR_RECIPE"),
                ({"command": "investigate", "from": "run-1/item-1", "action": "bad_action"}, "action", "INVALID_ENUM"),
                ({"command": "run recent", "limit": True}, "limit", "INVALID_TYPE"),
            ]
            for payload, expected_field, expected_reason in cases:
                code, body = _post(server.server_port, key, payload, headers=v2_hdr)
                assert code == 400, (payload, body)
                assert body["code"] == "INVALID_FIELD"
                assert 1 <= len(body["issues"]) <= 3
                assert body["issues"][0]["field"] == expected_field
                assert body["issues"][0]["reason"] == expected_reason
                assert "help" in body

            # 4) Unknown field uses "$" and NEVER reflects the unknown key name or value!
            secret_key_name = "superSecretUnknownKeyXYZ"
            secret_val = "/etc/passwd/leak-value"
            code, body = _post(
                server.server_port, key,
                {"command": "status", secret_key_name: secret_val},
                headers=v2_hdr,
            )
            assert code == 400
            assert body["issues"] == [{"field": "$", "reason": "UNKNOWN_FIELD"}]
            assert secret_key_name not in json.dumps(body)
            assert secret_val not in json.dumps(body)

            # 5) Unauthenticated request NEVER leaks field diagnostics.
            code, body = _post(server.server_port, "wrong-key", {"command": "status", "limit": 5}, headers=v2_hdr)
            assert code == 401 and body == {"error": "unauthorized"}

            # 6) 0-HTTP recipes pagination covers all recipes at <=12 per page.
            seen = []
            cursor = "0"
            while cursor is not None:
                code, page = _post(
                    server.server_port, key,
                    {"command": "recipes", "cursor": cursor, "limit": 12},
                    headers=v2_hdr,
                )
                assert code == 200 and page["actual_request_count"] == 0 and page["uses_upstream"] is False
                assert len(page["recipes"]) <= 12
                seen.extend(r["recipe"] for r in page["recipes"])
                cursor = page["next_cursor"]
            assert len(seen) == recipes and len(set(seen)) == recipes

            # 7) 0-HTTP help returns static registry spec and never claims AVAILABLE.
            code, hbody = _post(server.server_port, key, {"command": "help", "recipe": "trace-search"}, headers=v2_hdr)
            assert code == 200
            assert hbody["recipe"] == "trace-search"
            assert hbody["this_help_upstream_count"] == 0
            assert hbody["actual_request_count"] == 0
            assert hbody["allowed"]["sort_field"] == ["timestamp"]
            assert hbody["requires_current_transition"] is True
            assert "AVAILABLE" not in json.dumps(hbody)
        finally:
            server.shutdown()
            worker.join()


# ---------------------------------------------------------------------------
# P0.4: Opt-in inline_preview (top / single), CJK wire budget, & RFC chains
# ---------------------------------------------------------------------------

def test_p04_inline_preview_rfc_golden_chains_reduce_calls_without_losing_evidence(tmp_path):
    """Replays both RFC §3.1/§6 golden chains through real gateway execute_command."""
    def fixture(name: str):
        return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))

    for flow, expected_calls, expected_attempts in (("slow", 11, 7), ("alarm", 8, 3)):
        root = tmp_path / flow
        cfg = Config("https://fixture.invalid", root, min_request_interval_seconds=0,
                     token_provider=lambda: "synthetic-tok")
        clock = FakeClock()
        calls = 0
        upstream_attempts = 0

        def call(payload, *, resp=None, fn=None):
            nonlocal calls, upstream_attempts
            calls += 1
            v2 = "inline_preview" in payload or payload["command"] == "status"
            if v2:
                cmd, base_data, v2_opts = gateway.validate_v2_envelope(payload, FIELDS)
                args = gateway.command_args(base_data) if cmd in FIELDS else None
            else:
                base_data, v2_opts = payload, {}
                args = gateway.command_args(payload)
            handler = NS(server=NS(config_factory=lambda _c=None, epoch_tag=None: cfg), reply=lambda st, val, **kw: (st, val))
            if resp is None:
                st, val = gateway.Handler.execute_command(handler, args, base_data, v2=v2, v2_opts=v2_opts)
            else:
                t = QueueTransport(resp)
                with patch.object(cli, fn, partial(getattr(cli, fn), transport=t, clock=clock)):
                    st, val = gateway.Handler.execute_command(handler, args, base_data, v2=v2, v2_opts=v2_opts)
                upstream_attempts += t.count
                assert t.responses == []
            assert st == 200 and val["status"] == "SUCCESS", (payload, val)
            return val

        def edge(ref, transition_id):
            v = call({"command": "can", "from": ref})
            matches = [row for row in v["transitions"] if row["transition_id"] == transition_id]
            assert len(matches) == 1
            return ref

        call({"command": "status"})
        if flow == "slow":
            r_disc = call(
                {"command": "discover", "query": "System", "inline_preview": "top"},
                resp=[{"status": 200, "data": [{"bizSystemId": "biz-1", "bizSystemName": "System"}]}],
                fn="run_discover",
            )
            assert r_disc["inline_preview"]["state"] == "OK"
            b_ref = r_disc["inline_preview"]["items"][0]["ref"]

            r_col = call(
                {"command": "collect", "time_context": "last_30m", "from": edge(b_ref, "collect"), "inline_preview": "top"},
                resp=[
                    {"status": 200, "data": {"nodes": [{"id": "app-1"}], "edges": []}},
                    {"status": 200, "data": {"avg": [10]}},
                    {"status": 200, "data": [{"applicationId": "app-1", "actionId": "action-1",
                                              "actionName": "SpringController/synthetic/root", "requestType": "WEB"}]},
                ],
                fn="run_collect",
            )
            c_ref = next(row["ref"] for row in r_col["inline_preview"]["items"] if row["artifact"] == "candidates")

            r_tr = call(
                {"command": "investigate", "action": "investigate_trace",
                 "from": edge(c_ref, "investigate_trace"), "inline_preview": "top"},
                resp=[{"status": 200, "data": {"actionGuid": "guid-1", "data": {"id": "trace-1"},
                                               "timestamp": int(clock.now * 1000), "duration": 1200}}],
                fn="run_investigate",
            )
            t_ref = r_tr["inline_preview"]["items"][0]["ref"]

            tree = fixture("trace_call_tree")
            root_id = tree["data"]["treeNode"][0]["id"]
            child_id = tree["data"]["treeNode"][0]["child"][0]["id"]
            tree["data"]["nodeMap"] = {
                root_id: {"totalTime": 1200, "exclTime": 100},
                child_id: {"totalTime": 900, "exclTime": 900},
            }
            tree["data"]["treeNode"][0]["child"][0].update(totalTime=900, exclTime=900)
            r_tree = call(
                {"command": "investigate", "action": "inspect_call_tree",
                 "from": edge(t_ref, "inspect_call_tree"), "inline_preview": "top", "sort": "excl_time_desc"},
                resp=[tree],
                fn="run_investigate",
            )
            node_row = r_tree["inline_preview"]["items"][0]
            assert node_row["sort_value"] == 900 and node_row["unit"] == "ms"

            r_stack = call(
                {"command": "source", "recipe": "trace-stack", "time_context": "last_60m",
                 "from": edge(node_row["ref"], "source_trace_stack"), "inline_preview": "top"},
                resp=[fixture("trace_stack")],
                fn="run_source_capability",
            )
            stack_ref = r_stack["inline_preview"]["items"][0]["ref"]
            detail = call({"command": "item show", "from": stack_ref})
            assert detail["actual_request_count"] == 0
        else:
            detail_fx = fixture("alarm_detail")
            metric_fx = fixture("alarm_metric_chart")
            ref_data = detail_fx["data"]
            parents = {p["key"]: p["value"] for p in ref_data["parentGroup"]}
            for row in ref_data["alarmEventItems"]:
                row.update(startTime=int(clock.now * 1000 - 9000), endTime=int(clock.now * 1000 - 4000))
            for row in metric_fx["data"]["chart"]["series"]:
                row["data"][0]["x"] = int(clock.now * 1000 - 6000)
            for row in metric_fx["data"]["events"]:
                row["timestamp"] = int(clock.now * 1000 - 6000)

            r_ev = call(
                {"command": "source", "recipe": "alarm-events", "time_context": "last_60m", "inline_preview": "top"},
                resp=[{"status": 200, "data": {"content": [{"id": ref_data["id"], "parentGroup": parents}]}}],
                fn="run_source_capability",
            )
            e_ref = r_ev["inline_preview"]["items"][0]["ref"]
            r_det = call(
                {"command": "source", "recipe": "alarm-detail", "time_context": "last_60m",
                 "from": edge(e_ref, "source_alarm_detail"), "inline_preview": "top"},
                resp=[detail_fx],
                fn="run_source_capability",
            )
            d_ref = r_det["inline_preview"]["items"][0]["ref"]
            r_met = call(
                {"command": "source", "recipe": "alarm-metric-series", "time_context": "last_60m",
                 "from": edge(d_ref, "source_alarm_metric_series"), "inline_preview": "top"},
                resp=[metric_fx],
                fn="run_source_capability",
            )
            for row in r_met["inline_preview"]["items"]:
                item = call({"command": "item show", "from": row["ref"]})
                assert item["actual_request_count"] == 0

        assert calls == expected_calls
        assert upstream_attempts == expected_attempts


def test_p04_inline_preview_single_modes_and_cjk_ascii_wire_budget(tmp_path):
    store = RunStore(tmp_path)

    # 1) Single-item run with large CJK display + facts -> respects <=2048 B ASCII wire budget!
    run1 = store.begin_run(command="discover", run_type="DISCOVERY")
    cjk_big = "界" * 400  # 400 chars * 6 bytes (\u754c) = 2400 B in ASCII JSON!
    store.write_json(run1.path / "evidence" / "targets.json", {
        "schema_version": 1, "kind": "targets", "status": "SUCCESS",
        "data": {"items": [{
            "item_ref": "item-0001", "kind": "business_system_candidate",
            "display_name": "订单系统", "huge_note": cjk_big,
            "wire_identity": {"bizSystemId": "biz-1"},
        }]},
    })
    store.finalize_run(run1, manifest={
        "schema_version": 1, "run_id": run1.run_id, "run_type": "DISCOVERY", "overall": "SUCCESS",
        "artifacts": [{"kind": "targets", "path": "evidence/targets.json", "status": "SUCCESS"}],
        "coverage_ref": "coverage.json", "live_request_count": 1,
    }, coverage={"schema_version": 1, "overall": "SUCCESS", "artifacts": {}})
    base = {"schema_version": 1, "command": "discover", "status": "SUCCESS", "run_id": run1.run_id, "artifact_summary": []}
    merged = attach_inline_preview(base, data_root=tmp_path, mode="single")
    base_wire = len(json.dumps(base, allow_nan=False).encode("utf-8"))
    merged_wire = len(json.dumps(merged, allow_nan=False).encode("utf-8"))
    assert merged_wire - base_wire <= 2048
    # Facts exceeded 2048 B in ASCII encoding, so single mode degraded gracefully to BUDGET without facts.
    assert merged["inline_preview"]["state"] == "BUDGET"
    assert "facts" not in merged["inline_preview"]["items"][0]

    # 2) Multi-item run in `single` mode returns MULTIPLE with NO facts!
    run2 = store.begin_run(command="discover", run_type="DISCOVERY")
    store.write_json(run2.path / "evidence" / "targets.json", {
        "schema_version": 1, "kind": "targets", "status": "SUCCESS",
        "data": {"items": [
            {"item_ref": "item-0001", "kind": "business_system_candidate", "display_name": "A", "wire_identity": {"bizSystemId": "1"}},
            {"item_ref": "item-0002", "kind": "business_system_candidate", "display_name": "B", "wire_identity": {"bizSystemId": "2"}},
        ]},
    })
    store.finalize_run(run2, manifest={
        "schema_version": 1, "run_id": run2.run_id, "run_type": "DISCOVERY", "overall": "SUCCESS",
        "artifacts": [{"kind": "targets", "path": "evidence/targets.json", "status": "SUCCESS"}],
        "coverage_ref": "coverage.json", "live_request_count": 1,
    }, coverage={"schema_version": 1, "overall": "SUCCESS", "artifacts": {}})
    base2 = {"schema_version": 1, "command": "discover", "status": "SUCCESS", "run_id": run2.run_id, "artifact_summary": []}
    m2 = attach_inline_preview(base2, data_root=tmp_path, mode="single")
    assert m2["inline_preview"]["state"] == "MULTIPLE"
    assert all("facts" not in row for row in m2["inline_preview"]["items"])


# ---------------------------------------------------------------------------
# P1.3: Deterministic 0-HTTP, 0-write analyze (compare_windows & assess_trace)
# ---------------------------------------------------------------------------

def test_p13_compare_and_assess_bugfixes_and_zero_write_local_analytics(tmp_path):
    # 1) Direct compare_windows rejects cross-instance comparison as INCOMPARABLE (not FULL!).
    cross = compare_windows(
        before={"scope": {"type": "instance", "instance_id": "inst-1"}, "metrics": {"latency_ms": 80}},
        incident={"scope": {"type": "instance", "instance_id": "inst-2"}, "metrics": {"latency_ms": 120}},
    )
    assert cross["scope_verified"] is False
    assert cross["metrics"]["latency_ms"]["delta"] is None
    assert cross["metrics"]["latency_ms"]["completeness"] == "INCOMPARABLE"

    # 2) Direct assess_trace_sample preserves duration == 0 (never drops it as None!).
    zero_res = assess_trace_sample(
        {"metrics": {"p50": {"value": 50}, "p95": {"value": 500}, "slow_count": {"value": 3}}},
        {"data": {"summary": {"duration": 0}, "exceptions": []}},
        alarm_metric="response_time",
    )
    assert zero_res["trace_duration"] == 0.0
    assert zero_res["duration_position"] == "AT_OR_BELOW_P50"
    assert zero_res["sample_assessment"] == "NORMAL_CONTRAST"

    # 3) Gateway analyze: compare_windows & assess_trace with 0 writes and 0 HTTP.
    # Write runs directly without creating runs.jsonl to verify 0 mkdir / 0 touch / 0 writes!
    def write_run(run_id, artifact_name, artifact, *, source=None, tc=None):
        ev_dir = tmp_path / "runs" / run_id / "evidence"
        ev_dir.mkdir(parents=True)
        (ev_dir / artifact_name).write_text(json.dumps(artifact), encoding="utf-8")
        manifest = {
            "schema_version": 1, "run_id": run_id, "run_type": "COLLECT", "overall": "SUCCESS",
            "source": source, "time_context": tc or {"endpoint": {"timePeriod": 30, "endTime": "2026-07-07 12:00"}},
            "artifacts": [{"kind": artifact_name[:-5], "path": f"evidence/{artifact_name}", "status": "SUCCESS"}],
            "coverage_ref": "coverage.json", "live_request_count": 1,
        }
        (tmp_path / "runs" / run_id / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    write_run("run-before", "candidates.json", {
        "schema_version": 1, "kind": "candidates", "status": "SUCCESS",
        "data": {"items": [{
            "item_ref": "item-1", "kind": "candidate", "display_name": "GET /pay",
            "wire_identity": {"bizSystemId": "b1", "applicationId": "a1", "actionId": "act1", "instanceId": "i1"},
            "metrics": {
                "p95": {"value": 80, "unit": "ms"},
                "error_rate": {"value": 1.0, "unit": "percent"},
                "error_count": {"value": 2, "unit": "count"},
            },
        }]},
    }, tc={"endpoint": {"timePeriod": 30, "endTime": "2026-07-07 11:00"}, "resolved": {"start_time": "2026-07-07 10:30", "end_time": "2026-07-07 11:00"}})

    write_run("run-incident", "candidates.json", {
        "schema_version": 1, "kind": "candidates", "status": "SUCCESS",
        "data": {"items": [
            {
                "item_ref": "item-1", "kind": "candidate", "display_name": "GET /pay",
                "wire_identity": {"bizSystemId": "b1", "applicationId": "a1", "actionId": "act1", "instanceId": "i1"},
                "metrics": {
                    "p95": {"value": 200, "unit": "ms"},
                    "error_rate": {"value": 5.0, "unit": "percent"},
                    "error_count": {"value": 10, "unit": "count"},
                },
            },
            {
                # Different instance with identical display_name!
                "item_ref": "item-2", "kind": "candidate", "display_name": "GET /pay",
                "wire_identity": {"bizSystemId": "b1", "applicationId": "a1", "actionId": "act1", "instanceId": "i2"},
                "metrics": {"p95": {"value": 500, "unit": "ms"}},
            },
        ]},
    }, tc={"endpoint": {"timePeriod": 60, "endTime": "2026-07-07 12:00"}, "resolved": {"start_time": "2026-07-07 11:00", "end_time": "2026-07-07 12:00"}})

    write_run("run-trace", "trace.json", {
        "schema_version": 1, "kind": "trace", "status": "SUCCESS",
        "data": {"items": [{
            "item_ref": "item-t1", "kind": "trace",
            "source_run_id": "run-incident", "source_item_ref": "item-1",
            "wire_identity": {"bizSystemId": "b1", "applicationId": "a1", "actionId": "act1"},
            "summary": {"duration": 0},
        }]},
    }, source={"run_id": "run-incident", "item_ref": "item-1"})

    snapshot_before = {str(p.relative_to(tmp_path)): p.read_bytes() for p in sorted(tmp_path.rglob("*")) if p.is_file()}

    cmp_ok = analyze_compare_windows(tmp_path, before_ref="run-before/item-1", incident_ref="run-incident/item-1")
    assert cmp_ok["status"] == "SUCCESS" and cmp_ok["scope_verified"] is True and cmp_ok["actual_request_count"] == 0
    by_metric = {m["metric"]: m for m in cmp_ok["metrics"]}
    assert by_metric["p95"]["delta"] == 120 and by_metric["p95"]["completeness"] == "FULL"
    assert by_metric["error_rate"]["delta"] == 4.0 and by_metric["error_rate"]["delta_unit"] == "percentage_points"
    # Unequal window lengths (30m vs 60m) MUST NOT compare raw counts as FULL!
    assert by_metric["error_count"]["delta"] is None and by_metric["error_count"]["completeness"] == "INCOMPARABLE"

    # Different instance with same display_name -> INCOMPARABLE!
    cmp_bad = analyze_compare_windows(tmp_path, before_ref="run-before/item-1", incident_ref="run-incident/item-2")
    assert cmp_bad["status"] == "LOCAL_ERROR" and cmp_bad["reason_code"] == "INCOMPARABLE"

    # Assess trace with duration=0 + deterministic repeat equality!
    a1 = analyze_assess_trace(tmp_path, candidate_ref="run-incident/item-1", trace_ref="run-trace/item-t1")
    a2 = analyze_assess_trace(tmp_path, candidate_ref="run-incident/item-1", trace_ref="run-trace/item-t1")
    assert a1 == a2
    assert a1["status"] == "SUCCESS" and a1["trace_duration"] == 0.0 and a1["actual_request_count"] == 0

    # Wrong candidate lineage -> INCOMPARABLE!
    a_bad = analyze_assess_trace(tmp_path, candidate_ref="run-before/item-1", trace_ref="run-trace/item-t1")
    assert a_bad["status"] == "LOCAL_ERROR" and a_bad["reason_code"] == "INCOMPARABLE"

    # Zero disk writes, zero new files (not even runs.jsonl created!).
    snapshot_after = {str(p.relative_to(tmp_path)): p.read_bytes() for p in sorted(tmp_path.rglob("*")) if p.is_file()}
    assert snapshot_before == snapshot_after
    assert not (tmp_path / "runs.jsonl").exists()


# ---------------------------------------------------------------------------
# P1.5: Opt-in short-TTL scoped Run pointer reuse
# ---------------------------------------------------------------------------

def test_p15_opt_in_scoped_run_reuse_respects_ttl_scope_and_non_empty_gates(tmp_path):
    clock = FakeClock(1_783_430_000.0)
    key = secrets.token_hex(32)
    run_cache = ScopedRunCache(light_ttl_seconds=15.0, heavy_ttl_seconds=30.0, monotonic_ns=clock.monotonic_ns)
    tracker = SessionStateTracker(run_cache=run_cache, monotonic_ns=clock.monotonic_ns)
    gov = UpstreamGovernor(enabled=False)

    upstream_calls = []
    next_response = {"data": [{"bizSystemId": "b1", "bizSystemName": "Orders"}]}

    class ReusableTransport:
        def send(self, req):
            upstream_calls.append(req)
            return {"status": 200, "data": next_response["data"]}

    orig_discover = cli.run_discover

    def patched_discover(*args, **kwargs):
        kwargs["transport"] = ReusableTransport()
        kwargs["clock"] = clock
        return orig_discover(*args, **kwargs)

    state = {"base": "https://10.190.11.88:8080", "token": "tok-1", "account": "acct-1"}

    def factory(_command=None, epoch_tag=None):
        scope = tracker.record_provider_session(state, private_values=(key,), epoch_tag=epoch_tag)
        return Config(
            state["base"], tmp_path, min_request_interval_seconds=0,
            token_provider=lambda: state["token"], upstream_governor=gov,
            on_upstream_auth_outcome=lambda o: tracker.record_upstream_auth_outcome(scope, o),
            private_values=(key,),
        )

    with patch.object(cli, "run_discover", patched_discover):
        with Gateway(("127.0.0.1", 0), key, factory, governor=gov, session_tracker=tracker, run_cache=run_cache) as server:
            worker = Thread(target=server.serve_forever, args=(0.01,), daemon=True)
            worker.start()
            try:
                hdr = {"X-Ty-Features": "v2", "X-Ty-Session-Epoch": "host1:1"}

                # 1) Initial fresh discover -> 1 upstream call.
                c1, r1 = _post(server.server_port, key, {"command": "discover", "query": "Orders"}, headers=hdr)
                assert c1 == 200 and len(upstream_calls) == 1
                runs_hash_before = (tmp_path / "runs.jsonl").read_bytes()

                # 2) Two explicit opt-in reuses (fresh=False + as_of_run) -> 0 new upstream calls, 0 new Runs!
                for _ in range(2):
                    clock.sleep(1.0)
                    c_hit, r_hit = _post(
                        server.server_port, key,
                        {"command": "discover", "query": "Orders", "fresh": False, "as_of_run": r1["run_id"]},
                        headers=hdr,
                    )
                    assert c_hit == 200
                    assert r_hit["run_id"] == r1["run_id"]
                    assert r_hit["reused"] is True
                    assert r_hit["new_run_created"] is False
                    assert r_hit["actual_request_count"] == 0
                    assert r_hit["original_live_request_count"] == 1
                    assert r_hit["requested_window_source"] == "original_run"
                assert len(upstream_calls) == 1
                assert (tmp_path / "runs.jsonl").read_bytes() == runs_hash_before

                # 3) Relative window WITHOUT as_of_run NEVER hits cache (no clock-minute rounding!).
                c_rel, _ = _post(
                    server.server_port, key,
                    {"command": "discover", "query": "Orders", "fresh": False},
                    headers=hdr,
                )
                assert c_rel == 200 and len(upstream_calls) == 2

                # 4) Default / fresh=True bypasses cache.
                c_fresh, _ = _post(
                    server.server_port, key,
                    {"command": "discover", "query": "Orders", "fresh": True, "as_of_run": r1["run_id"]},
                    headers=hdr,
                )
                assert c_fresh == 200 and len(upstream_calls) == 3

                # 5) Switching epoch / scope invalidates cache!
                state["account"] = "acct-2"
                hdr_new = {"X-Ty-Features": "v2", "X-Ty-Session-Epoch": "host1:2"}
                c_miss, r_miss = _post(
                    server.server_port, key,
                    {"command": "discover", "query": "Orders", "fresh": False, "as_of_run": r1["run_id"]},
                    headers=hdr_new,
                )
                assert c_miss == 200 and r_miss.get("reused") is not True and len(upstream_calls) == 4

                # 6) EMPTY Runs are NEVER cached!
                next_response["data"] = []
                c_empty, r_empty = _post(server.server_port, key, {"command": "discover", "query": "Orders"}, headers=hdr_new)
                assert c_empty == 200 and len(upstream_calls) == 5
                c_empty2, r_empty2 = _post(
                    server.server_port, key,
                    {"command": "discover", "query": "Orders", "fresh": False, "as_of_run": r_empty["run_id"]},
                    headers=hdr_new,
                )
                assert c_empty2 == 200 and r_empty2.get("reused") is not True and len(upstream_calls) == 6
            finally:
                server.shutdown()
                worker.join()
