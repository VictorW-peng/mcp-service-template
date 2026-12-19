# MCP-03 业务系统接入与资源管理 设计

规格：[spec.md](spec.md) · 基线：`feature/mcp-02-tool-contract` @ `9cccb5b` · 设计日期：2026-12-19

本文件是实施设计。行为和范围以规格的 **Implementation Decisions**（D01–D10）与 **Out of Scope** 为准。下文的文件清单、接口和验证步骤是计划，尚未实施。用户故事编号对应规格的 **User Stories**。

## 模块与接口

### 现状与约束核对

| 当前依据 | 需要补齐的地方 | 设计落点 |
|---|---|---|
| [领域词表](../../CONTEXT.md)、[ADR-0002](../../docs/adr/0002-current-project-as-mcp-base.md)、[ADR-0004](../../docs/adr/0004-template-ships-no-business-modules.md) | 设备工具进入默认装配会改变模板身份和工具清单 | 模板只增加公共执行能力。设备源码、专测和验收入口放在根级 `examples/equipment/`，只在独立副本启用 |
| [ADR-0001](../../docs/adr/0001-nacos-python-sdk-over-wrapper.md)、[ADR-0003](../../docs/adr/0003-degrade-when-registration-fails.md) | 可选业务资源失败与 Nacos 注册失败采用不同就绪语义 | 保留官方 SDK、原注册路径和 `NACOS_REQUIRED` 行为。业务模块不感知注册中心 |
| [MCP-01 设计](../mcp-01-module-assembly/design.md)、[模块指南](../../docs/structure.md) | 资源注册阶段尚无执行策略和可信环境，共享配置缺少装配入口 | 扩展现有上下文和可选共享声明，仍由 `AppResources` 管理生命周期 |
| [MCP-02 规格](../mcp-02-tool-contract/spec.md) | 仅声明两个参数无法保证 SDK 拒绝原始多余字段 | 严格校验仅对显式选择的工具启用，同步更新公开 Schema。保留默认快照和已有错误语义 |
| 现有 `lifespan` 在退出会话后才关闭资源，Windows Job 约 4 秒后可能强制终止 | 无法保证应用获得默认 15 秒等待窗口 | 会话退出前先停止准入并等待，协调进程内外等待时间，保留身份核验与超时诊断 |

本轮未发现需要推翻 ADR 的分歧。沿用单进程、唯一入口 `src/app/main.py`、默认端口 18082 和 `/mcp`。不迁移目录，不引入独立启动器、依赖清单、常驻模拟上游或数据库驱动。保留 `uv.lock` 锁定的官方 FastMCP v1、httpx 及现有验证入口。

### 目标目录与依赖方向

| 位置 | 改动与职责 |
|---|---|
| `src/app/core/execution/{__init__,policy,errors}.py` | 新增不可变策略、硬上限与错误类型。只依赖基础类型，不读取环境 |
| `src/app/core/execution/{runner,blocking}.py` | 新增调用预算、资源级准入、排队、取消和受限同步执行。线程实际完成的跟踪集中在 blocking |
| `src/app/core/execution/{http,query}.py` | 新增 HTTP 客户端与查询限制。HTTP 复用 runner，query 只处理限额与完整性，不认识表、设备或业务 SQL |
| `src/app/core/{config,environment}.py`、三份标准配置 | 同步 Settings、离线键清单、默认值与中文注释 |
| `src/app/core/{application,modules,resources}.py` | 从已解析配置生成策略，注入环境、共享和模块配置，协调停止准入、等待与释放 |
| `src/app/core/tools.py`、`src/app/extensions.py` | 严格工具的原始输入校验与公开 Schema，导出业务可用接口 |
| `examples/equipment/` | 新增 `README.md`、`verify.py` 和下文镜像目录。说明启用、配置片段、工具契约、四种数据源、验证与真实接入前提 |
| `tests/`、`docs/structure.md`、`docs/onboarding.md`、`docs/guide.md` | 公共回归、业务接入说明、默认与设备验收入口。根测试不导入设备实现 |
| `windows/{project.ps1,common.ps1,worker.ps1,process-job.cs}` | 按需传递和协调停止预算。保留原 PowerShell 入口、Job Object 和归属核验 |

设备示例内部与派生工程相对路径一致。

