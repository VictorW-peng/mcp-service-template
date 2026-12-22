# MCP-05 委托、授权、写入和回执

## 接入顺序

1. 通过同一条 Streamable HTTP `/mcp` 连接初始化和列举工具。入口检查 Bearer、Host、Origin。仅 local 回环可省 Bearer。HTTP 401 表示服务凭据失败。列举工具无需员工身份。
2. Agent 后端从已认证会话取得主体，取应用与主体权限交集。每次受保护的 `tools/call` 都传递签名委托。模型只能构造工具声明的参数。推荐通过官方客户端 `session.call_tool(name, arguments, meta=meta)` 传入元数据，禁止把凭据放入提示词、工具参数、日志或 Nacos。
3. Agent 给逻辑写入分配稳定的操作 ID，向用户展示最终对象和参数。需要确认时，仅在用户明确批准后为这一份参数签发证明。参数变化需重新展示和确认。
4. 服务先验委托、保存原始摘要，再检查输入并由 SDK 转换和填默认值。校验签发范围、当前权限与对象、操作 ID 和证明后，原子消费证明并执行业务。成功结果按本次权限处理，每次重新生成公开请求 ID。
5. 写入超时、响应丢失或状态未知时先查回执。不要因断线、取消、对话结束或错误自动重发。

## 跨端格式

所有键都在 `params._meta` 下，使用单一共享密钥的 HS256 紧凑 JWT。用途在载荷的 `typ`。不要信任来报选择的算法。时间为整秒 Unix 时间。

| 键 | 内容 |
| --- | --- |
| `app/delegation` | `typ=delegation`、`iss`、精确字符串 `aud=APP_SERVICE_NAME`、`sub`、`sub_type=user或service`、`app`、字符串数组 `scope`、`iat`、`exp`。有效期内可复用，逐次授权 |
| `app/operation_id` | 写入必填。建议 UUIDv4，全匹配 `[A-Za-z0-9][A-Za-z0-9._:-]{0,127}`，不同于 HTTP、请求、调用 ID |
| `app/confirmation` | `typ=confirmation`、相同签发方、受众、确认用户 `sub` 和 `app`，另有 `tool`、`operation_id`、`args_digest`、唯一非空 `jti`、`decision=approved`、`iat`、`exp` |

摘要使用 SDK 参数转换前的 JSON 对象。无参数使用空对象，省略字段、显式默认值、类型、嵌套值和 null 分别绑定。测试签发器位于源码的 `tests/support/signing.py`。

```python
raw = json.dumps(arguments, sort_keys=True, separators=(",", ":"),
                 ensure_ascii=False, allow_nan=False)
args_digest = "sha256:" + hashlib.sha256(raw.encode("utf-8")).hexdigest()
```

`MCP_DELEGATION_ISSUER` 默认 `agent-service-template`。两类凭据的 `MCP_DELEGATION_MAX_TTL_SECONDS` 和 `MCP_CONFIRMATION_MAX_TTL_SECONDS` 默认各 300 秒，范围 1–3600。要求 `0 < exp - iat <= TTL`，`iat <= now + skew` 且 `now < exp + skew`。偏差 `MCP_ACCESS_CLOCK_SKEW_SECONDS` 默认 30 秒，范围 0–300。已消费证明保留至接受窗口结束，失败或取消不退回。消费记录由应用实例独占，部署时每个签发方和服务受众只允许一个存活的应用实例。同一进程重复调用 `create_app` 也会创建独立记录。多实例部署前须接入共享的原子消费存储，重启后仍须依赖源端去重。

内置验证器或需要确认的工具必须从环境或本机私有覆盖注入至少 32 字符的随机 `MCP_DELEGATION_SECRET`。标准文件留空。可通过 `create_app(delegation_verifier=...)` 替换委托验证器，`verify(token)` 同步或异步返回 `Principal`，异常拒绝且不回退。仅替换委托且无需确认时可省该密钥。签发方和服务必须处在可共享密钥的信任边界内。

## 业务接入与迁移

从 `app.extensions` 导入。公开只读工具可保持原样。声明 `access=ToolAccessPolicy(...)` 自动启用严格输入和结果处理，须提供 `structured_output=True`、具名严格返回模型和 `result_meta`，显式结果限额继续生效。

