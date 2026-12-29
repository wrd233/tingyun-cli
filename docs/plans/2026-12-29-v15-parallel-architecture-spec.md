# Tingyun CLI / DSH Plugin v1.5 Parallel Architecture Spec (Track A & Track B)

> **Purpose**: Shared interface, recipe/analyzer reservation, privacy, and zero-conflict module ownership contract for parallel implementation of **Track A (Full-Stack Diagnostics & 0-HTTP Deep Trace/Instance Analytics)** and **Track B (Read-Only Configuration Panorama, Alarm Delivery Chain & 0-HTTP Observability Audit)**.
>
> **Base commit**: Created on `main` right after `v1.3.0` (`dd1034c`) together with strictly anonymized synthetic contract fixtures extracted from the 2026-12-29 live intranet captures (`1,204` diag-deep pairs + `61` mgmt-config pairs):
> - [capture_2026_12_29_diag_deep/contracts.json](../../tests/fixtures/capture_2026_12_29_diag_deep/contracts.json) (76 anonymized contracts)
> - [capture_2026_12_29_mgmt_config/contracts.json](../../tests/fixtures/capture_2026_12_29_mgmt_config/contracts.json) (21 anonymized contracts)
> - Plus existing verified session contracts in [endpoint-contracts.yaml](../../research/protocol/endpoint-contracts.yaml) and `research/sources/sessions/04-configuration-management`, `05-anomaly-detection`, `06-alarm-configuration`.

---

## 1. Hard Non-Negotiable Invariants (Both Tracks MUST Obey)

1. **100% Read-Only Upstream Surface**:
   - Every promoted endpoint MUST be strictly read-only (`GET` or verified read-only `POST` query/list/chart/detail).
   - **NEVER** promote write/mutation endpoints (e.g. `saveTopoLayout`, `saveTopoScale`, `updateGraphSettingList`, `event/read`, `errorExport/creatTask`, `config/setting/save`, `updateBizSystemSetting`, `threadAnalysisList/analysis`).
   - Preserve exact verified wire paths verbatim (including observed double-slash paths like `/sys-api//remote/host/chart/...` and `/sys-api//remote/process/chart/...` — do NOT rewrite paths without evidence).
2. **Zero-Guessing Identity Lineage**:
   - Every ID passed to an upstream request (`bizSystemId`, `applicationId`, `instanceId`, `actionId`, `hostId`, `processName`, `metricCategory`, `problemId`, `callerBizSystemId`, `calleeBizSystemId`, `componentName`, `traceId`) MUST come strictly from a finalized parent Evidence Item's `wire_identity` via `--from <run_id/item_ref>` (or explicit root/global read recipes that require no parent entity).
   - Never fabricate or infer missing IDs from display names or IPs.
3. **Zero Third-Party Runtime Dependencies**:
   - Python core (`src/tingyun_cli/`) MUST remain **100% Python stdlib only** (tested by `test_gateway_governor.py` / stdlib checks).
   - Node plugin (`integrations/dsh-plugin-tingyun/`) MUST remain **zero third-party runtime dependencies** (Node stdlib + host peer APIs only).
4. **Zero-Write / Zero-HTTP Local Analytics**:
   - Every `analyze` mode in `local_analytics.py` MUST perform **0 upstream HTTP requests**, **0 filesystem writes**, **0 `RunStore` instantiations**, **0 `.inflight/` access**, and enforce strict bounded read/output budgets (`<= 8` runs, `<= 16` artifacts, `<= 4 MiB` decoded JSON input, `<= 16 KiB` JSON output, finite numbers only, `allow_nan=False`).
5. **PII & Secret Hygiene**:
   - Runtime normalizers MUST mask sensitive/PII fields before writing Evidence Artifacts:
     - Secrets/credentials: `logAk`, `logSk`, webhook URL query/token segments, Authorization/Cookie/token keys.
     - Personal PII (Track B recipient/push endpoints): mask `email`, `mobileNo`, `enterpriseWechatId`, `recipientEmail`, `recipientSms` (e.g. keep presence boolean + masked preview like `u***@***` / `***0001`, never store raw phone/email/AK/SK in normalized Evidence).
   - Never commit real tenant names, real IPs (use RFC 5737 `192.0.2.x`), real hostnames, real SQL literals, or raw capture folders.
