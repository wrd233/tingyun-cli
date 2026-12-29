"""Management data is scrubbed before Raw persistence and again at projection."""
import math
import re
from urllib.parse import urlsplit

from .config_sources import CONFIG_ROUTES, PROBLEM_PATH, config_route_endpoints, numeric_id, valid_identity

_PATHS = {path for _, path in config_route_endpoints()}
_MASK = "<redacted>"
_PRIVATE = re.compile(r"logak|logsk|accesskey|privatekey|webhookkey|authkey|signature|customheaders|^header$|"
                      r"password|passwd|token|secret|credential|authorization|cookie|apikey|^ak$|^sk$")
_PII = {"email": "has_email", "recipientemail": "has_email", "mobileno": "has_mobile",
        "recipientsms": "has_mobile", "enterprisewechatid": "has_im", "phone": "has_mobile",
        "mobile": "has_mobile", "wechatid": "has_im"}
_CONTACT = re.compile(r"[^\s@]{1,128}@[^\s@]+|(?<!\d)(?:\+?86[- ]?)?1[3-9]\d{9}(?!\d)")
_GROUPS = {
    "logTrace": "log", "sql": "sql", "stack": "stack", "sampling": "sampl",
    "slowCalltree": "slow", "hotspot": "hotspot", "errorCollector": "error|exception|statuscode",
    "resource": "resource|cpu|memory|gc", "dataItem": "dataitem|itemdata|param|customerindex",
    "trace": "trace|monitoring|timeout|action|apdex",
}


def safe_url(value):
    try:
        url = urlsplit(str(value))
        host = url.hostname or ""
        if url.scheme in ("http", "https") and re.fullmatch(r"[a-z0-9.-]+", host):
            return url.scheme + "://" + host + "/" + _MASK
    except ValueError:
        pass
    return _MASK


def redact_config(value):
    """Idempotent. Do not keep recipient names, template text, headers or URL tails."""
    if isinstance(value, list):
        return [redact_config(v) for v in value]
    if isinstance(value, dict):
        result = {}
        contact = any(re.sub("[^a-z]", "", str(k).lower()) in _PII for k in value)
        for key, child in value.items():
            norm = re.sub("[^a-z]", "", str(key).lower())
            if _CONTACT.search(str(key)) or "://" in str(key):
                continue
            if norm in _PII:
                flag = _PII[norm]
                result[flag] = result.get(flag, False) or bool(child)
            elif norm in ("cusuniqueidentify", "realname", "cuser", "muser") or (contact and norm == "name"):
                continue
            elif _PRIVATE.search(norm):
                present = child.get("configured") if isinstance(child, dict) and "configured" in child else child
                result[key] = {"configured": bool(present), "value": _MASK}
            elif ("url" in norm or norm in ("webhook", "thirdpartlink")) and isinstance(child, str):
                result[key] = safe_url(child) if child else ""
            elif norm == "content" and isinstance(child, str) and ("channelTypeId" in value or "mediaType" in value):
                result[key] = _MASK if child else ""
            elif norm in ("title", "notificationactiontext", "originmessage",
                          "customtags", "normalizedtags", "remark") and isinstance(child, str) and child:
                result[key] = _MASK
            else:
                result[key] = redact_config(child)
        return result
    if isinstance(value, str):
        if "://" in value:
            return safe_url(value)
        if value.lstrip().startswith(("{", "[")) or re.search(r"(?i)(log[as]k|enterprisewechatid)\s*[:=]", value):
            return _MASK
        if "@" in value or re.search(r"\d{11}", value):
            return _CONTACT.sub(_MASK, value)
        return value
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def config_response(path, response):
    if path in _PATHS or path.startswith(PROBLEM_PATH):
        return redact_config(response)
    return response


