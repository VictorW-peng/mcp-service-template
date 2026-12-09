# Nacos 接入首版规格

Status: ready-for-agent

对应设计见 [design.md](design.md)。本文只描述需求与验收，不描述实现细节。

## Problem Statement

平台要求业务工具服务在启动时把「服务名、固定版本、工具清单、运行端点」登记到 Nacos 3.3.1，供 Agent 按精确版本发现并调用。当前 python-mcp-template 已经具备单进程 MCP 服务的完整骨架，但没有 Nacos 注册能力；业务同事拿到后仍要自己理解 Nacos 鉴权、版本冲突、端点存活和工具 Schema。

## Solution

在当前工程内新增 core/nacos/ 注册能力：服务启动时通过官方 nacos-sdk-python 的 NacosAIService 发布固定版本定义并注册运行端点，复用现有 AppResources 生命周期与 /health/readiness。Excel/PDF 模块保留，作为「多模块、多工具如何组织」的参考；业务同事复制当前工程后，新增或替换 modules/ 下的业务模块即可。

注册失败时按策略降级，并通过 /health/readiness 暴露真实状态。

## 目标

- 当前工程直接作为 MCP 开发底座，不派生第二个工程。
- 业务同事只新增/修改自己的 modules/<domain>/mcp.py，加一份环境配置，不碰 core/、scripts/、windows/。
- 同一版本重复启动幂等；工具契约变化必须显式升版本，否则启动给出可定位的失败。
- 完全离线可安装：wheel 仓库 + 锁定清单 + Windows 安装脚本。
- 注册结果可验证：模板自带「按版本发现 → 连接 → tools/list → tools/call」的检查命令。
- 入口仍要求 Bearer Token，注册成功不等于调用方自动获得权限。

## 非目标

- 不删除 Excel/PDF 模块；它们保留为参考，业务工程可按需自行裁剪。
- 不做 Agent 应用侧的装配、工具授权和评测。
- 不做 Nacos 草稿/审核 Pipeline、OIDC、多服务单进程。
- 不做 Linux 生产部署的完整验收（保留脚本与 Dockerfile 作为次要路径）。

## User Stories

1. 作为业务同事，我希望复制当前工程后新增一个 modules/<domain>/mcp.py，就能把我的函数暴露成 MCP 工具。
2. 作为业务同事，我希望服务名和版本只在一处配置，不需要同时改 pyproject.toml 和别的地方。
3. 作为业务同事，我希望启动服务就完成注册，不需要手写 Nacos API 调用。
4. 作为业务同事，我希望注册失败时看到明确的失败类别（凭据、网络、版本冲突、Schema 非法），而不是一句「启动失败」。
5. 作为业务同事，我希望同一版本重启不会因为重复注册而失败。
6. 作为业务同事，我希望改了工具参数却没升版本时，服务明确告诉我「契约冲突，请升版本」。
7. 作为平台维护者，我希望工具清单直接来自 MCP 服务本身，而不是让人再维护一份 YAML。
8. 作为平台维护者，我希望注册逻辑独立于业务模块，能单独测试，且不绑定 Excel/PDF。
9. 作为运维，我希望注册失败时进程仍能起来排查，同时 readiness 返回 503，不被误判为可用。
10. 作为运维，我希望能用 NACOS__REQUIRED=true 让注册失败直接非零退出。
11. 作为验收人员，我希望在另一台机器上按精确版本发现服务并实际调用成功。
12. 作为安全负责人，我希望 Nacos 密码和入口 Token 都不出现在日志、产物和仓库中。

## Decisions

| 编号 | 决定 | 理由 |
| --- | --- | --- |
| D1 | 当前工程直接作为 MCP 开发底座，不派生新工程 | 单入口、装配、鉴权、生命周期、脚本和测试已经齐备；派生只会增加复制与同步成本 |
| D2 | 用官方 nacos-sdk-python 的 NacosAIService，不用 nacos-mcp-wrapper-python | Wrapper 精确锁定 pydantic 2.11.3 等旧版本，与当前工程的 pydantic 2.13.4 冲突；官方 SDK 直接提供发布与端点注册接口 |
| D3 | 服务名和版本沿用 APP__SERVICE_NAME、APP__SERVICE_VERSION | 不引入第二个版本源，避免两处不一致 |
| D4 | 传输固定为 streamable-http，路径 /mcp | 远程端点标准；stdio 只适合本地调试 |
| D5 | 注册地址必须显式配置 NACOS__PUBLIC_HOST，禁止回环地址 | 内网多网卡时自动探测不可靠 |
| D6 | 注册失败默认降级：进程继续、readiness 503；NACOS__REQUIRED=true 时启动失败 | 兼顾可排障与平台严格性 |
| D7 | 入口继续要求 SECURITY__BEARER_TOKEN | 注册只登记地址，不传递凭据 |
| D8 | 离线交付：wheels/ + requirements.lock.txt + 安装脚本 | 内网无外网，且禁用不可复现的复制 venv |
| D9 | 工具清单来自 MCP 服务自身的 list_tools() | 一份事实来源，避免手写清单漂移 |
| D10 | 注册逻辑挂在 AppResources 生命周期上 | 复用现有启动/关闭/健康模型，失败隔离 |

## 配置契约

| 变量 | 必填 | 默认 | 说明 |
| --- | --- | --- | --- |
| APP__SERVICE_NAME | 是 | python-mcp-template | Nacos 中的服务名 |
| APP__SERVICE_VERSION | 是 | 0.1.0 | 定义版本；契约变化必须提升 |
| NACOS__ENABLED | 否 | false | test/production 配置为 true；关闭后完全不连 Nacos |
| NACOS__SERVER_ADDR | 是 | — | 例如 10.0.0.10:8848 |
| NACOS__NAMESPACE | 否 | public | 团队/环境命名空间 |
| NACOS__USERNAME | 是 | — | 注册账号 |
| NACOS__PASSWORD | 是 | — | 注册密码，只在环境注入 |
| NACOS__PUBLIC_HOST | 是 | — | 登记给调用方的地址，不能是回环地址 |
| NACOS__PUBLIC_PORT | 否 | 18082 | 登记给调用方的端口 |
| NACOS__REQUIRED | 否 | false | 为 true 时注册失败即退出 |
| SECURITY__BEARER_TOKEN | test/production | — | 入口鉴权 Token |

## 验收标准

| 场景 | 通过条件 |
| --- | --- |
| 离线安装 | 断网 Windows 10/11 x64，按 windows/install.ps1 安装成功，verify.ps1 全绿。 |
| 本地模式 | NACOS__ENABLED=false 启动后，/health 正常，MCP initialize/list/call 可用，既有工具调用正常。 |
| 注册 | 测试 Nacos 控制台能看到服务名、版本、工具清单和在线端点。 |
| 跨机发现 | 另一台机器按精确版本发现，连接端点并调用一个已知工具得到预期结果。 |
| 幂等重启 | 同版本重启不报错，端点保持在线。 |
| 契约冲突 | 改参数但不升版本，启动报 [nacos-conflict]，readiness 503。 |
| 严格模式 | NACOS__REQUIRED=true 且 Nacos 不可达，进程非零退出。 |
| 凭据边界 | 日志、产物、仓库中不出现密码、Token、签名 URL。 |
| 鉴权 | 不带 Bearer Token 调用 /mcp 返回 401；注册不会绕过入口鉴权。 |

## Out of Scope

Agent 侧工具装配与授权、Nacos 审核 Pipeline、OIDC、一个进程注册多个服务、Linux 生产环境的完整验收、删除 Excel/PDF 模块。