```text
examples/equipment/
├── README.md
├── verify.py
├── src/app/modules/
│   ├── application.py
│   └── equipment/
│       ├── __init__.py
│       ├── module.py       # ModuleDefinition
│       ├── config.py       # EquipmentSettings
│       ├── resources.py    # 选择适配器、校验模式并声明资源工厂
│       ├── mcp.py          # 两个只读工具和公开错误转换
│       ├── schemas.py      # 工具模型与内部查询结果
│       ├── service.py      # 范围、归属、限额、公开字段
│       ├── gateway.py      # EquipmentGateway 接口
│       ├── errors.py       # 设备业务异常
│       ├── adapters/{__init__,http,async_sdk,sync_sdk,query}.py
│       └── mock/{__init__,data,transport,sdk}.py
└── tests/
    ├── equipment/{test_service,test_adapters,test_resources,test_protocol}.py
    └── contracts/equipment-tools.json
```

业务模块只从 `app.extensions` 获取模板能力。`mcp.py → EquipmentService → EquipmentGateway`，只有装配代码选择适配器。四种实现通过同一数据访问接口替换，真实协议解析集中在适配器。`core` 不导入具体业务，延续 `create_app` 已有的默认清单加载方式。公共模块不引用 `examples`、Agent 或 Nacos 业务配置。保留 `modules/demo/`、默认 `modules/application.py`、入口鉴权、Host/Origin 防护、日志与 Nacos 的现有职责。

### 公开接口与兼容性

从 `app.extensions` 追加导出 `ExecutionPolicy`、`CallRunner`、`HttpClient`、`BlockingExecutor`、`QueryLimits`、`DependencyError`、`DependencyErrorCode`、`ExecutionState`。保留所有既有导出。业务通过以下接口使用执行能力，内部队列、时钟和线程完成回调不进入业务接口。

| 接口 | 调用约定 |
|---|---|
| `ExecutionPolicy.with_overrides(**values)` | 仅接受已声明的可覆盖字段。忽略表示继承的 None，拒绝未知字段、非法数值和越界值。完整校验后返回新对象 |
| `CallRunner.run_async(operation)` | 接收零参数异步工厂，获得名额后才创建并等待操作。返回业务结果或抛出分类异常 |
| `CallRunner.run_blocking(operation)` | 接收零参数同步函数，获得名额后交给同资源的 BlockingExecutor。取消或等待超时只结束当前等待 |
| `BlockingExecutor` | 受管理的受限线程执行器。向 runner 提供真实工作完成信号，业务路径通过 runner 提交，不额外绕过排队 |
| `HttpClient.start()/close()` | 由资源注册机制调用。构建时注入基础地址、策略、服务端鉴权与可替换传输，不在每次调用中创建连接池 |
| `HttpClient.request(method, path, *, params, json, headers)` | 异步返回经检查、可读且有界的 `httpx.Response`。提供 `get/post` 便捷方法，选项按白名单开放，禁止任意透传底层参数 |
| `QueryLimits(max_rows, overflow_mode)` | 校验请求上限，按 `truncate` 或 `reject` 处理结果。业务模块提供固定查询、字段投影及可靠的剩余记录证据 |

**装配兼容**。`create_app` 从 `resolved` 生成一次默认策略，向 `assemble` 追加可选关键字参数。新增字段放在现有参数之后并提供兼容默认值，原位置参数调用继续可用。`ModuleContext.execution` 和 `ResourceRegistry.execution` 取同一默认策略。`registry.environment` 来自 `resolved.app_env`，不由模块二次读取环境。`register_resources(registry, settings)`、`register_tools(tools, context)` 不变。

**共享资源**。在 `BusinessApp` 现有字段之后增加可选 `shared_settings_type`。未声明时仍调用 `register_shared_resources(registry)`，已声明时由 `read_settings` 按 `SHARED_` 前缀加载并调用 `register_shared_resources(registry, settings)`。禁止根据回调参数个数猜测，已有 `tests/support/warehouse.py` 回调含可选的第二参数。`configuration_keys` 同时检查共享字段、保留前缀、别名和完整键冲突。没有共享配置声明的工程无需添加任何共享变量。

**严格输入**。`ToolRegistry.tool` 增加默认关闭的 `strict_input` 注册选项，由模板消费，不传给不认识该参数的 SDK。严格工具在注册时保存公开工具名与允许的顶层字段，并将公开 `inputSchema.additionalProperties` 设为 false。字段来源统一使用该工具的公开输入定义，绝不靠工具名硬编码。`ServiceMCP.call_tool` 在 SDK 预处理前检查原始参数对象和额外键，两个设备字段还要执行原始字符串类型检查。缺字段、空白与模型约束由同源校验处理。只返回安全参数错误，不回显键值。通过真实 `tools/list`、`tools/call` 和快照验证，不全局改变 Pydantic 或 FastMCP 默认行为。

