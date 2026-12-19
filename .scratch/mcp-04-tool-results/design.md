# MCP-04 工具结果、错误与数据量控制 设计

规格见 [spec.md](spec.md)。讨论基线为 `fdffd0e`，交付前核对基线为 `feature/mcp-03-business-integration` @ `3dba42a`，日期为 2026-12-19。本文是已经实施的设计：实施见 `feature/mcp-04-tool-results`，评审与验收记录见 [review.md](review.md) 与 [evidence-external-client.md](evidence-external-client.md)。规格中的 **User Stories** 以数字引用，**Implementation Decisions** 以 D01–D10 引用。Q01–Q87 对应已确认的设计讨论，T01–T54 是验收场景。

## 模块与接口

### 依据与差异核对

| 依据 | 现状、遗漏或冲突 | 实施处理 |
|---|---|---|
| [领域词表](../../CONTEXT.md)、[ADR-0002](../../docs/adr/0002-current-project-as-mcp-base.md)、[ADR-0004](../../docs/adr/0004-template-ships-no-business-modules.md) | 默认装配设备工具会改变模板工具清单 | 保留单进程、唯一入口 `src/app/main.py`、默认 18082 和 `/mcp`。设备只在派生副本中启用 |
| [ADR-0001](../../docs/adr/0001-nacos-python-sdk-over-wrapper.md)、[ADR-0003](../../docs/adr/0003-degrade-when-registration-fails.md) | 错误分类若侵入注册会混淆就绪与工具可用性 | 维持官方 SDK、Nacos 对账和 `NACOS_REQUIRED` 语义。工具处理不改变就绪或注册状态 |
| [MCP-01](../mcp-01-module-assembly/design.md)、[模块指南](../../docs/structure.md) | 仅给 ModuleContext 增加配置无法确保注册的工具遵守限额 | 装配时将有效策略同时传给上下文与注册模块，工具注册时固定上限 |
| [MCP-02](../mcp-02-tool-contract/spec.md)、[契约比较](../../src/app/core/tool_contract.py) | 同版本输入比较无法识别输出、文本及错误变化 | 保留快照格式，设备定义版本升至 1.3，另验调用行为。不得只凭输入相同认定配对成功 |
| [MCP-03 设计](../mcp-03-business-integration/design.md)、[评审记录](../mcp-03-business-integration/review.md) | 讨论后上游拒绝证据、调用预算、受控查询阻塞隔离与延迟关闭已修正 | 从当前分支实现继续，保留 `run_blocking`、`finish_with`、预算收窄和明确拒绝证据。03 的验收记录不能代替 04 验收 |
| [查询限制](../../src/app/core/execution/query.py)、[执行策略](../../src/app/core/execution/policy.py) | QueryLimits 默认 truncate，04 默认拒绝。词表约定模块应收紧限制，既有执行覆盖实现仅检查硬上限 | 新增字节策略逐级收紧。条数复用业务最终有效 QueryLimits，04 不修改既有执行策略的覆盖语义。仅显式传入允许截断的列表策略时启用裁剪 |
| [设备解析](../../examples/equipment/src/app/modules/equipment/adapters/common.py)、[设备模型](../../examples/equipment/src/app/modules/equipment/schemas.py) | DeviceStatus 同时解析上游和公开输出。缺失 has_more 可被当作 false，部分来源还丢弃总数 | 拆出内部状态记录，保留查询证据。不能确认时拒绝结果 |
| [工具入口](../../src/app/core/tools.py)、[安全入口](../../src/app/core/security.py) | 严格输入检查在现有异常转换之外。SDK 会合并校验错误，HTTP 关联值可由调用方提供 | 新工具在调用前建立独立上下文，按阶段分类。HTTP 请求关联与公开标识分开 |
| [设备协议测试](../../examples/equipment/tests/equipment/test_protocol.py)、[验证脚本](../../scripts/verify_nacos.py) | 旧断言要求非空文本和拼接的错误码，脚本打印参数、正文和原始详情 | 为 1.3 更新设备行为断言及安全输出，保留 Demo 文本校验。拒绝仅更新快照来掩盖行为变化 |

没有需要推翻 ADR 的方向分歧。沿用规格 **Out of Scope**。无数据库变更、独立端口、新常驻进程或外部客户端。根依赖、锁和依赖源统一维护，禁止为示例单独安装另一套 SDK。

### 模块分工与依赖方向

以 `src/app/` 为根。公共结果模块通过小接口封装处理顺序、序列化、限额及故障转换。业务只声明公开模型、事实与工具策略。删除公共实现会让这些规则散落到每个工具，因此集中在一个处理器内维护。

