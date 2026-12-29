"""Negotiated navigation is a projection, never a second permission registry."""
import json
from threading import Thread

import pytest

from measure_efficiency import parent_pairs, seed, size
from test_v15_fullstack_diag import readonly
from test_v2_efficiency_and_analytics import _post
from tingyun_cli.compact_views import compact_navigation
from tingyun_cli.config import Config
from tingyun_cli.gateway import Gateway, FIELDS, command_args
from tingyun_cli.gateway_catalog import describe_help, recipe_spec, validate_v2_envelope, V2_ANALYZE_MODES
from tingyun_cli.inline_preview import attach_inline_preview
from tingyun_cli.transitions import (evaluate_item_transitions, item_kind_policies,
                                      source_runtime_capabilities, transition_specs)


def expand(view, status):
    """An independent decoder, deliberately without access to the registry."""
    for group in view[status]:
        if "recipes" not in group:
            yield group
            continue
        defaults = {k: v for k, v in group.items() if k not in ("recipes", "command")}
        for entry in group["recipes"]:
            opts = dict(entry) if isinstance(entry, dict) else {"recipe": entry}
            name = opts.pop("recipe")
            invocation = dict(command=group["command"], capability=name, input={"from": view["ref"]})
            if "mode" in opts:
                invocation["input"]["mode"] = opts.pop("mode")
            yield dict({"transition_id": "source_" + name.replace("-", "_"), **defaults, **opts},
                       invocation=invocation, consumes_kind=view["kind"], status=status)


def assert_equivalent(view, original):
    assert list(expand(view, "AVAILABLE")) == original["transitions"]
    assert list(expand(view, "BLOCKED")) == original["blocked_transitions"]
    for key in ("transition_policy", "ref", "actual_request_count"):
        assert view[key] == original[key]


def test_every_edge_and_blocker_round_trips_in_order():
    seen = set()
    for kind in item_kind_policies():
        complete = {field: "1" for spec in transition_specs() if spec.consumes_kind == kind
                    for field in spec.required_identity}
        complete.update(requestType="TX", actionType="TX", targetType="$$application_instance",
                        componentType="Database", dataType="COMP")
        for wire in ({}, complete, dict(complete, componentType="External")):
            item = dict(kind=kind, wire_identity=wire, semantic_kind="WEB_TRANSACTION",
                        source={"capability": "edge_traces"})
            original = dict(command="can", ref="r/i", actual_request_count=0, status="SUCCESS",
                            **evaluate_item_transitions(item, "r/i"))
            view = compact_navigation(original)
            assert_equivalent(view, original)
            seen.update((kind, row["transition_id"]) for status in ("AVAILABLE", "BLOCKED")
                        for row in expand(view, status))
    assert seen == {(s.consumes_kind, s.transition_id) for s in transition_specs()}


@pytest.fixture
def post(tmp_path, readonly):
    seed(tmp_path)
    key = "0123456789abcdef" * 4
    config = Config("", tmp_path, token_provider=lambda: None, private_values=("private-sentinel",))
    with Gateway(("127.0.0.1", 0), key, lambda: config) as server:
        thread = Thread(target=server.serve_forever, args=(0.01,), daemon=True)
        thread.start()

        def call(command, v2=True, code=200, **args):
            headers = {"X-Ty-Features": "v2"} if v2 else {}
            status, data = readonly(tmp_path, lambda: _post(server.server_port, key, dict(command=command, **args),
                                                          headers=headers))
            assert status == code, data
            assert "private-sentinel" not in json.dumps(data)
            if code == 200:
                assert data["actual_request_count"] == 0
            return data
        try:
            yield call
        finally:
            server.shutdown()
            thread.join()


def test_gateway_compact_full_and_v1_frozen(post):
    for run, count in (("candidate", 35), ("business_system_candidate", 21)):
        params = {"from": run + "/i"}
        legacy = post("can", v2=False, **params)
        assert len(legacy["transitions"]) == count
        assert post("can", **params) == post("can", view="full", **params) == legacy
        view = post("can", view="compact", **params)
        assert size(view) < size(legacy) * 0.3
        assert_equivalent(view, legacy)
        assert post("can", v2=False, code=400, view="compact", **params) == {"error": "invalid request"}
        for expanded in (False, True):
            args = dict(params, with_transitions=expanded)
            item = post("item show", view="compact", **args)
            full = post("item show", view="full", **args)
            assert full == post("item show", v2=False, **args)
            for k in ("facts", "identity", "navigation", "observed_time", "requested_time_context"):
                assert item[k] == full[k]
            if expanded:
                assert_equivalent(item, full)
            else:
                assert item["available_transition_ids"] == [row["transition_id"] for row in legacy["transitions"]]
    assert post("can", view="compact", **{"from": "absent/i"}) == post("can", **{"from": "absent/i"})


