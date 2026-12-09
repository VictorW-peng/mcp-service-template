# Python MCP Template

单进程的 Excel/PDF MCP 服务，与 Java + React、Python + React 两套 Web 工程并列独立运行，不包含 React。一个 ASGI 应用、一个 /mcp 入口、一套依赖和配置。

## 代码结构

```text
python-mcp-template/
  src/app/
    main.py                 唯一 ASGI 入口
    core/                   统一配置、鉴权、生命周期与应用装配
    clients/                共享 Dify、MinIO 客户端
    modules/
      excel/
        mcp.py              Excel 工具注册
        schemas.py          输入输出模型
        service.py          业务编排
        tools/              各工具的参数适配
        workbook_*.py       工作簿读取、创建、写入等实现
      pdf/
        mcp.py              PDF 工具注册
        schemas/            按文本、内容、生成拆分的模型
        service.py          PDF 服务装配
        tools/              各工具的参数适配
        pdf_*.py            提取、生成及安全渲染实现
        templates/          受批准的 PDF 模板
    observability/          日志和指标
  tests/                    统一测试，含 Excel/PDF 业务和 MCP 协议测试
  scripts/                  生命周期公共函数及源码打包器
  docs/                     结构、迁移与开发约定
  pyproject.toml            唯一依赖声明
  uv.lock                   唯一版本与哈希锁文件
  uv.toml                   唯一依赖源配置
```

复杂 PDF 模型保留 schemas/ 包，工作簿实现保留多个辅助文件，避免为追求文件名一致而形成大文件。模块没有独立的 main.py、端口、虚拟环境或启动脚本。

## 服务与工具

统一地址：`http://127.0.0.1:18082/mcp`。

| 模块 | 工具 |
| --- | --- |
| Excel 核心 | excel_to_content、content_to_excel、fill_excel_template |
| Excel 兼容 | read_excel、write_excel_rows、write_excel_cells |
| PDF 核心 | pdf_to_content、content_to_pdf |
| PDF 兼容 | extract_pdf_text |

保留上述 9 个工具的名称及输入输出模型。配置 `EXCEL__ENABLED`、`PDF__ENABLED` 可控制模块是否注册；兼容工具可通过各模块的兼容开关关闭。更改注册配置需重启整个服务。

健康接口为 `/health`、`/health/liveness`、`/health/readiness`，指标入口为 `/metrics`。健康和指标无需 Token。旧的 `/internal/mcp/services/*` 主控接口已移除，不再支持单独启停某个模块。Excel/PDF 当前没有固定 REST 业务接口，Java 编排或 MCP 客户端使用标准 MCP 协议调用。

## 安装与运行

Python >=3.13、uv；启停脚本需要 Linux 的 /proc、setsid、flock。Windows 原生操作使用 [windows/](../windows/README.md) 中的 PowerShell 入口；macOS 运行尚未验收。不能跨系统复制 .venv。

在本程序目录执行：

```bash
bash ./install.sh
# 标准配置已随源码提供；检查 .env.local，并通过环境注入实际凭据。
bash ./start.sh local
bash ./restart.sh local
bash ./stop.sh
bash ./verify.sh
bash ./build.sh production
bash ./clean.sh
```

start.sh 只复用已安装环境，不重锁、不自动安装依赖；生产进程仍由外部交付流程管理。PID 和进程日志位于 `.runtime/python-mcp-template.pid`、`.runtime/python-mcp-template.log`。

依赖版本由 uv.lock 锁定，当前 MCP SDK 使用 v1 API，与现有工具实现一致；不与 Python Web 后端的 SDK 或虚拟环境混用。只有依赖变化才执行 `bash ./install.sh --refresh-lock`。更换内网源只修改 uv.toml，安装离线导出锁定版本和哈希，再按指定源执行 uv pip sync --require-hashes。

## 配置与安全

按 APP__ENV 读取 `.env.local`、`.env.test` 或 `.env.production`；环境变量优先。`APP__ENV` 仅允许 local/test/production，所有模块配置使用嵌套变量，不再读取 config.yaml。

- `SECURITY__BEARER_TOKEN`：统一 MCP Token，客户端使用 `Authorization: Bearer <token>`；test/production 或非回环监听必须配置。
- `MCP__ALLOWED_HOSTS`、`MCP__ALLOWED_ORIGINS`：JSON 数组，保留 SDK 的 DNS rebinding 防护；内网访问须配置明确的允许来源及防火墙。
- `DIFY_FILES__*`：两模块共用的受限文件下载配置；只允许已配置的精确来源，不跟随重定向。
- `MINIO__*`：两模块共用的输出存储，默认关闭；生成文件和模板输出前须启用并注入凭据。
- `EXCEL__*`、`PDF__*`：模块开关、输入输出大小、操作数量、页数及 OCR 限制。

每个配置项的用途、单位和默认值见三份中文环境配置。

## Nacos 注册

test/production 默认启用，local 默认关闭。启动时按 `APP__SERVICE_NAME`、`APP__SERVICE_VERSION` 发布定义并注册运行端点；同一版本重启幂等，工具契约变化必须升版本。

- `NACOS__ENABLED`：是否注册；关闭后不连 Nacos。
- `NACOS__SERVER_ADDR`、`NACOS__NAMESPACE`、`NACOS__USERNAME`、`NACOS__PASSWORD`：注册中心地址与凭据；Nacos 客户端需要 8848 与 9848 两个端口。
- `NACOS__PUBLIC_HOST`、`NACOS__PUBLIC_PORT`：登记给调用方的地址，必须是调用方可达的非回环地址。
- `NACOS__REQUIRED`：注册失败是否阻止启动；默认 false，失败时 readiness 返回 503。

跨机验收使用 `scripts/verify_nacos.py`：按精确版本发现、连接端点、`tools/list` 并调用一个已知工具。

真实配置、凭据和迁移备份不进入源码包。OCR 默认关闭；Tesseract 引擎与语言数据属于运行环境，Python 依赖安装不自动准备这些系统组件。

## 测试与交付

verify.sh 在同一个环境执行 Ruff 和全部 pytest。业务测试覆盖读取、创建、模板安全、PDF 内容与生成、客户端限流边界及错误脱敏；统一入口测试通过官方 MCP Client 完成 initialize、tools/list、tools/call，使用真实工作簿/PDF 处理逻辑和模拟的外部存储。

build.sh 默认 production，只检查解释器与锁文件后生成 `dist/python-mcp-template-0.1.0-production.tar.gz` 和 SHA-256 文件，包内附 BUILD_ENV 与 MANIFEST.sha256。它包含模块源码、PDF 运行模板和根级脚本，排除 tests/、windows/tests/、Python、wheelhouse、.venv、实际 dotenv 与 .runtime。Ruff、pytest 和 Windows 脚本契约在完整源码目录通过 verify 单独执行；构建包用于部署运行，不作为测试源码输入。

本工程在自己的目录独立构建和交付，没有仓库根统一发布层。迁移差异和客户端切换方式见 docs/structure.md。
