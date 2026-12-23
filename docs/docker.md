# Docker 本地调试

服务根的 [compose.yaml](../backend/compose.yaml) 同时定义本地构建与运行配置。构建上下文为服务根目录，使用 Dockerfile 的 `runtime` 阶段。正式交付使用[标签构建与配套生产编排](releases/README.md)。

## 本地试跑

使用支持 BuildKit 的 Docker 和 Compose v2.24+。Mac 可用 Docker Desktop，Windows 选择 Linux 容器。构建机需要能拉取 `python:3.13-slim` 并访问 `uv.toml` 的依赖源。以下命令用 Bash，在服务根目录 `backend/` 执行。

```bash
docker compose build
export APP_ENV=local
# 首次试跑生成两份独立的随机令牌，已有文件会保留。
if [ ! -e .env.local.local ]; then
  (umask 077 && openssl rand -hex 32 | sed 's/^/SECURITY_BEARER_TOKEN=/' > .env.local.local &&
   openssl rand -hex 32 | sed 's/^/OBSERVABILITY_METRICS_TOKEN=/' >> .env.local.local)
fi
docker compose up -d --no-build --pull never --wait
curl -fsS http://127.0.0.1:18082/health/readiness
docker compose ps
```

MCP 客户端连接 `http://127.0.0.1:18082/mcp`，用对应的 Bearer 令牌。改代码后重新执行 build 和 up。结束试跑用 `docker compose down`。容器进程由 Docker 管理，宿主机启停脚本只管理本机开发进程。

模板维护者可在安装开发依赖后运行 `.venv/bin/python -m pytest tests/docker_smoke.py`。该专项从临时副本构建，在只有部署文件和测试配置的目录启动，检查非特权用户、私有文件隔离、就绪、鉴权、指标和官方 MCP 客户端调用，最后清理测试容器及其独立镜像。默认 `bash service.sh verify` 无需 Docker。
