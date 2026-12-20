# MCP-06 调用审计、日志与运行保障设计

对应[规格 Q1–Q89](spec.md)。MCP 基线 `5206782`，Agent 基线 `8bd1b3d`。本文描述拟实施方案，所有测试均为待执行的验收要求。文中接口名、事件字节上限、下游头名和恢复间隔属于实施建议，需通过相应兼容性用例验证。

## 1. 基线与改动边界

| 现有实现 | 设计落点 |
|---|---|
| [应用装配](../../src/app/core/application.py) 用 `create_app` 创建单实例 FastMCP、共享资源、执行监督器和私有指标注册表 | 继续使用 `src/app/main.py`、端口 18082 与 `/mcp`。只扩展装配参数及现有 lifespan，保留资源启停和 `session_manager.run()`。 |
| [安全入口](../../src/app/core/security.py) 回显或生成 HTTP `X-Request-ID`，401 发生在上下文绑定前 | 在现有响应包装处观测入口拒绝，直接使用已清洗的局部 HTTP 标识。保留真实 transport 的 Bearer、Host、Origin 与 DNS rebinding 防护。 |
| [注册与调度](../../src/app/core/tools.py) 的 legacy 分支先返回，只有 result 分支分配公开 ID。[装配](../../src/app/core/modules.py) 已有工具归属表 | 公开 ID 提前到单次工具请求。注册成功后保留只读归属与读写属性，不引入第二套工具发现机制。 |
| [结果处理](../../src/app/core/results/processor.py) 已有阶段、`ToolFailure`、`_final_render` 和 `result_size` | 在既有最终计量点产生统计，保留实际代码中的 `PublicErrorCode`。任务 5 文档中的 `ToolErrorCode` 指同一概念，不新增平行枚举。 |
| [任务 5](../mcp-05-access-control/design.md) 已设计 `Principal`、`AccessGate`、`AccessContext`、回执与四个新增错误码 | A 阶段只定义安全信息边界和测试替身，不依赖尚不存在的 `core/access`。B 阶段由任务 5 提供可信检查结果。 |
| [Agent audit.py](../../../agent-service-template/backend/app/framework/tools/audit.py) 用 `Invocation` 保存逐次状态，[runtime.py](../../../agent-service-template/backend/app/framework/tools/runtime.py) 在 finally 结束调用，[mcp_transport.py](../../../agent-service-template/backend/app/framework/tools/mcp_transport.py) 先核对清单再调用 | 沿用扁平文件、每次调用一个状态对象、单点终态与传输分离。Agent 目前未传二元标识，本文给出未来适配契约，不改 Agent。 |
| [MCP 锁文件](../../uv.lock) 为 1.30.0，[Agent 锁文件](../../../agent-service-template/backend/uv.lock) 为 2.3.0 | 服务端按锁定版本设计。两端真实互通仍需 C 阶段验证，不升级 SDK。 |

## 2. 任务 00 · 先隔离 Nacos

1. 当前 Settings 和 `.env.local` 默认关闭，`.env.test`、`.env.production` 当前开启。目标是三份标准文件均 `NACOS_ENABLED=false`，同步将标准 `NACOS_REQUIRED` 设为 false，保留所有键、注释、校验与依赖。显式环境覆盖仍优先，升级时检查遗留覆盖。恢复生产注册时须重新明确 required 策略。
2. [适配器](../../src/app/core/nacos/client.py) 已在方法内延迟导入 `v2.nacos`。优先保留该机制。允许保留关闭的内部注册对象及既有 `capabilities.nacos=disabled`，不得构造 SDK 客户端、解析凭据发起连接、注册、发现或执行外部探测。关闭项不影响 `shared.ready()`，从本期指标中排除注册中心。显式启用时保留原有 Host 覆盖校验、启动失败及 readiness 行为。
3. 当前 [verify.sh](../../verify.sh) 无参数运行整个 pytest，[Windows 入口](../../windows/verify.ps1) 调用 [Verify-Python](../../windows/project.ps1)。`tests/test_nacos_sdk.py` 顶层导入 SDK，单纯按 marker 过滤仍会导入。建议将专项测试集中到 `tests/nacos/`，连同 `test_config.py` 中的注册端点用例迁移；默认在收集前忽略该目录。保留通用测试里的禁用保护、契约快照和打包白名单断言。直接运行 pytest 同样默认排除专项目录，显式模式由统一选择逻辑打开。
4. 复用 `tests/support/protocol.py` 的工厂禁用保护。在全新解释器阻止 `v2.nacos` 及子模块导入，启动固定地址服务，完成健康与官方客户端调用。即使本机装有 SDK 也应通过。隔离测试不接触真实配置或部署。

