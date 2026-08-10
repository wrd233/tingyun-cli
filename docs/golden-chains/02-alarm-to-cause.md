# 黄金链路 2：告警到原因调查

## 用户问题

"这个告警（堆内存/响应时间/错误率）为什么触发？恢复了吗？背后是哪个应用/实例/事务？"

## 最小起始身份

- 告警 trace 事件列表：`source alarm-events --event-type 1,4,7`（触发）或 `--event-type 2,3,5,6`（解除/恢复）。

## 默认第一步

1. `alarm-events`（小窗口，如 last_60m 或用户给出的告警窗口）→ 找到目标告警的 `alarm_event` item。
2. `can --from <alarm-run/alarm-event>` → 确认 `source_alarm_detail` Transition。
3. `source alarm-detail --from <alarm-run/alarm-event>` → 得到 metric、policy、parentGroup（业务系统/应用）与 alarmEventItems。
4. `can --from <detail-run/alarm-detail>` 后执行 `source alarm-metric-series --from ...` → 指标曲线（阈值线 + 实际值）。

## 依据告警类型选择分支

### JVM / 堆内存 / GC 分支

1. 从 alarm-detail 提取 instanceId（target.$$application_instance）。
2. `source application-instances` 锁定**完全相同的 instanceId**（禁止按名称/IP 猜）。
3. `source jvm-chart --chart heap` → Used/Committed/Max 与 min/max/avg。
4. `source jvm-chart --chart gc` → Collector Count/Time（注意平台可能无 Full GC 序列）。
5. `source jvm-chart --chart threads` → 线程稳定性。
6. `source instance-cpu-chart` → CPU。
7. `source agent-version` → Java/OneAgent 版本、stackSnapshotEnabled。
8. 跨实例轮转/单点判断：对目标实例 + 对照实例拉同一窗口 heap，本地对比（`depth` 比较或人工读证据）。

**硬规则**：告警指标、JVM 图、CPU 图、Agent 信息必须绑定同一个 instanceId 且窗口重叠；跨实例对比必须显式声明两侧 instanceId。

### 事务/响应/错误分支

1. alarm-detail 中 target.key == $$transaction → 保留 actionId 关系（仅此 target 类型被证明）。
2. `investigate_trace` 需要 Candidate 身份（alarm 不直接跳 Trace）→ 若 BLOCKED TRACE_CANDIDATE_REQUIRED，先从 collect/recent-requests 找候选。
3. 进入黄金链路 3。

## 调查完成的最小证据集合

- 触发/恢复事件对（时间、值、阈值）
- 指标曲线
- 同一 instanceId 的 Heap/GC/Threads/CPU/Agent
- 跨实例模式（同步/轮转/单点）
- 事实 vs 候选解释分离

## 哪些结论不能仅靠听云证明

- "是某段代码导致"：需要应用日志、定时任务、GC 日志。
- "探针不支持某指标"：CLI 只提供 agentVersion 事实，解释留给上层。

## BLOCKED / EMPTY / PARTIAL

- instanceId 缺失 → BLOCKED，回 application-instances。
- GC 图无 Full GC 序列 → 记录为"该窗口无 Full GC 记录"，不推断"必然无 Full GC"。
- EMPTY 曲线 → 窗口内无数据，不扩大窗口强行找。
