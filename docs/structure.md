# MCP 模块结构与开发边界

入口为 `src/app/main.py`。它向 `core/application.py` 的 `create_app(business=application)` 传入唯一清单。所有工具共用同一 FastMCP、`/mcp`、入口鉴权和生命周期。Nacos 从该实例读取工具。直连时关闭注册，模块不接触注册中心。

## 工具定义与契约

注册工具时必须用 `ToolMetadata` 显式声明读写属性。写入工具还要声明 `idempotent` 和 `destructive`，只读工具由框架生成 `readOnlyHint=true`、`destructiveHint=false`、`idempotentHint=true`。缺少元数据、声明矛盾、说明为空或直接传原始 `annotations` 都会在装配时失败。annotations 只是调用提示，不授予权限。

公开函数的参数用 `Annotated[..., Field(...)]` 声明约束和字段说明，返回类型用具名 Pydantic 模型，这样 `tools/list` 的 `inputSchema` 和 `outputSchema` 与实际调用一致。动态限额仍在服务中复核并写进工具说明。说明优先使用显式 `description`，否则取函数文档字符串，框架会在末尾追加 `维护模块：<模块名>`。

公开的 `tools/list` 契约变化必须提升 `APP_SERVICE_VERSION`。发布前运行 `python scripts/contract_snapshot.py` 检查 `tests/contracts/demo-tools.json`；默认只输出 diff 并以非零退出，审阅后用 `--write` 显式更新。输入契约的规范化和比较位于 `app.core.tool_contract`，不依赖 Nacos；同版本注册时继续比较完整的规范化输入定义，嵌套字段和枚举变化也会被拒绝。

受限工具声明 `access=ToolAccessPolicy(...)`。写工具必须有动态授权、操作 ID、显式确认选择和源端幂等。返回值、回执和迁移见[访问控制](access.md)。

## 从原有装配方式迁移

- 将 `modules/registry.py` 的 `MODULES` 移至 `modules/application.py`，改用 `application = BusinessApp(modules=(... ,))`。原 `Module` 改成 `ModuleDefinition`，测试从 `modules=` 迁至 `business=`。空清单用 `BusinessApp()`，只有 local 环境允许零工具。
- 业务只从 `app.extensions` 和领域代码导入。原三参数回调改成同步的 `register_tools(tools, context)`。在 `mcp.py` 用 `@tools.tool(metadata=ToolMetadata(read_only=True))` 或显式名称注册同步、异步工具，并写明工具说明。名称默认取函数名，跨模块和同模块都要唯一。
- `ModuleContext[T]` 提供 `module_name`、`settings` 和 `resources`。配置类型继承 `ModuleSettings`，字段从 `demo_max_items` 迁为 `max_items`，环境变量仍是 `DEMO_MAX_ITEMS`。模块名用小写蛇形，避开框架和 shared 前缀。三份标准配置同步增删变量及说明。完整键冲突会阻止装配。
- `service.py` 仅接收明确依赖。未启用结果处理的工具沿用 `PublicToolError` 兼容路径；启用结果处理的工具用 `DependencyError`、`CapabilityUnavailableError` 或 `BusinessError`，见下节与[结果契约](results.md)。禁止传入原始异常、参数或凭据。保持工具输入输出，变更契约时提升 `APP_SERVICE_VERSION`。完整示例见[派生指南](onboarding.md)。

## 共享与私有资源

以下片段假定领域层已提供带 `start()` 和 `close()` 的客户端，两者均可同步或异步。工厂同步构造对象，在启动阶段连接。把取用函数交给业务服务，每次操作前取用。

```python
from app.extensions import BusinessApp, ModuleDefinition, ToolMetadata


def shared(resources):
    resources.register("shared.orders", factory=OrdersClient, required=True)


def private(resources, settings):
    resources.register("stock.cache", factory=Cache, enabled=settings.cache_enabled, required=False)


def register_tools(tools, context):
    orders = context.resources.provider("shared.orders")
    cache = context.resources.provider("stock.cache")

    @tools.tool(metadata=ToolMetadata(read_only=True))
    def order_count() -> int:
        """查询订单总数。"""
        return orders().count()

    @tools.tool(metadata=ToolMetadata(read_only=True))
    def cached_count() -> int:
        """查询缓存中的订单数。"""
        return cache().count()


stock = ModuleDefinition("stock", register_tools, StockSettings,
                         register_resources=private, shared_resources=("shared.orders",))
application = BusinessApp(modules=(stock,), register_shared_resources=shared)
```

第二个模块只需声明 `shared_resources=("shared.orders",)`。未知、未声明和跨模块私有引用在装配时失败。资源按登记顺序启动，关闭前撤销就绪并逆序释放，单项关闭异常不会阻断其余清理。

| 情况 | 工具与就绪 |
| --- | --- |
| 禁用 | 跳过工厂和启停，取用抛出 `CapabilityDisabledError` |
| 启动前、关闭后或无实例 | `CapabilityNotReadyError` |
| 必要资源失败 | 清理部分初始化和已启动资源，抛出 `CapabilityStartupError` 阻止启动 |
| 显式可选资源失败 | 相关调用报告启动失败，其他工具仍可用。资源显示 error，其他条件满足时就绪为 200 |
| 原有资源失败 | 默认就绪 503。Nacos 强制注册失败时阻止启动 |

