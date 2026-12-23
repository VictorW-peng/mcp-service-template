# 工具结果、错误与数据量控制（MCP-04）

声明 [access](access.md) 自动启用结果处理。未声明 `access` 或 `result` 的公开只读工具保持原有行为；默认模板的 `echo` / `sum_numbers` 契约不变（定义版本 0.2.0）。需要公共结果处理时，为返回模型加具名 Pydantic 模型，再在现有装饰器上显式启用：

```python
from app.extensions import (
    ListResult, ResultSource, ToolMetadata, ToolResultPolicy, build_result_meta,
)


class Alarm(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ...


class AlarmResult(ListResult[Alarm]):
    pass


@tools.tool(
    metadata=ToolMetadata(read_only=True), structured_output=True,
    strict_input=True, result=ToolResultPolicy(query_limits=limits),
)
async def alarms(workshop_id: str) -> AlarmResult:
    meta = build_result_meta(
        sources=[ResultSource(code="equipment_mock", name="设备监控模拟系统")],
        data_time=None,
    )
    ...
```

`result` 与原有 `metadata`、`strict_input`、`structured_output` 相互独立；启用后必须 `structured_output=True`。未启用工具走旧的成功文本路径与 `PublicToolError` 兼容路径。

## 成功结果

成功响应的 `isError=false`，`content` 通常为空数组，业务正文只在 `structuredContent`；只有显式提供 `summary_builder` 且摘要没有让结果超限时才在 `content` 放一个文本块。成功结果显示顶层业务字段和 `result_meta`（不是嵌套在 `data` 或 `success` 里）。

公共对象均要求 `extra="forbid"`；顶层返回模型还必须声明 `result_meta: ResultMeta`（`ListResult` 已继承），没有它的模型在装配时被拒绝。数组条目、嵌套模型及经过别名或自定义序列化后的实际值也必须符合声明的 `outputSchema`。未声明字段、任意字典或未受控类型会在装配或交付前被拒绝。`summary_builder` 必须是可接受一个位置参数的同步可调用对象，`output_policy.apply` 必须能接受 `(result, context)`；装配阶段会校验签名。`app.extensions` 导出的 11 个公开对象为：`ResultSource`、`ResultMeta`、`build_result_meta`、`ListResult`、`PageInfo`、`TruncationReason`、`ResultPolicy`、`ToolResultPolicy`、`BusinessError`、`OutputPolicy`、`OutputContext`。

### 来源、时间与公开标识

| 字段 | 含义 |
| --- | --- |
| `result_meta.sources` | 至少 1 个 `ResultSource(code, name)`；是业务系统身份，不因切换适配器改变。模拟设备四种模式统一用 `equipment_mock` / `设备监控模拟系统`。 |
| `result_meta.data_time` | 必有键；仅放真实业务数据时间或可信共同快照；证据不明时必须为 null，不用最新事件或请求时间代替。带时区，保留业务偏移。 |
| `result_meta.generated_at` | 模板生成的 UTC ISO 8601 时间。 |
| `result_meta.request_id` | 每次工具调用由服务端新生成的公开不透明标识；与调用方传入的 HTTP `X-Request-ID` 无关，成功和失败共用同一个。 |
| `result_meta.source_ref` | 业务审核过的可选公开引用，未知为 null；禁止内部主键、签名地址和凭据。 |

`build_result_meta(*, sources, data_time, source_ref=None)` 从当前调用上下文读 `request_id` 并生成 `generated_at`。没有活动工具调用上下文时抛 `RuntimeError`。调用结束后，继承了上下文的子任务再调用该函数也会抛出同样的异常。业务不得信任输入参数里的 ID。

内部关联不使用外部标识作为公开 ID：传输层的 `request_context.request_id` 仍用于现有 HTTP `X-Request-ID`，调用状态另行保存该 HTTP 关联值并以安全 debug 日志记录两者，便于追踪但不会混入 `result_meta`。

### 列表事实与分页

具名列表结果继承 `ListResult[T]`，统一包含 `items`、`count`、`total`、`truncated`、`truncation_reason`、`result_meta`：

