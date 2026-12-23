# MCP-07 构建、交付与双轨部署设计

规格：[spec.md](spec.md) · 基线 `0589671` · 设计评审待进行 · 评审人待填 · 工时待填

范围按规格的 Implementation Decisions（D01–D14）和 Out of Scope 执行。下文相对路径默认从 `backend/` 起算，示例命令均为实施后的目标用法。S01–S32 对应规格第 1–32 条用户故事，A01–A08 是验收组。

## 模块与接口

### 现状与决策校对

| 基线事实 | 设计处理 |
|---|---|
| [开发约定](../../backend/AGENTS.md)和两端命令仍提供工作区 build。[归档脚本](../../backend/scripts/build_artifact.py)按环境命名，含 Docker、Windows 与开发脚本。 | Q27 修订后入口统一更名为 `service.sh`、`service.ps1`，Q34 移除旧 build。新源码包只交付 Linux 运行内容。改代码时同步修订旧约定。 |
| [身份校验](../../backend/src/app/core/identity.py)严格匹配字段，当前直接比较模板对象。[派生指南](../../docs/onboarding.md)把完整来源提交记在 README。 | 兼容旧清单，新增结构按名称、版本比较模板快照，另校验来源。严禁用当前业务提交代替历史模板提交。 |
| [Linux 管理脚本](../../backend/scripts/linux/service.sh)取进程名依赖 `scripts/template.py project-name`，启动和状态只接受 local/test。脚本还依赖 `/proc`、setsid、GNU stat 和 mapfile。 | 源码包必须带上身份查询及完整运行依赖。增加 production 的启动和状态分支。macOS 单独适配进程归属、锁及日志读取，不能只删除系统判断。 |
| [Linux](../../backend/scripts/linux/project.sh)与 [Windows](../../backend/scripts/windows/project.ps1) 的 clean 都清除 dist。仅推送时这里会存放正式编排。 | 建议两端 clean 都保留 dist，只清开发缓存，更新清理保护用例。正式目录由交付人员明确管理。 |
| [现有镜像](../../backend/Dockerfile)构建时挂载上下文运行身份检查。[本地白名单](../../backend/.dockerignore)只允许 Python 业务文件。 | 继续使用 runtime 目标及校验脚本。构建前裁剪上下文，允许明确资源目录。用产物对比发现本地过滤与正式规则漂移。 |
| [原 Compose](../../backend/compose.yaml)允许本地默认镜像。生产需要固定版本。 | 本地构建和运行合并到服务根的 compose.yaml。正式编排从同标签另取，强制镜像引用。 |

遵循[领域词表](../../CONTEXT.md)和 ADR [0001](../../docs/adr/0001-nacos-python-sdk-over-wrapper.md)、[0002](../../docs/adr/0002-current-project-as-mcp-base.md)、[0003](../../docs/adr/0003-degrade-when-registration-fails.md)、[0004](../../docs/adr/0004-template-ships-no-business-modules.md)。沿用单进程、官方 SDK、既有注册降级和只带 Demo 的模板。预检只检查本地条件，注册和就绪仍由应用管理。未发现需要推翻 ADR 的分歧。Agent 的私有环境文件布局、工作区卷和自定义依赖源不移植。

### 目标目录与依赖方向

```text
backend/
  service.sh, service.ps1                  统一入口
  Dockerfile, .dockerignore                本地与正式共用
  compose.yaml                             本地运行与构建
  scripts/
    template.py                            初始化、身份检查、进程名
    release.py                             正式构建入口
    release_files.py                       白名单和归档输入
    linux/{project,service}.sh             Linux 安装和进程管理
    windows/                               Windows 开发
    macos/                                 macOS 开发适配，按需新增
  deploy/
    compose/{compose.yaml,deploy.sh}        生产编排模板及部署命令
    source/mcp.service.in                  可选 systemd 模板
  src/app/
    main.py                                唯一应用入口
    core/{environment,identity}.py          离线校验，限标准库
    core/preflight.py                      生产预检，无监听
  tests/                                   默认离线与显式专项
  dist/                                    默认编排输出，受忽略
```

