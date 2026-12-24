"""Authenticated command API. No remote configuration, paths or raw reads."""
import argparse
import hmac
import ipaddress
import json
import os
import re
import secrets
import socket
import stat
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import BoundedSemaphore, Lock

from .cli import dispatch, parse_args
from .config import Config
from .privacy import scrub
from .projection import sanitize_projection
from .refs import EvidenceRef
from .time_context import resolve_time_context
from .investigation_sources import ERROR_PATHS, OPTIONS, validate_options
from .transitions import source_runtime_capabilities

FIELDS = {
    "status": (), "discover": ("query",), "run recent": ("limit", "run_type", "status", "since"),
    "run show": ("run_id", "item_preview", "offset", "sort"), "item show": ("from", "with_transitions"), "can": ("from",),
    "collect": ("from", "time_context"), "investigate": ("from", "action"),
    "source": ("recipe", "from", "time_context", "event_type", "page", "chart", "ranking", "error_name",
               "page_size", "mode", "trace_status", "timeframe", "request_id", "action_type", "action_name", "sort_field", "sort_direction"),
}


LOCAL_COMMANDS = frozenset({"status", "run recent", "run show", "item show", "can"})


class StrictParser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError("invalid parameters")


def command_args(data):
    if not isinstance(data, dict):
        raise ValueError
    command = data.get("command")
    if not isinstance(command, str) or command not in FIELDS or data.keys() - {"command", *FIELDS[command]}:
        raise ValueError
    argv = command.split()
    if command == "source":
        if not isinstance(data.get("recipe"), str) or data.get("recipe") not in source_runtime_capabilities():
            raise ValueError
        runtime = source_runtime_capabilities()[data["recipe"]]
        keys = set().union(*OPTIONS.values())
        if runtime in ERROR_PATHS:
            keys.add("error_name")
        validate_options(runtime, data.get("page", 1), {k: data[k] for k in keys & data.keys()})
        argv.append(data["recipe"])
    if command == "run show":
        EvidenceRef(data.get("run_id", ""), "item")
        argv.append(data["run_id"])
    for key, value in data.items():
        if key in {"command", "run_id", "recipe"}:
            continue
        if key == "with_transitions":
            if type(value) is not bool:
                raise ValueError
            if value:
                argv.append("--with-transitions")
            continue
        if key == "offset":
            if type(value) is not int or value < 0:
                raise ValueError
        elif key in {"limit", "item_preview", "page", "page_size"}:
            if type(value) is not int or not 1 <= value <= (50 if key == "page_size" else 20):
                raise ValueError
        elif not isinstance(value, str) or not 0 < len(value) <= 512 or not value.isprintable():
            raise ValueError
        if key == "from":
            EvidenceRef.parse(value)
        if key == "time_context":
            resolve_time_context(value)
        if key == "action" and value not in {"investigate_trace", "inspect_call_tree"}:
            raise ValueError
        if key == "event_type" and not re.fullmatch("[1-7](,[1-7]){0,6}", value):
            raise ValueError
        argv.append("--" + key.replace("_", "-") + "=" + str(value))
    return parse_args(argv, StrictParser())


def public_result(value):
    if isinstance(value, list):
        return [public_result(v) for v in value]
    if isinstance(value, dict):
        return {k: public_result(v) for k, v in value.items()
                if k not in {"manifest_path", "coverage_path", "index_manifest_path", "run_path"}
                and not (k == "path" and isinstance(v, str) and v.startswith("/"))}
    return value


def private_key(home, create=False):
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    if home.is_symlink() or home.stat().st_uid != os.getuid() or home.stat().st_mode & 0o077:
        raise PermissionError("private directory required")
    path = home / "gateway.key"
    if create and not path.exists():
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as stream:
            stream.write(secrets.token_hex(32))
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077 or info.st_uid != os.getuid():
        raise PermissionError("private key file required")
    key = path.read_text().strip()
    if not re.fullmatch("[0-9a-f]{64}", key) or len(set(key)) < 10:
        raise ValueError("use generated key")
    return key


