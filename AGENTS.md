# AGENTS.md

Windows 原生操作使用 [windows/](windows/README.md) 中的同名 PowerShell 入口，Linux 沿用下文 `.sh`；Windows 默认 `.venv-windows/`，进程记录在 `.runtime/windows/`。

本目录是一个单进程 MCP 服务模板：复制后作为独立项目使用，本文件即项目根契约。模板不内置业务模块，只保留 `modules/demo/` 作为工具注册的示例。

- 入口只有 src/app/main.py；应用装配在 core/application.py，示例模块在 modules/demo/，共享资源的生命周期统一在 core/resources.py 注册。
- 业务从 app.extensions 导入公开接口，在 modules/application.py 用 BusinessApp 显式组合 ModuleDefinition。模块用 mcp.py 显式注册工具，工具适配调用 service.py 或领域服务；复杂模型可以拆 schemas/，复杂实现可以拆辅助文件，不复制应用入口或创建独立端口。
- 全部模块共享根级 pyproject.toml、uv.lock、uv.toml 和 .venv；禁止恢复 mcp-services/、主控 supervisor、子服务启动器、各模块 requirements.lock 或 wheelhouse 管理器。
- 配置使用根级 .env.local/.env.test/.env.production，三份标准配置随模板提交和入包，只含默认值和占位值；真实地址与凭据经进程环境或 .env.<env>.local（被 gitignore）注入，不提交或打包。核心变量名与 Settings 字段一一对应（字段名大写），保留 APP_、SERVER_、MCP_、SECURITY_、OBSERVABILITY_、NACOS_ 和共享资源前缀 SHARED_。模块配置键为大写模块名加下划线和大写短字段名，如 DEMO_MAX_ITEMS；每个变量须有紧邻的中文说明、单位和敏感性，测试会校验这条。
- MCP 路径为 /mcp，默认端口 18082。SDK 使用官方 v1 FastMCP，版本由 uv.lock 锁定；SDK 升级需单独做契约和依赖兼容验证。
- MCP 入口鉴权必须覆盖实际挂载的 ASGI transport。生产和非回环监听必须注入 SECURITY_BEARER_TOKEN。保留 Host/Origin 与 DNS rebinding 防护，不向日志输出 Token、请求参数或签名 URL。
- 健康与指标由应用提供；需要外部客户端时在 core/resources.py 注册后统一启动、关闭和诊断，不让模块自行管理生命周期。
- 登记给调用方的地址由 NACOS_PUBLIC_HOST / NACOS_PUBLIC_PORT 决定，必须被 MCP_ALLOWED_HOSTS 覆盖，否则配置校验直接失败。Nacos 注册只在 core/nacos/ 实现，业务模块不感知；注册失败通过 /health/readiness 暴露，NACOS_REQUIRED 控制是否阻止启动。工具契约变化必须提升 APP_SERVICE_VERSION，密码只从环境注入。
- 派生工程先读 [派生与注册指南](docs/onboarding.md)，在独立副本用 scripts/template.py init 和 check 初始化与检查，保留 template.json、来源提交和锁文件。派生身份以 application.json 为准。业务开发再读 [模块与开发边界](docs/structure.md)。
- 新增功能先明确 Tool、Schema、Service、外部客户端、限额、错误码和测试，再编写代码。保留现有工具名称和输入输出契约，破坏性变更须在 docs/ 说明迁移方式。
- 外部业务依赖统一使用 app.extensions 的 ExecutionPolicy、CallRunner、BlockingExecutor、HttpClient、QueryLimits 与 DependencyError；业务模块不导入 core.execution 内部实现。可选设备示例只在根级 examples/equipment/ 保存，默认不注册、不进入构建白名单；独立验收入口为 examples/equipment/verify.py。
- 工具结果处理按 [docs/results.md](docs/results.md)：用 `result=ToolResultPolicy(...)` 显式启用，公开模型 `extra="forbid"` 并包含 `result_meta`；列表用具名 `ListResult` 子类。`MCP_MAX_OUTPUT_BYTES`（默认 65536，硬上限 1048576）可由模块 `result_max_bytes` 与工具策略逐级收紧、不能放宽。失败只在协议 `_meta["app/tool_error"]` 带公共码与执行状态，不能拼接原始异常。未启用 `result` 的旧工具行为与 Demo 快照保持 0.2.0 不变；设备示例定义版本为 1.4。
- [访问控制](docs/access.md)通过 access 自动启用严格输入与结果处理。写工具须声明动态授权、操作 ID、确认选择，并在源端去重和记录执行证据。三环境默认关闭 Nacos，离线专项显式传 verify.sh --nacos 或 Windows -Nacos。
- 依赖源只在 uv.toml 配置，默认官方 PyPI。安装离线 export 后带哈希 sync；仅实际依赖变更时运行 install.sh --refresh-lock。
- 人工使用根级 install.sh、verify.sh、build.sh [local|test|production]、start.sh local、restart.sh local、stop.sh、clean.sh。不绕过 PID 身份核验，不直接操作常驻进程或远程部署。
- 完成前运行 verify.sh；协议变化必须用官方客户端覆盖 initialize/list/call、鉴权与错误行为。真实 Nacos 联调需要明确运行环境，单元测试使用假客户端。
- 打包白名单位于 scripts/build_artifact.py；.scratch/、.runtime/、.venv 和真实 dotenv 禁止入包。

跨项目通用要求见 `standards/README.md`（初始化时从维护仓库复制到项目根 `standards/`）；本项目自己的初始化、框架/业务规范和契约测试仍由本项目维护。

## Agent skills

### Issue tracker

议题以 Markdown 文件保存在 `.scratch/<feature>/` 下。见 [docs/agents/issue-tracker.md](docs/agents/issue-tracker.md)。

### Triage labels

沿用五个默认 triage 标签（`needs-triage`、`needs-info`、`ready-for-agent`、`ready-for-human`、`wontfix`）。见 [docs/agents/triage-labels.md](docs/agents/triage-labels.md)。

### Domain docs

单上下文（single-context）：根目录 `CONTEXT.md` + `docs/adr/`。见 [docs/agents/domain.md](docs/agents/domain.md)。

[调用审计](docs/observability.md)由实例级 SDK handler 统一收口。工具经 app.extensions.current_call_context() 只读关联标识。禁止把原始主体、操作、入参或凭据放入观测。指标启用时仅 local 回环可省略独立 OBSERVABILITY_METRICS_TOKEN。注册 access 工具后外部监听或非 local 必须注入 OBSERVABILITY_AUDIT_HMAC_SECRET。独立验收使用 scripts/verify_observability.py。