- `release.py → release_files.py → core.identity / core.environment`。构建进程只依赖标准库、Git 与相应外部命令。源码模式不探测 Docker，镜像模式可在构建阶段完成锁校验。构建模块不得导入业务运行入口。
- `service.sh → 平台脚本 → 应用预检或 app.main`。`deploy.sh → Docker Compose → 镜像内相同预检或 app.main`。应用层不反向依赖打包脚本。生产部署目录不依赖 Git、宿主 Python、uv 或源码。
- `core.preflight → core.config / core.application`。依赖的模块注册和配置校验与真实启动共用，业务模块不感知构建架构、Compose 或交付格式。
- 不新增第二套应用入口、子进程管理框架或模块级锁文件。保留 `app.extensions`、`BusinessApp`、资源生命周期及工具契约。

### 模块接口和测试接缝

按深模块设计。调用方只需知道命令、输入条件、产物和失败语义。下表的 Python 名称是建议的内部接口，正式对外约定为命令与文件格式。

| 模块（Module） | 接口（Interface） | 内部职责（Implementation） |
|---|---|---|
| 身份 | `project_identity(root, files)` 继续返回项目名和软件版本。新增 `release_identity(root, tag) → ReleaseIdentity` | 隔离旧格式兼容与正式构建严格校验。业务名称使用项目身份，不能用可覆盖的 Nacos 服务名。 |
| 文件选择 | `collect_release_files(tree, purpose) → 文件名到字节的映射`，purpose 为 source、image 或 compose | 从固定树读取，用一个运行文件集合派生不同附加文件。验证路径、类型、内容及必需项后返回已验字节。 |
| 正式构建 | `release.py TAG --artifact source\|image …` | 固定提交，组织输入，检查冲突，调用归档或镜像操作，生成交付目录，汇报结果。 |
| 预检 | `APP_ENV=production .venv/bin/python -m app.core.preflight`，源码设置 `PYTHONPATH=src` | 读取实际设置和应用装配，输出脱敏结论，成功 0，配置错误非零，不启动 lifespan。 |
| 部署 | `bash deploy.sh prepare (--pull \| --load FILE)`、`check`、`activate` | 解析清单、核对镜像、运行一次性检查、控制切换。失败报告阶段、可处理原因和后续动作。 |
| 开发与源码运行 | `bash service.sh ACTION …`、`.\service.ps1 ACTION …` | 平台命令解析、互斥、进程归属、依赖安装和服务生命周期。 |

主要测试接缝（Seam）是用户执行的命令与可观察结果。Git 使用临时真实仓库。Docker 命令接缝有真实 CLI 和测试替身两种适配器（Adapter），后者从临时 PATH 注入并记录输入、模拟镜像存储和仓库返回。复用现有官方客户端与假 Nacos 客户端。无需为每条 shell 命令创建一层 Python 转发接口。

### 命令契约

从完整业务源码的服务根执行。以下示例以 Linux、Python 3.13、Git、uv 和可用的 Docker Buildx 为基准，各模式只要求自身依赖。

```bash
python scripts/release.py v1.0.0 --artifact source --output ../../delivery
python scripts/release.py mcp/v1.0.0 --artifact image --registry registry.example.com/team --platform linux/amd64 --output ../../delivery
python scripts/release.py v1.0.0 --artifact image --registry registry.example.com/team --platform linux/arm64 --push
python scripts/release.py v1.0.0 --artifact image --registry registry.example.com/team --platform linux/amd64 --push --output ../../delivery
```

| 模式 | 参数和结果 |
|---|---|
| source | 必须给出输出目录。拒绝 registry、platform 和 push。生成源码包与外部校验文件。 |
| image | 建议省略 artifact 时默认 image，与 Agent 一致。要求无凭据仓库前缀、显式 linux/amd64 或 linux/arm64，以及 push 或 output 至少一项。一次一个架构。 |
| 仅 output | 生成镜像包、外部校验文件和编排目录，不查询或推送目标仓库。允许访问构建所需的基础镜像及依赖源。 |
| 仅 push | 推送或确认远端一致，编排目录输出到服务根 dist，不导出离线包。 |
| 两者同时指定 | 共享一次确定的镜像身份，导出和推送均成功才报告完成，编排目录放在 output。 |

输出路径相对调用目录，建议仓外。不要让上次输出污染下次工作区校验。参数错误退出 2，构建、身份或部署失败非零。成功输出应用、版本、提交、架构（如有）、镜像引用及生成路径。错误输出区分已完成、未完成和可重试步骤，不打印凭据、运行环境全文或含密命令。

## 数据结构

### 业务清单与迁移

