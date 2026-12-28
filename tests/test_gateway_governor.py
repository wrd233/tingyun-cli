"""Tests for P0.1 Gateway-level upstream rate governor and attempt pacer."""
from __future__ import annotations

import hmac
import http.client
import json
import secrets
from threading import Thread
from unittest.mock import patch

import pytest

from tingyun_cli import cli
from tingyun_cli.acquire import run_collect, run_discover
from tingyun_cli.config import Config
from tingyun_cli.gateway import Gateway
from tingyun_cli.http import HttpExecutor
from tingyun_cli.storage import RunStore
from tingyun_cli.upstream_governor import (
    NS_PER_SECOND,
    RateLimitError,
    UpstreamGovernor,
    canonical_origin,
    classify_endpoint,
)


class FakeMonoClock:
    def __init__(self, start_seconds: float = 1000.0):
        self.now_ns = int(start_seconds * NS_PER_SECOND)
        self.sleeps = []

    def monotonic_ns(self) -> int:
        return self.now_ns

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now_ns += int(round(seconds * NS_PER_SECOND))

    def advance_ms(self, ms: int) -> None:
        self.now_ns += ms * 1_000_000


class RecordingTransport:
    def __init__(self, responses, clock: FakeMonoClock, *, recover_ok: bool = False):
        self.responses = list(responses)
        self.clock = clock
        self.start_times = []
        self.requests = []
        self.recover_calls = 0
        self.recover_ok = recover_ok

    def send(self, request):
        self.start_times.append(self.clock.now_ns)
        self.requests.append(request)
        item = self.responses.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item

    def recover_auth(self):
        self.recover_calls += 1
        return self.recover_ok


def test_canonical_origin_and_endpoint_classification():
    assert canonical_origin("HTTPS://10.190.11.88:443/") == "https://10.190.11.88"
    assert canonical_origin("https://10.190.11.88") == "https://10.190.11.88"
    assert canonical_origin("HTTP://Example.COM:80/foo") == "http://example.com"
    assert canonical_origin("https://10.190.11.88:8080/") == "https://10.190.11.88:8080"

    assert classify_endpoint("GET", "/server-api/data/business/getBusinessTree") == "light"
    assert classify_endpoint("POST", "/server-api/action/trace/detail") == "light"
    assert classify_endpoint("POST", "/server-api/graph/queryBizDetailGraph") == "heavy"
    assert classify_endpoint("POST", "/server-api/graph/query/overview", "variant_metric_request_overview") == "heavy"
    assert classify_endpoint("POST", "/server-api/action/trace/callTree") == "heavy"
    # Unclassified valid read endpoint conservatively defaults to heavy.
    assert classify_endpoint("POST", "/server-api/unclassified/read") == "heavy"


def test_cross_command_pacing_enforces_2s_any_and_5s_heavy_across_separate_executors(tmp_path):
    clock = FakeMonoClock(100.0)
    gov = UpstreamGovernor(monotonic_ns=clock.monotonic_ns, sleep=clock.sleep)
    store = RunStore(tmp_path)
    cfg = Config("https://10.190.11.88:8080", tmp_path, min_request_interval_seconds=0,
                 token_provider=lambda: "tok-1", upstream_governor=gov)
    transport = RecordingTransport(
        [{"status": 200, "data": [{"bizSystemId": "b1", "bizSystemName": "Sys"}]} for _ in range(3)],
        clock,
    )
    for _ in range(3):
        receipt = run_discover(store=store, config=cfg, query="Sys", transport=transport)
        assert receipt["status"] == "SUCCESS"

    rel_seconds = [(t - 100 * NS_PER_SECOND) / NS_PER_SECOND for t in transport.start_times]
    assert rel_seconds == [0.0, 2.0, 4.0]
    assert gov.snapshot("https://10.190.11.88:8080")["active_total"] == 3


def test_rolling_60s_window_boundary_59_999s_vs_60_000s_and_heavy_limit():
    clock = FakeMonoClock(1000.0)
    gov = UpstreamGovernor(
        max_total_per_window=24,
        max_heavy_per_window=2,
        min_any_interval_seconds=2.0,
        min_heavy_interval_seconds=5.0,
        max_wait_seconds=5.0,
        monotonic_ns=clock.monotonic_ns,
        sleep=clock.sleep,
    )
    origin = "https://10.190.11.88:8080"
    heavy_req = {"method": "POST", "path": "/server-api/action/trace/callTree"}

    # Two heavy requests fill the 2-per-60s heavy quota at t=1000.0 and t=1005.0.
    for _ in range(2):
        res = gov.reserve(origin, ("heavy",))
        with gov.acquire_attempt(origin, heavy_req, reservation=res):
            pass
        gov.release(res)

    # At 59.999s after first start (1059.999s), heavy window is still full.
    clock.now_ns = 1000 * NS_PER_SECOND + 59_999 * 1_000_000
    with pytest.raises(RateLimitError) as exc_info:
        gov.reserve(origin, ("heavy",))
    assert exc_info.value.retry_after_ms == 1
    assert exc_info.value.reason_code == "RATE_LIMITED"

    # At exact 60.000s (1060.000s), the first slot expires and admission succeeds!
    clock.now_ns = 1000 * NS_PER_SECOND + 60_000 * 1_000_000
    res = gov.reserve(origin, ("heavy",))
    assert res is not None
    gov.release(res)


