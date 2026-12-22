# Docker 镜像构建与发布

构建机从指定 Git 提交生成 Linux 镜像，部署机只需镜像、[compose.yaml](../backend/compose.yaml) 和运行配置。每次改代码都构建新镜像，测试和生产复用同一份镜像。保留上一版镜像和配套配置用于回滚。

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

模板维护者可在安装开发依赖后运行 `.venv/bin/python -m pytest tests/docker_smoke.py`。该专项从临时副本构建，在只有部署文件和测试配置的目录启动，检查非特权用户、私有文件隔离、就绪、鉴权、指标和官方 MCP 客户端调用，最后清理测试容器及其独立镜像。默认 `bash dev.sh verify` 无需 Docker。

## 构建机发布

源码目录会自动合并 [compose.override.yaml](../backend/compose.override.yaml) 中的构建配置。先完成项目验证，再从干净的检出目录构建。将示例仓库替换成已登录的内部仓库，派生项目使用独立的镜像名。

```bash
export MCP_IMAGE="registry.example.com/team/order-mcp:1.0.0-$(git rev-parse --short=12 HEAD)"
docker compose build --pull
docker compose push
```

构建机和部署机的 CPU 架构需要匹配。在 Apple Silicon 上为 x86_64 Linux 构建时，可以在支持跨平台构建的环境中改用 `docker buildx build --platform linux/amd64 -t "$MCP_IMAGE" --push .`。无仓库时可用 `docker save -o mcp-image.tar "$MCP_IMAGE"` 和 `docker load -i mcp-image.tar` 传递镜像，部署时跳过 pull。

[Dockerfile](../backend/Dockerfile) 先按 `uv.lock` 离线导出运行依赖，联网按哈希安装，再校验工程身份与标准配置并复制源码。只改源码可复用依赖层。[.dockerignore](../backend/.dockerignore) 只放行构建所需文件，业务代码默认只包含 `src/` 下的 Python 文件。新增运行资源时同步维护白名单。镜像版本用于追踪发布，工具契约变化还须提升 `APP_SERVICE_VERSION`。

## 部署机更新和回滚

固定使用同一部署目录。将 `compose.yaml` 放入该目录，通过凭据管理系统下发仅运行账户可读的 `.env.production.local`。文件按每行一个 `KEY=value` 编写。部署机无需 Python、uv 或源码。

- 默认 `APP_ENV=production`。Compose 读取 `.env.<APP_ENV>.local` 并将值传入容器。仅在宿主机 export 业务变量不会自动传入容器。也可由编排平台直接向容器注入环境变量。禁止把真实值写入标准配置、构建参数或镜像。
- 容器监听 `0.0.0.0:18082`，所有环境都要设置 `SECURITY_BEARER_TOKEN`。默认启用指标，还需独立的 `OBSERVABILITY_METRICS_TOKEN`。注册了 access 工具时按[调用审计](observability.md)设置独立审计密钥。
- 宿主机默认只发布到 `127.0.0.1:18082`。跨机访问时在 Compose 命令环境设置 `BIND_ADDRESS` 和 `MCP_PORT`，并在运行配置中用 JSON 数组指定 `MCP_ALLOWED_HOSTS`，例如 `MCP_ALLOWED_HOSTS='["mcp.example.com:18082"]'`。按需配置 `MCP_ALLOWED_ORIGINS`。Nacos 默认关闭，启用时 `NACOS_PUBLIC_HOST` 和 `NACOS_PUBLIC_PORT` 应填调用方实际能访问的地址和端口。
- Docker 用 `/health/readiness` 判断可用性。Nacos 注册失败可能导致容器不健康。默认停止宽限为 60 秒，调大应用关闭或审计排空超时时同步调大 Compose 变量 `MCP_STOP_GRACE_PERIOD`。

```bash
export APP_ENV=production
# 替换为构建机实际发布的完整镜像引用，生产优先使用仓库摘要。
export MCP_IMAGE=registry.example.com/team/order-mcp:1.0.0-0123456789ab
docker compose -f compose.yaml pull
docker compose -f compose.yaml up -d --no-build --pull never --wait
docker compose -f compose.yaml ps
```

发布 2.0 时更新 `MCP_IMAGE` 并重复 pull 和 up。回滚时恢复上一版引用和对应配置后重复同一流程。仅执行 restart 仍会使用旧容器。单实例换版期间可能短暂中断，旧镜像的保留和清理由发布平台管理。
