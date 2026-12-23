# 从模板派生 MCP 服务并注册到 Nacos

本文是派生工程的最小落地路径：复制 → 改身份 → 换模块 → 本地跑通 → 接入 Nacos → 跨机验收。每一步都带验收点；出问题先查第 10 节的失败对照表。

预计 1–2 小时，大部分时间花在写你自己的业务模块上。

---

## 0. 先决条件

离线初始化只需 Python 3.13。完成第 5 节的直连验证需要 uv 和锁定依赖。下表的注册中心、网络和账号只用于第 6 节起的可选联调。

| 项 | 要求 | 自检 |
| --- | --- | --- |
| Python | 3.13 | `python3.13 -V` |
| uv | 最新 | `uv --version` |
| Nacos 地址 | `主机:端口`，**不带 `http://`、不带尾斜杠** | `nc -vz <host> <主端口>` |
| Nacos gRPC | **主端口 + 1000**（默认 8848 对应 9848） | `nc -vz <host> 9848` |
| Nacos 账号 | 开启鉴权时必填 | 控制台能登录 |
| 命名空间 ID | 团队/环境隔离用，不是名字 | 控制台「命名空间」页复制 ID |
| 本机对外地址 | 调用方**能路由到**的 IP 或域名 | `ifconfig` / `ip addr`，不要用 127.0.0.1 |
| 入口 Token | test/production 必填 | 自己生成一串强随机值 |

> 最常见的失败：只放行 8848，没放行 9848。SDK 的 MCP 发布、查询、端点注册**全部走 gRPC**，8848 通而 9848 不通，注册必然报 `nacos-unavailable`。

---

## 1. 复制工程

```bash
source_commit=$(git -C /path/to/mcp-service-template rev-parse HEAD)
rsync -a \
  --exclude .git --exclude .venv --exclude .venv-windows \
  --exclude .runtime --exclude dist --exclude .scratch \
  --exclude .env --exclude .env.private --exclude '.env.*.local' --exclude .pytest_cache --exclude .ruff_cache --exclude __pycache__ --exclude wheels \
  /path/to/mcp-service-template/ /path/to/my-service/
cd /path/to/my-service/backend
printf '\n来源模板提交 `%s`\n' "$source_commit" >> ../README.md
```

不复制的原因：`.venv` 跨机器不可复用；`.runtime` 是进程状态；`.scratch` 是本地笔记；`.env.<env>.local` 是别人的真实凭据。

**验收点**：`ls src/app/modules/demo` 存在（示例模块在，阶段 3 替换）。

---

## 2. 在独立副本初始化

```bash
python3.13 scripts/template.py init order-mcp 1.0.0 --template-repository https://github.com/VictorW-peng/mcp-service-template --template-commit "$source_commit"
python3.13 scripts/template.py check
```

`template.json` 保存模板名和版本，`application.json` 保存新工程名、软件版本和来源模板快照。从实际模板检出记录完整来源提交和无凭据 HTTPS 仓库地址。使用镜像仓库或分叉模板时替换示例地址。旧工程按[迁移说明](releases/migration.md)补齐。初始化一次写入三份标准配置的服务名、定义版本和指标前缀，保留其他配置及示例。重复执行会拒绝覆盖。检查失败时先处理冲突，原有进程须通过原工程的停止入口核验后停止。

| 标识 | 初始化结果 | 后续变更 |
| --- | --- | --- |
| 工程身份 | `order-mcp`、`1.0.0` | 在应用清单维护，决定制品名和 Linux PID、日志文件名。Windows 的 `.runtime/windows/service.json` 记录工程名 |
| 服务名 | `APP_SERVICE_NAME=order-mcp` | 可按部署覆盖，供 FastMCP、健康检查和注册使用 |
| 定义版本 | `APP_SERVICE_VERSION=1.0.0` | 增删工具或改契约时提升，允许与软件版本独立变化 |
| 指标前缀 | `OBSERVABILITY_METRICS_NAMESPACE=order_mcp` | 可按部署覆盖 |

