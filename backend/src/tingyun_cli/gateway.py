"""Authenticated command API. No remote configuration, paths or raw reads."""
import argparse
from dataclasses import replace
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
from .gateway_catalog import (
    FieldValidationError,
    V2_ACQUIRE_COMMANDS,
    V2_CAPABILITIES,
    V2_LOCAL_EXTRA_COMMANDS,
    describe_help,
    list_recipes,
    validate_v2_envelope,
)
from .inline_preview import attach_inline_preview
from .investigation_sources import ERROR_PATHS, OPTIONS, validate_options
from .item_catalog import ItemCatalogError, read_object, resolve_item, safe_run_path, validate_manifest_run_id
# --- v1.5 Track B ---
from .local_analytics import _check_output_budget, run_local_analysis
from .privacy import scrub
from .projection import sanitize_projection
from .read_context import ScopedRunCache, SessionStateTracker, scope_from_session
from .refs import EvidenceRef
from .time_context import resolve_time_context
from .transitions import source_runtime_capabilities
from .upstream_governor import RateLimitError, UpstreamGovernor

FIELDS = {
    "status": (), "discover": ("query",), "run recent": ("limit", "run_type", "status", "since"),
    "run show": ("run_id", "item_preview", "offset", "sort"), "item show": ("from", "with_transitions"), "can": ("from",),
    "collect": ("from", "time_context"), "investigate": ("from", "action"),
    "source": ("recipe", "from", "time_context", "event_type", "page", "chart", "ranking", "error_name",
               "page_size", "mode", "trace_status", "timeframe", "request_id", "action_type", "action_name", "sort_field", "sort_direction"),
}


LOCAL_COMMANDS = frozenset({"status", "run recent", "run show", "item show", "can"})
ALL_LOCAL_COMMANDS = LOCAL_COMMANDS | V2_LOCAL_EXTRA_COMMANDS
_EPOCH_HEADER_RE = re.compile(r"^[a-zA-Z0-9_-]{1,64}:[0-9]{1,12}$")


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
            raise FileNotFoundError("no credential provider")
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
    if isinstance(session, dict) and session.get("_provider_error") is True:
        raise RuntimeError("credential provider read failed")
    fields = ("base", "token", "account")
    allowed = set(fields) | {"insecure_tls"}
    if (not isinstance(session, dict)
            or (port is not None and session and (not set(fields).issubset(session) or not set(session).issubset(allowed)))
            or any(not isinstance(session[k], str) for k in fields if k in session)
            or ("insecure_tls" in session and type(session["insecure_tls"]) is not bool)):
        raise ValueError("invalid credential provider response")
    return session


def bridge_config(
    home,
    root,
    key,
    *,
    allow_unconfigured=False,
    tracker=None,
    governor=None,
    epoch_tag=None,
):
    if allow_unconfigured and tracker is not None and tracker.can_use_local_fast_path(epoch_tag):
        cached = tracker.build_local_config(root)
        if cached is not None:
            return cached

    port, secret, sock_path = _provider_endpoint(home, key)
    private = (key, secret) if secret is not None else (key,)

    def read(op):
        session = _provider_read(op, port, secret, sock_path)
        if any(value in session.get(field, "") for value in private for field in ("base", "token", "account")):
            raise RuntimeError("separate credentials required")
        return session

    try:
        session = read("current")
    except (FileNotFoundError, ConnectionRefusedError):
        if tracker is not None:
            tracker.record_provider_error()
        if allow_unconfigured and sock_path is not None:
            return Config("", root, token_provider=lambda: None, private_values=private)
        raise RuntimeError("credential provider unavailable") from None
    except (OSError, ValueError, RecursionError, RuntimeError):
        if tracker is not None:
            tracker.record_provider_error()
        raise RuntimeError("credential provider unavailable") from None

    scope = (
        tracker.record_provider_session(session, private_values=private, epoch_tag=epoch_tag)
        if tracker is not None
        else scope_from_session(session, epoch_tag=epoch_tag)
    )
    vault_private = tracker.private_values() if tracker is not None else ()

    base = session.get("base") or ""
    if not base:
        if allow_unconfigured:
            return Config("", root, token_provider=lambda: None, private_values=(*private, *vault_private))
        raise RuntimeError("upstream not configured")

    initial_tls = bool(session.get("insecure_tls"))

    def recover():
        try:
            fresh = read("refresh")
            if (fresh.get("base") == base and fresh.get("token")
                    and fresh.get("account", session.get("account")) == session.get("account")
                    and bool(fresh.get("insecure_tls")) == initial_tls
                    and session.get("token") != fresh["token"]):
                session.update(fresh)
                if tracker is not None:
                    tracker.record_provider_session(session, private_values=private, epoch_tag=epoch_tag)
                return True
        except (ValueError, OSError, RecursionError, RuntimeError):
            pass
        return False

    def on_auth(outcome):
        if tracker is not None:
            tracker.record_upstream_auth_outcome(scope, outcome)

    return Config(
        base,
        root,
        token_provider=lambda: session.get("token"),
        auth_recovery=recover,
        insecure_tls=initial_tls,
        upstream_governor=governor,
        on_upstream_auth_outcome=on_auth if tracker is not None else None,
        private_values=(*private, *vault_private, session.get("token"), session.get("account")),
    )