6. **Clean Parallel Merge Discipline**:
   - **Track A branch**: `feat/v15-track-a-fullstack-diag`
   - **Track B branch**: `feat/v15-track-b-config-governance`
   - **DO NOT touch** in either branch:
     - `research/protocol/endpoint-contracts.yaml`, `research/protocol/workflows.yaml`, `research/protocol/tingyun-capability-protocol.md`, `research/protocol/gaps-and-conflicts.md`, `research/generated/*`, `tests/test_research_convergence.py` (instead, each track writes its own isolated machine-readable delta file `research/protocol/deltas/v15-track-a.json` or `research/protocol/deltas/v15-track-b.json` so both branches pass `check_protocol_consistency.py`, `research_views.py check`, and `test_research_convergence.py` with ZERO merge conflicts!).
     - `integrations/dsh-plugin-tingyun/package.json` version (kept at `1.3.0`; maintainer bumps unified version and builds `.tgz` after merging both tracks).
   - Each track **MUST** run `PYTHONPATH=src python3 research/tools/generate_transition_reference.py` after updating `transitions.py` so `generate_transition_reference.py --check` passes on its branch (maintainer re-runs once post-merge).
   - In shared registration files (`safety.py`, `preflight.py`, `source_execution.py`, `source_normalization.py`, `transitions.py`, `cli.py`, `gateway.py`, `gateway_catalog.py`, `local_analytics.py`, `integrations/dsh-plugin-tingyun/index.js`, `integrations/dsh-plugin-tingyun/prompt.js`, `tests/test_branch_integration.py`, `tests/test_transition_graph_invariants.py`, `tests/test_action_contracts.py`), keep additions cleanly sectioned under `# --- v1.5 Track A ---` or `# --- v1.5 Track B ---` markers.

---

## 2. Shared Gateway & Plugin Parameter Union

To keep the `tingyun_read` tool schema compact and avoid parameter collisions:

1. **No new `source` parameter names are needed** — both tracks reuse existing `from`, `time_context`, `mode`, `chart`, `page`, `page_size`, `sort_field`, `sort_direction`.
2. **`mode` validation**:
   - In `integrations/dsh-plugin-tingyun/index.js`, widen `mode` from `enum: ['actions', 'analysis']` to `{ type: 'string', pattern: '^[a-z0-9_-]{1,48}$' }`.
   - Exact per-recipe `mode` allowlists are strictly enforced in Python (`preflight.py` / `gateway_catalog.py` / `diag_sources.py` / `config_sources.py`).
3. **One new `analyze` parameter (`run_ids`)**:
   - `run_ids`: comma-separated list of 1–8 finalized `run_id`s (`pattern: '^[A-Za-z0-9_.,-]{1,1024}$'`), validated in `gateway_catalog.py` and `index.js`, and passed to CLI as `--run-ids` if needed.
   - `analyze` modes across both tracks:
     - Existing: `compare_windows`, `assess_trace`
     - **Track A reserved**: `summarize_call_tree`, `diff_call_trees`, `compare_instances`
     - **Track B reserved**: `audit_observability_config`, `diff_app_configs`, `evidence_readiness`
   - In `integrations/dsh-plugin-tingyun/index.js`, each track adds ONLY its own reserved `analysis` enum values (maintainer unions the two lists on merge).

---

## 3. Track A Reservation & Ownership (`feat/v15-track-a-fullstack-diag`)

