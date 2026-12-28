"""Gateway-level per-origin upstream rate limiter and attempt pacer.

Enforces cross-command monotonic rolling-window budgets and minimum attempt
spacing keyed by canonical upstream origin. Classifications come strictly from
validated endpoint registrations, never from caller-supplied labels.
"""
from __future__ import annotations

from collections import deque
from contextlib import contextmanager
from dataclasses import dataclass
import math
import os
from threading import Lock
import time
from typing import Any, Callable, Deque, Dict, Iterator, Mapping, Optional, Sequence, Tuple
import urllib.parse


NS_PER_SECOND = 1_000_000_000
NS_PER_MS = 1_000_000

DEFAULT_WINDOW_SECONDS = 60.0
DEFAULT_LIGHT_PER_WINDOW = 24
DEFAULT_HEAVY_PER_WINDOW = 6
DEFAULT_MIN_ANY_INTERVAL_SECONDS = 2.0
DEFAULT_MIN_HEAVY_INTERVAL_SECONDS = 5.0
DEFAULT_MAX_WAIT_SECONDS = 5.0
DEFAULT_MAX_BUCKETS = 64

# Validated single-object, metadata, and lightweight chart endpoints.
# Every other validated read endpoint conservatively defaults to "heavy".
LIGHT_ENDPOINTS = frozenset({
    ("GET", "/server-api/data/business/getBusinessTree"),
    ("POST", "/server-api/application/charts/response"),
    ("POST", "/server-api/application/charts/error"),
    ("POST", "/server-api/application/charts/throught"),
    ("POST", "/server-api/application/charts/apdex"),
    ("POST", "/server-api/action/trace/detail"),
    ("POST", "/server-api/action/trace/detail/exceptions"),
    ("POST", "/server-api/action/trace/detail/stackTraces"),
    ("POST", "/server-api/action/trace/detail/traceSqlInfo"),
    ("POST", "/server-api/action/trace/detail/snapshotTimeInfo"),
    ("POST", "/server-api/action/trace/detail/queryAgentVersionInfo"),
    ("POST", "/nalarm-api/event/trace"),
    ("POST", "/nalarm-api/event/metric/chart"),
    ("POST", "/nalarm-api/event/trace/triggerChartState"),
    ("POST", "/nalarm-api/event/trace/countState"),
    ("POST", "/nalarm-api/config/setting/pageList"),
    ("POST", "/nalarm-api/config/setting/initView"),
    ("POST", "/server-api/apm/profile/search"),
    ("POST", "/server-api/application/instance/select"),
    ("POST", "/server-api/instance/jvm/chart"),
    ("POST", "/server-api/instance/cpu/chart"),
    ("POST", "/server-api/graph/information"),
    ("POST", "/server-api/graph/query/diagram"),
    ("POST", "/server-api/data/instance/isTingYunAgent"),
    ("POST", "/server-api/health/simpleTrace"),
    ("POST", "/server-api/health/healthLevelStatistics"),
    ("POST", "/server-api/data/business/queryApplicationSetting"),
    ("POST", "/server-api/config/deploy/hosts"),
    ("POST", "/server-api/config/deploy/processinstances"),
    ("POST", "/server-api/error/smart/exceptionTrend/chart"),
    ("POST", "/server-api/webaction/charts/response-quantlie"),
    ("POST", "/server-api/application/ext/charts/response-throught"),
    ("POST", "/server-api/component/chart/time-consuming-percentage"),
})

LIGHT_POST_PREFIXES = (
    "/server-api/application/business/overview/",
    "/sys-api/host/linux/druid/process",
)


class RateLimitError(RuntimeError):
    """Raised when an upstream request cannot be admitted within policy/wait bounds."""

    def __init__(self, retry_after_ms: int, *, scope: str = "upstream", reason_code: str = "RATE_LIMITED"):
        self.retry_after_ms = max(1, int(retry_after_ms))
        self.scope = scope
        self.reason_code = reason_code
        super().__init__(f"{reason_code}:{self.retry_after_ms}ms")

    @property
    def retry_after_seconds(self) -> int:
        return max(1, math.ceil(self.retry_after_ms / 1000.0))

    def to_payload(self) -> Dict[str, Any]:
        return {
            "error": "rate limited",
            "reason_code": self.reason_code,
            "scope": self.scope,
            "retry_after_ms": self.retry_after_ms,
            "actual_request_count": 0,
        }


def canonical_origin(base_url: str) -> str:
    """Normalize an HTTP(S) base URL to a canonical origin bucket key."""
    if not isinstance(base_url, str) or not base_url.strip():
        return ""
    parsed = urllib.parse.urlsplit(base_url.strip())
    scheme = (parsed.scheme or "").lower()
    host = (parsed.hostname or "").lower()
    if scheme not in {"http", "https"} or not host:
        return ""
    try:
        port = parsed.port
    except ValueError:
        return ""
    default_port = 80 if scheme == "http" else 443
    host_display = f"[{host}]" if ":" in host else host
    if port is None or port == default_port:
        return f"{scheme}://{host_display}"
    return f"{scheme}://{host_display}:{port}"


