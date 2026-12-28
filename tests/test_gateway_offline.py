import json
import os
import secrets
from threading import Thread
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from tingyun_cli.config import Config
from tingyun_cli.gateway import Gateway, LOCAL_COMMANDS, bridge_config, command_args, private_key, public_result
from tingyun_cli.http import HttpExecutor
from tingyun_cli.privacy import scrub
from tingyun_cli.storage import RunStore


@pytest.mark.parametrize("data", [
    {}, {"command": "depth"}, {"command": "inspect"}, {"command": "sanitized-export"},
    {"command": "discover", "config": "unsafe"}, {"command": "run show", "run_id": ".."},
    {"command": "run recent", "limit": True}, {"command": "run recent", "limit": 21},
    {"command": "run show", "run_id": "a", "item_preview": 21},
    {"command": "source", "recipe": "alarm-events", "from": "a/b", "time_context": "last_30m"},
    {"command": "source", "recipe": "trace-logs", "time_context": "last_30m"},
    {"command": "source", "recipe": "/server-api/unknown"},
    {"command": "collect", "from": "a/b/c", "time_context": "last_30m"},
    {"command": "collect", "from": "a/b", "time_context": "bad"},
    {"command": "investigate", "from": "a/b", "action": "--help"},
    {"command": "can", "from": "../abc"},
])
def test_closed_surface(data):
    with pytest.raises(ValueError):
        command_args(data)


def test_commands_and_private_projection():
    args = command_args({"command": "investigate", "from": "run-a/item-2", "action": "investigate_trace"})
    assert (args.source_run_id, args.source_item_ref) == ("run-a", "item-2")
    assert public_result({"runs": [{"manifest_path": "/private", "ref": "a/b"}]}) == {"runs": [{"ref": "a/b"}]}


def test_reject_insecure_key(tmp_path):
    home = tmp_path / "private-home"
    key = private_key(home, True)
    assert len(key) == 64 and private_key(home) == key
    file = home / "gateway.key"
    if os.name != "nt":
        file.chmod(0o644)
        with pytest.raises(PermissionError):
            private_key(home)
        file.chmod(0o600)
    file.write_text("a" * 64, encoding="utf-8")
    with pytest.raises(ValueError):
        private_key(home)


def test_scrub_reflected_and_nested_credentials():
    value = secrets.token_urlsafe()
    assert value not in json.dumps(scrub({"note": value, "echo": json.dumps({"password": value}),
                                          "set-cookie": value, "user_name": value}, value))
    assert value not in json.dumps(scrub({"echo": json.dumps({"account": value})}))


