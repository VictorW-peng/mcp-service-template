# Python MCP Template

本页命令与源码路径默认相对服务根目录 `backend/`。

单进程 MCP 服务模板：一个 ASGI 应用、一个 /mcp 入口、一套依赖和配置，启动时把工具契约与运行端点登记到 Nacos。模板只带 `modules/demo/` 一个示例模块，业务模块由派生工程自己新增。

## 代码结构

```text
mcp-service-template/
  backend/                  完整服务根目录（下文命令与源码路径默认相对它）
    src/app/
      main.py               唯一 ASGI 入口
      core/                 应用装配、配置、资源、执行、安全、契约与 Nacos
      modules/              显式业务模块清单与 demo 示例
      observability/        日志和指标
    tests/                  单元、装配与 MCP 协议测试
    scripts/                打包器、验收脚本
      linux/                Linux 进程与工程操作
      windows/              Windows 原生实现
    dev.sh / dev.ps1        Linux / Windows 统一开发入口
    Dockerfile、compose.yaml、.env.*、pyproject.toml、uv.lock、uv.toml
  examples/equipment/       可选设备巡检示例（默认不注册、不入包）
  docs/                     结构、迁移与开发约定
```

新增模块时在 `modules/application.py` 中登记模块、注册函数和配置类型，保留单应用与单入口。业务配置随模块维护，三份环境配置同步更新。详见[派生与注册指南](onboarding.md)。

## 服务与工具

统一地址：`http://127.0.0.1:18082/mcp`。

| 工具 | 说明 |
| --- | --- |
| echo | 原样返回文本，可要求转成大写 |
| sum_numbers | 对数字列表求和，受单次条目数上限约束 |

`DEMO_MAX_ITEMS` 控制 `sum_numbers` 的条目上限，超出返回 `DEMO_LIMIT_EXCEEDED`。健康接口为 `/health`、`/health/liveness`、`/health/readiness`，指标入口为 `/metrics`；健康端点公开。指标采用独立 Bearer，仅 local 回环允许免配。详见[调用审计与监控](observability.md)。

## 安装与运行

部署使用 [Docker 镜像](docker.md)，以下步骤供直接在宿主机开发时使用。

Python >=3.13、uv；Linux 启停脚本需要 /proc、setsid、flock。Windows 原生操作使用 [backend/dev.ps1](../backend/dev.ps1)，说明见 [backend/scripts/windows/README.md](../backend/scripts/windows/README.md)；macOS 只保证测试与构建可用，进程管理脚本未验收。不能跨系统复制 .venv。

在服务根目录 `backend/` 执行：

```bash
bash ./dev.sh install
# 标准配置已随源码提供；检查 .env.local，并通过环境注入实际凭据。
bash ./dev.sh start local
bash ./dev.sh restart local
bash ./dev.sh stop
bash ./dev.sh verify
bash ./dev.sh build production
bash ./dev.sh clean
```

`bash dev.sh start` 只复用已安装环境，不重锁、不自动安装依赖；生产进程仍由外部交付流程管理。PID 和进程日志位于 `.runtime/<项目名>.pid`、`.runtime/<项目名>.log`。

入口动作与 Windows `dev.ps1` 同名：`install`、`run`、`start`、`restart`、`stop`、`status`、`logs`、`test`、`verify`、`build`、`clean`。`run` 在前台运行并按 Ctrl+C 停服，`status` 显示 PID、环境与健康地址（未运行退出 3），`logs` 跟随最近 100 行日志，`test` 把参数交给 pytest 且无需停服。`install`、`verify`、`build` 与 `clean` 要求先停服。

依赖版本由 uv.lock 锁定，MCP SDK 使用官方 v1 FastMCP。只有依赖变化才执行 `bash ./dev.sh install --refresh-lock`。更换内网源只修改 uv.toml，安装离线导出锁定版本和哈希，再按指定源执行 `uv pip sync --require-hashes`。

## 配置与安全

按 APP_ENV 读取 `.env.local`、`.env.test` 或 `.env.production`，进程环境变量优先。框架字段直接大写，模块字段在大写后加上模块名前缀，如 `demo.max_items` 对应 `DEMO_MAX_ITEMS`。

- APP_ENV、APP_SERVICE_NAME、APP_SERVICE_VERSION：运行环境、服务名和定义版本。服务名和版本留空时默认读取工程身份，派生后由 `application.json` 提供，原始模板由 `pyproject.toml` 提供。
- SERVER_HOST、SERVER_PORT：HTTP 监听地址与统一端口，默认 `127.0.0.1:18082`。
- SECURITY_BEARER_TOKEN：统一 MCP Token，客户端使用 `Authorization: Bearer <token>`；test/production 或非回环监听必须配置。
- MCP_ALLOWED_HOSTS、MCP_ALLOWED_ORIGINS：JSON 数组，保留 SDK 的 DNS rebinding 防护；登记给 Nacos 的地址必须被 MCP_ALLOWED_HOSTS 覆盖，否则启动即报配置错误。
- DEMO_MAX_ITEMS：示例工具的单次条目上限。
- OBSERVABILITY_LOG_LEVEL、OBSERVABILITY_METRICS_NAMESPACE：日志级别和 Prometheus 前缀。
- NACOS_*：注册中心地址、凭据、对外地址与失败策略。