| 目标入口 | Linux | Windows 建议形式 | 范围 |
|---|---|---|---|
| 默认 | `./verify.sh` | `windows/verify.ps1` | 常规静态检查与测试，收集前排除专项 |
| 专项 | `./verify.sh --nacos` | `windows/verify.ps1 -Nacos` | 仅显式运行离线专项，假客户端及 SDK 兼容测试 |
| 完整 | `./verify.sh --all` | `windows/verify.ps1 -All` | 常规加离线专项，禁止连接真实环境 |
| 真实注册 | `scripts/verify_nacos.py` | 沿用对应独立入口 | 此次不运行、不改造。未来明确环境后单独验收 |

新参数是拟新增行为。互斥参数、未知参数应报错，双平台传递测试退出码。任务 00 独立评审，常规开发无需跑专项。恢复接入不改变审计与业务模块。

## 3. 模块与依赖

保留 `src/app/observability/`，沿用三个现有文件，计划增加五个同级模块。以下为职责，不要求每个模型独立成文件。

| 文件 | 职责 |
|---|---|
| `models.py` | 冻结的关联视图、观测快照、终态、事件版本与有限枚举。无业务、SDK 或网络依赖。 |
| `correlation.py` | 逐字段解析、只读调用视图、受信下游扩展头构造。上下文变量仍由 `core/request_context.py` 集中管理。 |
| `observer.py` | `ToolCallObserver`、单次状态、阶段证据、计时、一次性归并。仅接收受控值。 |
| `redaction.py` | 标识白名单、HMAC 分域处理、字段限制、诊断安全转换。 |
| `audit.py` | `AuditRecorder`、`AuditSink`、`JsonLogAuditSink`、队列与消费者监督。 |
| `logging.py` | 扩展现有记录工厂及第三方降噪措施，按用途路由日志，避免重复安装与双重输出。 |
| `metrics.py` | 保留 `AppMetrics` 私有注册表，提供有限标签、资源快照和关闭时的空操作路径。 |
| `http.py` | 指标路径、独立认证与 Prometheus 响应。 |

`core/application.py` 负责组合。`core/tools.py` 隔离 SDK 版本适配，`core/results` 只报告已知证据。观测层不导入业务模块、完整访问上下文或 Agent 包。若观测模型需要引用执行枚举，限制为无反向依赖的叶模块。业务经 `app.extensions` 读取调用视图，无写入 API。

### 建议接口

~~~python
@dataclass(frozen=True, slots=True)
class ToolCallContext:
    request_id: str
    run_id: str | None
    invocation_id: str | None

def current_call_context() -> ToolCallContext: ...

class AuditSink(Protocol):
    async def write(self, event: ToolAuditEvent) -> None: ...

def create_app(settings=None, *, resources=None, business=None,
               nacos_client_factory=None, audit_sink=None) -> FastAPI: ...
~~~

应用装配只追加可选关键字，保留后续任务 5 的 `delegation_verifier` 接缝。调用外读取视图建议抛 `RuntimeError`，框架内部允许查空。`AuditSink` 仅应用装配层可注入。若派生实现需要外部客户端，由 `core/resources.py` 注册管理，消费者停止后再关闭相关资源。

## 4. 跨端契约与请求关联

### 4.1 调用示例

官方 v1 `ClientSession` 在初始化及工具发现后发起以下两次调用。Agent 侧未来适配点为 `Invocation → runtime._call → transport.call → client.call_tool(meta=...)`。模型发起与业务指定调用使用同一规则，调用参数由框架生成。

~~~python
for invocation_id in ("I001", "I002"):
    await session.call_tool(
        "echo", arguments={"text": "probe"},
        meta={"app/run_id": "R001", "app/invocation_id": invocation_id},
    )
~~~

`meta` 对应 `params._meta`，可与任务 5 的 `app/delegation`、`app/confirmation`、`app/operation_id` 并存。只读取允许的键，不转储整个对象，不经用户参数或共享请求头补齐。不得修改确认摘要输入。

| 标识 | 产生与处理 | 使用边界 |
|---|---|---|
| `run_id` / `invocation_id` | Agent 提供。字符串全匹配 `[A-Za-z0-9][A-Za-z0-9._:-]{0,127}`，不做隐式类型转换。缺失为空，显式 null、空值、非法类型或越界丢弃该项并计数 | 仅追踪。每次实际发起新调用分配新的 invocation_id，工具调用失败不自动重试 |
| `http_request_id` | 沿用 `RequestSecurityMiddleware` 对 `X-Request-ID` 的 1–128 位白名单和回显规则。不合法时换成本地 UUID，非法原文不留存 | 传输链路，可复用。入口拒绝时也可用。JSON-RPC ID 另属协议 |
| `request_id` | 每次工具分派新建 `uuid4().hex`。直接调用的内部测试路径在没有活跃调用时才创建独立上下文 | 与结果成功 `result_meta.request_id`、失败 `_meta["app/tool_error"].request_id`、任务 5 `AccessContext.request_id` 同值。legacy 不新增返回字段 |
| `operation_id` | Agent 按逻辑操作保持稳定。由任务 5 校验归属、指纹与授权，回执工具从已验证输入取得 | 仅在可信边界转换成 `operation_ref`。不可代替调用标识，不从任意入参提取主体或操作信息 |

