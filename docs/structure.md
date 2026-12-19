# MCP 模块结构与开发边界

本工程采用一个 ASGI 应用、统一 /mcp transport 和一套配置/依赖。入口为 src/app/main.py，core/application.py 负责装配，示例模块与共享资源共用鉴权和生命周期。

## 模块与资源

| 目录/文件 | 当前职责 |
| --- | --- |
| core/ | 配置、入口鉴权、应用装配、启动与关闭 |
| core/resources.py | 共享资源的注册、启动、关闭与就绪状态 |
| core/nacos/ | Nacos 注册编排、SDK 适配、工具契约比较与失败分类 |
| modules/demo/mcp.py | 显式注册示例工具 |
| modules/demo/schemas.py、service.py、errors.py | 输入输出、业务逻辑和错误码 |
| observability/ | 日志与 Prometheus 指标 |

工具名称与参数契约见 [使用指南](guide.md)。mcp.py 是各领域的显式注册清单，复杂实现可拆辅助文件；模块共用进程、端口、依赖和根级启停脚本。

新增模块：复制 modules/demo/，在 create_app() 里构造服务并调用 register_tools，需要配置就在 Settings 增加字段。模块不自行管理应用入口、连接池或生命周期。

## 配置与资源生命周期

根 .env.local / .env.test / .env.production 按环境提供配置，环境变量优先；真实凭据只由运行环境注入。变量名与 Settings 字段一一对应，分组靠前缀（APP_、SERVER_、MCP_、SECURITY_、DEMO_、OBSERVABILITY_、NACOS_）。

共享资源（包括 Nacos 注册）由应用创建一次并统一关闭。需要外部客户端时，在 core/resources.py 注册 start/close 回调，状态自动进入 /health/readiness；模块只调用已装配的服务。

## 开发与验证

正式功能先填写 `standards/templates/service-feature-design.md`（初始化时复制到项目根 `standards/`），再补充 Tool/Schema、幂等与限额、鉴权和客户端兼容验收。实现遵循 `mcp.py → service → 领域实现`，参数模型与外部 SDK 类型在边界转换；不增设第二个进程入口。

新增功能先明确 Tool、Schema、业务服务、外部客户端、限额和错误语义，再接入领域注册清单。保留现有工具契约，破坏性变化须同时维护客户端兼容策略，并提升 APP_SERVICE_VERSION。

测试根采用 importlib 导入模式，运行统一业务与 MCP 协议测试。真实 Nacos 联调和生产环境验收单独执行。构建与运行命令见 [使用指南](guide.md)，运行资源白名单由 scripts/build_artifact.py 和对应测试维护。
