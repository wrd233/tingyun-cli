import json
import os
import secrets
from threading import Thread
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from tingyun_cli.config import Config
from tingyun_cli.gateway import command_args, private_key, public_result
from tingyun_cli.http import HttpExecutor
from tingyun_cli.privacy import scrub
from tingyun_cli.storage import RunStore


@pytest.mark.parametrize("data", [
    {}, {"command": "depth"}, {"command": "inspect"}, {"command": "sanitized-export"},
    {"command": "discover", "config": "unsafe"}, {"command": "run show", "run_id": ".."},
    {"command": "run recent", "limit": True}, {"command": "run recent", "limit": 21},
    {"command": "run show", "run_id": "a", "item_preview": 11},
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
    key = private_key(tmp_path, True)
    assert len(key) == 64 and private_key(tmp_path) == key
    file = tmp_path / "gateway.key"
    file.chmod(0o644)
    with pytest.raises(PermissionError):
        private_key(tmp_path)
    file.chmod(0o600)
    file.write_text("a" * 64)
    with pytest.raises(ValueError):
        private_key(tmp_path)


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
            raw = "".join(p.read_text() for p in run.path.rglob("*.json"))
            assert old not in raw and new not in raw
        finally:
            server.shutdown()
            worker.join()