每个配置项的用途、单位和默认值见三份中文环境配置，测试会校验每一项都有紧邻的中文注释。

真实地址和凭据不要写进三份标准配置：在同目录新建 `.env.<env>.local`（已被 .gitignore 忽略），它的优先级高于 `.env.<env>`，并且不会进 git 或打包产物。

## Nacos 注册

三环境默认禁用。升级时检查本机覆盖和进程变量。要恢复旧生产策略，显式设置 NACOS_ENABLED=true 和 NACOS_REQUIRED=true，并配置登记地址、凭据及允许的 Host。离线专项使用 bash dev.sh verify --nacos，含专项全量使用 --all，Windows 分别使用 -Nacos 和 -All。启动时按 APP_SERVICE_NAME、APP_SERVICE_VERSION 发布定义并注册运行端点；同一版本重启幂等，工具契约变化必须升版本。

- NACOS_ENABLED：是否注册；关闭后不连 Nacos。
- NACOS_SERVER_ADDR、NACOS_NAMESPACE、NACOS_USERNAME、NACOS_PASSWORD：注册中心地址与凭据；Nacos 客户端需要 8848 与 9848 两个端口。
- NACOS_PUBLIC_HOST、NACOS_PUBLIC_PORT：**登记给调用方**的地址和端口，也就是 Agent 按版本发现后真正去连的 `http://<host>:<port>/mcp`。它不是监听地址；必须是非回环地址。NACOS_PUBLIC_PORT 留空时跟随 SERVER_PORT，用 NAT 或反向代理改写对外端口时才单独填写。
- NACOS_REQUIRED：注册失败是否阻止启动；默认 false，失败时 readiness 返回 503。
- NACOS_TIMEOUT_SECONDS：注册调用超时。

跨机验收使用 `scripts/verify_nacos.py`：按精确版本发现、连接端点、`tools/list` 并调用一个已知工具。

真实配置、凭据和迁移备份不进入源码包。

## 测试与交付

`bash dev.sh verify` 在同一个环境执行 Ruff 和默认 pytest，收集前排除 Nacos 专项。单元测试覆盖配置校验、工具限额、契约比较和失败分类；统一入口测试通过官方 MCP Client 完成 initialize、tools/list、tools/call，并验证鉴权、未知工具和限额错误。

发布前运行 `python scripts/contract_snapshot.py`：它使用 local 设置并关闭 Nacos，把当前 `tools/list` 与 `tests/contracts/demo-tools.json` 比较；有差异时输出 unified diff 并以非零退出，只有 `--write` 才更新快照。工具元数据与 annotations 不属于 Nacos 的输入契约比较，由这份受版本控制的快照审阅。

`bash dev.sh build` 默认 production，只检查解释器与锁文件后生成 `dist/<项目名>-<版本>-production.tar.gz` 和 SHA-256 文件，包内附 BUILD_ENV 与 MANIFEST.sha256。它包含应用源码、脚本和 Windows 入口，排除 tests/、scripts/windows/tests/、docs/、Python、wheelhouse、.venv、实际 dotenv 与 .runtime。

在模板开发目录运行 `.venv/bin/python scripts/verify_derivation.py`，Windows 使用 `.venv\Scripts\python.exe scripts/verify_derivation.py` 并预备离线安装缓存。脚本在临时副本初始化、删除 demo、装入双模块，再删除一个模块。两轮均运行通用验证和官方客户端，最后构建 local、核验归档和包内校验和、解包并直连。直连显式关闭 `NACOS_ENABLED`、`NACOS_REQUIRED`。发布包携带 `template.json` 和存在时的 `application.json`，派生验收入口及夹具只随开发源码提供。

本工程在自己的目录独立构建和交付，没有仓库根统一发布层。迁移差异和客户端切换方式见 docs/structure.md。

## 业务接入与执行控制（MCP-03）

