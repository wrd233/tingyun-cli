from __future__ import annotations

import ipaddress
import json
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any, Dict, Optional, Tuple

from .config import Config
# --- v1.5 Track B ---
from .normalize_config import config_response
from .privacy import scrub
from .safety import assert_read_endpoint, assert_source_read_endpoint
from .upstream_governor import RateLimitError, Reservation


def _is_private_https(url: str) -> bool:
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme != "https" or not parsed.hostname:
        return False
    try:
        ip = ipaddress.IPv4Address(parsed.hostname)
    except ValueError:
        return False
    return ip.is_loopback or ip.is_private or ip in ipaddress.ip_network("100.64.0.0/10")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class UrlLibTransport:
    def recover_auth(self) -> bool:
        try:
            return bool(self.config.auth_recovery and self.config.auth_recovery())
        except Exception:
            # Never persist a host/auth exception, including its message.
            return False

    def __init__(self, config: Config):
        self.config = config

    def send(self, request: Dict[str, Any]) -> Dict[str, Any]:
        url = self.config.base_url + request["path"]
        if request.get("query"):
            url += "?" + urllib.parse.urlencode({key: value for key, value in request["query"].items() if value is not None})
        body = request.get("body")
        headers = {"Accept": "application/json"}
        data = None
        if body is not None:
            if request.get("body_kind") == "json":
                data = json.dumps(body).encode("utf-8")
                headers["Content-Type"] = "application/json"
            else:
                data = urllib.parse.urlencode(body).encode("utf-8")
                headers["Content-Type"] = "application/x-www-form-urlencoded"
        token = self.config.auth_value
        if token:
            headers[self.config.auth_header] = token
        raw = urllib.request.Request(url, data=data, headers=headers, method=request["method"])
        handlers = [_NoRedirect]
        if self.config.insecure_tls and _is_private_https(self.config.base_url):
            handlers.append(urllib.request.HTTPSHandler(context=ssl._create_unverified_context()))
        try:
            response = urllib.request.build_opener(*handlers).open(raw, timeout=30)
        except urllib.error.HTTPError as exc:
            response = exc
        with response:
            try:
                parsed = json.loads(response.read())
            except (ValueError, UnicodeError):
                parsed = None
            if not isinstance(parsed, dict):
                parsed = {"success": False, "code": "INVALID_ENVELOPE"}
            parsed["transport_status"] = response.status
            return scrub(parsed, token, *self.config.private_values)



@dataclass(frozen=True)
class ExecutionResult:
    outcome: str
    response: Optional[Dict[str, Any]]
    final_response_ref: Optional[str]
    final_error_ref: Optional[str]
    attempt_refs: Tuple[str, ...]
    attempt_count: int
    transient_retried: bool
    auth_recovered: bool
    reason_code: Optional[str] = None


