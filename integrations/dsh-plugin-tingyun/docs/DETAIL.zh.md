# 听云 APM（DSH 插件）

自包含的 DSH 组合包插件，集成听云 APM 只读调查工具（`tingyun_read`）、右侧栏网页登录与脱敏协议录制、内置 Agent 调查规范提示词，以及支持 Windows / macOS / Linux 的本机认证网关。无需 clone 仓库或安装任何 Python/npm 第三方依赖。

## 运行要求

- **DSH**：`>=0.2.1-rc.2 <0.4.0`
- **Node.js**：`>=22.15`（DSH 0.3.x 需要 `^24.22.3 || >=26.13.1`）
- **Python**：官方 Python `3.9+`（100% 仅用标准库，无需 `pip install`；Windows 请勿使用 Microsoft Store 占位链接）

## 快速上手

1. 启动 `dsh web`，在右侧栏打开新标签页，选择 **「听云 APM」**。
2. 点击 **「设置」**，填写受信的听云地址源（仅 Origin，如 `https://apm.example.com`，不带路径和查询参数）、只读账号与密码并保存。
3. 点击 **「自动填账密」**（或手动输入）完成登录；任意业务接口请求成功后，顶部状态变为 **「● 已捕获 Token」**。
4. 点击 **「验证工具」** 确认 `tingyun_read` 已就绪，随后即可直接让 Agent 调查任意业务系统。

> 如遇外部 SSO 或前端禁止 iframe 嵌入，可设置 `TY_MODE=managed` 重启（需安装 Playwright 与 Chrome/Edge，将使用独立无持久化浏览器窗口替代 iframe）。

## 插件能力一览

- **只读工具 `tingyun_read`** 支持发现、采集、调查和本地导航。v2 的 `recipes` 可按名称和父类型筛选，`help` 可聚焦单个 mode 或 chart。支持紧凑视图时，`view:"full"` 可恢复原格式。
- **按需调查指引** 包含事务与跨系统、实例与资源、配置与告警三份 Skill。缺少 skills 服务时仍可使用工具。用 `help` 的 `target:"analyze"` 查看八项本地分析，复用已结束的 Run，无需重新采集。
- **右侧栏登录与录制（`dsh web`）**：独立随机 `*.localhost` 子域反代 + 严格 CSP 隔离，支持同源详情回退及脱敏接口 Diff 报告。
- **支持 Web 与纯终端模式**：`dsh web` 提供完整侧栏体验；非 Web 终端 profile 亦可加载 `tingyun_read`、授权流与调查规范。

## 安全与数据目录

- 账号与 Token 由 DSH 凭据服务保管，仅通过本机私有回环 TCP 端点（`~/.ty-gateway/provider*.json` + 256 位随机密钥）供应给本机网关；POSIX 校验 `0700/0600`，Windows 校验仅当前用户与受信系统主体可访问的私有 ACL。
- 命令网关使用独立 256 位密钥（`~/.ty-gateway/gateway.key`），不接收远程改密。
- 发布包独立安装模式下，不可变调查证据默认写入 `~/.ty-gateway/runs`，录制结果默认写入 `~/.ty-gateway/captures`（不写入 `node_modules`）；可通过 `TINGYUN_DATA_ROOT` 覆盖。

## 升级方式

先退出正在运行的 `dsh web`（及独立网关），然后在 DSH「插件」页点击 **更新**（或执行 `dsh plugin --profile web remove dsh-plugin-tingyun` 后重新安装新版）。已保存的登录凭据、`gateway.key` 及历史调查数据均会完整保留。