def _canonical_reuse_params(command, base_data):
    return {
        k: v
        for k, v in sorted(base_data.items())
        if k not in {"command", "time_context"}
    }


def _resolve_source_identity_for_cache(data_root, typed_ref):
    if not isinstance(typed_ref, str) or not typed_ref:
        return {}
    try:
        resolved = resolve_item(data_root, typed_ref)
    except ItemCatalogError:
        return None
    return {
        "ref": str(resolved.ref),
        "kind": resolved.item.get("kind") or resolved.item.get("item_type"),
        "wire_identity": resolved.item.get("wire_identity") or {},
    }


def _window_signature_from_manifest(data_root, run_id, expected_time_context=None):
    try:
        run_path = safe_run_path(data_root, run_id)
        manifest_path = run_path / "manifest.json"
        if not manifest_path.is_file() or manifest_path.is_symlink():
            return None
        manifest = read_object(manifest_path, "MALFORMED_MANIFEST")
        validate_manifest_run_id(manifest, run_id)
    except ItemCatalogError:
        return None
    tc = manifest.get("time_context")
    if not isinstance(tc, dict):
        return None
    requested = tc.get("requested") if isinstance(tc.get("requested"), dict) else {}
    resolved = tc.get("resolved") if isinstance(tc.get("resolved"), dict) else {}
    endpoint = tc.get("endpoint") if isinstance(tc.get("endpoint"), dict) else {}
    if expected_time_context is not None and requested.get("value") != expected_time_context:
        return None
    return {
        "kind": "frozen_run",
        "as_of_run": run_id,
        "requested_kind": requested.get("kind"),
        "requested_value": requested.get("value"),
        "start_epoch_ms": resolved.get("start_epoch_ms"),
        "end_epoch_ms": resolved.get("end_epoch_ms"),
        "timePeriod": endpoint.get("timePeriod"),
    }


def _window_signature_for_lookup(data_root, command, base_data, v2_opts):
    as_of_run = v2_opts.get("as_of_run")
    tc_value = base_data.get("time_context")
    if as_of_run:
        sig = _window_signature_from_manifest(data_root, as_of_run, expected_time_context=tc_value)
        return (sig, "original_run") if sig is not None else (None, None)
    if isinstance(tc_value, str) and ".." in tc_value:
        try:
            tc = resolve_time_context(tc_value)
        except ValueError:
            return None, None
        return ({
            "kind": "exact_range",
            "start_epoch_ms": tc["resolved"]["start_epoch_ms"],
            "end_epoch_ms": tc["resolved"]["end_epoch_ms"],
            "timePeriod": tc["endpoint"]["timePeriod"],
        }, "explicit_range")
    return None, None


def _is_heavy_command(command, base_data):
    if command == "collect":
        return True
    if command == "discover":
        return False
    if command == "investigate":
        return base_data.get("action") == "inspect_call_tree"
    # Conservative default for advanced source recipes unless known lightweight.
    return True


def _resolve_server_config(server, command, epoch_tag):
    factory = server.config_factory
    try:
        config = factory(command, epoch_tag=epoch_tag)
    except TypeError:
        try:
            config = factory(command)
        except TypeError:
            config = factory()
    governor = getattr(server, "governor", None)
    if governor is not None and config.upstream_governor is None:
        config = replace(config, upstream_governor=governor)
    return config