### 设备业务接口

```python
class EquipmentGateway(Protocol):
    async def get_status(self, workshop_id: str, device_id: str) -> DeviceStatus: ...
    async def get_alarms(self, workshop_id: str, device_id: str, limit: int) -> AlarmPage: ...
```

`EquipmentService` 接收延迟取得 Gateway 的 provider 和查询限制，检查对象范围后才获取资源。内部 `limit` 指最多交付给业务的记录数，探测额外一条由适配器处理。所有适配器返回同类型，仅读取范围内必要信息。资源工厂为选中实现组装受管理客户端及其适配器，生命周期由 `AppResources` 驱动。若使用已登记的共享客户端，适配器只持有其 provider，不重复创建或关闭它。

## 数据结构

### 配置与策略

字段按小写名称映射到 `Settings`，同步 `src/app/core/environment.py` 的 `FRAMEWORK_KEYS`。`.env.local`、`.env.test`、`.env.production` 键一致，每项前一行含中文用途、单位和敏感性。下表均为非敏感的公共设置。最后一项属于应用关闭策略，不允许业务模块单独延长。

| 环境变量 | 默认值 | 单位与约束 |
|---|---:|---|
| `MCP_DEPENDENCY_TIMEOUT_SECONDS` | 10 | 秒，正数，最多 60 |
| `MCP_HTTP_CONNECT_TIMEOUT_SECONDS` | 3 | 秒，正数，执行时取剩余预算与此值的较小者 |
| `MCP_HTTP_READ_TIMEOUT_SECONDS` | 8 | 秒，正数，受同一总时限约束 |
| `MCP_HTTP_MAX_CONCURRENCY` | 20 | 每个 HTTP 资源的并发数，1–100 |
| `MCP_ASYNC_MAX_CONCURRENCY` | 20 | 每个异步 SDK 或异步查询资源的并发数，1–100 |
| `MCP_BLOCKING_MAX_WORKERS` | 4 | 每个阻塞执行器的线程数，1–32 |
| `MCP_QUEUE_MAX_SIZE` | 20 | 每个资源允许等待的请求数，非负，0 表示无空位时立即拒绝 |
| `MCP_QUEUE_TIMEOUT_MS` | 500 | 毫秒，非负，0 表示不等待 |
| `MCP_QUERY_MAX_ROWS` | 100 | 条，1–1000 |
| `MCP_HTTP_MAX_RESPONSE_BYTES` | 2097152 | 解压后字节，1–10485760 |
| `MCP_SHUTDOWN_TIMEOUT_SECONDS` | 15 | 秒，正数，所有业务资源共用 |

时间值必须有限。公共默认值、显式资源覆盖和模块覆盖在使用前校验，越界直接报错。共享资源由资源声明者确定唯一额度，消费模块可以缩短自己的等待预算，不能扩大或复制共享额度。Agent 的 `MCP_CALL_TIMEOUT_SECONDS` 默认 20 秒，覆盖建连、列举和调用。服务端不用该同名键。调大业务预算时需在配套环境中预留传输与转换时间。

设备模块声明以下短字段。只在派生副本中合并三环境配置片段，示例不分发整份根配置。

| 键 | 类型和默认值 | 启用规则 |
|---|---|---|
| `EQUIPMENT_SOURCE` | 枚举，默认 `http` | `http / async_sdk / sync_sdk / query`，变更后重启 |
| `EQUIPMENT_HTTP_MOCK_ENABLED` | 布尔，模型默认 false | 仅示例 local 标准配置显式 true，其他两份 false |
| `EQUIPMENT_BASE_URL` | 可空地址 | 真实 HTTP 模式必填，标准文件留空，实际值外部注入 |
| `EQUIPMENT_API_TOKEN` | 可空 SecretStr，敏感 | 真实 HTTP 示例需要服务端凭据，标准文件留空，不复用 MCP 入口 Token |
| `EQUIPMENT_TIMEOUT_SECONDS` | 可空正数，秒 | 空则继承业务总时限，最多 60 |
| `EQUIPMENT_MAX_ROWS` | 可空整数，条 | 空则继承查询上限，1–1000 |

