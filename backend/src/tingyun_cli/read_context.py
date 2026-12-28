"""In-memory scoped read context, private redaction vault, auth lifecycle, and
opt-in short-TTL finalized Run pointer reuse cache for the local gateway.

All state is process-local RAM only. Raw credentials never enter public DTOs,
cache keys, logs, or persisted Run artifacts.
"""
from __future__ import annotations

from collections import OrderedDict, deque
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
from threading import Lock
import time
from typing import Any, Callable, Deque, Dict, Iterable, List, Mapping, Optional, Tuple

from . import __version__
from .config import Config
from .item_catalog import ItemCatalogError, artifact_declarations, declared_artifact_path, read_object, safe_run_path, validate_manifest_run_id
from .transitions import TRANSITION_CONTRACT_VERSION
from .upstream_governor import NS_PER_MS, NS_PER_SECOND, canonical_origin


DEFAULT_LIGHT_REUSE_TTL_SECONDS = 15.0
DEFAULT_HEAVY_REUSE_TTL_SECONDS = 30.0
DEFAULT_MAX_REUSE_ENTRIES = 128
MAX_VAULT_SECRETS = 64


def _sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _flag_enabled(name: str, default: bool = True) -> bool:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() not in {"0", "false", "no", "off"}


@dataclass(frozen=True)
class ScopeBinding:
    """Non-secret scope identity derived strictly from an authenticated provider session."""

    canonical_origin: str
    account_fingerprint: str
    tls_policy: str  # "verified_tls" | "private_insecure" | "plain_http" | "unconfigured"
    configured: bool
    has_token: bool
    epoch_tag: Optional[str] = None

    @property
    def isolation_key(self) -> Tuple[str, str, str]:
        return (self.canonical_origin, self.account_fingerprint, self.tls_policy)

    @property
    def full_key(self) -> Tuple[str, str, str, Optional[str]]:
        return (self.canonical_origin, self.account_fingerprint, self.tls_policy, self.epoch_tag)

    def public_summary(self) -> Dict[str, Any]:
        return {
            "configured": self.configured,
            "has_token": self.has_token,
            "tls_policy": self.tls_policy,
        }


def scope_from_session(session: Mapping[str, Any], *, epoch_tag: Optional[str] = None) -> ScopeBinding:
    base = str(session.get("base") or "").strip()
    origin = canonical_origin(base) if base else ""
    configured = bool(origin)
    account = str(session.get("account") or "")
    token = str(session.get("token") or "")
    insecure_tls = bool(session.get("insecure_tls"))
    if not configured:
        tls_policy = "unconfigured"
    elif origin.startswith("http://"):
        tls_policy = "plain_http"
    elif insecure_tls:
        tls_policy = "private_insecure"
    else:
        tls_policy = "verified_tls"
    account_fp = _sha256_hex(f"acct:{origin}:{account}") if configured else "unconfigured"
    return ScopeBinding(
        canonical_origin=origin,
        account_fingerprint=account_fp,
        tls_policy=tls_policy,
        configured=configured,
        has_token=bool(token),
        epoch_tag=epoch_tag,
    )