- `count == len(items)`；不存在“跳过坏条目”的静默行为。
- 完整列表 `total == count`，`truncated=false`，`truncation_reason=null`；授权确认零条时也返回完整空列表。
- 部分列表 `truncated=true`，原因只能是 `row_limit`、`size_limit`、`pagination`；`total` 只有在同条件、同授权范围内可信时才填，未知为 null，且已知时非分页部分列表必须大于 `count`。
- 只有显式开放外部分页的工具才声明 `page_info: PageInfo`（`has_next`、`next_cursor`）。无下一页时 `next_cursor=null`；裁剪之后不能复用指向原页末尾的游标，重算不了就置空。设备工具没有分页输入。

业务服务负责先校验范围、归属、唯一键和顺序，再计算可信总数；整理后的条数仍会被模板按同一 `QueryLimits` 复核。`query_limits` 只能传给列表模型。未提供 `query_limits` 时任何 `truncated=true` 都拒绝；`overflow_mode="reject"` 拒绝超限，`"truncate"` 才允许按原顺序保留前缀，并把主要原因记为 `row_limit`。

## 限额与裁剪

`MCP_MAX_OUTPUT_BYTES` 默认 65536，硬上限 1048576；三份标准配置均已列出。`Settings.mcp_max_output_bytes` 只接受可无损解析的正整数（拒绝布尔值、浮点与越界值），并通过 `build_result_policy(settings)` 成为冻结的 `ResultPolicy`。

逐级收紧：`ResultPolicy.max_output_bytes` 是应用级上限。`ModuleDefinition(..., result_max_bytes=lambda settings: ...)` 可在装配时按已加载的模块配置返回覆盖值；`context.results` 是模块的有效 `ResultPolicy`。工具的 `ToolResultPolicy(max_output_bytes=...)` 只能继续收紧。覆盖值必须为 None（继承）、1..1048576 的整数，并且不得大于上一级；非法值或放宽会在装配阶段报错。默认设备模块不新增字节配置键。

计量对象是 SDK 实际交付的成功 `CallToolResult`：按协议别名和空值规则序列化后的紧凑 UTF-8 JSON，包含 `content`、`structuredContent`、`isError` 以及实际附加的 `_meta`，不含 JSON-RPC、HTTP 与网络编码。`structuredContent` 里的显式 null 会保留并计入；中文、Emoji、转义都按真实字节数计。

超限顺序：

1. 先测量不带摘要的完整候选。普通对象、未声明可截断的列表、单条记录放不下、必要元数据放不下都返回 `OUTPUT_TOO_LARGE`（`isError=true`），不返回空集。
2. 仅当列表策略显式 `overflow_mode="truncate"` 时按原顺序取最长可交付前缀；再次因为大小缩短时把 `truncation_reason` 记为 `size_limit`，不清除截断事实，`total` 保持可信原值（未知仍为 null），并丢弃不再安全的下一页游标。
3. 最终结构化结果冻结后才调用一次 `summary_builder`（同步纯函数，接收最终公开结果的深拷贝）。若加入摘要才超限，舍弃摘要、保留原数据，不再次生成；摘要回调异常或返回非字符串按 `INTERNAL_ERROR` 安全失败。
4. 最终对重新组装、实际要交付的响应再计量并复核输出 Schema。错误响应独立有界，不使用成功结果的大小预算。

## 失败形状与公共错误码

失败使用原生 MCP 失败标志 `isError=true`，`structuredContent` 缺失，`content` 恰好一个安全文本块，协议 `_meta` 单独携带机器可读信息（不混入成功字段）：