def _cache_finalized_run(run_cache, data_root, scope, command, base_data, receipt):
    run_id = receipt["run_id"]
    source_id = _resolve_source_identity_for_cache(data_root, base_data.get("from"))
    if source_id is None:
        return
    canonical_params = _canonical_reuse_params(command, base_data)
    is_heavy = _is_heavy_command(command, base_data)
    # Always index under explicit `as_of_run = run_id` for deterministic frozen-window reuse.
    frozen_sig = _window_signature_from_manifest(data_root, run_id)
    if frozen_sig is not None:
        frozen_key = run_cache.build_key(
            scope=scope,
            command=command,
            canonical_params=canonical_params,
            window_signature=frozen_sig,
            source_identity=source_id,
        )
        run_cache.put(
            frozen_key,
            data_root=data_root,
            scope=scope,
            command=command,
            run_id=run_id,
            receipt=receipt,
            is_heavy=is_heavy,
            requested_window_source="original_run",
        )
    # Also index exact_range queries directly by their explicit exact range.
    tc_value = base_data.get("time_context")
    if isinstance(tc_value, str) and ".." in tc_value:
        try:
            tc = resolve_time_context(tc_value)
        except ValueError:
            return
        exact_sig = {
            "kind": "exact_range",
            "start_epoch_ms": tc["resolved"]["start_epoch_ms"],
            "end_epoch_ms": tc["resolved"]["end_epoch_ms"],
            "timePeriod": tc["endpoint"]["timePeriod"],
        }
        exact_key = run_cache.build_key(
            scope=scope,
            command=command,
            canonical_params=canonical_params,
            window_signature=exact_sig,
            source_identity=source_id,
        )
        run_cache.put(
            exact_key,
            data_root=data_root,
            scope=scope,
            command=command,
            run_id=run_id,
            receipt=receipt,
            is_heavy=is_heavy,
            requested_window_source="explicit_range",
        )


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send_error(self, code, *args):
        self.reply(401 if not self.authorized() else 400, {"error": "rejected"})

    def authorized(self):
        headers = getattr(self, "headers", None)
        values = headers.get_all("Authorization", []) if headers else []
        return len(values) == 1 and hmac.compare_digest(values[0].encode(), self.server.bearer)

    def _v2_enabled(self):
        headers = getattr(self, "headers", None)
        if not headers:
            return False
        raw = headers.get("X-Ty-Features", "")
        tokens = {part.strip().lower() for part in raw.split(",") if part.strip()}
        return "v2" in tokens

    def _session_epoch_tag(self):
        headers = getattr(self, "headers", None)
        if not headers:
            return None
        raw = (headers.get("X-Ty-Session-Epoch") or "").strip()
        if raw and _EPOCH_HEADER_RE.fullmatch(raw):
            return raw
        return None

    def reply(self, status, obj, *, extra_headers=None):
        body = json.dumps(obj, allow_nan=False).encode()
        if len(body) > 262144:
            return self.reply(413, {"error": "projection too large"})
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, str(v))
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
        v2 = self._v2_enabled()
        epoch_tag = self._session_epoch_tag()
        try:
            if ("Transfer-Encoding" in self.headers or len(self.headers.get_all("Content-Length", [])) != 1
                    or self.headers.get_content_type() != "application/json"):
                raise ValueError
            length = int(self.headers["Content-Length"])
            if not 0 < length <= 8192:
                raise ValueError
            data = json.loads(self.rfile.read(length))
            if v2:
                command, base_data, v2_opts = validate_v2_envelope(data, FIELDS)
                args = command_args(base_data) if command in FIELDS else None
            else:
                command = data.get("command") if isinstance(data, dict) else None
                base_data = data
                v2_opts = {}
                args = command_args(data)
            # Keep command dispatch serial while health probes can still complete.
            with self.server.command_lock:
                self.execute_command(
                    args,
                    base_data if command in FIELDS else data,
                    v2=v2,
                    v2_opts=v2_opts,
                    epoch_tag=epoch_tag,
                )
        except FieldValidationError as exc:
            if v2:
                return self.reply(400, exc.to_payload())
            return self.reply(400, {"error": "invalid request"})
        except RateLimitError as exc:
            return self.reply(
                429,
                exc.to_payload(),
                extra_headers={"Retry-After": str(exc.retry_after_seconds)},
            )
        except (ValueError, TypeError, KeyError, RecursionError, OverflowError):
            return self.reply(400, {"error": "invalid request"})
        except Exception:
            return self.reply(503, {"error": "service unavailable"})

    def execute_command(self, args, data, *, v2=False, v2_opts=None, epoch_tag=None):
        v2_opts = v2_opts or {}
        command = data["command"]
        config = _resolve_server_config(self.server, command, epoch_tag)
        tracker = getattr(self.server, "session_tracker", None)
        run_cache = getattr(self.server, "run_cache", None)
        vault_private = tracker.private_values() if tracker is not None else ()
        private = (*config.private_values, *vault_private, config.auth_value)
        if scrub(data, *private) != data:
            raise ValueError

        if v2 and command == "help":
            result = describe_help(recipe=v2_opts.get("recipe"), target=v2_opts.get("target"))
            return self.reply(200, sanitize_projection(scrub(public_result(result), *private, config.auth_value)))

        if v2 and command == "recipes":
            result = list_recipes(
                cursor=v2_opts.get("cursor", "0"),
                limit=v2_opts.get("limit", 12),
                consumes_kind=v2_opts.get("consumes_kind"),
            )
            return self.reply(200, sanitize_projection(scrub(public_result(result), *private, config.auth_value)))

        # --- v1.5 Track B ---
        # All local analyses bypass the acquisition cache and RunStore.
        if v2 and command == "analyze":
            # --- v1.5 Track A --- keep local analyzers ahead of RunStore and reuse lookup.
            from .local_analytics import _check_output_budget
            result = run_local_analysis(config.data_root, v2_opts)
            public = sanitize_projection(scrub(public_result(result), *private, config.auth_value))
            return self.reply(200, _check_output_budget(public, v2_opts["analysis"]))

        # Opt-in short-TTL finalized Run pointer reuse (ONLY when v2 + fresh=False).
        scope = tracker.current_scope() if tracker is not None else None
        if scope is None and config.base_url:
            scope = scope_from_session(
                {
                    "base": config.base_url,
                    "token": config.auth_value or "",
                    "account": "",
                    "insecure_tls": config.insecure_tls,
                },
                epoch_tag=epoch_tag,
            )

        reused_receipt = None
        if (
            v2
            and run_cache is not None
            and scope is not None
            and scope.configured
            and command in V2_ACQUIRE_COMMANDS
            and v2_opts.get("fresh") is False
        ):
            win_sig, _win_src = _window_signature_for_lookup(config.data_root, command, data, v2_opts)
            if win_sig is not None:
                source_id = _resolve_source_identity_for_cache(config.data_root, data.get("from"))
                if source_id is not None:
                    cache_key = run_cache.build_key(
                        scope=scope,
                        command=command,
                        canonical_params=_canonical_reuse_params(command, data),
                        window_signature=win_sig,
                        source_identity=source_id,
                    )
                    reused_receipt = run_cache.lookup(
                        cache_key,
                        data_root=config.data_root,
                        expected_scope=scope,
                    )

        if reused_receipt is not None:
            result = reused_receipt
        else:
            result = dispatch(args, config)
            # Record newly finalized eligible Runs into ScopedRunCache for future opt-in reuse.
            if (
                run_cache is not None
                and scope is not None
                and scope.configured
                and command in V2_ACQUIRE_COMMANDS
                and result.get("status") == "SUCCESS"
                and isinstance(result.get("run_id"), str)
            ):
                _cache_finalized_run(run_cache, config.data_root, scope, command, data, result)

        if "data_root" in result:
            result["data_root"].pop("path", None)
        if v2 and command == "status":
            result = dict(result)
            result["capabilities"] = list(V2_CAPABILITIES)
            if tracker is not None:
                result["runtime_state"] = tracker.status_metadata()

        sanitized = sanitize_projection(scrub(public_result(result), *private, config.auth_value))
        if v2 and command in V2_ACQUIRE_COMMANDS and "inline_preview" in v2_opts:
            sanitized = attach_inline_preview(
                sanitized,
                data_root=config.data_root,
                mode=v2_opts["inline_preview"],
                sort=v2_opts.get("sort", "default"),
                private_values=(*private, config.auth_value),
            )
        return self.reply(200, sanitized)