开发前明确工具、Schema、服务、客户端、限额和错误码。参照 `standards/templates/service-feature-design.md`（派生时复制）和[验证与交付说明](guide.md)。检查模块配置、资源及协议的公开行为，不另建启动器或端口。删除 demo 时同步删除 `tests/test_demo.py`、`tests/test_contract_snapshot.py` 和 `tests/contracts/demo-tools.json`。

## 受控执行与外部依赖（MCP-03）

业务代码统一从 `app.extensions` 取得执行能力，不导入 `app.core.execution` 内部模块。

- `ExecutionPolicy`：不可变执行策略。`with_overrides(**values)` 只接受已声明字段，`None` 表示继承，未知字段、非有限数字和超过硬上限的值都会被拒绝。硬上限为：总时限 60 秒、HTTP／异步并发 100、阻塞线程 32、查询 1000 条、解压后响应 10 MiB。
- `CallRunner`：单资源调用控制。`run_async(operation)` 在取得并发名额后才创建并等待异步 operation；`run_blocking(operation)` 把同步 operation 交给有界线程，超时或取消只停止等待，线程真正结束后才归还名额。`async with runner.budget():` 提供一个跨多次 runner 调用的共享单调截止时间，内层只能缩短不能续期。
- `BlockingExecutor`：受限线程执行器，业务路径通常只需经 `runner.run_blocking()` 提交，不绕过排队。
- `HttpClient`：异步连接池。构造时注入 `base_url`、`policy`、服务端 `headers`、可替换的 `transport`；`start()/close()` 由资源生命周期调用。`get/post/request()` 只接受相对路径、白名单请求头和绑定参数，默认不跟随重定向、不自动重试，并按解压后的字节数限制响应；返回内容已缓冲、可读的 `httpx.Response`。
- `QueryLimits(max_rows, overflow_mode)`：`truncate` 或 `reject`。`select(items, has_more=...)` 处理已有页，`collect(fetch_page)` 按可信游标分页并拒绝重复游标、缺失游标和无法确认完整性的页，`validate_requested(n)` 在发出请求前拒绝超限请求。业务模块仍负责固定查询、参数绑定、字段白名单与归属校验。
- `DependencyError(code, execution_state, public_message)` 与 `DependencyErrorCode`、`ExecutionState`：代码、执行状态与安全文案相互独立。`not_sent` 表示可证明没有发送，`rejected` 表示上游明确拒绝，`completed` 表示已确认完成，`unknown` 表示无法确认上游执行结果。只把安全文案通过 `PublicToolError` 返回；资源异常（`Capability*`）保留原层次，并带有 `execution_state=not_sent`。

配置映射：`MCP_DEPENDENCY_TIMEOUT_SECONDS`、`MCP_HTTP_CONNECT_TIMEOUT_SECONDS`、`MCP_HTTP_READ_TIMEOUT_SECONDS`、`MCP_HTTP_MAX_CONCURRENCY`、`MCP_ASYNC_MAX_CONCURRENCY`、`MCP_BLOCKING_MAX_WORKERS`、`MCP_QUEUE_MAX_SIZE`、`MCP_QUEUE_TIMEOUT_MS`、`MCP_QUERY_MAX_ROWS`、`MCP_HTTP_MAX_RESPONSE_BYTES`、`MCP_SHUTDOWN_TIMEOUT_SECONDS`。模块可用 `context.execution.with_overrides(...)` 在硬上限内收窄；关闭预算只由应用统一控制，模块不能延长。

`ModuleContext.execution`、`ResourceRegistry.execution` 是同一份应用级策略；`registry.environment` 是 `resolved.app_env`，不再让模块自行读取环境变量。可选共享配置用 `BusinessApp(shared_settings_type=..., register_shared_resources=...)` 声明，字段以 `SHARED_` 为前缀加载；未声明时仍按原方式调用 `register_shared_resources(registry)`，已声明时调用 `register_shared_resources(registry, settings)`，不根据回调参数个数猜测。`configuration_keys()` 会把共享字段和 `SHARED_` 冲突纳入校验。

`ToolRegistry.tool(..., strict_input=True)` 会在注册时读取该工具的公开输入定义，将顶层 `inputSchema.additionalProperties` 设为 `false`，并在 SDK 预处理前拒绝非对象、额外顶层字段和非原始字符串字段，只返回安全的 `Invalid tool arguments`。缺字段、空白和字段约束仍由同源 Pydantic 校验处理；未选择严格输入的工具行为不变。