共享配置由业务声明，例如 `tem_base_url`、`tem_api_token` 映射到 `SHARED_TEM_BASE_URL`、`SHARED_TEM_API_TOKEN`。真实地址及凭据只从进程环境或被忽略的 `.env.<env>.local` 注入。保留标准文件的离线可解析性。装配时再根据实际模式校验必需值，禁止将错误降级为可选资源不可用。

### 工具契约和内部数据

| 项目 | 约定 |
|---|---|
| 共用输入 | 顶层必填 `workshop_id`、`device_id`，严格非空字符串，去除首尾空白后不得为空。只允许 W01/A08 和 W01/B09 两个组合。无分页、地址、凭据或查询表达式参数 |
| `status` | 输出具名 `DeviceStatus`，返回相同的两个设备标识及非空字符串 `status`。Agent 预查从 `structuredContent.status` 读取 |
| `alarms` | 输出具名 `AlarmResult`，`items` 为公开告警数组，`count = len(items)`，`truncated` 表示还有未交付的记录。使用截断策略 |
| `Alarm` | `alarm_code`、`level`、`message` 为字符串，`occurred_at` 为有时区的真实事件时间，序列化为 ISO 8601。无内部维护字段 |
| `AlarmPage` | 业务内部的 `items` 与 `has_more`。源记录中的归属和稳定排序键在校验后移除，禁止将原始响应直接传给 MCP |

两个工具显式注册 `ToolMetadata(read_only=True)`、结构化输出和严格输入，按 MCP-02 描述用途、对象、边界、单位和动态限额。元数据在四种模式间保持一致，外部系统访问按工具可接入外部数据这一能力声明。服务端不通过隐藏工具实现 Agent 权限。Agent 的获准工具为 status 和 alarms，模型只获准 alarms。

```json
{
  "items": [
    {"alarm_code":"TEMP_001","level":"high","message":"主轴温度超过设定阈值","occurred_at":"2026-12-18T09:30:00+08:00"}
  ],
  "count": 1,
  "truncated": false
}
```

上例展示单条告警的结构。离线固定样例中 W01/A08 返回“主轴温度异常”和多条关联告警，W01/B09 返回“正常运行”和 `{"items":[],"count":0,"truncated":false}`。超限、异常及错归属记录只由专测注入。模拟数据放在 `mock/data.py`，便于现有构建白名单包含启用后的本地样例。无新增数据库表或数据迁移。

### 异常与状态

`DependencyError` 保存 `code: DependencyErrorCode`、`execution_state: ExecutionState` 和安全的 `public_message`。状态描述本次 MCP 对上游的调用，不能推断 Agent 自身是否已发出请求。按证据确定状态，错误分类与状态不作一一绑定。

| 条件 | 分类 | 状态与反馈 |
|---|---|---|
| 停用、启动失败、尚未就绪 | 复用 `CapabilityDisabledError / CapabilityStartupError / CapabilityNotReadyError` | 未发出时为 `NOT_SENT`，保留资源异常层次 |
| 范围拒绝、准入失败 | `QUERY_SCOPE_DENIED / CONCURRENCY_EXCEEDED` | 首次发送前 `NOT_SENT`，不泄露范围外对象是否存在 |
| 连接建立失败 | `DEPENDENCY_CONNECTION_FAILED` | 仅能证明未发送时为 `NOT_SENT` |
| 上游明确拒绝执行 | `DEPENDENCY_REJECTED` | `REJECTED`，由业务协议确认 |
| 总预算或传输超时、上游不可用 | `DEPENDENCY_TIMEOUT / DEPENDENCY_UNAVAILABLE` | 未发送时 `NOT_SENT`，可能已执行且无结论时 `UNKNOWN` |
| 解压后超限、结构损坏、归属错误 | `RESPONSE_TOO_LARGE / DEPENDENCY_INVALID_RESPONSE` | 无确证时 `UNKNOWN`，禁止输出未校验数据 |
| 条数超限且要求完整 | `QUERY_LIMIT_EXCEEDED` | 前置检查为 `NOT_SENT`，上游已确认完成、仅本地拒绝结果时为 `COMPLETED` |