def compute_run_fingerprint(data_root: Path, run_id: str) -> Optional[Tuple[str, Dict[str, Any], int]]:
    """Verify a finalized Run is complete, all-SUCCESS, non-empty, and return its fingerprint.

    Never reads `.inflight`. Returns `(sha256_hex, manifest, total_item_count)`
    if and only if EVERY declared artifact exists, parses cleanly, has
    `status == "SUCCESS"`, and contains at least one item; otherwise returns None.
    """
    try:
        run_path = safe_run_path(data_root, run_id)
        manifest_path = run_path / "manifest.json"
        if not manifest_path.is_file() or manifest_path.is_symlink():
            return None
        manifest = read_object(manifest_path, "MALFORMED_MANIFEST")
        validate_manifest_run_id(manifest, run_id)
    except (ItemCatalogError, OSError):
        return None
    if manifest.get("overall") != "SUCCESS":
        return None
    declarations = artifact_declarations(manifest)
    if not declarations:
        return None

    hasher = hashlib.sha256()
    try:
        hasher.update(manifest_path.read_bytes())
    except OSError:
        return None
    total_items = 0
    for decl in declarations:
        if decl.get("status") != "SUCCESS":
            return None
        try:
            evidence_path = declared_artifact_path(run_path, decl)
            if not evidence_path.is_file() or evidence_path.is_symlink():
                return None
            raw_bytes = evidence_path.read_bytes()
            artifact = json.loads(raw_bytes.decode("utf-8"))
        except (ItemCatalogError, OSError, UnicodeDecodeError, json.JSONDecodeError):
            return None
        if not isinstance(artifact, dict) or artifact.get("status") != "SUCCESS":
            return None
        data = artifact.get("data")
        items = data.get("items") if isinstance(data, Mapping) else None
        if not isinstance(items, list) or len(items) == 0:
            return None
        total_items += len(items)
        hasher.update(b"\0")
        hasher.update(str(decl.get("path")).encode("utf-8"))
        hasher.update(b"\0")
        hasher.update(raw_bytes)
    if total_items <= 0:
        return None
    return hasher.hexdigest(), manifest, total_items


@dataclass(frozen=True)
class CachedRunPointer:
    run_id: str
    command: str
    scope_key: Tuple[str, str, str, Optional[str]]
    committed_at_ns: int
    expires_at_ns: int
    fingerprint: str
    original_live_request_count: int
    requested_window_source: str
    receipt_base: Dict[str, Any]


