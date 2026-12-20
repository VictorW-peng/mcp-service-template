Status: ready-for-agent

# MCP-05 身份传递、权限校验与操作安全

本版按静态评审修订，源码基线 `0fb461d`。对应[实施设计与验收矩阵](design.md)及[任务 6 观测契约](../mcp-06-observability/design.md)。任务 4 已落地，任务 5、6 仍处于设计阶段。

## Problem Statement

MCP 服务入口现在只校验统一的服务 Bearer 令牌。它能证明调用方持有服务凭据，却不能证明实际发起调用的员工或服务主体；工具因此无法按主体限制动作、对象和字段。模型提交的参数里的用户编号不能作为身份凭据。写操作没有把用户确认与最终参数绑定，服务端无法确认是否经过确认，也不能在撤权或改参后再次拦截。一次网络请求的 request_id、invocation_id 不能替代按逻辑操作稳定的操作标识，响应丢失时无法知道写入是否发生，用户可能重复执行。现有的 read_only 元数据只是提示，不能当作授权或确认依据。

本规格覆盖 MCP-05 的五项 P0 要求：服务入口鉴权、可信调用主体、工具与数据授权、确认后再次复核、操作标识与回执。模板要在不改变默认 demo 契约的前提下，提供可被派生工程直接采用的公共授权扩展点，并用 equipment 示例和模拟写操作证明整条链路。

## Solution

模板仍只使用一个 /mcp 入口和现有 FastAPI + FastMCP 架构。入口的 Bearer、Host/Origin 和 DNS rebinding 防护保持现状；它只证明服务调用凭据，不证明员工身份。

Agent 在单次 `tools/call` 的 `_meta` 中传递短时委托凭据。MCP 先验签，再对 SDK 校验后的参数执行授权。凭据中的 scope 限定签发时的权限上限。涉及受限数据或即时撤权时，授权钩子逐次读取当前可信权限。业务与源系统复核对象归属，输出策略只获取允许公开的最小权限投影。

需要确认的写工具还要带 Agent 在用户确认后签发的确认证明。证明绑定确认人、应用、工具、最终参数摘要和操作 ID，有短有效期且只能消费一次；执行前会再次验签、核对当前授权和参数，确认后撤权、改参、过期或重放都会被拦截。模型填写的「已确认」标志没有作用。

Agent 为每个逻辑写操作生成稳定的 `operation_id`。业务服务从只读调用上下文取得校验过的操作标识和指纹依据。源端原子登记、去重和维护回执。写入可能已发送但结果不明时保留 `execution_state=unknown`，Agent 先查询回执，无法核实时转人工。equipment 在独立派生副本中演示这一过程。

本版不依赖 Nacos；不修改 Agent 模板；不接入真实 OIDC、审批平台或业务写接口。

## User Stories

