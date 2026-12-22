# MCP Service Template

一个可运行、可测试、可打包的单进程 MCP 服务模板。默认固定地址直连，可显式启用 Nacos 注册。业务模块直接替换 `backend/src/app/modules/demo/`。

## 镜像部署

在服务根目录 `backend/` 执行 `docker compose build`，将代码和锁定的运行依赖打进同一个镜像。每次发布使用新标签，部署机只需拉取镜像并重建容器。运行前需要配置独立的 MCP 和指标令牌，详见 [Docker 构建、部署与回滚](docs/docker.md)。

## 本机开发与源码归档

服务源码与命令都在服务根目录 `backend/` 内：

```bash
cd backend
bash ./dev.sh install
bash ./dev.sh verify
bash ./dev.sh build production
bash ./dev.sh start local
bash ./dev.sh restart local
bash ./dev.sh stop
```

Python >=3.13、uv；Linux 管理进程，不能跨系统复制 .venv。Windows 使用 [backend/dev.ps1](backend/dev.ps1)，说明见 [backend/scripts/windows/README.md](backend/scripts/windows/README.md)。

`backend/dist/` 输出源码归档与 SHA-256；真实配置、凭据和运行数据不入包。

- [调用审计、独立指标鉴权与升级](docs/observability.md)。
- [文档索引](docs/README.md)。
- [使用与配置指南](docs/guide.md)：工具、鉴权、依赖、运行与交付。
- [模块结构与开发边界](docs/structure.md)。
- [工具结果、错误与数据量控制](docs/results.md)。
- [协作规则](AGENTS.md)。
