# MCP-04 外部客户端专项证据（T51–T53）

日期：2026-12-19
结论：**外部客户端专项通过（T51、T52、T53）**，仅指协议与 2.3.0 客户端读取层；不代表 Agent 实际模型消费、真实身份或联合验收通过。

## 两端源码与运行环境

| 项目 | 服务端 | 外部客户端 |
| --- | --- | --- |
| 源码 | `mcp-service-template` 的 `feature/mcp-04-tool-results`（被评审基线 284a883 + 本轮 R01/R02/R04 修复） | 同级 `agent-service-template` @ `8bd1b3d35bc1963d1a946ad2e56850527ade7a83`（未修改） |
| Python | 3.13.6 | 3.13.6 |
| SDK | `mcp 1.30.0`（`uv.lock` 锁定） | `mcp 2.3.0`、`httpx2 2.18.0`、`pydantic 2.14.4` |
| 入口 / 方式 | `app.main:app` 的 `/mcp`，静态 Streamable HTTP，loopback 临时端口 | `Client(streamable_http_client(url, http_client=httpx2.AsyncClient(...)), mode="auto")` → `client.list_tools()` → `client.session.call_tool(...)` |
| 身份 | service name `equipment`，定义版本 `1.3`，`server_info.version=1.30.0` | 协商协议 `2025-11-25`（`client.protocol_version`） |

外部客户端解释器是显式传给 `examples/equipment/verify.py --external-client-python` 的；未指定时不查找兄弟仓库，只打印跳过信息。未修改 Agent 模板。

```bash
.venv/bin/python examples/equipment/verify.py \
  --external-client-python ../agent-service-template/backend/.venv/bin/python
# exit 0：... External client 2.3.0 probe passed for T51–T53.
```

机器可读原始结果：[evidence-external-client.json](evidence-external-client.json)。验证时服务端 416 passed，随后 417 passed；派生、快照、local 构建、解包直连与外部客户端路径均通过。

## T51 · 协商、列举、空文本与直接读取

- 2.3.0 客户端成功连接并协商协议 `2025-11-25`；`server_info.name=equipment`。
- `list_tools` 返回 2 个工具：`status`、`alarms`；两个输入 Schema 的 `additionalProperties=false`；`alarms` 的 outputSchema 包含 `items/count/total/truncated/truncation_reason/result_meta`。
- `status`（W01/A08）：`is_error=false`、`content=[]`（content_length 0）、直接读 `structured_content["status"] == "主轴温度异常"`，`request_id=271b3be7cdf742d19f0465918bc81689`。
- `alarms`（W01/A08）：`is_error=false`、`content=[]`、`count=4`、`total=4`、`truncated=false`，首条 `alarm_code=TEMP_001`，`request_id=ea4d2d8275f2494fbe35fbe64af8a8cb`。
- `alarms`（W01/B09）：`is_error=false`、`content=[]`、`items=[]`、`count=0`、`total=0`、`truncated=false`。
- 成功响应均直接按 `structured_content` 读取，未用文本回退。

## T52 · 完整错误元数据读取、不拒绝错误、不重发

客户端把 `is_error=true` 当正常 `CallToolResult` 返回，不因成功 outputSchema 而拒绝，也没有异常或重发：

| 调用 | is_error | structured_content | code | execution_state | business_code |
| --- | --- | --- | --- | --- | --- |
| `alarms` 缺参数 | true | null | `INVALID_ARGUMENT` | `not_sent` | null（request_id `b45ea4cc77774a7ea73a15433279aaaa`） |
| `alarms` W02/A08 | true | null | `ACCESS_DENIED` | `not_sent` | null（request_id `908a9cca22f94f72b8c825becca002b0`） |

元数据均为 `_meta["app/tool_error"]` 的完整四键集合 `code/execution_state/request_id/business_code`，且 `content` 只有一个安全文本块。`request_id` 不等于 HTTP 请求标识。

**实际次数（客户端观察）：** 客户端探针记录 `{"status":1,"alarms":4}`：status 数据 1 次；alarms 正常/空集/非法参数/越权各 1 次。每个客户端调用只发起 1 次 `client.session.call_tool`，没有自动重发。
**凭据正反例：** 无凭据 POST = 401，错误 bearer token POST = 401；正确 bearer token 的 2.3.0 Client 调用全部成功返回上述结果。

## T53 · 缺失/非法元数据的安全降级

用一个只在验证中启动的 fault-probe 服务返回四类畸形协议结果，仍由 2.3.0 客户端读取并做保守分类；四类都不得被当成成功：

| 注入情形 | 客户端观察 | 安全降级结果 |
| --- | --- | --- |
| 错误结果没有 `app/tool_error` 元数据 | `is_error=true`，meta 无 | classification=failure，normalized_code=UNKNOWN_ERROR_CODE，state=unknown，degraded=true |
| 未知业务码 `FUTURE_UNKNOWN` | `is_error=true` | failure，UNKNOWN_ERROR_CODE，state=unknown，degraded=true |
| 合法码但非法 `execution_state=in_progress` | `is_error=true` | failure，code=DEPENDENCY_TIMEOUT，state 归一为 unknown，degraded=true |
| `is_error=false` 但 `structured_content` 缺失 | 无成功数据 | classification=invalid_success，degraded=true（不推断成功） |

客户端探针记录四个故障工具各 1 次调用（`fault_missing_metadata`、`fault_unknown_code`、`fault_invalid_state`、`fault_missing_success`），无重放。此结论仅为“客户端专项”；Agent 的实际模型消费与五类反馈留待后续联合验收，不在这里宣称通过。

## 两种超时

服务端沿用默认预算：`MCP_DEPENDENCY_TIMEOUT_SECONDS=10`，其中生效的 `MCP_HTTP_READ_TIMEOUT_SECONDS=8` 先到达；客户端调用预算为 `asyncio.timeout(20)`，并把 `httpx2.AsyncClient` 与 `Client.read_timeout_seconds` 设为 20，给初始化和传输留余量。

| 情形 | 注入 | 结果 |
| --- | --- | --- |
| 依赖超时 | 本地慢上游延迟 15s；客户端调用预算 20s | 8.01s 收到 `is_error=true`、`code=DEPENDENCY_TIMEOUT`、`execution_state=unknown`，安全文本含“未知”和“请勿自动重试”，`structured_content=null`；客户端记录 alarms 调用 1 次 |
| 客户端先超时 | 同一个慢上游；`asyncio.timeout(1)` 包住 `client.session.call_tool` | 1.0s 抛内置 `TimeoutError`，没有收到 `CallToolResult`；随后 `client.list_tools()` 仍成功（会话可用）；客户端记录本次调用尝试 1 次，未自动重试 |

超时套件客户端记录的总尝试数为 `{"alarms":2}`（依赖超时 1 次 + 客户端先超时 1 次）。客户端先超时后等待晚到的服务端响应收尾，再关闭 transport，避免把早已取消的请求误报为新的调用结果。