def classify_endpoint(method: str, path: str, variant_id: Optional[str] = None) -> str:
    """Classify a validated upstream read endpoint as 'light' or 'heavy'."""
    upper_method = str(method or "").upper()
    clean_path = str(path or "")
    # Overview endpoints with different variants are always heavy aggregation queries.
    if clean_path == "/server-api/graph/query/overview":
        return "heavy"
    if (upper_method, clean_path) in LIGHT_ENDPOINTS:
        return "light"
    if upper_method == "POST" and any(clean_path.startswith(prefix) for prefix in LIGHT_POST_PREFIXES):
        return "light"
    return "heavy"


def classify_request(request: Mapping[str, Any]) -> str:
    return classify_endpoint(
        str(request.get("method", "")),
        str(request.get("path", "")),
        variant_id=request.get("variant_id"),
    )


@dataclass
class Reservation:
    """Short pre-admission reservation for one command's logical steps."""

    origin: str
    remaining_total: int
    remaining_heavy: int
    released: bool = False

    def has_slot(self, kind: str) -> bool:
        if self.released or self.remaining_total <= 0:
            return False
        if kind == "heavy":
            return self.remaining_heavy > 0
        return True

    def consume(self, kind: str) -> bool:
        if not self.has_slot(kind):
            return False
        self.remaining_total -= 1
        if kind == "heavy":
            self.remaining_heavy -= 1
        return True


class OriginBucket:
    """Rolling-window state for a single canonical upstream origin."""

    def __init__(self) -> None:
        self.lock = Lock()
        self.last_any_ns: Optional[int] = None
        self.last_heavy_ns: Optional[int] = None
        self.starts: Deque[int] = deque()
        self.heavy_starts: Deque[int] = deque()
        self.reserved_total: int = 0
        self.reserved_heavy: int = 0
        self.in_flight: int = 0

    def prune(self, now_ns: int, window_ns: int) -> None:
        cutoff = now_ns - window_ns
        while self.starts and self.starts[0] <= cutoff:
            self.starts.popleft()
        while self.heavy_starts and self.heavy_starts[0] <= cutoff:
            self.heavy_starts.popleft()

    def is_idle(self, now_ns: int, window_ns: int) -> bool:
        self.prune(now_ns, window_ns)
        return (
            not self.starts
            and not self.heavy_starts
            and self.reserved_total == 0
            and self.reserved_heavy == 0
            and self.in_flight == 0
        )


def _env_int(name: str, default: int, *, minimum: int, maximum: int) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw.strip())
    except ValueError:
        return default
    return max(minimum, min(maximum, value))


def _env_float(name: str, default: float, *, minimum: float, maximum: float) -> float:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = float(raw.strip())
    except ValueError:
        return default
    if not math.isfinite(value):
        return default
    return max(minimum, min(maximum, value))


