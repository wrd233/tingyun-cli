"""Remove credentials before evidence persistence, including reflected values."""
import re
import json

from .projection import sanitize_projection

_PRIVATE = re.compile(r'authorization|cookie|password|passwd|pwd|token|secret|credential|apikey|username|account|loginname|sessionid', re.I)


def scrub(value, *secrets):
    if isinstance(value, dict):
        # --- v1.5 Track B ---
        if value.keys() & {"logAk", "logSk", "hookUrlOrKey", "recipientEmail", "recipientSms",
                           "enterpriseWechatId", "mobileNo", "email"}:
            from .normalize_config import redact_config
            value = redact_config(value)
        return {key: scrub(child, *secrets) for key, child in value.items()
                if not _PRIVATE.search(re.sub('[^a-zA-Z]', '', str(key)))
                and scrub(str(key), *secrets) == str(key)}
    if isinstance(value, list):
        return [scrub(child, *secrets) for child in value]
    if isinstance(value, str):
        if value.lstrip().startswith(("{", "[")) and _PRIVATE.search(value):
            try:
                return json.dumps(scrub(json.loads(value), *secrets), ensure_ascii=False)
            except ValueError:
                return "<redacted>"
        for secret in secrets:
            if secret:
                for part in (secret, secret.split(' ', 1)[-1]):
                    if value == part or len(part) >= 8:
                        value = value.replace(part, '<redacted>')
        return sanitize_projection(value)
    return value