`template.json` 继续只有 `name` 和 `version`。派生工程 `application.json` 的目标结构如下，尖括号表示需要替换的真实值。

```json
{
  "name": "equipment-mcp",
  "version": "1.0.0",
  "template": {
    "name": "mcp-service-template",
    "version": "0.2.0",
    "repository": "https://github.com/VictorW-peng/mcp-service-template",
    "commit": "<完整模板提交>"
  }
}
```

1. 保留 `scripts/template.py init NAME VERSION`、`check` 和 `project-name`。建议增加成对参数 `--template-repository`、`--template-commit`。只有能确认复制来源时才自动读取。普通复制目录应在复制前从真实模板检出记录来源，初始化时传入。不要采信目的业务仓或父级平台仓的 HEAD。
2. 新初始化时不能确定来源则提示补传，写入前校验三份标准配置、项目身份及进程记录。保持离线、原子写入和失败恢复。只读检查取消对旧 local 归档名的承诺。
3. 旧版嵌套对象仅含 name/version 时允许开发，检查提示缺少来源。按原 README、当时的模板提交或交付记录补齐，提交并重新打业务标签。不能确认时阻止正式构建。不得重新 init 覆盖已有业务配置。拒绝重复键、半填来源、意外字段和不符的模板名称或版本。
4. 来源仓库为无凭据的仓库标识，提交为完整 40 或 64 位十六进制对象名。仅凭字段格式不能证明模板历史，离线时保留来源证据供人工追溯。软件版本必须与标签去掉前缀后的三段数字完全一致。`APP_SERVICE_VERSION` 不参与此比较。
5. 现有校验允许部分不适合镜像仓库或 Compose 的名称。正式交付前统一检查应用名能原样用作仓库路径和项目名，拒绝非法值并给出迁移提示，禁止静默转小写造成冲突。开发读取沿用旧规则。

### 产物身份与文件布局

内部 `ReleaseIdentity` 包含应用名称、软件版本、完整业务提交、完整模板对象。`release.json` 序列化为 `{name, version, commit, template}`。镜像在此基础上附加目标平台、完整引用和实际镜像内容标识。

```text
delivery/
  equipment-mcp-1.0.0-source.tar.gz
  equipment-mcp-1.0.0-source.tar.gz.sha256
  equipment-mcp-1.0.0-amd64.tar.gz
  equipment-mcp-1.0.0-amd64.tar.gz.sha256
  equipment-mcp-1.0.0-amd64-compose/
    compose.yaml
    deploy.sh
    release.env
```

ARM64 同理替换文件名中的 amd64 并使用独立的 arm64 仓库路径。完整镜像引用为 `<registry>/<arch>/<name>:<version>`，如 `registry.example.com/team/amd64/equipment-mcp:1.0.0`。仓库参数不含协议、凭据、标签或摘要，允许合法端口。禁止 latest 回退。

| release.env 字段 | 对照来源 | 示例或约束 |
|---|---|---|
| RELEASE_NAME | `org.opencontainers.image.title` | equipment-mcp |
| RELEASE_VERSION | `org.opencontainers.image.version` | 1.0.0 |
| RELEASE_COMMIT | `org.opencontainers.image.revision` | 完整业务提交 |
| RELEASE_IMAGE | 构建结果引用 | 核对仓库、架构路径、名称和标签 |
| RELEASE_PLATFORM | Docker 原生 OS/Architecture | linux/amd64 或 linux/arm64 |
| BASELINE_NAME | `io.agentos.template.name` | 模板名 |
| BASELINE_VERSION | `io.agentos.template.version` | 模板版本 |
| BASELINE_COMMIT | `io.agentos.template.revision` | 完整模板提交 |
| BASELINE_SOURCE | `io.agentos.template.source` | 无凭据来源仓库 |
| RELEASE_IMAGE_ID | Docker 镜像配置摘要 | 建议记录 sha256 内容标识，供导入和切换前核对 |

另核验 `io.agentos.image.role=mcp`。配置摘要和仓库 manifest 摘要属于不同对象，只能与同类字段比较。增加 BASELINE_SOURCE 和 RELEASE_IMAGE_ID 是为落实完整来源与内容核验的设计细化。清单和校验文件依赖可信交付渠道，校验和不能单独证明来源。无数据库变更。

### 文件选择规则

