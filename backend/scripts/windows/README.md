# Windows 原生开发脚本

Windows 使用服务根目录的 [service.ps1](../../service.ps1)，开发动作与 Linux 的 [service.sh](../../service.sh) 一致。在本程序目录使用 Windows PowerShell 5.1 或 PowerShell 7 执行；平台实现位于本目录，不依赖仓库上级目录。工具链按本项目原有基线准备，脚本不安装全局工具、不修改全局源或执行策略。

```powershell
.\service.ps1
.\service.ps1 install
.\service.ps1 verify
.\service.ps1 start local
.\service.ps1 status
.\service.ps1 logs
.\service.ps1 restart local
.\service.ps1 stop
.\service.ps1 test -q tests/test_demo.py
.\service.ps1 clean
```

离线 Nacos 专项用 `.\service.ps1 verify -Nacos`，含专项全量用 `.\service.ps1 verify -All`。`install` 加 `--refresh-lock` 时更新依赖锁；`run` 在前台运行服务，按 Ctrl+C 停服。

本机策略阻止脚本时，可对单次调用使用 `powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\service.ps1 install`；企业策略优先，不修改机器或用户策略。

Windows 状态与日志位于 `.runtime/windows/`。停服等待窗口读取启动时解析的 `MCP_SHUTDOWN_TIMEOUT_SECONDS` 并写入同一启动记录，同时传给受管 worker 的 Job Object 等待逻辑；内层保留 ASGI 收尾与业务关闭预算，外层再覆盖终止和轮询时间。启停支持 local、test；切换环境先 restart，生产部署使用 Linux。进程创建时先暂停、归属专属 Windows Job Object 后恢复，停止前核对创建时间、路径与随机标记；先尝试 CTRL_BREAK，超时仅清理该 Job Object 内的进程树。身份异常时保留记录和日志，拒绝猜测归属，不按进程名或端口终止程序。

安装、验证与清理遇到服务记录时会拒绝操作；Linux 或旧 Windows 服务记录通过原入口处理。clean 仅删除验证缓存，保留 dist，保留配置、依赖与日志，拒绝越界路径、符号链接或目录联接。verify 包含 Windows 进程/清理契约；Linux 专项测试只在 Linux 验证，Windows 跳过项单独报告。

配置沿用既有文件和进程环境，进程变量优先。脚本不会执行 dotenv 内容，Shell 插值需改成字面量或通过环境注入。调用结束后恢复当前目录和环境变量。源码与依赖锁不因安装自动更新。

工具链为 Python 3.13、uv；使用现有 pyproject.toml、uv.lock 与受控源，按冻结的带哈希导出同步依赖。Windows 与 Linux 都使用服务根目录的 `.venv/`，由当前平台分别创建，不跨系统复制虚拟环境。

本地运行需先准备项目 .env.local。正式构建和部署见 [Linux 交付指南](../../../docs/releases/README.md)。
