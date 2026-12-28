"""Authenticated command API. No remote configuration, paths or raw reads."""
import argparse
import hmac
import ipaddress
import json
import os
import re
import secrets
import socket
import signal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import BoundedSemaphore, Lock, current_thread, main_thread

from . import platform_compat as platform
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
                and not (k == "path" and isinstance(v, str) and platform.is_absolute_local_path(v))}
    return value


def _private_text(path, limit):
    """Read only the verified regular file, never a substituted link or FIFO."""
    platform.verify_private_file(path)
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(path, flags | getattr(os, "O_BINARY", 0)), "rb") as stream:
        platform.verify_private_file(path)
        if not os.path.samestat(os.fstat(stream.fileno()), path.lstat()):
            raise PermissionError("private file changed")
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("invalid private file")
    try:
        return data.decode("utf-8")
    except UnicodeError:
        raise ValueError("invalid private file") from None


def _valid_secret(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) and len(set(value)) >= 10


def private_key(home, create=False):
    platform.ensure_private_dir(home)
    path = home / "gateway.key"
    if create:
        try:
            path.lstat()
        except FileNotFoundError:
            # O_EXCL never follows an existing link or truncates an existing key.
            platform.write_private_file_exclusive(path, secrets.token_hex(32))
    key = _private_text(path, 4096).strip()
    if not _valid_secret(key):
        raise ValueError("use generated key")
    return key


def _provider_fields(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate provider field")
    return obj


def _provider_endpoint(home, key):
    # Only an actually absent descriptor permits the legacy transport. lstat
    # distinguishes a missing path from a dangling symlink or inaccessible file.
    platform.verify_private_dir(home)
    selector = os.getenv("TY_PROVIDER_PORT", "")
    name = "provider-" + selector if re.fullmatch(r"[1-9][0-9]{0,4}", selector) else "provider"
    path = home / (name + ".json")
    try:
        path.lstat()
    except FileNotFoundError:
        return None, None, home / (name + ".sock")
    try:
        desc = json.loads(_private_text(path, 65536), object_pairs_hook=_provider_fields)
        if not isinstance(desc, dict):
            raise ValueError
        version, port, pid, secret = (desc.get(k) for k in ("version", "port", "pid", "secret"))
        if (type(version) is not int or version != 1 or desc.get("transport") != "loopback-tcp"
                or desc.get("host") != "127.0.0.1" or type(port) is not int or not 1 <= port <= 65535
                or type(pid) is not int or pid <= 0 or not _valid_secret(secret) or key in secret):
            raise ValueError
    except (ValueError, OSError, RecursionError):
        raise RuntimeError("invalid or unsafe provider descriptor") from None
    return port, secret, None


def _provider_read(op, port, secret, sock_path):
    if port is not None:
        conn = socket.create_connection(("127.0.0.1", port), timeout=25)
        # op is one of two internal constants and secret is exactly 64 ASCII digits.
        request = json.dumps({"op": op, "secret": secret}, separators=(",", ":")).encode("ascii")
    else:
        if not hasattr(socket, "AF_UNIX"):
            raise OSError("no credential provider")
        conn = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        request = op.encode("ascii")
    with conn:
        conn.settimeout(25)
        if sock_path is not None:
            conn.connect(str(sock_path))
        conn.sendall(request + b"\n")
        with conn.makefile("rb") as stream:
            line = stream.readline(65536)
            # TCP freezes a single newline-terminated frame followed by EOF.
            # Never accept a valid prefix of a larger or multi-frame reply.
            if not line.endswith(b"\n") or (port is not None and stream.read(1)):
                raise ValueError("invalid credential provider response")
    session = json.loads(line.decode("utf-8"), object_pairs_hook=_provider_fields)
    fields = ("base", "token", "account")
    allowed = set(fields) | {"insecure_tls"}
    if (not isinstance(session, dict)
            or (port is not None and session and (not set(fields).issubset(session) or not set(session).issubset(allowed)))
            or any(not isinstance(session[k], str) for k in fields if k in session)
            or ("insecure_tls" in session and type(session["insecure_tls"]) is not bool)):
        raise ValueError("invalid credential provider response")
    return session


def bridge_config(home, root, key, *, allow_unconfigured=False):
    port, secret, sock_path = _provider_endpoint(home, key)
    private = (key, secret) if secret is not None else (key,)

    def read(op):
        session = _provider_read(op, port, secret, sock_path)
        if any(value in session.get(field, "") for value in private for field in ("base", "token", "account")):
            raise RuntimeError("separate credentials required")
        return session

    try:
        session = read("current")
    except (OSError, ValueError, RecursionError):
        if allow_unconfigured and sock_path is not None:
            return Config("", root, token_provider=lambda: None, private_values=private)
        raise RuntimeError("credential provider unavailable") from None
    base = session.get("base") or ""
    if not base:
        if allow_unconfigured:
            return Config("", root, token_provider=lambda: None, private_values=private)
        raise RuntimeError("upstream not configured")

    def recover():
        try:
            fresh = read("refresh")
            if (fresh.get("base") == base and fresh.get("token")
                    and fresh.get("account", session.get("account")) == session.get("account")
                    and session.get("token") != fresh["token"]):
                session.update(fresh)
                return True
        except (ValueError, OSError, RecursionError, RuntimeError):
            pass
        return False

    return Config(base, root, token_provider=lambda: session.get("token"), auth_recovery=recover,
                  insecure_tls=bool(session.get("insecure_tls")),
                  private_values=(*private, session.get("token"), session.get("account")))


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
    platform.apply_private_umask()
    parser = argparse.ArgumentParser()
    parser.add_argument("command", nargs="?", choices=("init", "start"))
    parser.add_argument("--standalone", action="store_true")
    parser.add_argument("--init", action="store_true")
    opts = parser.parse_args()
    if opts.command == "start" and opts.init:
        parser.error("start cannot be combined with --init")
    home = platform.default_gateway_home()
    key = private_key(home, create=True)
    if opts.init or opts.command == "init":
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
        # Raising on the main thread exits serve_forever without calling
        # shutdown() from that same thread (which would deadlock).
        def stop(_signum, _frame):
            raise KeyboardInterrupt

        install_handler = current_thread() is main_thread()
        previous = signal.signal(signal.SIGTERM, stop) if install_handler else None
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            if install_handler:
                signal.signal(signal.SIGTERM, previous)


if __name__ == "__main__":
    main()
