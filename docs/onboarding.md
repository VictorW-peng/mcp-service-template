# 从模板派生 MCP 服务并注册到 Nacos

本文是派生工程的最小落地路径：复制 → 改身份 → 换模块 → 本地跑通 → 接入 Nacos → 跨机验收。每一步都带验收点；出问题先查第 10 节的失败对照表。

预计 1–2 小时，大部分时间花在写你自己的业务模块上。

---

## 0. 先决条件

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
git -C /path/to/mcp-service-template rev-parse HEAD    # 记录来源提交，写入新项目 README
rsync -a \
  --exclude .git --exclude .venv --exclude .venv-windows \
  --exclude .runtime --exclude dist --exclude .scratch \
  --exclude .env --exclude .env.private --exclude '.env.*.local' --exclude .pytest_cache --exclude .ruff_cache --exclude __pycache__ --exclude wheels \
  /path/to/mcp-service-template/ /path/to/my-service/
cd /path/to/my-service
```

不复制的原因：`.venv` 跨机器不可复用；`.runtime` 是进程状态；`.scratch` 是本地笔记；`.env.<env>.local` 是别人的真实凭据。

**验收点**：`ls src/app/modules/demo` 存在（示例模块在，阶段 3 替换）。

---

## 2. 从项目元数据派生服务身份

先停止原工程，在新工程的 `pyproject.toml` 中修改 `[project]` 的 `name`、`version` 和 `description`。选用独立项目名，确认 Nacos 命名空间内没有同名的其他服务，核对监听端口。示例项目名为 `order-mcp`，版本为 `1.0.0`。

| 标识 | 默认来源 | 覆盖与作用范围 |
| --- | --- | --- |
| 工程名与发行版本 | `pyproject.toml` | 确定 `dist/order-mcp-1.0.0-local.tar.gz` 等产物名称 |
| 服务名 | 项目名 | `APP_SERVICE_NAME`，用于 FastMCP、健康检查与 Nacos |
| 工具契约版本 | 发行版本 | `APP_SERVICE_VERSION`，工具增删或参数契约变化时提升，见第 7 节 |
| 指标前缀 | 有效服务名 | 点和连字符转换为下划线，数字开头补下划线，也可设置 `OBSERVABILITY_METRICS_NAMESPACE` |
| 进程记录 | 工程根与项目名 | Linux 使用 `.runtime/order-mcp.pid` 和同名日志，Windows 使用各自工程根下的 `.runtime/windows/service.json` |

三份标准配置中上述三个覆盖项留空即可。改服务名不会自动下线旧注册。改项目前须通过原脚本停止进程，防止遗留 PID 记录导致冲突。项目改名或变更发行版本后，执行 `uv lock --config-file uv.toml --no-python-downloads` 同步工程元数据，核对锁文件差异，保留第三方依赖版本。只有本机已缓存所有目标平台的依赖元数据时才可加 `--offline`。

---

## 3. 用业务模块替换 demo

业务源码放在 `src/app/modules/order/`。在 `mcp.py` 中实现下列最小示例，工具名在整个服务内唯一。

```python
from app.core.config import ModuleSettings
from pydantic import Field


class OrderSettings(ModuleSettings):
    order_max_items: int = Field(default=50, ge=1, le=1000)


def register_tools(mcp, config: OrderSettings, resources):
    @mcp.tool()
    def order_limit() -> int:
        """查询单次订单处理上限。"""
        return config.order_max_items
```

修改 `src/app/modules/registry.py` 的导入和清单即可。每个模块有自己的注册函数和可选配置类型。

```python
from app.core.modules import Module
from app.modules.order.mcp import OrderSettings, register_tools

MODULES = (Module("order", register_tools, OrderSettings),)
```

删除新工程的 `src/app/modules/demo/` 和 `tests/test_demo.py`，在三份标准配置中用下一节的订单配置替换 demo 配置块。保留通用测试，并为自己的工具补充业务断言。新增第二个模块时，给导入的函数起不同别名，再向元组追加一项。模块名、工具名或配置键重复会在启动前报错。

业务逻辑放入 `service.py`，输入输出和错误分别在 `schemas.py`、`errors.py` 管理。工具适配层只返回稳定错误码和安全文案，不能暴露凭据或底层堆栈。

---

## 4. 业务配置和共享资源

三份标准配置均需与核心字段和所有已注册模块的字段对应。变量名使用字段名的大写形式，按模块加前缀。

```ini
# 每次允许处理的订单上限，单位条，默认 50，非敏感。
ORDER_MAX_ITEMS=50
```

加载顺序从高到低为进程环境、`.env.<环境>.local`、`.env.<环境>`、字段默认值。真实凭据只放在前两者。无需配置字段时使用 `Module("order", register_tools)`。

在装配阶段向同一份 `resources` 登记一次共享客户端。其他工具在调用阶段通过 `resources.get("orders")` 取用。启动、关闭和就绪检查由应用统一处理，参见[开发边界](structure.md)。

---

## 5. 本地跑通（不连 Nacos）

```bash
bash ./install.sh
bash ./verify.sh
APP_ENV=local bash ./start.sh local
curl -s http://127.0.0.1:18082/health/readiness
```

期望：`{"status":"ready","modules":["order"],"capabilities":{"nacos":"disabled"}} [200]`

这一步必须绿。后面 Nacos 出问题，才能区分是注册的问题还是业务的问题。

macOS 上 `start.sh` 会拒绝执行（依赖 Linux 的 `/proc`），改用：

```bash
APP_ENV=local PYTHONPATH=src .venv/bin/python -m uvicorn app.main:app \
  --app-dir src --host 127.0.0.1 --port 18082
```

Windows 用 `windows\start.ps1 local`。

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
| 工具描述文字 | 否（契约比较不看描述） |
| 工具名 | 是 |
| 参数名、类型、必填性 | 是 |
| 增删工具 | 是 |

- 同版本 + 同契约：重启幂等，只重新注册端点。
- 同版本 + 不同契约：启动被拒，日志与 readiness 给出 `nacos-conflict`，提示升版本。
- 新版本：正常发布，旧版本保留，调用方可按版本回退。

派生工程第一版建议直接 `1.0.0`。

---

## 8. 启动并确认注册成功

```bash
APP_ENV=test bash ./start.sh test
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
  --env test --version 1.0.0 \
  --tool order_query --args '{"page":1}' --expect '...'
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

## 一页速查

```text
复制 → 修改项目元数据 → 替换模块清单、示例测试和配置 → 同步锁文件
     → verify.sh 绿 → 配 .env.test.local → 升版本 → start.sh test
     → readiness 里 nacos=ready → verify_nacos.py 退出码 0
```
