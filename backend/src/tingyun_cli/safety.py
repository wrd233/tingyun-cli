from __future__ import annotations

import re
# --- v1.5 Track A ---
from .diag_sources import diag_route_endpoints
# --- v1.5 Track B ---
from .config_sources import PROBLEM_PATH, config_route_endpoints, numeric_id
from .runtime_sources import ROUTES


def valid_business_id(value):
    return isinstance(value, (str, int)) and not isinstance(value, bool) and bool(
        re.fullmatch(r"[A-Za-z0-9_-]{1,64}", str(value))
    )


STABLE_READ_ENDPOINTS = {
    ("GET", "/server-api/data/business/getBusinessTree"),
    ("POST", "/server-api/graph/queryBizDetailGraph"),
    ("POST", "/server-api/application/charts/response"),
    ("POST", "/server-api/graph/query/overview"),
    ("POST", "/server-api/action/trace/detail"),
    ("POST", "/server-api/action/trace/callTree"),
}

ADVANCED_SOURCE_READ_ENDPOINTS = {
    # --- v1.5 Track A ---
    *diag_route_endpoints(),
    # --- v1.5 Track B ---
    *config_route_endpoints(),
    *(("POST", path) for routes in ROUTES.values() for path in routes.values()),
    ("POST", "/server-api/application/business/overview/{bizSystemId}"),
    ("POST", "/server-api/application/ext/charts/response-throught"),
    ("POST", "/server-api/component/chart/time-consuming-percentage"),
    ("POST", "/server-api/component/performanceDecompose/list"),
    ("POST", "/server-api/error/smart/errorAndException/detail"),
    ("POST", "/server-api/error/smart/exceptionMessages/list"),
    ("POST", "/server-api/error/smart/exceptionTrend/chart"),
    ("POST", "/server-api/graph/event"),
    ("POST", "/server-api/graph/query/overview"),
    ("POST", "/server-api/webaction/charts/response-quantlie"),
    ("POST", "/server-api/webaction/list/interfaceList"),
    ("POST", "/server-api/application/charts/error"),
    ("POST", "/server-api/application/charts/throught"),
    ("POST", "/nalarm-api/event/traceList"),
    ("POST", "/nalarm-api/event/trace"),
    ("POST", "/nalarm-api/event/metric/chart"),
    ("POST", "/server-api/webaction/list/responseList"),
    ("POST", "/server-api/webaction/list/errorList"),
    ("POST", "/server-api/webaction/list/throughtList"),
    ("POST", "/server-api/application/ext/uriList"),
    ("POST", "/server-api/action/trace/detail/exceptions"),
    ("POST", "/server-api/action/trace/detail/stackTraces"),
    ("POST", "/server-api/application/instance/select"),
    ("POST", "/server-api/instance/jvm/chart"),
    ("POST", "/server-api/graph/information"),
    ("POST", "/server-api/action/trace/detail/queryAgentVersionInfo"),
    ("POST", "/server-api/instance/cpu/chart"),
    ("POST", "/server-api/health/simpleTrace"),
    ("POST", "/server-api/action/trace/detail/traceSqlInfo"),
    ("POST", "/server-api/action/trace/detail/snapshotTimeInfo"),
    ("POST", "/nalarm-api/config/setting/pageList"),
    ("POST", "/nalarm-api/config/setting/initView"),
    ("POST", "/server-api/apm/profile/search"),
    ("POST", "/server-api/graph/query/diagram"),
    ("POST", "/server-api/application/charts/apdex"),
    ("POST", "/server-api/External/trace"),
    ("POST", "/server-api/error/smart/action/list"),
    ("POST", "/server-api/error/smart/errorAndException/list"),
    ("POST", "/server-api/data/instance/isTingYunAgent"),
    ("POST", "/server-api/health/healthLevelStatistics"),
    ("POST", "/nalarm-api/event/trace/triggerChartState"),
    ("POST", "/nalarm-api/event/trace/countState"),
    ("POST", "/server-api/data/logTrace/searchLogTrace"),
    ("POST", "/server-api/errorTrace"),
    ("POST", "/server-api/action/trace/detail"),
}


def assert_read_endpoint(method: str, path: str) -> None:
    key = (method.upper(), path)
    if key not in STABLE_READ_ENDPOINTS:
        raise ValueError(f"endpoint is not in stable read surface: {method.upper()} {path}")


def assert_source_read_endpoint(method: str, path: str) -> None:
    key = (method.upper(), path)
    # --- v1.5 Track B ---
    if path.startswith(PROBLEM_PATH):
        if method.upper() == "POST" and numeric_id(path[len(PROBLEM_PATH):]):
            return
        raise ValueError("invalid problem detail path")
    prefix = "/server-api/application/business/overview/"
    if path.startswith(prefix):
        if method.upper() == "POST" and valid_business_id(path[len(prefix):]):
            return
        raise ValueError("invalid business overview path")
    if key not in ADVANCED_SOURCE_READ_ENDPOINTS:
        raise ValueError(f"endpoint is not in advanced source read surface: {method.upper()} {path}")