1. 作为模板维护者，我希望默认 Demo 的工具契约和现有协议行为保持兼容，注册中心专项测试按任务 6 的独立入口执行。
2. 作为部署人员，我希望继续使用现有的 Bearer、Host/Origin 和 DNS rebinding 防护，以便 05.1 的服务入口安全不回退。
3. 作为 Agent 后端开发人员，我希望在每次调用的 _meta 中传递短时签名委托凭据，以便身份不进入模型可见的工具参数。
4. 作为员工，我希望我的身份来自已认证请求而不是模型写出的参数，以便任何人都不能冒充我调用受限工具。
5. 作为安全评审人，我希望严格校验签名、签发方、受众、类型、有效期和算法白名单，以便凭据不能跨服务复用或被伪造。
6. 作为业务开发人员，我希望无策略的公开只读工具保持兼容，漏配授权、操作标识或确认选择的写工具在装配时就报错。
7. 作为业务开发人员，我希望先校验 required_scopes 再按需执行动态授权，以便公开只读场景可使用简单策略，敏感操作能核对当前权限。
8. 作为业务开发人员，我希望授权钩子收到可信 Principal、已校验的 arguments 和 request_id，以便做基于对象和参数的判断。
9. 作为业务开发人员，我希望授权钩子拒绝或抛异常时绝不放行也不进入业务函数，以便意外错误不会泄露数据。
10. 作为业务开发人员，我希望在业务服务里通过 current_access_context() 读取当前权限上下文，以便按 Principal 判断对象归属。
11. 作为数据所有者，我希望对象范围在业务服务判断、在源系统再校验，以便框架不会用通用规则误解业务对象。
12. 作为安全评审人，我希望无权与对象不存在对外不可区分，且无权绝不返回空数组，以便不被误读为「没有数据」或泄露对象存在性。
13. 作为服务运营人员，我希望仅有服务账号时只能访问显式声明的公共范围，以便后台任务不会默认获得用户数据。
14. 作为安全评审人，我希望受限数据和需要即时撤权的工具在权限变化后拒绝持旧凭据的新调用。
15. 作为数据所有者，我希望 OutputPolicy 通过 OutputContext.scope 读取可信字段范围，只收窄已允许返回的数据。
16. 作为用户，我希望在写入需要确认时，系统会核验一份绑定确认人、应用、工具、最终参数和操作 ID 的确认证明，以便模型伪造的 confirmed 标志无法触发写操作。
17. 作为用户，我希望任何参数变化都让原确认失效并需要重新确认，以便最终执行的正是我批准的参数。
18. 作为用户，我希望一次确认只能用于对应的一次调用，以便重放不会造成第二次副作用。
19. 作为安全评审人，我希望确认证明有短有效期，确认后撤权仍被拦截，服务账号不能代替用户确认。
20. 作为 Agent 开发人员，我希望为同一逻辑写操作使用稳定的 operation_id 并通过调用元数据传递，以便重试和查回执指向同一操作。
21. 作为调用方，我希望相同 operation_id 加相同指纹是幂等的，加不同指纹则报 OPERATION_CONFLICT，以便重复请求不会重做也不会被错用。
22. 作为用户，我希望写入结果 unknown 时先查回执而不是被当作失败，以便响应丢失也能核实结果。
23. 作为支持人员，我只能查询同一应用、主体类型和主体标识下自己的操作回执，其他主体的记录与不存在的记录对外一致。
24. 作为业务开发人员，我希望应用声明唯一的 ReceiptProvider 后自动获得标准回执查询工具，重复提供者在装配时即被发现。
25. 作为运营人员，我希望框架从不自动重试写入，未知时按约定转人工核实，以便不会因超时或对话中止而重放操作。
26. 作为部署人员，我希望应用按实际启用的验证器检查密钥，配置不足时在启动阶段得到安全提示。
27. 作为模板维护者，我希望把新配置只放环境或本机覆盖文件，标准 .env 只留说明和占位，以便不提交任何真实凭据。
28. 作为测试人员，我希望用真实 /mcp 上的官方 MCP 客户端和业务调用计数验证权限与确认，以便测试只看公开行为、不依赖内部状态。
29. 作为模板维护者，我希望 equipment 示例有模拟写工具、授权策略和回执 provider，并让定义版本升到 1.4，以便示例能验证完整的安全流程。
30. 作为 Agent-05/09 开发人员，我希望拿到书面的跨端接入契约（_meta 键、claims、摘要算法、错误码、时序），以便不改 Agent 模板也能实现配套。
31. 作为安全评审人，我希望令牌、原始参数和受限字段不会出现在响应、错误或日志中，以便没有新的泄露通道。
32. 作为部署人员，我希望本轮验证不需要 Nacos，显式 NACOS_ENABLED=false，以便不需要测试注册发现。
33. 作为维护者，我希望每次发版都更新 equipment 契约快照并记录跨版本 SDK 的验证结果，以便调用方能识别契约变化。
34. 作为测试人员，我希望分别验证入口拒绝、执行后输出拒绝和未知结果，核对权限隔离、确认消费和业务副作用次数。
35. 作为接入者，我希望有文档说明框架对成功、拒绝和 unknown 各状态的含义，以便 Agent 能正确反馈给用户。

## Implementation Decisions

### D01 范围、基线与兼容性