| 集合 | 准入内容 |
|---|---|
| 共同输入 | `template.json`、`application.json`、`pyproject.toml`、`uv.lock`、`uv.toml`、三份标准配置、`src/` 中的运行 Python 文件和指定资源。正式模式必须含 `src/app/main.py`。 |
| 业务资源 | 建议只在 `src/app/modules/<模块>/resources/` 及其子目录放行 .json、.yaml、.yml、.sql、.txt、.md、.html、.jinja2。不得仅凭后缀放行整个 src。 |
| 源码包追加 | `.python-version`、`service.sh`、`scripts/linux/project.sh`、`scripts/linux/service.sh`、`scripts/template.py` 及其运行所需辅助文件、`deploy/source/mcp.service.in`。另生成 release.json 与 MANIFEST.sha256。 |
| 镜像上下文追加 | Dockerfile、.dockerignore、scripts/template.py 及其离线校验依赖。运行层只带 .venv、应用、运行必需清单、pyproject 和三份标准配置。 |
| 编排输入 | 只从同一标签读取 `deploy/compose/compose.yaml` 和 `deploy/compose/deploy.sh`，去掉目录前缀并追加生成的 release.env。 |

排除 .git、.scratch、.runtime、.venv、缓存、dist、测试、示例、文档、开发脚本、私有 dotenv、隐藏业务文件和相邻工程。三份根级标准配置是显式例外，使用 `standard_files` 校验变量集合、中文说明、单位和敏感字段空值。资源文件需审查，不得存放真实配置。镜像构建上下文禁止夹带后再依靠 COPY 排除。

## 关键流程

### 1. 固定输入并生成产物

1. 校验平台和参数。只接受 `vX.Y.Z` 或 `mcp/vX.Y.Z`，解析 `refs/tags/<tag>^{commit}`。比较 HEAD，检查整个业务仓的暂存、未暂存及未忽略的未跟踪项。未通过时不写输出、不访问发布仓库。已验证提交由交付流程选择，工作区检查本身不能证明测试已通过。
2. 用 Git 仓根和服务目录相对前缀取得固定提交下的服务树。仓根布局直接取根树，嵌入布局取对应子树。使用 `git archive` 提取候选路径，按上表重新筛选成员，拒绝越界、重复、链接、特殊文件、缺失或空的必需项。不得从工作区补齐缺少的文件。先检查归档进程成功再消费结果。
3. 在临时目录核对选定字节中的身份、三份标准配置和锁，保留脚本 LF 行尾。只使用同一批已验证的文件构造 tar 或镜像上下文。源码执行离线锁检查，镜像构建用 locked 导出。二者都不得刷新锁。
4. **源码**。以 `<name>-<version>/` 为包根。写入 release.json，对除 MANIFEST.sha256 自身以外的所有成员按相对路径排序计算清单。固定 gzip 文件名及时间戳、tar 所有者与时间戳、脚本 0755 和普通文件 0644。无 BUILD_ENV、Windows 入口、Docker 文件、测试或开发工具。校验解包后的必需文件闭包。
5. **镜像**。保持 base → dependencies → runtime，固定支持两个平台的 Python 3.13-slim 镜像索引摘要，沿用固定 uv 版本与 `uv.toml`。禁止通过环境偷偷替换依赖源。离线 locked 导出、排除开发组与项目自身、拒绝外部直链或本地路径，按哈希安装。先复制锁文件再复制业务代码，保留依赖层缓存。BuildKit 校验工程身份所需挂载只在构建时存在。
6. 用 Buildx 向指定平台构建单个 runtime 结果，输入为裁剪后的 tar，传入身份 Labels，加载到本地后核验 OS、CPU 架构、角色和内容标识。构建节点缺少对应平台能力时失败，禁止回退到宿主架构。运行层保留 UID 10001、`.venv/bin/python -m app.main`、单进程、0.0.0.0:18082、原 readiness 探针。源码或依赖不在容器启动时下载。
7. **交付**。离线包由 `docker save` 流式压缩，归档附同名 .sha256，内容为摘要与相对文件名。推送采用已登录 Docker 环境，推送前检查远端并在推送后复核实际单平台 manifest 及配置摘要。生成配套编排目录，清单与同一次确认的镜像一致。离线导出路径不执行远端引用检查。
8. **完成**。每个文件或目录先在目标文件系统临时位置生成并校验，再以不覆盖现有目标的方式提交。不能把多个文件的独立写入当成一次整体原子操作。所有请求结果齐备后才报告整体成功。