def test_full_inventory_and_every_operation_is_addressable(post):
    catalog = post("recipes", view="compact")
    names = catalog["plain"] + list(catalog["mode"]) + list(catalog["chart"])
    assert len(names) == catalog["total"] == 83
    assert set(names) == set(source_runtime_capabilities())
    assert size(catalog) < 4096
    operations = 0
    for recipe in names:
        spec = recipe_spec(recipe)
        field = next((s for s in ("mode", "chart") if recipe in catalog[s]), None)
        variants = catalog[field][recipe] if field else [None]
        if field:
            assert variants == spec["allowed"][field]
        for value in variants:
            operations += 1
            selected = {field: value} if field else {}
            doc = describe_help(recipe=recipe, **selected)
            if field:
                assert doc["allowed"][field] == [value]
                assert doc["example"][field] == value
            example = {k: {"$item.ref": "run/i", "$error_name": "Demo"}.get(v, v)
                       for k, v in doc["example"].items()}
            _, base, _ = validate_v2_envelope(example, FIELDS)
            command_args(base)
    assert operations == 212
    assert set(post("help", target="analyze")["modes"]) == set(V2_ANALYZE_MODES)
    assert len(V2_ANALYZE_MODES) == 8


def test_parent_specific_variants(post):
    offered, expected = parent_pairs(True)
    assert offered == expected
    for kind, recipe, selector, variants in [
        ("jvm_thread_pool", "jvm-chart", "chart", {"thread_pool"}),
        ("instance", "jvm-chart", "chart", {"heap", "gc", "session", "threads"}),
        ("database_pool", "db-connection-pool", "chart", {"pool"}),
        ("database_component", "db-connection-pool", "chart", {"list", "database"}),
        ("business_system", "nosql-deep", "mode", {"components", "overview"}),
        ("external_dependency", "topo-line", "mode", {"ext-up-list", "ext-down-list", "ext-up-chart", "ext-down-chart"}),
    ]:
        index = post("recipes", view="compact", consumes_kind=kind)
        assert set(index[selector][recipe]) == variants
        for variant in recipe_spec(recipe)["allowed"][selector]:
            focused = describe_help(recipe=recipe, **{selector: variant})
            assert (kind in focused["consumes_kinds"]) == (variant in variants)


def test_filtered_catalog_and_focus_help(post):
    assert post("recipes", query="REMOTE-CPU", view="compact")["chart"] == {"host-chart": ["remote_cpu"]}
    assert post("recipes", query="remote_cpu", view="full")["recipes"][0]["recipe"] == "host-chart"
    assert post("recipes", query="unmatched", view="compact")["total"] == 0
    for kind, modes in (("independent", {"global", "logback-global"}), ("instance", {"instance"})):
        index = post("recipes", consumes_kind=kind, query="collection", view="compact")
        assert set(index["mode"]["collection-settings"]) == modes
    assert post("help", recipe="collection-settings", mode="instance")["required_params"] == ["from", "time_context"]
    assert post("help", recipe="collection-settings", mode="global")["optional_params"] == ["mode"]
    assert post("help", recipe="alarm-delivery", mode="notify-template-init")["consumes_kinds"] == ["notify_template"]
    assert post("help", recipe="host-chart", chart="remote_cpu")["allowed"]["chart"] == ["remote_cpu"]
    for target in ("can", "item show", "run show", "recipes"):
        assert post("help", target=target)["allowed"]["view"] == ["compact", "full"]