| 路径 | 职责和允许依赖 |
|---|---|
| `core/results/models.py` | 来源、元数据、分页与列表类型，校验字段不变量。构造方法读取调用级公开标识和 UTC 时间 |
| `core/results/policy.py` | 不可变 ResultPolicy、ToolResultPolicy 及注册校验。可引用 QueryLimits 和受控回调类型，不读环境 |
| `core/results/errors.py` | 公共错误码、BusinessError、ToolFailure、安全文案与状态映射。复用 DependencyError、ExecutionState。资源错误由工具入口识别后交给映射，避免资源模块反向依赖 |
| `core/results/limits.py` | 结果字节计量、有序前缀选择、完整性重算。只处理已获准的公开值，不访问业务网关 |
| `core/results/output.py` | OutputPolicy、OutputContext、公开结构复核、摘要处理。只接收受限上下文及公开模型 |
| `core/results/processor.py` | 内部 ResultProcessor 组织成功和失败路径，返回已校验的结果或安全失败。调用级数据用局部变量，禁止跨请求缓存载荷 |
| `core/results/__init__.py`、`extensions.py` | 包内整理类型，业务统一从 `app.extensions` 导入下表的 11 个公开对象。内部实现不得经扩展入口循环导入 |
| `core/config.py`、`core/environment.py`、`core/application.py`、`core/modules.py` | 核心键、Settings、策略构造、模块装配和注册注入。保持资源注册回调和已有构造位置兼容 |
| `core/tools.py`、`core/request_context.py` | ToolRegistry 消费新选项，ServiceMCP 适配 SDK、标记调用阶段、处理严格输入和最终响应。公开标识独立于现有 HTTP ContextVar |
| `observability/logging.py`、`scripts/verify_nacos.py` | 核对 SDK 根日志和命名日志，限制错误详情。保留发现、连接和校验退出码 |
| `examples/equipment/` | 设备业务模型、四个适配器、网关、Service、工具注册、独立协议及派生验收。公共模块禁止导入示例 |

依赖方向为业务模块 → `app.extensions` → 模板公开模块。`core/tools` 调用 `core/results`，后者只向已有执行类型及调用上下文取值。`core/execution` 不反向引用结果处理。`results` 不导入工具注册、配置装配、Nacos 或设备模块。只在真实差异处设置接缝，复用业务网关和官方协议接缝，保留可选的输出策略及摘要函数，不引入可任意重排的中间件链。

### 公开接口与约束

| 公开对象 | 调用者需要知道的行为 |
|---|---|
| `ResultSource`、`ResultMeta` | 严格的公开模型，字段见“数据结构”。普通具名结果用 `result_meta: ResultMeta` 组合 |
| `build_result_meta(*, sources, data_time, source_ref=None) -> ResultMeta` | 业务传入事实。框架从本次调用取公开 ID 并生成 UTC 时间。测试通过真实调用或受控上下文供值，禁止信任工具入参中的 ID |
| `ListResult[T]`、`PageInfo`、`TruncationReason` | 按需定义具名列表子类。对外分页工具另外声明 PageInfo，普通设备列表不添加分页字段 |
| `ResultPolicy(max_output_bytes=65536)` | 冻结对象。`with_overrides(*, max_output_bytes=None)` 继承或返回收紧后的副本，非法值装配失败 |
| `ToolResultPolicy(query_limits=None, max_output_bytes=None, output_policy=None, summary_builder=None)` | 冻结的工具级声明，默认不截断、无文本摘要。`query_limits` 复用有效 QueryLimits。`summary_builder` 为同步纯函数，接收最终公开结果只读副本并返回安全短文本 |
| `BusinessError(*, business_code, public_message, execution_state)` | 业务模块显式声明的规则拒绝。只接受审核过的稳定标识和有界文案，保持执行事实 |
| `OutputPolicy.apply(result, context) -> BaseModel`、`OutputContext` | 同步策略只可收窄，返回同一公开模型的新值。上下文只含所需的工具名、公开标识和来自可信端的可见范围。未提供授权证据时受限工具拒绝。不得提供原始请求、凭据或资源句柄 |

`ResultProcessor`、`ToolFailure`、异常映射、截断算法、SDK 转换及调用阶段均为内部实现。业务不构造协议响应。常见调用只需定义具名返回类型，再给现有装饰器传 `result=ToolResultPolicy()`。列表工具传 `result=ToolResultPolicy(query_limits=limits)`，同一 `limits` 还交给业务 Service。原有 `metadata`、`strict_input` 与 `structured_output` 各自独立。已有工具不传 `result` 时原样执行。

### 配置、装配与注册

1. 在 `.env.local`、`.env.test`、`.env.production` 中同时增加以下两行。同步 `Settings.mcp_max_output_bytes`、`core/environment.py` 的 `FRAMEWORK_KEYS` 和配置契约测试。仅新增一个必要的核心环境变量。

   ```dotenv
   # MCP 单次工具成功结果大小上限，单位为字节，非敏感，最大 1048576。
   MCP_MAX_OUTPUT_BYTES=65536
   ```

2. `build_result_policy(settings)` 将启动期已验证的配置转换为冻结策略。字节数为 1 至 1048576 的整数，拒绝布尔值、浮点数、非正及越界值。环境文本须能无损解析为整数。模块如需覆盖，可在对应 ModuleSettings 声明可选 `max_output_bytes`，按模块前缀读取。设备默认继承，不要求新增设备配置键。
3. `create_app` 向 `assemble` 传入独立结果策略。为装配函数、ToolRegistry 构造及 `ModuleContext.results` 提供向后兼容的尾部默认值。应用、模块、工具每级均检查不得放宽。模块覆盖的建议接法是在 ModuleDefinition 末尾增加可选的 `result_max_bytes(settings) -> int | None` 回调，仅在模块显式声明时读取已加载的设置，避免旧模块的同名字段意外生效。装配时以 `with_overrides` 派生，将同一有效对象交给上下文与注册模块。工具注册时固定上限，工具函数无法自行放宽。
4. `ToolRegistry.tool(..., result: ToolResultPolicy | None = None, **options)` 消费模板选项，不传给 `FastMCP.add_tool`。在创建最终可用的注册记录前验证工具名、实际具名返回模型、同步或异步特征、结构化输出、公开嵌套字段及回调适用性。仅启用工具要求 `structured_output=True`。拒绝重复策略、非结构化输出、无模型、开放的额外字段、列表策略用于普通对象、非法限制及不可调用的回调。装配失败不启动半套工具。
5. 工具策略与必要的模型信息按公开名称保存在当前 ServiceMCP 实例。保留已有 ToolMetadata、说明尾注、严格输入和名称冲突检查。避免新增对 SDK 私有注册容器的依赖。以真实 `tools/list` 复核包装前后的参数名、类型、必填性、描述、注解及输出 Schema。

