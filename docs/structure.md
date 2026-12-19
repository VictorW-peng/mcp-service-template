# MCP 模块结构与开发边界

入口为 `src/app/main.py`。它向 `core/application.py` 的 `create_app(business=application)` 传入唯一清单。所有工具共用同一 FastMCP、`/mcp`、入口鉴权和生命周期。Nacos 从该实例读取工具。直连时关闭注册，模块不接触注册中心。

## 工具定义与契约

注册工具时必须用 `ToolMetadata` 显式声明读写属性。写入工具还要声明 `idempotent` 和 `destructive`，只读工具由框架生成 `readOnlyHint=true`、`destructiveHint=false`、`idempotentHint=true`。缺少元数据、声明矛盾、说明为空或直接传原始 `annotations` 都会在装配时失败。annotations 只是调用提示，不授予权限。

公开函数的参数用 `Annotated[..., Field(...)]` 声明约束和字段说明，返回类型用具名 Pydantic 模型，这样 `tools/list` 的 `inputSchema` 和 `outputSchema` 与实际调用一致。动态限额仍在服务中复核并写进工具说明。说明优先使用显式 `description`，否则取函数文档字符串，框架会在末尾追加 `维护模块：<模块名>`。

公开的 `tools/list` 契约变化必须提升 `APP_SERVICE_VERSION`。发布前运行 `python scripts/contract_snapshot.py` 检查 `tests/contracts/demo-tools.json`；默认只输出 diff 并以非零退出，审阅后用 `--write` 显式更新。输入契约的规范化和比较位于 `app.core.tool_contract`，不依赖 Nacos；同版本注册时继续比较完整的规范化输入定义，嵌套字段和枚举变化也会被拒绝。

## 从原有装配方式迁移

- 将 `modules/registry.py` 的 `MODULES` 移至 `modules/application.py`，改用 `application = BusinessApp(modules=(... ,))`。原 `Module` 改成 `ModuleDefinition`，测试从 `modules=` 迁至 `business=`。空清单用 `BusinessApp()`，只有 local 环境允许零工具。
- 业务只从 `app.extensions` 和领域代码导入。原三参数回调改成同步的 `register_tools(tools, context)`。在 `mcp.py` 用 `@tools.tool(metadata=ToolMetadata(read_only=True))` 或显式名称注册同步、异步工具，并写明工具说明。名称默认取函数名，跨模块和同模块都要唯一。
- `ModuleContext[T]` 提供 `module_name`、`settings` 和 `resources`。配置类型继承 `ModuleSettings`，字段从 `demo_max_items` 迁为 `max_items`，环境变量仍是 `DEMO_MAX_ITEMS`。模块名用小写蛇形，避开框架和 shared 前缀。三份标准配置同步增删变量及说明。完整键冲突会阻止装配。
- `service.py` 仅接收明确依赖。适配层可抛出 `PublicToolError` 表达已脱敏的业务错误，禁止传入原始异常、参数或凭据。保持工具输入输出，变更契约时提升 `APP_SERVICE_VERSION`。完整示例见[派生指南](onboarding.md)。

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
