# Linux 源码与镜像交付

模板用于开发和[本地镜像调试](../docker.md)。正式构建只接受[完成初始化](../onboarding.md)的业务工程。已有项目先读[迁移说明](migration.md)。构建和预检不会发布 Nacos 服务定义。

## 确定输入

在 Linux 服务根（通常为 `backend/`）准备 Python 3.13、Git 和 uv。镜像另需 Docker Buildx、对应架构的构建节点或仿真、基础镜像和依赖源访问权限。先在业务仓提交改动，运行 `bash service.sh verify`，选择验证通过的提交打标签。验证与打标签由交付人员负责。

- 接受轻量或附注标签 `v1.0.0`、`mcp/v1.0.0`。HEAD 必须指向该提交，整个业务仓（含服务目录外）没有暂存、未暂存或未忽略的未跟踪改动。独立仓和嵌入目录均从该提交读取服务树。
- 版本必须逐字匹配 application.json 的 version。项目名使用不含点号的小写仓库路径段，如 equipment-mcp。服务定义版本 `APP_SERVICE_VERSION` 仅随工具契约演进，模板版本来自 template.json。
- 两条路径都交付 src 下的运行 Python 代码。业务资源只放在 `src/app/modules/<模块>/resources/` 及子目录，允许 json、yaml、yml、sql、txt、md、html、jinja2。排除隐藏文件、测试、文档目录和缓存。禁止链接。审查资源与三份标准配置的内容，真实值通过部署配置注入。
- 依赖源只改 uv.toml。按 uv.lock 离线导出、按哈希安装运行依赖。构建机需要可用的锁定依赖源或缓存。更新 Dockerfile 时核对 [Python 3.13-slim 索引](https://hub.docker.com/v2/repositories/library/python/tags/3.13-slim) 同时包含 linux/amd64 与 linux/arm64，再更新固定摘要并各跑一次镜像专项。

## 构建

下面的命令独立使用。示例假定应用名为 equipment-mcp，镜像仓库替换为实际主机和命名空间。输出目录相对当前目录，建议放在仓外。

```bash
python3.13 scripts/release.py v1.0.0 --artifact source --output ../../delivery
python3.13 scripts/release.py v1.0.0 --artifact image --registry registry.example.com/team --platform linux/amd64 --output ../../delivery
python3.13 scripts/release.py v1.0.0 --registry registry.example.com/team --platform linux/arm64 --push
```

| 选择 | 结果 |
| --- | --- |
| source | 无需 Docker。生成 `equipment-mcp-1.0.0-source.tar.gz` 和同名 .sha256。包内含 release.json 和文件清单。 |
| image（默认）加 --output | 仅导出 `equipment-mcp-1.0.0-amd64.tar.gz`、同名 .sha256 和 `equipment-mcp-1.0.0-amd64-compose/`，不查询目标发布仓库。 |
| image 加 --push | 使用 Docker 现有登录凭据。只推送时编排目录在服务根 dist/。加 --output 时同时导出，编排目录随包存放。 |

一次只选一种架构。ARM64 的文件名用 arm64。引用形如 `registry.example.com/team/amd64/equipment-mcp:1.0.0`。测试和生产复用同一镜像。发布仓库应启用标签不可变策略并串行构建同一引用。Registry 参数不含协议、标签、摘要或凭据。

参数错误退出 2。失败时以非零状态返回，按已打印的 Verified 项核对部分结果。恢复磁盘空间、构建平台或仓库访问后用同一命令重试。会校验已有内容和身份，冲突时保留文件供排查。不要覆盖旧标签或混用编排目录。通过可信渠道传递交付物和校验文件，SHA-256 只用于完整性校验。

## 生产配置

通过凭据系统分发仅运行账户可读的配置。至少准备 `SECURITY_BEARER_TOKEN` 和独立的 `OBSERVABILITY_METRICS_TOKEN`（指标默认开启）。按工具声明配置委托和审计密钥，见[访问控制](../access.md)。Nacos 默认关闭，启用时核对连接信息、公布地址和允许的 Host。预检只读取本地配置并装配应用，不开端口、不启动资源、不注册。业务模块注册时不得执行外部操作。实际启动后检查 `/health/readiness` 返回 200，并通过 MCP 客户端验收工具。

## 源码部署

在 Linux 现场准备 Python 3.13、uv、Bash、flock、setsid、ps、curl、GNU 工具与 /proc。使用新的版本目录，先在交付目录校验。

```bash
sha256sum -c equipment-mcp-1.0.0-source.tar.gz.sha256
tar -xzf equipment-mcp-1.0.0-source.tar.gz
cd equipment-mcp-1.0.0
sha256sum -c MANIFEST.sha256
# 注入进程环境，或在当前目录准备 .env.production.local
bash service.sh install production
bash service.sh check production
bash service.sh start production
bash service.sh status
```

业务源码目录也能直接执行上述 service.sh 命令。生产安装只同步运行依赖，禁止刷新锁。前台用 `bash service.sh run production`。后台用 `logs`、`restart production`、`stop`。重启预检失败时旧进程继续服务。不要手工清除运行记录或按端口杀进程。切换目录时先在新目录安装和检查，再回旧目录停止实例，最后到新目录启动。

可选 systemd 管理。替换 `deploy/source/mcp.service.in` 的 @NAME@、@USER@、@ROOT@、@ENV_FILE@，依次填写应用名、非特权用户、绝对版本路径、外部配置绝对路径。安装为 /etc/systemd/system/equipment-mcp.service，执行 `systemctl daemon-reload`、`systemctl enable --now equipment-mcp`。用 journalctl 查看日志。同一实例只由一种方式托管。

## 容器部署与回滚

Linux 现场只需 Docker Engine、Compose v2.24+、Bash、awk、sha256sum 和交付物。将对应架构的编排目录整体放到 `/opt/equipment-mcp/1.0.0/`，其中只有 compose.yaml、deploy.sh、release.env。版本目录上一级存放离线包、校验文件和 .env.production.local。需要分版配置时导出 `MCP_ENV_FILE` 指向可读绝对路径。私有文件省略 APP_ENV，容器固定 production 和 0.0.0.0:18082。

```bash
cd /opt/equipment-mcp/1.0.0
bash deploy.sh prepare --pull
# 断网时改用下面一条
# bash deploy.sh prepare --load ../equipment-mcp-1.0.0-amd64.tar.gz
bash deploy.sh check
bash deploy.sh activate
```

prepare 只获取并验证目标镜像。check 在该镜像内预检，失败时当前实例不变。activate 重检后用相同项目名强制重建，禁止构建和拉取，等待就绪最多 120 秒并复核容器镜像 ID。即使只改配置也要重新 activate。无源码挂载和默认卷，日志交 Docker。单实例更换有短暂停机。异常退出按 unless-stopped 恢复，仅 unhealthy 不触发重启。探针间隔 10 秒、超时 5 秒、宽限 30 秒、重试 5 次。

宿主默认 127.0.0.1:18082，按需导出 BIND_ADDRESS、MCP_PORT 并同步调整 Host、Origin 与 Nacos 公布端点。关闭宽限 MCP_STOP_GRACE_PERIOD 默认 60s，应覆盖应用关闭与审计排空预算。断网导入只解决镜像获取，业务依赖与注册中心仍需可达。

日常在同一版本目录运行下列命令，可把 ps 换成 logs 或 stop。沿用上线时的端口和配置路径。

```bash
export MCP_ENV_FILE="${MCP_ENV_FILE:-$PWD/../.env.production.local}"
docker compose -p equipment-mcp --env-file release.env -f "$PWD/compose.yaml" ps
```

切换失败时检查状态和日志。保留旧版本、镜像和匹配的配置，确认业务数据兼容后，回旧目录恢复原配置，必要时重新 prepare，再执行 check、activate 并复验工具。源码部署先停新版本，再按原托管方式启动旧版本。禁止新旧实例同时写入。

## 独立验收

默认 verify 无需 Docker、真实仓库和注册中心。全量含模拟 Nacos 用 `bash service.sh verify --all`。在模板开发环境运行 `bash service.sh test tests/lifecycle_smoke.py` 检查本机启停。具备双平台运行能力的 Linux 构建机用 `bash service.sh test tests/docker_smoke.py` 检查本地和双架构镜像。另在测试仓库与隔离现场按上述流程分别验证在线、断网、错版拒绝、配置重建、退出恢复和两版本回滚，记录业务提交、镜像 ID、容器 ID、就绪与调用结果。