class Gateway(ThreadingHTTPServer):
    def __init__(self, address, key, factory, *, governor=None, session_tracker=None, run_cache=None):
        self.capacity = BoundedSemaphore(16)
        self.command_lock = Lock()
        self.bearer = ("Bearer " + key).encode()
        self.config_factory = factory
        self.governor = governor if governor is not None else UpstreamGovernor.from_env()
        self.run_cache = run_cache if run_cache is not None else ScopedRunCache()
        self.session_tracker = (
            session_tracker if session_tracker is not None else SessionStateTracker(run_cache=self.run_cache)
        )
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
    governor = UpstreamGovernor.from_env()
    run_cache = ScopedRunCache()
    tracker = SessionStateTracker(run_cache=run_cache)
    if opts.standalone:
        base = os.environ["TINGYUN_BASE_URL"].rstrip("/")
        if key in os.getenv("TINGYUN_AUTHORIZATION", ""):
            raise ValueError("separate credentials required")
        factory = lambda _command=None, epoch_tag=None: Config(
            base,
            root,
            upstream_governor=governor,
            private_values=(key,),
        )
    else:
        factory = lambda command=None, epoch_tag=None: bridge_config(
            home,
            root,
            key,
            allow_unconfigured=command in ALL_LOCAL_COMMANDS,
            tracker=tracker,
            governor=governor,
            epoch_tag=epoch_tag,
        )
    with Gateway(
        (host, int(os.getenv("TY_PORT", "18761"))),
        key,
        factory,
        governor=governor,
        session_tracker=tracker,
        run_cache=run_cache,
    ) as server:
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