## 数据结构

### 成功值、来源与追溯

按规格 D02、D03 生成具名模型。所有公开对象，包括嵌套条目，采用 `extra="forbid"`。对数组项、别名、自定义序列化和子类额外字段检查实际输出。无受控值类型的任意字典不能直接用于交付。字段说明、单位和业务约束随 `outputSchema` 列举。

| 字段 | 类型和不变量 |
|---|---|
| `result_meta.sources` | 至少一个 ResultSource。`code` 和 `name` 为非空、长度受限的可公开字符串。数据源是业务系统，切换技术适配器无需改变身份。四种模拟模式使用 `equipment_mock`、设备监控模拟系统 |
| `result_meta.data_time` | 必有键且可为 null，仅来自真实业务时间或多来源共同可信快照。时间不明则为 null，不取最新事件、极值或请求时间 |
| `result_meta.generated_at` | 带时区 ISO 8601，模板生成 UTC 时间。同一次裁剪和复核复用已生成值 |
| `result_meta.request_id` | 服务端每次工具调用新建的不透明随机标识，例如 UUID4 的十六进制字符串。成功和失败从同一调用上下文读取 |
| `result_meta.source_ref` | 业务审核的可选标识，未知为 null，禁止内部主键、签名地址和凭据 |
| `items`、`count` | 公开记录的有序列表和本次交付的非负整数数量。`count == len(items)`，不允许静默跳过非法条目 |
| `total` | 可信同条件、同授权范围总数或 null。完整普通列表等于 count。无分页的部分前缀若总数已知，必须大于 count。分页时总数按整个查询范围判断 |
| `truncated`、`truncation_reason` | false 与 null 配对，true 必须有 `row_limit`、`size_limit` 或 `pagination`。不得用截断表示授权失败或上游异常 |
| `page_info` | 仅显式开放外部分页的工具声明。`has_next: bool` 和 `next_cursor: str 或 null`。无下一页则游标为空。无可恢复位置时不提供可用游标，仍需保留部分结果标识 |

**设备 1.3。** `status` 顶层保留 `workshop_id`、`device_id`、非空 `status` 并增加 `result_meta`。`alarms` 返回具名 `AlarmResult(ListResult[Alarm])`。单条 Alarm 严格限于 `alarm_code`、`level`、`message` 和带时区事件时间 `occurred_at`。元数据以对象字段组合。没有额外的 `data`、`success` 或成功码。成功 `content=[]`，明确配置的安全摘要例外。

同一个 `alarms(W01, A08)` 的空集协议样例由测试替身提供。正常固定样例仍为 A08 四条、B09 零条。文档中的动态值只作格式示意。

```json
{
  "isError": false,
  "content": [],
  "structuredContent": {
    "items": [],
    "count": 0,
    "total": 0,
    "truncated": false,
    "truncation_reason": null,
    "result_meta": {
      "sources": [{"code": "equipment_mock", "name": "设备监控模拟系统"}],
      "data_time": null,
      "generated_at": "2026-12-19T12:00:00Z",
      "request_id": "4fd7f98c499b4e6d94acda935b9c8e0c",
      "source_ref": null
    }
  }
}
```

### 错误值及执行证据

内部 ToolFailure 保存公共码、审核后的文案、执行状态、同一次调用的公开 ID 及可选业务码。协议用原生失败标识和单个安全文本块。`_meta` 与成功业务字段 `result_meta` 分开。错误不携带成功 `structuredContent`。协议键 `app/tool_error` 已由锁定 1.30.0 服务端与 2.3.0 客户端实测，读取结果见 [外部客户端证据](evidence-external-client.md)。

```json
{
  "isError": true,
  "content": [{"type": "text", "text": "业务系统响应超时，暂时无法获取查询结果。"}],
  "_meta": {
    "app/tool_error": {
      "code": "DEPENDENCY_TIMEOUT",
      "execution_state": "unknown",
      "request_id": "a03f11ab8b314902aa7963288dbb9231",
      "business_code": null
    }
  }
}
```

| 来源 | 公开码 | 对调用方的安全含义 |
|---|---|---|
| 原始严格输入、已确认的 SDK 输入约束失败 | INVALID_ARGUMENT | 检查已声明字段与公开约束 |
| QUERY_SCOPE_DENIED、本地授权拒绝或可信业务协议明确的权限拒绝 | ACCESS_DENIED | 无权执行该请求，不披露对象是否存在 |
| QUERY_LIMIT_EXCEEDED、上游 RESPONSE_TOO_LARGE | LIMIT_EXCEEDED | 查询或依赖响应超出允许范围 |
| CONCURRENCY_EXCEEDED | CONCURRENCY_EXCEEDED | 当前并发已满 |
| DEPENDENCY_TIMEOUT | DEPENDENCY_TIMEOUT | 依赖响应超时 |
| DEPENDENCY_UNAVAILABLE、DEPENDENCY_CONNECTION_FAILED、CapabilityUnavailableError 及子类 | DEPENDENCY_UNAVAILABLE | 依赖暂不可用，不泄露资源名 |
| DEPENDENCY_REJECTED 且无更具体的授权证据 | DEPENDENCY_REJECTED | 上游明确拒绝 |
| DEPENDENCY_INVALID_RESPONSE、错误归属、无可信分页证据、上游模型非法 | DEPENDENCY_INVALID_RESPONSE | 上游数据无法核实 |
| 最终字节超限且不能合法交付 | OUTPUT_TOO_LARGE | 结果过大 |
| 已声明的 BusinessError | BUSINESS_ERROR | 传递受控 business_code 和安全业务提示 |
| 本地输出模型、策略、序列化或其余未预期失败 | INTERNAL_ERROR | 返回固定通用提示和公开 ID |

