# 2026-08-04 黄金链路在线验收账本

本账本记录本轮（目标：深化黄金链路）新增的全部在线请求。全部为只读、串行、经 CLI 既有 pacing/raw-first/immutable Run 机制发出；**未调用任何写接口、未启动 Profile/CPU/内存/Heap/Thread Dump、未批量扫描**。

## 预算

- 计划预算：≤24 个新请求（目标默认）；本账本实际：**12 个**。
- 复用的已有身份：浙港通 collect（run-20260804T105748-592656000）、application-instances（run-20260804T124846-214970000）、集团法务 investigate（run-20260804T105244-525584000）；未重复 discover/collect。

## 请求明细

| # | 能力 | Run ID | 对象身份 | 窗口 | 结果 | 交叉验证 |
|---|---|---|---|---|---|---|
| 1 | source application-info | run-20260804T135107-278632000 | app 1615（浙港通 wmanage） | 无时间参数 | SUCCESS：Java / Undertow(2.3.12.Final) | 与 capture application_info 响应形状一致；技术栈与 EDI(Tomcat) 不同是真实差异 |
| 2 | source agent-version | run-20260804T135119-936937000 | instance 2751 | 无时间参数 | SUCCESS：Java Agent 3.7.2 / OneAgent 2.6.6.0 / stackSnapshotEnabled=false / linux | 与 capture 中 EDI 实例版本完全一致 |
| 3 | source instance-cpu-chart | run-20260804T135134-364378000 | instance 2751 | last_60m | SUCCESS：CPU 60 点，avg 0.0% | 与 capture 请求形状一致（name=Tyapm3ad6e1fc） |
| 4 | source health-windows | run-20260804T135203-979549000 | app 1615 | last_60m | SUCCESS：1 个窗口，event_level 0 | 与 capture simpleTrace 形状一致；语义为健康窗口而非 Trace |
| 5 | investigate inspect_call_tree | run-20260804T135215-382494000 | trace 1600849014（集团法务） | last_60m | SUCCESS：420 个 trace_tree_node | 既有 Core 路径 |
| 6 | source trace-snapshot-info | run-20260804T135550-788041000 | 同 trace item | last_60m | SUCCESS：1 span，URL http://10.190.22.23/grcv5/api/flow-mobile/v1/task-form-process/todo-pages/2590223，GET 200 355ms，errorNames=[Slf4j Error Message] | 与 trace 日志中 SSO 拦截路径吻合；URL 为真实访问证据 |
| 7 | source trace-sql-info | run-20260804T135605-300753000 | trace-node-0023（tree e41b5e6a1828b2b7_35） | last_60m | SUCCESS：SQL 文本（HD_TODOLIST_USER select，? 占位） | 与调用树中 SQL 文本一致 |
| 8 | source jvm-chart --chart gc | run-20260804T135626-733754000 | instance 2751 | last_60m | SUCCESS：1 次 Minor GC（6ms），SafePoint 正常，无 Full GC 序列 | 与先前手工 GC 图一致 |
| 9 | source jvm-chart --chart threads | run-20260804T135642-834739000 | instance 2751 | last_60m | SUCCESS：60 点，160–165 | 与 24h 线程曲线一致 |
| 10 | source alarm-events --event-type 2,3,5,6 | run-20260804T135654-756773000 | 平台告警 | last_60m | SUCCESS：4 条解除事件（2642/2644/2751/2753，均 app 1615） | 与 21 条轮转规律延续一致 |
| 11 | source alarm-detail | run-20260804T135710-968995000 | alarm-event 88772679056001（instance 2751） | last_60m | SUCCESS：metric=jvm_mem_utilization，codeIndex=A，暴露 source_alarm_metric_series | 与 capture traceList/detail 形状一致 |
| 12 | source alarm-metric-series | run-20260804T135724-004453000 | alarm-detail-0001 | last_60m | SUCCESS：44 点，min 12.27% / max 70.19%，阈值线 60 | 与先前分钟级锯齿曲线一致 |

## 状态语义说明

- 全部 12 个请求均为 SUCCESS（有数据且契约正确）；本轮未出现需要修复的 FAILED。
- 请求 #4 证实 `health/simpleTrace` 语义为健康状态窗口，因此按证据实现为 `health-windows`，**放弃** "health-traces" 命名与"代表 Trace 入口"的假设。
- 请求 #6 提供的真实 URL 是 Trace 级一等证据；此前该 URL 属于"未验证"状态。
- 请求 #8 再次确认：包含堆暴跌的同一小时 GC 图只有 1 次 Minor GC、无 Full GC 记录——事实保留，解释留给上层。

## 安全审计

- 只读：12/12 为 READ 端点，safety allowlist 校验通过。
- 无写操作、无 Profile/CPU/内存分析启动、无 Heap/Thread Dump。
- 无并发：CLI live lock 串行；每请求之间保留 pacing。
- 凭据：token 仅存在于进程环境变量，未写入任何 Run、fixture、文档或本账本。

