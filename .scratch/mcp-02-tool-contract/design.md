# MCP-02 工具定义、契约与版本管理 设计

规格：[spec.md](spec.md)

设计基线：`feature/mcp-02-tool-contract` @ `7fc498a`（MCP-01 已交付）。

## 模块与接口

### 工具元数据

在 `src/app/core/tools.py` 中增加不可变的 `ToolMetadata`，并从 `src/app/extensions.py` 导出为业务公开接口。

```python
ToolMetadata(
    read_only: bool,
    idempotent: bool | None = None,
    destructive: bool | None = None,
    open_world: bool | None = None,
)
```

- `read_only` 必填。
- 写入工具（`read_only=False`）必须同时提供 `idempotent` 和 `destructive`。
- 只读工具不能声明 `destructive=True` 或 `idempotent=False`；只读工具生成 `readOnlyHint=true`、`destructiveHint=false`、`idempotentHint=true`。
- `open_world` 可选，直接映射到 `openWorldHint`。
- 元数据用 `ToolMetadata.mcp_annotations()` 生成标准 `mcp.types.ToolAnnotations`。

`ToolRegistry.tool` 的注册形式改为：

```python
@tools.tool(
    name="echo",
    title="文本回显",
    metadata=ToolMetadata(read_only=True, open_world=False),
    structured_output=True,
)
def echo(...) -> EchoResult:
    ...
```

- `metadata` 必须在 `add_tool` 前校验；缺失、类型不对或提示矛盾时抛出装配错误。
- 继续接受现有 FastMCP 的 `title`、`description`、`structured_output` 等选项；`annotations` 不再可由作者直接传入。
- 说明优先使用显式 `description`，否则取 `inspect.getdoc`。说明必须非空，并在末尾追加 `维护模块：<模块名>`。
- 保留现有的公开名重名检查，且仍先于 SDK 注册执行。

### 公开输入与输出模型

`src/app/modules/demo/schemas.py` 保留 `EchoInput`、`EchoResult`、`SumInput`、`SumResult`，补充字段说明和结果字段说明。

`src/app/modules/demo/mcp.py` 中：

- 保留工具名和顶层入参 `text`、`uppercase`、`numbers`。
- `text` 的长度约束为 1–2000，`numbers` 至少 1 项；在公开签名中用 `Annotated[..., Field(...)]` 表达，并写字段说明。
- 动态上限 `DEMO_MAX_ITEMS` 仍在服务中复核；工具说明写明上限由配置决定。
- 返回类型改为 `EchoResult` / `SumResult`，结构化输出字段保持 `{text}`、`{total, count}`。

FastMCP 对该签名的自动参数模型会先校验参数。为保持原先的 `DEMO_INVALID_REQUEST` 结果，演示工具使用 `AfterValidator` 在边界值上抛出 `PublicToolError`，并配合 `Field(json_schema_extra=...)` 让 `inputSchema` 同时显示相同约束。这样非法输入不会进入 `DemoService`，同时原有错误码不丢失。

### 完整输入契约比较

新增 `src/app/core/tool_contract.py`，不导入任何 `core/nacos/` 模块。接口：

```python
@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    input_schema: Mapping[str, Any]

def normalize_schema(schema: Any) -> Any: ...
def contract_signature(tools: Sequence[ToolSpec]) -> tuple[tuple[str, str], ...]: ...
def contracts_match(existing: Sequence[ToolSpec], current: Sequence[ToolSpec]) -> bool: ...
def describe_contract_difference(existing: Sequence[ToolSpec], current: Sequence[ToolSpec]) -> str: ...
def contract_snapshot(tools: Sequence[Any], definition_version: str) -> dict[str, Any]: ...
def contract_snapshot_text(snapshot: Mapping[str, Any]) -> str: ...
```

- `normalize_schema` 与 Agent 模板 `framework/tools/mcp_transport.py::contract()` 保持相同规则：递归处理 `properties`、`patternProperties`、`$defs`、`definitions`、`dependentSchemas`、`items`、`contains`、`additionalProperties`、`if`/`then`/`else`/`not`、`propertyNames`，以及 `allOf`/`anyOf`/`oneOf`/`prefixItems`。
- 只对 `required`、`enum`、`type` 的无序列表排序；不改变字面量数组，例如 `const` 或枚举中的嵌套数组。
- `contract_signature` 忽略工具级说明，比较工具名和规范化后的完整 `inputSchema`；`contracts_match` 比较签名。
- `describe_contract_difference` 列出新增/移除的工具，并为变化的工具给出嵌套字段路径（例如 `properties.filter.properties.level.enum`）。
- `contract_snapshot` 只选取协议可观察字段：`name`、`title`、`description`、`inputSchema`、`outputSchema`、`annotations`，按工具名排序；不含不可见实现细节。

`src/app/core/nacos/contract.py` 只保留 Nacos 的 `Endpoint`、`ServerDefinition`，`ToolSpec` 从核心模块导入。`core/nacos/client.py`、`core/nacos/registry.py`（契约比较函数）和 `core/application.py`（`_registered_tools`）改用核心模块；Nacos 同版本比较仍使用规范化的完整输入定义。

### 契约快照

新增 `scripts/contract_snapshot.py` 和 `tests/contracts/demo-tools.json`。

快照结构：

```json
{
  "definition_version": "0.2.0",
  "tools": [
    {
      "name": "echo",
      "title": "文本回显",
      "description": "...",
      "inputSchema": {},
      "outputSchema": {},
      "annotations": {}
    }
  ]
}
```

