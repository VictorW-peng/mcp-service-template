# Windows 原生开发脚本

Windows 使用服务根目录的 [dev.ps1](../../dev.ps1)，动作与 Linux 的 [dev.sh](../../dev.sh) 一致。在本程序目录使用 Windows PowerShell 5.1 或 PowerShell 7 执行；平台实现位于本目录，不依赖仓库上级目录。工具链按本项目原有基线准备，脚本不安装全局工具、不修改全局源或执行策略。

```powershell
.\dev.ps1
.\dev.ps1 install
.\dev.ps1 verify
.\dev.ps1 start local
.\dev.ps1 status
.\dev.ps1 logs
.\dev.ps1 restart local
.\dev.ps1 stop
.\dev.ps1 test -q tests/test_demo.py
.\dev.ps1 build production
.\dev.ps1 clean
```

离线 Nacos 专项用 `.\dev.ps1 verify -Nacos`，含专项全量用 `.\dev.ps1 verify -All`。`install` 加 `--refresh-lock` 时更新依赖锁；`run` 在前台运行服务，按 Ctrl+C 停服。

本机策略阻止脚本时，可对单次调用使用 `powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\dev.ps1 install`；企业策略优先，不修改机器或用户策略。

Windows 状态与日志位于 `.runtime/windows/`。停服等待窗口读取启动时解析的 `MCP_SHUTDOWN_TIMEOUT_SECONDS` 并写入同一启动记录，同时传给受管 worker 的 Job Object 等待逻辑；内层保留 ASGI 收尾与业务关闭预算，外层再覆盖终止和轮询时间。启停支持 local、test；切换环境先 restart，production 运行交外部服务管理器。进程创建时先暂停、归属专属 Windows Job Object 后恢复，停止前核对创建时间、路径与随机标记；先尝试 CTRL_BREAK，超时仅清理该 Job Object 内的进程树。身份异常时保留记录和日志，拒绝猜测归属，不按进程名或端口终止程序。

安装、构建、验证与清理遇到服务记录时会拒绝操作；Linux 或旧 Windows 服务记录通过原入口处理。clean 仅删除本程序构建/检查产物，保留配置、依赖与日志，拒绝越界路径、符号链接或目录联接。verify 包含 20 项 Windows 进程/清理契约；Linux 专项测试只在 Linux 验证，Windows 跳过项单独报告。

配置沿用既有文件和进程环境，进程变量优先。脚本不会执行 dotenv 内容，Shell 插值需改成字面量或通过环境注入。调用结束后恢复当前目录和环境变量。源码与依赖锁不因安装自动更新。

工具链为 Python 3.13、uv；使用现有 pyproject.toml、uv.lock 与受控源，按冻结的带哈希导出同步依赖。Windows 与 Linux 都使用服务根目录的 `.venv/`，由当前平台分别创建，不跨系统复制虚拟环境。

本地运行需先准备项目 .env.local。build 复用白名单打包器，携带 dev.ps1 与 scripts/windows/ 实现，不携带仓库根 docs/，排除真实配置和运行状态。真实 Nacos 联调需另行验收。

common.ps1、project.ps1、worker.ps1、process-job.cs 为内部实现；日常只调用服务根目录的 dev.ps1。Windows 安装/构建成功不代替真实依赖、目标部署或公司环境验收。

构建仅检查依赖状态并生成运行产物，不自动调用 Ruff、pytest 或 Windows 脚本测试。完整源码验证使用 `.\dev.ps1 verify`；产物排除 tests/ 与 scripts/windows/tests/，测试源码继续保留在项目中。


[调用审计与监控](../../../docs/observability.md)与 Linux 共用配置。启动时关闭 Uvicorn 原始访问日志，停机记录追加审计排空预算。独立验证使用 `.venv\Scripts\python.exe scripts\verify_observability.py`，在开发副本中执行。
