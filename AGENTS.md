# AGENTS.md

Windows 原生操作使用 [windows/](windows/README.md) 中的同名 PowerShell 入口，Linux 沿用下文 `.sh`；Windows 默认 `.venv-windows/`，两个功能模块仍共享一个环境，进程记录在 `.runtime/windows/`。

维护仓库内同时遵循上级规则；复制为独立项目后本文件作为项目根契约。本目录是单进程 Excel/PDF MCP 程序，不是多进程 MCP 管理平台。

Python 通用写法采用[Python 通用开发规范](../standards/python/python-development-standard.md)；MCP 协议、工具注册、鉴权和共享客户端仍以本项目规则为准。

- 入口只有 src/app/main.py；应用装配在 core/application.py，功能在 modules/<feature>/，外部客户端统一在 clients/。
- 模块用 mcp.py 显式注册工具，工具适配调用 service.py 或领域服务；复杂模型可以拆 schemas/，复杂实现可以拆辅助文件，不复制应用入口或创建独立端口。
- 全部模块共享根级 pyproject.toml、uv.lock、uv.toml 和 .venv；禁止恢复 mcp-services/、主控 supervisor、子服务启动器、各模块 requirements.lock 或 wheelhouse 管理器。
- 配置使用根级 .env.local/.env.test/.env.production，三份标准配置随模板提交和入包，只含默认值和占位值；真实凭据经环境注入，不提交或打包。test 与 production 均要求入口 Token。模块配置为 EXCEL__*、PDF__*；客户端配置为 DIFY_FILES__*、MINIO__*；注册配置为 NACOS__*；每个变量须按主题添加紧邻的中文说明、单位和敏感性。
- MCP 路径为 /mcp，默认端口 18082。SDK 使用官方 v1 FastMCP，版本由 uv.lock 锁定；SDK 升级需单独做契约和依赖兼容验证。
- MCP 入口鉴权必须覆盖实际挂载的 ASGI transport。生产和非回环监听必须注入 SECURITY__BEARER_TOKEN。保留 Host/Origin 与 DNS rebinding 防护，不向日志输出 Token、文件内容或签名 URL。
- 健康与指标由应用提供；Dify/MinIO 客户端仅创建一次，统一启动、关闭和诊断，不让模块自行管理生命周期。
- Nacos 注册只在 core/nacos/ 实现，业务模块不感知；注册失败通过 /health/readiness 暴露，NACOS__REQUIRED 控制是否阻止启动。工具契约变化必须提升 APP__SERVICE_VERSION，密码只从环境注入。
- 初始化先读 [派生指南](docs/initialization.md)，业务开发先读 [模块与开发边界](docs/structure.md)。
- 新增功能先明确 Tool、Schema、Service、外部客户端、限额、错误码和测试，再编写代码。保留现有工具名称和输入输出契约，破坏性变更须在 docs/ 说明迁移方式。
- 文件处理不得直接访问任一 Web 应用的用户和权限库；需要用户权限的业务由相应 Java 或 Python 业务后端完成认证、权限校验和编排，MCP 保持工具入口鉴权。
- 依赖源只在 uv.toml 配置，默认官方 PyPI。安装离线 export 后带哈希 sync；仅实际依赖变更时运行 install.sh --refresh-lock。
- 人工使用根级 install.sh、verify.sh、build.sh [local|test|production]、start.sh local、restart.sh local、stop.sh、clean.sh。不绕过 PID 身份核验，不直接操作常驻进程或远程部署。
- 完成前运行 verify.sh；协议变化必须用官方客户端覆盖 initialize/list/call、鉴权与错误行为，外部存储使用替身，真实联调需要明确运行环境。
- 打包白名单位于 scripts/build_artifact.py，PDF 模板等运行资源必须进入产物并补文件完整性测试；.runtime/（含迁移备份）、.venv 和真实 dotenv 禁止入包。

跨项目通用要求可查阅 [公共规范库](../standards/README.md)；本项目自己的初始化、框架/业务规范和契约测试仍由本项目维护。

## Agent skills

### Issue tracker

议题以 Markdown 文件保存在 `.scratch/<feature>/` 下。见 `docs/agents/issue-tracker.md`。

### Triage labels

沿用五个默认 triage 标签（`needs-triage`、`needs-info`、`ready-for-agent`、`ready-for-human`、`wontfix`）。见 `docs/agents/triage-labels.md`。

### Domain docs

单上下文（single-context）：根目录 `CONTEXT.md` + `docs/adr/`。见 `docs/agents/domain.md`。