- 快照以 JSON 对象内容比较，规范化后的 Schema 和工具顺序确定。
- `python scripts/contract_snapshot.py` 仅检查，有差异时打印 unified diff 并以非零退出；不修改文件。
- `python scripts/contract_snapshot.py --write` 才写入快照。
- 脚本通过本地 `local` 设置读取 `tools/list`，强制 `nacos_enabled=False`、`nacos_required=False`，注入的 Nacos 客户端工厂若被调用即失败。
- 快照的 `definition_version` 读当前设置的 `app_service_version`。本轮为 `0.2.0`。

## 数据结构

- `ToolMetadata`：值对象，字段和语义见上；不进入业务模型，不持久化。
- `ToolAnnotations`：直接使用 MCP SDK 的标准类型，`readOnlyHint`、`destructiveHint`、`idempotentHint`、`openWorldHint` 为调用方可见的提示。
- `ToolSpec`：服务端比较工具契约时使用的轻量值对象，只有名称、说明和输入 Schema；不加入 `outputSchema` 或 annotations，因为 Nacos SDK 的 `McpTool` 不承载这些字段。
- 契约快照中的工具条目：`name`、`title`、`description`、`inputSchema`、`outputSchema`、`annotations`。

## 关键流程

### 1. 工具装配

1. `assemble` 按现有模块顺序调用 `register_tools`。
2. `ToolRegistry.tool` 在公开名查重后校验 `metadata`、`annotations` 绕过和说明。
3. 生成标准 annotations，把维护模块追加到说明，然后把原始函数和选项交给同一个 FastMCP。
4. 元数据错误在应用装配时抛出，不返回半注册应用。

### 2. 工具调用

1. FastMCP 依据公开签名生成参数模型并校验 `tools/call` 的参数。
2. 演示工具的边界 `AfterValidator` 在不合法时抛出带 `DEMO_INVALID_REQUEST` 的安全错误，业务服务不会被调用。
3. 合法参数进入 `DemoService`，动态条数上限返回 `DEMO_LIMIT_EXCEEDED`。
4. 返回具名结果模型，FastMCP 根据 `outputSchema` 生成 `structuredContent`；未预期错误仍被脱敏为 `DEMO_INTERNAL_ERROR`。

### 3. 同版本契约检查

1. 启用 Nacos 时，`NacosRegistry` 从同一 `FastMCP.list_tools()` 取 `ToolSpec`。
2. 同版本已有定义时调用核心 `contracts_match`，比较完整规范化输入定义。
3. 不一致时拒绝注册并提示提升 `APP_SERVICE_VERSION`；差异信息包含工具名和具体字段路径。
4. 本轮 Nacos 连接被关闭，此流程用假客户端和单元测试验证。

### 4. 契约快照

1. 脚本用本地禁用 Nacos 的设置构建应用，读取 `list_tools()`。
2. 生成规范化快照，与 `tests/contracts/demo-tools.json` 比较或写回。
3. 发布前审阅快照变化；输出结构、读写属性或单位变化需要人工判断是否提升定义版本。
4. 本轮定义版本保持 `0.2.0`；启用 Nacos 或发布前必须提升这个版本。

### 5. 静态接入与派生

- 静态接入的 Agent 端已有对 `tools/list` 的持续对比，契约变化后暂停工具；服务端没有运行时 watcher。
- `scripts/verify_derivation.py` 在移除 demo 时同时删除 demo 的契约测试和快照；通用测试与派生验收继续使用独立测试模块。

## 测试设计

沿用项目现有的官方 MCP 客户端接缝和临时回环服务，不新增自定义传输。主要接缝：

1. **`tools/list` / `tools/call`**：验证输入输出的公开 Schema、annotations、说明、合法调用、边界错误、非法输入不进入 `DemoService`；使用 `tests/support/protocol.py` 的现有客户端夹具。
2. **装配接口**：`create_app(... business=...)`，验证缺少元数据、写入提示缺失、原始 annotations 绕过、说明为空。
3. **契约纯函数**：`contracts_match`、`normalize_schema`、`describe_contract_difference`，验证嵌套枚举、约束、默认值、字段说明、无序数组、字面量数组和差异路径。
4. **Nacos 假客户端**：`NacosRegistry` 复用核心比较，验证同版本嵌套枚举冲突和同版本同契约仍可注册。
5. **快照脚本**：默认检查不改文件，差异返回非零退码，`--write` 结果确定，运行过程不创建 Nacos 客户端。
6. **派生验收**：验证移除 demo 后通用验证、双模块和单模块 probe、构建、解包直连仍通过。

主要测试新增于 `tests/test_tool_metadata.py`、`tests/test_tool_contract.py`、`tests/test_contract_snapshot.py`、`tests/test_demo.py` 和 `tests/test_nacos_registry.py`。嵌套枚举样例位于 `tests/support/nested_contract.py`，原有 `tests/test_nacos_contract.py` 由新的核心契约测试取代。

## 待确认问题

无。范围、元数据强制程度、比较规则、快照方式、版本和 Nacos 边界均已确认。未决的实现细节只有命名与本地组织，按本设计执行。

实施时需要补充的事实：当前 `feature/mcp-02-tool-contract` 仍指向 MCP-01 的 `7fc498a`；本轮没有代码改动。开始实现前以该基线为准。

## 修订记录

| 日期 | 改动 | 原因 |
|---|---|---|
| 2026-12-19 | 初稿 | 将 grilling 中确认的 MCP-02 需求和设计决策整理为规格与设计 |
