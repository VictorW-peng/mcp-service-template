# MCP 模块结构与开发边界

本工程采用一个 ASGI 应用、统一 /mcp transport 和一套配置/依赖。入口为 src/app/main.py，core/application.py 负责装配；Excel 与 PDF 模块共享客户端、鉴权及生命周期。

## 模块与客户端

| 目录/文件 | 当前职责 |
| --- | --- |
| core/ | 配置、入口鉴权、应用装配、启动与关闭 |
| core/nacos/ | Nacos 注册编排、SDK 适配、工具契约比较与失败分类 |
| clients/ | 统一 Dify / MinIO 客户端及外部访问 |
| modules/excel/mcp.py | 显式注册 Excel 工具 |
| modules/excel/schemas.py、service.py、tools/ | 输入输出、业务编排和参数适配 |
| modules/pdf/mcp.py | 显式注册 PDF 工具 |
| modules/pdf/schemas/、service.py、tools/ | 分组模型、服务装配和工具适配 |
| modules/pdf/templates/ | PDF 运行资源，必须随源码和产物交付 |

工具名称与参数契约见 [使用指南](guide.md)。mcp.py 是各领域的显式注册清单，复杂实现可拆辅助文件；模块共用进程、端口、依赖和根级启停脚本。

## 配置与资源生命周期

根 .env.local / .env.test / .env.production 按环境提供配置，环境变量优先；真实凭据只由运行环境注入。Excel/PDF 配置分别使用 EXCEL__*、PDF__*，共享客户端使用 DIFY_FILES__*、MINIO__*，入口鉴权使用 SECURITY__BEARER_TOKEN。

共享客户端由应用创建一次并统一关闭，模块只调用已装配服务。需要不同来源或存储时，应显式设计多客户端边界；模块不自行管理应用入口、连接池或生命周期。

## 开发与验证

正式功能先填写[服务功能设计](../../standards/templates/service-feature-design.md)，再补充 Tool/Schema、幂等与限额、鉴权和客户端兼容验收。实现遵循 `mcp.py → service → client/领域实现`，参数模型与外部 SDK 类型在边界转换；不增设第二个进程入口。

新增功能先明确 Tool、Schema、业务服务、外部客户端、限额和错误语义，再接入领域注册清单。保留现有工具契约，破坏性变化须同时维护客户端兼容策略。

测试根采用 importlib 导入模式，运行统一业务与 MCP 协议测试。外部存储默认使用替身；真实 Dify/MinIO 联调和生产环境验收单独执行。构建与运行命令见 [使用指南](guide.md)，运行资源白名单由 scripts/build_artifact.py 和对应测试维护。
