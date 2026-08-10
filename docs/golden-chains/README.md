# 黄金链路 Workflow 文档

四条高可读调查链路，供上层 Agent 按用户问题选择。它们是"稳定骨架 + 少量条件分支 + 明确终态"，不是机械接口序列。

| 链路 | 适用问题 | 文档 |
|---|---|---|
| 业务系统整体理解 | "这个系统里有哪些应用、谁依赖谁、健康吗、先看哪条 Trace？" | [01-business-system-understanding.md](01-business-system-understanding.md) |
| 告警到原因 | "这个告警为什么触发/恢复？同一实例的证据链是什么？" | [02-alarm-to-cause.md](02-alarm-to-cause.md) |
| 慢事务与异常 Trace 深潜 | "这条慢 Trace 慢在哪？SQL/异常/外部调用是什么？" | [03-slow-transaction-trace-deep-dive.md](03-slow-transaction-trace-deep-dive.md) |
| 独立 JVM/实例运行状态 | "这个实例 CPU/堆为什么这样？多实例是同步、轮转还是单点异常？" | [04-instance-runtime-investigation.md](04-instance-runtime-investigation.md) |

共同原则：

- 身份优先：只用 wire identity（bizSystemId/applicationId/instanceId/traceId/treeId/queryTimestamp）连接对象；绝不按名称、IP 文本或展示顺序猜。
- 时间对齐：同对象、重叠窗口；不跨实例比较曲线。
- 条件调用：链路中的 source 按证据选择，不是全部执行。
- Registry 导航：每次先读 `run show` / `item show` / `can` 的当前 Transition；不信任旧 Run 内持久化 action fields，也不把 `can` 当推荐。
- 终态明确：证据足以回答问题时停止；无法证明的部分明确标为"需人工确认"。

在线请求账本见 `../history/validation/2026-08-04-golden-chain-canary-ledger.md`；当前状态见 `../../validation/current-status.md`。

## 证据边界记录（2026-08-04，后续 Runtime promotion 以 Current Truth 为准）

- **health-traces（命名与语义）**：`health/simpleTrace` 经 capture 与在线 canary 证实返回健康状态窗口而非代表性 Trace，因此实现为 `health-windows`；代表 Trace 入口继续由 `recent-requests` + `investigate` 承担。
- **error/smart/\***：后续已按单 recipe 晋升为 Advanced Source，但它们仍只是 Evidence-only 输出，不替代 Candidate → Trace → Call Tree 主路径。
- **trace-sql-info 的耗时/数据源字段**：平台响应只含 SQL 文本，不含耗时与数据源；归一化如实保留，不虚构字段。
- **trace-snapshot-info 的命名**：响应实为 Trace 请求上下文（真实 URL/实例/耗时/线程/参数），不是 JVM 快照；归一化按证据命名。
- **poolInfo / traceSqlInfo 之外的深潜接口**：观察次数少或语义重复，保持研究协议，不强行实现。
- **alarm-summary**：后续已按 `--chart trigger|count` 显式变体晋升；两个变体仍是独立有界请求语义，不做隐式组合。