def test_raw_write_failure_consumes_zero_quota_but_failed_send_consumes_quota(tmp_path):
    clock = FakeMonoClock(500.0)
    gov = UpstreamGovernor(
        max_total_per_window=4,
        max_heavy_per_window=2,
        min_any_interval_seconds=0.0,
        min_heavy_interval_seconds=0.0,
        max_wait_seconds=0.0,
        monotonic_ns=clock.monotonic_ns,
        sleep=clock.sleep,
    )
    origin = "https://10.190.11.88:8080"
    store = RunStore(tmp_path)
    run = store.begin_run(command="discover", run_type="DISCOVERY")
    cfg = Config(origin, tmp_path, min_request_interval_seconds=0,
                 token_provider=lambda: "tok", upstream_governor=gov)
    req = {"method": "GET", "path": "/server-api/data/business/getBusinessTree"}

    # 1) Failing while writing raw/request-*.json must NOT consume quota.
    res1 = gov.reserve(origin, ("light",))
    transport = RecordingTransport([{"status": 200, "data": []}], clock)
    executor = HttpExecutor(store=store, run=run, config=cfg, transport=transport, reservation=res1)
    with patch.object(store, "write_json", side_effect=OSError("disk full")):
        with pytest.raises(OSError):
            executor.execute(req)
    gov.release(res1)
    assert gov.snapshot(origin)["active_total"] == 0
    assert gov.snapshot(origin)["reserved_total"] == 0

    # 2) Failing inside transport.send() MUST consume quota ("发多少记多少").
    res2 = gov.reserve(origin, ("light",))
    failing_transport = RecordingTransport([TimeoutError("boom"), TimeoutError("boom2")], clock)
    executor2 = HttpExecutor(store=store, run=run, config=cfg, transport=failing_transport, reservation=res2)
    result = executor2.execute(req)
    gov.release(res2)
    assert result.outcome == "FAILED"
    assert result.reason_code == "TRANSPORT_ERROR"
    assert len(failing_transport.requests) == 2
    assert gov.snapshot(origin)["active_total"] == 2
    assert gov.snapshot(origin)["reserved_total"] == 0


def test_retry_blocked_by_quota_writes_no_bogus_raw_and_preserves_partial_siblings(tmp_path):
    clock = FakeMonoClock(200.0)
    # Allow exactly 3 total & 2 heavy slots (enough for 1 collect = 2 heavy + 1 light, 0 retry headroom).
    gov = UpstreamGovernor(
        max_total_per_window=3,
        max_heavy_per_window=2,
        min_any_interval_seconds=0.0,
        min_heavy_interval_seconds=0.0,
        max_wait_seconds=0.0,
        monotonic_ns=clock.monotonic_ns,
        sleep=clock.sleep,
    )
    origin = "https://10.190.11.88:8080"
    store = RunStore(tmp_path)
    # Seed discovery run
    disc_run = store.begin_run(command="discover", run_type="DISCOVERY")
    store.write_json(disc_run.path / "evidence" / "targets.json", {
        "schema_version": 1, "kind": "targets", "status": "SUCCESS",
        "data": {"items": [{"item_ref": "item-0001", "kind": "business_system_candidate",
                            "display_name": "Sys", "wire_identity": {"bizSystemId": "biz-1"}}]},
    })
    store.finalize_run(disc_run, manifest={
        "schema_version": 1, "run_id": disc_run.run_id, "run_type": "DISCOVERY", "overall": "SUCCESS",
        "artifacts": [{"kind": "targets", "path": "evidence/targets.json", "status": "SUCCESS"}],
        "coverage_ref": "coverage.json", "live_request_count": 1,
    }, coverage={"schema_version": 1, "overall": "SUCCESS", "artifacts": {}})

    cfg = Config(origin, tmp_path, min_request_interval_seconds=0,
                 token_provider=lambda: "tok", upstream_governor=gov)
    # Topology returns 503 (triggers retry -> blocked by quota), performance & candidates succeed!
    transport = RecordingTransport([
        {"transport_status": 503, "message": "gateway busy"},
        {"status": 200, "data": {"avg": [12]}},
        {"status": 200, "data": [{"applicationId": "a1", "actionId": "act1", "actionName": "GET /ok", "requestType": "WEB"}]},
    ], clock)
    receipt = run_collect(
        store=store, config=cfg,
        source_run_id=disc_run.run_id, source_item_ref="item-0001",
        time_context_value="last_30m", transport=transport,
    )
    assert receipt["status"] == "PARTIAL"
    by_name = {row["name"]: row for row in receipt["artifact_summary"]}
    assert by_name["topology"]["status"] == "FAILED"
    assert by_name["topology"]["reason_code"] == "RATE_LIMITED"
    assert by_name["performance"]["status"] == "SUCCESS"
    assert by_name["candidates"]["status"] == "SUCCESS"
    # Exactly 3 real requests sent; NO bogus 4th raw/request-0004.json written!
    assert len(transport.requests) == 3
    raw_requests = list((tmp_path / "runs" / receipt["run_id"] / "raw").glob("request-*.json"))
    assert len(raw_requests) == 3


