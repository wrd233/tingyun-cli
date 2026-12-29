# 确定时间花在哪里

把问题表述成能区分的假设。总时延上升可能来自单次更慢、调用次数放大、流量构成变化或采样偏差。选能推翻其中一项的最小证据。听云上游通常按 2 秒间隔串行，已有 Run 的 analyze 不发 HTTP。

- 同一实体的两个窗口可用 compare_windows（before、incident 为 ref）。先对齐时区、窗口长度、聚合与单位，再看量与率。用 assess_trace（candidate、trace，可带 alarm）核对样本能支持什么。排名与一个样本都不能代表总体。
- 已有树可用 summarize_call_tree（run_id）看重复路径与独占时间，或 diff_call_trees（before、incident 为树 Run ID）区分次数与单次代价。并发子调用可能重叠，勿相加归因。要查栈、SQL 或异常，只用该树声明的节点 ref，保留 trace_sample_ref。
- 跨系统时先定调用方向和两端身份。拓扑、回溯和服务流给出候选边，边样本才可验证具体请求。外部依赖、数据库或 NoSQL 只在有对应组件证据时展开。时间相近不能拼接 Trace。

用 recipes 的 query 或 consumes_kind 找能力，按 can 中的父对象与 help 的 mode/chart 契约取证。给出能解释和仍解释不了的部分，标明窗口、ref、缺页与反例。
