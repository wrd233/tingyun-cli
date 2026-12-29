# Advanced Source Command Reference

Every command below is one explicit, bounded READ recipe that creates one immutable SOURCE Run. Prefer discovery through `item show` and `can`; the generated kind/identity/parameter contract is [`transitions.md`](transitions.md), while this file is the exhaustive parser namespace reference.

All identity-bound forms accept either:

```text
--from run-.../item-...
```

or the compatible legacy pair:

```text
--source-run-id run-... --source-item-ref item-...
```

They cannot be mixed. Each command also requires `--time-context`.

## Global bounded recipes

- `alarm-events` (`--event-type`, `--page` 1–20, default 1, 10 rows per request)
- `alarm-rules`
- `alarm-config-catalog`
- `alarm-summary` (`--chart trigger|count`)
- `apm-profiles`

## Business system, application and request

- `performance-error-series`
- `performance-throughput-series`
- `recent-requests` (`--ranking response|error|throughput`)
- `application-instances`
- `application-info`
- `request-info`
- `action-charts` (`--chart request_trace_type|response_time_breakdown|throughput_diagram`)
- `apdex-series`
- `health-windows`
- `health-level-statistics`
- `external-calls`
- `external-traces` (component or exact dependency, `--page` 1–20, `--page-size` 1–50, default 20)
- `error-smart-actions`
- `error-smart-exceptions`
- `error-traces` (`--error-name` exact signature)
- `trace-locate`

## Alarm continuation

- `alarm-detail`
- `alarm-metric-series`

## Instance continuation

- `agent-version`
- `instance-agent-check`
- `instance-cpu-chart`
- `jvm-chart` (`--chart heap|gc|threads|session|thread_pool`)

## Exact Trace / Call Tree continuation

- `trace-snapshot-info`
- `trace-logs`
- `trace-sql-info`
- `trace-exceptions`
- `trace-stack`

Trace SQL, exceptions and stack require an exact `trace_tree_node` carrying `bizSystemId + treeId + traceId + queryTimestamp`. The CLI never guesses a node or traverses a tree automatically. `trace-locate` requires an `error_trace` item; it does not accept a naked trace GUID.

For parser-level options and the current generated list, run `tingyun source --help` and `tingyun source <command> --help`.

## v1.3 录制验证的单请求调查

所有命令要求 `--from`、`--time-context`。一次只读一页，沿 `can` 选择下一项。

- `interface-list` 支持 `--action-name`、`--sort-field response`、`--sort-direction ASC|DESC`，最多保留 1000 行。选择 IF 接口后可查 `action-decompose`、`action-response-quantile`（原样保留服务端的分位名，本次为 P50/P80/P95/P99）。
- `trace-search` 支持 `--action-type TX|IF|BG`、`--trace-status 2`、`--timeframe 500-5000`、`--request-id`、`--page` 1–20、`--page-size` 1–50（默认 15）、`--sort-field timestamp`、`--sort-direction asc|desc`。本批只观察到状态码 2，不推断其含义或其他编码。DubboProvider TX,IF 默认带 IF。结果为 trace，可接 inspect_call_tree、trace-snapshot-info 和 trace-logs。
- `app-components` 的 External 行可查 external-calls、external-traces、`external-response-chart`、`external-time-percentage`。选择 external-calls 的对端后，external-traces 自动绑定 opName。
- `biz-overview` 返回业务系统计数和直方图。应用级查询包括 `app-callers`、`app-callees`、`app-events`、`app-problems` 和 `app-problem-detail`。后两项仅展示听云平台信号，详情录制只有空列表。
- `error-impact-detail`、`error-messages`、`error-trend` 继承 error-smart-exceptions 的原始错误名、级别和模式。业务系统入口需 `--error-name` 明文类名，限定 EX / Code Exception。影响分布的 percent、tracePercent 保留原始比例，不显示用户标识。

## v1.4.0

每步创建一个 SOURCE Run。下表列出可用的来源类型。无需来源的入口可以直接加 `--time-context last_60m` 运行。其余命令用 `--from <run/item>` 选择上一轮的具体 Item。每次只查一页或一张图。

<!-- runtime-source-table -->
| 命令 | 来源 | 选项 |
| --- | --- | --- |
| `db-list` | business_system_candidate |  |
| `db-sql-list` | database_component | `--mode` actions、analysis |
| `db-sql-traces` | database_sql |  |
| `db-operations` | database_component |  |
| `db-errors` | database_component |  |
| `db-connection-pool` | database_component, database_pool | `--chart` list、database、pool |
| `deploy-hosts` | 无需来源 | `--page` 1–20、`--page-size` 1–50，默认 1、10 |
| `host-processes` | deploy_host, host_process |  |
| `process-chart` | host_process | `--chart` cpu、memory、memory_ratio、disk_io、openfile、openfile_ratio、swap、num、page_fault |
| `global-topo` | 无需来源, topology_node |  |
| `global-problems` | topology_node | `--page` 1–20、`--page-size` 1–50，默认 1、10 |
| `app-settings` | candidate, alarm_detail, application_info |  |
| `log-overview` | topology_node | `--page` 1–20、`--page-size` 1–50，默认 1、10 |
<!-- runtime-source-table -->