class UpstreamGovernor:
    """Process-wide per-origin upstream rate limiter and attempt pacer."""

    def __init__(
        self,
        *,
        window_seconds: float = DEFAULT_WINDOW_SECONDS,
        max_total_per_window: int = DEFAULT_LIGHT_PER_WINDOW,
        max_heavy_per_window: int = DEFAULT_HEAVY_PER_WINDOW,
        min_any_interval_seconds: float = DEFAULT_MIN_ANY_INTERVAL_SECONDS,
        min_heavy_interval_seconds: float = DEFAULT_MIN_HEAVY_INTERVAL_SECONDS,
        max_wait_seconds: float = DEFAULT_MAX_WAIT_SECONDS,
        max_buckets: int = DEFAULT_MAX_BUCKETS,
        monotonic_ns: Callable[[], int] = time.monotonic_ns,
        sleep: Callable[[float], None] = time.sleep,
        enabled: bool = True,
    ) -> None:
        self.window_ns = max(1, int(round(window_seconds * NS_PER_SECOND)))
        self.max_total = max(1, int(max_total_per_window))
        self.max_heavy = max(1, min(self.max_total, int(max_heavy_per_window)))
        self.min_any_interval_ns = max(0, int(round(min_any_interval_seconds * NS_PER_SECOND)))
        self.min_heavy_interval_ns = max(0, int(round(min_heavy_interval_seconds * NS_PER_SECOND)))
        self.max_wait_ns = max(0, int(round(max_wait_seconds * NS_PER_SECOND)))
        self.max_buckets = max(1, int(max_buckets))
        self._monotonic_ns = monotonic_ns
        self._sleep = sleep
        self.enabled = bool(enabled)
        self._buckets_lock = Lock()
        self._buckets: Dict[str, OriginBucket] = {}

    @classmethod
    def from_env(cls) -> "UpstreamGovernor":
        enabled = os.getenv("TY_GOVERNOR_ENABLED", "1").strip().lower() not in {"0", "false", "no", "off"}
        return cls(
            window_seconds=DEFAULT_WINDOW_SECONDS,
            max_total_per_window=_env_int("TY_RATE_LIGHT_PER_MIN", DEFAULT_LIGHT_PER_WINDOW, minimum=1, maximum=120),
            max_heavy_per_window=_env_int("TY_RATE_HEAVY_PER_MIN", DEFAULT_HEAVY_PER_WINDOW, minimum=1, maximum=60),
            min_any_interval_seconds=_env_float("TY_RATE_MIN_ANY_SEC", DEFAULT_MIN_ANY_INTERVAL_SECONDS, minimum=0.0, maximum=30.0),
            min_heavy_interval_seconds=_env_float("TY_RATE_MIN_HEAVY_SEC", DEFAULT_MIN_HEAVY_INTERVAL_SECONDS, minimum=0.0, maximum=60.0),
            max_wait_seconds=_env_float("TY_RATE_MAX_WAIT_MS", DEFAULT_MAX_WAIT_SECONDS * 1000.0, minimum=0.0, maximum=30_000.0) / 1000.0,
            enabled=enabled,
        )

    def _get_bucket(self, origin: str) -> OriginBucket:
        key = canonical_origin(origin)
        if not key:
            raise ValueError("invalid upstream origin")
        with self._buckets_lock:
            bucket = self._buckets.get(key)
            if bucket is not None:
                return bucket
            if len(self._buckets) >= self.max_buckets:
                now_ns = self._monotonic_ns()
                reclaimable = []
                for existing_key, existing_bucket in self._buckets.items():
                    with existing_bucket.lock:
                        if existing_bucket.is_idle(now_ns, self.window_ns):
                            reclaimable.append(existing_key)
                for existing_key in reclaimable:
                    self._buckets.pop(existing_key, None)
                if len(self._buckets) >= self.max_buckets:
                    raise RateLimitError(self.window_ns // NS_PER_MS, scope="upstream")
            bucket = OriginBucket()
            self._buckets[key] = bucket
            return bucket

    def reserve(self, origin: str, classes: Sequence[str]) -> Optional[Reservation]:
        """Pre-admit and reserve logical upstream steps before creating a Run."""
        if not self.enabled:
            return None
        normalized = tuple("light" if item == "light" else "heavy" for item in classes)
        if not normalized:
            return None
        key = canonical_origin(origin)
        if not key:
            return None
        bucket = self._get_bucket(key)
        need_total = len(normalized)
        need_heavy = sum(1 for item in normalized if item == "heavy")
        first_kind = normalized[0]

        with bucket.lock:
            now_ns = self._monotonic_ns()
            bucket.prune(now_ns, self.window_ns)
            wait_ns = self._window_wait_ns(bucket, now_ns, need_total, need_heavy)
            if wait_ns > self.max_wait_ns:
                raise RateLimitError(math.ceil(wait_ns / NS_PER_MS))
            spacing_ns = self._spacing_wait_ns(bucket, now_ns, first_kind)
            if spacing_ns > self.max_wait_ns:
                raise RateLimitError(math.ceil(spacing_ns / NS_PER_MS))
            # Never oversubscribe the rolling window beyond max_total / max_heavy.
            if wait_ns > 0:
                raise RateLimitError(math.ceil(wait_ns / NS_PER_MS))
            bucket.reserved_total += need_total
            bucket.reserved_heavy += need_heavy
            return Reservation(origin=key, remaining_total=need_total, remaining_heavy=need_heavy)

    def reserve_extra(self, origin: str, request: Mapping[str, Any]) -> Optional[Reservation]:
        """Reserve a single unbudgeted attempt (e.g., retry) before writing raw."""
        if not self.enabled:
            return None
        return self.reserve(origin, (classify_request(request),))

    def release(self, reservation: Optional[Reservation]) -> None:
        """Release only unspent reserved slots; committed starts are never refunded."""
        if reservation is None or reservation.released:
            return
        with self._buckets_lock:
            bucket = self._buckets.get(reservation.origin)
        if bucket is None:
            reservation.released = True
            return
        with bucket.lock:
            if not reservation.released:
                bucket.reserved_total = max(0, bucket.reserved_total - reservation.remaining_total)
                bucket.reserved_heavy = max(0, bucket.reserved_heavy - reservation.remaining_heavy)
                reservation.remaining_total = 0
                reservation.remaining_heavy = 0
                reservation.released = True

    @contextmanager
    def acquire_attempt(
        self,
        origin: str,
        request: Mapping[str, Any],
        *,
        reservation: Optional[Reservation] = None,
    ) -> Iterator[None]:
        """Gate one real transport attempt at the pre-send boundary."""
        if not self.enabled:
            yield
            return
        key = canonical_origin(origin)
        if not key:
            yield
            return
        kind = classify_request(request)
        bucket = self._get_bucket(key)
        started_wait_ns = self._monotonic_ns()

        while True:
            sleep_ns = 0
            with bucket.lock:
                now_ns = self._monotonic_ns()
                bucket.prune(now_ns, self.window_ns)
                use_reservation = (
                    reservation is not None
                    and reservation.origin == key
                    and reservation.has_slot(kind)
                )
                extra_total = 0 if use_reservation else 1
                extra_heavy = 0 if (use_reservation or kind != "heavy") else 1
                win_wait_ns = self._window_wait_ns(bucket, now_ns, extra_total, extra_heavy)
                space_wait_ns = self._spacing_wait_ns(bucket, now_ns, kind)
                needed_ns = max(win_wait_ns, space_wait_ns)
                if bucket.in_flight > 0:
                    needed_ns = max(needed_ns, 50 * NS_PER_MS)
                elapsed_ns = max(0, now_ns - started_wait_ns)
                if needed_ns == 0:
                    if use_reservation and reservation is not None:
                        reservation.consume(kind)
                        bucket.reserved_total = max(0, bucket.reserved_total - 1)
                        if kind == "heavy":
                            bucket.reserved_heavy = max(0, bucket.reserved_heavy - 1)
                    bucket.starts.append(now_ns)
                    bucket.last_any_ns = now_ns
                    if kind == "heavy":
                        bucket.heavy_starts.append(now_ns)
                        bucket.last_heavy_ns = now_ns
                    bucket.in_flight += 1
                    break
                if elapsed_ns + needed_ns > self.max_wait_ns:
                    raise RateLimitError(math.ceil(needed_ns / NS_PER_MS))
                sleep_ns = needed_ns
            self._sleep(sleep_ns / NS_PER_SECOND)

        try:
            yield
        finally:
            with bucket.lock:
                bucket.in_flight = max(0, bucket.in_flight - 1)

    def snapshot(self, origin: str) -> Dict[str, Any]:
        """Non-mutating telemetry for tests and diagnostics."""
        key = canonical_origin(origin)
        with self._buckets_lock:
            bucket = self._buckets.get(key)
        if bucket is None:
            return {
                "origin": key,
                "active_total": 0,
                "active_heavy": 0,
                "reserved_total": 0,
                "reserved_heavy": 0,
                "in_flight": 0,
                "max_total": self.max_total,
                "max_heavy": self.max_heavy,
            }
        with bucket.lock:
            now_ns = self._monotonic_ns()
            bucket.prune(now_ns, self.window_ns)
            return {
                "origin": key,
                "active_total": len(bucket.starts),
                "active_heavy": len(bucket.heavy_starts),
                "reserved_total": bucket.reserved_total,
                "reserved_heavy": bucket.reserved_heavy,
                "in_flight": bucket.in_flight,
                "max_total": self.max_total,
                "max_heavy": self.max_heavy,
            }

    def _window_wait_ns(self, bucket: OriginBucket, now_ns: int, need_total: int, need_heavy: int) -> int:
        wait_ns = 0
        overflow_total = len(bucket.starts) + bucket.reserved_total + need_total - self.max_total
        if overflow_total > 0:
            if overflow_total <= len(bucket.starts):
                wait_ns = max(wait_ns, bucket.starts[overflow_total - 1] + self.window_ns - now_ns)
            else:
                wait_ns = max(wait_ns, self.window_ns)
        if need_heavy > 0:
            overflow_heavy = len(bucket.heavy_starts) + bucket.reserved_heavy + need_heavy - self.max_heavy
            if overflow_heavy > 0:
                if overflow_heavy <= len(bucket.heavy_starts):
                    wait_ns = max(wait_ns, bucket.heavy_starts[overflow_heavy - 1] + self.window_ns - now_ns)
                else:
                    wait_ns = max(wait_ns, self.window_ns)
        return max(0, wait_ns)

    def _spacing_wait_ns(self, bucket: OriginBucket, now_ns: int, kind: str) -> int:
        wait_ns = 0
        if bucket.last_any_ns is not None and self.min_any_interval_ns > 0:
            wait_ns = max(wait_ns, bucket.last_any_ns + self.min_any_interval_ns - now_ns)
        if kind == "heavy" and bucket.last_heavy_ns is not None and self.min_heavy_interval_ns > 0:
            wait_ns = max(wait_ns, bucket.last_heavy_ns + self.min_heavy_interval_ns - now_ns)
        return max(0, wait_ns)