```json
{
  "isError": true,
  "content": [{"type": "text", "text": "依赖响应超时，无法确认上游执行结果。执行结果未知，请勿自动重试。"}],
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

| 公共码 | 触发来源 |
| --- | --- |
| `UNAUTHENTICATED` | 委托缺失或验证失败。 |
| `CONFIRMATION_REQUIRED` | 缺本次写入的确认证明。 |
| `CONFIRMATION_INVALID` | 证明无效、过期、错配或已消费。 |
| `OPERATION_CONFLICT` | 同一归属和操作 ID 的指纹冲突，本次未重新派发。 |
| `INVALID_ARGUMENT` | 严格输入、SDK 参数校验失败；只提已声明字段名，不回显未知键或输入值。 |
| `ACCESS_DENIED` | `QUERY_SCOPE_DENIED`、本地授权拒绝或可信业务协议明确拒绝。 |
| `LIMIT_EXCEEDED` | `QUERY_LIMIT_EXCEEDED`、`RESPONSE_TOO_LARGE`，或显式 reject 策略下的超限。 |
| `CONCURRENCY_EXCEEDED` | `CONCURRENCY_EXCEEDED`。 |
| `DEPENDENCY_TIMEOUT` | `DEPENDENCY_TIMEOUT` 或超时异常。 |
| `DEPENDENCY_UNAVAILABLE` | `DEPENDENCY_UNAVAILABLE`、`DEPENDENCY_CONNECTION_FAILED`、`CapabilityUnavailableError` 及子类（不泄露资源名）。 |
| `DEPENDENCY_REJECTED` | `DEPENDENCY_REJECTED` 且无更具体授权证据。 |
| `DEPENDENCY_INVALID_RESPONSE` | `DEPENDENCY_INVALID_RESPONSE`、归属/完整性证据不足或非法上游模型。 |
| `OUTPUT_TOO_LARGE` | 最终字节超限且不能合法交付。 |
| `BUSINESS_ERROR` | 业务显式抛出的 `BusinessError`，可带审核后的 `business_code`。 |
| `INTERNAL_ERROR` | 本地公开模型、策略、序列化或其余未预期失败；固定通用提示，不复制异常文本。 |

`BusinessError(*, business_code, public_message, execution_state)` 只接受大写下划线短码（2–64 个字符）、有界非空安全文案与合法 `ExecutionState`。它保留执行事实而不是提示措辞。

`execution_state` 复用 MCP-03 的 `ExecutionState`：`not_sent`、`rejected`、`completed`、`unknown`，按依赖执行证据判定，不能从错误码机械推断。`unknown` 的安全文案会明确提示结果未知、请勿自动重试；本模板不提供通用 retryable，也不自动重放。调用方到 MCP 的派发状态与本服务到上游的执行状态分别记录。鉴权 401/403、非法协议请求和连接故障保留原生机制。

异常映射按阶段识别：严格输入/参数校验失败是 `INVALID_ARGUMENT`；业务阶段只把已声明的 `DependencyError`、`CapabilityUnavailableError` 与 `BusinessError` 作为可信分类；其余异常统一 `INTERNAL_ERROR`。业务适配器必须把上游校验失败显式转成 `DependencyError`，不能只凭 `ValidationError` 文本判为参数错误。

## 输出策略、授权与摘要

`OutputPolicy.apply(result, context) -> BaseModel` 是可选同步收窄策略。`OutputContext` 只包含 `tool_name`、公开 `request_id` 与来自可信授权边界的 `scope`（`Mapping` 或 null，只读）。它不接收原始请求、凭据或资源句柄。缺少可信依据时，受限策略应拒绝（可抛 `DependencyError(QUERY_SCOPE_DENIED, COMPLETED, "安全文案")`，会映射为 `ACCESS_DENIED`）。

策略必须返回同一公开模型的新值，禁止旧请求 ID、修改元数据、替换或重排记录、增减条数、修改总数、补值或改值；否则按 `INTERNAL_ERROR` 处理。可选字段可以隐藏或置空，必填字段不能合法交付时就拒绝，不填虚假业务值。业务负责先做领域脱敏和字段选择。

当前受信任范围上下文在 `app.core.request_context.result_scope` 中按请求隔离；默认是 None。接入可信授权（MCP-05 及以后的真实身份）时，只在该边界设置它，不要从工具参数或外部请求头直接取值。

## 安全边界

- 成功路径在 SDK 自动生成文本前完成模型复核；SDK 的临时文本不参与交付或摘要。
- 敏感标记不出现在 Schema、成功正文、`_meta`、错误文案或异常回显；全链路不拼原始异常字符串。
- `configure_logging` 安装记录级清洗器：`mcp`、`httpx`、`httpcore` 的 warning 及以上，以及 SDK 通过根 logger 记录的请求校验错误，会替换为固定安全诊断；非法信封的传输错误路径也受保护。
- `scripts/verify_nacos.py` 不再输出参数、期望或实际正文，只打印阶段、安全标识与校验结论；结构化结果在内存中按 outputSchema 校验。`--expect` 文本期望仍保留（Demo 的文本路径）。
- 各环境标准配置不写入真实凭据；请求标识不能作为授权或幂等依据。

当前 1.4 的写入与授权接入见[访问控制](access.md)。

## 设备示例 1.3 历史迁移

`equipment` 软件版本仍为 1.0.0，**定义版本从 1.2 升到 1.3**。输入保持 `workshop_id` / `device_id`，工具名、标题、只读注解和严格输入不变；输出变化：

- `status` 增加 `result_meta`。
- `alarms` 改为具名 `AlarmResult(ListResult[Alarm])`：`items, count, total, truncated, truncation_reason, result_meta`。
- 成功 `content` 为 `[]`；错误从文本拼接改为 `isError=true` + `_meta["app/tool_error"]`（例如范围外为 `ACCESS_DENIED / not_sent`，不再是旧文本里的 `QUERY_SCOPE_DENIED`）。
- 四种模拟数据源同一身份 `equipment_mock` / `设备监控模拟系统`；真实 HTTP 模式用 `equipment_http` / `设备监控系统`。模拟的 `data_time` 为 null，事件时间仍是 `occurred_at`（带时区）；不把它当作数据时间。
- 可信总数来自同一次查询证据；部分页面 `total` 未知时为 null、已知时保留。缺失 `has_more` 不再默认完整，会被拒绝；重复游标、错误归属、重复唯一键等继续整次拒绝。

迁移步骤：

1. 在派生工程复制 1.3 的模块源码与 `tests/equipment/`，替换配置里的定义版本为 1.3，审阅 `tests/contracts/equipment-tools.json` 的差异。旧版快照保留在 Git 历史中，不覆盖 Nacos 同版本定义。
2. 更新调用方：读取 `structuredContent` 顶层业务字段；若需要文本，显式配置安全摘要或使用自己的展示层；失败时分支判断 `isError` 与 `_meta["app/tool_error"].code`，不要依赖提示语；`unknown` 不自动重放。
3. 回退时把调用方与独立端点恢复到配套 1.2 制品和旧绑定，保留 1.3 历史；无数据库迁移。
4. 运行 `backend/.venv/bin/python examples/equipment/verify.py`，验证派生初始化、1.4 快照、四种数据源、构建解包与官方客户端直连。

外部客户端 2.3.0 专项已用显式指定的 `--external-client-python` 解释器实测 T51–T53（协商协议 2025-11-25、列举、空文本、读取 status/列表、完整错误元数据、元数据缺失/未知码/非法状态/缺失成功数据的降级、依赖超时与客户端先超时）；原始证据在开发仓库 `.scratch/mcp-04-tool-results/evidence-external-client.json`。未指定该选项时不会查找兄弟仓库或运行专项；Agent 真实模型消费、真实身份与审计仍由后续任务验证。

## 验证入口

```bash
bash ./service.sh verify
.venv/bin/python scripts/contract_snapshot.py                 # 默认 demo 0.2.0 快照不变
.venv/bin/python scripts/verify_derivation.py
backend/.venv/bin/python examples/equipment/verify.py                 # 设备 1.4 派生验收
backend/.venv/bin/python examples/equipment/verify.py \
  --external-client-python ../agent-service-template/backend/.venv/bin/python
```

`tests/test_result_*.py` 覆盖严格模型、限额、错误映射、输出策略、字节裁剪、摘要和官方客户端协议往返；设备专测在 `examples/equipment/tests/equipment/`。