class HttpExecutor:
    def __init__(
        self,
        *,
        store,
        run,
        config: Config,
        transport=None,
        clock: Any = time,
        reservation: Optional[Reservation] = None,
    ):
        self.store = store
        self.run = run
        self.config = config
        self.transport = transport or UrlLibTransport(config)
        self.clock = clock
        self.reservation = reservation
        self.last_start: Optional[float] = None
        self.sequence = 0
        self.auth_recovered = False
        self.auth_recovery_attempted = False

    def execute(self, request: Dict[str, Any]) -> ExecutionResult:
        runtime_surface = request.get("runtime_surface", "CORE")
        if runtime_surface == "CORE":
            assert_read_endpoint(request["method"], request["path"])
        elif runtime_surface == "ADVANCED_SOURCE":
            assert_source_read_endpoint(request["method"], request["path"])
        else:
            raise ValueError(f"unsupported runtime surface: {runtime_surface}")
        attempt_refs = []
        attempt = 0
        transient_retried = False
        auth_recovered_for_request = False
        governor = self.config.upstream_governor
        while True:
            attempt += 1
            extra_reservation: Optional[Reservation] = None
            if governor is not None and attempt > 1:
                try:
                    extra_reservation = governor.reserve_extra(self.config.base_url, request)
                except RateLimitError:
                    return ExecutionResult(
                        outcome="FAILED",
                        response=None,
                        final_response_ref=None,
                        final_error_ref=None,
                        attempt_refs=tuple(attempt_refs),
                        attempt_count=attempt - 1,
                        transient_retried=transient_retried,
                        auth_recovered=auth_recovered_for_request,
                        reason_code="RATE_LIMITED",
                    )
            if governor is None:
                self._pace()
            self.sequence += 1
            request_id = f"request-{self.sequence:04d}"
            record = self._request_record(request_id, request, attempt)
            try:
                self.store.write_json(
                    self.run.path / "raw" / f"{request_id}.json",
                    scrub(record, self.config.auth_value, *self.config.private_values),
                )
            except BaseException:
                if governor is not None and extra_reservation is not None:
                    governor.release(extra_reservation)
                raise
            request_ref = f"raw/{request_id}.json"
            attempt_refs.append(request_ref)
            active_reservation = extra_reservation if extra_reservation is not None else self.reservation
            try:
                if governor is not None:
                    try:
                        with governor.acquire_attempt(
                            self.config.base_url,
                            request,
                            reservation=active_reservation,
                        ):
                            response = self.transport.send(request)
                    finally:
                        if extra_reservation is not None:
                            governor.release(extra_reservation)
                else:
                    response = self.transport.send(request)
                if not isinstance(self.transport, UrlLibTransport):
                    response = scrub(response, self.config.auth_value, *self.config.private_values)
            except RateLimitError:
                return ExecutionResult(
                    outcome="FAILED",
                    response=None,
                    final_response_ref=None,
                    final_error_ref=None,
                    attempt_refs=tuple(attempt_refs),
                    attempt_count=attempt - 1,
                    transient_retried=transient_retried,
                    auth_recovered=auth_recovered_for_request,
                    reason_code="RATE_LIMITED",
                )
            except (TimeoutError, ConnectionResetError, OSError) as exc:
                error_ref = f"raw/error-{self.sequence:04d}.json"
                self.store.write_json(self.run.path / error_ref, {
                    "request_id": request_id,
                    "attempt": attempt,
                    "error_type": type(exc).__name__,
                    "message": "transport failed",
                })
                attempt_refs.append(error_ref)
                if not transient_retried:
                    transient_retried = True
                    continue
                return ExecutionResult(
                    outcome="FAILED",
                    response=None,
                    final_response_ref=None,
                    final_error_ref=error_ref,
                    attempt_refs=tuple(attempt_refs),
                    attempt_count=attempt,
                    transient_retried=transient_retried,
                    auth_recovered=auth_recovered_for_request,
                    reason_code="TRANSPORT_ERROR",
                )
            response_ref = f"raw/response-{self.sequence:04d}.json"
            # --- v1.5 Track B ---
            response = config_response(request["path"], response)
            self.store.write_json(self.run.path / response_ref, {
                "request_id": request_id,
                "attempt": attempt,
                "response": response,
            })
            attempt_refs.append(response_ref)
            if self._is_auth_expired(response) and not self.auth_recovery_attempted:
                # Set attempt bit BEFORE calling recover_auth so a failed
                # recovery never repeats across siblings in the same Run.
                self.auth_recovery_attempted = True
                recovered = getattr(self.transport, "recover_auth", lambda: False)()
                if recovered:
                    self.auth_recovered = True
                    auth_recovered_for_request = True
                    continue
            if self._is_auth_expired(response):
                self._notify_auth_outcome("AUTH_EXPIRED")
                return ExecutionResult(
                    outcome="FAILED",
                    response=response,
                    final_response_ref=response_ref,
                    final_error_ref=None,
                    attempt_refs=tuple(attempt_refs),
                    attempt_count=attempt,
                    transient_retried=transient_retried,
                    auth_recovered=auth_recovered_for_request,
                    reason_code="AUTH_EXPIRED",
                )
            if self._is_transient_gateway_error(response) and not transient_retried:
                transient_retried = True
                continue
            failed, reason_code = self._failure_response(response)
            if not failed:
                self._notify_auth_outcome("VERIFIED")
            return ExecutionResult(
                outcome="FAILED" if failed else "SUCCESS",
                response=response,
                final_response_ref=response_ref,
                final_error_ref=None,
                attempt_refs=tuple(attempt_refs),
                attempt_count=attempt,
                transient_retried=transient_retried,
                auth_recovered=auth_recovered_for_request,
                reason_code=reason_code,
            )

    def _notify_auth_outcome(self, state: str) -> None:
        callback = self.config.on_upstream_auth_outcome
        if callback is not None:
            try:
                callback(state)
            except Exception:
                pass

    def _pace(self) -> None:
        now = self.clock.time()
        if self.last_start is not None:
            wait = self.config.min_request_interval_seconds - (now - self.last_start)
            if wait > 0:
                self.clock.sleep(wait)
                now = self.clock.time()
        self.last_start = now

    def _request_record(self, request_id: str, request: Dict[str, Any], attempt: int) -> Dict[str, Any]:
        return {
            "request_id": request_id,
            "attempt": attempt,
            "endpoint_id": request.get("endpoint_id"),
            "variant_id": request.get("variant_id", "default"),
            "method": request["method"],
            "path": request["path"],
            "query": request.get("query", {}),
            "body": request.get("body", {}),
            "body_kind": request.get("body_kind", "form"),
            "runtime_surface": request.get("runtime_surface", "CORE"),
            "metadata": {"headers_saved": False, "secret_headers_omitted": True},
        }

    def _is_transient_gateway_error(self, response: Dict[str, Any]) -> bool:
        status = response.get("transport_status", response.get("status"))
        return status in {502, 503, 504}

    def _is_auth_expired(self, response: Dict[str, Any]) -> bool:
        status = response.get("transport_status", response.get("status"))
        code = response.get("code")
        message = str(response.get("message") or response.get("msg") or "").upper()
        return status == 401 or code == "AUTH_EXPIRED" or "AUTH_EXPIRED" in message

    def _failure_response(self, response: Dict[str, Any]) -> tuple[bool, Optional[str]]:
        status = response.get("transport_status", response.get("status"))
        if isinstance(status, int) and status >= 300:
            return True, "UPSTREAM_HTTP_ERROR"
        if response.get("success") is False:
            return True, "BUSINESS_ERROR"
        code = response.get("code")
        if isinstance(code, int) and code not in {0, 200}:
            return True, "BUSINESS_ERROR"
        if isinstance(code, str) and code.upper() not in {"", "OK", "SUCCESS", "0", "200"}:
            return True, "BUSINESS_ERROR"
        return False, None
