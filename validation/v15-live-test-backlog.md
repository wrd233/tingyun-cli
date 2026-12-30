# v1.5.1 / Plugin v1.5.0 真机实测问题与优化追踪表

> **用途**：持续收集 `tingyun-cli v1.5.1` + `dsh-plugin-tingyun v1.5.0` 在真实内网环境测试中暴露出来的具体 Bug、预算瓶颈、建模缺口与体验打磨项；待多轮测试收集充分后一次性集中修复、补回归测试并发布补丁版。
>
> **脱敏约定**：本文档严格只记录技术现象、指标量级、接口行为与源码定位，**不写入任何真实业务系统名、应用名、主机名、内网 IP、SQL 表名、策略名或个人联系方式**。

---

## 问题总览

| 编号 | 优先级 | 类别 | 简述 | 涉及模块 | 状态 |
|---|---|---|---|---|---|
| `LIVE-001` | **P0** | Bug / 协议兼容 | `jvm-thread-pools --mode pools` 遇到服务端占位 `0` 误报 `PROTOCOL_SHAPE_MISMATCH` | [normalize_diag.py](../src/tingyun_cli/normalize_diag.py) | `OPEN` |
| `LIVE-002` | **P0** | 容量预算 | `MAX_ANALYZE_DECODE_BYTES = 4 MiB` 挡住真实 922 节点调用树（5.8 MiB）与 1000 行候选集（4.8 MiB） | [local_analytics.py](../src/tingyun_cli/local_analytics.py)、[call_tree_analytics.py](../src/tingyun_cli/call_tree_analytics.py) | `OPEN` |
| `LIVE-003` | **P1** | 建模缺口 | `evidence_readiness` 未识别 v1.3/v1.4/v1.5 运维制品，返回 `NO_VERIFIED_ENTITIES` | [system_model.py](../src/tingyun_cli/system_model.py)、[config_analytics.py](../src/tingyun_cli/config_analytics.py) | `OPEN` |
| `LIVE-004` | **P2** | 预算体验 | `MAX_ANALYZE_RUNS = 8` 导致完整配置+投递体检（9–12 个小 Run）被迫拆成两次调用 | [local_analytics.py](../src/tingyun_cli/local_analytics.py)、[gateway_catalog.py](../src/tingyun_cli/gateway_catalog.py)、[index.js](../integrations/dsh-plugin-tingyun/index.js) | `OPEN` |
| `LIVE-005` | **P2** | 审计补全 | `audit_observability_config` 尚未将 `traceExternalEnabled=0` 纳入外调链路盲区发现 | [config_analytics.py](../src/tingyun_cli/config_analytics.py) | `OPEN` |
| `LIVE-006` | **P2** | 信号提示 | `compare_instances` 在未越绝对阈值但存在明显相对偏斜（如 P95 +27%、错误率 3.7×）时缺少温和相对偏斜提示 | [call_tree_analytics.py](../src/tingyun_cli/call_tree_analytics.py) | `OPEN` |

---

## 第一轮真机首测记录（2026-12-30，单业务系统 120 分钟冻结窗全栈体检）

