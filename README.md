# MCP Service Template

一个可运行、可测试、可打包的单进程 MCP 服务模板。默认固定地址直连，可显式启用 Nacos 注册。业务模块直接替换 `backend/src/app/modules/demo/`。

## Linux 交付

完成[派生初始化](docs/onboarding.md)后，在干净的业务标签上用 `backend/scripts/release.py` 构建源码包或单架构镜像。见[正式构建、部署与回滚](docs/releases/README.md)和[旧工程迁移](docs/releases/migration.md)。模板本身可直接[试跑 Docker](docs/docker.md)。

## 本机开发

服务源码与命令都在服务根目录 `backend/` 内：

```bash
cd backend
bash ./service.sh install
bash ./service.sh verify
bash ./service.sh start local
bash ./service.sh restart local
bash ./service.sh stop
```

Python >=3.13、uv；Linux 和 macOS 使用 Bash 管理进程，不能跨系统复制 .venv。Windows 使用 [backend/service.ps1](backend/service.ps1)，说明见 [backend/scripts/windows/README.md](backend/scripts/windows/README.md)。

真实配置、凭据和运行数据不入包。

- [调用审计、独立指标鉴权与升级](docs/observability.md)。
- [文档索引](docs/README.md)。
- [使用与配置指南](docs/guide.md)：工具、鉴权、依赖、运行与交付。
- [模块结构与开发边界](docs/structure.md)。
- [工具结果、错误与数据量控制](docs/results.md)。
- [协作规则](AGENTS.md)。
