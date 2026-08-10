# 黄金链路 3：慢事务与异常 Trace 深潜

## 用户问题

"这条事务为什么慢/报错？慢点在哪？SQL/异常/外部调用是什么？"

## 最小起始身份

- 已有 candidate（collect/recent-requests 产物）或 alarm-detail（$$transaction）→ `investigate --action investigate_trace` 得到 Trace item。

## 默认第一步

1. `investigate_trace` → Trace summary/topology/exceptions。
2. `investigate --action inspect_call_tree` → 调用树（trace_tree_node items，每个带 treeId/traceId/bizSystemId/queryTimestamp）。
3. 按节点类型下钻（当前 Runtime Transitions 引导，禁止猜节点）：
   - SQL/execute 节点 → `source trace-sql-info`
   - 异常节点 → `source trace-exceptions`
   - 慢方法节点 → `source trace-stack`
4. 顶层上下文：`source trace-snapshot-info`（trace item）→ 真实 URL、action/instance、耗时、线程、异常名、业务参数。
5. 需要实例环境时：从 snapshot 的 instanceId → application-instances 校验后 `source agent-version`。

## 身份与时间规则

- trace-sql-info/exceptions/stack 只接受 exact `trace_tree_node`（treeId+traceId+bizSystemId+queryTimestamp）。
- trace-snapshot-info 只接受 exact Trace item（traceId+bizSystemId）。
- 时间窗口使用 Trace 的 queryTimestamp/时间上下文，不跨窗口比较。

## 调查完成的最小证据集合

- Trace 真实 URL（snapshot）
- 调用树慢点节点
- 慢点支撑事实：SQL 文本 / 异常栈 / 外部调用
- 实例与探针环境（agent-version，按需）
- 平台未提供的信息（如 SQL 耗时、数据源字段——traceSqlInfo 响应只有 SQL 文本）

## 哪些结论不能仅靠听云证明

- SQL 执行计划、数据库侧耗时归因。
- 应用代码根因。

## BLOCKED / EMPTY / PARTIAL

- 用普通 Trace item 调 trace-sql-info → BLOCKED（SOURCE_IDENTITY_INCOMPLETE），必须先 inspect_call_tree，并从 Call Tree Run 的 `trace_tree_node` 继续。
- trace-sql-info EMPTY → 该节点无 SQL 文本，不是失败。
- 若当前样例 Trace 无 SQL 节点：不扫描；用 fixture 锁定请求/归一化，在线记录为"未找到合适 canary"。