### 3.1 Exclusive Files Owned by Track A
- `src/tingyun_cli/diag_sources.py` (`DIAG_ROUTES`, `DIAG_PAGED`, `diag_request`, `diag_route_endpoints`)
- `src/tingyun_cli/normalize_diag.py` (`normalize_diag`)
- `src/tingyun_cli/call_tree_analytics.py` (`analyze_summarize_call_tree`, `analyze_diff_call_trees`, `analyze_compare_instances`)
- `research/protocol/deltas/v15-track-a.json`
- `tests/test_v15_fullstack_diag.py`
- Existing normalization polish allowed in Track A: `src/tingyun_cli/normalize_alarm.py` (chartable-item indicator & compact summary), `src/tingyun_cli/normalize_metrics.py` (`alarm-metric-series` short legend + unit), `src/tingyun_cli/normalize_instance.py` (`jvm-chart` thread_pool/clean series naming), `src/tingyun_cli/normalize_trace.py` (`trace-sql-info` explicit `truncated` marker), `src/tingyun_cli/normalize_shared.py` (`trace_logs` non-empty `timestamp/severityText/content` projection).

### 3.2 Reserved Track A Source Recipes (13 Recipes, Parameterized)

| Recipe CLI Name | Runtime Capability | Endpoints Covered (from `capture_2026_12_29_diag_deep` + verified index) | Input (`--from`) | Modes / Charts |
|---|---|---|---|---|
| `instance-metrics` | `instance_metrics` | `POST /server-api/graph/query/overview` (`metric=application_instance_list`) | `application` / `candidate` / `alarm_detail` (`applicationId`) | default (returns `instance` items with `hostId`, `processName`, `instanceIp`, `k8s*`, `P50/P95/P99`!) |
| `instance-meta` | `instance_meta` | `POST /server-api/graph/instance/receive` (`?metaInfo`), `POST /sys-api/host/linux/getHostByIpEnv` | `instance` (`applicationId`+`instanceId` or `ip`+`env`) | `--mode meta` (default), `by-ip` |
| `jvm-thread-pools` | `jvm_thread_pools` | `POST /server-api/instance/jvm/threadPool/getNames`; plus extend `jvm-chart` / `instance-state-chart` via `POST /server-api/instance/jvm/chart` (`ThreadPool`) and `POST /server-api/graph/query/diagram` (`thread_state_diagram`, `cpu_state_diagram`) | `instance` (lists `jvm_thread_pool` items with exact `metricCategory`); `jvm-chart --chart thread_pool` consumes `jvm_thread_pool` item | `--mode pools` (default), `thread-state`, `cpu-state` |
| `host-info` | `host_info` | `POST /sys-api/overview/queryHostInfo`, `POST /sys-api/overview/getUp`, `POST /sys-api/host/linux/getLinuxDevice`, `POST /sys-api/host/linux/getHostLogPathList` | `instance` / `instance_meta` / `deploy_host` / `request_host` (`hostId`) | `--mode info` (default), `up`, `devices`, `log-paths` |
| `host-chart` | `host_chart` | 8× `POST /sys-api/host/linux/druid/{cpuUsage,cpuUsageDetail,memory,memoryDistribution,network,diskThroughput,diskUsage,forks}` + 10× `POST /sys-api//remote/host/chart/{cpuUsage,load1PerCore,memory,majorPageFault,network,diskThroughput,diskIOPS,diskRWTime,diskIoUtil,diskUsage}` | `instance` / `instance_meta` / `host_info` / `deploy_host` / `request_host` (`hostId`) | `--chart` across all 18 verified chart keys |
| `process-remote-chart` | `process_remote_chart` | 6× `POST /sys-api//remote/process/chart/{cpuUsage,memory,diskIO,majorPageFault,openfile,swap}` | `instance` / `instance_meta` (`hostId` + `processName`, no `containerName` required) | `--chart cpu\|memory\|disk_io\|page_fault\|openfile\|swap` |
| `app-backtrace` | `app_backtrace` | `POST /server-api/graph/query/overview` (`metric=application_backtrace`) | `application` / `candidate` / `alarm_detail` (`bizSystemId`+`applicationId`) | default (upstream caller tree: app → `actionBacktrace` [with `traceId`] → `instanceBacktrace` → `ipBacktrace`) |
| `app-service-flow` | `app_service_flow` | `POST /server-api/graph/query/overview` (`metric=application_service_flow`) | `application` / `candidate` / `alarm_detail` (`bizSystemId`+`applicationId`) | default (multi-hop downstream service flow tree) |
| `topo-line` | `topo_line` | `POST /server-api/topo/line/application/{upList,downList,chart/up-response-throught-error}`, `GET /server-api/topo/line/application/chart/{up-response,down-response,up-response-throught-error/{response,throught,error}}`, `POST /server-api/topo/line/external/{upList,downList}`, `GET /server-api/topo/line/external/chart/{up-response,down-response}` | `business_system` / `application` / `topology_edge` / `external_dependency` | `--mode up-list\|down-list\|up-chart\|down-chart\|edge-overview\|edge-response\|edge-throughput\|edge-error\|ext-up-list\|ext-down-list\|ext-up-chart\|ext-down-chart` |
| `edge-traces` | `edge_traces` | `POST /server-api/action/trace` (paged) | `topo_line_item` / `topology_edge` / `business_system` / `application` (`bizSystemId`, `callerBizSystemId`, optional `callerApplicationId`) | paged (`--page`, `--page-size`, `--sort-field`, `--sort-direction`), emits `trace` items ready for `inspect_call_tree` / `trace-detail` |
| `background-list` | `background_list` | `POST /server-api/webaction/list/backgroundList`, `POST /server-api/graph/queryActionGraph`, `POST /server-api/graph/query/overview` (`top_response_time_ms`, `top_error`, `top_throughput`) | `application` / `candidate` / `background_action` | `--mode list` (default), `graph`, `top-response`, `top-error`, `top-throughput` |
| `db-deep` | `db_deep` | `POST /server-api/Database/{info,idc,actionName/list,applicationName/list}`, `POST /server-api/graph/component/queryDataBaseGraph`, `POST /server-api/component/chart/{respTime-throughput-database,errorRate-errorCount-count}` | `database_component` (`bizSystemId`, `componentSubtype`, `componentName`) | `--mode info` (default), `graph`, `actions`, `apps`, `idc`, `chart-resp-throughput`, `chart-error` |
| `nosql-deep` | `nosql_deep` | `POST /server-api/NoSQL/{componentName/list,overview,analysis,actionName/list,applicationName/list,trace}`, `POST /server-api/graph/component/queryNosqlGraph`, `POST /server-api/component/chart/respTime-throughput` | `business_system` (`components`/`overview`) or `nosql_component` (`analysis`/`graph`/`actions`/`apps`/`chart`/`traces`) | `--mode components` (default), `overview`, `analysis`, `graph`, `actions`, `apps`, `chart`, `traces` |
| `request-deep` | `request_deep` | `POST /server-api/graph/query/overview` (`response_time_breakdown_table`, `database_nosql_external_metric`, `request_instance_overview`, `request_host_overview`), `POST /server-api/graph/query/diagram` (`response_time_breakdown_trend`), `POST /server-api/action/affectUsers`, `POST /server-api/error/smart/{errorAPMData/list,errorUserData/list,errorDecompose/chart,exceptionDecompose/chart,exceptionStatistics/list}` | `candidate` / `application` / `request_info` / `error_smart_actions` | `--mode breakdown-table\|breakdown-trend\|components\|instances\|hosts\|affect-users\|error-apm-data\|error-user-data\|error-decompose\|exception-decompose\|exception-stats` |

