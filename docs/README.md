# MCP 文档

未特别说明时，文档中的命令和源码路径相对服务根目录 `backend/`；文档之间用相对链接。

[Linux 源码与镜像交付](releases/README.md) · [旧版迁移](releases/migration.md) · [本地 Docker 调试](docker.md)

## 派生与开发主线

按以下顺序阅读和使用本模板：

1. [项目初始化](initialization.md)：复制阶段的命名与资源隔离规则（只复制文件，不装依赖、不连外部系统）。
2. [派生与注册指南](onboarding.md)：复制模板、替换 `demo` 模块、接入 Nacos、跨机验收的完整步骤。
3. [模块结构与开发边界](structure.md)：模块职责、共享资源生命周期、配置和验证边界。
4. [使用与配置指南](guide.md)：目录、示例工具、环境、鉴权、安装运行、验证和产物。
5. [工具结果、错误与数据量控制](results.md)：结果元数据、列表完整性、公共错误、输出限制与设备 1.3 迁移。
6. [Windows 原生脚本](../backend/scripts/windows/README.md)：Windows 下的安装、验证、启停与清理入口（`backend/service.ps1`）。
7. [设备巡检示例](../examples/equipment/README.md)：四种数据源的完整业务示例、契约与独立验收。

## 当前模板基线能力（As-Built）

以下仅描述当前源码已提供的能力；跨模板联调和阶段性开发进度由平台仓 `docs/planning/mcp-mvp.html` 维护。

| 能力 | 当前状态与边界 |
| --- | --- |
| 服务底座与协议 | 单进程 FastAPI + 官方 v1 FastMCP，暴露 `/mcp`（Streamable HTTP），默认端口 `18082`，仅保留 `modules/demo/` 示例模块。 |
| 安全与鉴权 | 入口 Bearer Token 鉴权（生产与非回环监听强制注入）及 Host/Origin DNS rebinding 防护，日志不输出凭据与请求参数。 |
| 环境配置 | 服务根目录的 `.env.local` / `.env.test` / `.env.production` 只含默认值与占位值，真实配置经进程环境或 `.env.<env>.local` 注入。 |
| [调用审计与监控](observability.md) | SDK 终态审计、调用关联、独立鉴权的 Prometheus 指标和跨端验收。 |
| [访问控制](access.md) | 逐次委托、动态授权、确认、写入证据和按主体隔离的回执。 |
| 可选 Nacos 注册 | 基于官方 `nacos-sdk-python` 3.2.0 实现工具契约比对与端点注册，默认注册失败降级运行并通过 `/health/readiness` 返回 503。 |
| 验证与打包 | 统一通过 `bash service.sh verify` / `.\service.ps1 verify` 运行测试，Linux 用 `scripts/release.py` 按标签交付源码或镜像。 |
| 业务执行控制 | `app.extensions` 提供 `ExecutionPolicy`、`CallRunner`、`BlockingExecutor`、`HttpClient`、`QueryLimits`、`DependencyError` 等公开能力；默认工具仍只有 echo、sum_numbers。 |
| 可选设备示例 | `examples/equipment/` 用 HTTP、异步 SDK、同步 SDK 和受控查询演示同一读契约以及告警确认与回执；默认不注册、不进入发布包，独立验收入口为 `examples/equipment/verify.py`。 |
| 共享配置与严格输入 | `BusinessApp.shared_settings_type` 用 `SHARED_` 前缀加载共享配置；`ToolRegistry.tool(strict_input=True)` 在 SDK 预处理前拒绝额外字段，并公开 `additionalProperties=false`。 |
| 结果与错误契约（MCP-04） | 工具用 `ToolResultPolicy` 显式启用：`result_meta` 来源/时间/公开 ID、`ListResult` 完整性、`MCP_MAX_OUTPUT_BYTES` 字节裁剪、`BusinessError` 与 `_meta["app/tool_error"]` 稳定公共码。默认 Demo 0.2.0 不变，设备示例定义版本 1.4。 |

## 领域词表、架构决策与协作

- [领域词表](../CONTEXT.md)：工具契约、定义版本、运行端点、注册、发现。
- [协作规则](../AGENTS.md)：领域注册、共享资源、SDK 与交付资源白名单。
- 架构决策记录（ADR）：
  - [0001 用官方 `nacos-sdk-python` 而不是 Wrapper](adr/0001-nacos-python-sdk-over-wrapper.md)
  - [0002 当前工程直接作为 MCP 开发底座](adr/0002-current-project-as-mcp-base.md)（其中保留旧业务模块参考的约定已被 0004 取代）
  - [0003 注册失败默认降级，由 readiness 表达不可用](adr/0003-degrade-when-registration-fails.md)
  - [0004 模板不内置业务模块](adr/0004-template-ships-no-business-modules.md)
- Agent 协作约定：[领域文档](agents/domain.md) · [本地议题跟踪](agents/issue-tracker.md) · [分类标签](agents/triage-labels.md)

跨项目通用要求见 `standards/README.md`（派生项目初始化时从维护仓库复制到项目根 `standards/`）；本项目自己的初始化、框架/业务规范和契约测试仍由本项目维护。