@pytest.mark.parametrize("mode", ["401", "business", "fail", "redirect"])
def test_dynamic_auth_transport(tmp_path, mode, monkeypatch):
    old, new = secrets.token_urlsafe(), secrets.token_urlsafe()
    monkeypatch.setenv("TINGYUN_AUTHORIZATION", old)
    assert Config("", tmp_path).auth_value == old
    calls = []
    refreshed = []

    class Fake(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            calls.append(self.headers.get("Authorization"))
            if mode == "redirect":
                self.send_response(302)
                self.send_header("Location", "/not-allowed")
                body = {}
            elif len(calls) > 1:
                self.send_response(200)
                body = {"data": [], "echo": new}
            else:
                self.send_response(200 if mode == "business" else 401)
                body = {"code": "AUTH_EXPIRED", "secret": old} if mode == "business" else []
            self.end_headers()
            self.wfile.write(json.dumps(body).encode())

    def recover():
        refreshed.append(True)
        if mode == "fail":
            raise RuntimeError(old)
        return True

    with HTTPServer(("127.0.0.1", 0), Fake) as server:
        worker = Thread(target=server.serve_forever, args=(0.01,), daemon=True)
        worker.start()
        try:
            config = Config("http://127.0.0.1:%s" % server.server_port, tmp_path, 0,
                            token_provider=lambda: new if refreshed else old, auth_recovery=recover)
            store = RunStore(tmp_path)
            run = store.begin_run(command="discover", run_type="DISCOVERY")
            executor = HttpExecutor(config=config, store=store, run=run)
            result = executor.execute({"method": "GET", "path": "/server-api/data/business/getBusinessTree"})
            assert len(refreshed) == int(mode != "redirect")
            if mode in {"401", "business"}:
                assert calls == [old, new]
                assert result.auth_recovered and result.attempt_count == 2
            else:
                assert calls == [old] and result.outcome == "FAILED"
            raw = "".join(p.read_text(encoding="utf-8") for p in run.path.rglob("*.json"))
            assert old not in raw and new not in raw
        finally:
            server.shutdown()
            worker.join()


def test_gateway_unconfigured_status_and_503_on_acquire(monkeypatch):
    import http.client
    import socket
    import tempfile
    from pathlib import Path

    monkeypatch.delenv("TY_PROVIDER_PORT", raising=False)
    # Keep the legacy Unix socket under its platform pathname-length limit.
    with tempfile.TemporaryDirectory(prefix="tygw-", dir=None if os.name == "nt" else "/tmp") as td:
        base_dir = Path(td)
        home = base_dir / "h"
        runs = base_dir / "r"
        key = private_key(home, True)

        factory = lambda command=None: bridge_config(
            home, runs, key, allow_unconfigured=command in LOCAL_COMMANDS
        )

        def post(server_port, payload):
            conn = http.client.HTTPConnection("127.0.0.1", server_port, timeout=10)
            conn.request(
                "POST",
                "/v1/command",
                json.dumps(payload),
                {"Authorization": "Bearer " + key, "Content-Type": "application/json"},
            )
            res = conn.getresponse()
            body = json.loads(res.read())
            conn.close()
            return res.status, body

        with Gateway(("127.0.0.1", 0), key, factory) as server:
            worker = Thread(target=server.serve_forever, args=(0.01,), daemon=True)
            worker.start()
            try:
                # 1) No provider.sock yet: status succeeds with NOT_CONFIGURED, acquire returns 503.
                code, data = post(server.server_port, {"command": "status"})
                assert code == 200
                assert data["status"] == "SUCCESS"
                assert data["base_url"] == "NOT_CONFIGURED"
                assert data["auth"] == "NOT_CONFIGURED"

                code, data = post(server.server_port, {"command": "discover"})
                assert code == 503
                assert data == {"error": "service unavailable"}

                # 2) provider.sock responds with empty session (dsh running, Tingyun not configured yet).
                if os.name != "nt" and hasattr(socket, "AF_UNIX"):
                    sock_path = home / "provider.sock"
                    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as srv:
                        srv.bind(str(sock_path))
                        srv.listen(4)

                        def serve_once(count):
                            for _ in range(count):
                                conn, _ = srv.accept()
                                with conn:
                                    conn.recv(64)
                                    conn.sendall(b"{}\n")

                        t = Thread(target=serve_once, args=(2,), daemon=True)
                        t.start()
                        code, data = post(server.server_port, {"command": "status"})
                        assert code == 200
                        assert data["base_url"] == "NOT_CONFIGURED"
                        code, data = post(server.server_port, {"command": "discover"})
                        assert code == 503
                        t.join(timeout=5)
            finally:
                server.shutdown()
                worker.join()


def test_gateway_health_proof_during_serial_dispatch():
    import hmac
    import http.client

    key = secrets.token_hex(32)
    nonce = secrets.token_hex(16)
    with Gateway(("127.0.0.1", 0), key, None) as server:
        worker = Thread(target=server.serve_forever, args=(0.01,), daemon=True)
        worker.start()
        try:
            with server.command_lock:
                for challenge in ("", "bad", nonce):
                    conn = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=2)
                    conn.request("GET", "/healthz", headers={"X-Ty-Nonce": challenge})
                    response = conn.getresponse()
                    expected = {"ok": True}
                    if challenge == nonce:
                        expected["proof"] = hmac.new(key.encode(), nonce.encode(), "sha256").hexdigest()
                    assert response.status == 200
                    assert json.loads(response.read()) == expected
                    conn.close()
        finally:
            server.shutdown()
            worker.join()


def test_bounded_navigation_and_alarm_gateway():
    run = {"command": "run show", "run_id": "run-a"}
    alarm = {"command": "source", "recipe": "alarm-events", "time_context": "last_30m"}
    assert command_args(dict(run, offset=0, sort="total_time_desc", item_preview=20)).item_preview == 20
    assert command_args(dict(alarm, page=20)).page == 20
    assert command_args({"command": "item show", "from": "a/b", "with_transitions": True}).with_transitions
    for bad in [dict(run, offset=-1), dict(run, offset=True), dict(run, sort="random"),
                dict(alarm, page=0), dict(alarm, page=21), dict(alarm, page=True),
                dict(alarm, recipe="alarm-rules", page=1)]:
        with pytest.raises(ValueError):
            command_args(bad)
