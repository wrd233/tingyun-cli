from __future__ import annotations

import urllib.parse
from typing import Any, Dict, Optional


def build_trace_detail_url(
    *,
    trace_id: str,
    biz_system_id: str,
    application_id: Optional[str] = None,
    action_guid: Optional[str] = None,
    time_period: Optional[int] = None,
    end_time: Optional[str] = None,
    tab: str = "log",
    host: Optional[str] = None,
) -> str:
    """Build the verified Tingyun trace-detail page URL.

    Template captured from the real UI (session 03-alarm-to-trace):
    /web/server/trace-detail/tx/{bizSystemId}/{traceId}?applicationId=..&actionGuid=..&traceGuid=..&timePeriod=..&endTime=..&tab=..
    traceGuid equals actionGuid in observed traces; both are emitted when known.
    """
    base = (host or "http://10.190.11.88:8080").rstrip("/")
    query: Dict[str, Any] = {}
    if application_id is not None:
        query["applicationId"] = str(application_id)
    if action_guid is not None:
        query["actionGuid"] = str(action_guid)
        query["traceGuid"] = str(action_guid)
    if time_period is not None:
        query["timePeriod"] = str(time_period)
    if end_time is not None:
        query["endTime"] = str(end_time)
    query["tab"] = tab
    return f"{base}/web/server/trace-detail/tx/{urllib.parse.quote(str(biz_system_id))}/{urllib.parse.quote(str(trace_id))}?{urllib.parse.urlencode(query, quote_via=urllib.parse.quote)}"