保留 `pyproject.toml` 和 `uv.lock`。未初始化模板从 Python 项目元数据取得身份。已存在但损坏的清单会阻止启动和构建。改工程名之前先停服，变更部署服务名不会改变进程归属。

## 3. 用业务模块替换 demo

在 `src/app/modules/order/mcp.py` 声明工具和配置。工具公开名在整个服务内唯一。

```python
from pydantic import Field
from app.extensions import ModuleContext, ModuleSettings, ToolMetadata, ToolRegistry


class OrderSettings(ModuleSettings):
    max_items: int = Field(default=50, ge=1, le=1000)


def register_tools(tools: ToolRegistry, context: ModuleContext[OrderSettings]):
    @tools.tool(metadata=ToolMetadata(read_only=True))
    def order_limit() -> int:
        """查询单次订单处理上限。"""
        return context.settings.max_items
```

在 `src/app/modules/order/module.py` 声明模块。

```python
from app.extensions import ModuleDefinition
from .mcp import OrderSettings, register_tools

module = ModuleDefinition("order", register_tools, settings_type=OrderSettings)
```

替换 `src/app/modules/application.py` 中的导入和清单。

```python
from app.extensions import BusinessApp
from .order.module import module as order

application = BusinessApp(modules=(order,))
```

删除副本内的 `src/app/modules/demo/`、`tests/test_demo.py`、`tests/test_contract_snapshot.py`、`tests/contracts/demo-tools.json` 和三份标准配置里的 demo 配置及注释。加入下一节的订单配置，三份 `APP_SERVICE_VERSION` 一并提升到 `1.1.0`。增加第二个模块时将其追加到元组，移除时同步删除清单项、导入、源码、专测和配置，提升定义版本。只有 local 允许零工具。

业务逻辑放入 `service.py`，输入输出和错误分别在 `schemas.py`、`errors.py` 管理。未启用结果处理时工具适配层沿用 `PublicToolError` 安全文案兼容路径；需要公共结果元数据、列表完整性和稳定错误 `_meta` 时，按 [结果契约](results.md) 用 `result=ToolResultPolicy(...)` 显式启用，业务用 `BusinessError` / `DependencyError` 表达分类。

---

## 4. 业务配置和共享资源

三份标准配置均需与核心字段和所有已注册模块的字段对应。变量名使用字段名的大写形式，按模块加前缀。

```ini
# 每次允许处理的订单上限，单位条，默认 50，非敏感。
ORDER_MAX_ITEMS=50
```

加载顺序从高到低为进程环境、`.env.<环境>.local`、`.env.<环境>`、字段默认值。真实凭据只放在前两者。无需配置字段时使用 `ModuleDefinition("order", register_tools)`。

在共享登记回调中提供客户端工厂，模块声明依赖后用 `context.resources.provider("shared.orders")` 获取延迟取用函数。启动、关闭和就绪检查由应用统一处理，参见[开发边界](structure.md)。

---

## 5. 本地跑通（不连 Nacos）

```bash
bash ./service.sh install
bash ./service.sh verify
NACOS_ENABLED=false NACOS_REQUIRED=false bash ./service.sh start local
curl -s http://127.0.0.1:18082/health/readiness
```

期望：`{"status":"ready","modules":["order"],"capabilities":{"nacos":"disabled"}} [200]`

这一步必须绿。后面 Nacos 出问题，才能区分是注册的问题还是业务的问题。

macOS 使用同一组 Bash 开发命令。正式构建与生产部署见[交付指南](releases/README.md)。

Windows 用 `.\service.ps1 start local`。

---

## 6. 配置 Nacos

真实值不写进三份标准配置，放进被 gitignore 的 `.env.test.local`：

