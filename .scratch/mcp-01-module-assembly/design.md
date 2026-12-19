# MCP-01 工程结构与业务模块扩展设计

2026-12-19 · 直连首版 · [需求规格](spec.md) · [MVP 完成条件](../../../docs/planning/mcp-mvp.html#mcp-01)

**交付目标**　开发人员在派生副本里替换 demo 后，只改业务目录、装配清单、相应配置和专属测试，就能让两个模块在同一个 `/mcp` 上被发现和调用。移除其中一个，另一个仍能独立运行。全流程无需注册中心、真实业务系统或 Agent 在线。

本文描述目标行为。文中的新增文件、命令和接口由后续开发实现，验收矩阵用于后续逐项验证。

## 1. 范围和验收路径

保留 `src/app/main.py`、`core/application.py`、`modules/`、`observability/` 和根级依赖、启停入口。借鉴 Agent 模板的业务声明、公开扩展接口、初始化和测试辅助目录。仅在新增能力的边界上拆文件，不搬迁现有工程目录。

```text
官方 MCP 客户端 ── Streamable HTTP ──> http://127.0.0.1:18082/mcp
                                          │
                                 原有鉴权与传输保护
                                          │
                                    单个 FastMCP
                                      ├─ 模块 A 的工具 → Service A ─┐
                                      └─ 模块 B 的工具 → Service B ─┴─ 共享客户端
```

- 本地开发使用 `APP_ENV=local`、`NACOS_ENABLED=false`、`NACOS_REQUIRED=false`。自动验收隔离外部环境和本机覆盖文件，显式关闭注册，使用回环临时端口。生产和测试模板现有注册默认值保持原样。模拟这两个环境时另外注入临时入口令牌。
- 沿用锁定 SDK 和现有离线测试。直连路径不得创建 Nacos 客户端或发起注册请求。全量测试仍需已安装的 SDK。无需配置服务器地址或密码，不执行真实注册、发现、契约比对联调。
- 只保留 demo 作为内置示例。两个验收模块和模拟客户端只属于测试。没有新业务工具、额外端口、依赖、运行时扫描、热加载或模板自动升级。

## 2. 文件分工与依赖方向

下表中的 Python 应用路径相对 `src/app/`。项目级路径以 `./` 开头。

| 文件 | 变更 | 职责 |
|---|---|---|
| `main.py` | 保留入口 | 取得业务声明，显式传给应用工厂，保持 `app.main:app` |
| `extensions.py` | 新增 | 只导出业务可用的声明类型、注册接口、资源引用与安全异常 |
| `core/application.py` | 修改 | 构建一次应用，移除 demo 导入、示例说明和硬编码清单，装配传输、健康检查和生命周期 |
| `core/modules.py` | 新增 | 定义 BusinessApp、ModuleDefinition、ModuleContext，校验名称、组织装配 |
| `core/tools.py` | 新增 | ToolRegistry 按公开名称查重并委托 FastMCP |
| `core/config.py` | 修改 | 保持框架 Settings 入口，加载独立模块模型，核对环境变量全集 |
| `core/resources.py` | 修改 | 沿用 AppResources，管理共享及私有资源、失败策略与可用性检查 |
| `modules/application.py`、`modules/__init__.py` | 新增清单及导出 | 显式组合模块，按需声明共享资源，导出 application |
| `modules/demo/{module,config}.py`、`modules/demo/mcp.py` | 新增声明与配置，调整适配 | 构造 DemoService，保留原有模型、限额、工具和异常语义 |
| `./scripts/template.py`、`./template.json` | 新增 | 派生初始化、身份检查、模板来源 |
| `./scripts/build_artifact.py`、`./scripts/common.sh`、`./windows/common.ps1` | 修改 | 制品和运行记录可追溯，保留双平台进程身份核验 |
| `./tests/support/`、`./tests/test_*.py` | 增补 | 独立模块、协议夹具、生命周期、派生、构建测试。原有测试按职责调整，不整体移动 |
| `./AGENTS.md`、`./docs/{initialization,onboarding,structure,guide}.md` | 实施时同步 | 配置命名、派生流程、公开接口、删除示例和直连验收 |

**导入边界**　业务模块从 `app.extensions` 和自身领域代码导入。框架不导入具体业务模块，Service 不依赖 FastMCP。只有组合入口需要同时知道业务清单和应用工厂。通过导入测试防止通用测试或框架重新依赖 demo。

## 3. 业务人员如何新增模块

以下是目标 API 的最小示例。第一步在模块内声明配置和工具，第二步将模块加入业务清单。无外部依赖的模块可以省略资源声明。

```python
# modules/demo/config.py
from pydantic import Field
from app.extensions import ModuleSettings

class DemoSettings(ModuleSettings):
    max_items: int = Field(default=50, ge=1, le=1000)
```

```python
# modules/demo/module.py
from app.extensions import ModuleDefinition
from .config import DemoSettings
from .mcp import register_tools

module = ModuleDefinition(
    name="demo",
    settings_type=DemoSettings,
    register_tools=register_tools,
)
```

```python
# modules/application.py
from app.extensions import BusinessApp
from .demo.module import module as demo

application = BusinessApp(modules=(demo,))
```

```python
# modules/demo/mcp.py 中的注册形式，沿用原有 _call、模型和工具说明
def register_tools(tools: ToolRegistry, context: ModuleContext[DemoSettings]) -> None:
    service = DemoService(context.settings.max_items)

    @tools.tool(name="echo", structured_output=True)
    def echo(text: str, uppercase: bool = False) -> dict[str, Any]:
        """Return the given text unchanged, or upper-cased when asked."""
        return _call("echo", lambda: service.echo(EchoInput(text=text, uppercase=uppercase)))

    # sum_numbers 用相同方式注册，继续使用 SumInput 和 service.summarize
```

| 公共对象 | 约定 |
|---|---|
| `BusinessApp` | 不可变声明，包含有序的 modules 和可选的共享资源登记回调 |
| `ModuleDefinition` | 不可变声明，包含 name、register_tools、可选 settings_type、register_resources 和所需共享资源名 |
| `ModuleContext[T]` | 只提供 module_name、类型化 settings 和受限 resources。无完整全局配置、用户身份或请求状态 |
| `ToolRegistry` | 每个模块各有一个绑定模块名的视图，同一应用共用名称表和 FastMCP 实例 |
| `resources.provider(name)` | 返回零参数取用函数。登记时校验可见性，调用时检查可用性。Service 接收该函数或领域接口 |

应用工厂增加关键字参数 `business`，保留 `settings`、`resources` 和现有客户端工厂注入点。生产入口显式传 `application`，框架测试传自建 `BusinessApp`。若保留旧的无参 `create_app()` 调用，按需加载业务包公开导出，禁止在工厂模块顶层加载 demo。显式空清单不得回落到默认示例。

**与工作区测试草稿对齐**　草稿中的 `Module(name, callback)`、`modules=` 和三参数回调表达了可注入清单与查重的测试意图。实施时将这些用例迁至上面的两级声明和两参数回调，保留原断言，不维护两套业务 API。启动失败可用 `CapabilityStartupError` 作为 `CapabilityUnavailableError` 的子类精确表达。

## 4. 装配顺序和工具契约

1. 读取显式声明。校验模块名、配置键、资源名和共享资源引用。重复模块先于其注册回调报错。
2. 按选定环境加载框架和模块配置。登记共享资源、再登记各模块私有资源。此时只收集工厂和回调，禁止建立外部连接。
3. 创建单个 FastMCP 和各模块的上下文，按清单顺序运行 `register_tools`。对 `@tools.tool()` 使用函数名，对显式命名采用最终公开名。先查重再交给 SDK，覆盖同模块、跨模块和默认名与显式名相撞三种情况。
4. 重名时抛出继承 ValueError 的 DuplicateModuleError、DuplicateToolError 或 DuplicateResourceError，指出冲突名和归属，丢弃本次应用实例。SDK 可能忽略重名，单靠注册后的列表无法诊断。保留原始函数签名、文档、异步行为、annotations 和结构化输出选项。
5. 以实际注册工具数判断空服务。local 允许零工具、就绪正常时返回 200、工具列表为空。test 和 production 在打开外部资源前拒绝零工具。模块由源码决定，不增加按环境隐藏工具的开关。
6. 在 lifespan 内依序启动资源，必要资源成功后进入 MCP 会话管理并标记就绪。关闭或启动中断时先撤销就绪，再逆序释放资源。健康端点按实际清单返回模块，工具列表只从 SDK 获取。

| 既有工具 | 输入及限制 | 成功输出 |
|---|---|---|
| `echo` | text 长度 1–2000，uppercase 默认 false | text |
| `sum_numbers` | 非空 numbers，条数由 DEMO_MAX_ITEMS 限定，默认 50 | total、count |

继续使用 `DEMO_INVALID_REQUEST`、`DEMO_LIMIT_EXCEEDED`、`DEMO_INTERNAL_ERROR`。用官方客户端对照改造前后的名称、输入、输出与调用结果。仅内部重构不提升服务契约版本。派生服务增删工具或修改契约必须更新 `APP_SERVICE_VERSION`。

## 5. 配置与资源注入

### 5.1 配置

框架 Settings 继续扁平映射。模块配置字段使用 `模块名大写_字段名大写`，例如 `demo.max_items → DEMO_MAX_ITEMS`。框架为各 ModuleSettings 统一传入前缀和同一对环境文件。移除核心 `demo_max_items` 后，原环境变量名、默认值及覆盖优先级保持不变。

- 进程环境变量优先，其次为 `.env.<env>.local`、`.env.<env>` 和模型默认值。APP_ENV 先选择环境，文件内容必须匹配。真实凭据只在进程和本机覆盖文件出现。
- 模块名采用小写字母开头的蛇形命名。保留框架前缀和 shared 命名空间。合并框架字段及所有模块的完整键名后检测冲突，包含 `a.b_c` 和 `a_b.c` 这类组合碰撞。
- 三份标准配置逐一校验键集合、重复项及每项紧邻的中文说明、单位和敏感性。删除模块时同步移除对应配置和注释。配置错误只提示字段和规则，避免输出原始值。

### 5.2 资源所有权与失败行为

公共客户端由 `BusinessApp` 的共享回调登记为 `shared.tem_http`，私有客户端由模块登记为 `equipment.http`。共享名称必须显式声明才能取用，私有名称只在所属模块可见。构造工具时注入 provider，在每次业务操作开始时调用它。两个模块共用同一个已启动实例。

| 情况 | 资源取用结果 | 服务行为 |
|---|---|---|
| 名称未知或跨模块越权 | 装配失败 | 拒绝启动，指出错误引用 |
| 禁用 | CapabilityDisabledError | 不创建客户端，状态 disabled |
| 未完成启动或已关闭 | CapabilityNotReadyError | 不返回旧对象，关闭后状态不能为 ready |
| 启用的必要资源启动失败 | CapabilityStartupError | 清理部分初始化内容，逆序释放已启动资源，阻止服务启动 |
| 启用的可选资源启动失败 | CapabilityStartupError | 工具仍列出，相关调用返回安全错误，其他工具可用，readiness 200 且 capabilities 标记 error |
| 启动成功 | 返回唯一实例 | 每次调用前检查状态，关闭一次 |

业务资源登记时明确是否必要。既有未指定策略的资源维持原有失败后 readiness 503 行为，避免改变框架既有诊断。新业务可选资源单独参与就绪计算，禁止直接把所有 error 视为可用。关闭异常不能阻断剩余清理。重复关闭无副作用。

工具适配层将已知资源异常转换成稳定的禁用、未就绪、不可用三类安全提示，协议返回工具错误。保留异常分类供 MCP-04 接入。响应、日志和健康检查不得包含凭据、请求参数、签名 URL、原始上游错误或堆栈。

## 6. 工程派生与身份

### 6.1 身份归属

| 来源 | 权威字段 | 用途 |
|---|---|---|
| `template.json` | name、version | 原始模板的发布身份，派生时记录快照 |
| `application.json` | name、version、template | 派生工程名、软件版本及来源，供制品和运行记录使用 |
| `pyproject.toml`、`uv.lock` | Python 项目元数据 | 管理依赖及未初始化模板的制品名。初始化不改锁文件 |
| 三份标准配置与部署覆盖 | APP_SERVICE_NAME、APP_SERVICE_VERSION | 运行服务名和工具契约版本。初始化与应用同名同版，后续独立演进 |

两个 JSON 文件都位于项目根。模板维护者提供 `template.json`，初始化命令生成 `application.json`。

```json
{"name": "mcp-service-template", "version": "0.2.0"}
```

```json
{
  "name": "equipment-mcp",
  "version": "1.0.0",
  "template": {"name": "mcp-service-template", "version": "0.2.0"}
}
```

示例版本只演示结构。复制前从源仓库记录完整提交，按派生指南保存到 README。离线副本不用访问 Git 远端。删除复制指令中的 `*.local` 排除规则，改为只排除真实本机覆盖 `.env.*.local`，保留标准 `.env.local`。

### 6.2 初始化和检查

在独立副本中运行下列目标命令。Windows 复用相同 Python 脚本和原 PowerShell 生命周期入口。

```bash
python scripts/template.py init equipment-mcp 1.0.0
python scripts/template.py check
```

- `init` 使用标准库，预检名称和版本能安全用于文件名、模板来源有效、三份配置齐全、应用未初始化、运行状态允许变更。拒绝重名、目录穿越、重复初始化和覆盖已有业务身份。不修改真实 dotenv。
- 预先生成全部内容，更新标准配置中服务名、契约版本和指标命名空间，例为 `equipment_mcp`。保留其他值、说明和 demo。暂存后逐文件替换，最后写应用清单。失败时还原本次变更并返回非零状态，不触发安装、启动或联网。
- `check` 只读验证清单、三环境标准字段、模板名残留、名称安全及预期制品与运行记录。未初始化的原始模板允许使用 Python 项目元数据。已存在但格式损坏的清单必须报错。显式独立的服务名称、契约版本不要求与软件发布身份相等。
- 两个平台沿用各自的运行目录和身份核验。Linux PID 和日志使用稳定工程名，Windows 保留 `.runtime/windows/` 的记录并携带工程身份。变更前先识别旧 PID 和现有托管记录，发现存活进程或身份不明即中止，不能因名称切换绕开校验。运行时环境覆盖不改变 PID 路径。
- 构建入口仍检查离线锁。构建器读取应用清单，未初始化时沿用项目名和版本。示例产物为 `equipment-mcp-1.0.0-local.tar.gz`。白名单纳入模板清单和存在时的应用清单，校验清单覆盖两者。业务源码随包发布，测试、临时目录、真实配置及本地依赖均排除。

## 7. 验收矩阵

日常使用 `bash ./verify.sh` 或 `windows/verify.ps1`。建议独立入口 `python scripts/verify_derivation.py` 执行完整派生验收，避免在通用测试中递归调用自身。验收使用临时副本和受控测试客户端，失败时返回非零并指明阶段。所有行都是实施后的验收要求。

| 编号 | 输入或操作 | 通过条件 |
|---|---|---|
| A1 派生 | 复制开发源码，执行 init、check，再执行一次 init | 保留三份模板和 demo，来源可追溯，第二次拒绝且文件不变，依赖锁不变 |
| A2 运行身份 | 更改软件版本，单独覆盖服务名，模拟旧 PID | 产物随软件版本，服务名随部署，进程记录可定位，旧进程保护有效 |
| A3 配置 | 覆盖模型默认值、标准文件、本机文件、进程变量，构造缺注释和键冲突 | 优先级正确，错误可定位且不含敏感值 |
| A4 工具注册 | 重复模块、重复公开名、无名装饰器与显式同名、重复资源 | 在开放端口和打开客户端前失败，指出冲突归属 |
| A5 协议 | 测试模块 alpha、beta 在同一临时地址执行 initialize、tools/list、tools/call | 只列出两个预期工具，各自成功返回。错误令牌、缺令牌、非法输入和未知工具均有可验证的失败 |
| A6 删除隔离 | 在副本物理删除 demo、专测及配置，改清单加入两个模块，再移除 alpha | 通用验证通过，readiness 和客户端清单一致，beta 始终可调用，移除工具不可调用 |
| A7 资源复用 | 两模块并发调用共享假客户端，尝试取用另一模块的私有资源 | 创建、启动、关闭各一次。关闭后不可取，跨模块访问被拒绝 |
| A8 资源故障 | 分别模拟禁用、启动前、必要与可选资源失败、关闭异常 | 行为符合第 5 节，正常工具不受可选依赖影响，错误详情脱敏，清理无遗漏 |
| A9 环境 | 零工具清单在三环境加载，直连路径注入一旦调用就失败的注册客户端工厂 | local 空清单可用，test 和 production 在配置合法时因零工具明确失败，客户端工厂调用为零 |
| A10 示例 | 独立运行 demo 专测 | echo 大小写与边界、sum_numbers 空输入及超限、原工具契约与错误码通过 |
| A11 制品 | 派生副本运行 verify、build local，解包核对并以直连方式运行 | 只含实际业务源码、必要脚本和清单，排除项无泄漏，校验和正确，解包后可列举及调用剩余工具 |

**验收隔离**　通用协议测试注入自建模块，不导入 demo。派生验收把测试样例复制到临时副本的业务目录，模拟真实业务源码。使用官方客户端连接测试夹具，保留 Host、Origin、DNS rebinding 和 Bearer 检验。每次工具集合变化同步更新副本契约版本。Linux 和 Windows 分别验证原生入口，未执行的平台单独标注。

## 8. 实施顺序与后续任务

| 顺序 | 交付内容 | 验收依据 |
|---|---|---|
| 1 | 提取通用协议测试和双模块夹具，留存 demo 契约基线 | A5、A10 |
| 2 | 公开声明、装配、工具查重、配置前缀及 demo 迁移 | A3、A4、A5、A9、A10 |
| 3 | 共享和私有资源、延迟取用、必要与可选故障策略 | A7、A8 |
| 4 | 派生工具、身份读取、运行记录和制品白名单。可与步骤 2、3 并行 | A1、A2 |
| 5 | 独立派生验收、文档和双平台回归 | A1–A11，重点核对 A6、A11 |

后续需求只依赖以下接口。MCP-02 通过 ToolRegistry 保留工具签名和元数据，MCP-03 复用资源 provider 与模块配置，MCP-04 复用资源异常分类，MCP-05 和 MCP-06 复用工具归属并在调用时读取请求上下文。首版不提前实现权限、审计、结果协议或真实业务连接器。

### 与并行开发内容的衔接

工作区已有一套以 `modules/registry.py`、`Module`、`ServiceMCP` 为中心的装配实现。实施时复用已有查重和协议夹具，逐步将唯一业务清单收敛到 `modules/application.py`。只保留一个查重入口，避免两个注册表各自维护名称。把模块模型里的 `demo_max_items` 迁为 `max_items` 时，同步启用模型前缀，保证外部仍然只有 `DEMO_MAX_ITEMS`。上述差异由实现阶段处理，本文不改动并行开发文件。
