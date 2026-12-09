# python-mcp-template 当前状态

更新日期：2026-11-10。

## 当前实现

- build.sh / windows/build.ps1 只构建应用产物，测试与 lint 通过 verify 或独立测试命令执行；测试源码保留在项目内，构建产物排除测试目录。local/test/production 仍按原环境语义构建。
- 本套直接复制、独立使用；完整保留本套脚本、配置、测试与 DBA 输入，公共规范按初始化指南复制并调整引用。采用公共 Python 通则；Tool/Schema、共享客户端、鉴权与协议测试仍由本套规则确定，新增本项目初始化指南。
- 单进程 Excel/PDF MCP，9 个工具、共享配置和生命周期；test/production 均要求入口 Token。
- 直接维护可提交的 .env.local、.env.test、.env.production；标准配置只含默认值和占位值，不保留 example 副本。本机私有覆盖被 Git 忽略且不入包。
- Linux 与 Windows 脚本各自维护依赖和进程，test 可构建与启停，production 由外部交付流程管理。

## 最近验证

- 本轮构建/测试分离：Windows/Linux verify 各 151 项测试通过，Windows 另有 20 项进程/清理契约通过；两端 test 构建通过，源码归档与哈希清单检查确认排除 tests/ 与 windows/tests/，保留 PDF HTML 运行模板、三环境配置及 Windows 运行辅助文件。
- 以下为此前工程验证记录；当前目标环境、外部依赖及部署验收仍按实际证据另行记录。
- Windows/Linux Ruff 与 151 项测试通过，test 源码构建通过；白名单包含三份标准配置、Windows 脚本和 PDF 模板，不包含私有覆盖。
- Windows test 启动/健康/停止通过；使用临时进程 Token、关闭外部客户端，未授权 MCP 请求返回 401。未新增真实凭据文件。
- 仓库 21 份标准配置均存在且未被 Git 忽略，28 个私有覆盖路径仍被忽略；源码导出选择全部标准配置，不包含私有文件。79 份 PowerShell 脚本在 5.1/7 解析通过。

## 待办与边界

- 真实 Dify/MinIO、目标环境鉴权、负载、恢复及回滚仍待验收。
- 本轮构建/测试分离及此前规范整理已完成；本地提交与远程同步状态以 Git 记录为准。旧公司传输包保持原样；仓库改名和交付边界见 [仓库入口](../../README.md)。