复用 `ExecutionState`，不能从上表机械推断。确认尚未发送为 `not_sent`，业务协议确认拒绝为 `rejected`，上游完成但交付失败可为 `completed`，证据不足为 `unknown`。保留已确认的依赖事实。多次访问要考虑之前已执行的操作，末页尚未发送不足以证明全程未发送。HTTP 状态本身不能证明执行情况。调用方到 MCP 的派发状态与 MCP 到上游的执行状态分别记录。未知执行结果需在安全文案中明确提示，不自动重放，不生成通用重试许可。

## 关键流程

### 前置技术验证与 SDK 适配

开发首步使用锁定的 MCP 1.30.0 和独立的 Agent 2.3.0 环境。先用一个具名列表模型及可控异常的测试工具走真实 Streamable HTTP。记录初始化协商、实际列举的输出、空内容数组、失败元数据、输入及输出校验错误。只在证据支持后固化错误键和最终 SDK 返回形式。无配套解释器时可推进无关工作，跨版本结果保持待验证。

当前锁定 SDK 的 `server/fastmcp/tools/base.py` 将输入、业务和结果转换异常统一包装为 ToolError。`utilities/func_metadata.py` 的 `convert_result` 可能先按原始返回值生成临时文本。`server/lowlevel/server.py` 的工具处理路径对字典自动补文本，对二元组执行输出校验，对直接返回的 CallToolResult 提前交付。这些是本次适配需要保护的行为，不能依赖异常文案或修改 SDK。

1. 未启用工具保留原有分支和 PublicToolError。已启用工具在严格输入前设置调用上下文。保留 `core/security.py` 的 HTTP 响应头及现有上游关联。服务端单独生成工具公开标识，用 ContextVar 令牌在 finally 中恢复，不能把外部头当授权、幂等或公开引用。
2. 注册时以轻量包装保留原函数的参数、返回注解、同步或异步特征及元数据。进入业务函数前为输入阶段，进入后为业务阶段，得到业务返回值后为公开输出校验阶段，SDK 返回后为结果处理阶段。包装不在工具上保存本次调用的可变状态。严格输入失败和 SDK 入参失败均进入安全错误转换。仅允许已公开的字段名和约束，未知键、原值和无法确认的详情一律省略。
3. 业务适配器将上游校验失败显式转换成 DependencyError。单凭 ValidationError 或其字符串不能判定为参数错误。业务校验规则通过 BusinessError 表达。新工具不提前将异常拼成文本。旧模块的安全异常兼容路径继续独立。
4. 在 SDK 自动生成文本前，完成归属、必要授权和业务字段选择，构造并复核严格公开模型。SDK 生成的临时文本不得复用、打印或作为摘要输入。公共处理器只允许基于可信上下文进一步收窄。需要动态授权的值在授权前不得进入待交付内容。
5. 成功优先返回 `(content, structured_content)`，无摘要时使用空列表。处理器在交回 SDK 前复核最终序列化值与实际 `tools/list` 声明，防止后续底层失败将校验值写入错误文本。确认自定义序列化、别名、嵌套对象和必需的 null 键在实际传输后仍符合契约。直接依赖 JSON Schema 校验库前核对根依赖声明，禁止依赖未声明的偶然导入。仅发生实际依赖变化时按项目规则更新根锁。
6. 失败在 ServiceMCP 统一构造 `CallToolResult(isError=True, ...)`，避免业务函数将失败对象送入成功模型校验。拒绝原始异常、故障载荷和非法输出回显。保留取消和原生协议异常。测试 SDK 进入工具前、返回后的错误路径，不能假定只捕获 ServiceMCP 内部异常就已覆盖所有错误。

### 完整性与大小处理