### `LIVE-001`（P0 · Bug）：`jvm-thread-pools --mode pools` 真机误报 `PROTOCOL_SHAPE_MISMATCH`
- **现象**：对在线 Java 实例执行 `jvm-thread-pools --mode pools` 返回 `FAILED / PROTOCOL_SHAPE_MISMATCH`，进而导致后续 `jvm-chart --chart thread_pool` 因缺少有效 `jvm_thread_pool` 引用而阻断。
- **已验证根因**：
  - 真实听云接口 `POST /server-api/instance/jvm/threadPool/getNames` 返回的每条线程池对象中，携带的 `bizSystemId`、`applicationId`、`instanceId` 均为占位整数 **`0`**（与 `db-list` 的 `bizSystemId: 0` 占位行为一致）。
  - 脱敏合成夹具将 `0` 替换成了合成 ID，离线单测未覆盖占位 `0` 形态。
  - [normalize_diag.py](../src/tingyun_cli/normalize_diag.py#L56-L59) 中的 `_verify()` 仅放行 `(None, "")`，未放行占位 `0` / `"0"`，导致行级校验抛出 `ValueError` 并转为 `PROTOCOL_SHAPE_MISMATCH`。
- **修复方向**：
  - 确认所有可能返回占位 `0` 的端点（优先 `jvm_thread_pools`，并排查 `normalize_diag.py` 中其他 `_verify` 调用点），对明确的占位 `0` 沿用父级已验证 `bound_identity`（严禁对非零不匹配 ID 放行）。
  - 在 `tests/test_v15_fullstack_diag.py` 补充服务端返回 `bizSystemId=0 / applicationId=0 / instanceId=0` 的回归测试。

### `LIVE-002`（P0 · 容量预算）：真实调用树与候选集触发 `MAX_ANALYZE_DECODE_BYTES = 4 MiB` 拦截
- **现象**：
  - 真实 922 节点调用树（远低于 `MAX_NODES = 2048` 限制）落盘 JSON 体积为 **6,093,957 字节（5.8 MiB）**，`summarize_call_tree` 返回 `LOCAL_ERROR / INPUT_BUDGET`。
  - 真实 `collect` 候选集落盘 JSON 体积为 **5,065,991 字节（4.8 MiB）**，与调用树一同传入 `evidence_readiness` 同样返回 `INPUT_BUDGET`。
- **已验证根因**：
  - [local_analytics.py](../src/tingyun_cli/local_analytics.py#L42) 定义的全局输入解码上限 `MAX_ANALYZE_DECODE_BYTES = 4 * 1024 * 1024`（4 MiB）偏小，是按小型合成夹具估算的，未匹配真实生产大树（含 `call_tree` 原树 + 节点列表冗余字段）和 1000 行候选集的真实磁盘大小。
- **修复方向**：
  1. 评估并提高 `MAX_ANALYZE_DECODE_BYTES`（例如 24–32 MiB，保持 `MAX_ANALYZE_OUTPUT_BYTES = 16 KiB`、`MAX_NODES = 2048`、`MAX_DEPTH = 32` 严格不变，防止模型上下文膨胀）；
  2. 核查 `call_tree` 落盘证据的体积构成，检查是否存在可安全瘦身且不破坏向后兼容的重复字段；
  3. 补充 > 6 MiB 真实量级调用树与候选集的 `summarize_call_tree`、`diff_call_trees`、`evidence_readiness` 压力回归单测。

### `LIVE-003`（P1 · 建模缺口）：`evidence_readiness` 未纳入 v1.3/v1.4/v1.5 运维制品
- **现象**：将 `app-backtrace`、`app-callers`、`trace-search`、`instance-metrics`、`db-list`、`db-sql-list` 与配置 Run 传入 `evidence_readiness` 时，返回 `PARTIAL` 且报告 `NO_VERIFIED_ENTITIES = 8`。
- **已验证根因**：
  - [system_model.py](../src/tingyun_cli/system_model.py#L18) 的 `MODELED_ARTIFACTS` 仍停留在早期核心制品集合，未把 v1.3/v1.4/v1.5 新增的运维与配置制品纳入实体/血缘建模。
- **修复方向**：
  - 在 `evidence_readiness`（或 `system_model.py` 兼容扩展）中增加对 `trace_search`、`instance_metrics`、`instance_meta`、`app_backtrace`、`app_service_flow`、`app_callers`、`app_callees`、`app_components`、`db_*`、`nosql_*`、`collection_settings`、`alarm_delivery` 等制品的实体与边识别；
  - 保持严谨的血缘校验（不因为制品存在就自动宣称 `candidate_to_trace` 已验证）。

### `LIVE-004`（P2 · 预算体验）：`MAX_ANALYZE_RUNS = 8` 导致完整配置体检需拆两组
- **现象**：一次完整可观测性 + 告警投递体检（全局设置 + 应用设置 + 错误配置 + 忽略码 + 响应策略 + 推送通道 + 推送摘要 + 接收组 + 通知模板 + 工作时段）通常需要 9–12 个小型配置 Run（每个仅数 KiB），受 [local_analytics.py](../src/tingyun_cli/local_analytics.py#L40) 的 `MAX_ANALYZE_RUNS = 8` 与 `run_ids` 校验限制被迫拆成两组互补调用。
- **修复方向**：
  - 同步将 `MAX_ANALYZE_RUNS`（及 `gateway_catalog.py`、`index.js` 中 `run_ids` 上限和 `MAX_ANALYZE_ARTIFACTS`）从 8 适度提升至 16（输出预算仍硬卡 ≤ 16 KiB，输入总字节预算保持受控）。

### `LIVE-005`（P2 · 审计补全）：`audit_observability_config` 漏报 `traceExternalEnabled=0`
- **现象**：应用级配置中 `traceExternalEnabled=0`（外调链路追踪关闭）实际影响外部依赖 Trace 可见性，但当前 `audit_observability_config` 未将其作为独立盲区条目检出。
- **修复方向**：
  - 在 [config_analytics.py](../src/tingyun_cli/config_analytics.py) 中增加对 `traceExternalEnabled == 0` 的检查（关联 `explains_empty_signals` 如 `EMPTY_EXTERNAL_TRACE`），同时校验全局与系统层的继承覆盖冲突。

### `LIVE-006`（P2 · 信号敏感度）：`compare_instances` 缺少温和相对偏斜提示
- **现象**：双实例场景中，一台实例的 P95 高出约 27%、平均高 15.4%、错误率高 3.7 倍（但绝对值低于 5% 阈值，且 `cpu`/`memory` 指标为空），`compare_instances` 判定为 `BALANCED`（`completeness=PARTIAL`），需要模型额外手工心算才看出相对偏斜。
- **修复方向**：
  - 不改变现有 `BALANCED / SINGLE_INSTANCE_SKEW / FLEET_WIDE_DEGRADATION` 的保守判定标准（避免误报或过拟合）；
  - 在结果中增加纯统计的 `relative_spread`（如 `max / min` 比值或与中位数差值），让模型一眼看到温和偏斜而无需心算。

---

## 观察到的听云上游平台特性（非本工具 Bug，后续测试与排障需留意）

1. **依赖视图互补性**：部分活跃应用在 `app-service-flow` 返回 `EMPTY`，且 `app-backtrace` 可能不列出同业务系统内上游调用方；排障时需与 `app-callers`、`app-callees`、`app-components` 及拓扑边交叉互证。
2. **DB 组件汇总口径差异**：真实环境中观察到 `db-list` 组件级汇总字段（`count / traceCount / respTime`）为 `0`，但同时间窗 `db-sql-list` 与代表 Trace 均存在大量 SQL 执行与慢 SQL；排查 DB 问题不能只看 `db-list` 汇总就下“无慢 SQL”结论。
3. **告警策略与投递组件绑定不可直接反查**：当前已验证的 `response-policy` 列表项不含推送通道、通知模板、接收组或工作时段的外键 ID；若后续需要打通“精确绑定验证”，需在合适时机对**响应策略只读详情页**做一次定向补录（验证 `POST /platform-api/config/event/policy/{id}` 等详情接口）。

---

## 后续实测追加记录区

> 后续每完成一轮真机测试，按 `LIVE-007`、`LIVE-008`… 顺序追加到上方总览表和下方详情区，积累完毕后统一打包修复发版。