基于已实现的 MCP-01～04 进行增量开发。默认 Demo 的 `echo`、`sum_numbers` 和定义版本 0.2.0 保持不变，equipment 从 1.3 升到 1.4。本次只涉及 MCP 模板。按 [MCP-06 任务 00](../mcp-06-observability/design.md) 单独完成三环境默认停用注册与测试收集隔离，MCP-05 沿用其结果，不恢复开启、不删除 SDK、不运行注册中心专项。 任务 00 是默认集成验收的前置条件，独立设计和组件测试可并行。0.2.0 沿用 [MCP-02 未发布基线](../mcp-02-tool-contract/spec.md#契约规范化与版本)，正式发布或恢复注册前须按其版本规则更新定义和快照。

### D02 入口鉴权与信任边界

保留实际挂载入口的 Bearer、Host/Origin、DNS rebinding 防护。仅 local 回环监听可免 Bearer，test、production 或非回环监听必须配置。Bearer 仅证明服务接入资格。`tools/list` 无需委托身份，受保护的 `tools/call` 从 `params._meta["app/delegation"]` 获取委托。Agent 负责构造元数据，模型参数不能覆盖元数据。MCP 仍须验证所有外部声明。运行、调用、HTTP 和公开请求标识只用于关联。

### D03 可信主体与委托凭据

Principal 只含四个授权必需字段：subject_kind（user/service）、subject_id（稳定不透明标识）、application_id、scopes。不放展示名、邮箱、部门等，也不引入租户模型。

Agent 签发 HS256 紧凑凭据，委托载荷包含 `typ=delegation`、iss、aud、sub、sub_type、app、scope、iat、exp。内置实现复用 PyJWT，固定算法、签发方、凭据用途与精确受众 `APP_SERVICE_NAME`，校验字段类型、必填项、有效期、最大 TTL 和时钟偏差。缺失、过期、用途混用、格式错误等统一返回 `UNAUTHENTICATED`。委托可在有效期内重复出示，仍须逐次复核。保留 `DelegationVerifier` 与 `create_app` 注入点，替换实现必须满足相同可信主体契约。

scope 是 Agent 在签发时计算的应用权限与主体权限交集。只凭旧凭据无法得知后续撤权。动态策略须核对当前权限与委托范围的交集，任何一方不同意均拒绝。

### D04 工具访问策略

`ToolAccessPolicy` 保留四个字段。`required_scopes`、`authorize` 至少提供一项，拒绝空白或重复 scope、无效钩子和非布尔开关。`confirmation_required` 默认 None 表示未选择。只读工具不要求确认或操作 ID。写工具的校验从 `metadata.read_only=False` 开始，在无 access 时也必须执行。

所有写工具须声明 `access`、动态 `authorize`、`operation_id_required=True` 和明确的确认选择。高风险或破坏性写入必须设 `confirmation_required=True`。只有经业务评审的低风险、非破坏性写入可显式设 False，并在工具说明中记录原因。遗漏选择、任意必需项缺失或破坏性写入免确认均拒绝装配。免确认仍须逐次授权、校验操作 ID、判重并记录执行状态。service 主体不得写入。

声明 `access` 自动启用严格输入和 MCP-04 结果管线，要求 `structured_output=True`、具名严格返回模型和 `result_meta`。保留已有 `result` 策略及限额。旧写工具升级时按[迁移说明](design.md#写工具迁移)补齐声明。

| 工具或主体 | 放行条件 |
|---|---|
| 普通用户调用无需即时撤权的公开只读工具 | 可只校验 required_scopes。仅提供签发时的静态限制，文档必须注明此能力边界 |
| 访问受限数据、要求即时撤权、全部写操作 | 必须配置动态 authorize，逐次核对可信当前权限、应用、主体、动作和对象。受限读工具由业务声明并在接入评审中核查，框架无法从名称推断数据敏感度 |
| service 主体调用受保护工具 | 默认拒绝。仅允许授权钩子明确放行的公共只读范围，必须同时满足 scope 和对象约束。禁止替代员工确认 |
| 无 access 的公开只读工具 | 保持原调用与结果行为，禁止把受限业务挂在无策略路径上 |

授权钩子可同步或异步，接收可信主体、工具名、与实际执行值一致的只读参数和公开请求标识。`AccessDecision` 只承载允许结果、可选受控业务码和最小输出权限投影。拒绝统一使用固定安全文案，无权与对象不存在不得通过文案或业务码区分。拒绝或缺少必要权限证据返回 `ACCESS_DENIED`，钩子异常或返回值不合法返回 `INTERNAL_ERROR`，均禁止业务执行。当前权限来源由业务策略提供，示例使用可变的模拟权限表；不缓存授权结论。

### D05 授权检查顺序与失败关闭

按两处接入点执行，避免重复解析模型或改变 SDK 的参数语义。

1. `ServiceMCP.call_tool` 查策略、复用或生成一次公开请求标识、验证委托，保留原始参数的摘要依据。再执行严格输入检查和 SDK 模型校验。
2. 统一工具包装器收到 SDK 最终参数后，建立只读授权视图，依次检查 scope、当前授权及对象范围，写工具校验操作 ID。需确认时再复核证明，所有前置条件满足后原子消费 `jti`，随即进入业务。
3. 授权通过后，业务视图提供已校验的操作 ID 与指纹依据。业务返回后保持权限投影，完成结果处理、错误映射和安全观测快照，再在 `finally` 逆序恢复各上下文。取消继续传播。

前置拒绝不调用业务函数或业务执行依赖，`execution_state=not_sent`。允许授权钩子读取可信权限来源，权限查询与业务执行分开计数。业务进入后的拒绝按 D10 记录实际执行证据。

### D06 对象级与字段级授权

授权钩子在执行业务前核对对象授权。业务服务通过 `current_access_context()` 使用可信主体和已校验参数复核对象归属，源系统再校验。范围不明即拒绝，不用空数组代替拒绝。框架不解释业务对象，也不定义保留的 public scope。

字段授权只使用 MCP-04 已有的 `request_context.result_scope → OutputContext.scope → OutputPolicy`。从可信授权决定提取最小只读字段范围，禁止传入完整主体、原始参数、凭据或资源句柄。没有可信证据时受限输出必须拒绝。策略只可删除获准模型的可选字段或置空，不能增加字段、扩大数据集或伪造必填值。处理后重新校验公开模型，无法合法交付必要字段时返回 `ACCESS_DENIED` 并保留真实执行状态。

对象、行范围及其统计在业务与源端确定。字段策略仅可隐藏或置空契约允许的字段，禁止在条数不变时替换记录、重排、改值、补值或修改总数。策略违规映射为 `INTERNAL_ERROR`。MCP-04 还须在交付前校验本次公开请求 ID。两项均为[待补强的集成依赖](design.md#结果处理前置条件)，不能以当前 Schema 校验代替。

`current_access_context()` 通过 `app.extensions` 导出，无活动授权上下文时抛错。每次调用独立绑定，嵌套和并发调用不得继承其他工具的授权，输出完成及异常、取消后均恢复。无策略的公开只读工具保持原路径。

### D07 确认后再次复核

confirmation proof 通过 _meta["app/confirmation"] 传递，由内置 HS256 确认校验器核验，使用配置的签发方、密钥及 typ=confirmation。替换委托验证器不改变确认校验。载荷含 iss、aud、sub、app、tool、args_digest、operation_id、jti、iat、exp、decision=approved。sub 必须等于当前 Principal 的 subject_id（且为 user 主体），app、tool、operation_id 都要匹配。对象不单列字段，由最终参数摘要覆盖。

args_digest 为：对客户端发来的 arguments JSON 对象做 sort_keys、无空白、ensure_ascii=False、allow_nan=False 的规范化 JSON，UTF-8 编码后 SHA-256，加 sha256: 前缀。任何嵌套、类型或 null 变化都会改变摘要。

确认必须显式声明。`operation_id` 缺失或格式不合法优先返回 `INVALID_ARGUMENT`，格式合法但与证明不符返回 `CONFIRMATION_INVALID`。仅需确认的写入检查证明。缺证明返回 `CONFIRMATION_REQUIRED`，过期、错配、重复使用等返回 `CONFIRMATION_INVALID`。服务账号不能确认。受保护工具拒绝额外的 `confirmed` 等未声明输入。

仅在即将执行业务时消费一次 `jti`，前序失败不消费，消费后即使业务异常、取消或结果未知也不恢复。统一采用 `now < exp + skew` 的接受边界，已消费记录保留至该边界，原子检查时再次判定有效期。单进程内存记录不跨重启或多实例，源端仍须独立去重。

### D08 稳定操作 ID 与幂等

Agent 为逻辑操作生成稳定不透明标识，写入通过 `_meta["app/operation_id"]` 传递，要求全匹配 `[A-Za-z0-9][A-Za-z0-9._:-]{0,127}`，建议 UUIDv4。回执工具以同值作为显式查询参数。不同调用可以有不同的请求与调用标识。业务从经校验的 `AccessContext.operation_id` 与 `args_digest` 取得操作信息，无须读取 SDK 元数据。

源端以 `(application_id, subject_kind, subject_id, operation_id)` 为归属键，以 `(tool_name, args_digest)` 比较同一归属下的操作内容。模拟源端须在副作用之前原子判断与登记，即使不同有效确认并发到达也只允许一个执行者。同指纹已完成时复用业务结果，处理中或未核实时返回未知语义，不再写入；不同指纹返回 `OPERATION_CONFLICT`。跨主体不共享回执，不暴露记录存在性。去重后的新调用重新生成本次结果元数据并执行当前输出授权。

### D09 回执与未知结果

`OperationReceipt` 包含 operation_id、execution_state、带时区的 recorded_at 及可选的安全 public_message、business_reference。`OperationReceiptResult` 顶层必须含 `found`、`receipt`、`result_meta: ResultMeta`，两层模型均设置 `extra="forbid"`。found 为真当且仅当回执非空且操作 ID 与请求相符。查无与跨主体统一返回 `found=false, receipt=null`，保留同一公开来源，不代表写入失败。查询依赖异常按公共错误返回，不伪装成未命中。

整个服务允许零或一个 `ReceiptProvider`。没有时不注册回执工具，有一个时自动注册只读 `get_operation_receipt(operation_id)`，启用统一结果管线和动态访问控制，无需确认。重复 provider 或与业务工具重名均装配失败。多模块路由可由派生工程提供单个组合实现。只有通过工具授权且应用、主体类别、主体标识均匹配时才可返回该操作的回执。

框架不自动重试写入。可能已发送、无法核实结果时返回相应公共错误与 `execution_state=unknown`。Agent 先查回执，已完成按事实反馈，明确拒绝或未发送按相应状态反馈。仍未知、查无或查询失败时转人工核实，不自动再次提交。经核实允许重新提交时，必须重新授权并满足新的确认要求，沿用原逻辑操作 ID。

### D10 公共错误与协议表示

扩展当前 `PublicErrorCode`，在 11 个既有枚举值上追加 `UNAUTHENTICATED`、`CONFIRMATION_REQUIRED`、`CONFIRMATION_INVALID`、`OPERATION_CONFLICT`。工具失败沿用 `isError=true`、固定安全文案及 `_meta["app/tool_error"]` 的 code、execution_state、request_id 和可选 business_code。入口 Bearer 失败仍为 HTTP 401。禁止把凭据、异常文本或对象存在性拼入错误。

业务从 `app.extensions` 抛出无参数的 `OperationConflictError()`。调度层仅在确认本次没有新增写入时映射为 `OPERATION_CONFLICT/not_sent`，不按任意 business_code 字符串提升错误。写入派发、取消与结果证据按[跨任务约定](design.md#写入执行证据)处理，MCP-06 只消费事实。

| 场景 | 执行状态 | 验收依据 |
|---|---|---|
| 身份、输入、授权、确认、操作 ID 在业务前被拒 | not_sent | 业务和执行依赖调用数均为 0 |
| 进入业务后、本次写入前判定幂等冲突 | not_sent | OPERATION_CONFLICT，本次新增副作用为 0，不要求查询次数为零 |
| 源端明确拒绝执行 | rejected | 保留源端证据 |
| 已完成业务后字段无权返回 | completed | ACCESS_DENIED，不交付敏感内容，不冒充未执行 |
| 写入可能已发出且未核实 | unknown | 保留未知及禁止自动重试提示，不因取消、超时或输出失败降为 not_sent |

### D11 配置与启动校验

新增五个配置（均为核心变量，与 Settings 字段一一对应，三份标准 .env 同步并写中文说明、单位、敏感性）：MCP_DELEGATION_SECRET（SecretStr，非空时 ≥32 字符，敏感，只从环境或本机覆盖注入，标准文件留空）；MCP_DELEGATION_ISSUER（默认 agent-service-template）；MCP_DELEGATION_MAX_TTL_SECONDS=300（1–3600）；MCP_CONFIRMATION_MAX_TTL_SECONDS=300（1–3600）；MCP_ACCESS_CLOCK_SKEW_SECONDS=30（0–300）。不新增总开关。

存在受保护入口（含回执工具）且使用内置委托验证器，或任一写工具需要内置确认校验时，必须配置 `MCP_DELEGATION_SECRET`。只注入替代委托验证器且没有需确认的工具时免配该密钥，替代实现自行校验所需配置。缺必要凭据时 `create_app` 失败，只报告键名。无受保护入口免配。同步标准配置键清单与敏感键清单。

### D12 公共接口、模块职责与依赖方向

新增独立 access 公共模块承载 Principal、AccessContext/AccessDecision、委托验签、确认校验与一次性消费、operation_id/回执、ContextVar。app.extensions 公开：Principal、SubjectKind、AccessContext、AccessDecision、AuthorizationPolicy、ToolAccessPolicy、DelegationVerifier、OperationReceipt、OperationReceiptResult、ReceiptProvider、OperationConflictError、current_access_context、record_write_dispatch、record_write_outcome。内部实现（验签器实现、claims 模型、消费存储、operation_id 解析函数）不公开。

`ToolRegistry` 注册策略，`ModuleDefinition` 可声明 receipt_provider，`create_app` 追加可选 delegation_verifier。`core/tools.py` 组合身份入口和校验后包装器，访问层复用结果公共类型，结果层无需导入访问模块。使用已锁定的 PyJWT 能力，实施时将直接使用的包显式纳入根级依赖并按项目规则同步锁文件。无新中间件、端口或全局可变注册表。

MCP-05 逐阶段提供最小安全事实，MCP-06 负责标识脱敏、终态审计与指标。未验签的主体声明不能进入观测。无 MCP-06 时访问控制独立生效，有 MCP-06 时复用唯一的调用级 request_id，见[任务 6 设计](../mcp-06-observability/design.md)。

### D13 equipment 示例与版本

equipment 1.4 在独立派生副本保留 status、alarms，增加 `acknowledge_alarm(workshop_id, device_id, alarm_ref)` 和 `get_operation_receipt(operation_id)`。alarms 提供稳定、可公开的单次事件引用 `alarm_ref`，同一设备可有多条相同 alarm_code。写入只接受能在授权范围内唯一定位的事件，成功返回 `AcknowledgeAlarmResult`，具体字段见[设备契约](design.md#设备示例与环境隔离)。写工具显式声明非只读、幂等、非破坏性、动态授权、确认与操作 ID。源端共享原子幂等和回执存储，可模拟完成后响应丢失。

1.4 的模拟授权、模拟写入和回执只允许在 local 模拟源下成套启用。test、production 或真实 HTTP 配置与模拟组件混用时拒绝装配，不能按环境静默减少工具。四种本地读适配均须回归。默认 Demo 无变化。

### D14 测试与跨端契约

通过真实 `/mcp` 的官方客户端核对身份、权限、确认、回执、协议内容和业务副作用。使用可控时钟、可变权限表、并发屏障和唯一敏感标记。前置拒绝、执行后拒绝、未知结果分别断言，见[设计 T01–T64](design.md#验收矩阵)。

跨端只交付元数据、claims、摘要、错误码及调用时序契约和本地测试签发器。保留 SDK 1.30.0 服务端与 2.3.0 客户端跨版本专项，验收只传递元数据并观察行为，不回显凭据。equipment 在临时派生副本完成测试、快照、构建和解包探测。

## Testing Decisions

用公开行为和计数替身验收。分别核对授权调用、业务函数、源端尝试、实际副作用和回执查找次数。模型注册约束、时间边界和摘要算法可用确定性单元测试，真实传输覆盖 initialize/list/call、鉴权、并发、失败和清理。

保留 T01–T45 并修订旧断言，新增 T46–T57 对应评审边界。T15/T27 验证动态撤权，T46 对比静态 scope 的能力边界。T13 验证业务前拒绝，T53 验证执行后拒绝。T24/T25 验证一次确认，T48/T49/T57 分别验证前置失败、不同确认并发及过期窗口。T50–T52 核对回执注册与隔离，T54–T56 核对 SDK 参数和上下文生命周期。T58–T64 补充写入漏配、验证器切换、告警定位、环境隔离、结果复核、冲突映射与取消证据。

## Out of Scope

- 真实 OIDC/IdP 接入、用户中心、角色体系、完整 RBAC/ABAC 管理平台、审批流和确认 UI。
- 回执持久化、跨重启存储、跨实例共享，真实业务写接口、真实审批、事务与幂等实现。
- MCP-06 的审计、日志、指标、跨服务 run_id/invocation_id 关联；它们只消费本规格的身份和授权结果。
- 修改 Agent 模板、JOINT-01 跨端联合验收、真实模型调用、真实 Nacos 注册/发现。
- 新的中间件、端口、注册表、数据库驱动或通用连接器平台。
- 任何真实凭据、真实受限数据的接入；example 仍使用模拟数据。

## Further Notes

- 本版在原 58 项决策上落实评审修订，保留 D01–D14、35 条用户故事与原验收编号。
- 基线与契约依据为[平台 MCP-05](../../../docs/planning/mcp-mvp.html#mcp-05)、[工具结果](../../docs/results.md)、[开发边界](../../docs/structure.md)和[任务 6 规格](../mcp-06-observability/spec.md)。
- 沿用已确定的五个配置名、默认值、四个新增公共错误码、凭据字段和元数据键。
- 实施前需验证 SDK 元数据可读性、同步业务函数与异步策略组合、错误元数据传递及旧工具快照。
- 当前只完成设计修订，尚无实现、测试或跨版本联调结论。