1. 业务在获取资源前校验对象范围。授权失败整次拒绝。已授权范围内先校验归属、必要字段、时间、唯一键与顺序，然后计算该范围的统计。OutputPolicy 禁止重新引入静态白名单外字段。可选字段按契约隐藏或置空。必填字段无法合法交付时拒绝。禁止用零填充受限数值或从未授权数据生成总数、来源、游标及摘要。
2. 适配器优先使用可信 `has_more`、稳定游标或同范围可信总数。允许查询 N+1 条探测额外记录，交付不超过 N。只有上游保证按请求完整返回且没有更小隐式页长时，探测不足 N+1 才能证明结束。请求 101 条、上游隐式封顶 50 且无其他证据时拒绝。缺失、互相冲突的分页证据或错误页由适配器判定。重复游标、中途失败均不得交付之前的记录。
3. 业务 Service 与工具注册引用同一个有效 `QueryLimits`，模板最终复核业务转换后的条数。查询默认 100 条，硬上限 1000 条。HTTP 解压后默认 2 MiB，硬上限 10 MiB。两项沿用 MCP-03。内部适配器可为有限取数维护窗口，须传出还有数据的证据，不得替工具决定允许部分交付。上游已截断且要求完整时仍须拒绝。
4. 依据授权后事实冻结可信总数、来源、时间和 ID。若原始完整列表已知有四条，裁成一条后 total 仍为四。已知部分但总数未知则始终为 null。校验 count、total、截断原因的组合。仅显式授权的标准列表可以自动裁剪。普通对象、复杂汇总和要求完整的结果超限时拒绝。
5. 以 SDK 实际交付的成功 CallToolResult 为计量对象。按协议别名、空值规则和紧凑 UTF-8 JSON 计算，确保业务对象中的显式 null 保留。包含 content、structuredContent、isError 和实际附加的 _meta，排除外层 JSON-RPC、HTTP 及网络编码。记录数量、转义、标点和截断原因变化都要计入。
6. 先测量无摘要的完整候选。若需按大小截断，在既有条数上限内按排序保留可容纳的最长完整前缀。可预计算逐项字节数和前缀和，再计入每个候选的列表分隔符及变化的元数据。避免逐条删除并重复序列化全表。只缩短实际交付前缀，重新构造并校验模型。因大小再次缩短时主因更新为 size_limit，否则保留 row_limit 或 pagination。不得把已有部分标志清除。最小完整记录、真实空集的必要元数据或单对象仍超限时返回 OUTPUT_TOO_LARGE。
7. 对分页工具，禁止沿用指向未裁剪整页末尾的游标。只能从实际交付的最后一条之后安全续读，无法重算时不提供可用游标。后续请求重新校验范围，不透传数据库游标、凭据或签名 URL。
8. 冻结结构化结果后只调用一次可选安全摘要。仅摘要导致超限时舍弃摘要，保留业务数据。摘要出错走安全内部失败，禁止回退到原始正文。最后对真实响应重新计量并校验 Schema。失败响应使用独立受限字段和固定兜底消息，极小成功预算不能引起递归失败。

### 设备示例与版本迁移

下表路径相对 `examples/equipment/src/app/modules/equipment/`。实施前阅读[派生与注册指南](../../docs/onboarding.md)和[示例启用方式](../../examples/equipment/README.md)。

| 位置 | 修改方式 |
|---|---|
| `schemas.py`、`gateway.py` | 新增内部 DeviceStatusRecord 取代上游现用的 DeviceStatus，网关返回内部记录。AlarmRecord 保留归属、唯一键、排序键及显式 public_alarm 转换。AlarmPage 保留可信 has_more，可携带有证据的总数和时间。公开模型严格限制字段 |
| `adapters/common.py`、`adapters/http.py`、`adapters/async_sdk.py`、`adapters/sync_sdk.py`、`adapters/query.py` | 统一内部类型和证据。保留 HTTP 固定路径及业务明确拒绝判断，SDK 和查询的预算、阻塞隔离、资源延迟关闭。受控查询当前内部另建 truncate 窗口，不能覆盖最终 reject。不得因缺失 has_more 自动宣布完整 |
| `mock/`、`resources.py`、`config.py` | 固定数据四种模式提供一致的可信总数和模拟来源，未知总数另用替身。沿用现有资源管理，只在 local 启用模拟。真实 HTTP 的公开来源由服务端明确声明，不暴露目标地址。设备默认继承结果大小 |
| `service.py` | 调用网关前校验设备范围，复核记录归属和唯一键，按发生时间倒序、唯一键升序交付。构造公开结果和元数据，保留现有调用总预算。不得把事件时间当作数据时间 |
| `mcp.py`、`errors.py` | status 显式使用默认结果策略，alarms 将同一 `QueryLimits(max_rows=有效条数, overflow_mode="truncate")` 传给 Service 与工具策略。移除两处提前转 PublicToolError 的逻辑，保留 scope_denied 和 invalid_response 等分类构造。更新范围拒绝和限额说明 |
| `module.py` | 保持显式注册，现有装配无需增加业务依赖。若声明模块级收紧策略，在装配期间明确绑定 |

1. 现有工具名、标题、严格输入、只读及外部访问注解、字段说明和维护模块尾注不变。输入只允许顶层非空字符串 `workshop_id`、`device_id`，去除首尾空白，拒绝额外键和非字符串。仅允许 W01/A08、W01/B09。固定样例 A08 主轴温度异常且有四条告警，B09 正常运行且无告警。模型只获准使用 alarms，status 供业务预查。测试替身不增加协议参数。
2. 默认模板三份标准配置保留原有身份继承。示例副本通过 `scripts/template.py init equipment 1.0.0` 与 `check` 保留来源和软件身份，按原启用说明替换 Demo。三份派生配置统一设 `APP_SERVICE_NAME=equipment`、`APP_SERVICE_VERSION=1.3`。更新 `examples/equipment/verify.py` 的版本写入、解包探测和 `tests/equipment/test_protocol.py` 中 1.2、固定字段、非空文本及拼接错误断言。快照版本断言同时核对实际装配值，不只传入字面量。
3. 在副本先只读比较 `tests/contracts/equipment-tools.json`，审阅差异后显式更新并同步回示例。旧版输入不变，输出增加公共字段，默认文本变为空数组，公开错误从文本码迁至元数据。保留旧快照的 Git 历史，默认 `tests/contracts/demo-tools.json` 不变。调用行为样例建议放在 `examples/equipment/tests/equipment/fixtures/results/`，确保现有复制流程带入副本，避免进入制品。
4. 静态直连按运行端点、传输、获准工具和凭据引用配置，不填发现用的 version。配对时核对实际输出和错误行为。Nacos 按命名空间、服务名和精确定义版本 1.3 发现。发布前检查版本占用，不覆盖同一版本的不同契约。回退时将调用方和独立运行端点恢复到配套的 1.2 制品与旧绑定，保留 1.3 历史。无数据库迁移。
5. 新增 `docs/results.md`，覆盖注册、模型、限制、错误映射、敏感内容、分页、Agent 消费及迁移。同步 `AGENTS.md`、`CONTEXT.md`、`docs/README.md`、`docs/structure.md`、`docs/onboarding.md` 和 `examples/equipment/README.md` 的术语、版本及入口。更新 `scripts/verify_nacos.py`，保留原文本期望，在内存中验证结构化结果，控制台只输出阶段、安全标识和校验结论。禁止输出参数、期望和实际正文、原始错误块及敏感目标。

