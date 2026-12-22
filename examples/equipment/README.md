# 设备巡检业务示例（MCP-05）

本目录是**可复制的独立示例**，默认模板不会注册 `status` / `alarms` 工具，也不要求安装任何真实业务依赖。示例演示 HTTP、异步 SDK、同步 SDK 和受控查询四种数据源如何共用同一套业务 Service 与工具契约。

## 启用方式

在已经初始化的派生工程根目录（`scripts/template.py init equipment 1.0.0` 之后）执行：

```bash
mkdir -p src/app/modules tests/equipment tests/contracts
cp -R path/to/mcp-service-template/examples/equipment/src/app/modules/. src/app/modules/
cp -R path/to/mcp-service-template/examples/equipment/tests/equipment/. tests/equipment/
cp path/to/mcp-service-template/examples/equipment/tests/contracts/equipment-tools.json tests/contracts/
```

随后合并 `src/app/modules/application.py` 中的设备模块声明，删除 `src/app/modules/demo/`、`tests/test_demo.py`、`tests/test_contract_snapshot.py`、`tests/contracts/demo-tools.json`，并删除三份标准配置中的 `# demo 示例模块` 注释及 `DEMO_MAX_ITEMS`。不要复制整个模板配置覆盖已有工程配置。

把三份 `.env.<env>` 中的 `APP_SERVICE_NAME` 设为 `equipment`、`APP_SERVICE_VERSION` 设为 `1.4`；`application.json` 的软件版本仍为 `1.0.0`，两者独立。定义版本不要用 `version` 字段进行静态直连绑定，静态直连只需登记端点 URL、`transport=streamable_http` 和 `tools=[status, alarms, acknowledge_alarm, get_operation_receipt]`，Agent 模型仅获准 `modelTools=[alarms]`；按服务名和定义版本 `1.4` 发现时再使用精确版本。旧 1.2 定义留在 Nacos 历史中，不覆盖同版本契约。

把下面的配置片段分别合并进三份环境配置（只改变 `EQUIPMENT_HTTP_MOCK_ENABLED`：local 为 `true`，test 和 production 必须为 `false`）：

```ini
# 设备巡检示例（此独立派生工程启用）
# 设备数据源，可选 http、async_sdk、sync_sdk、query，默认 http，单位无，非敏感。
EQUIPMENT_SOURCE=http
# 是否启用 HTTP 模拟数据源，仅 local 可为 true，单位无，非敏感。
EQUIPMENT_HTTP_MOCK_ENABLED=true
# 真实 HTTP 上游基础地址，主机:端口，空表示未配置，单位无，非敏感。
EQUIPMENT_BASE_URL=
# 真实 HTTP 上游访问令牌，高敏感，仅从环境或私有配置注入，单位无。
EQUIPMENT_API_TOKEN=
# 设备数据源单次调用总时限，单位秒，空表示继承公共总时限，最多 60，非敏感。
EQUIPMENT_TIMEOUT_SECONDS=
# 单次告警查询最多返回条数，单位条，空表示继承公共上限，最多 1000，非敏感。
EQUIPMENT_MAX_ROWS=
```

`EQUIPMENT_BASE_URL` 与 `EQUIPMENT_API_TOKEN` 的真实值只放在进程环境或被 gitignore 的 `.env.<env>.local`。选择 `async_sdk`、`sync_sdk`、`query` 或启用 HTTP mock 只允许 `APP_ENV=local`；在 test/production 都按配置错误阻止装配，不会降级或回退到模拟数据。

从 1.3 升级时需同步四工具快照、授权清单与 [Agent 逐次签名契约](../../docs/access.md)。通过私有环境注入随机 `MCP_DELEGATION_SECRET`。每次委托的 scope 使用 `equipment.<工具名>`。模拟应用 `agent` 的用户 `u1` 可访问两台设备并确认告警，用户 `u2` 仅可读 B09。应用 `backup` 的用户 `u1` 和应用 `agent` 的服务主体 `u1` 也只有 B09 公共读和各自回执查询权限。仅 local 模拟组合可装配。回退时切回 1.3 独立端点与配套调用方。