成功操作为 `COMPLETED`。HTTP 状态码本身不能证明上游执行结果。适配器先将响应模型的 ValidationError 转为依赖错误，避免 `ServiceMCP` 将其当成输入错误。工具层借 `PublicToolError` 输出稳定标识和安全文案，结果未知时明确“无法确认上游执行结果”。取消继续传播。禁止直接输出异常字符串、载荷、凭据和签名 URL。Agent 目前可能合并工具错误，跨端识别留给 MCP-04 与 JOINT-01。

## 关键流程

### 启动、运行与关闭

1. **装配**。先校验公共、共享和模块配置及键冲突。用 `registry.environment` 判断模式，禁止仅凭 `BUILD_ENV` 或单一 HTTP 开关放行。当前两个 SDK 和 query 都是模拟实现，在 test/production 一律拒绝。真实 HTTP 缺少必要配置或选择了不存在的真实实现同样拒绝。校验先于可选资源工厂，不创建未选中的客户端，也不在失败时回退。
2. **注册**。先共享后私有，名称遵循 `shared.<name>` 与 `equipment.<name>`。沿用模块显式 `shared_resources` 声明。装配工具时调用 `context.resources.provider(name)` 获取延迟取值函数。仅实际执行时获取已就绪实例。停用不构造，必需资源失败回滚，显式可选资源初始化失败只隔离相关能力。就绪表示本地初始化完成，不对每个上游进行可用性担保。
3. **调用**。入口鉴权后校验原始字段、工具模型和设备范围。业务查询入口建立一次单调时钟截止时间，覆盖资源获取、排队、上游访问、跨页读取与转换。建议由 runner 提供可嵌套的预算作用域，内部用任务局部上下文传递绝对截止时间，退出时恢复；没有外层预算的单次调用自行建立。内层只能缩短，不能续期。预算作用域不占并发名额。仅实际拥有 I/O 的 runner 准入一次，避免 HTTP 外层重复限流。
4. **准入**。每资源保存独立的运行额度和有界等待队列。同一共享实例只有一组计数。空位立即执行，队满立即拒绝，否则等待至排队截止和总截止的较早者。排队窗口先耗尽报告并发超限，总预算先耗尽报告依赖超时。取消、超时与获得名额竞争时只归还一次，未开始的操作不能被发送。下一页沿用剩余预算，超时不重放。
5. **执行**。异步 SDK 直接等待。阻塞任务在取得可用工作线程额度后才提交，防止线程池内部积累无界任务。实际工作完成由底层 concurrent future 通知，不能根据外层等待协程是否完成来释放额度。超时或取消时，能取消未运行任务则取消，已经运行的只停止等待，保留客户端与名额，实际结束时接收异常、丢弃迟到结果并且只释放一次。同步 SDK 自身也应配置底层超时。轻量本地算法沿用 sum_numbers 示例，无需创建线程。
6. **停止**。在 `core/application.py` 的 lifespan 中，设 `ready=False` 后、退出 `mcp.session_manager.run()` 前统一停止业务准入，清理排队请求，按同一绝对截止时间等待所有在途操作。预算耗尽时取消可取消的异步工作。退出会话后通过 `AppResources.close()` 逆序释放，单项失败继续清理。不要给整个逆序关闭过程外包一次超时而跳过后续资源。
7. **延迟释放**。资源关闭时先撤销获取权限。阻塞资源维护在途计数和关闭标志，停止后拒绝新任务，最后一个真实任务完成再执行一次安全关闭。不能在事件循环上阻塞等待线程池退出，也不能依赖已关闭的事件循环处理迟到异常。若同步 SDK 需要特定关闭线程，由适配器提供相应的同步清理路径。进程被强制终止或 SDK 永不返回时无法承诺正常清理。

### HTTP 与受控查询

- 客户端构造时固定服务端基础地址和认证方式，业务适配器只传固定相对路径、绑定参数和获准选项。校验合成后的目标与配置同源，拒绝完整外部地址、协议相对地址、Host/凭据覆盖和自动跨目标跳转。默认关闭重定向和自动重试，模拟模式不连接真实网络。
- 使用流式上下文，在读取前检查可用长度信息，实际按解压后的字节数限额。对压缩响应限制单步解压产量和累计大小，不支持的编码安全失败。任何失败、取消或超限都关闭响应。成功后返回内容已缓冲且可读的有界 `httpx.Response`，避免保留与已解码内容冲突的编码或长度头。传输问题由公共客户端分类，业务拒绝、JSON、字段及归属由适配器判断。
- 固定查询只接受绑定的车间、设备和内部限额。按事件时间倒序及稳定唯一键排序，按复合设备标识过滤，限制源端字段和读取行数。四种适配器同样复核响应归属和状态非空。只保留公开模型所需字段，内部维护字段不得进入文本或结构化通道。
- 取 `N` 为有效交付上限。优先读取可信的 `has_more` 或游标，否则最多额外探测一条用于判断，任何情况下对外交付不超过 N。恰好 N 条且已到末尾不标截断。N+1 条按策略截断或拒绝，拒绝重复游标和无法确定完整性的错误页。多页中途失败返回依赖错误。内部查询显式要求超过允许上限时，在发出请求前拒绝。禁用任意 SQL 和模型自选分页。