### 实施顺序与依赖

| 阶段 | 任务 | 交付及前置条件 |
|---|---|---|
| 前置 | SDK 最小实测 | 验证具名泛型、校验阶段、失败元数据、空文本、跨版本消费。协议方向若需变化先复核 |
| 一 | 04-A 公共模型、04-B 配置策略、04-C 错误体系 | 依托 MCP-01 至 03，可并行准备。先约定共享类型和扩展导出 |
| 二 | 04-D 限制与完整性、04-E 输出安全 | 依赖 A、B。分别验证计量与输出策略，用相同公开模型和样例 |
| 三 | 04-F 模板集成 | 依赖 A 至 E。集中维护注册、SDK 调用、处理器和错误路径，先跑旧工具回归 |
| 四 | 04-G 设备升级、04-H 安全与协议、04-I 文档与交付 | F 后开始 G 和 H，设备联测依赖 G，I 汇总 G、H 的结果和迁移证据 |

每项随实现提供测试。不得为专项改变默认模板对 Agent、真实 Nacos、外网或生产业务系统的依赖。

## 测试设计

### 接缝与证据

主接缝为 [mcp_client](../../tests/conftest.py) 与 [官方协议辅助模块](../../tests/support/protocol.py) 提供的回环运行端点。使用实际 `create_app`、挂载的 `/mcp`、官方客户端初始化、列举和调用。沿用 [严格输入](../../tests/test_strict_input.py)、[查询](../../tests/test_query_limits.py)、[快照](../../tests/test_contract_snapshot.py)、[示例隔离](../../tests/test_example_boundary.py) 的测试方式。只通过已声明的工具和返回值验证可观察行为。精确限额和模型组合另外从业务使用的公开接口验证。不得对私有注册容器、临时包装函数和具体搜索算法做脆弱断言。

根级 `tests/test_result_{models,policy,errors,limits,output,processor,protocol,security}.py` 可按职责合并。使用独立模拟模块，不依赖 Demo 或设备示例。设备专测放在 `examples/equipment/tests/equipment/`。通过现有 Gateway 接缝和受控响应替换数据，固定 `alarms` 的参数为 W01/A08，依次验证正常四条、可信空页、限额两条、访问拒绝和超时。另保留 B09 的真实模拟空集。无权时在获取资源前注入拒绝并记录调用次数，不能通过改为其他设备触发 Agent 本地拦截来代替。样例包含预期错误类别、来源、公开字段、完整性和允许的反馈，动态时间及 ID 校验格式和关联关系。

### 验收矩阵

下表每行给出规格故事、决策与可独立复核的结果。T01–T50 属于服务端及派生验收，T51–T53 单列配套专项，T54 核对默认交付。较低层的故障注入只服务于观察公开行为。

