# 评审记录

## 评审摘要

- 当前轮次　1 / 3
- 本次操作　首次评审
- 评审结论　正式评审通过（适用版本：`feature/mcp-02-tool-contract` → `b05b428`；评审时版本为 `e8a00e7`，rebase 后补丁等价）
- 未解决阻塞项　0
- 非阻塞建议　3（R01、R02、R03，均不要求修复或复验）
- 必要验收　7 / 7 通过；无明确取消项、无失败项、无证据缺口。真实 Nacos 与 Agent 跨端联调按 spec 属范围外，留到 JOINT-01
- 下一步　本轮评审结束，无待修复项或待补证据；已同步最新 MCP-01 基线，可继续集成或收尾

## 问题记录

| 编号 | 等级 | 状态 | 依据与触发条件 | 影响 | 验证方法 |
|---|---|---|---|---|---|
| R01 | P2 | 未处理（非阻塞） | `design.md:173` 仍写“本轮没有代码改动”，是实施前的设计时点说明 | 后来读者可能误以为设计未实施；不影响实现和验收 | 更新文字或在设计文档中注明“实施前记录”即可 |
| R02 | P2 | 未处理（非阻塞） | `scripts/verify_derivation.py:70` 在移除 demo 时删除整个 `tests/test_contract_snapshot.py`；该文件同时包含通用脚本检查和 demo 快照断言 | 派生工程仍保留快照脚本，但失去其 check/write 回归测试；不影响本轮 145/145 与派生 129/129 通过 | 将通用脚本测试与 demo 快照断言拆开，只删除后者 |
| R03 | P2 | 未处理（非阻塞） | `docs/onboarding.md:81` 的新模块示例说明仍只有一句“查询单次订单处理上限。”，没有示范用途、对象、边界、单位与限额的完整说明格式 | 新业务开发人员可能只照抄一句说明；不影响 demo 实际说明和运行时行为 | 补充示例说明即可，无需改代码 |

## 评审历史

### 第 1 轮 · 首次评审

- 比较基准与交付版本　目标分支 `feature/mcp-01-module-assembly`（`54fc130`）；共同祖先 `7fc498a`；实施提交 `6296412`、`e8a00e7`；工作区干净，无未跟踪交付物。本地交付分支领先 `origin/feature/mcp-02-tool-contract`（`7fc498a`）2 个提交，尚未推送。目标分支自共同祖先起只有一个仅修改 `.scratch/mcp-01-module-assembly/review.md` 的文档提交，不在本次 MCP-02 交付 diff 内，不影响本结论。评审范围为 `git diff 7fc498a...HEAD` 的 30 个文件，不重审已完成的 MCP-01。
- 检查范围与证据　完整阅读 spec、design、CONTEXT.md、相关开发文档和两笔实施提交；沿公开入口检查 `tools/list` / `tools/call`、元数据装配、Nacos 同版本比较、契约快照与派生验证路径。实跑：`bash ./verify.sh`（Ruff 通过，**145 passed**，1 条既有 Nacos SDK 依赖警告）；`python scripts/contract_snapshot.py`（快照一致）；`python scripts/verify_derivation.py`（双模块、单模块各 **129 passed**，两次官方客户端 probe、`build local`、解包直连均通过）；`git diff --check` 无输出。另用本地样例逐项比对 `normalize_schema` 与 Agent 端 `contract()`，结果一致（包括嵌套枚举和 demo 的真实 `inputSchema`）。按 spec 的 Testing Decisions 逐项核对 7 项验收：官方协议接口、嵌套枚举实际调用、装配期元数据错误、契约纯函数、Nacos 假客户端、契约快照、派生验收，均通过（7 / 7）。
- 结论与依据　P0/P1 阻塞项 0。`ToolMetadata` 强制声明、读取/写入提示映射、公开 `inputSchema` / `outputSchema` 和原有错误语义、与 Agent 一致的完整契约比较、无 Nacos 依赖的公共比较模块、快照和派生清理均有对应实现与测试证据；`0.2.0` 保持不变及不接真实 Nacos 属于已确认的范围决定。未发现需求、设计或强制工程规则的违反，判定为正式评审通过；R01–R03 仅为非阻塞文档与测试组织建议。

### 第 1 轮后 · 同步最新基线与交付记录（不计轮）

- 比较基准与交付版本　目标分支 `feature/mcp-01-module-assembly` 已更新到 `54fc130`（只补充 MCP-01 的 Windows 验收记录）。将实施提交 `6296412`、`e8a00e7` 重放到该提交，得到 `be38a40`、`b05b428`；`git range-diff 7fc498a..e8a00e7 54fc130..HEAD` 显示两笔补丁等价。共同祖先现为 `54fc130`。
- 检查范围与证据　重放后 `git diff e8a00e7..b05b428` 只包含目标分支已有的 `.scratch/mcp-01-module-assembly/review.md` 文档差异，MCP-02 代码与测试内容未变；重跑 `bash ./verify.sh`，Ruff 通过，**145 passed**。本轮评审记录随交付提交。
- 结论与依据　原评审结论保持不变，适用于 `b05b428`：正式评审通过，无阻塞项。仅同步基线和提交记录，不另计评审轮次。