#### 联合测试向量

| Agent 行为 | MCP 应有事实 |
|---|---|
| R001/I001、R001/I002 并发调用同一工具，共用 HTTP 关联值 | 两条不同公开请求 ID 的终态，分别保持对应的调用 ID |
| 未提供 meta 或仅提供合法 I003 | 本地请求 ID 仍存在，缺的字段为 null，不报非法 |
| R001 合法，调用标识为含换行字符串或数组 | 保留 R001，调用标识置空，安全计数 +1，不写原值 |
| Agent 在派发前拒绝或用户未确认 | MCP 无调用记录。若已到入口但 Bearer 无效，只留传输安全事件 |
| 写入已完成但响应丢失 | Agent 可为 unknown，MCP 可为 success。新调用查询同一操作的回执，原记录不改写 |
| 允许重新发起同一操作 | 同一 Run 内运行 ID 不变，调用和请求 ID 更新，操作标识按任务 5 保持稳定。须重新满足授权与确认，不自动重放未知写入 |

Agent 当前的 `denied/invalid_arguments/not_sent` 若发生在派发前不强求 MCP 对应记录。收到 MCP `isError` 时 Agent 可能只保存 failed，联调应按公共码与执行状态核对，不强制同名状态。服务和版本采用 MCP 实际配置，另与 Agent 期望版本核对。

### 4.2 下游 HTTP

保留 [HttpClient](../../src/app/core/execution/http.py) 的 `_resolve_target` 同源限制和 `X-Request-ID` 行为。建议新增仅在客户端构造时指定的 `propagate_correlation=False`。全局开关、客户端选择、最终目标匹配已授权 base origin 三者同时成立时，才注入有效的 `X-Agent-Run-ID`、`X-Agent-Invocation-ID`、`X-MCP-Request-ID`。无上下文不注入。禁止借单次 header、重定向、跨源跳转或复用客户端状态带出标识，禁止自动转发委托、确认、主体和权限。

## 5. 调用路径与唯一终态

~~~text
ASGI 安全入口 ── 拒绝 ──→ 安全事件 + transport_rejections_total
    ↓ 已分派的 CallToolRequest
建立调用状态、计时、并发 +1、可选 started
    ↓ 原 SDK handler
工具识别 → 可信身份 → 输入校验 → 授权 → 确认与操作复核
    ↓
业务执行 → MCP-04 结果处理 → SDK 归一化及最终结果校验
    ↓ finally
冻结一次 ToolCallOutcome → 独立投递审计、更新指标
    ↓
并发 -1、逆序恢复上下文、保留原返回或异常
~~~

1. **入口划分。** 对 `/mcp` 及子路径的 Bearer 401 在现有拒绝点记录一次。SDK 的 Host/Origin 拒绝按可验证的入口信号分类，不能只凭任意 403 推断原因。无法精确判断时用固定 `other`。ASGI scope 保存是否已分派/已记拒绝，避免重复。畸形信封、initialize、list、通知、健康抓取均不计工具。禁止为审计额外读取请求体。
2. **SDK 接缝。** 锁定的 FastMCP 通过 `_mcp_server.call_tool(validate_input=False)(self.call_tool)` 注册。低层处理器可能在 legacy 返回后校验 outputSchema，也可能直接返回 `CallToolResult`。建议构造后、启用 transport 前仅包裹本实例 `request_handlers[types.CallToolRequest]`，保存原 handler 并只调用一次。从请求参数 meta 取关联信息，读取最终 `ServerResult.root.isError` 与受控结果证据。内部接口需先做 T04、T12 兼容探测，签名或类型不符应阻止错误装配，禁止全局猴子补丁、静默漏审或复制 SDK。终态截止于 handler，后续网络断开不反推业务失败。
3. **绑定。** 通过注册表的 owner、工具名、`ToolMetadata.read_only` 建立不可变映射。未知名一律映射到 `unknown`，禁止把原值传给日志或指标。先保存上下文令牌，再进入已有 `bind_result_call`，复用公开 ID。裸 `ServiceMCP.call_tool` 直调沿用同一个内部执行函数，确无外层时才创建观测，协议路径不得双计。并发请求不共享可变状态，后台消费者不得继承请求数据。
4. **任务 4。** 在严格输入、SDK 校验、业务、输出、交付处写受控阶段。`ResultProcessor._final_render` 复用最终选中结果的 `result_size`，统计交付条数和截断信息。候选摘要、裁剪过程及原始数据均不出边界。失败读取 `ToolFailure.code/execution_state`。旧工具在安全异常转换前标记已知类别，不解析异常文本或为取数重新执行工具。
5. **任务 5。** 由访问边界逐步提交安全快照。身份通过后才可产生主体引用，输入校验前失败也保留已完成阶段。操作 ID 校验完成且可信才产生操作引用，确认消费时序沿用任务 5。拒绝与授权钩子异常均不得进入业务。无策略三项为 not_required，要求但未到达为 not_evaluated。替身仅供测试，不能加入生产调用路径。
6. **结束。** 以 `perf_counter_ns` 计时，一次同步状态转换从 running 到 finalized。未观察到返回时先辨别取消与异常。先冻结安全标量，再尝试非阻塞提交和记录指标，各自隔离故障。外层 finally 仅归还确已增加的 Gauge，逆序 reset，原样传播 `CancelledError` 和需 SDK 处理的协议异常。子任务若超出作用域，不得复用已失效调用或写入旧终态。

