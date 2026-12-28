"""Standalone remote smoke check. Never put keys in URLs, argv or output."""
import argparse
import http.client
import json
import os
import re
import stat
import sys
from pathlib import Path
from urllib.parse import urlsplit


class VerifyError(Exception):
    """Messages are local diagnostics only, never upstream text."""


class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, "invalid arguments; use --help for usage\n")


def origin(value):
    try:
        url = urlsplit(value)
        if (url.scheme not in ("http", "https") or not url.hostname
                or url.username is not None or url.password is not None
                or url.path not in ("", "/") or url.query or url.fragment
                or any(c.isspace() or not c.isprintable() for c in value)
                or url.port == 0):
            raise ValueError
        return url.scheme, url.hostname, url.port
    except ValueError:
        raise VerifyError("invalid gateway origin; set TY_URL to http(s)://host[:port]") from None


def read_key(home):
    path = home / "gateway.key"
    try:
        # This script is distributed standalone to remote clients; do not import the backend.
        for item, is_expected in ((home, stat.S_ISDIR), (path, stat.S_ISREG)):
            info = item.lstat()
            if (not is_expected(info.st_mode) or stat.S_ISLNK(info.st_mode)
                    or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                    or (item == path and info.st_nlink != 1)
                    or (os.name != "nt" and (info.st_uid != os.getuid() or info.st_mode & 0o077))):
                raise VerifyError("gateway home or key is not a private, unlinked local file/directory")
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
        with os.fdopen(fd, encoding="utf-8") as stream:
            opened = os.fstat(fd)
            if (not os.path.samestat(info, opened) or not stat.S_ISREG(opened.st_mode)
                    or opened.st_nlink != 1
                    or (os.name != "nt" and (opened.st_uid != os.getuid() or opened.st_mode & 0o077))):
                raise VerifyError("gateway key changed while opening; retry with a private copy")
            key = stream.read(257)
        if (len(key) > 256 or not re.fullmatch(r"[0-9a-f]{64}", key.strip())
                or len(set(key.strip())) < 10):
            raise VerifyError("invalid gateway key; use the private key from the target gateway")
        return key.strip()
    except FileNotFoundError:
        raise VerifyError("gateway key not found; check TY_HOME and install gateway.key privately") from None
    except (OSError, UnicodeError):
        raise VerifyError("cannot read gateway.key as UTF-8; check TY_HOME and file access") from None


def call(target, key, command, **params):
    scheme, host, port = target
    client = http.client.HTTPSConnection if scheme == "https" else http.client.HTTPConnection
    conn = client(host, port, timeout=180)
    try:
        body = json.dumps(dict(command=command, **params)).encode("utf-8")
        conn.request("POST", "/v1/command", body,
                     {"Authorization": "Bearer " + key, "Content-Type": "application/json"})
        response = conn.getresponse()
        if response.status == 401:
            raise VerifyError("HTTP 401: check that gateway.key matches the target gateway")
        if response.status == 503:
            raise VerifyError("HTTP 503: check gateway and provider readiness")
        if response.status != 200:
            raise VerifyError(f"gateway returned HTTP {response.status}")
        payload = response.read(256 * 1024 + 1)
        if len(payload) > 256 * 1024:
            raise VerifyError("gateway response exceeds the size limit")
        data = json.loads(payload.decode("utf-8"))
    except (OSError, http.client.HTTPException):
        raise VerifyError("cannot reach gateway; check TY_URL, tunnel, TLS and gateway process") from None
    except (ValueError, RecursionError):
        raise VerifyError("invalid gateway response; expected UTF-8 JSON") from None
    finally:
        conn.close()
    status = data.get("status") if isinstance(data, dict) else None
    if status not in ("SUCCESS", "PARTIAL"):
        # Do not dump an untrusted status, response body, or exception containing credentials.
        label = status if status in ("FAILED", "BLOCKED", "EMPTY") else "ERROR"
        raise VerifyError(f"{command} HTTP 200: {label}")
    print(command, 200, status)
    return data


def main(argv=None):
    parser = Parser(description=__doc__)
    parser.add_argument("--url", default=os.getenv("TY_URL", "http://127.0.0.1:18761"),
                        help="Gateway origin (default: TY_URL or local port 18761)")
    parser.add_argument("--home", type=Path,
                        default=Path(os.getenv("TY_HOME") or (Path.home() / ".ty-gateway")),
                        help="Private key directory (default: TY_HOME or ~/.ty-gateway)")
    parser.add_argument("--query", default=os.getenv("TY_QUERY"), help="Optional exact discovery query")
    parser.add_argument("--ref", default=os.getenv("TY_REF"), help="Optional chosen Run/Item ref")
    args = parser.parse_args(argv)
    try:
        target = origin(args.url)
        key = read_key(args.home)
        if any(key in value for value in (args.query or "", args.ref or "")):
            raise VerifyError("the gateway key must not be used as a command parameter")
        call(target, key, "status")
        call(target, key, "run recent", limit=1)
        if args.query:
            discovery = call(target, key, "discover", query=args.query)
            run_id = discovery.get("run_id")
            if (not isinstance(run_id, str) or key in run_id
                    or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", run_id)):
                raise VerifyError("invalid discovery Run identifier")
            shown = call(target, key, "run show", run_id=run_id)
            for artifact in shown.get("artifacts", []):
                for item in artifact.get("preview", []):
                    ref = item.get("ref")
                    if (isinstance(ref, str) and key not in ref
                            and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*", ref)):
                        print("Ref", ref)
        if args.ref:
            ref = {"from": args.ref}
            call(target, key, "item show", **ref)
            call(target, key, "can", **ref)
            call(target, key, "collect", time_context="last_30m", **ref)
    except VerifyError as error:
        print(error, file=sys.stderr)
        return 1
    except (AttributeError, TypeError):
        print("invalid gateway response shape", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
