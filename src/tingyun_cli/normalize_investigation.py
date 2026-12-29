"""Bounded projections for the captured investigation recipes."""
from __future__ import annotations

from .privacy import scrub

CHARTS = {"external_response_chart", "external_time_percentage", "action_response_quantile", "error_trend"}
FIELDS = {
    "interface_list": "actionName response throught maxThrought error timePercentage errorCount slowCount totalResponse count",
    "action_decompose": "componentType componentSubtype componentName totalTime count rate respTime respTimeDouble",
    "error_messages": "message count tracePercent traceCount",
    "app_events": "applicationId eventType eventDisplayName timestamp",
    "app_callers": "entryAppType appId name",
    "app_callees": "appId name",
    "app_components": "componentType componentSubType requestCountTotal respTimeAvg throughput errorRate health healthStatus",
    "trace_search": "timestamp requestId respTime durationUs hasError errorCount errorName isSlowTrace isSnapshot",
    "biz_overview": "bizSystemId applicationCount instanceCount containerCount hostCount dataCenterCount apdex error throught response successCount slowCount",
}


def _pick(row, fields):
    return {k: v[:512] if isinstance(v, str) else v for k in fields.split()
            if k in row and isinstance((v := row[k]), (str, int, float, type(None)))}


def _rows(data):
    return [row for row in data if isinstance(row, dict)] if isinstance(data, list) else []


def _charts(data):
    for series in _rows(data.get("series"))[:20]:
        points = _rows(series.get("data"))
        yield {**_pick(series, "name type yAxis"), "point_count": len(points),
               "points": [_pick(point, "x y name") for point in points[:500]]}


def normalize_investigation(kind, response, source, run_id, raw_ref):
    items = []
    extra = {}
    data = response.get("data")
    biz, app = source.get("business_system_id"), source.get("application_id")
    mismatch = ([], {"protocol_mismatch": {"reason_code": "PROTOCOL_SHAPE_MISMATCH"}})

    def add(facts, wire=None, item_kind=None, name=None):
        ref = f"item-{len(items)+1:04d}"
        item = dict(item_ref=ref, kind=item_kind or kind, item_type=item_kind or kind,
                    name=name or facts.get("name") or facts.get("actionName") or kind,
                    source_run_id=run_id, source_refs=[raw_ref], wire_identity=wire or {},
                    attributes=facts)
        items.append(item)
        return item

    if response.get("status", 200) not in (200, "200"):
        return mismatch
    if kind == "trace_search":
        if not isinstance(data, dict) or data.get("code") != 200:
            return mismatch
        data = data.get("data")
    if kind == "error_impact_detail":
        for group in ("appItems", "instanceItems", "userItems"):
            if not isinstance(response.get(group), list):
                return mismatch
            rows = _rows(response[group])
            extra[group] = len(rows)
            for row in rows[:50]:
                facts = _pick(row, "count requestCount percent tracePercent")
                facts["group_size"] = len(rows)
                if group != "userItems":
                    facts.update(_pick(row, "key"))
                add({"distribution": group, **facts}, name=group)
    elif kind in CHARTS:
        if not isinstance(data, dict) or not isinstance(data.get("series"), list):
            return mismatch
        for series in _charts(data):
            add(series)
    elif kind == "biz_overview":
        if not isinstance(data, dict) or str(data.get("bizSystemId")) != str(biz):
            return mismatch
        facts = _pick(data, FIELDS[kind])
        for key in ("respTimeHisText", "respTimeHis"):
            if isinstance(data.get(key), list):
                facts[key] = [v for v in data[key][:100] if isinstance(v, (int, float))]
        add(facts, {"bizSystemId": biz})
    elif kind in ("app_problems", "app_problem_detail"):
        if not isinstance(data, list):
            return mismatch
        extra["origin"] = "TINGYUN_PLATFORM_OBSERVATION"
        for row in _rows(data)[:50]:
            if app is not None and str(row.get("targetValue", app)) != str(app):
                continue
            facts = _pick(row, "problemContinued affectTarget targetValue problemId problemDescribe")
            facts["problemInfo"] = [_pick(x, "problemId problemDescribe") for x in _rows(row.get("problemInfo"))[:20]]
            add(dict(facts, origin=extra["origin"]))
    else:
        if kind in ("app_components", "app_callers", "app_callees"):
            if not isinstance(data, list):
                return mismatch
            rows = _rows(data)
            if kind != "app_callees":
                key = "componentList" if kind == "app_components" else "appUpperList"
                rows = [child for group in rows for child in _rows(group.get(key))]
        else:
            key = "eventList" if kind == "app_events" else "content"
            if not isinstance(data, dict) or not isinstance(data.get(key), list):
                return mismatch
            rows = _rows(data[key])
            extra.update(_pick(data, "total totalElements pageNumber pageSize"))
        limit = 1000 if kind == "interface_list" else 100
        if kind == "trace_search":
            limit = min(source.get("page_size", 15), 50)
        extra["returned_rows"] = len(rows)
        extra["truncated"] = len(rows) > limit
        for row in rows[:limit]:
            facts = _pick(row, FIELDS[kind])
            if kind == "app_components":
                wire = dict(bizSystemId=biz, applicationId=app, componentType=row.get("componentType"),
                            componentSubtype=row.get("componentSubType"), componentName=row.get("componentName"))
                if not isinstance(wire["componentName"], str) or len(wire["componentName"]) > 1024:
                    return mismatch
                add(facts, wire, "app_component", wire["componentName"])
            elif kind == "interface_list":
                if not row.get("applicationId") or not row.get("actionId") or row.get("actionType") != "IF" or (app and str(row.get("applicationId")) != str(app)):
                    return mismatch
                wire = _pick(row, "applicationId actionId actionType")
                add(facts, dict(wire, bizSystemId=biz), "service_interface")
            elif kind == "trace_search":
                wire = _pick(row, "bizSystemId applicationId instanceId actionId actionType actionGuid requestId traceGuid")
                if not row.get("id") or any(str(wire.get(k)) != str(v) for k, v in source.get("bound_identity", {}).items()):
                    return mismatch
                wire.update(traceId=row["id"], queryTimestamp=row.get("timestamp"))
                item = add(facts, wire, "trace", _pick(row, "actionName").get("actionName"))
                item["source"] = {"capability": kind}
                item["observed_time"] = {"timestamp_epoch_ms": row.get("timestamp")}
                item["trace_sample"] = {"trace_id": wire["traceId"], "observed_time": item["observed_time"],
                                        "trace_sample_ref": run_id + "/" + item["item_ref"]}
            else:
                add(facts)
    extra.update(item_count=len(items), completeness="BOUNDED" if items else "EMPTY")
    return scrub(items), scrub(extra)