| 编号 | 故事 | 决策 | 可观察的验收结果 |
|---|---|---|---|
| T01 | 1、33 | D01、D09 | Demo 0.2.0 快照、echo 的 text、求和的 total/count、错误码和原文本逐项不变 |
| T02 | 1、2 | D01、D08 | 新旧工具同进程运行，未启用同步和异步工具仍走原语义，不同应用实例不共享策略 |
| T03 | 3、4 | D02 | 具名结果顶层字段可读，来源非空，有公开名称和标识，额外元数据字段被拒绝 |
| T04 | 4、31 | D02、D09 | 四种模拟源公开同一模拟身份，不暴露技术适配器、内部地址或真实系统凭据 |
| T05 | 5 | D02 | 未知 data_time 保留显式 null，事件时间与 UTC 生成时间各自准确 |
| T06 | 6 | D02 | 多来源共同快照按证据填写，时间不一致且无共同快照时为 null |
| T07 | 5、19 | D02、D06 | 有时区时间保留语义，无时区时间按上游或本地错误来源拒绝 |
| T08 | 7、36 | D02、D08 | 并发、取消后再调用、不同应用间的公开 ID、策略与授权不串用 |
| T09 | 7、29 | D02、D07 | 两次使用同一合法外部 HTTP 标识仍得到不同公开 ID，既有响应头行为不变 |
| T10 | 9、14 | D03 | 校验有序 items、count、total、截断标识与原因一致，拒绝负值和矛盾数量 |
| T11 | 8、32 | D03、D09 | 可信空集为 []、0、0、false、null。拒绝和超时都没有成功空集 |
| T12 | 9、12 | D03 | 正好 N 条且可信到末尾时不截断，有后页证据则判部分 |
| T13 | 10、14、15 | D03、D04 | N+1 探测记录不交付，truncate 与 reject 各自生效，业务展开后再次复核条数 |
| T14 | 9、26 | D03、D07 | 已知同范围总数保留，未授权总数不泄露，不额外查询统计 |
| T15 | 9 | D03 | 未知部分总数为 null，不等同本次条数 |
| T16 | 11、12 | D03 | 缺失证据、隐式页长、错归属、重复键、重复游标、中途失败均安全处理。受控工具可凭安全游标续查 |
| T17 | 10、11、15 | D03、D04 | 条数后再按大小裁剪以 size_limit 为主因，分页裁剪无跳项，不可重建游标时不发旧游标 |
| T18 | 13、15 | D04 | 实际协议结果低于或等于限制均成功，核对别名、空字段及协议开销 |
| T19 | 13、15、16 | D04 | 超过一字节时按策略保留最长可交付前缀或安全拒绝 |
| T20 | 13、36 | D04 | 中文、Emoji、引号、转义、1000 条及接近 1 MiB 数据均按真实字节计量，记录耗时和资源占用 |
| T21 | 15、16 | D04 | 连一条完整记录都无法容纳时返回 OUTPUT_TOO_LARGE，不能返回空集 |
| T22 | 13、16 | D04、D05 | 必需元数据超限，含成功预算为 1 字节时，仍能返回一次有界失败 |
| T23 | 16 | D04 | 单对象、复杂汇总和未声明裁剪的工具超限拒绝，不任意删除数组项 |
| T24 | 28 | D04、D07 | 仅因摘要超限时去掉摘要，保留原有公开记录数，摘要只生成一次 |
| T25 | 17、20、21、22 | D05 | 参数化覆盖九种依赖分类、资源失败、业务扩展、限额及未知异常，得到全部十一种公开码 |
| T26 | 20、23 | D05 | 四种执行状态按证据判定，覆盖发送前后超时、HTTP 4xx 无拒绝证据、多页后续失败及上游完成后交付失败 |
| T27 | 18、19 | D05、D06 | 缺参、空白、类型不符、未知键均在依赖前拒绝，只暴露公开字段名，不显示未知键或输入值 |
| T28 | 19 | D05、D06 | 畸形 JSON、空状态、告警字段错误或归属不符均归 DEPENDENCY_INVALID_RESPONSE |
| T29 | 19、25 | D06、D07 | 本地模型和最终序列化非法归 INTERNAL_ERROR，SDK 不回显非法值 |
| T30 | 20、32 | D05、D07 | 固定 A08 模拟授权拒绝，执行次数为零。范围外对象的存在与否无可区分反馈 |
| T31 | 21、32 | D05 | 同一查询的依赖超时返回 DEPENDENCY_TIMEOUT。与 HTTP 客户端超时分别断言 |
| T32 | 17、22、29 | D05、D07 | 未预期异常只给通用提示和公开 ID，未审核的业务码或详情不得透出 |
| T33 | 23、36 | D05、D06 | 取消继续传播，不自动重复发送，调用上下文清理，已开始的阻塞工作仍按 03 规则释放 |
| T34 | 25、29 | D07 | 敏感标记不出现在 Schema、content、structuredContent、_meta 与错误详情 |
| T35 | 25 | D06、D07 | 嵌套额外字段、子类、别名、自定义序列化不能绕过公开字段约束。公开字符串内容按业务脱敏规则验证 |
| T36 | 26、36 | D07 | 不同授权替身只能收紧范围，缺证据拒绝，合法可选字段可空，必要字段受限时拒绝 |
| T37 | 27 | D06、D07 | 设备成功结果的 content 严格为空数组，保留可读取的结构化正文 |
| T38 | 28 | D07 | 摘要只包含最终获准且已交付的事实，摘要异常不会回退到原始内容 |
| T39 | 29 | D07 | 参数、上游、异常、非法协议请求植入标记，捕获应用及 SDK 根日志、标准输出和错误输出，验证脚本通过与失败均无泄露 |
| T40 | 13、30 | D04、D08 | 三环境说明与离线键齐全，默认 65536，上限 1048576。模块和工具继承及收紧有效，拒绝放宽及非法值 |
| T41 | 2、30 | D01、D08 | 无具名模型、非结构化、重复、不兼容列表或非法回调在装配阶段拒绝 |
| T42 | 2、34 | D01、D10 | 官方客户端经实际挂载入口初始化成功，Nacos 关闭时无注册请求 |
| T43 | 2、3、31 | D01、D06、D09 | 列举保留原输入、必填性、用途、单位、限额与注解，含正确的具名泛型和嵌套输出 |
| T44 | 3、17、32 | D02、D05、D06 | 实际 tools/call 五类样例逐一核对，成功满足列举 Schema，错误没有成功数据且有安全文案及元数据 |
| T45 | 20、34 | D01、D05 | 必需凭据缺失或错误时 HTTP 401，有效凭据可调用，不混入工具 ACCESS_DENIED |
| T46 | 29、34 | D01、D07 | 非法 Host 和 Origin 保留既有防护，JSON-RPC 协议拒绝和工具参数拒绝各自验证 |
| T47 | 4、31、32 | D02、D09 | 四种模式分别覆盖成功、空集、来源、字段、截断、错误与去重。非 local 禁模拟，缺真实配置不回退 |
| T48 | 3、33 | D09 | 1.3 快照与四模式实际列举一致，输入不变、1.2 迁移差异可复核，三环境定义版本一致 |
| T49 | 1、34 | D01、D10 | 通用派生工程及独立设备副本分别通过初始化、配置检查和专测，不依赖默认 Demo |
| T50 | 32、34 | D09、D10 | 核对制品摘要及清单，解包后从制品源码启动，验证成功、空集、部分、错误元数据和鉴权 |
| T51 | 3、27、35 | D06、D10 | 1.30.0 服务端和 2.3.0 客户端实测协商、列举、空文本、直接读取 status 和列表结果 |
| T52 | 17、23、35 | D05、D10 | 客户端能取得完整错误元数据，不因成功 Schema 拒绝错误，不重发调用 |
| T53 | 24、35 | D05、D10 | 元数据缺失、未知码、非法状态和缺失成功数据均安全降级。客户端专项和 Agent 实际消费分开记录 |
| T54 | 1、34 | D01、D10 | 默认工具和制品不含设备模块、测试及私有文件。生产白名单排除 examples、.scratch、.runtime、虚拟环境与真实 dotenv |