def bridge_config(home, root, key, *, allow_unconfigured=False):
    def read(op):
        with socket.socket(socket.AF_UNIX) as conn:
            conn.settimeout(25)
            port = os.getenv("TY_PROVIDER_PORT")
            if port and not re.fullmatch(r"[1-9][0-9]{0,4}", port):
                raise ValueError("invalid provider port")
            conn.connect(str(home / (f"provider-{port}.sock" if port else "provider.sock")))
            conn.sendall((op + "\n").encode())
            return json.loads(conn.makefile("rb").readline(65536))

    try:
        session = read("current")
    except (OSError, ValueError):
        if allow_unconfigured:
            return Config("", root, token_provider=lambda: None, private_values=(key,))
        raise RuntimeError("credential provider unavailable")
    if not isinstance(session, dict):
        session = {}
    base = session.get("base") or ""
    token = session.get("token") or ""
    if key in token:
        raise ValueError("separate credentials required")
    if not base:
        if allow_unconfigured:
            return Config("", root, token_provider=lambda: None, private_values=(key,))
        raise RuntimeError("upstream not configured")

    def recover():
        try:
            fresh = read("refresh")
            if (isinstance(fresh, dict) and fresh.get("base") == base and fresh.get("token")
                    and key not in fresh["token"] and session.get("token") != fresh["token"]):
                session.update(fresh)
                return True
        except (KeyError, ValueError, OSError):
            pass
        return False

    return Config(base, root, token_provider=lambda: session.get("token"), auth_recovery=recover,
                  private_values=(key, session.get("token"), session.get("account")))


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send_error(self, code, *args):
        self.reply(401 if not self.authorized() else 400, {"error": "rejected"})

    def authorized(self):
        headers = getattr(self, "headers", None)
        values = headers.get_all("Authorization", []) if headers else []
        return len(values) == 1 and hmac.compare_digest(values[0].encode(), self.server.bearer)

    def reply(self, status, obj):
        body = json.dumps(obj, allow_nan=False).encode()
        if len(body) > 262144:
            return self.reply(413, {"error": "projection too large"})
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/healthz":
            health = {"ok": True}
            nonce = self.headers.get("X-Ty-Nonce", "")
            if re.fullmatch("[a-f0-9]{32}", nonce):
                health["proof"] = hmac.new(self.server.bearer[7:], nonce.encode(), "sha256").hexdigest()
            return self.reply(200, health)
        self.send_error(404)

    def do_POST(self):
        if not self.authorized():
            return self.reply(401, {"error": "unauthorized"})
        if self.path != "/v1/command":
            return self.reply(404, {"error": "unknown route"})
        try:
            if ("Transfer-Encoding" in self.headers or len(self.headers.get_all("Content-Length", [])) != 1
                    or self.headers.get_content_type() != "application/json"):
                raise ValueError
            length = int(self.headers["Content-Length"])
            if not 0 < length <= 8192:
                raise ValueError
            data = json.loads(self.rfile.read(length))
            args = command_args(data)
            # Keep command dispatch serial while health probes can still complete.
            with self.server.command_lock:
                self.execute_command(args, data)
        except (ValueError, TypeError, KeyError, RecursionError, OverflowError):
            return self.reply(400, {"error": "invalid request"})
        except Exception:
            return self.reply(503, {"error": "service unavailable"})

    def execute_command(self, args, data):
        try:
            config = self.server.config_factory(data["command"])
        except TypeError:
            config = self.server.config_factory()
        private = (*config.private_values, config.auth_value)
        if scrub(data, *private) != data:
            raise ValueError
        result = dispatch(args, config)
        if "data_root" in result:
            result["data_root"].pop("path", None)
        return self.reply(200, sanitize_projection(scrub(public_result(result), *private, config.auth_value)))


class Gateway(ThreadingHTTPServer):
    def __init__(self, address, key, factory):
        self.capacity = BoundedSemaphore(16)
        self.command_lock = Lock()
        self.bearer = ("Bearer " + key).encode()
        self.config_factory = factory
        super().__init__(address, Handler)

    def process_request(self, request, client_address):
        if not self.capacity.acquire(blocking=False):
            return self.shutdown_request(request)
        try:
            super().process_request(request, client_address)
        except Exception:
            self.capacity.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.capacity.release()

    def get_request(self):
        conn, addr = super().get_request()
        conn.settimeout(30)
        return conn, addr

    def handle_error(self, *args):
        pass  # Never log request lines, client disconnects or upstream errors.


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("--standalone", action="store_true")
    parser.add_argument("--init", action="store_true")
    opts = parser.parse_args()
    home = Path(os.getenv("TY_HOME", Path.home() / ".ty-gateway"))
    key = private_key(home, create=True)
    if opts.init:
        return
    host = os.getenv("TY_BIND", "127.0.0.1")
    ip = ipaddress.IPv4Address(host)
    if not (ip.is_loopback or ip.is_private or ip in ipaddress.ip_network("100.64.0.0/10")) or ip.is_unspecified:
        raise ValueError("use a loopback or private interface")
    root = Path(os.getenv("TINGYUN_DATA_ROOT", ".tingyun-runs"))
    if opts.standalone:
        base = os.environ["TINGYUN_BASE_URL"].rstrip("/")
        if key in os.getenv("TINGYUN_AUTHORIZATION", ""):
            raise ValueError("separate credentials required")
        factory = lambda _command=None: Config(base, root, private_values=(key,))
    else:
        factory = lambda command=None: bridge_config(
            home, root, key, allow_unconfigured=command in LOCAL_COMMANDS
        )
    with Gateway((host, int(os.getenv("TY_PORT", "18761"))), key, factory) as server:
        server.serve_forever()


if __name__ == "__main__":
    main()