def test_bad_fields_blocked_without_reflection(post):
    for payload in (
        {"command": "can", "view": ["leak"]}, {"command": "status", "view": "compact"},
        {"command": "source", "view": "compact"}, {"command": "recipes", "view": None},
        {"command": "recipes", "cursor": "0", "view": "compact"},
        {"command": "recipes", "limit": 1, "view": "compact"},
        {"command": "recipes", "query": "../leak"}, {"command": "recipes", "query": "x" * 65},
        {"command": "recipes", "query": False}, {"command": "recipes", "consumes_kind": "leak"},
        {"command": "help", "chart": "leak"}, {"command": "help", "target": "can", "mode": "leak"},
        {"command": "help", "recipe": "host-chart", "mode": "leak"},
        {"command": "help", "recipe": "host-chart", "chart": "leak"},
        {"command": "help", "recipe": "data-items", "mode": "list", "chart": "leak"},
        {"command": "item show", "view": "compact", "leak": 1},
    ):
        data = post(**payload, code=400)
        assert data["code"] == "INVALID_FIELD" and 1 <= len(data["issues"]) <= 3
        assert "leak" not in json.dumps(data)


def test_preview_and_detail_keep_evidence_and_offer_zero_io_analyses(post, tmp_path, readonly):
    options = set()
    for run in ("tree", "fleet", "app", "candidate", "series", "alarm_detail"):
        args = dict(run_id=run, item_preview=2)
        full = post("run show", view="full", **args)
        assert full == post("run show", v2=False, **args)
        small = post("run show", view="compact", **args)
        assert small["warnings"] == full["warnings"]
        options.update(small["analysis_options"])
        art, original = small["artifacts"][0], full["artifacts"][0]
        assert art["item_count"] == original["item_count"]
        for header, old in zip(art["preview"], original["preview"]):
            assert header["ref"] == old["ref"] and header["available_count"] == len(old["transition_ids"])
        ref = art["preview"][0]["ref"]
        item = post("item show", view="compact", **{"from": ref})
        options.update(item["analysis_options"])
        if run == "app":
            assert "attributes" not in item["facts"]
            assert post("item show", view="full", **{"from": ref})["facts"]["attributes"]["_omitted_key_count"] > 0
        if run == "alarm_detail":
            assert item["identity"]["eventItems"] == {"count": 30}
        receipt = {"run_id": run, "status": "PARTIAL"}
        for mode in ("top", "single"):
            result = readonly(tmp_path, lambda: attach_inline_preview(receipt, data_root=tmp_path, mode=mode))
            assert result["status"] == "PARTIAL"
            assert len(json.dumps(result).encode()) - len(json.dumps(receipt).encode()) <= 2048
            preview = result["inline_preview"]
            assert 1 <= len(preview["items"]) <= 3
            assert preview["items"][0]["ref"] == ref
            if run in ("tree", "fleet", "app"):
                assert preview["analysis_options"] == small["analysis_options"]
    assert options == set(V2_ANALYZE_MODES)
    for analysis, params in [("summarize_call_tree", {"run_id": "tree"}), ("compare_instances", {"run_id": "fleet"}),
                             ("audit_observability_config", {"run_ids": "app"})]:
        assert post("analyze", analysis=analysis, **params)["status"] == "SUCCESS"


def test_hints_yield_to_existing_preview_under_tight_wire_budget(tmp_path, readonly):
    seed(tmp_path)
    receipt = {"run_id": "candidate", "status": "SUCCESS"}

    def preview(**kw):
        return readonly(tmp_path, lambda: attach_inline_preview(receipt, data_root=tmp_path, mode="single", **kw))

    expected = preview()
    assert expected["inline_preview"].pop("analysis_options")
    row = expected["inline_preview"]["items"][0]
    assert len(row["available_transition_ids"]) == 35 and "facts" in row
    length = len(json.dumps(expected).encode())
    assert preview(max_total_bytes=length) == expected
    assert preview(max_extra_bytes=length - len(json.dumps(receipt).encode())) == expected
    assert preview(max_total_bytes=len(json.dumps(receipt).encode())) == receipt


def test_compact_projection_scrubs_nested_credentials_and_sensitive_config(post, tmp_path):
    from test_v15_config_governance import seed as store
    store(tmp_path, "privacy", "alarm_delivery", [{
        "item_ref": "i", "kind": "recipient", "name": "private-sentinel",
        "attributes": {"email": "sentinel@example.invalid", "recipientSms": "13800000000",
                       "detail": "private-sentinel", "authorization": "Bearer private-sentinel"},
    }])
    for view in ("compact", "full"):
        for cmd, args in (("item show", {"from": "privacy/i", "with_transitions": True}),
                          ("run show", {"run_id": "privacy"})):
            data = json.dumps(post(cmd, view=view, **args))
            assert all(s not in data for s in ("sentinel@", "13800000000", "Bearer", "private-sentinel"))