## 工具契约

| 工具 | 输入 | 输出 |
| --- | --- | --- |
| `status` | 顶层 `workshop_id`、`device_id` 两个非空字符串（去除首尾空白后） | `workshop_id`、`device_id`、非空 `status`、`result_meta` |
| `alarms` | 同上，不接受分页、地址、SQL 或限额参数 | `items`、`count`、`total`、`truncated`、`truncation_reason`、`result_meta` |
| `acknowledge_alarm` | 车间、设备和单次事件 `alarm_ref`，另传操作 ID 与确认 | `alarm_ref`、`acknowledged=true` 和本次元数据 |
| `get_operation_receipt` | `operation_id` | `found`、`receipt` 和本次元数据 |

两条同码告警使用不同引用。模拟写入和回执共享单进程内存，重启后丢失。响应丢失先查回执，未核实转人工。

两个原有读工具显式声明 `readOnlyHint=true`、`destructiveHint=false`、`idempotentHint=true`、`openWorldHint=true`，输入 Schema 的 `additionalProperties=false`，并由 `strict_input=True` 在 SDK 参数预处理前拒绝多余字段及非字符串字段。成功 `isError=false`、`content=[]`，业务正文只在 `structuredContent`；`result_meta` 带公开来源（四种模拟模式统一为 `equipment_mock` / `设备监控模拟系统`）、`data_time=null`、UTC `generated_at` 与每次调用新生成的 `request_id`。`count == len(items)`，完整列表 `total == count`；已知总数的部分列表保留 `total`，未知时 null。`occurred_at` 为带时区的 ISO 8601 时间；`alarms` 输出只含公开字段 `alarm_ref`、`alarm_code`、`level`、`message`、`occurred_at`，内部归属和排序键不会出现在任何公开通道。

范围固定为 `W01/A08`（主轴温度异常，四条告警）和 `W01/B09`（正常运行，无告警）；越界在取数前返回 `ACCESS_DENIED`、`execution_state=not_sent`（老版本文本中的 `QUERY_SCOPE_DENIED` 已映射到公共码）。错误统一为 `isError=true`、单安全文本块与 `_meta["app/tool_error"]`（`code`、`execution_state`、`request_id`、`business_code`）；不再有成功正文或拼接文本错误码。上游返回错误归属、空状态、畸形 JSON、缺 `has_more`、重复游标或互相矛盾的总数时返回 `DEPENDENCY_INVALID_RESPONSE`，不会伪装为空集合。

HTTP 4xx/5xx 不凭状态码单独推断上游拒绝：只有业务协议响应 `{"outcome":"rejected"}` 才返回 `DEPENDENCY_REJECTED / rejected`，其余按 `DEPENDENCY_UNAVAILABLE / unknown` 处理。`unknown` 文案明确提示结果未知与不要自动重试；`BusinessError` 可用于业务规则拒绝。完整公共码、输出策略与字节计量见 [结果契约](../../docs/results.md)。

完整公开快照见 `tests/contracts/equipment-tools.json`。运行 `scripts/contract_snapshot.py --snapshot tests/contracts/equipment-tools.json` 进行只读比较，审阅差异后才用 `--write` 更新。

## 四种数据源

| `EQUIPMENT_SOURCE` | 适配器 | 说明 |
| --- | --- | --- |
| `http` | `HttpEquipmentGateway` | 复用受管理的 `HttpClient`；local 用 `httpx.MockTransport`，真实模式只发相对路径和绑定参数 |
| `async_sdk` | `AsyncSdkEquipmentGateway` | 异步 SDK 直接等待，由 `CallRunner` 控制并发与预算 |
| `sync_sdk` | `SyncSdkEquipmentGateway` | 通过 `CallRunner.run_blocking` 进入有界线程，超时后线程完成前仍占用名额 |
| `query` | `QueryEquipmentGateway` | 受控游标分页、字段白名单、`QueryLimits` 截断和完整性检查；同步查询源进入受限线程 |