### 跨平台等待窗口

Linux 继续使用 `start.sh / stop.sh` 的进程组与 PID 身份核验，保留超时后的诊断记录。现有 Linux 外层等待约 30 秒，Windows 的 `process-job.cs` 在控制信号后约 4 秒可能终止 Job，`common.ps1` 外层约 25 秒。Uvicorn 会先处理连接和任务，再发起 lifespan 关闭。因此 15 秒从业务停止准入开始计，不能解读为信号到进程退出的保证。

Windows 使用启动时解析的有效预算，传给受管 worker 与 Job 等待逻辑，控制器读取同一启动记录。内层预留 ASGI 收尾、业务等待和退出余量，外层还要覆盖终止后的回收与轮询。保持旧记录可识别、原有 CTRL_BREAK 尝试、Job 归属和有限兜底。避免仅延长外层而仍在内层提前终止。对两个平台实测慢请求、线程晚结束和超时诊断；如 ASGI 自身等待需设界限，沿用原入口传递相应选项。不能以扩大等待时间替代进程身份检查。

### 派生、版本与迁移

1. 按[派生与注册指南](../../docs/onboarding.md)在独立副本记录来源提交，保留 `template.json`、根依赖及锁。用 `scripts/template.py init equipment 1.0.0` 初始化示例工程并 `check`。`application.json` 的软件版本决定制品身份。
2. 将 `examples/equipment/` 下的 `src/`、`tests/` 合并到副本对应目录。新副本用示例清单显式组合 equipment。已定制工程只合并必要导入与声明。移除副本中的 demo 源码、专测、demo 快照断言与快照、三份配置的 demo 项及注释。保留通用快照脚本和独立于 demo 的验证能力。
3. 合并设备配置片段，三份 `APP_SERVICE_NAME=equipment` 和 `APP_SERVICE_VERSION=1.2` 一致。保留软件版本 1.0.0，工具契约后续改变须提升定义版本并显式更新快照。示例的 1.2 用于独立验收，不能覆盖注册中心同版本的不同契约。默认模板的 0.2.0 仅沿用 MCP-02 未发布基线，实际发布前仍遵守其版本要求。
4. local 关闭 Nacos，显式选择模拟源。静态直连的 `equipment` 条目填运行端点 URL、`transport=streamable_http`、`tools=[status, alarms]`、`modelTools=[alarms]` 及必要的凭据引用，**不填 version**。注册发现时才按服务名和精确定义版本 1.2 绑定。无需改 Agent 代码。
5. 执行独立验收。根 `examples/` 不在 `scripts/build_artifact.py` 的白名单内。启用后复制到 `src/` 的模拟代码会随源码入包，运行时仍以有效环境阻止非本地模拟。测试、示例验证入口、真实 dotenv、虚拟环境、运行记录和 `.scratch/` 均不得入包。已有派生工程引入公共能力时补齐三份标准配置，无须启用设备模块。

### 实施顺序

每项同时交付对应自动化测试。每阶段保留默认模板回归。以下为工作分解，不代替独立实施议题。

| 阶段 | 任务 | 前置 | 实施与阶段出口 |
|---|---|---|---|
| 一 | 03-A 策略与异常 | MCP-01 | 不可变策略、硬上限、状态和异常可独立验证 |
| 一 | 03-B 配置与资源 | A | 装配与键集合一致，私有、共享及旧回调兼容 |
| 二 | 03-C 统一执行 | A | 单一预算、独立额度、排队取消与关闭协调，装配联验时接入 B |
| 二 | 03-D HTTP | B、C | 客户端复用、传输注入、目标及响应限制 |
| 二 | 03-E 阻塞隔离 | C | 真实完成后归还名额，跨平台等待与延迟释放 |
| 二 | 03-F 查询 | A | 受控分页、范围及完整性判定 |
| 三 | 03-G 设备示例 | B 至 F、MCP-02 | 严格工具注册、四适配器、配套契约与负向测试 |
| 四 | 03-H 交付 | G | 独立派生、协议、快照、构建、解包及文档验收 |