class ScopedRunCache:
    """In-memory LRU[128] pointer cache for explicitly opted-in Run reuse.

    Stores only immutable finalized Run references (never raw payloads, tokens,
    or filesystem paths). Re-verifies scope, epoch, expiry, and on-disk
    integrity on every hit.
    """

    def __init__(
        self,
        *,
        max_entries: int = DEFAULT_MAX_REUSE_ENTRIES,
        light_ttl_seconds: float = DEFAULT_LIGHT_REUSE_TTL_SECONDS,
        heavy_ttl_seconds: float = DEFAULT_HEAVY_REUSE_TTL_SECONDS,
        monotonic_ns: Callable[[], int] = time.monotonic_ns,
        enabled: Optional[bool] = None,
    ) -> None:
        self.max_entries = max(1, int(max_entries))
        self.light_ttl_ns = max(1, int(round(light_ttl_seconds * NS_PER_SECOND)))
        self.heavy_ttl_ns = max(1, int(round(heavy_ttl_seconds * NS_PER_SECOND)))
        self._monotonic_ns = monotonic_ns
        self.enabled = _flag_enabled("TY_RUN_REUSE_ENABLED", True) if enabled is None else bool(enabled)
        self._lock = Lock()
        self._entries: "OrderedDict[str, CachedRunPointer]" = OrderedDict()

    def build_key(
        self,
        *,
        scope: ScopeBinding,
        command: str,
        canonical_params: Mapping[str, Any],
        window_signature: Mapping[str, Any],
        source_identity: Optional[Mapping[str, Any]] = None,
    ) -> str:
        payload = {
            "scope": list(scope.full_key),
            "runtime_version": __version__,
            "transition_contract_version": TRANSITION_CONTRACT_VERSION,
            "command": command,
            "params": canonical_params,
            "window": window_signature,
            "source_identity": source_identity or {},
        }
        return _sha256_hex(json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False))

    def lookup(
        self,
        key: str,
        *,
        data_root: Path,
        expected_scope: ScopeBinding,
    ) -> Optional[Dict[str, Any]]:
        if not self.enabled:
            return None
        now_ns = self._monotonic_ns()
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return None
            if now_ns >= entry.expires_at_ns or entry.scope_key != expected_scope.full_key:
                self._entries.pop(key, None)
                return None
            self._entries.move_to_end(key)

        verified = compute_run_fingerprint(data_root, entry.run_id)
        if verified is None or verified[0] != entry.fingerprint:
            with self._lock:
                self._entries.pop(key, None)
            return None

        age_ms = max(0, (now_ns - entry.committed_at_ns) // NS_PER_MS)
        receipt = json.loads(json.dumps(entry.receipt_base))
        receipt.update({
            "reused": True,
            "new_run_created": False,
            "actual_request_count": 0,
            "original_live_request_count": entry.original_live_request_count,
            "cache_age_ms": age_ms,
            "requested_window_source": entry.requested_window_source,
        })
        return receipt

    def put(
        self,
        key: str,
        *,
        data_root: Path,
        scope: ScopeBinding,
        command: str,
        run_id: str,
        receipt: Mapping[str, Any],
        is_heavy: bool,
        requested_window_source: str,
    ) -> bool:
        if not self.enabled or not run_id:
            return False
        verified = compute_run_fingerprint(data_root, run_id)
        if verified is None:
            return False
        fingerprint, manifest, _count = verified
        now_ns = self._monotonic_ns()
        ttl_ns = self.heavy_ttl_ns if is_heavy else self.light_ttl_ns
        # Store strictly a sanitized public receipt copy (no local paths).
        clean_receipt = {
            k: v
            for k, v in receipt.items()
            if k in {"schema_version", "command", "status", "run_id", "artifact_summary"}
        }
        pointer = CachedRunPointer(
            run_id=run_id,
            command=command,
            scope_key=scope.full_key,
            committed_at_ns=now_ns,
            expires_at_ns=now_ns + ttl_ns,
            fingerprint=fingerprint,
            original_live_request_count=int(manifest.get("live_request_count", 0)),
            requested_window_source=requested_window_source,
            receipt_base=clean_receipt,
        )
        with self._lock:
            self._entries[key] = pointer
            self._entries.move_to_end(key)
            while len(self._entries) > self.max_entries:
                self._entries.popitem(last=False)
        return True

    def invalidate_all(self) -> None:
        with self._lock:
            self._entries.clear()

    def invalidate_scope(self, isolation_key: Tuple[str, str, str]) -> None:
        with self._lock:
            stale = [k for k, v in self._entries.items() if v.scope_key[:3] == isolation_key]
            for k in stale:
                self._entries.pop(k, None)

    def size(self) -> int:
        with self._lock:
            return len(self._entries)


class SessionStateTracker:
    """Tracks authenticated provider scope, private redaction vault, and auth lifecycle.

    Enables 0-Provider-IPC local reads ONLY when the caller proves an unchanged
    host session epoch matching an already-verified provider handshake AND the
    gateway holds equal-strength private redaction values in RAM.
    """

    def __init__(
        self,
        *,
        run_cache: Optional[ScopedRunCache] = None,
        monotonic_ns: Callable[[], int] = time.monotonic_ns,
        fast_path_enabled: Optional[bool] = None,
    ) -> None:
        self._lock = Lock()
        self._run_cache = run_cache
        self._monotonic_ns = monotonic_ns
        self.fast_path_enabled = (
            _flag_enabled("TY_LOCAL_FAST_PATH", True)
            if fast_path_enabled is None
            else bool(fast_path_enabled)
        )
        self._provider_status: str = "UNVERIFIED"  # UNVERIFIED | EXPLICIT_EMPTY | CONFIGURED | UNAVAILABLE
        self._verified_epoch_tag: Optional[str] = None
        self._scope: Optional[ScopeBinding] = None
        self._current_token: Optional[str] = None
        self._auth_state: str = "UNKNOWN"  # UNKNOWN | NOT_CONFIGURED | CONFIGURED_UNVERIFIED | LAST_VERIFIED | AUTH_EXPIRED
        self._auth_state_at_ns: Optional[int] = None
        self._private_vault: Deque[str] = deque(maxlen=MAX_VAULT_SECRETS)
        self._vault_seen: set = set()

    def _remember_secrets_locked(self, values: Iterable[Any]) -> None:
        for value in values:
            if not isinstance(value, str) or not value:
                continue
            if value in self._vault_seen:
                continue
            if len(self._private_vault) >= MAX_VAULT_SECRETS:
                evicted = self._private_vault.popleft()
                self._vault_seen.discard(evicted)
            self._private_vault.append(value)
            self._vault_seen.add(value)

    def record_provider_session(
        self,
        session: Mapping[str, Any],
        *,
        private_values: Iterable[Any] = (),
        epoch_tag: Optional[str] = None,
    ) -> ScopeBinding:
        new_scope = scope_from_session(session, epoch_tag=epoch_tag)
        token = session.get("token") if isinstance(session.get("token"), str) else None
        account = session.get("account") if isinstance(session.get("account"), str) else None
        now_ns = self._monotonic_ns()
        invalidate_cache = False
        with self._lock:
            prev_scope = self._scope
            prev_token = self._current_token
            self._remember_secrets_locked((*private_values, token, account))
            self._scope = new_scope
            self._current_token = token or None
            self._verified_epoch_tag = epoch_tag if epoch_tag else None
            self._provider_status = "CONFIGURED" if new_scope.configured else "EXPLICIT_EMPTY"

            scope_changed = prev_scope is None or prev_scope.isolation_key != new_scope.isolation_key
            epoch_changed = prev_scope is None or prev_scope.epoch_tag != new_scope.epoch_tag
            token_changed = prev_token != self._current_token

            if scope_changed or epoch_changed:
                invalidate_cache = True
            if not new_scope.configured or not new_scope.has_token:
                self._auth_state = "NOT_CONFIGURED"
                self._auth_state_at_ns = now_ns
                invalidate_cache = True
            elif scope_changed or token_changed or self._auth_state in {"UNKNOWN", "NOT_CONFIGURED"}:
                # Configuring/re-capturing a token does NOT prove upstream validity.
                self._auth_state = "CONFIGURED_UNVERIFIED"
                self._auth_state_at_ns = now_ns
        if invalidate_cache and self._run_cache is not None:
            self._run_cache.invalidate_all()
        return new_scope

    def record_provider_error(self) -> None:
        with self._lock:
            self._provider_status = "UNAVAILABLE"
            self._verified_epoch_tag = None
            self._current_token = None
        if self._run_cache is not None:
            self._run_cache.invalidate_all()

    def record_upstream_auth_outcome(self, expected_scope: Optional[ScopeBinding], outcome: str) -> None:
        """Apply an observed upstream auth outcome strictly to the matching scope/epoch."""
        if expected_scope is None or outcome not in {"VERIFIED", "AUTH_EXPIRED"}:
            return
        now_ns = self._monotonic_ns()
        invalidate = False
        with self._lock:
            if self._scope is None or self._scope.full_key != expected_scope.full_key:
                # Ignore stale / late responses from a superseded scope or epoch.
                return
            if outcome == "VERIFIED":
                self._auth_state = "LAST_VERIFIED"
                self._auth_state_at_ns = now_ns
            elif outcome == "AUTH_EXPIRED":
                self._auth_state = "AUTH_EXPIRED"
                self._auth_state_at_ns = now_ns
                invalidate = True
        if invalidate and self._run_cache is not None:
            self._run_cache.invalidate_all()

    def can_use_local_fast_path(self, request_epoch_tag: Optional[str]) -> bool:
        if not self.fast_path_enabled or not request_epoch_tag:
            return False
        with self._lock:
            return (
                self._provider_status in {"EXPLICIT_EMPTY", "CONFIGURED"}
                and self._scope is not None
                and self._verified_epoch_tag is not None
                and self._verified_epoch_tag == request_epoch_tag
            )

    def build_local_config(self, data_root: Path) -> Optional[Config]:
        with self._lock:
            if self._scope is None or self._provider_status not in {"EXPLICIT_EMPTY", "CONFIGURED"}:
                return None
            scope = self._scope
            token = self._current_token
            vault = tuple(self._private_vault)
        return Config(
            base_url=scope.canonical_origin if scope.configured else "",
            data_root=data_root,
            token_provider=(lambda t=token: t),
            insecure_tls=(scope.tls_policy == "private_insecure"),
            private_values=vault,
        )

    def private_values(self) -> Tuple[str, ...]:
        with self._lock:
            return tuple(self._private_vault)

    def current_scope(self) -> Optional[ScopeBinding]:
        with self._lock:
            return self._scope

    def auth_state(self) -> str:
        with self._lock:
            return self._auth_state

    def status_metadata(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "auth_state": self._auth_state,
                "provider_state": self._provider_status,
                "tls_policy": self._scope.tls_policy if self._scope else "unconfigured",
            }