def test_auth_recovery_attempted_at_most_once_per_run_even_when_recovery_fails(tmp_path):
    clock = FakeMonoClock(300.0)
    store = RunStore(tmp_path)
    run = store.begin_run(command="collect", run_type="COLLECT")
    cfg = Config("https://10.190.11.88:8080", tmp_path, min_request_interval_seconds=0,
                 token_provider=lambda: "expired-tok")
    outcomes = []
    cfg = Config(cfg.base_url, cfg.data_root, min_request_interval_seconds=0,
                 token_provider=cfg.token_provider, on_upstream_auth_outcome=outcomes.append)
    transport = RecordingTransport([
        {"transport_status": 401, "code": "AUTH_EXPIRED"},
        {"transport_status": 401, "code": "AUTH_EXPIRED"},
    ], clock, recover_ok=False)
    executor = HttpExecutor(store=store, run=run, config=cfg, transport=transport)
    r1 = executor.execute({"method": "GET", "path": "/server-api/data/business/getBusinessTree"})
    r2 = executor.execute({"method": "POST", "path": "/server-api/application/charts/response"})
    assert r1.reason_code == "AUTH_EXPIRED"
    assert r2.reason_code == "AUTH_EXPIRED"
    # recover_auth called ONCE across both siblings, not twice!
    assert transport.recover_calls == 1
    assert outcomes == ["AUTH_EXPIRED", "AUTH_EXPIRED"]


def test_gateway_returns_429_with_retry_after_and_creates_no_run_while_healthz_stays_ok(tmp_path):
    clock = FakeMonoClock(1000.0)
    gov = UpstreamGovernor(
        max_total_per_window=1,
        max_heavy_per_window=1,
        min_any_interval_seconds=0.0,
        min_heavy_interval_seconds=0.0,
        max_wait_seconds=0.0,
        monotonic_ns=clock.monotonic_ns,
        sleep=clock.sleep,
    )
    key = secrets.token_hex(32)
    origin = "https://10.190.11.88:8080"
    transport = RecordingTransport([{"status": 200, "data": [{"bizSystemId": "b1", "bizSystemName": "Sys"}]}], clock)

    def factory(_command=None, epoch_tag=None):
        return Config(origin, tmp_path, min_request_interval_seconds=0,
                      token_provider=lambda: "tok-a", upstream_governor=gov, private_values=(key,))

    orig_run_discover = cli.run_discover

    def patched_discover(*args, **kwargs):
        kwargs["transport"] = transport
        return orig_run_discover(*args, **kwargs)

    with patch.object(cli, "run_discover", patched_discover):
        with Gateway(("127.0.0.1", 0), key, factory, governor=gov) as server:
            worker = Thread(target=server.serve_forever, args=(0.01,), daemon=True)
            worker.start()
            try:
                def post(payload, headers=None):
                    conn = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
                    hdrs = {"Authorization": "Bearer " + key, "Content-Type": "application/json"}
                    if headers:
                        hdrs.update(headers)
                    conn.request("POST", "/v1/command", json.dumps(payload), hdrs)
                    res = conn.getresponse()
                    raw = res.read()
                    retry_after = res.getheader("Retry-After")
                    conn.close()
                    return res.status, json.loads(raw), retry_after

                # 1st discover succeeds (consumes the 1 slot in the 60s window).
                code, body, _ = post({"command": "discover"})
                assert code == 200 and body["status"] == "SUCCESS"
                runs_before = sorted(p.name for p in (tmp_path / "runs").iterdir())
                assert len(runs_before) == 1

                # 2nd discover (even with v2 fresh=True & different epoch!) hits 429 and creates 0 new Runs.
                code2, body2, retry_after = post(
                    {"command": "discover", "fresh": True},
                    headers={"X-Ty-Features": "v2", "X-Ty-Session-Epoch": "host2:99"},
                )
                assert code2 == 429
                assert int(retry_after) >= 1
                assert body2["reason_code"] == "RATE_LIMITED"
                assert body2["scope"] == "upstream"
                assert body2["actual_request_count"] == 0
                assert body2["retry_after_ms"] >= 1
                runs_after = sorted(p.name for p in (tmp_path / "runs").iterdir())
                assert runs_after == runs_before

                # /healthz remains 200 with valid HMAC proof even while origin bucket is exhausted.
                nonce = secrets.token_hex(16)
                conn = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=2)
                conn.request("GET", "/healthz", headers={"X-Ty-Nonce": nonce})
                hres = conn.getresponse()
                hbody = json.loads(hres.read())
                conn.close()
                assert hres.status == 200
                assert hbody["proof"] == hmac.new(key.encode(), nonce.encode(), "sha256").hexdigest()
            finally:
                server.shutdown()
                worker.join()