## 测试设计

### 测试接缝与实施约束

优先复用 `tests/conftest.py` 的 `mcp_client` 和 `tests/support/protocol.py` 的 `running_server / client_session / forbid_nacos`。通过真实 ASGI 挂载和官方客户端观察结果。只在外部依赖处切换可控适配器。对协议层不可见的预算、资源额度和延迟释放，使用公开执行接口、事件屏障、可计数的客户端与线程完成信号验证。跨线程使用线程安全信号，测试结束释放阻塞点，不靠固定 sleep 判断先后。

公共测试新增 `tests/test_{execution_policy,call_runner,http_client,blocking_executor,query_limits,shared_settings}.py`，并扩展现有配置、模块、资源和工具元数据测试。设备专测只从示例复制到副本。隔离 `EQUIPMENT_`、`SHARED_` 及现有框架、示例前缀和本机 dotenv，禁用真实 Nacos。用 MockTransport 验证协议构造与错误，临时回环上游验证实际连接复用与读超时，不能由模拟传输推断网络行为。

内部约束单独检查。沿用 `tests/test_modules.py` 的导入隔离思路，检查公共模块不导入设备实现，业务只使用公开扩展入口。删除根示例后默认验证仍通过。对照 `FRAMEWORK_KEYS`、Settings、共享和模块字段及三份标准文件。检查锁文件、默认工具快照和运行包白名单，无新增业务入口、独立依赖管理或真实秘密。

### 验收矩阵

故事列对应规格的 User Stories，决策列对应 Implementation Decisions。各行是待执行的预期结果。

| 编号 | 故事 | 决策 | 验证入口与通过条件 |
|---|---|---|---|
| T01 | 1、3 | D01 | 默认模板无外部配置即可启动。移除根示例后默认工具、公开导入和打包仍正常 |
| T02 | 1、2 | D01 | 默认 0.2.0 快照逐字段一致，echo 和 sum_numbers 输入、结果及错误行为不变 |
| T03 | 2、3 | D02 | 旧位置参数及单参数共享注册仍可用，含可选第二参数的旧回调不被误注入 |
| T04 | 5、6、7、8 | D02、D03 | 三环境配置齐全，共享前缀、覆盖、空值继承、冲突、非有限数和硬上限逐项验证 |
| T05 | 10 | D04 | 同一应用多请求复用客户端，本地可保持连接的回环上游观察连接复用，关闭后不可再获取 |
| T06 | 4、9 | D02 | 未声明共享资源、跨模块私有取用装配失败，停用或未就绪时不发请求 |
| T07 | 5、15 | D02、D03 | 两模块共用同一上游只计一组额度，另一资源仍可执行 |
| T08 | 9 | D02 | 必需工厂或 start 失败阻止启动，部分初始化资源及已启动资源安全回收 |
| T09 | 9 | D02 | 可选启动失败仅相关工具失败，其他资源正常时 readiness 可为 200，Nacos 既有降级行为不变 |
| T10 | 14 | D03 | 排队、连接、读取和第二页共用截止时间，耗尽后不再发送。真实读取超时单独覆盖 |
| T11 | 15 | D03 | 队满立即拒绝，排队超时未发送，取消与授予名额竞争后容量准确恢复 |
| T12 | 12、13 | D04 | 异步 SDK 可等待，同步 SDK 被阻塞时轻量工具仍先完成 |
| T13 | 16、27 | D04、D09 | 超时或取消后后台线程占位，结束后仅归还一次，迟到异常被接收，资源不提前关闭 |
| T14 | 17 | D03、D06 | 上游计数证明不重放。覆盖未发送、明确拒绝、已完成和发后未知 |
| T15 | 11 | D04 | 正好达限成功，超出一字节、无长度头、压缩超限均安全停止读取并关闭 |
| T16 | 12、13、21 | D08 | 四种配置分别重启，只构造选中项。同一输入的契约和结果一致 |
| T17 | 22 | D07 | A08 的 structuredContent.status 去空白后非空，车间和设备一致 |
| T18 | 19、23 | D05、D07 | B09 无告警返回空数组、0 和 false，A08 只含公开告警字段 |
| T19 | 19 | D05 | 恰好 N 条且无后续页时 count=N 且未截断 |
| T20 | 18、19、20 | D05 | N+1 条分别截断或拒绝。核对固定查询、参数绑定、稳定排序、有限取数、重复游标及中途失败 |
| T21 | 18、24 | D05、D08 | 范围外复合设备标识被拒，调用计数为零，不返回空集冒充成功 |
| T22 | 24 | D05、D07 | 状态或任一告警属于其他设备时拒绝整次错误结果 |
| T23 | 26 | D06 | 非法 JSON、空状态和缺必要字段均为上游响应错误，无调用方参数误报 |
| T24 | 24 | D07 | 缺字段、非字符串、空白、多余 page、limit、url 或 sql 被拒，公开 Schema 禁止额外字段，demo 不受影响 |
| T25 | 8、25 | D02、D08 | 非 local 四种模拟均在装配时拒绝，缺少真实配置也不得降级或回退 |
| T26 | 6、10 | D04 | 相对受控请求成功，外部目标、Host/凭据改写和重定向不能导致越界请求 |
| T27 | 6、23、26 | D06、D07 | 注入敏感标记，检查日志、异常、文本和结构化通道均不含隐私字段或原始载荷 |
| T28 | 22、23、29 | D07、D10 | 官方客户端 initialize、tools/list、tools/call，验证服务名、两工具、Schema、只读属性、正常与错误响应 |
| T29 | 29 | D01 | 实际 /mcp 入口有凭据成功，错误及缺失凭据失败，Host/Origin 回归通过 |
| T30 | 16、27 | D09 | 关闭拒绝新请求、排队不发送，多资源共用等待预算，逆序释放且单项失败不阻断 |
| T31 | 27、28 | D09 | Linux 与 Windows 各自验证正常、超过旧 4 秒窗口及超时场景。核对身份不符拒绝操作和有限退出诊断 |
| T32 | 1、2、30 | D01、D10 | 原双模块、单模块、构建和解包验收独立通过 |
| T33 | 21、29、30 | D07、D08、D10 | 派生副本完成 init/check、设备启用、四模式专测和独立快照只读比对 |
| T34 | 6、30 | D10 | 校验制品与清单、禁入文件及解包源码路径，官方客户端再次直连并调用设备工具 |

