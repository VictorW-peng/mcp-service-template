# MCP-07 评审记录

## 评审摘要

- 当前轮次　2 / 3（第 1 轮首次评审、第 2 轮增量复审；未使用追加轮次）。
- 本次操作　增量复审：只复验第 1 轮发现 F01–F07 的修复（`4c1caf6` → `7dd903f`）及受影响回归路径，不重开已通过项。
- 评审结论　**代码评审通过，验收待完成**。适用于 `codex/mcp-07-build-release@7dd903f`，共同祖先 `main@0589671`。
- 未解决阻塞项　0 项，待复验 0 项。F01–F07 已关闭（第 2 轮）。
- 非阻塞建议　0 项。
- 必要验收　离线自动化回归通过；设计 R01–R06 实机验收尚未签收，见[必要验收缺口](#必要验收缺口)。
- 下一步　由交付方在 Linux 构建机、测试镜像仓库和隔离部署机按[交付指南](../../docs/releases/README.md)补 R01–R06 证据；真实 Nacos 注册另行联调。补齐并复核前不结束验收。

## 问题记录

评审问题使用 F 编号以区别设计中的实机验收项 R01–R06。首轮记录未编问题号，本轮按原记录中的发现归并为 F01–F07。

| 编号 | 等级 | 状态 | 依据与触发条件 | 影响 | 验证方法 |
|---|---|---|---|---|---|
| F01 | P1 | 已关闭（第 2 轮） | D02、D07。[release.py](../../backend/scripts/release.py) 的 `COMPONENT` 允许点号，[deploy.sh](../../backend/deploy/compose/deploy.sh) 原样接受 `RELEASE_NAME`；`stock.v2` 可通过正式构建，但 Compose 项目名不允许点号。 | 产物已生成，`docker compose -p stock.v2` 却无法使用，源码与镜像两条交付路径均不能按约定部署。 | 构建端拒绝带点项目名且不写出输出，[test_release.py](../../backend/tests/test_release.py) 的 `test_template_and_compose_incompatible_name_refused` 通过；部署端静态核对 `deploy.sh` 新增 `RELEASE_NAME != *.*`（该分支未单独加负例）。 |
| F02 | P1 | 已关闭（第 2 轮）；Linux 实机证据待补 | D13。[service.sh](../../backend/scripts/linux/service.sh) 原先把 `/proc/<pid>/environ` 的 NUL 换成换行再 `grep -Fx`；环境值自身可含换行，能伪造 `MCP_TEMPLATE_MANAGED_ROOT=`、`MCP_TEMPLATE_MANAGED_LISTENER=` 或 `APP_ENV=` 行。 | 进程归属或监听记录可被换行注入，可能把无关进程认作受管实例；`stop` 会按其进程组发信号。 | 按 NUL 逐条 `read`，只保留归属、环境和监听三个字段并拒绝字段内换行；Linux 该分支须在 R02 实机复验中构造多行环境变量验证（本轮未执行）。 |
| F03 | P1 | 已关闭（第 2 轮） | D11、D13。[preflight.py](../../backend/src/app/core/preflight.py) 原先只做字符集检查：`SERVER_HOST=999.999.999.999`、`MCP_ALLOWED_HOSTS=["example.org:65536"]`、`MCP_ALLOWED_ORIGINS=["https://example.org:bogus"]` 都能通过 `check production`。 | 这些值要到监听或首个请求才失败；`restart production` 先预检再停止旧进程，会让旧实例先停、新实例起不来。 | [validate_host/validate_authority](../../backend/src/app/core/preflight.py) 解析 IP、主机名、端口和 Origin，保留 SDK 的 `:*` 通配端口；[test_preflight.py](../../backend/tests/test_preflight.py) 的三条新负例通过。 |
| F04 | P1 | 已关闭（第 2 轮） | D09。[release_image.py](../../backend/scripts/release_image.py) 的旧 `verify_save` 只核对 manifest、Config、Layer 摘要，不拒绝额外成员；缺少外部 `.sha256` 时 [release_files.py](../../backend/scripts/release_files.py) 的 `publish_archive` 会为它重新计算并补写校验文件。 | 夹带无关成员的离线镜像包可以通过校验并得到新的校验文件，污染后续交付。 | 新增 `verify_members` 限定 Docker/OCI 成员，按索引链核对 descriptor、config 与 layer 的摘要和对应关系；[test_release_files.py](../../backend/tests/test_release_files.py) 的 `test_extra_members_never_receive_replacement_checksum` 通过。 |
| F05 | P2 | 已关闭（第 2 轮） | D07、D10。[release_image.py](../../backend/scripts/release_image.py) 的镜像 Labels 和 `release.env` 各自复制同一组来源字段，任一侧单独改动会出现身份不一致。 | 字段映射重复，升级时容易只改一处。 | 两处共用同一份 `metadata` 映射；导出与部署测试通过。 |
| F06 | P2 | 已关闭（第 2 轮） | [docker_cli.py](../../backend/tests/support/docker_cli.py) 的测试替身按标签插入顺序返回 `image inspect --format` 的字段，请求顺序变化时结果错位；没有错误 role 的负例。 | 测试可能假通过，无法发现标签引用顺序导致的身份核验失效。 | 按 `--format` 中的 `index .Config.Labels "..."` 取字段；[test_deploy.py](../../backend/tests/test_deploy.py) 增加 `WRONG_ROLE` 等身份不匹配置为失败的用例。 |
| F07 | P2 | 已关闭（第 2 轮） | 导入错版或角色错误、写盘、压缩和目录生成中断缺少自动化覆盖。 | “失败不切换、不覆盖已有成果”的语义回归时无法及时发现。 | 增加 `LOADED`/`WRONG_ROLE` 负例和 write/rename/compress 故障注入；[test_release_files.py](../../backend/tests/test_release_files.py) 的 `test_interrupted_publication` 与 `test_failed_write_preserves_existing_output` 通过。 |

## 必要验收缺口

本轮按 sdd-review 第 4 节取“代码评审通过，验收待完成”。以下设计实机验收项还没有当前交付物（`7dd903f`）的原生环境证据，不能记作通过：

- **R01 双架构镜像**：真实 amd64/arm64 Buildx 构建、运行及身份、非特权、资源、就绪检查未执行。
- **R02 Linux 源码**：原生 Linux 的源码目录和解包目录 `install production`、预检、前后台、重复启动、状态、日志、停止、陈旧 PID、重启失败保护、关闭超时和 systemd 托管未执行；F02 的 Linux 解析分支也在这里复验。
- **R03 真实交付**：测试仓库推送、在线拉取、断网导入、`check`/`activate` 和运行镜像核对未执行。
- **R04 升级回滚**：两版本部署、错误预检保留旧实例、配置重建、异常退出恢复和人工回滚未执行。
- **R05 跨平台与迁移**：本轮复跑 macOS `tests/lifecycle_smoke.py` 通过；Linux、Windows 原生执行及从头按文档走通迁移未验证。
- **R06 MCP 回归**：开发副本和离线协议回归通过；真实源码包和镜像交付物的官方客户端 initialize、list、call、鉴权与错误验证未执行。真实 Nacos 注册未执行。

## 评审历史

### 第 1 轮 · 首次评审

- 比较基准与交付版本　2026-12-23。目标分支 `main`、共同祖先均为 `0589671`，首轮审查对象 `4c1caf6`（`git diff 0589671...4c1caf6`），评审前工作区干净。
- 对照讨论　用户给出的 ChatGPT 共享讨论《检查 PR 30 的 Docker 构建》Q1–Q53 已确认决定，与 [spec.md](spec.md) 的 D01–D14 及 [design.md](design.md) 一致，没有新增或冲突要求。
- 检查范围　身份与来源、文件选择、源码包、镜像交付、部署与回滚、Linux 源码运行、验证入口与迁移文档；沿正式构建、预检、部署、回滚的真实入口检查，并使用临时 Git 仓和 Docker CLI 替身。首轮发现 F01–F07，其中 F01–F04 阻塞，F05–F07 为质量与测试补强。
- 结论与依据　首轮评审未通过。实施方在 `7dd903f` 修复 F01–F07，并附带原[实现审查与本地证据](#首轮审查与本地证据原文)；修复前的判断以该原文为准。

### 第 2 轮 · 增量复审

- 比较基准与交付版本　2026-12-23。保留 `main@0589671` 基准，上轮交付 `4c1caf6` → 本轮 `7dd903f`。检查 `git diff 4c1caf6..7dd903f`（14 个文件，+324/−68，含本记录）、工作区及未跟踪文件；评审前工作区干净，`git diff --check` 无输出。
- 检查范围与证据　只查 F01–F07 的修复、修复差异和受影响回归。F01 在构建与部署两端拒绝带点名称，F02 改为按 NUL 读取并限制字段，F03 预检校验主机/端口/Origin，F04 校验归档成员与 OCI 摘要链，F05 共用字段映射，F06/F07 补齐身份和故障负例；逐项按上表复验，均有当前版本代码和测试支持。
- 回归验证　macOS arm64、Python 3.13.6、uv 0.12.13：
  - `bash dev.sh verify --all`：Ruff 通过，**505 passed**，仅 1 条既有 Nacos SDK Pydantic 弃用警告。
  - `bash dev.sh test tests/lifecycle_smoke.py -q`：**1 passed**。首次因本评审沙箱禁止读取其他进程的 `ps` 信息而失败，放开该权限后同一代码通过，不算代码回归；本轮只覆盖 macOS local 布局。
  - `.venv/bin/python scripts/verify_derivation.py`：双模块、单模块各 **468 passed**，探针通过；macOS 不执行 Linux 解包段。
  - `.venv/bin/python ../examples/equipment/verify.py`：**543 passed**，契约快照一致，协议探针通过；未指定外部客户端。
  - 未运行 Docker、Linux 原生、Windows 原生、真实镜像仓库或真实 Nacos。
- 结论与依据　F01–F07 已关闭，未发现本轮修复引入新的阻塞项。代码评审至此通过；设计 R01–R06 的实机验收仍缺证据，故结论为**代码评审通过，验收待完成**，待补证据见[必要验收缺口](#必要验收缺口)。

---

## 首轮审查与本地证据原文

以下是 2026-12-23 首轮审查时的记录，保留原表格、命令与结果。

### Standards

| 发现 | 处理 |
| --- | --- |
| 仓库路径段允许点号，Compose 项目名不可含点号，可能生成无法部署的编排。 | 构建与部署均拒绝带点的项目名，增加 stock.v2 负例。 |
| Linux 进程环境把 NUL 替换成换行，多行变量可能混入监听记录。 | 按 NUL 读取，只保留归属、环境和监听字段，拒绝字段内换行。Linux 实机复验待做。 |
| 镜像标签和发布清单重复映射来源字段。 | 两者共用同一份字段映射。 |
| Docker 命令替身按标签插入顺序返回，无法捕获标签引用错误。 | 按请求的格式读取字段，增加错误角色拒绝测试。 |

### Spec

| 发现 | 处理 |
| --- | --- |
| 非法数字地址、畸形 Origin 端口通过预检，可能在重启停止旧进程后才失败。 | 解析 IP、主机、端口与 Origin。新增三个负例，保留 SDK 通配端口。 |
| 项目名与 Compose 不兼容。 | 同上，同时检查两端入口。 |
| 旧镜像归档缺少校验文件时，可能为夹带无关成员的包补写校验。 | 验证配置摘要、层内容及 Docker 和 OCI 成员集合，额外成员拒绝补写。 |
| 导入错版、角色错误与写盘、压缩、目录生成中断覆盖不足。 | 增加 CLI 替身和文件系统故障测试，检查失败不切换、不覆盖已有结果。 |

未发现明显范围扩张。规范审查 4 项，影响最大的是不可部署的项目名。规格审查 4 项，影响最大的是重启前漏检非法监听配置。两组各计一次项目名问题。

### 本地证据

环境为 macOS arm64、Python 3.13.6、uv 0.12.13。命令从 backend 执行。

| 命令 | 结果 |
| --- | --- |
| `bash dev.sh verify --all` | 锁检查、Ruff、505 项测试通过，含模拟 Nacos。第三方 Nacos SDK 有 1 条 Pydantic 弃用警告。 |
| `bash dev.sh test tests/lifecycle_smoke.py -q` | macOS 临时副本通过，覆盖实际监听、重复启动、状态、PID 归属、清理保护、错误配置保留旧实例、重启和停止。 |
| `.venv/bin/python scripts/verify_derivation.py` | 初版双模块、单模块分别 458 项通过，官方客户端探针通过。 |
| `.venv/bin/python ../examples/equipment/verify.py` | 初版 533 项、契约快照和协议探针通过。未指定可选外部客户端。 |
| ty 检查改动的 Python 运行与交付模块，Bash 逐文件语法检查，`git diff --check` | 通过。 |

正式入口在 macOS 拒绝构建。离线测试为该入口模拟 Linux，使用真实临时 Git 仓、标签、uv 锁检查、归档和校验。Docker、镜像仓库和部署命令均用本地替身。已核对 Docker Hub 的 Python 3.13-slim 标签元数据包含 linux/amd64、linux/arm64，Dockerfile 已固定索引摘要。未推送 Git 分支或镜像。

### 首轮尚未签收

本机缺少 Linux、Docker、systemd 和原生 Windows 环境。R01 双架构实际构建运行、R02 Linux 源码和解包安装及托管、R03 真实仓库和断网导入、R04 两版本升级恢复与回滚均待实机验证。R05 仅有 macOS 证据。R06 已覆盖开发副本和离线协议回归，仍需对真实交付物复验。真实 Nacos 注册未执行。实机命令及前提见[交付指南](../../docs/releases/README.md)。
