"""Verified read-only configuration variants. One invocation, one frozen request."""
import re
from typing import NamedTuple

from .runtime_sources import route_id

BIZ = ("business_system_candidate", "business_system")
APP = ("application", "application_info", "candidate", "alarm_detail")
PROBLEM = ("global_problem", "app_problem")
ROOT = (None,)
BIZ_ID = ("bizSystemId",)
APP_IDS = BIZ_ID + ("applicationId",)
IDENTITIES = {
    **dict.fromkeys(BIZ, BIZ_ID), **dict.fromkeys(APP, APP_IDS),
    "instance": APP_IDS + ("instanceId",), "notify_template": ("id", "channelType"),
    **dict.fromkeys(PROBLEM, ("problemId",)), None: (),
}
BUS = "/server-api/data/business/"
SETTING = BUS + "applicationSetting/"
ITEM = "/server-api/config/dataitem/"
ERROR = "/server-api/error/smart/settings/load/"
ALARM = "/nalarm-api/config/setting/"
POLICY = "/platform-api/config/event/policy/"
TMPL = "/platform-api/config/notification/tmpl/"
PLATFORM = "/platform-api/platform/"
EVENT = "/nalarm-api/query/event/"
CATALOG = "/server-api/application/"
PROBLEM_PATH = "/nalarm-api/problem/detail/problemId/"


class Route(NamedTuple):
    path: str
    item: str
    parents: tuple = ROOT
    encoding: str = "form"
    size: int = 0

    @property
    def endpoint_id(self):
        name = route_id(self.path.replace("{problemId}", "by_problemid"))
        return name.replace("ep_post_", "ep_" + self.method.lower() + "_")

    @property
    def method(self):
        return "GET" if self.encoding == "none" else "POST"


CONFIG_ROUTES = {
    "collection_settings": {
        "global": Route(BUS + "queryGlobalSetting", "collection_setting"),
        "biz-system": Route(BUS + "queryBizSystemSetting", "collection_setting", BIZ),
        "application": Route(BUS + "queryApplicationSetting", "collection_setting", APP),
        "instance": Route(BUS + "queryInstanceSetting", "collection_setting", ("instance",)),
        "snapshot": Route(BUS + "queryApplicationSnapShotSetting", "snapshot_setting", APP + BIZ, "json"),
        "action-naming": Route(SETTING + "actionNamingList", "action_naming", APP),
        "custom-indicators": Route(SETTING + "customIndicatorsList", "custom_indicator", APP),
        "logback-global": Route(BUS + "queryGlobalLogBackSetting", "logback_setting"),
        "logback-biz": Route(BUS + "queryBizSystemLogBackSetting", "logback_setting", BIZ),
    },
    "data_items": {
        "list": Route(ITEM + "pagelist", "data_item_set", ROOT + BIZ + APP, size=5),
        "error-list": Route(ITEM + "pagelistForError", "data_item_set", ROOT + BIZ + APP, size=50),
        "source-list": Route(ITEM + "sourcefrom/pagelist", "data_item_set", size=50),
        "status": Route(ITEM + "loadItemStatus", "data_item_status", APP),
        "app-items": Route(SETTING + "dataItemList", "data_item_set", APP),
        **{scope + "-" + state: Route(SETTING + "find" + state.title() + "DataItemBy" + key,
                                      "data_item_set", parents, "json", 50)
           for scope, key, parents in (("app", "ApplicationId", APP), ("biz", "BizSystemId", BIZ))
           for state in ("on", "off")},
    },
    "error_config": {
        mode: Route(ERROR + mode.replace("-", "/"), "error_setting", BIZ + APP)
        for mode in ("basic", "biz", "codes", "ignore-class", "msg", "pages")
    },
    "anomaly_policies": {
        **{"c" + str(n): Route(ALARM + "getProblemTemplatePolicy/condition/" + str(n),
                               "anomaly_policy", ROOT, "json") for n in (100, 200, 300, 400, 500)},
        "reset-time": Route(ALARM + "problem/getResetTime", "anomaly_reset", ROOT, "json"),
        "default-baseline": Route(PLATFORM + "baseline/defaultBaseline", "baseline"),
    },
    "alarm_delivery": {
        "default-policies": Route(ALARM + "defaultList", "default_policy"),
        "response-policies": Route(POLICY + "pageList", "response_policy", ROOT, "json", 20),
        "response-init": Route(POLICY + "searchInitView", "response_catalog"),
        "notify-templates": Route(TMPL + "pageList", "notify_template", size=20),
        "notify-template-init": Route(TMPL + "initView", "notify_template_detail", ("notify_template",)),
        "recipient-groups": Route(PLATFORM + "recipient/getPageGroupList", "recipient_group", ROOT, "json", 20),
        "recipients": Route(PLATFORM + "recipient/getPageRecipientList", "recipient", ROOT, "json", 20),
        "push-channels": Route(PLATFORM + "push/list", "push_channel", size=10),
        "push-platforms": Route(PLATFORM + "push/platforms", "push_platform"),
        "push-summary": Route(PLATFORM + "push/pushes", "push_summary"),
        "worktimes": Route(PLATFORM + "worktime/getList", "worktime"),
    },
    "event_center": {
        "events": Route(EVENT + "pageList", "center_event", ROOT, "json", 20),
        "count": Route(EVENT + "count", "event_count"),
        "by-status": Route(EVENT + "chartOfStatus", "event_chart"),
        "by-source": Route(EVENT + "chartOfDataSource", "event_chart"),
        "resolve-chart": Route("/nalarm-api/event/trace/resolveChartState", "event_chart"),
        "warn-critical": Route("/nalarm-api/api/event/getWarnAndCriticalCounts", "event_count", BIZ),
    },
    "problem_detail": {"default": Route(PROBLEM_PATH + "{problemId}", "problem_detail", PROBLEM, "json")},
    "system_catalog": {
        "biz-list": Route(CATALOG + "business/list", "business_system"),
        "biz-conf": Route(CATALOG + "business/systemConfList", "business_configuration"),
        "app-scores": Route(CATALOG + "app/list/score", "score_profile", BIZ),
        "web-profile": Route("/server-api/web/config/profile", "web_profile", ROOT, "none"),
    },
}
CONFIG_PAGED = {kind: tuple(mode for mode, route in routes.items() if route.size)
                for kind, routes in CONFIG_ROUTES.items() if any(r.size for r in routes.values())}