### 验收入口与证据

1. 根目录执行 `bash ./verify.sh`、`.venv/bin/python scripts/contract_snapshot.py` 和 `.venv/bin/python scripts/verify_derivation.py`。Windows 使用对应 PowerShell 入口和 `.venv-windows` 解释器。前两项不替代独立派生验收。
2. 计划新增 `.venv/bin/python examples/equipment/verify.py`。从发布白名单和通用测试构造临时副本，显式复制示例，按上文迁移，重复 `scripts/template.py check`，验证四种 local 模式。默认 pytest 和 Ruff 不扫描根示例，复制后通过副本的验证入口执行，并单独检查示例验收脚本。
3. 副本执行 `scripts/contract_snapshot.py --snapshot tests/contracts/equipment-tools.json`。与已评审的版本化快照比较，禁止先用 `--write` 覆盖差异。关掉 Nacos，用独立设备探测逻辑检查真实入口。原 `tests/support/probe.py` 与解包断言绑定了 alpha/beta，不复用这些业务断言。
4. 在副本使用 `build.sh local` 或 Windows 对应入口，验证 SHA-256 和包内清单。解包后从外部运行探测，确认导入位置属于解包目录。保留测试、快照差异、平台及停服观测记录。真实 Agent、Nacos、真实模型和生产业务数据不计入此轮通过证据。

## 待确认问题

影响实现方向的决策均已明确。平台实测需在 03-E、03-H 记录 Windows 和 Linux 的有效等待窗口及退出余量，不能把应用预算当作实测值。真实上游协议、凭据和授权方案由派生工程接入时确定，不阻塞本地示例。

正式评审人、评审结论、工时：待填。尚未进行 MCP-03 实施验收。

## 修订记录

| 日期 | 改动 | 原因 |
|---|---|---|
| 2026-12-19 | 建立 MCP-03 初版设计，纳入 48 项决策、8 项任务及 34 项验收 | 在 MCP-01/02 基础上交付可替换的业务接入示例，保持默认模板兼容 |
