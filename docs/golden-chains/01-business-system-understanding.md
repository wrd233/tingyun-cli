# 黄金链路 1：业务系统整体理解

## 用户问题

"帮我了解一下 XX 业务系统：有哪些应用、拓扑关系、核心事务、健康情况、最值得下钻的点。"

## 最小起始身份

- `discover --query <业务系统名片段>` 得到 Discovery Run 与 `business_system_candidate` item_ref。

## 默认第一步

1. `discover` → 得到 bizSystemId。
2. `run show <discovery>` / `can --from <discovery/candidate>` → 确认 `collect` Transition。
3. `collect --from <discovery/candidate> --time-context <window>` → 拓扑、性能、候选对象（3 个逻辑请求，不可变 Run）。

## 依据证据选择下一步（条件调用）

- 先用 `run show` / `item show` 阅读有界 Node View；只有深度审计才直接打开 `topology.json`。找出少数关键应用执行下面分支，**不要全量**。
- 应用技术属性：`source application-info`（需 candidate item 的 applicationId）→ 语言/技术栈/展示名。
- 实例分布：`source application-instances` → instanceId 列表（后续 JVM/CPU/Agent 必须从这里拿身份）。
- 外部依赖：`source external-calls`。
- 候选热点：`inspect candidates top --metric p99|error_rate` 收窄到 1–3 个事务。
- 健康窗口：`source health-windows`（返回 begin/end/eventLevel/eventType；**不是代表 Trace**）。
- 代表性 Trace：`source recent-requests --ranking response|error` → 对目标事务 `investigate`。

## 身份与时间对齐规则

- candidate → application-info/health-windows：applicationId 必须来自同一 candidate 的 wire_identity。
- instance 系列（agent-version/instance-cpu-chart/jvm-chart）只能挂在 application-instances 产出的 instance item 上。
- 所有 source 使用同一 time_context 窗口（优先 last_60m 或用户指定窗口）。

## 调查完成的最小证据集合

- 业务系统内应用清单（application-info：语言/技术栈）
- 拓扑（节点 + 边 + 基本指标）
- 关键应用的实例分布
- 外部依赖
- 性能/错误热点（top candidates）
- 代表性 Trace（investigate 结果）
- 真实 URL（来自 trace-snapshot-info 或已验证链接）

## 哪些结论不能仅靠听云证明

- 应用代码逻辑、定时任务、配置变更、发布历史。
- 业务影响（"用户无法下单"）需要人工确认。

## BLOCKED / EMPTY / PARTIAL 时如何继续

- applicationId 缺失 → BLOCKED（SOURCE_IDENTITY_INCOMPLETE），回到 collect 产物取 identity。
- health-windows EMPTY → 该窗口无健康事件，不强行扩大窗口。
- PARTIAL collect → 逐个读取 artifact status，保留成功证据。
