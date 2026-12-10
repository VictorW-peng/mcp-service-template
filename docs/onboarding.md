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
rsync -a \
  --exclude .git --exclude .venv --exclude .venv-windows \
  --exclude .runtime --exclude dist --exclude .scratch \
  --exclude '*.local' \
  /path/to/mcp-service-template/ /path/to/my-service/
cd /path/to/my-service
git rev-parse HEAD    # 记下来源提交，写进 README
```

不复制的原因：`.venv` 跨机器不可复用；`.runtime` 是进程状态；`.scratch` 是本地笔记；`.env.<env>.local` 是别人的真实凭据。

**验收点**：`ls src/app/modules/demo` 存在（示例模块在，阶段 3 替换）。

---

## 2. 改身份（5 处）

| # | 位置 | 改什么 |
| --- | --- | --- |
| 1 | `pyproject.toml` | `name`、`version`、`description`；决定构建产物名 |
| 2 | `.env.local` / `.env.test` / `.env.production` | `APP_SERVICE_NAME`、`APP_SERVICE_VERSION`、`OBSERVABILITY_METRICS_NAMESPACE` |
| 3 | `src/app/core/config.py` | 同名字段的默认值，保持与 env 一致 |
| 4 | `scripts/common.sh` | `PID_FILE`、`PROCESS_LOG_FILE` 里的 `mcp-service-template` |
| 5 | `windows/common.ps1` | `Assert-Stopped` 里同一份 PID 记录名 |

`APP_SERVICE_NAME` 就是 Nacos 中的服务名；改名等于一条新服务，旧名不会自动下线。

**验收点**：

```bash
grep -rn "mcp-service-template" . --exclude-dir=.git --exclude-dir=.venv --exclude-dir=.runtime
```

只应剩 README / docs 里的历史引用。

---

## 3. 用业务模块替换 demo

```bash
cp -r src/app/modules/demo src/app/modules/order
```

四个文件的职责：

| 文件 | 写什么 |
| --- | --- |
| `schemas.py` | pydantic 输入/输出模型，字段带 `description`、`ge/le`、`min_length` |
| `service.py` | 纯业务逻辑，不碰 MCP、不碰 HTTP |
| `errors.py` | 稳定错误码枚举 + 只暴露安全文案的异常 |
| `mcp.py` | `@mcp.tool(name=...)` 适配层，把异常翻译成 `CODE: 中文说明` |

`mcp.py` 里的 `_call()` 是错误翻译模板，保留它：`ValidationError` 转 `INVALID_REQUEST`，业务异常转各自的码，其余转 `INTERNAL_ERROR`，都不把堆栈暴露给调用方。

### 接线：`src/app/core/application.py` 三处

```python
from app.modules.order.mcp import register_tools as register_order_tools
from app.modules.order.service import OrderService

# create_app() 内，FastMCP 构造之后
register_order_tools(mcp, OrderService(resolved.order_max_items))
modules = ["order"]
```

### 删 demo：四件事，少一件测试就红

1. `rm -rf src/app/modules/demo`
2. 删掉 `application.py` 的两行 import 和一行调用，`modules` 改成你的
3. 删掉 `core/config.py` 里的 `demo_max_items` 字段
4. 删掉三份 `.env.*` 里的 `DEMO_MAX_ITEMS` 那一行**连同它上面那行中文注释**

第 3、4 步由 `tests/test_config.py::test_environment_templates_cover_all_settings` 强制：它要求「env 变量集合 == Settings 字段集合」，且每个变量上一行必须是注释。

**验收点**：`bash ./verify.sh` 全绿。

---

## 4. 增加配置项（按需）

`core/config.py` 加一个扁平字段：

```python
order_max_items: int = Field(default=50, ge=1, le=1000)
```

三份 `.env.*` 各加两行：

```ini
# 单次查询允许返回的最大条目数，单位个，默认 50。
ORDER_MAX_ITEMS=50
```

命名规则：`前缀_分组_字段`，全大写，字段名小写即变量名；**不用双下划线**。沿用 `APP_`、`SERVER_`、`MCP_`、`SECURITY_`、`OBSERVABILITY_`、`NACOS_`，业务自己的另起前缀。

需要模块开关时，加 `order_enabled: bool = True`，在 `create_app()` 里包一层 `if resolved.order_enabled:`。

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
复制 → 改 5 处身份 → 换模块 → 删 demo 四件事 → 加配置（可选）
     → verify.sh 绿 → 配 .env.test.local → 升版本 → start.sh test
     → readiness 里 nacos=ready → verify_nacos.py 退出码 0
```