*(14 crisp, high-cohesion parameterized recipes covering ~55 verified read-only endpoints!)*

### 3.3 Reserved Track A 0-HTTP `analyze` Modes
1. `summarize_call_tree` (input: `run_id` of a finalized `call_tree` Run, OR `trace` ref):
   - Critical path extraction, top-N exclusive bottlenecks, category breakdown (Code / Database / NoSQL / External / Async), **N+1 repeated SQL / external / method fan-out detector** (grouped by normalized signature, counting repeat count + cumulative exclusive/total time), and deepest root-cause exception spans.
2. `diff_call_trees` (input: `before`, `incident` refs/run_ids):
   - Hardened wrapper over `compare.py:diff_call_trees` with strict node (`<= 2048`) and depth (`<= 32`) budgets, entity/identity mismatch signaling, span latency amplification ranking, and added/missing subtree detection.
3. `compare_instances` (input: `run_id` of an `instance_metrics`/`instance_context` Run, OR `run_ids` of 2–8 instance Runs):
   - Hardened wrapper over `compare.py:compare_instances` detecting **single-instance skew vs fleet-wide degradation** across P50/P95/P99, error rate, throughput, CPU, and memory (explicit verdict: `SINGLE_INSTANCE_SKEW` | `FLEET_WIDE_DEGRADATION` | `BALANCED` | `INSUFFICIENT_DATA`).