- 数据库按业务系统调用 `componentName/list`。录制行中的 `bizSystemId=0` 是占位值，沿用请求所属业务系统。保留 `respTime`、`throught`、`errorRate` 原值。默认 `actions` 返回调用动作排行，只有带 `actionId + actionType` 的行可查样本。`analysis` 按耗时降序展示 `opName` SQL 文本，录制没有能关联动作的 SQL ID。样本缺少 `traceId`，停在 `database_sample`。
- 连接池从组件默认读 `list`，选 `database` 查数据库趋势。从池条目读 `pool`，使用该条目的 metricCategory、应用和实例。部署清单、进程实例和应用设置是当前配置，不回溯历史。
- 部署主机使用 `id`，不能取占位字段 `hostId=0`。从主机查部署进程，从进程再查一次 `host-processes` 可取得监控页的环境和容器。直接从部署进程查图使用录制的 `default` 环境。图按主机、环境、进程名和容器名查询，不按 PID 归因。必须显式指定一张进程图。
- 全局拓扑无来源时读取应用层横图（maxCount 100），选择节点后读取纵图。`global-problems` 仅有应用和应用实例目标的录制，固定 `status=[1]`、`timePeriod=0`。两次 HTTP 200 均为业务码 1005，记 FAILED，尚无成功问题行证据。仅投影平台观测。日志仅验证应用筛选的空列表，数据库异常也只验证空列表。
- 应用设置分别显示采样、异常栈和慢调用树的原始开关，无法由这些开关推定独立的堆栈快照开关。Trace 与调用树的 `run show` 可查看本地提取的疑似问题、方法统计、带参数节点数和数据库节点耗时，无额外 HTTP。

## v1.5 Track A 全栈排查

用 `--from <run_id/item_ref>` 选择已完成 Run 的条目，用 `--time-context` 指定查询窗口。只跟随条目提供的可用动作。每次查询只读一个端点。缺少身份时停止，不用名称或 IP 猜测主机、应用或业务系统 ID。

- 从应用或告警详情查 `instance-metrics`，选实例查 `instance-meta`。有 `hostId` 可查主机，有 `hostId + processName` 可查远程进程，无需容器名。查询线程池先用 `jvm-thread-pools --mode pools`，再从池条目查 `jvm-chart --chart thread_pool`，原样继承 `metricCategory`。
- 选有明确调用双方身份的拓扑边查 `topo-line`，再从边明细查 `edge-traces`。有对应身份的 Trace 可继续用 `investigate_trace` 或 `inspect_call_tree`。单独一个业务系统 ID 无法确定调用双方。应用时间窗查询返回的日志只表示同窗口证据，不能据此认定属于某条 Trace。
- `alarm-detail` 的 `chartable_item_refs` 列出可画图的子项。用这些条目的 `item_ref` 继续查询 `alarm-metric-series`。

| 命令 | 参数与可选值 |
| --- | --- |
| `instance-metrics` | 无需选择模式 |
| `app-backtrace` | 无需选择模式 |
| `app-service-flow` | 无需选择模式 |
| `instance-meta` | `--mode` `meta`、`by-ip` |
| `jvm-thread-pools` | `--mode` `pools`、`thread-state`、`cpu-state` |
| `host-info` | `--mode` `info`、`up`、`devices`、`log-paths` |
| `host-chart` | `--chart` `druid_cpu`、`druid_cpu_detail`、`druid_memory`、`druid_memory_dist`、`druid_network`、`druid_disk_throughput`、`druid_disk_usage`、`druid_forks`、`remote_cpu`、`remote_load`、`remote_memory`、`remote_page_fault`、`remote_network`、`remote_disk_throughput`、`remote_disk_iops`、`remote_disk_rw_time`、`remote_disk_io_util`、`remote_disk_usage` |
| `process-remote-chart` | `--chart` `cpu`、`memory`、`disk_io`、`page_fault`、`openfile`、`swap` |
| `topo-line` | `--mode` `up-list`、`down-list`、`up-chart`、`down-chart`、`edge-overview`、`edge-response`、`edge-throughput`、`edge-error`、`ext-up-list`、`ext-down-list`、`ext-up-chart`、`ext-down-chart` |
| `edge-traces` | `--page` 1–20，`--page-size` 1–50（默认 20），`--sort-field timestamp`，`--sort-direction asc` 或 `desc` |
| `background-list` | `--mode` `list`、`graph`、`top-response`、`top-error`、`top-throughput` |
| `db-deep` | `--mode` `info`、`graph`、`actions`、`apps`、`idc`、`chart-resp-throughput`、`chart-error` |
| `nosql-deep` | `--mode` `components`、`overview`、`analysis`、`graph`、`actions`、`apps`、`chart`、`traces` |
| `request-deep` | `--mode` `breakdown-table`、`breakdown-trend`、`components`、`instances`、`hosts`、`affect-users`、`error-apm-data`、`error-user-data`、`error-decompose`、`exception-decompose`、`exception-stats` |