### 2. 重试与冲突

| 观察到的状态 | 动作 |
|---|---|
| 没有产物或镜像 | 执行对应构建。仓库认证失败、超时或无法判断存在性时中止，不能按不存在处理。 |
| 已有本地或远端标签 | 先查身份、平台和内容标识。仅远端存在且要求推送时可拉取验证后复用。两边已存在则比较同类摘要。任一值不符即停止。禁止覆盖不同内容，仓库应启用标签不可变策略防并发覆盖。 |
| 已有归档、清单或编排目录 | 拒绝链接、额外成员、失配校验及同名不同内容。源码按确定性内容比对。镜像包核对文件摘要和内部实际镜像身份，不假设两次 docker save 的字节相同。 |
| 生成、导出或推送中断 | 删除本次暂存内容，保留已验证结果。重试时复核，缺少的配套文件只能在确认原产物身份和内容后补齐。损坏的已有产物留给操作者处理。 |

### 3. 生产预检与实际就绪

复用 [load_settings、nacos_problems](../../backend/src/app/core/config.py) 和 [create_app](../../backend/src/app/core/application.py)。先查 `APP_ENV=production`、运行项目身份、标准配置及私有覆盖，再用实际业务模块进行装配验证。仅执行配置加载和装配，禁止启动 ASGI lifespan、监听 socket、共享资源启动、审计发送、工具调用、Nacos 注册和外部探测。新增模块注册逻辑须遵守这一约定。

验证生产 Bearer、启用指标时的独立指标令牌、按 access 工具声明需要的委托与审计密钥、Host/Origin、端口、超时及模块设置。显式启用 Nacos 时先检查本地必要字段及公布端点覆盖。错误只返回阶段、字段名和修复方向，避免输出原始异常、令牌或业务配置。勿直接执行 `template.py check` 作为热重启预检，它会拒绝已有进程记录。

预检通过后才进入正常启动。启动阶段由既有资源生命周期建立连接和注册。三环境默认保持 Nacos 关闭。启用后注册失败按 ADR-0003 或 `NACOS_REQUIRED` 决定未就绪或启动失败。只有 `/health/readiness` 返回 200 才算就绪。预检成功不保证外部依赖可用。

### 4. 容器准备、切换与人工回滚

生产机只需 Docker Engine、Compose v2.24+、Bash、校验工具及交付物。示例将正确架构的编排目录放到 `/opt/equipment-mcp/1.0.0/`，同级保留 `1.1.0/`、镜像包和校验文件。生产配置默认位于版本目录上一级的 `.env.production.local`，也可显式指定绝对可读的 `MCP_ENV_FILE`。配置只授予运行账户读取权限。需要改格式时分版本保存。

```bash
cd /opt/equipment-mcp/1.0.0
# 在线、离线二选一
bash deploy.sh prepare --pull
# bash deploy.sh prepare --load ../equipment-mcp-1.0.0-amd64.tar.gz
bash deploy.sh check
bash deploy.sh activate
```

1. **共用校验**。从脚本目录定位文件。逐行读取 release.env，按首个等号拆分，严格检查键集合、重复、空值和格式。清除继承的同名变量，禁止 source 或 eval。限定 Compose 输入为显式 `-p <应用名> --env-file /dev/null -f <绝对编排路径>`，避免读取工作目录默认配置和 override。
2. **prepare**。在线只拉取指定引用。离线先验证对应 SHA-256，再 docker load，核对实际导入引用和镜像。两种方式均检查完整 Labels、镜像 ID、引用及平台与目标 Docker 引擎一致（规范化 x86_64/amd64、aarch64/arm64）。禁止自动降级到其他架构。失败不操作现役容器。
3. **check**。重验本地镜像、配置路径与 Compose 配置。生产编排通过必需 env_file 注入运行变量，固定 `APP_ENV=production`、`SERVER_HOST=0.0.0.0` 和 `SERVER_PORT=18082`。拒绝私有文件中冲突的环境选择。使用 `config --quiet` 和 `run --rm --no-deps -T --pull never` 在目标镜像执行预检，不加端口映射、不回显配置。编排无 build。镜像或配置缺失直接失败。
4. **activate**。再次执行 check，切换前复核 ID。按固定项目名和 `mcp` 服务名运行 `up -d --no-build --pull never --force-recreate --wait --wait-timeout 120`。仅配置变化也重建容器。检查现役容器实际镜像与目标一致，等待就绪后返回成功。不得先 down。
5. **运行**。默认端口映射 `127.0.0.1:18082:18082`，允许通过 `BIND_ADDRESS`、`MCP_PORT` 设置宿主端，跨机时同步调整允许的 Host、Origin 及 Nacos 公布端点。设置 `pull_policy: never`、`restart: unless-stopped`，沿用 D12 探针和停止宽限；应用关闭与审计排空预算增加时同步调大 `MCP_STOP_GRACE_PERIOD`。不挂载源码或默认数据卷。仅 unhealthy 不触发退出重启策略。
6. **回滚**。预检失败直接退出，当前实例不变。替换开始后存在单实例中断窗口。失败时保留诊断，用旧目录及匹配配置、兼容的业务数据重复 prepare（必要时）、check、activate，核对原镜像与客户端调用。禁止自动回滚或让新旧实例同时写入。日常 ps、logs、stop 用同一项目名、编排和版本变量执行原生 Compose 命令。