### 终态判定表

从上至下匹配。仅使用框架已知读写属性、阶段、执行证据、公共码与最终协议结果。`read_only` 不能充当授权证据。

| 条件 | status | 注意事项 |
|---|---|---|
| 写入可能已发送且执行结果未知，含超时、取消、响应丢失 | unknown | 保留 unknown 证据及已知错误码，绝不重放。无任何证据的旧工具不凭空断言已发送 |
| 其余调用被取消 | cancelled | 传播取消，执行证据如实保存 |
| 最终工具结果成功 | success | 业务状态无证据时可空。回执查询成功与被查写操作的状态独立 |
| 委托、授权、确认拒绝，包括 UNAUTHENTICATED、ACCESS_DENIED、CONFIRMATION_REQUIRED、CONFIRMATION_INVALID | rejected | 访问门拒绝为 not_sent。钩子异常为 failed / INTERNAL_ERROR，授权状态 error |
| 其他已识别超时，包括 DEPENDENCY_TIMEOUT | timeout | 读超时可同时保留 execution_state=unknown |
| 其余错误，含非法输入、未知工具、操作冲突、依赖拒绝、结果过大、最终 SDK 校验失败 | failed | OPERATION_CONFLICT 为 not_sent。DEPENDENCY_REJECTED 保留 rejected 执行证据。输出过大可为 completed |

失败阶段枚举为 `tool_lookup`、`authentication`、`input_validation`、`authorization`、`confirmation`、`operation_validation`、`execution`、`dependency`、`output_processing`、`protocol`。优先使用确切阶段。失败无明确来源时采用 protocol，成功为空。任务 4 现有 11 个公共码及任务 5 的 4 个新增码沿用原值，未知 legacy 错误允许空码，指标用固定 `unclassified`。不把业务码、拒绝文案或审计字段写回协议。

## 6. 审计事件、隐私与生命周期

### 6.1 事件契约

`ToolCallOutcome` 是冻结的调用事实，`AuditRecorder` 只从中构造白名单事件。事件版本建议为整数 1，破坏性字段变更需提升事件版本并给出消费迁移说明。示例采用虚构标识，多行仅为阅读，实际每个事件占一行。

~~~json
{
  "event_version": 1,
  "event_type": "tool.finished",
  "timestamp": "2026-12-20T01:02:03.004Z",
  "service_name": "example-mcp",
  "service_version": "0.2.0",
  "environment": "local",
  "module_name": "demo",
  "tool_name": "echo",
  "read_only": true,
  "run_id": "R001",
  "invocation_id": "I001",
  "request_id": "4de31aa06d024b80981003271fb487ac",
  "http_request_id": "H001",
  "subject_kind": null,
  "subject_ref": null,
  "application_id": null,
  "audit_key_id": null,
  "authentication_status": "not_required",
  "authorization_status": "not_required",
  "confirmation_status": "not_required",
  "status": "success",
  "execution_state": null,
  "duration_ms": 12.45,
  "error_code": null,
  "failure_stage": null,
  "operation_ref": null,
  "receipt_found": null,
  "receipt_execution_state": null,
  "output_bytes": null,
  "item_count": null,
  "truncated": null,
  "truncation_reason": null
}
~~~

- `tool.started` 仅保留事件、实际服务、工具和已验证格式的关联字段，不提前断言身份、耗时或结果。`tool.finished` 使用上表完整结构，时间为 UTC ISO 8601，毫秒为非负有限数。未知属性用 null，不用零或 false 代替缺失。
- `ResultObservation` 含最后四个字段，截断原因沿用 `row_limit/size_limit/pagination`。`AccessObservation` 提供主体、应用、三个检查结果、操作与回执字段。`subject_kind` 仅 user/service，检查结果见规格 Q16。查无回执时 found=false、状态为空。回执正文及源端引用不入日志。
- 入口安全事件独立使用 `transport.rejected`，仅有版本、时间、服务、HTTP 关联值、受控原因与响应状态。`correlation.invalid` 记录字段名与可用本地标识，不带非法值。安全诊断限频，未采样计数保留全部次数。入口安全事件不伪造工具名或工具请求 ID。

### 6.2 安全转换与日志输出

