"""Offline acceptance of the Python/Dot 2 boundary; all credentials are synthetic."""
import ast
import ctypes
import http.client
import importlib.machinery
import json
import os
from pathlib import Path
import socket
import socketserver
import stat
import subprocess
import sys
import sysconfig
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from tingyun_cli import gateway
from tingyun_cli import platform_compat as compat


ROOT = Path(__file__).resolve().parents[1]
SECRET = "0123456789abcdef" * 4
WRONG = "fedcba9876543210" * 4


@pytest.fixture
def home_key(tmp_path, monkeypatch):
    monkeypatch.delenv("TY_PROVIDER_PORT", raising=False)
    home = tmp_path / "private-home"
    return home, gateway.private_key(home, create=True)


def descriptor(port, secret=SECRET):
    return dict(version=1, transport="loopback-tcp", host="127.0.0.1",
                port=port, secret=secret, pid=os.getpid())


def write_descriptor(home, value, name="provider.json"):
    compat.write_private_file_exclusive(home / name, json.dumps(value))


@contextmanager
def serving(server):
    with server:
        worker = Thread(target=server.serve_forever, kwargs={"poll_interval": .01}, daemon=True)
        worker.start()
        try:
            yield server.server_address[1]
        finally:
            server.shutdown()
            worker.join(timeout=5)
            assert not worker.is_alive()


def provider_server(responder, requests):
    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            self.connection.settimeout(3)
            wire = self.rfile.readline(257)
            requests.append(wire)
            reply = responder(json.loads(wire.decode("utf-8")))
            if reply is not None:
                self.wfile.write(reply if isinstance(reply, bytes) else json.dumps(reply).encode() + b"\n")

    return socketserver.TCPServer(("127.0.0.1", 0), Handler)


def post(port, key, payload):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        conn.request("POST", "/v1/command", json.dumps(payload), {
            "Authorization": "Bearer " + key, "Content-Type": "application/json",
        })
        reply = conn.getresponse()
        return reply.status, json.loads(reply.read())
    finally:
        conn.close()


