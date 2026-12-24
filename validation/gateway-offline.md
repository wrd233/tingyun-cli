# 听云 CLI、远程网关和 dsh 离线交付

2026-12-24，以 wrd233/tingyun-cli 的 codex/core-consolidation-zero-friction、f233b6c 为基线。操作步骤见[五分钟验收清单](../integrations/README.md)。

## 变更

- 保留 commands 与 source_normalization 导入入口。核心采集、固定请求构造、预检、结果封装、Source 执行、导出各自独立。归一化按告警、实例、Trace、错误、指标和共享函数分开。Source 暴露范围复用 Transition 注册表。legacy_depth 汇集八个兼容入口，legacy_actions 只适配已持久化字段。
- Config 可提供 token_provider 和 auth_recovery。无回调时沿用 TINGYUN_AUTHORIZATION。过期重试共享原有单执行器一次预算。禁止跨重定向转发凭据。Raw 先脱敏再持久化，独立保留原始尝试与重试。
- 网关与工具共用 CLI 参数解析、执行和本机投影。除最小健康检查 /healthz 外，所有网关接口都需要 Bearer。网关使用 Python 标准库，独立高强度密钥与私有凭据通道分开。只在手动指定目标时采集。
- dsh 使用原生 ESM、Cordis bundle、Host 服务与 Web Client 插槽。侧栏提供反代和托管 Chromium 两种承载方式。Capture 以固定源业务 API 为界，落盘前去除凭据，停录后用现有离线协议总账和 safety.py 计算差异。报告不自动晋升接口。

## 实装和复现

Node v22.23.2，dsh 0.2.1-rc.2。npm 默认和系统 CA 模式均报 UNABLE_TO_GET_ISSUER_CERT_LOCALLY，未降低证书验证要求，未改全局安装。无法确认最新发布版本。可信 CA 配好后，在可联网环境执行下列命令（注意：dsh 0.3.0+ 要求 Node `^24.22.3 || >=26.13.1`）。插件已兼容 dsh `0.2.1-rc.2` 与 `0.3.x`（`engines.dsh: ">=0.2.1-rc.2 <0.4.0"`，并在 `/__tingyun` 同时兼容旧版 `requestRejection` 与新版 `webServer` 默认 `auth: 'required'` 的 `peer` 准入）；升级后仍需重新跑 `integrations/check-offline` 实测确认。

```bash
npm view @deepseek-ai/dsh version
npm install -g @deepseek-ai/dsh@latest
node -v
dsh --version
```

实装 npm 包未带顶层 docs/、extension-cookbook 或 adding-a-tool 源文档。直接核对了安装目录的 launcher README、dsh-credentials、credentials-local、authorization、tools、host-webserver、client-connection、client-ui-sidebar-right 相关包的文档或声明，参考内置 sidebar-browser、tool-todo 的实际注册与 Web bundle 清单。用独立 DSH_HOME 执行离线打包、安装、Web 启动与浏览器操作。没有改个人 profile。

```bash
cd /path/to/tingyun-cli
export TY_PLAYWRIGHT="/path/to/node_modules/playwright"
integrations/check-offline
```

浏览器验收复用现有 Playwright 和 Chrome。其他机器可在可信 npm 环境执行 `npm install --prefix "$HOME/.ty-browser" playwright`，将 TY_PLAYWRIGHT 指向该目录下的 node_modules/playwright。另需已安装的 Google Chrome。测试自动建立并清理临时目录，随机凭据仅用于本机 Fake 服务。

## 验收口径

| 检查 | 本轮结果 |
|---|---|
| Python 基线与重构 | 355 → 379 项通过，含原有合同和新增网关、认证、重定向、脱敏与未配置回退测试 |
| 仓库门禁 | 协议一致性、Transition reference、Research drift 与 health、7 个 JSON Schema 解析、compileall、29 个 Markdown 相对文件链接、git diff --check 均通过 |
| offline.mjs | 模拟宿主服务，实装 defineTool、授权流程、Chrome、HTTP 网关、Fake 登录和过期，401 后回调换令牌并仅重试一次，检查取消、导出和泄密 |
| --managed | 在无头 Chrome 页运行同一托管适配器，实测登录、流量观察、采集、刷新和 Diff。未验有头窗口手工体验 |
| --profile | 临时真实 dsh Web profile 和 Chrome iframe，验证未认证控制请求被拒、设置、辅助填充、登录、Cookie、Token 供应、网关及录制。未发起 LLM 会话 |
| 业务链路 | status、discover、run show、item show、can、collect、run recent、source alarm-events，另调用独立 verify.py。单独启动 --standalone 的 status 和 run recent 均返回 200 SUCCESS。Fake 复用 recent_response_ranking 和 alarm_detail fixtures |
| Capture | 5 对业务记录，排除静态与心跳，校验路由、新接口去重、请求与响应漂移、疑似 WRITE、数组索引血缘，以及随机凭据和敏感头未出现在记录中 |

这些结论只覆盖本机回环。未探测真实听云，未开启外网隧道，未验证跨物理机、真实登录协议、真实静默续期或历史应用实例 500 是否已解除。Diff 根据观察到的 schema 和同值推断，不能证明因果或写入安全。密钥文件与 dsh 凭据存储均依赖本机账户安全。

## 合拢建议

当前仓库仅登记一个 worktree。本地 main 和缓存的 origin/main 均为 0ea8688，与 f233b6c 按左右计数为 0 / 5。建议先审核本轮未提交变更，单独提交、发 PR，合入前 fetch 重核祖先关系，仍为直系时可快进。local-before-sync-20260708 的 95a8225 有 1 个独有提交，当前开发线另有 27 个提交，先检查独有差异并归档再决定保留或摘取。另一个 tingyuncli-from-uu/ty-apm-cli 是独立且有改动的旧副本。保留其现状及目标仓库既有未跟踪材料。本轮没有切分支、改写 main、提交或推送。