1. 可信边界以独立密钥计算 HMAC-SHA256，建议将用途、应用标识、主体类别与原始主体 ID 作无歧义编码生成主体引用。操作引用使用独立用途、应用、主体与已核验操作 ID，避免跨主体误关联。输入不包含工具名、请求 ID 或调用 ID，使同一主体的写入与回执可关联。输出 `hmac-sha256:<64位十六进制>`，附密钥版本。临时密钥的版本带进程期随机标识。部署人员换钥时更换版本，多实例需要稳定关联时使用受控的一致配置。
2. 仅在可信来源和公开标识规则都成立时输出 application_id。合法字符不代表内容无敏感性，调用方必须生成无业务含义的标识。未经验证的 claims、scope、凭据、确认 ID、参数摘要、签名 URL、原始请求和业务数据不得进入观测对象、队列、诊断或指标。脱敏失败时丢弃敏感字段并安全告警，不回退原值。
3. 单条事件建议上限 8 KiB，按最终 UTF-8 字节检查。先限制所有字符串与枚举，超限优先移除可选统计，仍超限按固定原因丢弃并计数，禁止截断 JSON 或输出原对象。启动时校验注册信息与长度边界。日志中转义换行和控制字符。
4. `app.audit` 使用独立 handler，固定 JSON 输出至 stdout，关闭向上重复传播。`app.runtime`、`app.resources`、`app.security` 等复用安全格式化。进程级日志工厂只安装一次，不能持有某一应用的密钥或请求对象。保留 [现有 SDK 保护](../../src/app/observability/logging.py)，覆盖 root、MCP、HTTPX、HTTPCore、Uvicorn 的潜在正文、报文、异常链及 URL。双平台入口建议关闭 Uvicorn 原始 access log，保留受控诊断，不依赖日志级别实现保密。
5. 验证脚本仅输出阶段、结论、安全计数及允许的固定码。错误处理禁止回显命令行凭据、参数、原始 stderr 或带查询参数的 URL。外部日志采集、访问控制、保留和轮转由部署方负责。

### 6.3 队列和故障

- 应用实例独占一个有界队列、一个消费者及其监督任务。服务接流量前完成初始化。队列仅存安全事件，`put_nowait` 失败丢弃最新项，开始和终态均记录事件类型。默认 4096 条按建议上限估算最多约 32 MiB 事件内容，另计对象开销；调大前评估进程内存。
- `AuditSink.write` 必须可等待且响应取消。默认 JSON 输出隔离阻塞 I/O，避免在事件循环中直接写阻塞流，也不逐调用创建任务或无限提交线程池。写入超时或异常记一次失败，继续下一条，不盲重试。已提交至阻塞写线程的操作不能保证被取消，超时时按交付不确定处理，禁止持续创建替代线程。
- 意外退出先更新 up，再由监督任务限频重启。建议退避 1、2、4 秒直至上限 30 秒，稳定后复位。故障告警走独立限频诊断通道，禁止递归投递到故障队列。指标关闭时仍保留安全诊断及关闭汇总。
- 关闭时先停止接收新流量、等待或取消活动工具，保持消费者直到最后一次终态提交，再关闭入队并限时等待队列及在途记录。到期区分尚未消费与已开始写入但结果未明，分别计数，取消并收回后台任务，禁止重启。结合 `MCP_SHUTDOWN_TIMEOUT_SECONDS` 与脚本优雅退出预算，排空不得无限延长停机。最后关闭 Sink 依赖的共享资源。启动中途失败也须按逆序释放已启动组件。

## 7. 指标与健康

名称均加现有 `OBSERVABILITY_METRICS_NAMESPACE` 前缀，空配置沿用服务名派生规则。Counter 使用 Prometheus 暴露名，避免重复追加 `_total`。每个应用使用私有 CollectorRegistry，不注册默认进程采集器。

| 暴露名 | 类型 | 标签 | 触发点 |
|---|---|---|---|
| `tool_calls_total` | Counter | module, tool, status | 每次终态 +1 |
| `tool_call_duration_seconds` | Histogram | module, tool, status | 每次终态 observe 一次 |
| `tool_calls_in_progress` | Gauge | module, tool | 进入 +1，退出 -1 |
| `tool_errors_total` | Counter | module, tool, error_code | failed/rejected/timeout/unknown 各计一次，缺公共码用 unclassified。纯取消单看 status |
| `transport_rejections_total` | Counter | reason | bearer、host、origin、other 分类 |
| `correlation_invalid_total` | Counter | field | run_id、invocation_id、http_request_id，各非法字段一次 |
| `resource_status` | Gauge | resource, state | 已注册资源的 disabled/configured/ready/error 四态，当前态 1，其余 0 |
| `service_ready` | Gauge | 无 | 同一次状态读取采用 readiness 的判断式 |
| `audit_write_failures_total` | Counter | reason | sink_error、timeout、in_flight_unknown |
| `audit_events_dropped_total` | Counter | reason, event_type | queue_full、oversize、shutdown、invalid_event，区分开始和结束 |
| `audit_queue_size` / `audit_queue_capacity` | Gauge | 无 | 当前等待条数和上限 |
| `audit_consumer_up` | Gauge | 无 | 消费者正常运行时 1 |
| `audit_consumer_restarts_total` | Counter | 无 | 意外退出后实际重启次数 |