def _rows(mode, response, extra):
    if mode == "web-profile":
        data = {k: v for k, v in response.items() if k not in ("transport_status", "code", "status", "success", "msg")}
    elif mode in ("recipient-groups", "recipients"):
        data = response
    elif mode in ("list", "error-list"):
        data = response["pageResult"]
    elif mode == "source-list":
        data = response["list"]
    else:
        data = response["data"]
    if data in (None, [], {}):
        return []
    if mode == "default-policies":
        return [dict(row, product=product) for product, policies in data.items() for row in policies]
    if mode == "reset-time" and type(data) in (int, float, str):
        return [{"resetTime": data}]
    if mode in ("by-status", "by-source", "resolve-chart"):
        return [s for s in data["series"] if s["data"]]
    if isinstance(data, dict):
        key = {"action-naming": "actionNamingList", "custom-indicators": "customIndicatorsList",
               "logback-global": "logPlatForms", "logback-biz": "logRepos", "app-items": "dataItemList",
               "basic": "content", "notify-template-init": "bean", "app-on": "result", "app-off": "result",
               "biz-on": "result", "biz-off": "result"}.get(mode)
        if mode in ("biz", "codes", "ignore-class", "msg", "pages"):
            key = "items"
        if key:
            data = data[key]
        if isinstance(data, dict) and mode in (
            "recipient-groups", "recipients", "response-policies", "notify-templates", "push-channels",
            "worktimes", "events", "biz-list", "biz-conf", "list", "error-list", "app-on", "app-off",
            "biz-on", "biz-off",
        ):
            extra.update({k: data[k] for k in ("totalElements", "number", "range", "pageNumber", "pageSize")
                          if type(data.get(k)) is int})
            data = data["content"]
    if data in (None, [], {}):
        return []
    return data if isinstance(data, list) else [data]


def _groups(row):
    result = {k: {} for k in _GROUPS}
    for key in row:
        for name, pattern in _GROUPS.items():
            if re.search(pattern, key, re.I):
                result[name][key] = row[key]
                break
    return result


def normalize_config(kind, response, source, run_id, raw_ref):
    from .privacy import scrub

    mode = source["variant"]
    route = CONFIG_ROUTES[kind][mode]
    bound = source.get("bound_identity", {})
    extra = {"variant": mode}
    if (response.get("success") is False or response.get("status", 200) not in (200, "200")
            or response.get("code", 200) not in (0, 200, "0", "200")):
        return [], {"protocol_mismatch": {"reason_code": "BUSINESS_ERROR"}}
    try:
        rows = _rows(mode, redact_config(scrub(response)), extra)
        if not all(isinstance(row, dict) for row in rows):
            raise ValueError
        limit = source.get("page_size", 1000)
        extra["truncated"] = len(rows) > limit
        rows = rows[:limit]
        extra["row_count"] = len(rows)
        # A single ref represents the observed set (one page), not just its first member.
        if rows and (route.item == "data_item_set" or (kind == "error_config" and mode != "basic")):
            rows = [{"entries": rows}]
        items = []
        for index, row in enumerate(rows, 1):
            wire = dict(bound)
            if mode in ("global", "application", "instance", "biz-system"):
                if any(str(row[k]) != str(v) for k, v in bound.items() if k in row):
                    raise ValueError
            if mode == "notify-templates":
                wire = {"id": row.get("id"), "channelType": row.get("channelType", row.get("channelTypeId"))}
                wire = {k: v for k, v in wire.items() if valid_identity(k, v)}
            elif mode == "biz-list":
                wire = {"bizSystemId": row["bizSystemId"]}
            elif kind == "problem_detail" and str(row.get("id", row.get("problemId"))) != str(bound["problemId"]):
                raise ValueError
            ref = f"{route.item}-{index:04d}"
            item = dict(kind=route.item, item_type=route.item, item_ref=ref, source_run_id=run_id,
                        source_refs=[raw_ref], source={"capability": kind, "variant": mode},
                        name=str(row.get("name") or row.get("bizSystemName") or mode)[:128],
                        wire_identity=wire, attributes=row)
            if route.item == "collection_setting":
                item["groups"] = _groups(row)
            items.append(item)
        return items, dict(extra, item_count=len(items), completeness="BOUNDED" if items else "EMPTY")
    except (KeyError, TypeError, ValueError, AttributeError):
        return [], {"protocol_mismatch": {"reason_code": "PROTOCOL_SHAPE_MISMATCH"}}


def problem_refs(kind, result):
    """Keep the historical rows; add one typed ref per explicit upstream Problem identity."""
    items, extra = result
    seen = set()
    for item in list(items):
        attrs = item["attributes"]
        nested = attrs.get("problemInfo")
        for row in [attrs, *(nested if isinstance(nested, list) else [])]:
            if not isinstance(row, dict):
                continue
            value = row.get("problemId", row.get("id") if kind == "global_problems" else None)
            if not numeric_id(value) or str(value) in seen:
                continue
            seen.add(str(value))
            name = "global_problem" if kind == "global_problems" else "app_problem"
            items.append(dict(item, kind=name, item_type=name, item_ref=f"{name}-{len(seen):04d}",
                              wire_identity={"problemId": value}, identity={"problemId": value},
                              attributes={"problemId": value}))
    if seen:
        extra["item_count"] = len(items)
    return items, extra