`MCP_SHUTDOWN_TIMEOUT_SECONDS` 是应用关闭阶段所有业务资源共享的等待预算：就绪先撤销，停止新准入并唤醒排队，再按同一绝对截止时间等待在途调用，预算耗尽时取消可取消的异步任务；退出 MCP 会话管理器后 `AppResources.close()` 仍按逆序释放，单项失败不阻断。同步线程晚结束前继续占用名额；资源的 `close()` 应通过 `await runner.finish_with(finalizer)` 在活动调用结束时延迟释放客户端，而不是阻塞整个逆序关闭流程。Linux `bash service.sh start` 把它传给 `--timeout-graceful-shutdown`，并在 `.runtime/<project>.wait-seconds` 记录外层等待窗口；Windows 把同一预算写入启动记录并传给 worker 的 Job Object 等待逻辑。

设备巡检示例位于根级 [`examples/equipment/`](../examples/equipment/README.md)，默认不注册、不进入发布包。它演示四种数据源共享同一 `EquipmentGateway` 接口、同一个 Service 与工具契约，以及严格输入、归属复核、受控查询和模拟数据环境隔离；验证入口为 `backend/.venv/bin/python examples/equipment/verify.py`。

## 工具结果、错误与数据量控制（MCP-04）

未声明 `access` 或 `result` 的公开只读工具保持原成功文本路径与 `PublicToolError` 兼容行为，默认 Demo 快照仍为 0.2.0。启用结果处理后，装饰器还要求 `structured_output=True`：返回类型必须是指名的 Pydantic 模型，所有公开模型（含嵌套）设置 `extra="forbid"`；`dict`、`Any` 等无受控值类型的字段在装配阶段被拒绝；`query_limits` 只能用于具名 `ListResult` 子类；`max_output_bytes` 只能收紧。`ModuleContext.results` 是有效 `ResultPolicy`，模块可用 `ModuleDefinition(..., result_max_bytes=lambda settings: ...)` 按已加载配置收紧，`ToolResultPolicy.max_output_bytes` 可再收紧；非法值或放宽都会装配失败。

成功结果 `content=[]`（显式安全摘要例外），`structuredContent` 顶层是业务字段与 `result_meta`；`build_result_meta(*, sources, data_time, source_ref=None)` 从调用上下文读取服务端生成的 `request_id` 并生成 UTC `generated_at`。业务只传可信 `sources` 与 `data_time`（未知必须 null），不把事件时间当数据时间。列表模型继承 `ListResult[T]`，必须满足 `count == len(items)`、完整列表 `total == count`、部分列表原因只能是 `row_limit` / `size_limit` / `pagination` 等不变量；`PageInfo` 只声明在有安全续读处。`QueryLimits` 同一份既给 Service 也给 `ToolResultPolicy(query_limits=...)`；未显式允许 `truncate` 时不得交付不完整结果。

`MCP_MAX_OUTPUT_BYTES` 默认 65536、硬上限 1048576。按最终成功 `CallToolResult` 的紧凑 UTF-8 序列化计量（含 `content`、`structuredContent`、`isError` 和实际附加 `_meta`，不含 JSON-RPC），保留业务对象里的显式 null。超限时仅对显式 truncate 的列表按原顺序保留最长完整前缀并记 `size_limit`（`total` 保留可信原值），否则 `OUTPUT_TOO_LARGE`；不能返回空集充数。可选 `summary_builder` 只接收最终公开结果深拷贝、只调用一次，仅摘要导致超限就丢弃；摘要异常走内部错误。

失败是 `isError=true`、恰好一个安全文本块，不携带成功 `structuredContent`；机器可读信息在协议 `_meta["app/tool_error"]`：`code`、`execution_state`、`request_id`、`business_code`。公共码覆盖 `UNAUTHENTICATED`、`CONFIRMATION_REQUIRED`、`CONFIRMATION_INVALID`、`OPERATION_CONFLICT`、`INVALID_ARGUMENT`、`ACCESS_DENIED`、`LIMIT_EXCEEDED`、`CONCURRENCY_EXCEEDED`、`DEPENDENCY_TIMEOUT`、`DEPENDENCY_UNAVAILABLE`、`DEPENDENCY_REJECTED`、`DEPENDENCY_INVALID_RESPONSE`、`OUTPUT_TOO_LARGE`、`BUSINESS_ERROR`、`INTERNAL_ERROR`。`DependencyError` / `CapabilityUnavailableError` 按源码和执行状态映射，业务规则用 `BusinessError`；未预期异常固定通用提示，不回显异常文本。阶段须区分严格输入、SDK 入参、业务执行和输出校验，不能仅凭 `ValidationError` 判为参数错误。

`OutputPolicy.apply(result, context)` 只能收窄同一公开模型，不能改 `result_meta` 或增加字段。`OutputContext` 仅含 `tool_name`、`request_id` 与可信授权边界提供的 `scope`（`app.core.request_context.result_scope`，默认 None）；缺少可信依据时受限策略必须拒绝。日志侧对 SDK 可能带载荷的 warning/error 与非法信封错误做记录级清洗；完整规则、公共码表和设备 1.3 迁移见[工具结果、错误与数据量控制](results.md)。

## 调用观测边界

工具通过 app.extensions.current_call_context() 读取当前调用标识。SDK 分派、授权快照与最终结果统计由框架统一记录，业务不得把原始身份、正文或任意标签附加到事件。受信下游双重开关和凭据迁移见[调用审计与运行监控](observability.md)。