- 直方图秒分桶为 `0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2, 3, 5, 10, 15, 30, 60`，另含客户端生成的 +Inf。`duration_ms = elapsed_ns / 1e6`，秒用 `elapsed_ns / 1e9`，不由四舍五入后的日志反算。
- 可枚举标签严格限于注册表与固定集合。跨线程抓取读取安全快照，不触发网络探测。继续使用 `app.state.ready and shared.ready()`。可选资源启动失败保留 error 且按原规则可就绪，必需资源启动失败可能直接阻止启动。存活仅表示进程响应。排除 Nacos 专项指标。
- `/metrics` 由已有 FastAPI 路由在根挂载前处理，独立校验 Bearer。令牌错误统一 401，不计作工具拒绝，不输出凭据。关闭时不创建采集器，确保根挂载不会意外处理该路径，验收返回 404。健康端点保持现状。
- 审计对账以受控测试窗口和事件类型为准。正常排空后 finished 数等于 calls 增量及 histogram count。发生故障时分别核对成功输出、已丢弃、失败或不确定与待处理，单条只归一类。开始事件开启时用测试 Sink 按类型分账，不能用所有事件的失败总数直接冲抵终态。强制终止不保证完整对账。

运行手册应给出可替换命名空间的 PromQL。以 `example` 为示例前缀，分别查询每工具调用速率、P95 和审计丢失量。

~~~promql
sum by (module, tool) (rate(example_tool_calls_total[5m]))
histogram_quantile(0.95, sum by (le, module, tool) (rate(example_tool_call_duration_seconds_bucket[5m])))
sum by (reason) (increase(example_audit_events_dropped_total[5m]))
~~~

另提供失败率、授权拒绝、unknown 非零、资源 error、消费者离线及输出失败的规则示例。失败率按相同标签与窗口求比，零流量单独处理。告警阈值由部署方设定。

## 8. 配置与升级

复用 `OBSERVABILITY_LOG_LEVEL`、`OBSERVABILITY_METRICS_NAMESPACE`。以下为新增键的目标取值。Settings 字段使用对应小写名，三个标准环境文件保持键一致并紧邻标注中文用途、单位与敏感性。同步 `core/environment.py` 的 `FRAMEWORK_KEYS`、`CREDENTIAL_KEYS`，同步配置覆盖、派生检查及打包测试。

| 变量 | 默认 | 校验、单位及敏感性 |
|---|---|---|
| `OBSERVABILITY_LOG_FORMAT` | local 为 text，另两环境 json | text/json，枚举，非敏感 |
| `OBSERVABILITY_AUDIT_INCLUDE_START` | false | 布尔，非敏感 |
| `OBSERVABILITY_AUDIT_HMAC_SECRET` | 空 | 独立密钥，SecretStr，敏感，标准文件必须留空 |
| `OBSERVABILITY_AUDIT_HMAC_KEY_ID` | v1 | 非空受控短标识，非敏感 |
| `OBSERVABILITY_AUDIT_QUEUE_SIZE` | 4096 | 1–65536 整数，条，非敏感 |
| `OBSERVABILITY_AUDIT_DRAIN_TIMEOUT_SECONDS` | 5 | 1–60 有限秒数，非敏感 |
| `OBSERVABILITY_METRICS_ENABLED` | true | 布尔，非敏感 |
| `OBSERVABILITY_METRICS_TOKEN` | 空 | 独立 Bearer，SecretStr，敏感，标准文件必须留空 |
| `OBSERVABILITY_PROPAGATE_CORRELATION` | false | 布尔，非敏感，受可信客户端二次约束 |

1. 先检查部署覆盖项及固定地址，避免遗留 `NACOS_ENABLED=true` 意外恢复注册。MCP Bearer、Host/Origin 规则完全保留。`test/production` 或非回环监听开启指标时，启动前必须注入独立指标令牌，Prometheus 使用独立凭据文件。可显式关闭指标。local 回环若配置了令牌也必须校验。
2. 访问控制密钥要求在工具策略装配后判定。仅 Demo 无须提供 HMAC 密钥。启用受保护工具时，除 local 回环外都必须配置；本地缺失生成进程临时密钥并提示重启后无法关联。真实秘密仅经进程环境或被忽略的 `.env.<env>.local` 注入，禁止输出配置对象。测试和派生副本显式注入测试凭据或按用例关闭指标。
3. 调整日志采集器识别单行 JSON 和事件版本。验证 stdout 重定向及双平台优雅退出。派生工具无须改装饰器，确认 Demo 0.2.0、equipment 1.3 快照与工具清单未变。
4. 配置、凭据、指标冲突或组件装配错误只给安全的定位提示并拒绝启动；运行中日志、审计或指标故障不替换业务结果。保持根级依赖和构建白名单。`scripts/` 默认入包但 `tests/` 被排除，验证脚本若引用测试替身应明确列入开发专用排除清单，确保制品不带残缺入口。