### 5. 开发命令和 Linux 源码部署

| 环境 | 入口与支持动作 |
|---|---|
| 完整开发工程 | Bash 用 `bash service.sh`，Windows 用 `.\service.ps1`。保留 install、按需 --refresh-lock、run/start/restart local 或 test、stop、status、logs、test、verify、clean。空参数显示帮助。移除 build 分派和帮助。 |
| Linux 业务源码或正式源码包 | `bash service.sh install production`、`check production`、`run production` 或 `start production`、`restart production` 以及 status、logs、stop。正式包只保证运行命令，缺少测试时明确提示需完整开发工程。 |
| 可选系统托管 | `deploy/source/mcp.service.in` 指定非特权账号、绝对版本目录、外部配置、启动前 check 与前台 `bash service.sh run production`。由 systemd 管理日志、开机启动及故障恢复。 |

- Linux 现场校验源码归档及解压后的清单，在独立目录准备 Python 3.13、uv 与脚本工具。`install production` 在停服保护下创建独立 .venv，只安装锁定的运行依赖。禁止 production 与 --refresh-lock 组合。保留开发模式的全组安装。解压包不需要 Git、Docker 或测试依赖。
- 读取标准生产配置及可选私有覆盖，进程注入优先。生产 run/start/restart 自动预检。restart 在同一控制锁内先核验进程、配置和监听参数，再停止旧进程。预检失败不得发送停止信号。保留重复启动判断、关闭预算、PID 与进程组归属校验。status 必须识别 production、未就绪及无实例。systemd 托管时不得另起后台实例。
- Windows 保留已有进程记录与 PowerShell 测试。macOS 仅开发。建议由 Bash 分派至 Darwin 适配，使用 Python 标准库文件锁和独立会话，结合系统进程启动时间、所属用户、执行参数与服务根校验记录。替代 GNU 专用命令及 Bash 4 专用语法。不得用 PID 存活代替身份判断，无法确认时拒绝发信号。验证需在 macOS 本机进行。

### 6. 迁移与实施顺序

1. 在 `src/app/core/identity.py`、`scripts/template.py` 和 `tests/test_template.py` 先完成新旧清单、来源校验及临时 Git 仓用例。锁定正式模式与本地模式的区别。
2. 从 `scripts/build_artifact.py` 迁出白名单、稳定归档与校验能力，增加 `scripts/release_files.py`、`scripts/release.py`，先完成固定标签和源码归档基础，再接镜像构建、冲突处理与编排导出。同步 Dockerfile、.dockerignore 和本地 Compose。生产预检、部署文件、Linux 运行依赖闭包完备后才能宣称对应产物可部署。
3. 实现生产预检、`deploy/compose/` 和平台生命周期调整，再完成源码运行包、systemd 模板与两端清理保护。保留单一 app.main。自动化测试随模块落地。
4. 分开“复制开发夹具”和“选择正式运行文件”。`scripts/verify_derivation.py`、`examples/equipment/verify.py` 当前用旧白名单造副本后执行 build local。改用独立临时开发副本，Linux 用临时业务仓和真实标签验证正式产物及解包探针。Windows/macOS 保留派生、装配、协议验证，正式打包由 Linux 验收。不得将开发夹具重新塞进正式包。
5. 迁移 `tests/test_build_artifact.py`、`test_docker.py`、`test_example_boundary.py` 和 `docker_smoke.py` 的旧引用，覆盖 `scripts/windows/tests/control.tests.ps1`。移除两端 build 分派、`build_service` 和旧归档脚本。检查残留的 BUILD_ENV、旧包名及 `template.py check` 输出。保留所有历史规格记录。
6. 同步根及 backend 的 AGENTS、README、`docs/{README,guide,initialization,onboarding,docker}.md`、`backend/scripts/windows/README.md` 和 `examples/equipment/README.md`。新增 `docs/releases/README.md`、`docs/releases/migration.md`，写明实际输入输出、凭据、双架构、预检、旧版迁移、失败重试及回滚。父仓与 Agent 仓保持不变。