```ini
NACOS_ENABLED=true
NACOS_SERVER_ADDR=10.0.0.10:8848
NACOS_NAMESPACE=<控制台里的命名空间 ID>
NACOS_USERNAME=<账号>
NACOS_PASSWORD=<密码>
NACOS_PUBLIC_HOST=10.0.0.20
NACOS_PUBLIC_PORT=
NACOS_REQUIRED=false
NACOS_TIMEOUT_SECONDS=5

SECURITY_BEARER_TOKEN=<入口 Token>
OBSERVABILITY_METRICS_TOKEN=<启用指标时的独立 Token>
OBSERVABILITY_AUDIT_HMAC_SECRET=<注册受保护工具时的独立随机密钥，至少 32 字符>
```

### 两条硬约束

1. **`NACOS_PUBLIC_HOST` 不能是回环地址**，必须是调用方可达的地址。它是写进 Nacos 的 `backendEndpoint.address`，不是监听地址；监听地址由 `SERVER_HOST` / `SERVER_PORT` 决定。
2. **`MCP_ALLOWED_HOSTS` 必须覆盖 `PUBLIC_HOST:PUBLIC_PORT`**：

```ini
MCP_ALLOWED_HOSTS='["127.0.0.1:*","localhost:*","10.0.0.20:*"]'
```

`NACOS_PUBLIC_PORT` 留空则跟随 `SERVER_PORT`；走 NAT 或反向代理改写对外端口时才显式填。对外路径必须仍是 `/mcp`——SDK 只登记 address 和 port，没有 path 字段。

违反任一条，启动阶段就会抛配置错误，不会等到注册失败。

---

## 7. 版本与契约

版本号 `APP_SERVICE_VERSION` 与工具契约绑定：

| 你改了什么 | 是否升版本 |
| --- | --- |
| 函数体、日志、性能 | 否 |
| 工具级说明文字 | 否（契约比较不看工具 description） |
| 工具名、增删工具 | 是 |
| 参数名、类型、必填性、嵌套字段、枚举、约束、默认值、字段级说明 | 是 |
| 输出结构、annotations、字段单位 | 是（用 `scripts/contract_snapshot.py` 审阅） |

- 同版本 + 同契约：重启幂等，只重新注册端点。
- 同版本 + 不同契约：启动被拒，日志与 readiness 给出 `nacos-conflict`，提示升版本。
- 新版本：正常发布，旧版本保留，调用方可按版本回退。

运行 `python scripts/contract_snapshot.py` 可把当前 `tools/list` 与 `tests/contracts/demo-tools.json` 比较，有差异时退出非零；审阅后用 `--write` 显式更新快照。

本例替换工具后使用定义版本 `1.1.0`，软件版本仍为 `1.0.0`。

---

## 8. 启动并确认注册成功

```bash
APP_ENV=test bash ./service.sh start test
```

三处证据，缺一不可：

1. 日志出现 `Nacos registration ready: service=<名> version=<版本> endpoint=<host>:<port> tools=N`
2. `curl -s http://127.0.0.1:18082/health/readiness` 返回 `"capabilities":{"nacos":"ready"}`
3. Nacos 控制台能看到服务名、版本、工具清单和在线端点

`tools=N` 的 N 必须等于真实工具数。工具清单由 `mcp.list_tools()` 实时提取，不需要另维护 YAML。

注册只在启动时发生，没有单独的注册命令。`NACOS_ENABLED=false` 时完全不连 Nacos。

---

## 9. 跨机验收

在另一台机器上，或让调用方，只配发现凭据后执行：

```bash
python scripts/verify_nacos.py \
  --env test --version 1.1.0 \
  --tool order_limit --args '{}' --expect '50'
```

它依次做：按精确版本发现 → 连接端点 → `tools/list` → `tools/call`。