## 验收矩阵

A 表示独立阶段，B 为真实访问控制集成，C 为真实 Agent 联调。除特别说明外，均为 A 阶段要求。复用 `tests/support/protocol.py` 的临时回环端口与官方客户端，独立脚本使用隔离配置、测试专用业务模块及可控 Sink。禁止修改常驻进程、默认 Demo 或宿主环境。每项均须保留可复核断言。

| 编号 | 输入或操作 | 预期证据 |
|---|---|---|
| T01 | 关闭 Nacos，在干净解释器禁止 SDK 导入及客户端创建 | 服务启动、健康、initialize/list/call 正常，零 SDK 导入与连接 |
| T02 | 双平台默认验证检查收集清单 | 无 Nacos 专项模块，通用配置、打包和协议测试仍在。专项和全量入口仅显式选用 |
| T03 | 加载三份标准配置、空凭据及不同监听地址 | 键、注释、敏感性与离线校验一致，缺必需令牌只报告键名 |
| T04 | 锁定 SDK 上核对 handler、meta 及最终结果类型 | 初始化和列举不计数，单次 call 只计一次，直接内部调用无重复 |
| T05 | R001 下两次同名调用，复用 HTTP 标识 | 两条 invocation 对应不同公开 request_id，成功与失败分别和协议值一致 |
| T06 | 独立客户端、只提供一个标识、非法类型、超长、控制字符 | 缺失保留空，非法逐项计数，合法值仍可用，不拒绝合法业务 |
| T07 | 同一 Run 10 次、不同 Run 混合 20 个并发调用 | 调用、主体与结果上下文无串号，退出后读取无残留 |
| T08 | 开关、客户端授权、目标来源逐一切换 | 三项均满足才透传有效扩展头，保留原 X-Request-ID，拒绝跨源泄露 |
| T09 | 工具参数伪造标识或主体，调用外访问只读上下文 | 参数不能覆盖元数据、改变授权或篡改终态，调用外无旧值 |
| T10 | Demo、结果工具、未知工具、非法输入 | 旧契约不变，未知名归桶，入口已分派的错误均有终态 |
| T11 | 空列表、正常、截断、超大结果及错误元数据 | 统计来自最终交付版本，错误码、阶段、执行状态和请求 ID 对齐 |
| T12 | legacy 函数正常返回但 SDK 输出校验失败 | 最终审计 failed/protocol，成功计数不增加，不泄露原始报文 |
| T13 | 上游拒绝、业务异常、读超时、写超时结果未知 | 状态按判定表，保留执行状态和公共错误，写入次数不因观测增加 |
| T14 | 10 个并发取消，含业务前与写入后取消 | 取消继续传播，已知写入未知保留 unknown，并发恢复，无双终态 |
| T15 | Bearer 缺失及错误，Host/Origin 拒绝，畸形信封 | 安全拒绝不重复计数，未分派不计工具，无参数解析或主体猜测 |
| T16 | 模拟身份缺失、授权拒绝、钩子异常和无效确认 | 未验证主体为空，分阶段状态正确，拒绝后业务调用数为零 |
| T17 | 模拟写入未知、回执已完成、未找到及跨主体查询 | 同一合法操作可关联，历史不改写，未找到不推定失败或越权泄露 |
| T18 | 默认仅终态、开启 started、运行级别 ERROR | 每次一个 finished，started 数按开关，单行 JSON，无重复传播 |
| T19 | 同主体多次、不同应用、不同用途、密钥轮换 | 按域稳定、相互隔离，密钥版本可见，原始值和密钥不可见 |
| T20 | 注入唯一凭据、主体、正文、操作 ID、确认、URL、异常及非法头标记 | DEBUG 与正常级别扫描安全、审计、运行、第三方日志、指标及脚本 stdout/stderr，无禁用标记 |
| T21 | 小容量队列并暂停消费者，投递超限事件 | 最新项丢弃，原因、容量和深度准确，告警限频，工具仍成功 |
| T22 | Sink 单条抛错、挂起和消费者异常退出 | 失败计数、up、重启次数可核对，不重放业务，不阻塞事件循环 |
| T23 | 正常关闭、排空超时、启动失败中止 | 已处理与未交付分开报告，无残留消费者、无关闭期重启 |
| T24 | 指标启停、local/test/production、两类令牌交叉访问 | 关闭 404，需鉴权时错误 401、正确 200，两类凭据互不授权 |
| T25 | 多个应用实例、批量随机未知工具名、任意业务错误码 | 私有注册表隔离，时间序列无任意标签增长 |
| T26 | 禁用、配置中、就绪、可选失败、必需失败 | 四态互斥，service_ready 与 readiness 一致，无主动外部调用 |
| T27 | 固定时钟与边界耗时、取消及异常 | 分桶正确，毫秒与秒同源，调用次数等于直方图 count 增量 |
| T28 | 5 成功、2 失败、1 拒绝、1 超时、1 未知 | 正常排空后 10 条终态、计数增量 10、直方图 count 增量 10、在途归零 |
| T29 | 同批次叠加可控写失败与队列丢弃 | 用可控 Sink 明细与故障计数解释差额，区分开始与终态，指标不受审计失败影响 |
| T30 | 令指标更新、脱敏或单次事件生成失败 | 工具结果保持原值，安全诊断不泄露秘密，脱敏失败不得回落明文 |
| T31 | 独立脚本在隔离进程执行完整闭环 | 服务临时启动且自行清理，安全报告含阶段、版本和计数差值，无真实外部依赖 |
| T32 | 独立执行 100–1000 次可配置调用，含慢 Sink | 同机同参数预热比较改造前后 P95，报告样本、增量、积压与丢失，建议增量 ≤2 ms，常规 CI 不设硬阈值 |
| T33 | C 阶段真实 Agent 跨版本固定地址调用 | 模型和业务指定调用均传逐次 meta，核对同名调用、派发前拒绝及响应丢失的双端证据 |
| T34 | B 阶段真实任务 5 策略，C 阶段再由 Agent 发起 | 验证撤权、确认、防重放、操作冲突、回执归属和未知结果。用实际业务计数证明无重复副作用 |
| T35 | 工具快照及派生工程安装、配置与脚本入口 | 服务定义版本不变，无默认新增工具、依赖或跨仓导入 |
| T36 | 检查制品清单和双平台运行文档 | 无真实 dotenv、密钥、测试替身、过程资料或失效脚本入口，Windows 与 Linux 语义一致 |