### 内部约束与决策追溯

代码评审独立检查三项内部约束。其一，复用现有模块组合和同一查询限制，公共模块不反向导入设备或业务注册，不增加全局调用状态。其二，执行阶段识别覆盖严格输入和最终转换，敏感值不会因临时文本或底层验证回显。核对 `mcp/shared/session.py` 的根日志和非法信封的传输错误路径，必要时做定向保护，保持协议状态及现有安全防护。其三，字节算法避免逐条完整重算，摘要不参与迭代，配置收紧在装配时完成。记录大结果的实测，不引入新的生产 SLA。

| 已确认讨论 | 落点 | 验证 |
|---|---|---|
| Q01–Q07 范围及兼容 | D01、D05、D07、D09、D10 | T01–T02、T26、T36、T47、T54 |
| Q08–Q17 结果与追溯 | D02、D06 | T03–T09、T43–T44 |
| Q18–Q28 完整性与限额 | D03、D04 | T10–T24、T40 |
| Q29–Q39 错误与协议 | D05、D06 | T25–T33、T44–T46、T52–T53 |
| Q40–Q50 输出与安全 | D06、D07 | T24、T29、T34–T39 |
| Q51–Q65 工程接口 | D01、D03–D08 | T02、T13、T25、T27–T29、T40–T44 及内部约束检查 |
| Q66–Q79 版本和验收 | D09、D10 | T01、T18–T24、T47–T54 |
| Q80–Q87 一致性修正 | D02–D07、D09、D10 | T06、T09、T16–T17、T24、T27–T29、T34、T47、T51–T53 |

### 验收入口和证据归属

1. 根目录运行 `bash ./verify.sh`、`.venv/bin/python scripts/contract_snapshot.py`、`.venv/bin/python scripts/verify_derivation.py`。沿用 `tests/conftest.py` 的隔离与假 Nacos。额外检查核心配置和三环境键的一致性。Windows 使用项目对应的 PowerShell 入口和 `.venv-windows`。
2. 运行 `.venv/bin/python examples/equipment/verify.py`，从白名单生成独立副本，复制设备模块、专测和快照，移除 Demo。副本运行验证及 `scripts/contract_snapshot.py --snapshot tests/contracts/equipment-tools.json`，完成 local 构建、清单、解包及官方客户端直连。核对 `scripts/build_artifact.py` 规则可带入公共结果源码，不扩大默认示例白名单。
3. 在设备验证入口提供显式的外部客户端解释器选项，未指定时不查找兄弟仓库。使用各自锁定环境和静态直连，按 Agent 的 `Client(mode="auto")`、列举、`client.session.call_tool` 方式调用。记录两端源码、SDK、协商协议、服务名与定义版本、凭据正反例、实际次数、两种超时和 _meta 读取。默认依赖预算 10 秒、Agent 调用预算 20 秒，验依赖超时时给客户端留足初始化及传输余量，另行制造客户端先超时。不能把 SDK 支持字段当作互通证据。
4. 联合验收使用同一组脱敏样例。Agent 当前可能在调用前拒绝参数、在收到 is_error 后丢弃元数据，或同时拼接文本与结构化内容。协议探测应在此转换前取证。Agent-04 另验模型输入只出现一次业务正文、用户详情未泄露、五类反馈不同。MCP-05 与 MCP-06 再验真实主体、操作确认和审计关联。JOINT-01 记录配套源码、真实模型及按需 Nacos 发现。当前任务不改 Agent，不据服务端测试宣称联合通过。

## 待确认问题

87 项设计方向已确认，没有待用户裁决的架构分歧。以下为实施验证事项。

- `app/tool_error` 键、空 content、具名泛型、异常阶段和最终 Schema 校验路径已按实现与测试核对；2.3.0 客户端读取证据见 [外部客户端证据](evidence-external-client.md)。若配套 SDK 丢弃元数据，通用失败降级只保证安全，不能视为满足可识别错误的契约。
- 直接依赖、字段长度及独立错误预算的具体实现值应在实现时记录并补边界测试。保留现有依赖源，只有真实依赖变化才运行 `install.sh --refresh-lock`。不因专项升级官方 SDK。
- 真实系统的公开来源名、可信分页与脱敏规则由派生工程提供。专项缺少配对环境时记录未验证范围。默认模板必须能独立验收。
- 2026-12-19 已实施 MCP-04 并完成首次 SDD 评审（见 [review.md](review.md)）；2.3.0 外部客户端的 T51–T53 协议证据见 [evidence-external-client.md](evidence-external-client.md)。Agent 实际消费、真实身份与审计未在本任务验收。正式评审轮次与结论以 review.md 为准；工时未记。

## 修订记录

| 日期 | 改动 | 原因 |
|---|---|---|
| 2026-12-19 | 初版，归纳 87 项决策、36 条用户故事、9 项实施任务和 54 项验收场景 | 在评审后的 MCP-03 基线上统一结果交付与安全错误，并保留 Demo 契约 |
