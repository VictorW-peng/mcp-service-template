# 从 MCP 模板建立新项目

先读 [项目规则](../AGENTS.md) 与 [开发边界](structure.md)，提供项目名称和完整目标目录。确认需要保留的工具、协议路径、入口认证、Host/Origin、外部文件来源与存储；已有决定直接复用，未决项保持待定。

直接复制本套源码，保留 tests/、scripts/、windows/、docs/、三份标准配置、Shell 入口、pyproject.toml、uv.lock、uv.toml；记录完整来源提交。不复制 `.git`、`.scratch/`、依赖、虚拟环境、产物、缓存、运行数据或私有配置。

按实际业务定点修改 `APP_SERVICE_NAME`、`OBSERVABILITY_METRICS_NAMESPACE`、构建产物标识、脚本进程标记与测试；保留第三方版本及现有工具契约。内部 Python 包 `app` 可以继续使用；工具增删须同步注册、schema、权限、限额、文档和协议测试。替换 `modules/demo/` 后必须提升 `APP_SERVICE_VERSION`，否则同一版本号的旧契约会在 Nacos 注册时被判为冲突。不能用全局替换修改 SDK 或外部系统名。

将 README、AGENTS 和 docs 索引改为目标事实。把维护仓库 standards/ 中的 python/ 与 templates/service-feature-design.md 复制到目标根 standards/，生成只列实际资料的规范索引；根文档引用 standards/，docs 下的文档引用 ../standards/。专项 MCP 规则继续在本项目维护。

初始化只复制和修改文件；不安装依赖、不运行测试/生成器、不构建、不启动、不连接 Nacos 或任何外部系统、不初始化数据库、不创建远程仓库或部署目录。实际功能开发再按结构指南执行 verify、协议和资源完整性检查。测试与生产必须注入入口 Token；登记给调用方的地址必须被 MCP_ALLOWED_HOSTS 覆盖。
