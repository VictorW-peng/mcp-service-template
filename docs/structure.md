# MCP 模块结构与开发边界

入口为 `src/app/main.py`。它向 `core/application.py` 的 `create_app(business=application)` 传入唯一清单。所有工具共用同一 FastMCP、`/mcp`、入口鉴权和生命周期。Nacos 从该实例读取工具。直连时关闭注册，模块不接触注册中心。

## 从原有装配方式迁移

- 将 `modules/registry.py` 的 `MODULES` 移至 `modules/application.py`，改用 `application = BusinessApp(modules=(... ,))`。原 `Module` 改成 `ModuleDefinition`，测试从 `modules=` 迁至 `business=`。空清单用 `BusinessApp()`，只有 local 环境允许零工具。
- 业务只从 `app.extensions` 和领域代码导入。原三参数回调改成同步的 `register_tools(tools, context)`。在 `mcp.py` 用 `@tools.tool()` 或显式名称注册同步、异步工具。名称默认取函数名，跨模块和同模块都要唯一。
- `ModuleContext[T]` 提供 `module_name`、`settings` 和 `resources`。配置类型继承 `ModuleSettings`，字段从 `demo_max_items` 迁为 `max_items`，环境变量仍是 `DEMO_MAX_ITEMS`。模块名用小写蛇形，避开框架和 shared 前缀。三份标准配置同步增删变量及说明。完整键冲突会阻止装配。
- `service.py` 仅接收明确依赖。适配层可抛出 `PublicToolError` 表达已脱敏的业务错误，禁止传入原始异常、参数或凭据。保持工具输入输出，变更契约时提升 `APP_SERVICE_VERSION`。完整示例见[派生指南](onboarding.md)。

## 共享与私有资源

以下片段假定领域层已提供带 `start()` 和 `close()` 的客户端，两者均可同步或异步。工厂同步构造对象，在启动阶段连接。把取用函数交给业务服务，每次操作前取用。

```python
from app.extensions import BusinessApp, ModuleDefinition


def shared(resources):
    resources.register("shared.orders", factory=OrdersClient, required=True)


def private(resources, settings):
    resources.register("stock.cache", factory=Cache, enabled=settings.cache_enabled, required=False)


def register_tools(tools, context):
    orders = context.resources.provider("shared.orders")
    cache = context.resources.provider("stock.cache")

    @tools.tool()
    def order_count() -> int:
        return orders().count()

    @tools.tool()
    def cached_count() -> int:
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

开发前明确工具、Schema、服务、客户端、限额和错误码。参照 `standards/templates/service-feature-design.md`（派生时复制）和[验证与交付说明](guide.md)。检查模块配置、资源及协议的公开行为，不另建启动器或端口。