---

## 4. Track B Reservation & Ownership (`feat/v15-track-b-config-governance`)

### 4.1 Exclusive Files Owned by Track B
- `src/tingyun_cli/config_sources.py` (`CONFIG_ROUTES`, `CONFIG_PAGED`, `config_request`, `config_route_endpoints`)
- `src/tingyun_cli/normalize_config.py` (`normalize_config`, including mandatory PII & secret redaction)
- `src/tingyun_cli/config_analytics.py` (`analyze_audit_observability_config`, `analyze_diff_app_configs`, `analyze_evidence_readiness`)
- `research/protocol/deltas/v15-track-b.json`
- `tests/test_v15_config_governance.py`

### 4.2 Reserved Track B Source Recipes (8 Recipes, Parameterized)

| Recipe CLI Name | Runtime Capability | Endpoints Covered (from `capture_2026_12_29_mgmt_config` + `sessions/04-06` verified contracts) | Input (`--from`) | Modes |
|---|---|---|---|---|
| `collection-settings` | `collection_settings` | `POST /server-api/data/business/{queryGlobalSetting,queryBizSystemSetting,queryApplicationSetting,queryInstanceSetting,queryApplicationSnapShotSetting,queryGlobalLogBackSetting,queryBizSystemLogBackSetting}`, `POST /server-api/data/business/applicationSetting/{actionNamingList,customIndicatorsList}` | none (`global`/`logback-global`), `business_system` (`biz-system`/`logback-biz`), `application`/`candidate`/`alarm_detail` (`application`/`snapshot`/`action-naming`/`custom-indicators`), `instance` (`instance`) | `--mode global\|biz-system\|application\|instance\|snapshot\|action-naming\|custom-indicators\|logback-global\|logback-biz` |
| `data-items` | `data_items` | `POST /server-api/config/dataitem/{pagelist,pagelistForError,sourcefrom/pagelist,loadItemStatus}`, `POST /server-api/data/business/applicationSetting/{dataItemList,findOnDataItemByApplicationId,findOffDataItemByApplicationId,findOnDataItemByBizSystemId,findOffDataItemByBizSystemId}` | none (`list`/`error-list`/`source-list`/`status`), `business_system` (`biz-on`/`biz-off`), `application` (`app-items`/`app-on`/`app-off`) | `--mode list\|error-list\|source-list\|status\|app-items\|app-on\|app-off\|biz-on\|biz-off` (paged where applicable) |
| `error-config` | `error_config` | `POST /server-api/error/smart/settings/load/{basic,biz,codes,ignore/class,msg,pages}` | `business_system` / `application` (per verified session 04 request shape) | `--mode basic\|biz\|codes\|ignore-class\|msg\|pages` |
| `anomaly-policies` | `anomaly_policies` | `POST /nalarm-api/config/setting/getProblemTemplatePolicy/condition/{100,200,300,400,500}`, `POST /nalarm-api/config/setting/problem/getResetTime`, `POST /platform-api/platform/baseline/defaultBaseline` | none (root read-only) | `--mode c100\|c200\|c300\|c400\|c500\|reset-time\|default-baseline` |
| `alarm-delivery` | `alarm_delivery` | `POST /nalarm-api/config/setting/defaultList`, `POST /platform-api/config/event/policy/{pageList,searchInitView}`, `POST /platform-api/config/notification/tmpl/{pageList,initView}`, `POST /platform-api/platform/recipient/{getPageGroupList,getPageRecipientList}`, `POST /platform-api/platform/push/{list,platforms,pushes}`, `POST /platform-api/platform/worktime/getList` | none (or `notify_template` item for `notify-template-init` carrying `id` + `channelType`) | `--mode default-policies\|response-policies\|response-init\|notify-templates\|notify-template-init\|recipient-groups\|recipients\|push-channels\|push-platforms\|push-summary\|worktimes` |
| `event-center` | `event_center` | `POST /nalarm-api/query/event/{pageList,count,chartOfStatus,chartOfDataSource}`, `POST /nalarm-api/event/trace/resolveChartState`, `POST /nalarm-api/api/event/getWarnAndCriticalCounts` | none (time-scoped root read-only) | `--mode events\|count\|by-status\|by-source\|resolve-chart\|warn-critical` (paged for `events`) |
| `problem-detail` | `problem_detail` | `POST /nalarm-api/problem/detail/problemId/{problemId}` (strict `valid_business_id` / numeric check in `safety.py`) | `global_problem` / `app_problem` (`problemId` from verified wire identity) | default |
| `system-catalog` | `system_catalog` | `POST /server-api/application/business/{list,systemConfList}`, `POST /server-api/application/app/list/score`, `GET /server-api/web/config/profile` | none (`biz-list`/`biz-conf`/`web-profile`) or `business_system` (`app-scores`) | `--mode biz-list\|biz-conf\|app-scores\|web-profile` |