## 测试设计

### 需求到验证的映射

| 验收组 | 用户故事 | 决策 | 设计落点 | 验证 |
|---|---|---|---|---|
| A01 | S01–S04、S07–S08 | D02、D03 | 身份清单、固定输入 | T01–T06、T16 |
| A02 | S09–S12 | D03、D05、D06 | 文件选择、构建上下文、依赖层 | T07–T10、R01 |
| A03 | S13、S27 | D04、D08、D13 | 源码归档和 Linux 运行 | T07–T08、R02 |
| A04 | S14–S17 | D04、D05、D07、D10 | 镜像、命令矩阵、交付布局 | T12–T14、R01、R03 |
| A05 | S18–S20 | D08、D09 | 重试与冲突 | T11、T18–T20 |
| A06 | S21–S26 | D10–D12 | 三阶段部署和预检 | T15、T17–T18、R03–R04 |
| A07 | S05–S06、S27–S30 | D01、D13、D14 | 平台脚本、系统托管、使用方迁移 | T16、R02、R05 |
| A08 | S30–S32 | D06、D14 | 协议回归、文档演练 | R05–R06 |

### 可观察行为

以下均为待验收项。通过时记录命令、环境、提交、预期和实际结果。没有真实环境则保留未勾选和原因。模板仓日常验证用 `bash service.sh verify` 或 `.\service.ps1 verify`，不要求 Docker 或真实 Nacos。预检、身份、Git 仓及 CLI 负例优先自动化。正式构建正例在 Linux 执行。

**身份与输入** — 扩展 `tests/test_template.py`，新增 `tests/test_release.py`，使用临时独立仓及内嵌目录。

- [ ] T01 模板本地调试可用，正式构建拒绝，无输出。
- [ ] T02 缺失标签、错误前缀、非三段版本均拒绝。轻量与附注标签正确解析。
- [ ] T03 HEAD 偏离目标提交时拒绝，即使文件内容相同。
- [ ] T04 暂存、未暂存、未跟踪改动及服务目录外业务仓改动均拒绝。被忽略的本机配置不得打包。
- [ ] T05 软件版本与标签不符时拒绝，定义版本独立时不误拒。
- [ ] T06 来源缺失、半填、重复键、模板名或版本不符时拒绝正式构建，错误不泄露值。

**产物与失败** — 迁移旧归档测试到 `tests/test_release_files.py` 及 `tests/test_release.py`。检查生成文件和交给 Docker 的 tar，而非仅检查命令拼接。

- [ ] T07 Linux 无 Docker 构建成功，解包核对路径、权限、LF、清单、自身排除和实际启动需要的辅助脚本。
- [ ] T08 两个新目录独立生成源码包，字节和摘要一致。篡改成员可检出。
- [ ] T09 放置已跟踪和未跟踪的私有标记、链接、测试、相邻项目与缓存。检查源码包、构建输入和最终运行文件，不泄漏。
- [ ] T10 每种允许资源的内容在两条路径一致，非指定目录或未知类型不放行。锁失配失败且不修改锁。
- [ ] T11 本地标签、远端、归档或编排同名异提交、同标签异内容、远端状态未知均拒绝，不覆盖。
- [ ] T12 缺 platform、架构非法、目标与镜像不符、缺 registry、交付参数冲突均非零退出。
- [ ] T13 仅导出模式不查询、不拉取、不推送目标仓库，离线归档、校验文件和编排齐备。
- [ ] T14 仅推送验证默认 dist 和远端内容。推送并导出验证两端身份相同、架构路径独立、无明文凭据。