### 验证入口与证据

- 常规 `verify.sh` 和 Windows 同名入口承担可重复的本地测试，含受控队列异常、协议、安全和固定并发。T31、T32、B、C 和真实联调单列。此设计阶段未运行任何验证入口。
- 建议将 `scripts/verify_observability.py` 定位为仓库开发验收入口，复用测试支持代码并按 `verify_derivation.py` 先例从制品排除。流程为临时启动 → initialize/list → 指标基线 → 同 Run 调用与故障样例 → 等待可控排空 → 逐 ID 对账 → 扫描泄露 → 安全报告 → 清理。只报告失败类别和定位编号，失败退出码非零。压力模式与常规功能验收分开。
- 证据记录基线提交、SDK 版本、环境、用例号、实际与预期差异、脱敏扫描及未测项。A 阶段标明授权为模拟，B/C 独立附证据。禁止把测试凭据或完整业务返回写入证据文件。

## 实施顺序与完成条件

下表是将来拆票的依据，本次不创建实施议题。开发时按[本地模板约定](../../docs/agents/issue-tracker.md)在本目录 `issues/` 下每票一文件，任务 00 为逻辑前置编号，文件序号按仓库规则从 01 开始。

| 任务 | 依赖 | 主要改动与完成条件 | 验收 |
|---|---|---|---|
| 00 默认停用与测试隔离 | 无 | 标准环境、双平台 verify、pytest 收集边界。固定地址独立运行，单独评审 | T01–T03 |
| 01 配置与模型 | 00 | config、environment、三份 dotenv、models。受控枚举、参数边界与敏感校验齐全 | T03、T19、T24 |
| 02 跨服务关联 | 01 | request_context、correlation、extensions、HttpClient。可逐次绑定、清理并受控透传 | T05–T09 |
| 03 日志与脱敏 | 01 | logging、redaction、双平台启动入口。格式、密钥隔离和诊断保护通过 | T18–T20 |
| 04 审计输出 | 01、03 | audit、应用 lifespan。队列受限、输出可替换、消费者可回收 | T21–T23 |
| 05 指标 | 01 | metrics、http、application。独立鉴权、资源快照、私有注册表和队列指标 | T24–T27 |
| 06 统一观测 | 02、04、05 | tools、security、observer、application。先验证 SDK 接缝，统一收口且旧契约不变 | T04、T10、T12–T15、T28–T30 |
| 07 结果集成 | 06 | results/processor、tools。复用公共错误、执行证据与最终统计 | T11–T13、T27 |
| 08 授权观测接口 | 06、07 | 安全快照、模拟访问边界及回执。A 阶段模拟，B 阶段接入真实任务 5 | T16–T17、T34 |
| 09 验证与安全 | 00–08 | 测试、独立验证、基准和打包排除。提交可复核的 A 阶段证据 | T01–T32、T35–T36 |
| 10 文档与交付 | 09 | docs/observability.md、运维与 Agent 联合验收指南 | T33–T36 |

实施注记：引用会话中的设计原文在最后一行截断，该行按规格 Q73–Q77 补齐。实施基线 33a3b8e 已含 MCP-05 与 equipment 1.4。
