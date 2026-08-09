# 2026-08-05 新 source 批量在线验收账本

范围：A+B+C 组新增 13 个 source 能力（写操作全部排除）。
凭据：使用 2026-08-05 更换后的新 token；全部为只读、串行、经 CLI pacing/raw-first/immutable Run。

## 请求明细

| # | 能力 | Run ID | 对象 | 结果 | 备注 |
|---|---|---|---|---|---|
| 1 | alarm-rules | run-20260805T010118-311251000 | 全局 | SUCCESS | 首次尝试服务端 RemoteDisconnected（transient），CLI 自动重试后成功；80 条规则 |
| 2 | alarm-config-catalog | run-20260805T010001-756856000 | 全局 | SUCCESS | 目标目录 targetGroup |
| 3 | apm-profiles | run-20260805T010002-207082000 | 全局 | SUCCESS | profile 配置对象 |
| 4 | alarm-summary trigger | run-20260805T010002-460109000 | 全局 | SUCCESS | 触发趋势 series |
| 5 | alarm-summary count | run-20260805T010002-737795000 | 全局 | SUCCESS | 状态计数 1/2/3 |
| 6 | request-info | run-20260805T010136-833496000 | 集团法务 action 13166 | SUCCESS | 事务上下文 |
| 7 | action-charts | run-20260805T010137-375882000 | 集团法务 item-0001 | SUCCESS | response_time_breakdown |
| 8 | apdex-series | run-20260805T010137-890927000 | 集团法务 1061 | SUCCESS | Apdex 序列 |
| 9 | error-smart-actions | run-20260805T010138-363663000 | 集团法务 1061 | SUCCESS | 错误事务聚合 |
| 10 | error-smart-exceptions | run-20260805T010138-820565000 | 集团法务 1061 | SUCCESS | 错误/异常聚合 |
| 11 | instance-agent-check | run-20260805T010139-260838000 | 集团法务 1626 | SUCCESS | agent_present=true |
| 12 | health-level-statistics | run-20260805T010139-737066000 | 集团法务 1061 | SUCCESS | 健康等级计数 |
| 13 | trace-logs | run-20260805T010150-402311000 | 法务 trace 1600849014 | EMPTY | 该 trace 无关联日志（合法 EMPTY） |
| 14 | external-traces | run-20260805T010151-063403000 | EDI external 10.120.2.108:9988 | SUCCESS | 20 条（page1），与抓包一致 |

## 安全审计

- 14 次请求全部为 READ；未调用任何写接口（update/policys、errorExport、saveTopo 等均未调用）。
- 新 token 只存在于进程环境变量，未写入 Run/文档/Git。
- 全部为不可变 Run + raw-first 证据链。

