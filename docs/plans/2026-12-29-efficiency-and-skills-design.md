# 听云 CLI 与 DSH 的按需导航

基线为 `54bcb30d7560039a91f0ea1ac3a26508c29f1175`，对应 CLI 1.5.0、插件 1.4.0。两版都保留 83 个 recipe、212 种 recipe × mode/chart 操作和 8 项本地分析。运行要求及请求示例见[网关契约](../../integrations/README.md#gateway-v2-与-dsh-按需导航)。

## 设计选择

- 35 条可执行边重复了同一个 from、输入类型、状态、surface 和预算。仅在网关 v2 协商后折叠相邻 source，保留原序、别名、差异参数、模式和阻断原因。测试不查注册表就能解回原契约。DSH 默认紧凑，full 可取原格式。v1、CLI、证据文件和执行预检不变。
- 一个工具、一个静态索引。按名称、选择器、父类型找能力，精确 help 再展开参数。穷举配置路由的父类型与模式，旧分页筛选展示 230 对，其中 104 对父类型不适用。新索引 126 对，误列和遗漏均为 0。这个数字只度量菜单，不能推算模型误调率。具体身份仍由 can 和调用预检判断。
- Run 预览用数量代替重复 ID，单条可把事实和当前契约一起读。大配置的 attributes 和 groups 有重复，且旧预览已限键。紧凑版给出展开提示，分析器继续读取声明的完整证据。分析提示只看输入类型，无自动取数、打分或结论。预览预算不够时先省提示，原有脱敏、只读白名单、3 条与 2 KiB 上限不变。
- 三份 Skill 分别回答“时间花在哪条调用路径”“资源压力覆盖谁”“为什么缺少信号或投递证明”。数据库、拓扑与 Trace 共用调用血缘，JVM、进程与主机共用对照方法，配置和告警共用证据审计。可独立组合，不按故障名指定流程、架构、阈值或下一跳。
- 路由元数据在 skills.js，Markdown 仅存正文。标准 provider 以 bundled、rank 600 注册，list 不开文件，get 只读包内固定名称。实测 DSH 0.3.0-rc.4 的目录渲染只取名称和描述，故描述本身包含触发语义。真实文件系统 provider 验证项目、用户、内置依次胜出。仅支持 register 的宿主在注册时读正文，优先级由宿主决定。无服务时只保留工具。无新增运行依赖。

## 复测数据

在 macOS arm64、Python 3.9.6、Node 24.24.0 下用临时 Run、合成数据与仓内脱敏夹具复测两轮。表内 B 为公开结果的紧凑 UTF-8 JSON 字节，token 按 [RFC](../superpowers/specs/2026-12-28-plugin-efficiency-and-cobrowsing-rfc.md) 的 4 B/token 粗估，中文与特定模型的分词会有偏差。网关默认 JSON 含空格与转义，候选 can 在线路上的响应体为 12,080 → 2,339 B。样本 ref 长度会影响节省量。

| 调用 | 旧 B | 新 B | 估算 token 旧 → 新 | 减少 |
|---|---:|---:|---:|---:|
| can 候选，35 条可用 | 11,286 | 2,191 | 2,822 → 548 | 80.6% |
| can 业务系统候选，21 条可用 | 8,075 | 2,076 | 2,019 → 519 | 74.3% |
| can 实例 | 3,396 | 805 | 849 → 201 | 76.3% |
| can Trace | 1,032 | 719 | 258 → 180 | 30.3% |
| can 调用树节点 | 1,081 | 487 | 270 → 122 | 54.9% |
| can 拓扑边 | 807 | 423 | 202 → 106 | 47.6% |
| can 数据库组件 | 1,727 | 480 | 432 → 120 | 72.2% |
| can 告警详情，30 个子项 | 6,352 | 1,420 | 1,588 → 355 | 77.6% |
| recipes 全部名称，7 次 → 1 次，新版另列全部变体 | 21,142 | 3,702 | 5,286 → 926 | 82.5% |
| item show 候选含契约 | 11,817 | 2,653 | 2,954 → 663 | 77.5% |
| item show 95 键应用配置 | 3,324 | 1,014 | 831 → 254 | 69.5% |

候选 run show 为 2,114 → 1,008 B，普通 item show 为 1,677 → 1,644 B。collection-settings 全量 help 仍为 1,734 B，聚焦 application 为 696 B。host-chart 为 861 → 548 B。600 点主机时序本就受限，item show 为 1,116 → 1,132 B。400 节点树、20 实例、配置的 top 预览分别额外增加 82、62、90 B 提示，配置 single 仍诚实返回 BUDGET。树摘要、实例比较、配置审计和配置差异输出保持 1,966、4,417、1,616 和 397 B。

**待机与加载。** 静态提示 2,072 → 843 B，工具描述 459 → 210 B，参数 schema 2,946 → 3,077 B，空闲动态行 78 B（上限 256 B）。保守计入 name、description、whenToUse 的三份 JSON 元数据共 459 B，合计 5,555 → 4,667 B（约 −16%）。正文与 DSH 实际渲染体积分别为 trace 1,315 / 1,563 B，resources 1,154 / 1,406 B，governance 1,278 / 1,531 B。离线 npm 包为 344,603 → 350,719 B。

| 任务 | 含参数和工具结果 B | 约 token | tingyun_read 次数 | 模拟听云请求 |
|---|---:|---:|---:|---:|
| RFC 慢事务到栈，固定步骤 | 30,027 → 12,563 | 7,507 → 3,141 | 11 → 11 | 7 → 7 |
| RFC 告警到指标，固定步骤 | 12,769 → 7,606 | 3,192 → 1,902 | 8 → 8 | 3 → 3 |
| 已有全栈证据，探索估算 | 27,923 → 13,932 | 6,981 → 3,483 | 10 → 8 | 0 → 0 |
| 已有配置证据，探索估算 | 24,480 → 7,870 | 6,120 → 1,968 | 10 → 7 | 0 → 0 |

前两行复用现有 RFC 夹具，只对本地读取重做投影。后两行按相同已结束 Run、最终选择和分析结果计算。全栈保留两个 can、树和实例目录与分析，旧版查三份图表 help 和分析语法，新版查 chart 索引和目标图。配置保留一个 can、两份配置目录、审计与差异，旧版查四份配置 help 和分析语法，新版查 settings 索引和目标模式。已知参数的熟练调用不会省去同样多的回合。

若额外计入一次待机成本、首次加载的 Skill 参数和渲染体，全栈加载 trace 与 resources 后约 8,370 → 5,405 token，总工具调用 10 → 10。配置加载 governance 后约 7,509 → 3,524 token，调用 10 → 8。上述数字不含通用宿主包装、对话与推理，未连接真实租户或做模型 A/B。

## 复现

在仓库根目录执行。基线副本只需复制两个测量入口。测试依赖 pytest、已安装的 DSH 和 Playwright，运行包无需这些测试依赖。

```bash
base=$(mktemp -d)
git archive 54bcb30 | tar -x -C "$base"
cp tests/measure_efficiency.py "$base/tests/"
cp integrations/measure-context.mjs "$base/integrations/"
(cd "$base" && PYTHONPATH=src python3 tests/measure_efficiency.py && node integrations/measure-context.mjs)
PYTHONPATH=src python3 tests/measure_efficiency.py
node integrations/measure-context.mjs
TY_PROVIDER_TRANSPORT=tcp node integrations/check-offline.mjs
```