def test_tcp_gateway_status_discover_and_refresh(home_key, tmp_path, monkeypatch, capsys):
    """Real gateway HTTP → real provider TCP → 401 → refresh → settled read."""
    home, key = home_key
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    root = tmp_path / "state"
    provider_wires, upstream_calls = [], []
    old, new, account = "synthetic-token-before", "synthetic-token-after", "test-private-account"

    class Upstream(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            token = self.headers.get("Authorization")
            upstream_calls.append((self.path, token))
            if token == old:
                self.send_response(401)
                payload = {"message": "AUTH_EXPIRED", "note": SECRET}
            else:
                self.send_response(200)
                payload = {"status": 200, "data": [{"id": "test-1", "name": "业务甲"}],
                           "note": SECRET, "nested": {"label": old, new: key}, "aux": account}
            self.end_headers()
            self.wfile.write(json.dumps(payload).encode())

    with serving(HTTPServer(("127.0.0.1", 0), Upstream)) as upstream:
        def reply(req):
            if req.get("secret") != SECRET or req.get("op") not in {"current", "refresh"}:
                return None
            return {"base": "http://127.0.0.1:" + str(upstream),
                    "account": account, "token": new if req["op"] == "refresh" else old}

        with serving(provider_server(reply, provider_wires)) as provider_port:
            # A regular placeholder makes accidental legacy socket use fail.
            compat.write_private_file_exclusive(home / "provider-12345.sock", "unused")
            compat.write_private_file_exclusive(home / "provider.json", "not selected")
            monkeypatch.setenv("TY_PROVIDER_PORT", "12345")
            write_descriptor(home, descriptor(provider_port), "provider-12345.json")

            def factory(command):
                cfg = gateway.bridge_config(home, root, key, allow_unconfigured=command in gateway.LOCAL_COMMANDS)
                assert SECRET in cfg.private_values and key in cfg.private_values
                return cfg

            with serving(gateway.Gateway(("127.0.0.1", 0), key, factory)) as gateway_port:
                code, status = post(gateway_port, key, {"command": "status"})
                assert code == 200 and status["status"] == "SUCCESS"
                assert not upstream_calls
                code, result = post(gateway_port, key, {"command": "discover"})
                assert code == 200 and result["status"] == "SUCCESS"
                assert [auth for _, auth in upstream_calls] == [old, new]
                assert len({path for path, _ in upstream_calls}) == 1
                assert upstream_calls[0][0].startswith("/server-api/data/business/getBusinessTree")
                assert all(w.endswith(b"\n") and len(w) <= 256 for w in provider_wires)
                assert [json.loads(w) for w in provider_wires] == [
                    {"op": op, "secret": SECRET} for op in ("current", "current", "refresh")]
                run = root / "runs" / result["run_id"]
                raw = sorted((run / "raw").glob("response-*.json"))
                assert len(raw) == 2
                assert [json.loads(p.read_text(encoding="utf-8"))["response"]["transport_status"]
                        for p in raw] == [401, 200]
                assert "业务甲" in (run / "evidence" / "targets.json").read_text(encoding="utf-8")
                # Scan the public results, real persisted raw/evidence/manifest and logs.
                out, err = capsys.readouterr()
                blobs = [json.dumps([status, result]).encode(), out.encode(), err.encode()]
                blobs += [p.read_bytes() for p in root.rglob("*") if p.is_file()]
                assert all(v.encode() not in data for data in blobs for v in (SECRET, key, old, new, account))


def test_wrong_secret_denied_by_provider(home_key, tmp_path):
    home, key = home_key
    reqs = []
    with serving(provider_server(lambda req: {} if req.get("secret") == SECRET else None, reqs)) as port:
        write_descriptor(home, descriptor(port, WRONG))
        with pytest.raises(RuntimeError, match="provider unavailable") as exc:
            gateway.bridge_config(home, tmp_path / "runs", key, allow_unconfigured=True)
        assert [json.loads(w) for w in reqs] == [{"op": "current", "secret": WRONG}]
        assert WRONG not in str(exc.value) and key not in str(exc.value)


@pytest.mark.parametrize("field,value", [
    ("host", "localhost"), ("host", "127.0.0.2"), ("host", "::1"),
    ("transport", "unix"), ("version", True), ("version", 2),
    ("port", True), ("port", "65535"), ("port", 0), ("port", 65536),
    ("pid", False), ("pid", 0), ("secret", "a" * 64),
    ("secret", SECRET.upper()), ("secret", SECRET[:-1]), ("secret", None),
])
def test_invalid_descriptor_never_falls_back(home_key, tmp_path, monkeypatch, field, value):
    home, key = home_key
    spec = descriptor(12345)
    spec[field] = value
    write_descriptor(home, spec)
    compat.write_private_file_exclusive(home / "provider.sock", "unused")
    monkeypatch.setattr(gateway, "_provider_read", lambda *a: pytest.fail("unexpected transport read"))
    with pytest.raises(RuntimeError, match="invalid or unsafe provider descriptor"):
        gateway.bridge_config(home, tmp_path, key, allow_unconfigured=True)


@pytest.mark.parametrize("case", ["bad-json", "duplicate", "same-key", "not-file", "linked-file"])
def test_descriptor_corruption_and_private_file_boundaries(home_key, tmp_path, monkeypatch, case):
    home, key = home_key
    target = home / "provider.json"
    if case == "bad-json":
        compat.write_private_file_exclusive(target, "{" + SECRET)
    elif case == "duplicate":
        compat.write_private_file_exclusive(target, '{"version":1,' + json.dumps(descriptor(12345))[1:])
    elif case == "same-key":
        write_descriptor(home, descriptor(12345, key))
    elif case == "not-file":
        target.mkdir()
    else:
        write_descriptor(home, descriptor(12345), "other.json")
        os.link(home / "other.json", target)
    compat.write_private_file_exclusive(home / "provider.sock", "unused")
    monkeypatch.setattr(gateway, "_provider_read", lambda *a: pytest.fail("unexpected transport read"))
    with pytest.raises(RuntimeError, match="invalid or unsafe provider descriptor") as exc:
        gateway.bridge_config(home, tmp_path, key, allow_unconfigured=True)
    assert key not in str(exc.value) and SECRET not in str(exc.value)


@pytest.mark.parametrize("selector,name", [
    ("", "provider"), ("0", "provider"), ("01", "provider"), ("00001", "provider"),
    ("123456", "provider"), ("1", "provider-1"), ("99999", "provider-99999"),
])
def test_provider_selector(home_key, monkeypatch, selector, name):
    home, key = home_key
    monkeypatch.setenv("TY_PROVIDER_PORT", selector)
    write_descriptor(home, descriptor(65535), name + ".json")
    assert gateway._provider_endpoint(home, key) == (65535, SECRET, None)


@pytest.mark.parametrize("payload,accepted", [
    (b"{" + b" " * 65533 + b"}\n", True),   # exactly 65536 bytes
    (b"{" + b" " * 65534 + b"}\n", False),
    (b"{}", False), (b"\xff\n", False), (b"[]\n", False),
    (b"{}\n{}\n", False), (b"{}\n ", False),
    (b'{"base":"https://example.invalid"}\n', False),
    (b'{"base":"https://example.invalid","token":"a","account":"b","extra":1}\n', False),
])
def test_provider_response_framing(home_key, tmp_path, payload, accepted):
    home, key = home_key
    with serving(provider_server(lambda req: payload, [])) as port:
        write_descriptor(home, descriptor(port))
        if accepted:
            cfg = gateway.bridge_config(home, tmp_path, key, allow_unconfigured=True)
            assert not cfg.auth_value
        else:
            with pytest.raises(RuntimeError, match="provider unavailable"):
                gateway.bridge_config(home, tmp_path, key, allow_unconfigured=True)


@pytest.mark.parametrize("pid", [0, -1])
def test_pid_not_positive_never_calls_os(pid, monkeypatch):
    monkeypatch.setattr(compat, "_winfn", lambda *a: pytest.fail("unexpected Win32"))
    monkeypatch.setattr(os, "kill", lambda *a: pytest.fail("unexpected kill"))
    assert compat.pid_is_alive(pid) is False


@pytest.mark.parametrize("handle,exit_code,last_error,expected", [
    (None, None, 5, True), (None, None, 87, False), (None, None, 6, OSError),
    (2**33 + 1, 259, 0, True), (2**33 + 1, 0, 0, False),
    (2**33 + 1, None, 5, True), (2**33 + 1, None, 6, OSError),
])
def test_win32_pid_query_and_handle_lifetime(monkeypatch, handle, exit_code, last_error, expected):
    monkeypatch.setattr(compat, "is_windows", lambda: True)
    monkeypatch.setattr(os, "kill", lambda *a: pytest.fail("kill on Windows"))
    close = Mock()
    op = Mock(return_value=handle)

    def read_exit(h, dest):
        assert h == handle
        if exit_code is None:
            return 0
        ctypes.cast(dest, ctypes.POINTER(ctypes.c_uint32))[0] = exit_code
        return 1

    funcs = {"OpenProcess": op, "GetExitCodeProcess": read_exit, "CloseHandle": close,
             "GetLastError": lambda: last_error}
    monkeypatch.setattr(compat, "_winfn", lambda lib, name, *types: funcs[name])
    if expected is OSError:
        with pytest.raises(OSError):
            compat.pid_is_alive(55)
    else:
        assert compat.pid_is_alive(55) is expected
    op.assert_called_once_with(0x1000, False, 55)
    if handle:
        close.assert_called_once_with(handle)
    else:
        close.assert_not_called()


def test_current_pid_is_alive_native():
    assert compat.pid_is_alive(os.getpid())


def test_private_windows_home_uses_sid_icacls(tmp_path, monkeypatch):
    monkeypatch.setattr(compat, "is_windows", lambda: True)
    monkeypatch.setattr(os, "umask", lambda *a: pytest.fail("umask on Windows"), raising=False)
    monkeypatch.setattr(os, "getuid", lambda: pytest.fail("getuid on Windows"), raising=False)
    monkeypatch.setattr(compat, "_current_sid", lambda: "S-1-5-21-123")
    monkeypatch.setattr(compat, "_system_exe", lambda name: name)
    verify, run = Mock(), Mock()
    monkeypatch.setattr(compat, "_verify_private_acl", verify)
    monkeypatch.setattr(compat.subprocess, "run", run)
    home = tmp_path / "私有"
    compat.apply_private_umask()
    compat.ensure_private_dir(home)
    argv = run.call_args.args[0]
    assert argv == ["icacls.exe", str(home.absolute()), "/inheritance:r", "/grant:r",
                    "*S-1-5-21-123:(OI)(CI)F"]
    assert run.call_args.kwargs.get("check") and not run.call_args.kwargs.get("shell")
    compat.ensure_private_dir(home)
    assert verify.call_count == 2 and run.call_count == 1
    run.side_effect = subprocess.CalledProcessError(1, "icacls")
    with pytest.raises(PermissionError):
        compat.ensure_private_dir(tmp_path / "failed-home")


@pytest.mark.parametrize("file_type,attrs,nlink", [
    (stat.S_IFLNK, 0, 1), (stat.S_IFREG, stat.FILE_ATTRIBUTE_REPARSE_POINT, 1),
    (stat.S_IFREG, 0, 2), (stat.S_IFDIR, 0, 1),
])
def test_windows_private_file_shape_checked_before_acl(monkeypatch, file_type, attrs, nlink):
    monkeypatch.setattr(compat, "is_windows", lambda: True)
    monkeypatch.setattr(compat, "_verify_private_acl", lambda *a: pytest.fail("ACL checked before file shape"))
    path = Mock()
    path.lstat.return_value = SimpleNamespace(st_mode=file_type, st_file_attributes=attrs, st_nlink=nlink)
    with pytest.raises(PermissionError):
        compat.verify_private_file(path)


@pytest.mark.skipif(os.name == "nt", reason="POSIX owner/mode and symbolic link checks")
def test_posix_private_modes_and_links(home_key):
    home, key = home_key
    assert home.stat().st_mode & 0o777 == 0o700
    assert (home / "gateway.key").stat().st_mode & 0o777 == 0o600
    link = home / "link"
    link.symlink_to(home / "gateway.key")
    with pytest.raises(PermissionError):
        compat.verify_private_file(link)
    with pytest.raises(FileExistsError):
        compat.write_private_file_exclusive(link, key)
    home.chmod(0o750)
    with pytest.raises(PermissionError):
        compat.verify_private_dir(home)


@pytest.mark.parametrize("failures,success", [(2, True), (10, False)])
def test_win32_replace_retries_only_permission_error(monkeypatch, failures, success):
    monkeypatch.setattr(compat, "is_windows", lambda: True)
    sleeps = []
    monkeypatch.setattr(compat.time, "sleep", sleeps.append)
    replace = Mock(side_effect=[PermissionError()] * failures + [None])
    monkeypatch.setattr(compat.os, "replace", replace)
    if success:
        compat.atomic_replace_file("before", "after")
    else:
        with pytest.raises(PermissionError):
            compat.atomic_replace_file("before", "after")
    assert replace.call_count == (3 if success else 5)
    assert sleeps == ([.02, .04] if success else [.02, .04, .08, .1])
    replace.side_effect = OSError()
    with pytest.raises(OSError):
        compat.atomic_replace_file("before", "after")
    assert replace.call_count == (4 if success else 6)


@pytest.mark.parametrize("path,absolute", [
    ("/Users/alice/secret", True), (r"C:\Users\alice\secret", True), ("C:/secret", True),
    (r"\\server\share\run", True), ("evidence/targets.json", False),
    (r"C:relative", False), ("https://example.invalid", False),
])
def test_public_result_path_classification(path, absolute):
    assert compat.is_absolute_local_path(path) is absolute
    nested = {"objects": [{"path": path, "ref": "a/b"}]}
    assert gateway.public_result(nested) == {"objects": [
        {"ref": "a/b"} if absolute else {"path": path, "ref": "a/b"}]}


def test_capture_diff_default_contracts_and_unicode(tmp_path):
    cwd = tmp_path / "elsewhere"
    cwd.mkdir()
    folder = tmp_path / "中文 捕获"
    folder.mkdir()
    req = {"seq": 1, "path": "/fixtures/中文", "method": "GET",
           "body_kind": "json", "query": {}, "request_body": {}}
    for side, data in (("request", req), ("response", {"response_body": {"结果": "私有业务系统名"}})):
        (folder / ("LIVE-1-" + side + ".json")).write_text(
            json.dumps(data, ensure_ascii=False), encoding="utf-8")
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"), PYTHONUTF8="0")
    proc = subprocess.run([sys.executable, "-m", "tingyun_cli.capture_diff", str(folder)],
                          cwd=cwd, env=env, capture_output=True, timeout=15, check=True)
    assert json.loads(proc.stdout) == {"unknown": 1, "drift": 0, "writes": 0}
    raw = (folder / "capture-diff.md").read_bytes()
    content = raw.decode("utf-8")
    assert "GET /fixtures/中文" in content and "response.结果=string" in content
    assert "私有业务系统名" not in content and b"\r\n" not in raw and "\\" not in content


def _is_stdlib(name):
    if hasattr(sys, "stdlib_module_names"):
        return name in sys.stdlib_module_names
    # Python 3.9: don't accidentally bless an installed third-party library.
    if name in sys.builtin_module_names or importlib.machinery.FrozenImporter.find_spec(name):
        return True
    paths = {sysconfig.get_path("stdlib"), sysconfig.get_path("platstdlib")}
    paths |= {str(Path(p) / "lib-dynload") for p in paths}
    paths.add(str(Path(sys.base_exec_prefix) / "DLLs"))
    return importlib.machinery.PathFinder.find_spec(name, list(paths)) is not None


def test_python_package_has_only_stdlib_imports():
    package = ROOT / "src" / "tingyun_cli"
    external = set()
    for path in sorted(package.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"), filename=str(path))):
            if isinstance(node, ast.Import):
                names = [item.name for item in node.names]
            elif isinstance(node, ast.ImportFrom) and not node.level and node.module:
                names = [node.module]
            else:
                continue
            for name in names:
                head = name.split(".")[0]
                if head != "tingyun_cli" and not _is_stdlib(head):
                    external.add((path.relative_to(ROOT).as_posix(), name))
    assert not external


def test_legacy_provider_wire_with_absent_descriptor(home_key, tmp_path, monkeypatch):
    """Deterministic wire test in addition to the real POSIX listener test."""
    from io import BytesIO

    home, key = home_key
    monkeypatch.setenv("TY_PROVIDER_PORT", "2345")
    old, new = "test-legacy-session-1", "test-legacy-session-2"
    sessions = iter((old, new))
    lines, paths, timeouts = [], [], []

    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def settimeout(self, value):
            timeouts.append(value)

        def connect(self, path):
            paths.append(path)

        def sendall(self, line):
            lines.append(line)

        def makefile(self, mode):
            assert mode == "rb"
            value = {"base": "https://example.invalid", "account": "legacy-test", "token": next(sessions)}
            return BytesIO(json.dumps(value).encode() + b"\n")

    unix = getattr(socket, "AF_UNIX", 1)
    monkeypatch.setattr(socket, "AF_UNIX", unix, raising=False)

    def connect(family, kind):
        assert (family, kind) == (unix, socket.SOCK_STREAM)
        return Connection()

    monkeypatch.setattr(socket, "socket", connect)
    cfg = gateway.bridge_config(home, tmp_path, key)
    assert cfg.auth_value == old and cfg.auth_recovery() and cfg.auth_value == new
    assert lines == [b"current\n", b"refresh\n"]
    assert paths == [str(home / "provider-2345.sock")] * 2
    assert timeouts == [25, 25]


def test_absent_descriptor_without_af_unix(home_key, tmp_path, monkeypatch):
    home, key = home_key
    monkeypatch.delattr(socket, "AF_UNIX", raising=False)
    monkeypatch.setattr(socket, "socket", lambda *a: pytest.fail("unsupported transport opened"))
    cfg = gateway.bridge_config(home, tmp_path, key, allow_unconfigured=True)
    assert not cfg.auth_value
    with pytest.raises(RuntimeError, match="provider unavailable"):
        gateway.bridge_config(home, tmp_path, key)


def test_reparse_directory_rejected_before_acl(monkeypatch):
    monkeypatch.setattr(compat, "is_windows", lambda: True)
    path = Mock()
    path.mkdir.side_effect = FileExistsError()
    path.lstat.return_value = SimpleNamespace(st_mode=stat.S_IFDIR, st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)
    monkeypatch.setattr(compat, "_set_private_acl", lambda *a: pytest.fail("unsafe ACL write"))
    monkeypatch.setattr(compat, "_verify_private_acl", lambda *a: pytest.fail("unsafe ACL read"))
    with pytest.raises(PermissionError):
        compat.ensure_private_dir(path)


@pytest.mark.parametrize("owner_sid,aces,allowed", [
    ("S-1-5-21-123", [(0, "S-1-5-21-123")], True),
    ("S-1-5-21-123", [(0, "S-1-5-21-123"), (0, "S-1-5-18"), (0, "S-1-5-32-544")], True),
    ("S-1-5-32-544", [(0, "S-1-5-21-123"), (1, "S-1-1-0")], True),
    ("S-1-5-21-123", [(0, "S-1-5-18")], False),  # missing current user ACE
    ("S-1-5-21-999", [(0, "S-1-5-21-123")], False),  # untrusted owner
    ("S-1-5-21-123", [(0, "S-1-5-21-123"), (0, "S-1-5-32-545")], False),  # Users group
    ("S-1-5-21-123", [(0, "S-1-5-21-123"), (0, "S-1-1-0")], False),  # Everyone
])
def test_windows_acl_trusted_principals_parity(tmp_path, monkeypatch, owner_sid, aces, allowed):
    # Allocate real ctypes buffers mirroring Win32 ACL + ACCESS_ALLOWED_ACE headers.
    acl_buf = (ctypes.c_ubyte * 8)()
    ctypes.c_uint16.from_buffer(acl_buf, 4).value = len(aces)
    ace_bufs = []
    sid_map = {}
    owner_buf = ctypes.create_string_buffer(16)
    owner_addr = ctypes.addressof(owner_buf)
    sid_map[owner_addr] = owner_sid
    for ace_type, sid in aces:
        buf = (ctypes.c_ubyte * 16)()
        buf[0] = ace_type
        ace_bufs.append(buf)
        sid_map[ctypes.addressof(buf) + 8] = sid
    freed = []

    def get_security(target, obj_type, info_mask, p_owner, p_group, p_dacl, p_sacl, p_desc):
        assert obj_type == 1 and info_mask == 5
        ctypes.cast(p_owner, ctypes.POINTER(ctypes.c_void_p))[0] = owner_addr
        ctypes.cast(p_dacl, ctypes.POINTER(ctypes.c_void_p))[0] = ctypes.addressof(acl_buf)
        ctypes.cast(p_desc, ctypes.POINTER(ctypes.c_void_p))[0] = 0x1234
        return 0

    def get_ace(dacl_ptr, idx, p_ace):
        ctypes.cast(p_ace, ctypes.POINTER(ctypes.c_void_p))[0] = ctypes.addressof(ace_bufs[idx])
        return 1

    monkeypatch.setattr(compat, "_current_sid", lambda: "S-1-5-21-123")
    monkeypatch.setattr(compat, "_sid_text", lambda ptr: sid_map[ptr.value if hasattr(ptr, "value") else ptr])
    monkeypatch.setattr(compat, "_free", freed.append)
    monkeypatch.setattr(compat, "_winfn", lambda lib, name, *t: {
        "GetNamedSecurityInfoW": get_security, "GetAce": get_ace,
    }[name])
    if allowed:
        compat._verify_private_acl(tmp_path)
    else:
        with pytest.raises(PermissionError):
            compat._verify_private_acl(tmp_path)
    assert len(freed) == 1 and freed[0].value == 0x1234