```python
access = ToolAccessPolicy(
    required_scopes=("equipment.acknowledge_alarm",),
    authorize=equipment_access,
    operation_id_required=True,
    confirmation_required=True,
)
```

- `required_scopes` 必须全部满足。仅不需要即时撤权的公开用户查询可只靠静态范围。受限读、写入和回执用动态 `authorize(context)`，每次同时校验签发上限、当前可信权限和对象归属，不缓存结论。服务账号禁止写入，仅允许钩子明确批准且 `result_scope["public_only"] is True` 的公共读。
- 同步或异步钩子返回 `AccessDecision`。上下文包含四字段主体、工具名、公开请求 ID 和递归冻结的 SDK 最终参数。URL 以 SDK 规范化后的字符串呈现，字节和整数键保留原类型。拒绝使用固定文案，业务码仅可取已审核且不揭示对象存在性的常量。权限源故障或非法决定按内部错误关闭。只把必要字段范围放进 `result_scope`，输出策略从 `OutputContext.scope` 读取。
- 业务用 `current_access_context()` 复核对象，源端提交前再次复核。仅写入业务视图含已校验的 `operation_id` 与 `args_digest`。源端按 `(application_id, subject_kind, subject_id, operation_id)` 原子登记，比较 `(tool_name, args_digest)`。相同内容复用已核实事实，处理中返回未知，不重复执行。内容不同且未派发时抛 `OperationConflictError()`。生产需持久化去重及回执。
- 完成准入和查重后，首次可能产生副作用前调用一次 `record_write_dispatch()`。可改用 `CallRunner.run_async(..., write=True)` 或 `run_blocking(..., write=True)` 在准入后自动登记，不能重复登记。权限读取与查重不标记写入。根据源端证据调用 `record_write_outcome(ExecutionState.COMPLETED)` 或 `REJECTED`，包括已核实的重复操作。没有完成证据不能返回成功。终态冻结，迟到结果只能更新源端回执。
- 在一个模块声明 `ModuleDefinition(receipt_provider=factory)`。工厂接收模块上下文，提供固定 `source: ResultSource`、动态 `authorize` 和异步 `lookup(operation_id, *, principal)`。框架自动注册 `get_operation_receipt(operation_id)`，只从工具输入取查询 ID。提供者按完整归属键隔离。无记录与归属不符统一返回 `found=false, receipt=null`。查询异常应抛出安全依赖错误。
- 旧写工具须补齐访问策略、动态授权、操作 ID、确认选择、源端去重和核验途径。破坏性或高风险写必须确认，只有经评审的低风险非破坏性操作可明确关闭，并在工具说明记录原因。升级定义版本、更新快照和调用方授权清单，保留旧端点供配套回退。设备 1.4 迁移见[设备示例](../examples/equipment/README.md)。

## 错误与核实

工具错误从 `isError` 和 `_meta["app/tool_error"]` 读取，详见[结果契约](results.md)。委托失败为 `UNAUTHENTICATED`，缺权限为 `ACCESS_DENIED`，操作 ID 非法为 `INVALID_ARGUMENT`，缺确认或证明错误分别为 `CONFIRMATION_REQUIRED`、`CONFIRMATION_INVALID`，指纹冲突为 `OPERATION_CONFLICT`。这些前置拒绝为 `not_sent`。业务完成后交付失败仍保留 `completed`。查询成功与操作状态独立。已完成按事实反馈，明确拒绝按 `rejected` 反馈，未派发按 `not_sent` 反馈。仍未知、查无或查询失败转人工核实。经核实允许重提时，沿用逻辑 ID，重新授权并按需签发新确认。

## 1.4 跨版本验收记录

2026-12-20 在 macOS、Python 3.13.6 上，通过临时派生、构建与解包，用 MCP 2.3.0 客户端直连 MCP 1.30.0 服务端，协商协议 `2025-11-25`。四工具列举通过。标准探针调用 status 一次、alarms 四次、acknowledge_alarm 两次、get_operation_receipt 一次。验证逐次元数据传递、合法确认成功、同证明重放被拒、回执为 completed、错误与成功正文分离。运行日志未检出紧凑 JWT。未连接真实 Agent 运行时、注册中心或企业设备。

在模板根目录用以下命令复验，解释器路径按本机环境调整。

```bash
backend/.venv/bin/python examples/equipment/verify.py \
  --external-client-python ../agent-service-template/backend/.venv/bin/python
```
