# 设备调用行为样例（1.4）

使用测试签发器为每次调用提供带 `equipment.alarms` 范围的委托。公开事件引用 `alarm_ref` 区分同码告警。以下 JSON 用固定工具和参数描述同一设备查询的五类可复现结果：有数据、空集、部分、访问拒绝和依赖超时。它们是验收场景的文档化输入/期望值，动态字段（`generated_at`、`request_id`）不写死，测试按格式和调用关联性校验。

| 文件 | 结果 | 关键期望 |
| --- | --- | --- |
| `01-with-data.json` | 有数据 | A08 四条，`total=4`，`truncated=false`，模拟来源 |
| `02-empty.json` | 空集 | B09 的 `items=[]`，`count=total=0` |
| `03-partial.json` | 部分 | `EQUIPMENT_MAX_ROWS=2` 时 `count=2,total=4,truncation_reason=row_limit` |
| `04-access-denied.json` | 无权 | 先用授权替身拒绝 A08，网关调用 0 次，`ACCESS_DENIED / not_sent` |
| `05-timeout.json` | 依赖超时 | 上游延迟超过 `EQUIPMENT_TIMEOUT_SECONDS`，`DEPENDENCY_TIMEOUT / unknown`，无成功数据 |

成功响应 `content=[]`、`structuredContent` 顶层带 `items/count/total/truncated/truncation_reason/result_meta`；失败为 `isError=true` 且只有 `_meta["app/tool_error"]`。实际断言在 `tests/equipment/test_protocol.py` 和 `test_service.py`；样例由 `examples/equipment/verify.py` 带入独立派生副本。