`app.extensions` 追加导出 `ExecutionPolicy`、`CallRunner`、`HttpClient`、`BlockingExecutor`、`QueryLimits`、`DependencyError`、`DependencyErrorCode`、`ExecutionState`（以及分页模型 `QueryPage`、`QueryWindow`）。模块装配时通过 `context.execution`、`registry.execution`、`registry.environment` 使用同一份应用策略和有效环境；共享配置可用 `BusinessApp.shared_settings_type` 以 `SHARED_` 前缀声明。接口用法见 [模块边界](structure.md#受控执行与外部依赖mcp-03) 与设备示例。

新增的公共配置均为非敏感，三份标准配置与 `FRAMEWORK_KEYS` 同步维护：

| 变量 | 默认值 | 含义 |
| --- | ---: | --- |
| `MCP_DEPENDENCY_TIMEOUT_SECONDS` | 10 | 单次依赖调用总预算（秒），硬上限 60 |
| `MCP_HTTP_CONNECT_TIMEOUT_SECONDS` | 3 | HTTP 连接超时（秒），受剩余预算约束 |
| `MCP_HTTP_READ_TIMEOUT_SECONDS` | 8 | HTTP 读取超时（秒），受剩余预算约束 |
| `MCP_HTTP_MAX_CONCURRENCY` | 20 | 单个 HTTP 资源并发数（1–100） |
| `MCP_ASYNC_MAX_CONCURRENCY` | 20 | 单个异步 SDK/查询资源并发数（1–100） |
| `MCP_BLOCKING_MAX_WORKERS` | 4 | 单个阻塞执行器线程数（1–32） |
| `MCP_QUEUE_MAX_SIZE` | 20 | 每资源最大排队数，0 表示不排队 |
| `MCP_QUEUE_TIMEOUT_MS` | 500 | 最大排队等待（毫秒） |
| `MCP_QUERY_MAX_ROWS` | 100 | 受控查询默认最多返回条数（1–1000） |
| `MCP_HTTP_MAX_RESPONSE_BYTES` | 2097152 | 解压后响应字节上限（1–10485760） |
| `MCP_MAX_OUTPUT_BYTES` | 65536 | 单次成功工具结果的 UTF-8 序列化字节上限（1–1048576） |
| `MCP_SHUTDOWN_TIMEOUT_SECONDS` | 15 | 所有业务资源共享的关闭等待预算（秒） |

严格输入用 `ToolRegistry.tool(..., strict_input=True)` 显式选择，公开 `inputSchema.additionalProperties=false`，并在 SDK 预处理前拒绝额外字段和原始非字符串字段；未选择时保持原 demo 工具的默认行为。

设备巡检示例的启用、配置片段、两个工具契约、四种数据源和独立验收见 [设备示例](../examples/equipment/README.md)。在模板仓库执行 `backend/.venv/bin/python examples/equipment/verify.py`，会在临时派生副本跑四种 local 模式、快照、构建、校验和与解包后的官方客户端调用；默认 `bash dev.sh verify` 不扫描根 `examples/`，也不把示例打入包。

关闭阶段先撤销就绪并禁止新准入，清空排队，在 `MCP_SHUTDOWN_TIMEOUT_SECONDS` 的共享预算内等待在途调用，超时后取消可取消的异步任务；随后退出 MCP 会话管理器、逆序释放资源。仍被线程使用的资源通过 `runner.finish_with(finalizer)` 延迟到最后一个真实调用结束后再释放，不阻塞其他资源清理。Linux 启动脚本同时传入 `--timeout-graceful-shutdown`，Windows 把同一预算记录进启动状态并传给 Job Object 等待窗口；进程归属核验保持不变。

## 工具结果与公共错误（MCP-04）

`app.extensions` 追加导出 11 个结果契约对象：`ResultSource`、`ResultMeta`、`build_result_meta`、`ListResult`、`PageInfo`、`TruncationReason`、`ResultPolicy`、`ToolResultPolicy`、`BusinessError`、`OutputPolicy`、`OutputContext`。工具用 `result=ToolResultPolicy(...)` 显式启用；未启用的工具保持旧文本路径，默认 Demo 快照仍是 0.2.0，设备示例定义版本升为 1.4，声明 [access](access.md) 时也会启用结果管线。

- 成功：`isError=false`，通常 `content=[]`，`structuredContent` 顶层是业务字段与 `result_meta`（`sources`、`data_time`、`generated_at`、`request_id`、`source_ref`）；`request_id` 每次调用新生成，与 HTTP `X-Request-ID` 无关。列表是具名 `ListResult[T]` 子类，带 `count`、`total`、`truncated`、`truncation_reason`。
- 失败：`isError=true`，一个安全文本块，没有成功 `structuredContent`；`_meta["app/tool_error"]` 有 `code` / `execution_state` / `request_id` / `business_code`。15 个公共码、执行状态与映射见 [结果契约](results.md)。业务规则拒绝用 `BusinessError`，依赖分类用 `DependencyError` / `CapabilityUnavailableError`。
- 限额：`MCP_MAX_OUTPUT_BYTES` 默认 65536、硬上限 1048576；`ResultPolicy` 在应用层，`ModuleContext.results` 可经 `ModuleDefinition.result_max_bytes` 收紧，`ToolResultPolicy.max_output_bytes` 再收紧，不能放宽。超限按实际成功 `CallToolResult` 的紧凑 UTF-8 JSON 计量；仅显式 `truncate` 的列表按原顺序保留最长完整前缀并标 `size_limit`，否则 `OUTPUT_TOO_LARGE`。摘要可选，只在最终公开结果上调用一次。
- `OutputPolicy` 只能收窄公开模型；`OutputContext` 只含工具名、公开请求 ID 与可信 `scope`。日志清洗覆盖 SDK 的载荷型 warning/error，`scripts/verify_nacos.py` 只输出阶段、安全标识和校验结论。

完整注册方式、字段不变量、错误表、安全说明及 1.2→1.3 迁移见 [工具结果、错误与数据量控制](results.md)。默认验证：`bash ./dev.sh verify`；设备独立验证：`backend/.venv/bin/python examples/equipment/verify.py`。
