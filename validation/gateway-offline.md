# 听云网关和 dsh 离线验收

2026-12-24 在 codex/core-consolidation-zero-friction 分支从 1149a85 开始验证。启动用 `integrations/start-local`，安装后可在任意受信任目录运行 `dsh web`。详见[一键启动与跨机验证](../integrations/README.md)。

## 实装和复现

macOS arm64，官方 Node v24.24.0、dsh 0.3.0-rc.4、Python 3.9.6、Chrome。Node 使用用户目录版本，绕过缺少 libsimdjson.29 的 Homebrew Node 25。实装包的 profile 清理钩子、plugin 命令、Web 认证和工具注册以本机源码为准。恢复运行时并指定 Playwright 后，原版 379 项及三种模式均通过。保留 0.2.1-rc.2 的 requestRejection 分支，本次未回装旧版。

```bash
PYTHONPATH=src python3 -m pytest -q
integrations/check-offline
```

自动查找项目、~/.ty-browser 和本机 Codex 运行时内的 Playwright，或指定 TY_PLAYWRIGHT 绝对路径。验收使用临时 DSH_HOME、TY_HOME、随机端口和随机测试凭据。全程使用回环 Fake 听云。

另在本机 web profile 安装，核对原有两个依赖、bundle 和补丁保留。从仓库外分别启动 dsh web 和联合入口，确认网关上线、匿名控制被拒、未重复安装、退出后无监听或残留 socket。

## 验收口径

| 检查 | 本轮结果 |
|---|---|
| Python 基线与重构 | 380 项通过，含原有合同和新增网关、认证、重定向、脱敏与未配置回退、网关忙时健康挑战测试 |
| 仓库门禁 | 协议一致性、Transition reference、Research drift 与 health、7 个 JSON Schema 解析、compileall、29 个 Markdown 相对文件链接、git diff --check 均通过 |
| offline.mjs | 模拟宿主服务，实装 defineTool、授权流程、Chrome、HTTP 网关、Fake 登录和过期，401 后回调换令牌并仅重试一次，检查取消、导出和泄密，关闭插件后外部网关仍可用 |
| --managed | 在无头 Chrome 页运行同一托管适配器，实测登录、流量观察、采集、刷新和 Diff。未验有头窗口手工体验 |
| --profile | 连续安装两次，从临时业务目录直接启动真实 dsh web，无 TY_REPO、预启网关或预生成密钥。验证权限、控制拒绝、Origin 错误、iframe 登录、Cookie、Token、tingyun_read status、录制计数和摘要。SIGTERM 后确认端口及 socket 释放。未发起 LLM 会话 |
| start-local | 修改临时源码触发刷新，拒绝 0.0.0.0，用本地 cloudflared 替身断言命令网关目标、域名提取及 SIGINT 联动退出 |
| 业务链路 | status、discover、run show、item show、can、collect、run recent、source alarm-events，另调用独立 verify.py。单独启动 --standalone 的 status 和 run recent 均返回 200 SUCCESS。Fake 复用 recent_response_ranking 和 alarm_detail fixtures |
| Capture | 5 对业务记录，排除静态与心跳，校验路由、新接口去重、请求与响应漂移、疑似 WRITE、数组索引血缘，以及随机凭据和敏感头未出现在记录中 |

这些结论只覆盖本机回环。未探测真实听云，未开启外网隧道，未验证跨物理机、真实登录协议、真实静默续期或历史应用实例 500 是否已解除。Diff 根据观察到的 schema 和同值推断，不能证明因果或写入安全。密钥文件与 dsh 凭据存储均依赖本机账户安全。
