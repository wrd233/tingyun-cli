"""Remove credentials before evidence persistence, including reflected values."""
import re
import json

from .projection import sanitize_projection

_PRIVATE = re.compile(r'authorization|cookie|password|passwd|pwd|token|secret|credential|apikey|logak|logsk|username|account|loginname|sessionid', re.I)


def _is_redacted_marker(value) -> bool:
    return (
        isinstance(value, dict)
        and set(value) == {"configured", "value"}
        and isinstance(value["configured"], bool)
        and value["value"] == "<redacted>"
    )


def scrub(value, *secrets):
    if isinstance(value, dict):
        # --- v1.5 Track B ---
        if value.keys() & {"logAk", "logSk", "hookUrlOrKey", "recipientEmail", "recipientSms",
                           "enterpriseWechatId", "mobileNo", "email"}:
            from .normalize_config import redact_config
            value = redact_config(value)
        return {
            key: child if _is_redacted_marker(child) else scrub(child, *secrets)
            for key, child in value.items()
            if (_is_redacted_marker(child) or not _PRIVATE.search(re.sub('[^a-zA-Z]', '', str(key))))
            and scrub(str(key), *secrets) == str(key)
        }
    if isinstance(value, list):
        return [scrub(child, *secrets) for child in value]
    if isinstance(value, str):
        if value.lstrip().startswith(("{", "[")) and _PRIVATE.search(value):
            try:
                return json.dumps(scrub(json.loads(value), *secrets), ensure_ascii=False)
            except ValueError:
                return "<redacted>"
        value = re.sub(r"(?i)\b(logAk|logSk|token)\s*[:=]\s*[^\s,;&]+", "<redacted>", value)
        value = re.sub(r"(?i)(https?://[^/\s]+/(?:[^/\s]+/)*(?:hook|webhook|hooks))[/\?][^\s]+",
                       r"\1/<redacted>", value)
        for secret in secrets:
            if secret:
                for part in (secret, secret.split(' ', 1)[-1]):
                    if value == part or len(part) >= 8:
                        value = value.replace(part, '<redacted>')
        return sanitize_projection(value)
    return value