### Gateway v2 本地分析

调用 `analyze`，用 `analysis` 选择下表模式。只读本地已落盘证据，每次最多读取 8 个 Run、16 个 Artifact、4 MiB 输入，返回最多 16 KiB。每棵树最多 2048 个节点、32 层。

| 模式 | 输入 | 如何解读 |
| --- | --- | --- |
| `summarize_call_tree` | 调用树 `run_id` 或 `trace` 引用 | Trace 必须唯一对应已完成的调用树。关键路径按根到叶的独占耗时之和选取。相同类型、归一化签名重复至少 3 次会提示 N+1。最深异常节点仅作为根因候选。 |
| `diff_call_trees` | `before` 和 `incident`，各为 Run ID 或引用 | 核对业务系统、应用、动作和已有动作类型。按调用路径匹配，列出耗时增量最大的 Span 及新增、消失的子树。 |
| `compare_instances` | 单个 `run_id` 或逗号分隔的 2–8 个 `run_ids` | 比较相同业务系统、应用和时间窗口的不同实例。跨 Run 需要已解析的时间范围。只使用各实例都有且单位一致的指标。 |

实例判断采用排查用的默认阈值。所有实例的同一指标都达到 P50 或 P95 1000 ms、P99 2000 ms、错误率 5%、CPU 或内存使用率 90% 中的任一阈值时，优先标记全体恶化。单个实例达到其余实例中位数的两倍且至少高出 5 个原单位（错误率为 1 个百分点）时标记单实例偏斜。没有共同指标、实例不足两个或多个实例偏斜时，返回 `INSUFFICIENT_DATA`。这些判定用于选择下一步排查方向，实际服务目标需另行核对。

## v1.5 Track B 配置治理、告警投递与可观测性自检

所有命令均严格只读，原始响应与归一化证据均自动脱敏（`logAk`、`logSk`、Webhook 凭据、接收人邮箱/手机号/企业微信 ID 均不落盘明文）。按模式要求决定是否需要 `--from`。

| 命令 | 参数与可选值 |
| --- | --- |
| `collection-settings` | `--mode` `global`、`biz-system`、`application`、`instance`、`snapshot`、`action-naming`、`custom-indicators`、`logback-global`、`logback-biz` |
| `data-items` | `--mode` `list`、`error-list`、`source-list`、`status`、`app-items`、`app-on`、`app-off`、`biz-on`、`biz-off`（支持分页的模式可带 `--page` / `--page-size`） |
| `error-config` | `--mode` `basic`、`biz`、`codes`、`ignore-class`、`msg`、`pages` |
| `anomaly-policies` | `--mode` `c100`、`c200`、`c300`、`c400`、`c500`、`reset-time`、`default-baseline` |
| `alarm-delivery` | `--mode` `default-policies`、`response-policies`、`response-init`、`notify-templates`、`notify-template-init`、`recipient-groups`、`recipients`、`push-channels`、`push-platforms`、`push-summary`、`worktimes` |
| `event-center` | `--mode` `events`、`count`、`by-status`、`by-source`、`resolve-chart`、`warn-critical`（`events` 支持 `--page` / `--page-size`） |
| `problem-detail` | 消费 `global_problem` / `app_problem` 条目的 `problemId` |
| `system-catalog` | `--mode` `biz-list`、`biz-conf`、`app-scores`、`web-profile` |

### 配置治理与完备性本地分析（Gateway v2 `analyze`，0 HTTP / 0 写盘）

| 模式 | 输入 | 如何解读 |
| --- | --- | --- |
| `audit_observability_config` | `run_ids`（1–8 个逗号分隔的已落盘配置/告警 Run ID） | 输出分级体检 `findings[]`（采集盲区、层级覆盖冲突、宽泛错误忽略、告警投递断点）及 `explains_empty_signals`（仅作为缺信号可能解释，缺失证据不等于投递失败证明）。 |
| `diff_app_configs` | `before` 与 `incident`（两个已落盘配置条目引用） | 支持同应用跨时间或跨应用横向漂移对比，按 `diagnostic_impact`（`HIGH`/`MEDIUM`/`LOW`）分组，始终保持密钥脱敏。 |
| `evidence_readiness` | `run_ids`（1–8 个调查 Run ID） | 纯内存编译跨 Run 系统画像与血缘校验，输出已证实实体/边统计与显式 `missing_evidence_gaps`。 |
