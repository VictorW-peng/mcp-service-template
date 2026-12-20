# MCP-05 身份传递、权限校验与操作安全 设计

规格见 [spec.md](spec.md)。当前模板基线 `0fb461d`，初稿日期 2026-12-19，评审修订日期 2026-12-20。

本版以已落地的 MCP-04 和 [MCP-06 设计](../mcp-06-observability/design.md) 为接入依据。D01–D14 定义行为，T01–T64 定义验收。以下接口、脚本调整与测试均为开发计划，本轮仅修订设计。

## 模块与接口

### 现状与约束核对

| 当前依据 | 需要补齐的地方 | 设计落点 |
|---|---|---|
| [平台 MVP 的 MCP-05](../../../docs/planning/mcp-mvp.html#mcp-05) | 逐次可信主体、数据授权和写入核验 | 保留单入口，新增 `core/access`，真实批准、业务幂等和源端数据授权由各自责任方执行 |
| [MCP-04 输出校验](../../src/app/core/results/output.py)、[错误码](../../src/app/core/results/errors.py) | 当前有 11 个公共码，严格模型检查已生效 | 复用 `OutputContext.scope`，给 `PublicErrorCode` 追加 4 项，声明 access 自动启用结果策略 |
| [security.py](../../src/app/core/security.py)、[request_context.py](../../src/app/core/request_context.py) | 传输关联与工具公开 ID 分开，预留 `result_scope` | 保持入口安全，验委托后在 SDK 参数校验完成处绑定授权证据 |
| [tools.py](../../src/app/core/tools.py#L79)、[modules.py](../../src/app/core/modules.py) | SDK 在 super 调用内校验，业务包装器内执行输出处理 | 分开接入身份与授权，装配期校验单一回执提供者 |
| [config.py](../../src/app/core/config.py)、[environment.py](../../src/app/core/environment.py) | `FRAMEWORK_KEYS` 与标准 `.env` 没有访问控制配置 | 五个新变量，同步三份标准配置与离线键清单 |
| [Agent 调用入口](../../../agent-service-template/backend/app/framework/tools/mcp_transport.py)、[MCP-06 观测](../mcp-06-observability/spec.md) | 跨版本身份透传及审计对账尚待验证 | 交付契约和测试签发器，授权只报告安全事实，不改 Agent |
| 官方 MCP SDK 1.30.0 服务端 / Agent 2.3.0 客户端 | 需要确认 `_meta` 可读、可携带、跨版本保留 | `RequestContext.meta`（extra allow）与 `client.session.call_tool(..., meta=...)`；列入实施前 SDK 实测 |
| [ADR-0002](../../docs/adr/0002-current-project-as-mcp-base.md)、[ADR-0004](../../docs/adr/0004-template-ships-no-business-modules.md)、[CONTEXT.md](../../CONTEXT.md) | 单入口、模板不内置业务模块 | access 是公共能力；equipment 仍只在独立副本启用 |

本轮没有推翻 ADR 的分歧。沿用单进程、唯一入口 `src/app/main.py`、默认端口 `18082`、`/mcp` 和现有官方 FastMCP v1。不新增中间件、端口、注册表或数据库驱动。

### 目标目录与依赖方向

`core/access` 是独立公共模块；业务模块只从 `app.extensions` 使用它。

~~~text
src/app/core/access/
├── __init__.py
├── models.py        # Principal, SubjectKind, AccessContext, AccessDecision, OperationReceipt
├── delegation.py    # DelegationClaims, HS256 验签, DelegationVerifier
├── confirmation.py  # confirmation proof 校验, 一次性消费存储
├── policy.py        # ToolAccessPolicy, AuthorizationPolicy
├── operations.py    # operation_id 校验, ReceiptProvider, get_operation_receipt
└── context.py       # current_access_context() 的 ContextVar
~~~

| 位置 | 改动与职责 |
|---|---|
| `src/app/core/access/models.py` | 不可变数据模型：`Principal`、`SubjectKind`、`AccessContext`、`AccessDecision`、`OperationReceipt` |
| `src/app/core/access/delegation.py` | 委托凭据 claims 模型、HS256 解析和验证；`DelegationVerifier` 协议 |
| `src/app/core/access/policy.py` | `ToolAccessPolicy` 及 `AuthorizationPolicy` 协议；注册期校验函数 |
| `src/app/core/access/confirmation.py` | confirmation proof claims、摘要匹配、有效期、`jti` 一次性消费存储 |
| `src/app/core/access/operations.py` | operation_id 格式校验、指纹、`ReceiptProvider` 协议、`get_operation_receipt` 工具实现 |
| `src/app/core/tools.py` | `ToolRegistry.tool(..., access=...)` 注册，`ServiceMCP.call_tool` 接入身份入口，统一包装器接入校验后的授权与确认 |
| `src/app/core/modules.py` | `ModuleDefinition.receipt_provider`；装配期收集 provider、注册标准回执工具 |
| `src/app/core/config.py`、`src/app/core/environment.py` | 五个 Settings 字段、默认值、约束；`FRAMEWORK_KEYS` 与 `CREDENTIAL_KEYS` 同步 |
| `src/app/core/results/errors.py` | `PublicErrorCode` 追加 `UNAUTHENTICATED`、`CONFIRMATION_REQUIRED`、`CONFIRMATION_INVALID`、`OPERATION_CONFLICT` |
| `src/app/core/request_context.py`、`core/results/processor.py` | 复用 `result_scope` 与既有 `OutputContext.scope`。访问入口显式映射授权失败，保留执行证据 |
| `src/app/core/results/output.py` | 保留 `OutputContext(tool_name, request_id, scope)`，禁止传入完整授权上下文 |
| `src/app/extensions.py` | 导出 `Principal`、`SubjectKind`、`AccessContext`、`AccessDecision`、`AuthorizationPolicy`、`ToolAccessPolicy`、`DelegationVerifier`、`OperationReceipt`、`OperationReceiptResult`、`ReceiptProvider`、`OperationConflictError`、`current_access_context`、`record_write_dispatch`、`record_write_outcome` |
| `examples/equipment/**` | 授权策略、模拟写工具、`ReceiptProvider`、1.4 快照 |
| `tests/test_access_*.py` | 访问控制单元、协议和安全测试；测试专用签发器放 `tests/support/` |
| `docs/access.md` | 开发指南；`docs/results.md`、`docs/structure.md`、`CONTEXT.md`、`AGENTS.md`、`docs/README.md`、`examples/equipment/README.md` 同步 |

依赖从 `core/tools.py` 指向访问和结果模块。访问层可引用现有结果模型、构建函数和错误码等叶模块，不导入处理器、业务模块或 examples。结果层不需要导入访问层。委托、确认和消费状态归各自组件，工具调度只协调接入点。

### 公开接口

以下为计划接口，省略导入及运行期校验。类型注解使用延迟求值。冻结 dataclass 之外还要复制并递归冻结嵌套参数、scope 及权限投影，避免钩子改动待执行参数。

~~~python
from __future__ import annotations

class SubjectKind(str, Enum):
    USER = "user"
    SERVICE = "service"

@dataclass(frozen=True)
class Principal:
    subject_kind: SubjectKind
    subject_id: str
    application_id: str
    scopes: frozenset[str]

@dataclass(frozen=True)
class AccessContext:
    principal: Principal
    tool_name: str
    arguments: Mapping[str, Any]     # 已通过 MCP-04 输入校验的只读值
    request_id: str                  # 复用单次工具调用公开标识
    operation_id: str | None = None  # 通过格式及适用的确认校验后才提供
    args_digest: str | None = None   # 仅操作路径，供业务端构造幂等指纹

@dataclass(frozen=True)
class AccessDecision:
    allowed: bool
    business_code: str | None = None
    result_scope: Mapping[str, object] | None = None

@dataclass(frozen=True, slots=True)
class ToolAccessPolicy:
    required_scopes: tuple[str, ...] = ()
    authorize: AuthorizationPolicy | None = None
    confirmation_required: bool | None = None  # 写工具必须显式选择
    operation_id_required: bool = False

class AuthorizationPolicy(Protocol):
    def authorize(
        self, context: AccessContext
    ) -> AccessDecision | Awaitable[AccessDecision]: ...

class DelegationVerifier(Protocol):
    def verify(self, token: str) -> Principal | Awaitable[Principal]: ...

class ReceiptProvider(Protocol):
    source: ResultSource  # 固定公开来源，命中与未命中共用
    def authorize(
        self, context: AccessContext
    ) -> AccessDecision | Awaitable[AccessDecision]: ...

    async def lookup(
        self, operation_id: str, *, principal: Principal
    ) -> OperationReceipt | None: ...
~~~

| 接口 | 调用约定 |
|---|---|
| `ToolRegistry.tool(..., access=...)` | 仅公开只读工具可省略。显式声明时使用给定的 `result` 或默认 `ToolResultPolicy()`，原结果限额、输出策略与摘要保持生效，沿用严格注册校验 |
| `AuthorizationPolicy.authorize(context)` | 同步或异步均可。只接受合法 `AccessDecision`。拒绝 → `ACCESS_DENIED`，异常、非法返回或非布尔判定 → `INTERNAL_ERROR`，均不进入业务 |
| `current_access_context()` | 有上下文返回 `AccessContext`，无上下文抛错，不给匿名默认值 |
| `create_app(..., delegation_verifier=None)` | 不传时用内置 HS256 验签器；实现可替换，业务模块不自行挑选验签器 |
| `ModuleDefinition.receipt_provider` | 可选工厂 `Callable[[ModuleContext[T]], ReceiptProvider]`。全服务最多一个，先检查声明数量和保留工具名，再实例化 |
| `get_operation_receipt(operation_id: str)` | 只读标准工具，使用 `ToolAccessPolicy(authorize=provider)`，查询无需用户确认。Provider 同时提供当前查询权限检查、固定来源和按归属查询能力 |
| `DelegationVerifier.verify(token)` | 返回 `Principal`；失败抛内部异常信号，统一映射 `UNAUTHENTICATED`，不向响应暴露原因 |
| `OperationConflictError()` | 业务通过 `app.extensions` 抛出，无参数且不携带源端内容。仅表达同归属、同操作 ID、不同指纹且本次未新增写入 |
| `record_write_dispatch()` | 写适配器在取得执行权后、首次可能产生副作用前调用一次，登记结果未明 |
| `record_write_outcome(state: ExecutionState)` | 仅依据明确源端证据报告 `COMPLETED` 或 `REJECTED`，包括查重命中已核实结论。禁止覆盖已确定的事实 |

注册期先按 `ToolMetadata.read_only` 分流，再校验策略。检查在 `mcp.add_tool` 前完成，不能因 `access is None` 跳过写工具检查。

- 只读工具不能要求确认或写入操作 ID。仅公开只读工具可省略 access，受限读必须声明动态授权，由接入评审核对数据分类。
- 写工具必须同时声明 access、可调用的动态 authorize、`operation_id_required=True`，且 `confirmation_required` 必须显式为布尔值。缺项、None 或用数字冒充布尔值均拒绝装配。
- 高风险或 `destructive=True` 必须确认。只有明确评审为低风险且 `destructive=False` 才可设 False，须在工具说明中写明原因。框架校验声明组合，风险分级由业务评审。免确认仍校验委托、当前权限、操作 ID 与幂等指纹，拒绝 service 主体写入。
- 策略须有非空 `required_scopes` 或 `authorize`，拒绝空白或重复 scope、无效钩子及非法开关。
- 声明 `access=` 时自动启用严格输入检查，注册时以 `strict_input or access is not None` 判断是否安装已有检查。无策略的公开只读工具沿用原默认值。受保护工具须设 `structured_output=True`，复用 [MCP-04 注册校验](../../src/app/core/tools.py#L239) 对具名模型、嵌套类型和 outputSchema 的约束。工具签名和说明不能因包装丢失。
- `AccessDecision` 不接受自定义拒绝文案。业务码必须为审核过的固定公开值，不能揭示对象存在性。`result_scope` 仅承载业务认可的最小字段权限，如允许字段元组。服务主体还须由钩子明确返回 `allowed=True` 且 `result_scope["public_only"] is True`。此标志由可信钩子给出，禁止从用户参数或任意声明直接复制。

### 写工具迁移

已有写工具也适用新规则。升级前盘点 `read_only=False` 的工具，补齐策略、具名返回模型、操作 ID、源端查重与核验途径。调用方先配好逐次委托、必要确认及独立的回执查询权限。无法满足时阻止装配，禁止把写入改标只读。变更公开输入输出或调用要求时提升派生服务的 `APP_SERVICE_VERSION`，更新快照、行为样例与迁移指南，保留旧版本独立端点供配套回退。Demo 0.2.0 仅作未发布回归基线。

实施时同步迁移 [MCP-02 元数据测试中的 update](../../tests/test_tool_metadata.py#L146)，保留对维护模块、破坏性与幂等提示的原断言。旧的无策略写法改为 T58 的拒绝样例，不能删除写工具覆盖。

### 结果处理前置条件

现有[结果处理器](../../src/app/core/results/processor.py#L180)检查 Schema、元数据变化和列表数量，尚不能保证下列两项。由 MCP-04 单独补强并提供回归证据，05-F 和 06 的结果集成共用，不在访问或审计层复制实现。

1. `OutputPolicy` 处理前保留可比较的公开值，处理后按同一模型复核。限于契约允许的可选字段隐藏或置空，禁止同条数替换、重排、填入原空值、篡改总数或原地修改绕过比较。业务和源端在构造公开模型前完成行过滤、计数及范围校验。若当前主体需要动态字段收窄，工具必须配置相应输出策略，缺依据即拒绝。合法权限拒绝用 `ACCESS_DENIED`，策略违反约束用 `INTERNAL_ERROR`，均不交付正文。
2. 公开模型及最终交付的 `result_meta.request_id` 须等于当前调用 ID。缓存命中和源端去重只复用业务事实，重新构建本次元数据。旧 ID 按 `INTERNAL_ERROR` 拒绝，用本次 ID 返回错误。两项失败均保留真实执行状态，已完成时为 `completed`。同步修正 [results.md 的输出拒绝示例](../../docs/results.md#输出策略授权与摘要)，不得固定填 `not_sent`。

### 配置

| 变量 | Settings 字段 / 默认 | 约束 | 敏感性 |
|---|---|---|---|
| `MCP_DELEGATION_SECRET` | `mcp_delegation_secret: Optional[SecretStr]`，默认 None | 非空时 ≥32 字符 | 敏感，加入 `CREDENTIAL_KEYS` |
| `MCP_DELEGATION_ISSUER` | `mcp_delegation_issuer`，`"agent-service-template"` | 非空，≤128 | 非敏感 |
| `MCP_DELEGATION_MAX_TTL_SECONDS` | `=300` | 1–3600 | 非敏感 |
| `MCP_CONFIRMATION_MAX_TTL_SECONDS` | `=300` | 1–3600 | 非敏感 |
| `MCP_ACCESS_CLOCK_SKEW_SECONDS` | `=30` | 0–300 | 非敏感 |

- 三份 `.env.local` / `.env.test` / `.env.production` 同步新增，每个变量上一行写中文说明 + 单位 + 敏感性（满足环境文件校验）。`MCP_DELEGATION_SECRET` 标准文件留空，只能从进程环境或 `.env.<env>.local` 注入。
- `FRAMEWORK_KEYS` 同步五个变量；`CREDENTIAL_KEYS` 加入 `MCP_DELEGATION_SECRET`，使标准配置里写非空值会被拒绝。
- 装配完成、资源启动前检查密钥。存在受保护工具（含回执工具）且采用内置委托验证器，或任一工具需要内置确认校验时，必须提供 `MCP_DELEGATION_SECRET`。替代验证器且无确认需求时只校验替代实现所需配置。缺必要配置时只报键名，禁止回退匿名或切换验证器。
- 由 `create_app` 统一选择验证器。无受保护入口时免配。替换委托验证器不替换内置确认校验，确认凭据仍按下文配置的签发方及密钥独立核验。
- Nacos 的标准文件默认停用与专项测试隔离由 [MCP-06 任务 00](../mcp-06-observability/design.md) 单独交付。当前基线 test/production 默认开启，验收进程显式注入 `NACOS_ENABLED=false` 和 `NACOS_REQUIRED=false`，并核对收集前隔离已生效。仅设置开关无法阻止 `tests/test_nacos_sdk.py` 的顶层 SDK 导入。MCP-05 不删除 SDK、不改注册模块、不调用专项入口。
- 使用标准 PyJWT 验签与解析能力，业务约束由访问层校验。当前 `uv.lock` 已含传递依赖 PyJWT 2.13.0，`pyproject.toml` 尚未直接声明。实施时在根级显式声明兼容依赖，确有依赖变更再走 `install.sh --refresh-lock` 及离线验证，禁止模块独立维护依赖。

## 数据结构

### 委托凭据（`_meta["app/delegation"]`）

~~~json
{
  "typ": "delegation",
  "iss": "agent-service-template",
  "aud": "<APP_SERVICE_NAME>",
  "sub": "<subject_id>",
  "sub_type": "user",
  "app": "<application_id>",
  "scope": ["equipment.status", "equipment.alarms"],
  "iat": 1797680000,
  "exp": 1797680300
}
~~~

- HS256，使用 `MCP_DELEGATION_SECRET`；单密钥，无 `kid`；不强制 `jti`，不做一次性消费。
- 只接受配置的 HS256 和委托用途。载荷 `typ == "delegation"`，`iss == MCP_DELEGATION_ISSUER`，`aud` 为与实际服务名精确相等的字符串。sub、app 非空，sub_type 为 user/service，scope 为字符串数组，拒绝缺失或非法字段。iat、exp 为整数秒，要求 `0 < exp - iat <= MCP_DELEGATION_MAX_TTL_SECONDS`、`iat <= now + skew`、`now < exp + skew`。拒绝 `alg=none` 及由来报决定可用算法。
- 签发范围是权限上限。仅无需即时撤权的公开用户读工具可单独使用 scope。受限读、受保护写、回执查询及要求即时撤权的工具要由钩子每次读取可信当前权限并取交集。示例使用可变权限表，撤权后即使用同一有效凭据也必须拒绝。授权来源不可用不得退回静态放行。源系统提交前仍须复核。
- 校验失败 → `UNAUTHENTICATED`，通用文案，不暴露具体失败项。

### confirmation proof（`_meta["app/confirmation"]`）

~~~json
{
  "typ": "confirmation",
  "iss": "agent-service-template",
  "aud": "<APP_SERVICE_NAME>",
  "sub": "<确认人的 subject_id>",
  "app": "<application_id>",
  "tool": "acknowledge_alarm",
  "args_digest": "sha256:<64 hex>",
  "operation_id": "<稳定操作 ID>",
  "jti": "<confirmation_id>",
  "iat": 1797680000,
  "exp": 1797680300,
  "decision": "approved"
}
~~~

- `args_digest` 计算：

  ~~~text
  canonical = json.dumps(arguments, sort_keys=True, separators=(",", ":"),
                         ensure_ascii=False, allow_nan=False)
  args_digest = "sha256:" + sha256(canonical.encode("utf-8")).hexdigest()
  ~~~

  摘要基于协议反序列化后、SDK 参数预处理前的 JSON 对象，不含 `_meta`。无参数调用双方统一使用空对象。保持键顺序无关，保留类型、显式 null、原始嵌套与字段是否提供的区别。输入不满足 JSON 约束时返回 INVALID_ARGUMENT，不尝试用转换后的参数补算。
- `sub == principal.subject_id`（且 `subject_kind=user`）；`app`、`tool`、`operation_id` 必须与本次一致；`decision` 只能是 `approved`。
- 与委托使用相同的严格时间规则，将 TTL 上限换为 `MCP_CONFIRMATION_MAX_TTL_SECONDS`。证明与委托分别校验用途、签发方和受众。`jti` 必须是非空字符串，决定必须为 approved。
- 单进程内按签发方、服务受众及 `jti` 记录已消费凭证。所有可失败的前序校验完成后，在同一锁内复核时效、查重并登记，随后进入业务。统一时钟边界 `now < exp + skew`，只有 `now >= exp + skew` 才允许清理。等待锁期间过期也要拒绝。内存记录不跨重启，不替代源端幂等。
- 对需确认的工具，没有 proof → `CONFIRMATION_REQUIRED`；proof 不合格/过期/不符/重放 → `CONFIRMATION_INVALID`；service 主体不能确认 → `ACCESS_DENIED`。

### operation_id 与指纹

- `_meta["app/operation_id"]`，正则 `[A-Za-z0-9][A-Za-z0-9._:-]{0,127}`（1–128 字符），Agent 生成，建议 UUIDv4。
- 写工具先验证 `operation_id`，需确认时再核对证明绑定。业务视图中的 `operation_id`、`args_digest` 与本次实际校验值一致。操作标识不加入写工具参数，回执查询使用独立的具名输入。
- 源端以 `(application_id, subject_kind, subject_id, operation_id)` 查找归属记录，用结构化元组 `(tool_name, args_digest)` 比较内容。禁止字符串无分隔拼接。其他归属的记录不可见，不能对外暴露其冲突或存在。
- 所有写工具都要求操作 ID。缺失或格式错误先报 INVALID_ARGUMENT，合法但与证明不匹配报 CONFIRMATION_INVALID。回执工具校验其输入参数，不接受元数据覆盖查询 ID。

### 回执模型

~~~python
class OperationReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    operation_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
    execution_state: ExecutionState
    recorded_at: datetime  # 复用 MCP-04 递归时区校验
    public_message: str | None = None
    business_reference: str | None = None

class OperationReceiptResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    result_meta: ResultMeta
    found: bool
    receipt: OperationReceipt | None

    @model_validator(mode="after")
    def check_presence(self) -> Self:
        if self.found != (self.receipt is not None):
            raise ValueError("receipt presence mismatch")
        return self
~~~

- 两层模型都通过 [公开模型校验](../../src/app/core/results/output.py#L111)，时间必须带时区。用 `build_result_meta(sources=[provider.source], data_time=...)` 在本次活动上下文创建元数据。仅当 recorded_at 代表可信回执快照时间时才用作 data_time，否则为 None。
- `lookup` 只有在 `application_id + subject_kind + subject_id` 全部匹配时返回回执。不存在和归属不符均返回 None，对外统一 `found=false, receipt=null`，使用同一来源、`data_time=None`、无引用。查不到不能推断未执行。
- 命中时校验回执 ID 与查询 ID 相同，字段仅限可公开信息，禁止包含完整业务结果。ID 不一致、模型不合法或依赖故障按安全错误返回。源端处理中以 `execution_state=unknown` 表示。
- 全服务零个提供者时不注册该工具，一个时在普通工具后以只读元数据、严格输入及 `structured_output=True` 注册。两个及以上或已存在同名业务工具时拒绝装配。多源路由由派生工程提供组合实现，框架不依次探查各模块。

### 设备示例与环境隔离

派生副本 `equipment` 的定义版本为 1.4。单进程内由设备模块登记一个共享的模拟源端实例，写入与回执使用同一份记录，沿用 `AppResources` 启停。四个工具均经授权与结果管线。以下为 1.3 → 1.4 的契约差异。

| 工具 | 输入与权限 | 成功响应 |
|---|---|---|
| `status` | 保留车间、设备两个参数，业务预查专用 | 保留 1.3 字段，逐次核对设备归属 |
| `alarms` | 保留原参数、动态范围与条数限制，可授权模型调用 | 每个授权条目增加必填 `alarm_ref`，保留 `alarm_code` 供展示。四种适配器对同一模拟事件给出同一引用 |
| `acknowledge_alarm` | 严格必填 `workshop_id, device_id, alarm_ref`，沿用设备约束。只允许经确认的用户写入，`read_only=False, idempotent=True, destructive=False` | 具名 `AcknowledgeAlarmResult`，只含 `alarm_ref: str`、`acknowledged: Literal[True]`、`result_meta: ResultMeta`，`extra="forbid"`。仅源端确认完成后返回，来源 `equipment_mock`，无可信快照时 data_time 为 null |
| `get_operation_receipt` | 业务核验专用，按操作 ID 查当前归属 | 上述 `OperationReceiptResult`。成功查询与被查操作各有独立状态 |

`alarm_ref` 是模拟源端分配的稳定不透明引用，全匹配 `[A-Za-z0-9_-]{1,64}`。公开引用与内部 `alarm_id` 分离，不复用操作 ID。提交时重新核对车间、设备、事件和当前权限。有效格式但无权、归属不符、无法唯一定位均统一拒绝，禁止按编码猜测或选择最新一条。确认摘要包括该引用。相同事件已确认时不产生第二次状态变更。调用方须更新解析和显式授权清单，新增工具不自动提供给模型。

模拟权限表、写入及回执只在 `APP_ENV=local` 且采用四种模拟读源之一时装配，HTTP 须启用 mock。若 test、production 或真实 HTTP 仍选用该模拟组合，装配失败且不建立连接。保持原真实 HTTP 读适配能力，派生项目接入真实源须另行显式替换模拟组件、审查契约并按需升版。禁止同版本按环境悄悄删工具或以模拟成功冒充真实写入。

### 错误码

在 MCP-04 的 `PublicErrorCode` 现有 11 项上追加以下 4 项，共 15 项。表内状态针对对应的前置拒绝或模拟源端未派发新写入的情形。

| 错误码 | 触发 | execution_state |
|---|---|---|
| `UNAUTHENTICATED` | 缺委托凭据/验签失败/过期/受众或类型不符 | `not_sent` |
| `CONFIRMATION_REQUIRED` | `confirmation_required` 工具没有 proof | `not_sent` |
| `CONFIRMATION_INVALID` | proof 无效/过期/不符/重放 | `not_sent` |
| `OPERATION_CONFLICT` | 同 operation_id 不同指纹 | `not_sent` |

工具错误沿用 `isError=true`、固定安全文本与 `_meta["app/tool_error"]`，字段包括 code、execution_state、request_id 和可选 business_code。入口 Bearer 失败仍为 HTTP 401。不能将验签原因、异常或对象存在性写入错误。

访问层拒绝显式构造 `ToolFailure`，避免被 `ResultProcessor.classify` 在输入阶段误归为参数错误。在依赖明确拒绝、业务已完成或结果未知时分别保留 rejected、completed、unknown。字段策略拒绝可使用现有 `DependencyError(QUERY_SCOPE_DENIED, 实际执行状态, 固定安全文案)`，由公共管线映射为 ACCESS_DENIED。未经发送才使用 not_sent。

业务模块不得导入 `ToolFailure`。由 `core/tools.py` 在业务包装器的通用异常分类之前捕获 `OperationConflictError`，仅在写操作明确尚未产生新派发时生成固定文案、`OPERATION_CONFLICT/not_sent` 和空业务码。其他阶段误抛按内部错误处理，已有派发证据不得降级。普通 `BusinessError(business_code="OPERATION_CONFLICT", ...)` 仍映射为 `BUSINESS_ERROR`。

## 关键流程

### 一次受保护 tools/call

**接入点一，`ServiceMCP.call_tool`。** 保留 ASGI 入口的 Bearer 和 SDK 的 Host/Origin 防护。[工具调度入口](../../src/app/core/tools.py#L79) 对无策略的公开只读调用保持 legacy 或原 result 路径。受保护调用复用本次分派的公开 request_id，若没有外层观测入口则自行生成一次。在 `bind_result_call` 内验证当前请求的委托，并在 SDK 首次处理参数前保存操作所需的原始摘要。此时不使用未校验参数授权。严格检查未声明字段，再由 SDK 一次完成模型转换与默认值填充。

**接入点二，`ToolRegistry._wrap_result_tool`。** 复用[业务包装位置](../../src/app/core/tools.py#L173)。对受保护工具构造保留签名和返回注解的异步包装器，以便等待异步授权。仅轻量同步钩子直接调用，返回 awaitable 时等待。业务函数按原同步或异步约定仅调用一次，阻塞外部依赖仍按 MCP-03 处理。权限来源、业务执行和回执查询如需外部资源，均使用 MCP-03 的 provider、CallRunner 和剩余预算，阻塞 SDK 使用受限执行器。不得把权限查询计作业务派发。

~~~text
已验证身份 + SDK 校验后业务参数
    → 构建不可变授权视图
    → required_scopes 与当前权限、对象范围复核
    → 写工具检查 operation_id，需确认时核对确认人、工具、参数和有效期
    → 准备只读业务视图及最小 result_scope
    → 需要确认时原子消费 jti，立即进入业务
    → ResultProcessor.process 和 OutputPolicy
    → 错误归类、提交授权事实、finally 恢复上下文
~~~

授权视图只含实际执行的业务字段，排除 SDK 注入的上下文参数。冻结值应保留模型字段、默认值与业务语义，不能让钩子修改实际执行对象。先向钩子传入不含未核实操作信息的快照，校验成功后生成新的业务视图，不在共享对象上原地添加字段。只读查询无写入标识，回执工具使用其已验证的查询参数。

### 授权与输出生命周期

1. 先核对 required_scopes，再调用当前授权钩子。仅静态 scope 路径不承诺立即撤权。敏感读取、写入及回执授权分别核对当前工具、主体、应用和对象。服务主体未获显式公共只读许可时拒绝，未知范围默认拒绝。
2. 只有验证通过的调用才向业务暴露 `current_access_context()`。用 `request_context.result_scope` 绑定最小权限投影，输出侧沿用 [OutputContext.scope](../../docs/results.md#L121)，禁止从原始参数、HTTP 头或未验签载荷构造权限。无证据时受限字段策略拒绝。
3. 结果处理按既有顺序校验公开模型、收窄字段、校验列表和字节限制、最终交付。输出策略只能收窄已允许数据，必要字段无法交付则安全拒绝。业务已完成时不得改写为 not_sent。
4. 调用外层持有上下文令牌，覆盖业务执行、输出、错误映射及最小观测快照。每次调用隔离旧值，所有出口按相反顺序恢复；没有活动调用时访问器抛错。同步异常、模型失败、取消均覆盖，取消继续传播，不把授权视图泄露给后台任务。

### 确认与写入

1. 需确认时，Agent 等待用户同意，绑定最终参数、工具、当前主体、应用与稳定操作 ID。拒绝或等待超时不发送。确认操作同时带委托、操作标识、确认证明，工具签名不添加 confirmed。
2. 当前授权优先于证明复核，撤权、无权或服务账号试图确认均拒绝。先验证操作标识，再校验证明。原始参数摘要只做绑定，授权基于 SDK 校验后的实际值。若更改后的参数本身非法，优先报 INVALID_ARGUMENT。
3. 原子消费之前的任何失败均不得消耗该确认。消费后即使业务异常、写入未知或调用取消也不能重放。同一证明的并发竞争只有一个调用可以执行。

### 源端幂等与回执

模拟源端在同一临界区内检查归属键、比较指纹并登记处理中状态。只有首次成功登记者取得执行权，离开临界区后执行一次副作用。另一个有效证明可通过授权门，但不应获得第二次写入权。

| 登记状态 | 本次处理 | 新增副作用 |
|---|---|---|
| 无记录 | 原子登记处理中，仅登记成功者执行，完成后原子保存回执 | 最多一次 |
| 同指纹已完成 | 复用源端业务事实，按本次请求和当前权限重新生成公开结果 | 0 |
| 同指纹处理中或结果不明 | 返回未知状态或回执查询指引，保留登记 | 0 |
| 同指纹已有明确拒绝或未发送结论 | 返回已登记事实，不自动再次执行 | 0 |
| 同归属键、不同指纹 | 进入新副作用之前返回 OPERATION_CONFLICT | 0 |

模拟响应丢失时先保存源端真实完成事实，再让调用端观测到超时。取消或异常不得把可能已发送的记录误删为未执行。查询回执仍需授权，查询成功与被查操作的最终状态独立。已完成按事实反馈，未知、无记录或查询失败转人工核实。只有经核实允许重提时才重新授权并重新确认，沿用同一逻辑操作标识。

### 写入执行证据

MCP-05 的 05-F 负责把执行证据接到 MCP-03 的业务适配路径。复用 `ExecutionState`，每次工具调用只保存一份事实。`core/request_context.py` 管理绑定，`core/execution` 负责记录，MCP-04 负责错误映射，MCP-06 只读取冻结结果。当前 [CallRunner](../../src/app/core/execution/runner.py#L361) 的取消分支没有派发证据，此项为待实施依赖。

| 触发点 | 谁提供证据 | 本次写入状态 |
|---|---|---|
| 授权失败、队列取消、操作冲突，能证明尚未派发 | 调度或准入层 | `not_sent` |
| 准入后、首次可能产生副作用之前 | 写适配器在实际发送、提交阻塞 SDK 或模拟源端执行前登记 | `unknown`，直至获得可靠结论 |
| 业务协议明确拒绝或已核实完成，包括命中已完成的幂等记录 | 写适配器依据源端事实更新 | `rejected` 或 `completed` |
| 客户端取消、响应丢失、输出被拒绝 | 读取已有证据，不改写历史 | 已知完成或拒绝保持原值，可能已派发且未核实保持 `unknown` |

适配器通过 `app.extensions` 提供的受限写入记录接口报告派发与源端结论。接口仅允许当前写调用报告这两类事实，不接受状态任意赋值、ID、正文或审计标签。调用进入业务后没有可靠证据时保守按 `unknown`，禁止仅凭进入函数、消费证明、HTTP 状态或副作用计数推断。权限读取、查重和回执查询均不触发写派发。子任务共享本次记录，阻塞调用在提交前由调用线程登记。终态冻结后迟到结果只能更新源端回执，禁止修改已发事件。取消原样传播，无协议响应时只保留本端事实。

### 与 MCP-06 的协作

MCP-05 不直接依赖未落地的观测组件。由调度层在每个通过、拒绝和异常出口提取受控事实，交给 [MCP-06 的 AccessObservation](../mcp-06-observability/design.md#61-事件契约)。即使身份校验在建立 AccessContext 之前失败，也要保留该阶段结论。无观测实现时，授权和确认步骤保持不变。

共同修改 `core/tools.py` 时，05-F 只负责校验、业务包装和写入证据，06 的任务 06 负责 SDK 外层与唯一终态。应用工厂同时保留 `delegation_verifier` 和 `audit_sink` 两个可选注入点。公开 ID 沿用[统一调用约定](../mcp-06-observability/design.md#调用上下文与执行证据)。

| 提供时机 | 允许传递的事实 |
|---|---|
| 身份、授权、确认 | 分别为 authentication_status、authorization_status、confirmation_status。只取 not_required、not_evaluated、passed、denied、error；无策略、未到达和拒绝须区分 |
| 主体验证后 | subject_kind、允许公开的 application_id。主体仅在可信转换点交给任务 6 脱敏为 subject_ref，未验证声明不得生成引用 |
| 已校验的写操作或回执查询 | 由任务 6 在可信边界生成 operation_ref。相同归属与操作使用相同引用，禁止把原始 ID 写入观测事件 |
| 回执结果 | receipt_found、receipt_execution_state。未命中时为 false 和空值，未查询时两者均为空 |
| 结束 | 与任务 4 共用 request_id、公共错误、失败阶段和真实执行证据。任务 6 负责唯一终态与计数 |

权限投影、完整主体对象、证明、委托、jti、摘要、原始参数和回执正文均不得进入观测快照。前置拒绝未执行业务，输出拒绝可能已完成执行，审计和协议均须保留这一区别。

## 测试设计

### 接缝与覆盖

- **最高接缝**：通过实际挂载的 `/mcp` 与官方 MCP 客户端调用。用 `create_app(settings=..., business=...)` 装配测试业务模块，经同一 HTTP 传输发 `tools/call`。测试判断工具列举、`isError`、`_meta["app/tool_error"]`、`structuredContent` 与业务调用计数，不依赖内部字段名或调度顺序。
- **分阶段计数**：分别记录授权查询、业务函数、上游尝试、实际副作用、回执查询。前置拒绝断言业务及执行依赖为 0。业务后拒绝按已执行证据断言。重复操作可以进入业务去重，必须验证副作用未增加。
- **纯函数**：只对 `args_digest` 的规范化、`ToolAccessPolicy` 的注册校验等确定性逻辑做单元测试。
- **复用已有接缝**：官方客户端协议测试、工具契约快照、装配错误测试、设备四数据源验证；新增 `tests/test_access_*.py`。测试用 `tests/support/` 里的本地 HS256 签发器，`tests/support/` 不进入公开 API。
- **复用已有接缝**：`access=` 自动启用结果管线，`OutputContext.scope` 只读取可信投影。沿用结果处理与并发隔离测试，使用可变权限表、可控时钟及并发屏障。任务 6 集成前用安全事实替身，接入后复核真实审计与唯一 request_id。

### 验收矩阵

| 编号 | 故事 | 决策 | 验证入口与通过条件 |
|---|---|---|---|
| T01 | 2 | D02 | 现有 Bearer 缺失/错误 HTTP 401；Host/Origin 回归；test/prod/非回环强制 Bearer，local 回环可免 |
| T02 | 3、4、5 | D03 | 合法 delegation → Principal 四字段正确；scope 生效 |
| T03 | 3、4 | D02、D03 | 受保护工具无 delegation → `UNAUTHENTICATED`、`not_sent` |
| T04 | 5 | D03 | 错签、算法不符、错 typ、畸形 scope 或主体字段返回 UNAUTHENTICATED，验证替换验签器的同等边界和拒绝语义 |
| T05 | 5 | D03 | 缺时间、非整数、exp ≤ iat、超 TTL、iat 超前或到达 exp + skew → UNAUTHENTICATED |
| T06 | 5 | D03 | `aud`/`iss` 不符 → `UNAUTHENTICATED` |
| T07 | 4、14 | D06 | 并发两个主体调用 ContextVar 不串号，结束后正确 reset |
| T08 | 2、3 | D02 | `tools/list` 不需要身份，`inputSchema` 不出现凭据字段 |
| T09 | 7、12 | D04、D05 | 缺 `required_scopes` → `ACCESS_DENIED`、`not_sent` |
| T10 | 8、20 | D04、D08 | authorize 得到 SDK 已校验只读参数与本次公开 ID，无法修改嵌套执行值。业务收到正确 operation_id、args_digest，未校验值不可见 |
| T11 | 9、12 | D04 | 无权与对象不存在同为 ACCESS_DENIED，固定文案和业务码不可区分，不返回伪空数据 |
| T12 | 9 | D04 | 钩子抛错、权限来源异常或返回非法判定 → INTERNAL_ERROR/not_sent，不进入业务，不回退静态放行 |
| T13 | 9、34 | D05、D10 | 身份、输入、授权、操作 ID 或确认前置失败 → 业务和执行依赖均为 0。单独统计权限查询，检查早退阶段状态及无未验证主体引用 |
| T14 | 11、13 | D06 | 两个不同授权范围主体调同一工具只返回各自获准数据；服务账号仅显式 public 范围 |
| T15 | 14 | D04、D06 | 模拟可信权限先允许再撤销，同一未过期委托再次读取立即 ACCESS_DENIED，业务计数不增加 |
| T16 | 13 | D04、D06 | service 即使钩子允许，未提供可信 public_only=true 仍拒绝。显式允许仅交付公共范围，请求参数不能自授 |
| T17 | 15 | D06 | OutputPolicy 只接收最小 scope，缺依据时拒绝。验证可选字段收窄、禁止扩大结果、必填字段不能合法交付时 ACCESS_DENIED |
| T18 | 10 | D06 | `current_access_context()` 有值、无上下文抛错 |
| T19 | 16 | D07 | `confirmation_required` 无 proof → `CONFIRMATION_REQUIRED` |
| T20 | 16 | D07 | 合法 proof → 成功进入业务一次 |
| T21 | 17 | D07 | 改动仍属合法的嵌套值、类型或 null → CONFIRMATION_INVALID；输入本身非法 → INVALID_ARGUMENT。仅调整对象键顺序不改变摘要 |
| T22 | 17、19 | D07 | `sub`/`app`/`tool`/`operation_id` 不符 → `CONFIRMATION_INVALID` |
| T23 | 19 | D07 | 非法期限、超 TTL、错用途或超过接受窗口 → CONFIRMATION_INVALID |
| T24 | 18、34 | D07 | 同一 jti 串行重放和并发竞争，仅一次进入业务，后续 CONFIRMATION_INVALID |
| T25 | 19 | D07 | 前序校验失败不消费 `jti`；通过后只消费一次 |
| T26 | 18 | D07 | 消费后业务失败/`unknown`，同 proof 不能再使用 |
| T27 | 19 | D04、D07 | 给定有效委托与 proof，撤销动态权限后再发 → ACCESS_DENIED，业务未执行、proof 未消费 |
| T28 | 16 | D07 | 模型传 `confirmed` 等多余字段 → `INVALID_ARGUMENT`；Schema 不含它 |
| T29 | 19 | D07 | `service` 主体验证 proof → `ACCESS_DENIED` |
| T30 | 20 | D08 | 缺 `operation_id`/格式错 → `INVALID_ARGUMENT` |
| T31 | 20、21 | D08 | 新有效确认、同归属同指纹 → 源端复用，不重复副作用，返回当前调用的 request_id 和经当前权限处理的结果 |
| T32 | 21 | D08、D10 | 新证明正确绑定修改后的参数，同归属同操作 ID 不同指纹 → OPERATION_CONFLICT/not_sent，新增写入为 0 |
| T33 | 22、35 | D09 | 模拟完成后响应丢失 → unknown，回执查询成功并指示 completed。处理中、查无或查询异常均不自动重写，异常不冒充查无 |
| T34 | 23 | D09 | 已获查询权限的其他应用或主体与不存在时均为 found=false、receipt=null，来源同一，剔除调用标识和生成时间后公开内容一致 |
| T35 | 24 | D09 | 零 provider 无回执工具，单 provider 注册一次；同名冲突装配失败。只读、需授权、无需确认，输入操作 ID 不能由元数据替换 |
| T36 | 25 | D09 | 无自动重试；重新确认同 `operation_id` → 源端幂等原结果，不再副作用 |
| T37 | 1、6、33 | D01、D04 | 默认 Demo 0.2.0 快照不变。在同一应用混合注册受保护工具、公开只读旧工具和仅启用 result 的公开只读工具，后两者无委托仍保持原协议行为，不能继承前一调用的授权范围 |
| T38 | 29 | D13 | equipment 1.4 快照四工具（status、alarms、acknowledge_alarm、get_operation_receipt） |
| T39 | 29 | D13 | equipment 四数据源原读路径仍通过 |
| T40 | 28 | D14 | 官方客户端 initialize/list/call 成功（含 `_meta`） |
| T41 | 31 | D06、D07、D14 | 在秘密、原始参数和受限字段注入唯一标记，扫描 structuredContent、content、错误元数据、日志及验收脚本输出。禁止泄露，明确契约允许的公开字段单独核对 |
| T42 | 26、27 | D04、D11 | 内置委托或确认校验缺必要密钥则启动失败，无保护工具免配。核对五项配置的边界和脱敏。空策略、重复 scope、非法确认组合、受保护写缺动态钩子、未启用结构化输出均拒绝装配。省略 strict_input 仍通过 T28 |
| T43 | 29、33 | D01、D13 | 派生 / 构建 / 解包通过，不泄露秘密 |
| T44 | 30、33 | D14 | 客户端 2.3.0 → 服务端 1.30.0，验证三键逐次传递、错误 _meta 与正常结果独立校验。记录实际版本，禁止凭据回显 |
| T45 | 28、32 | D01、D14 | 双平台常规验证、equipment 派生验证、快照和派生脚本通过，默认不收集 Nacos 专项、不加载 SDK、不连接注册中心 |
| T46 | 7、14 | D03、D04 | 用同一旧凭据分别调用静态公开读和动态受限读。改变可信当前权限，只有动态策略承诺立即拒绝。验证新授权不能扩大旧委托范围 |
| T47 | 13 | D04、D06 | 仅声明 required_scopes，服务账号持有全部 scope 仍被拒绝，业务调用为 0；对照明确公共范围的钩子可放行 |
| T48 | 18、19、20 | D05、D07 | 分别缺失和传非法操作 ID，均 INVALID_ARGUMENT。更正为证明绑定的合法 ID 后同一 proof 仍可成功一次 |
| T49 | 20、21、34 | D07、D08 | 同归属、相同参数与操作 ID，两个不同有效 jti 同时提交。以屏障暂停首次执行，重复请求观察处理中或已存结果，最终只有一次副作用和一份回执 |
| T50 | 24、29 | D09 | 严格两层模型及带时区时间可注册并交付。缺 result_meta、开放嵌套模型须装配失败；无时区、found 与回执不符、错误操作 ID 不得成功交付。核对未命中来源 |
| T51 | 24 | D09、D12 | 两个模块声明 provider 时装配报错，无隐式优先级或扇出查找。多模块共用一个提供者正常注册 |
| T52 | 13、23 | D08、D09 | 同应用同 subject_id 的 user 和 service 分别通过各自允许的查询门限，公共范围的 service 查询不得读到用户记录。与同主体查不存在记录的公共响应一致 |
| T53 | 15、35 | D06、D10 | 模拟源端已执行，必需字段在输出阶段被拒。断言业务和上游均执行一次、ACCESS_DENIED/completed、无业务正文。观测阶段为 output_processing，保留完成证据 |
| T54 | 8、9 | D04、D05 | 同步业务工具配异步授权钩子，覆盖允许、拒绝、抛错、取消。等待完成才可调用业务，允许恰好一次，其余零次，工具 Schema 保持不变 |
| T55 | 8、17 | D05、D07 | 使用 SDK 转换、默认值和嵌套参数样例。授权视图与业务实参语义一致；缺省和显式传值即使最终值相同也分别绑定原始摘要 |
| T56 | 10、15、34 | D05、D06、D12 | 成功、输出拒绝、异常和取消路径验证权限投影在处理期有效，退出恢复。并发调用不串主体，观测替身只接收安全事实且公开 ID 一致 |
| T57 | 18、19 | D07 | 可控时钟分别验证 skew=0 时到 exp 即失效，skew>0 时 exp 前消费的证明在偏差窗口内仍不可重放。同期限未消费证明在窗口内可用，到 exp + skew 即失效，锁等待跨界也不得执行 |
| T58 | 6、13、16 | D04 | 写工具分别省略 access、动态授权、操作 ID 要求或确认选择，破坏性写声明免确认，均在装配时拒绝。显式低风险免确认仍须授权、操作 ID 与去重，service 写入为零 |
| T59 | 5、26 | D03、D11 | 无受保护入口免配。仅替代委托验证器且无确认时不要求共享密钥。增加需确认工具后缺密钥启动失败，替代验证器失效不回退 |
| T60 | 11、17、29 | D07、D13 | 同一设备两次同码告警，四种模拟读源交付稳定且不同的引用。确认一条只改变该条。更改为另一获准引用须重新确认，跨设备或无权引用拒绝。核对成功模型与快照 |
| T61 | 29、33 | D13 | local 模拟组合可装配。test、production、local 真实 HTTP 混用模拟授权、写入或回执均在连接前失败，不降级为残缺清单 |
| T62 | 15、34 | D06、D10 | 同条数替换、重排、空字段补值、原地篡改及缓存旧 ID 均不交付。错误使用本次 ID 且已完成证据保留。合法置空与复用事实重建元数据均通过 |
| T63 | 21、35 | D08、D10 | 只经 app.extensions 抛操作冲突异常得到 T32 结果，普通同名业务码不提升。已有派发证据时不得误报未发送 |
| T64 | 22、34、35 | D05、D10 | 用屏障分别在排队、已派发、源端已确认完成后取消，执行证据依次为 not_sent、unknown、completed。覆盖阻塞迟到结果、回执核实、不重放和终态不回写，与任务 6 T38 联验 |

### 验收入口

1. 以下为实施后的验证计划。先完成 MCP-06 任务 00 的收集隔离，再在根目录使用 `bash ./verify.sh`、`.venv/bin/python scripts/contract_snapshot.py` 和 `.venv/bin/python scripts/verify_derivation.py` 校验 Demo 与通用模板。Windows 使用对应 PowerShell 入口。常规验证不运行 Nacos 专项。
2. 用 `.venv/bin/python examples/equipment/verify.py` 创建[临时派生副本](../../examples/equipment/verify.py#L563)，在副本启用示例并将三份配置和快照期望改为 1.4。仅在该副本中运行 `scripts/contract_snapshot.py --snapshot tests/contracts/equipment-tools.json`。根目录的 `--snapshot` 只改变快照路径，不能切换应用装配。
3. 示例验证器会清理 MCP_* 等宿主变量。在清理后为测试、快照、四种读适配、解包和独立客户端探测分别显式注入测试配置，签发器与服务使用同一临时测试密钥。测试夹具若再次清空环境，须在夹具内提供隔离值。调用时逐次传递委托及必要确认，更新旧的无身份调用断言。构建使用无真实凭据的标准文件，解包运行时再注入，禁止把密钥写入脚本参数、快照、日志、包或验收报告。
4. 各验收进程设置 `NACOS_ENABLED=false`、`NACOS_REQUIRED=false`。如已集成任务 6，按环境提供独立的测试指标令牌、审计密钥或合法的关闭配置。SDK 跨版本专项单列版本与结果，未执行时明确标记。真实 Agent、Nacos、模型与外部业务系统不参与常规验收。

## 实施顺序

| 编号 | 任务 | 依赖 |
|---|---|---|
| 05-A | 访问模型、只读上下文、配置字段、公共导出与根级依赖声明 | MCP-04 基线。独立组件不依赖任务 00 |
| 05-B | PyJWT 委托验签、可替换验证器和时间校验 | A |
| 05-C | 静态 scope、动态授权、服务账号默认拒绝与最小权限投影 | A |
| 05-D | 确认证明、摘要、原子消费和完整有效窗口 | A |
| 05-E | 操作 ID、归属键、严格回执模型、单 provider 装配与回执工具 | A |
| 05-F | 两处调用接入、冲突映射、权限投影、MCP-03 写入证据及观测接口 | B、C、D、E。结果集成须先满足 MCP-04 两项补强 |
| 05-G | equipment 动态权限、并发幂等模拟源、回执、1.4 派生快照与探测凭据 | F |
| 05-H | 文档、迁移、安全测试、跨版本验证、派生/构建/解包 | F、G、任务 00 默认验证隔离 |

- 先完成 A，再并行 B–E，随后 F、G、H。公共调度与任务 6 的 SDK 外层适配共同核对，避免重复包装或生成两个 request_id。
- 在 F 前探测锁定 SDK 的 `RequestContext.meta`、校验后调用点、异步包装器签名及错误响应兼容性。跨版本专项单独记录。发现接入差异时先核对 D05 和公开协议，不得退回原始参数授权或跳过确认。

## 评审修订与待验证事项

| 评审项 | 修订落点 | 验收 |
|---|---|---|
| S01、P05 | 严格回执模型、唯一提供者和主体类型隔离 | T34–T35、T50–T52 |
| S02–S04、P06 | SDK 两处接入、最小输出权限和执行后拒绝 | T13、T17、T53–T56 |
| S05 | 派生副本、临时密钥、默认验证隔离 Nacos | T37–T45 |
| P01、P04 | 静态权限边界、动态撤权与服务主体显式公共范围 | T14–T16、T27、T46–T47 |
| P02、P03、P07 | 校验后传递操作信息，原子消费与源端去重分离 | T10、T19–T33、T36、T48–T49、T57 |
| P08 | 与任务 6 共享安全观测事实、错误阶段与公开标识 | T13、T41、T53、T56 |

- 已按静态评审修订设计。未实施访问控制，尚无 T01–T64 运行证据。
- SDK 接入、跨版本联调、真实性能和制品验证须在对应实施阶段补充证据。
- 任务 6 未接入时，安全事实用替身验收。接入后复核真实审计，不将模拟结果当作跨端联调结论。

## 修订记录

| 日期 | 改动 | 原因 |
|---|---|---|
| 2026-12-19 | 建立 MCP-05 初版设计：14 项决策组、45 条验收、8 个实施任务、五个配置与 4 个新错误码 | 基于 58 项已确认设计决策，衔接 MCP-04，交付身份传递、授权、确认与回执设计 |
| 2026-12-20 | 按当前 MCP-04 实现和 MCP-06 设计修订接口、权限、执行顺序与验收，保留原编号并补 T46–T57 | 落实 S01–S05、P01–P08，精简重复输出上下文、自定义拒绝文案、多提供者路由及验签实现 |
| 2026-12-20 | 跨需求复核，补 T58–T64 | 写工具显式策略、密钥按需校验、冲突映射、事件引用与环境隔离、结果依赖和取消证据 |