**运行与恢复** — 新增 `tests/test_preflight.py`、`tests/test_deploy.py`，使用现有配置及 Nacos 假客户端、模拟 Docker 和独立进程夹具。

- [ ] T15 缺 Bearer、指标令牌冲突、access 审计密钥不合法、Host 或 Nacos 配置错误均拒绝。合法预检不发起网络、注册或监听，失败保留旧进程。
- [ ] T16 旧身份可开发，补齐来源后能正式构建。三平台拒绝旧 build，clean 保留正式产物、虚拟环境、配置和记录。运行中拒绝危险清理。
- [ ] T17 拒绝部署参数冲突、清单未知或重复字段、非法引用、配置不可读。继承变量不能替换镜像。预检和切换不能隐式 build/pull。
- [ ] T18 校验和错误在导入前失败，导入错版、错误平台、镜像角色或 ID 不符均禁止切换。
- [ ] T19 注入写盘、压缩和目录生成失败，不暴露未校验正式文件，不删除有效成果。
- [ ] T20 模拟推送或复核中断，按同一标签重试后复用一致产物并补齐缺项，最终报告与实际结果一致。

### 内部约束与实机复验

内部检查独立于外部成功条件。检查构建模块不导入应用入口，应用无打包依赖，业务层无部署代码。将本地 Docker 过滤结果与正式 tar 中的运行文件集比对。检查 Dockerfile 不含真实凭据、运行时安装或源码挂载，生产编排无 build、无默认镜像回退。检查开发文档和脚本对旧 build 的引用只剩迁移说明和负例。不要用静态检查替代以下专项。

- [ ] R01 **双架构镜像**。扩展 `tests/docker_smoke.py`，保留模板临时副本本地构建，再用临时派生标签分别构建、运行 amd64 和 arm64。检查索引摘要、镜像 Labels、平台、非 root、资源、依赖、私密标记隔离与就绪。每种架构单独记录。
- [ ] R02 **Linux 源码**。分别在业务源码和无 Git、无 Docker 的解压现场验证生产安装、预检、前后台、重复启动、状态、日志、停止、陈旧 PID、重启失败保护、关闭超时和 systemd 托管。
- [ ] R03 **真实交付**。在可用的测试仓库推送后在线拉取，在断开仓库连接的干净部署目录从校验过的包导入。两条路径均执行 check 和 activate，核对实际运行的镜像，确认无现场构建和切换时拉取。
- [ ] R04 **升级回滚**。部署两个独立版本并记录容器 ID。错误预检保留旧实例，单独改配置能重建，异常退出恢复，未就绪不误报成功。用旧目录和旧配置恢复并完成工具调用。
- [ ] R05 **跨平台和迁移**。Linux、Windows、macOS 分别验证开发命令、锁、日志与归属保护。复验派生、设备示例和文档从初始化到交付的命令。Windows 单独跑现有 PowerShell 控制测试，macOS 验证系统工具兼容性。
- [ ] R06 **MCP 回归**。复用 `tests/support/protocol.py`、原有配置、访问控制、审计、指标、契约快照及假注册用例。官方客户端对两类产物执行 initialize、tools/list、tools/call、错误及鉴权验证。默认关闭 Nacos，显式专项验证禁用、降级与 required 失败路径。真实注册联调需另有获准环境。

## 待确认问题

当前无影响实施方向的未决项。以下内容须在相应验收前落实，不预填虚构结果。

| 项目 | 当前状态 | 影响 |
|---|---|---|
| Python 3.13-slim 双架构索引摘要及各平台实际验证记录 | 待填 | 阻止 R01 签收，不能以示例摘要替代 |
| 可用的双架构节点、测试镜像仓库、隔离部署机、systemd 和三平台验证环境 | 待填 | 未具备时分别保留对应实机项未通过，不影响离线设计和测试 |
| 设计评审人、评审结论与工时 | 待填 | 评审通过后再按规格拆分实施议题 |

## 修订记录

| 日期 | 改动 | 原因 |
|---|---|---|
| 2026-12-23 | 初稿，覆盖 Q1–Q53，补充现状依赖、迁移顺序及验收映射 | 统一源码和镜像交付，保留 MCP 运行约定 |
| 2026-12-23 | 修订 Q27，将原 dev 入口统一改为 service，本地 Compose 合为单文件 | 对齐 Agent 命令，生产编排已独立。见[迁移说明](../../docs/releases/migration.md) |