CONFIG_OPTIONS = {kind: ("mode",) + (("page_size",) if kind in CONFIG_PAGED else ())
                  for kind in CONFIG_ROUTES if kind != "problem_detail"}


def config_route_endpoints():
    return {(route.method, route.path) for routes in CONFIG_ROUTES.values() for route in routes.values()}


def numeric_id(value):
    return (type(value) in (str, int) and bool(re.fullmatch("[1-9][0-9]{0,18}", str(value)))
            and int(value) <= 2**63 - 1)


def valid_identity(key, value):
    if key in ("id", "problemId"):
        return numeric_id(value)
    if type(value) not in (str, int) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", str(value)):
        return False
    return numeric_id(value) if str(value).isdigit() else isinstance(value, str)


def parent_modes(kind, parent):
    return [mode for mode, route in CONFIG_ROUTES[kind].items() if parent in route.parents]


def validate_config_options(kind, page, opts):
    mode = opts.get("mode")
    if (set(opts) - set(CONFIG_OPTIONS.get(kind, ())) or
            ("mode" in opts and (not isinstance(mode, str) or mode not in CONFIG_ROUTES[kind]))):
        raise ValueError("INVALID_SOURCE_OPTION")
    if type(page) is not int or not 1 <= page <= 20:
        raise ValueError("INVALID_PAGE")
    if "page_size" in opts and (type(opts["page_size"]) is not int or not 1 <= opts["page_size"] <= 50):
        raise ValueError("INVALID_SOURCE_OPTION")
    if mode and mode not in CONFIG_PAGED.get(kind, ()) and (page != 1 or "page_size" in opts):
        raise ValueError("INVALID_SOURCE_OPTION")


