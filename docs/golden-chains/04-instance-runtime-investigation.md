# 黄金链路 4：独立 JVM / 实例运行状态调查

## 用户问题

"某实例 CPU 为什么高 / 堆是否增长 / GC 是否频繁 / 是否有重启迹象 / 多实例行为是否一致？"

## 最小起始身份

- 业务系统 → 应用：复用已有 collect 或 discover 产物；`source application-instances` 得到 instance items。

## 默认第一步

1. 选择 1 个（或明确对比时少数几个）instance item。
2. `can --from <source-run/instance>`，确认 exact instance identity 下的 JVM/CPU/Agent Transitions。
3. `source jvm-chart --from <source-run/instance> --chart heap`（Used/Committed/Max + min/max/avg）。
4. `source instance-cpu-chart --from <source-run/instance>`。
5. `source jvm-chart --from <source-run/instance> --chart gc|threads`。
6. `source agent-version --from <source-run/instance>`。

## 多实例对比规则

- 同一窗口、同一 chart 类型、逐个实例拉取（不并发）。
- 本地对齐时间（depth 或人工读 evidence），区分：
  - 所有实例同步变化；
  - 只有一个实例异常；
  - 多实例按固定偏移轮转（如浙港通 4 节点 ~25 分钟轮转）；
  - 数据断档（仅提示重启可能性，非证明）。

## 调查完成的最小证据集合

- 每个目标实例的 Heap/CPU/GC/Threads 摘要
- Agent 版本一致性
- 实例间模式判断（同步/轮转/单点）
- 无法证明的部分（重启、代码原因）单独列出

## BLOCKED / EMPTY

- 非 instance item → BLOCKED。
- 某 chart EMPTY（如 GC 无数据）→ 保留原始空语义，不推断。
