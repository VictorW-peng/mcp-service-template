# MCP 模块结构与开发边界

本工程采用一个 ASGI 应用、统一 /mcp transport 和一套配置/依赖。入口为 src/app/main.py，core/application.py 负责装配，示例模块与共享资源共用鉴权和生命周期。

## 模块与资源

| 目录/文件 | 当前职责 |
| --- | --- |
| core/ | 配置、入口鉴权、应用装配、启动与关闭 |
| core/resources.py | 共享资源的注册、启动、关闭与就绪状态 |
| core/nacos/ | Nacos 注册编排、SDK 适配、工具契约比较与失败分类 |
| core/modules.py | 模块配置注入、模块名和工具名冲突校验 |
| modules/registry.py | 业务模块的显式装配清单 |
| modules/demo/mcp.py | 显式注册示例工具 |
| modules/demo/schemas.py、service.py、errors.py | 输入输出、业务逻辑和错误码 |
| observability/ | 日志与 Prometheus 指标 |

工具名称与参数契约见 [使用指南](guide.md)。mcp.py 是各领域的显式注册清单，复杂实现可拆辅助文件；模块共用进程、端口、依赖和根级启停脚本。

模块通过 `modules/registry.py` 的 `MODULES` 显式注册。每个 `Module` 指定模块名、同步的 `register_tools(mcp, config, resources)` 和可选配置类型。模块名以小写英文字母开头，仅含小写字母、数字和下划线。去掉某个模块的清单项和导入即可停止装配。工具名来自实际注册，Nacos 读取同一实例的工具清单。详见[派生示例](onboarding.md)。

## 配置与资源生命周期

核心 `Settings` 与模块自己的 `ModuleSettings` 子类使用同一套环境覆盖规则。示例的 `demo_max_items` 已移到 `modules/demo/config.py`，部署仍使用 `DEMO_MAX_ITEMS`。自定义装配代码需改为接收对应模块的配置对象。

共享客户端由业务装配代码创建一次，连接工作放在启动回调里，避免构造时访问外部系统。例如在统一的业务装配入口登记客户端，再在工具调用时取用。

```python
resources.register("orders", enabled=config.orders_enabled,
                   start=client.start, close=client.close, value=client)

# 工具执行阶段
orders = resources.get("orders")
```

| 状态 | 取用结果 |
| --- | --- |
| 未登记 | `KeyError`，检查装配清单 |
| 未启用 | `CapabilityDisabledError`，跳过启停，不阻塞就绪 |
| 已启用但启动失败 | `CapabilityStartupError`，清理失败的客户端，整体就绪返回 503 |
| 尚未启动、已关闭或未提供客户端 | `CapabilityNotReadyError` |
| 已就绪 | 返回同一客户端实例 |

工具在业务边界将异常转成公开错误，调用方不应看到上游错误详情。不同模块可共享一个资源名，不能重复登记。应用按登记顺序启动，逆序关闭，失败不阻止其他独立资源启动。保留 `nacos` 名称用于核心注册服务。

## 开发与验证

正式功能先填写 `standards/templates/service-feature-design.md`（初始化时复制到项目根 `standards/`），再补充 Tool/Schema、幂等与限额、鉴权和客户端兼容验收。实现遵循 `mcp.py → service → 领域实现`，参数模型与外部 SDK 类型在边界转换；不增设第二个进程入口。

新增功能先明确 Tool、Schema、业务服务、外部客户端、限额和错误语义，再接入领域注册清单。保留现有工具契约，破坏性变化须同时维护客户端兼容策略，并提升 APP_SERVICE_VERSION。

测试根采用 importlib 导入模式，运行统一业务与 MCP 协议测试。真实 Nacos 联调和生产环境验收单独执行。构建与运行命令见 [使用指南](guide.md)，运行资源白名单由 scripts/build_artifact.py 和对应测试维护。