def config_request(kind, source, context, page=1, options=None):
    opts = options or {}
    validate_config_options(kind, page, opts)
    parent = (source or {}).get("kind") or (source or {}).get("item_type")
    modes = parent_modes(kind, parent)
    mode = opts.get("mode", modes[0] if modes else None)
    if mode not in modes or (source is not None and not parent):
        raise ValueError("SOURCE_IDENTITY_INCOMPLETE" if source is None else "INVALID_SOURCE_OPTION")
    route = CONFIG_ROUTES[kind][mode]
    wire = (source or {}).get("wire_identity") or {}
    if not isinstance(wire, dict) or not all(valid_identity(k, wire.get(k)) for k in IDENTITIES[parent]):
        raise ValueError("SOURCE_IDENTITY_INCOMPLETE")
    if not route.size and (page != 1 or "page_size" in opts):
        raise ValueError("INVALID_SOURCE_OPTION")
    bound = {k: wire[k] for k in IDENTITIES[parent]}
    ids = {k: str(v) for k, v in bound.items()}
    size = opts.get("page_size", route.size)
    endpoint = context["endpoint"]
    window = dict(timePeriod=str(endpoint["timePeriod"]), endTime=endpoint["endTime"])
    body = dict(lang="zh_CN")
    path = route.path
    if kind == "collection_settings":
        if mode == "snapshot":
            key = "applicationId" if parent in APP else "bizSystemId"
            if not numeric_id(bound[key]):
                raise ValueError("INVALID_SETTING_ID")
            body.update(settingType=int(parent in APP), settingId=int(bound[key]))
        else:
            body.update(ids)
            if mode == "custom-indicators":
                body.update(settingType="1", settingId=ids["applicationId"])
    elif kind == "data_items":
        if mode in ("list", "error-list"):
            body.update(pageNum=str(page), pageSize=str(size), searchText="", sortField="mtime", sortDirection="DESC",
                        applicationId=ids.get("applicationId", "0"), bizSystemId=ids.get("bizSystemId", "0"))
        elif mode == "source-list":
            body.update(id="0", pageNum=str(page), pageSize=str(size))
        elif mode == "status":
            body.update(applicationId=ids["applicationId"])
        elif mode == "app-items":
            body.update(ids, id="0", settingType="1", settingId=ids["applicationId"])
        else:
            if not all(numeric_id(v) for v in bound.values()):
                raise ValueError("INVALID_DATA_ITEM_SCOPE")
            body.update(pageNum=page, pageSize=size, searchText="", ecStatus=2 if mode.endswith("-on") else 1,
                        applicationId=int(ids.get("applicationId", 0)), bizSystemId=int(ids["bizSystemId"]))
    elif kind == "error_config":
        # Session 04: agentLanguageId=1 is the observed common language for both scopes.
        body.update(agentLanguageId="1", scope="2" if parent in APP else "1",
                    requestId=ids.get("applicationId", ids["bizSystemId"]))
    elif kind == "anomaly_policies":
        if mode.startswith("c"):
            body = dict(hostType=2 if mode in ("c300", "c500") else 0)
            if mode == "c100":
                body.update(targetType="$$sapp", code=[], value=[])
        elif mode == "reset-time":
            body = dict(targetId=0, targetType="$$sapp")
    elif kind == "alarm_delivery":
        if mode == "response-policies":
            body = dict(pageNumber=page, pageSize=size)
        elif mode in ("recipients", "recipient-groups"):
            body = dict(pageNum=page, pageSize=size, searchText="")
        elif mode == "notify-template-init":
            body.update(ids)
        elif route.size:
            body.update(pageNumber=str(page), pageSize=str(size))
            if mode == "push-channels":
                body.update(content="")
    elif kind == "event_center":
        if mode == "events":
            body = dict(endpoint, pageNumber=page, pageSize=size, searchText="")
        elif mode == "warn-critical":
            body.update(window, targetChildType="$$sbz", targetId=ids["bizSystemId"],
                        parentTargetId=ids["bizSystemId"], instanceId="0")
        else:
            body.update(window, pageNumber="1", pageSize="10")
            if mode == "resolve-chart":
                body.update(endTime=window["endTime"] + ":00", eventType="2,3,5,6", frequent="0")
            else:
                body.update(searchText="")
    elif kind == "problem_detail":
        path = PROBLEM_PATH + ids["problemId"]
        body = dict(beginTime=context["resolved"]["start_time"] + ":00", endTime=window["endTime"] + ":00")
    elif mode == "biz-list":
        body.update(window)
    elif mode == "web-profile":
        body = None
    request = dict(method=route.method, path=path, body_kind=route.encoding, body=body,
                   endpoint_id=route.endpoint_id, runtime_surface="ADVANCED_SOURCE")
    meta = dict(capability=kind, variant=mode, bound_identity=bound)
    if route.size:
        meta.update(page=page, page_size=size)
    if kind == "error_config":
        meta.update(agent_language_id=body["agentLanguageId"], scope=body["scope"])
    return request, kind + ".json", kind, meta