四种适配器实现同一个 `EquipmentGateway` 协议并共用 `mock/data.py` 的固定数据；服务端切换只需改 `EQUIPMENT_SOURCE` 并重启。业务代码不根据数据源分支，工具 Schema 与元数据在四种模式下完全一致。默认配置不构造未选中的适配器。

`EQUIPMENT_TIMEOUT_SECONDS` 可在 60 秒硬上限内覆盖公共调用预算；`EQUIPMENT_MAX_ROWS` 可在 1000 条硬上限内覆盖 `QueryLimits.max_rows`。`alarms` 使用同一份 `QueryLimits` 作为 Service 限制与 `ToolResultPolicy(query_limits=limits)`，`count` 是实际返回条数，`truncated=true` 时 `truncation_reason=row_limit`（若随后按字节继续裁剪则为 `size_limit`，不清除截断事实）；刚好达到上限且已到末尾时不标记截断。`MCP_MAX_OUTPUT_BYTES` 默认 65536，设备继承其配置，不再新增设备字节配置键。

## 验证

在模板仓库（本目录所属工程）执行：

```bash
.venv/bin/python examples/equipment/verify.py
```

跨版本专项要显式传入另一个已锁定的客户端解释器；未指定时不会查找兄弟仓库，也不会假装验证过：

```bash
.venv/bin/python examples/equipment/verify.py \
  --external-client-python ../agent-service-template/backend/.venv/bin/python
```

该路径使用指定的 MCP 2.3.0 客户端按 `Client(mode="auto")`、`list_tools` 和 `client.session.call_tool` 直连真实 Streamable HTTP 端点，完成 T51–T53 的协商、空文本、status/列表读取、错误 `_meta`、未知码/非法状态安全降级、凭据正反例、实际调用次数和两种超时证据。同时验证 MCP-05 T44 的确认、重放拒绝和回执。

脚本会创建临时派生副本、`template.py init equipment 1.0.0` / `check`、合并示例、跑四种 local 模式的完整测试与快照检查、构建 `local` 运行包、校验 SHA-256 与 `MANIFEST.sha256`，再解包并从解包目录用官方 MCP 客户端直连调用读工具。它不会修改当前工程，也不依赖真实 Nacos、模型或企业系统。

在已启用示例的派生工程中可分别执行：

```bash
bash ./dev.sh verify
.venv/bin/python scripts/contract_snapshot.py --snapshot tests/contracts/equipment-tools.json
bash ./dev.sh build local
```

`examples/` 不在构建白名单内；复制到派生工程 `src/app/modules/` 的示例源码会在启用后随源码入包，但 `.env.*.local`、`tests/`、`.scratch/`、`.runtime/`、`.venv/` 均不入包。

## 接入真实上游的前提

- 真实 HTTP 保留读适配器。接入前必须成套替换模拟权限、写入和回执提供者，重新评审工具契约并按需升版。真实协议差异只放在适配器层。
- 真实 HTTP 将 `EQUIPMENT_HTTP_MOCK_ENABLED=false`，通过私密环境注入 `EQUIPMENT_BASE_URL` 与 `EQUIPMENT_API_TOKEN`。`HttpClient` 会复用连接池，只接受相对路径、白名单请求头与绑定参数，默认禁止重定向、自动重试，并限制解压后响应字节数。
- 多个模块共享上游客户端或并发额度时，使用 `SHARED_` 前缀的 `shared_settings_type` 和显式 `shared_resources=("shared.<name>",)`；共享客户端只由一个资源工厂创建和关闭，其他模块只持有 provider，不复制实例或额度。
- 示例只模拟本地两个固定设备，不提供真实用户身份与授权。真实写入必须实现源端原子去重与持久回执。
- 业务接口的调用超时、排队、连接和读取预算、同步线程延迟归还、响应大小、受控查询与关闭规则见 `docs/structure.md` 与 `docs/guide.md`。
