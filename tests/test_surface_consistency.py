import json
from pathlib import Path

from tingyun_cli import cli
from tingyun_cli.promotion import promotion_matrix
from tingyun_cli.safety import ADVANCED_SOURCE_READ_ENDPOINTS


ROOT = Path(__file__).parents[1]
DELTA = json.loads((ROOT / "research/protocol/deltas/v15-track-a.json").read_text())


# --- v1.5 Track B ---
TRACK_B = json.loads((ROOT / "research/protocol/deltas/v15-track-b.json").read_text())["endpoints"]


ADVANCED_COMMANDS = (
    "performance-error-series",
    "performance-throughput-series",
    "alarm-events",
    "alarm-detail",
    "alarm-metric-series",
    "recent-requests",
    "application-instances",
    "external-calls",
    "trace-exceptions",
    "trace-stack",
    "jvm-chart",
    "application-info",
    "agent-version",
    "instance-cpu-chart",
    "health-windows",
    "trace-sql-info",
    "trace-snapshot-info",
    "request-info",
    "action-charts",
    "apdex-series",
    "external-traces",
    "error-smart-actions",
    "error-smart-exceptions",
    "instance-agent-check",
    "health-level-statistics",
    "trace-logs",
    "error-traces",
    "trace-locate",
    "alarm-rules",
    "alarm-config-catalog",
    "apm-profiles",
    "alarm-summary",
)


def test_cli_registry_covers_every_advanced_command():
    capabilities = [cli._source_capability_name(name) for name in ADVANCED_COMMANDS]
    assert len(capabilities) == len(set(capabilities))


def test_promotion_matrix_advanced_rows_resolve_in_protocol():
    index = json.loads((ROOT / "research" / "generated" / "research-index.json").read_text())
    known_ids = {endpoint["id"] for endpoint in index["endpoints"]}
    protocol = json.loads((ROOT / "research" / "protocol" / "endpoint-contracts.yaml").read_text())
    delta_paths = {delta["path"] for delta in protocol["capture_integration_2026_07_15"]["endpoint_contract_deltas"]}
    # traceSqlInfo is catalogued as a capture delta pending a full endpoint entry.
    delta_backed_ids = {"ep_post_server_api_action_trace_detail_tracesqlinfo"}
    delta_backed_ids.update(row["id"] for row in DELTA["endpoints"])

    # --- v1.5 Track B ---
    delta_backed_ids.update(row["id"] for row in TRACK_B)
    matrix = promotion_matrix(include_deltas=True)
    for row in matrix.values():
        if row["runtime_status"] != "ADVANCED_READ_ONLY":
            continue
        assert row["endpoint_id"] in known_ids or row["endpoint_id"] in delta_backed_ids, row

    assert "/server-api/action/trace/detail/traceSqlInfo" in delta_paths


def test_advanced_allowlist_paths_have_promotion_rows():
    index = json.loads((ROOT / "research" / "generated" / "research-index.json").read_text())
    id_to_path = {endpoint["id"]: endpoint["path"] for endpoint in index["endpoints"]}
    id_to_path["ep_post_server_api_action_trace_detail_tracesqlinfo"] = "/server-api/action/trace/detail/traceSqlInfo"
    id_to_path.update({row["id"]: row["path"] for row in DELTA["endpoints"]})
    # --- v1.5 Track B ---
    id_to_path.update({row["id"]: row["path"] for row in TRACK_B})
    matrix = promotion_matrix(include_deltas=True)
    matrix_paths = {id_to_path[row["endpoint_id"]] for row in matrix.values() if row["runtime_status"] == "ADVANCED_READ_ONLY"}
    # Core stable endpoints are intentionally not in the Advanced matrix.
    core_paths = {
        "GET /server-api/data/business/getBusinessTree",
        "POST /server-api/graph/query/overview",
        "POST /server-api/graph/queryBizDetailGraph",
        "POST /server-api/application/charts/response",
        "POST /server-api/action/trace/detail",
        "POST /server-api/action/trace/callTree",
    }
    for method, path in ADVANCED_SOURCE_READ_ENDPOINTS:
        key = f"{method} {path}"
        assert path in matrix_paths or key in core_paths, key


def test_docs_mention_every_advanced_command():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    reference = (ROOT / "docs" / "reference" / "source-commands.md").read_text(encoding="utf-8")
    assert "docs/reference/source-commands.md" in readme
    for command in ADVANCED_COMMANDS:
        assert command in reference, f"source-commands.md missing {command}"