*(8 crisp, high-cohesion parameterized recipes covering ~36 verified read-only config & governance endpoints!)*

### 4.3 Reserved Track B 0-HTTP `analyze` Modes
1. `audit_observability_config` (input: `run_ids` — 1–8 finalized config/alarm/delivery/data-item/error-config Runs):
   - Deterministically flags:
     - **Collection blind spots**: `monitoringEnabled=0`, `exceptionStackEnabled=0`, `slowCalltreeEnabled=0`, `hotspotEnabled=0`, `logTraceEnabled=0`, `obfuscatedSqlEnabled=1`, extreme `slowCalltreeThreshold` or low `samplingRate`.
     - **Layer override conflicts**: e.g., `systemExceptionStackEnabled=1` overridden by `exceptionStackEnabled=0`, or global vs app/instance drift.
     - **Error suppression risks**: overly broad `ignoredExceptionClasses` / `ignoredStatusCodes` / `ignoredParams`.
     - **Alarm delivery chain gaps**: enabled alarm rules or response policies without active push channels, empty recipient groups, disabled templates, or restricted worktimes.
     - **Troubleshooting cross-link tags** (`explains_empty_signals`: e.g., `EMPTY_STACK_DATA`, `EMPTY_HOTSPOT`, `EMPTY_TRACE_LOGS`, `SQL_MASKED`, `ERROR_SUPPRESSED`).
2. `diff_app_configs` (input: `before`, `incident` finalized config item refs — supports same app across time OR App A vs App B):
   - Diffs all structured settings (95-key app settings, 49-key global settings, biz/instance settings, DataItem sets, error ignore rules), grouped by `diagnostic_impact` (`HIGH` / `MEDIUM` / `LOW`), never leaking masked secret values.
3. `evidence_readiness` (input: `run_ids` — 1–8 finalized Runs from an investigation):
   - Pure in-memory 0-write consolidation over `system_model` + `evidence_composition` logic (refactored to read-only memory path without writing files), reporting verified entity/edge coverage, cross-run lineage proofs, and explicit `missing_evidence_gaps` before RCA reporting.

---

## 5. Verification Gate Required Before Pushing Either Branch

Both tracks MUST pass **100% offline** before committing and pushing their branch:
```bash
TY_PROVIDER_TRANSPORT=tcp node integrations/check-offline.mjs
```
Specifically verify:
- `pytest` (all existing 550+ tests + comprehensive new track test suite — all green, zero third-party Python imports)
- `research/tools/check_protocol_consistency.py` PASS
- `research/tools/generate_transition_reference.py --check` PASS
- `research/tools/research_views.py check` PASS
- `docs` schema & local markdown links PASS
- `git diff --check` PASS
- Node syntax, `integrations/tests/cross-platform.test.mjs`, self-contained package check, and all 3 Playwright E2E modes (`proxy`, `--managed`, `--profile`) PASS.
