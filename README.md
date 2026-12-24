# Tingyun CLI v1.4.0

新增 13 个只读 Source 命令，覆盖数据库与连接池、部署主机与九类 Linux 进程图表、全局拓扑、平台问题、应用设置与日志概览。详见 [命令与证据边界](docs/reference/source-commands.md#v140)。本版使用脱敏录制离线回放，问题接口的两个样本均为业务失败。

听云 APM 调查 CLI 是面向 Agent 的只读事实获取层。它把每次真实访问保存为不可变 Run，保留 Raw Wire Evidence、Normalized Evidence、Coverage 与来源血缘；它不生成 RCA，也不替 Agent 选择下一步。

当前验证范围：Core Golden Path 已在限定目标、时间窗和 runtime version 上完成 Live 验证；Advanced Source 按单项协议证据晋升，不整体声称 Live-Proven。当前离线状态见 [`validation/current-status.md`](validation/current-status.md)。

[dsh 插件、远程网关与五分钟上线清单](integrations/README.md) · [离线交付与验收记录](validation/gateway-offline.md)

## 最短工作流

```bash
# 1. 获取可信证据
tingyun discover --query "billing"

# 2. 查看刚产生的 Run 和 Evidence Item
tingyun run recent
tingyun run show run-...
tingyun item show --from run-.../item-0001

# 3. 从严格 Typed Ref 继续
tingyun collect --from run-.../item-0001 --time-context last_60m
tingyun run show run-...
tingyun can --from run-.../item-0007
tingyun investigate --from run-.../item-0007 --action investigate_trace
```

旧的 `--source-run-id + --source-item-ref` 仍作为隐藏输入兼容；它们不能与 `--from` 混用，默认 help 只展示 `--from`。所有新输出只生成 `--from`。Typed Ref 只是现有双字段身份的 canonical 表达，不改变底层 lineage，也不允许裸 ID 或名称猜测。读取器接受旧版安全的非 `run-*` Run ID，但仍拒绝路径分隔符、绝对路径和目录穿越。

## 三类 Runtime Surface

### Acquire

`discover`、`collect`、`investigate`、`source` 访问服务端并创建不可变 Run。Core Collect 始终是 topology、response performance、request-overview candidates 三个逻辑请求；不会隐式加入 error/throughput，也不会 fan-out。

### Read / Navigate

`status`、`run recent`、`run show`、`item show`、`can`、`inspect candidates` 全部本地执行：0 HTTP、0 新 Run、0 `runs.jsonl` 写入。`run recent` 可按 run type、status 和时间过滤；`run show` 通过 Item Catalog 返回有界 Item header；`item show` 返回稳定 Node View；`can` 只是同一 Transition projection 的子视图。`requested_time_context` 表示查询窗口，`observed_time` 表示 Evidence 实体自身时间；两者不会互相代替。Navigation 固定输出 `AVAILABLE` 或带 reason 的 `NOT_AVAILABLE`，不使用 `null`。正常导航无需先手工打开 manifest、coverage 与多个 Evidence 文件；Raw 仍可用于深度审计。

### Optional deterministic local tools

Evidence Composition、System Model、verified URL render、严格 compare/validation 工具保留为可选本地能力。它们保证 schema、lineage、hash、metric/unit 或确定性转换，不负责调查优先级或根因判断。完整边界见 [`docs/runtime-surface.md`](docs/runtime-surface.md)；兼容 `depth` 入口的审计结果见 [`docs/optional/local-depth-audit.md`](docs/optional/local-depth-audit.md)。

## Evidence 核心合同

- HTTP 前先写 Raw request，返回后立即写 response/error，再做 Normalization。
- `EMPTY` 是成功查询后的无数据；`FAILED` 是已尝试但没有可信事实；两者不可互换。
- `PARTIAL` Run 保留成功 sibling Artifact，仍可继续消费。
- continuation 始终绑定 `source_run_id + source_item_ref`，canonical 输出是 `--from <run/item>`；Typed Ref 不允许绕过它。
- 当前 Runtime Registry 在读取时对不可变 Evidence 计算 Transition；旧 Run 不重写也能获得当前能力。
- Transition 执行前重新校验 wire identity；`can` 只表示可执行，不表示推荐。
- Advanced Source 每次只执行一个固定、有界、串行 READ recipe。
- Alarm target 只有在已验证的 `$$application_instance` 类型下才投影 instance identity；application、transaction 与 server 不会被解释成 instance。
- Call Tree Item 保留 exact node identity、父子关系与已验证的毫秒耗时事实；SQL、Snapshot、Exceptions、Stack 和 Logs 继续携带各自 Trace sample lineage。
- 禁止 generic endpoint executor、自动 fan-out、写接口、LLM 和 workflow engine。

## 安装与配置

```bash
python3 -m pip install -e .

export TINGYUN_BASE_URL="https://your-tingyun-host"
export TINGYUN_DATA_ROOT=".tingyun-runs"
export TINGYUN_AUTHORIZATION="Bearer <token>"
```

也可通过 `--config` 读取 JSON 中的 `base_url`、`data_root` 和 `min_request_interval_seconds`。凭据只从环境读取，不写入 Run、stdout、index 或导出包。本轮不提供登录、Token 获取、浏览器认证、Keychain、SSO 或 Credential Provider。

```bash
tingyun status
```

`status` 只显示 `CONFIGURED / NOT_CONFIGURED`，不会打印凭据，也不会请求服务端。

## Advanced Source

`source` 是显式高级读取面，一次一个固定 recipe、一个 immutable SOURCE Run。优先从 `item show` / `can` 发现当前对象的可执行 Transition；Registry 生成的完整 Transition 参考见 [`docs/reference/transitions.md`](docs/reference/transitions.md)，命令参数参考见 [`docs/reference/source-commands.md`](docs/reference/source-commands.md) 或运行：

```bash
tingyun source --help
```

Exact-node Trace Stack、SQL、exception 等能力必须从 Call Tree 产出的 `trace_tree_node` 继续；普通 Trace、名称、裸 node ID 与自动遍历均会在 HTTP 前阻塞。

## Run 布局

```text
.tingyun-runs/
├── runs/
├── .inflight/
├── runs.jsonl
└── exports/
```

新 Run 的 `run-meta.json` 只存在于 `.inflight/`，用于 PID/stale recovery；finalize 前删除。finalized Run 继续保留 `manifest.json`、`preflight.json`、`coverage.json`、`raw/` 和 `evidence/`。旧 finalized Run 若含 `run-meta.json` 仍可读取。控制面合并与 Raw JSONL 已明确延后，见 [`docs/optional/storage-v2-decision.md`](docs/optional/storage-v2-decision.md)。

## Truth hierarchy

1. Current Runtime Truth：代码、schema、[`docs/cli-contract.md`](docs/cli-contract.md)、[`docs/runtime-surface.md`](docs/runtime-surface.md)、[`docs/reference/transitions.md`](docs/reference/transitions.md)、`research/protocol/`。
2. Agent Usage Truth：[`AGENT.md`](AGENT.md) 与 [`docs/golden-chains/`](docs/golden-chains/)。
3. Historical Rationale：[`docs/history/requirements/`](docs/history/requirements/)。
4. Validation History：[`docs/history/validation/`](docs/history/validation/)。

协议能力、Workflow、Gap 与 Runtime promotion 的维护索引是 `research/generated/research-index.json`；它不是 Runtime 导航依赖，也不出现在默认 `status`。不要把历史 requirements 或 validation report 当成当前 Runtime 合同。