| 退出码 | 含义 |
| --- | --- |
| 0 | 通过 |
| 2 | 配置或参数错误（含 `NACOS_ENABLED=false`、`--args` 非法 JSON） |
| 3 | 该版本不存在 |
| 4 | 版本里没有这个工具 |
| 5 | 没有在线端点 |
| 6 | 连上了但端点里没有这个工具 |
| 7 | 工具调用返回错误 |
| 8 | 返回值与 `--expect` 不符 |

控制台里看得见 ≠ 连得上，必须跑到退出码 0。

---

## 10. 失败对照表

| 类别 | 真实原因 | 处置 |
| --- | --- | --- |
| `nacos-config` | 缺 `NACOS_SERVER_ADDR/USERNAME/PASSWORD/PUBLIC_HOST`，或 PUBLIC_HOST 是回环 | 报错会点名变量，照着补 |
| `nacos-auth` | 账号密码错、无命名空间权限 | 核对控制台账号与命名空间 ID |
| `nacos-unavailable` | gRPC 端口没通（最常见）、网络超时 | 放行主端口 + 1000；或调 `NACOS_TIMEOUT_SECONDS` |
| `nacos-conflict` | 同版本但工具契约变了 | 升 `APP_SERVICE_VERSION` |
| `nacos-invalid` | 工具 Schema 非法、发布被拒 | 检查参数模型的类型与必填 |
| 注册成功但调用 421 | `MCP_ALLOWED_HOSTS` 没覆盖对外地址 | 补一条 `host:port` |
| 注册成功但调用 401 | 调用方没带 `Authorization: Bearer` | 传入口 Token |

`NACOS_REQUIRED=true`（生产）时注册失败直接非零退出；`false`（默认）时进程继续运行、readiness 返回 503。排障用 `false`，上线切 `true`。

---

## 11. 业务执行控制与可选示例

多个模块共享客户端时，可在 `BusinessApp` 声明 `shared_settings_type`，字段使用 `SHARED_` 前缀加载；共享资源注册回调会收到 `(registry, settings)`。未声明时仍只传 `registry`，不根据回调参数个数推断。`context.execution` 与 `registry.execution` 是同一份不可变 `ExecutionPolicy`，`registry.environment` 是框架已解析的 `APP_ENV`。

HTTP、异步 SDK、同步 SDK 和受控查询分别使用 `HttpClient`、`CallRunner.run_async`、`CallRunner.run_blocking`、`QueryLimits`。一次业务调用可用 `async with runner.budget():` 共享同一个截止时间，内层不能续期。新增的 `MCP_*` 公共配置（含 `MCP_MAX_OUTPUT_BYTES`）及硬上限见[使用与配置指南](guide.md)。

模板根级 `examples/equipment/` 提供完整的设备巡检示例和启用步骤：它默认不注册、不入包，只有复制到自己派生工程的 `src/app/modules/` 并合并三份环境配置后才启用。示例使用 `equipment` 服务名、定义版本 `1.4`（软件版本仍为 1.0.0）。按[访问控制](access.md)配置委托和确认后，可用 `status`、`alarms`、`acknowledge_alarm` 和 `get_operation_receipt`；`EQUIPMENT_SOURCE` 可在 `http`、`async_sdk`、`sync_sdk`、`query` 间切换，模拟数据只允许 `APP_ENV=local`。成功结果带 `result_meta` 且 `content=[]`，`alarms` 用 `ListResult` 完整性字段，失败用 `_meta["app/tool_error"]` 公共码；从 1.2 升级的输出差异与回退见[结果契约](results.md)。在模板仓库运行 `backend/.venv/bin/python examples/equipment/verify.py` 会独立验收启用、快照、构建和解包调用；详见[设备示例](../examples/equipment/README.md)。

## 一页速查

```text
记录提交并复制 → init 和 check → 替换模块、专测和配置 → 提升定义版本
     → bash service.sh verify 绿 → 配 .env.test.local → 升版本 → bash service.sh start test
     → readiness 里 nacos=ready → verify_nacos.py 退出码 0
```
