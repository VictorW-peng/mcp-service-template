# 从 MCP 模板建立新项目

完整的派生步骤、验收点和失败对照见 [派生与注册指南](onboarding.md)；本文只保留复制阶段的规则。

先读 [项目规则](../AGENTS.md) 与 [开发边界](structure.md)，提供项目名称和完整目标目录。确认需要保留的工具、协议路径、入口认证、Host/Origin、外部依赖；已有决定直接复用，未决项保持待定。

按[复制命令](onboarding.md#1-复制工程)复制本套源码，`backend/` 是服务根目录（template.json、src/、tests/、scripts/、三份标准配置、`service.sh` / `service.ps1`、pyproject.toml、uv.lock、uv.toml 都在其中），根目录保留 docs/、examples/、AGENTS.md、CONTEXT.md 和 README.md；记录完整来源提交。不复制 .git、.scratch/、依赖、虚拟环境、产物、缓存、运行数据，以及 .env.<env>.local 这类本机覆盖文件。

将 README、AGENTS 和 docs 索引改为目标事实。把维护仓库 standards/ 中的 python/ 与 templates/service-feature-design.md 复制到目标根 standards/，生成只列实际资料的规范索引；根文档引用 standards/，docs 下的文档引用 ../standards/。专项 MCP 规则继续在本项目维护。

在独立副本的 `backend/` 目录运行 `python3.13 scripts/template.py init order-mcp 1.0.0 --template-repository https://github.com/VictorW-peng/mcp-service-template --template-commit "$source_commit"`，再用 `python3.13 scripts/template.py check` 只读检查来源、身份、标准配置和运行记录。Windows 使用同一脚本。保留标准 `.env.local`，仅排除 `.env.*.local` 等真实覆盖。工程名应能用于文件名，例如 `order-mcp`，版本以数字开头。不要改 Python 元数据或刷新锁文件。

初始化只复制和修改文件；不安装依赖、不运行测试/生成器、不构建、不启动、不连接 Nacos 或任何外部系统、不初始化数据库、不创建远程仓库或部署目录。身份修改、模块替换、注册与验收按 [派生与注册指南](onboarding.md) 执行。
