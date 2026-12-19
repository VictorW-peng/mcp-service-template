# MCP-03 评审记录

## 评审摘要

- 轮次：1 / 1（实施后双轴评审）
- 比较基准：`feature/mcp-02-tool-contract` @ `9cccb5b` → 实施 `fdffd0e` → 评审修复 `48455c5`
- 评审方式：Standards 与 Spec 两个独立子代理并行审查 `git diff 9cccb5b...HEAD`；评审后按发现修复并复验
- 结论：无硬性工程标准违规；Spec 指出的 4 个正确性问题已全部修复并加回归测试，无未解决 P0/P1
- 未关闭证据缺口：Windows 与 Linux 的真实进程级停服实测未在本机执行（macOS，无 PowerShell/Docker）；已补静态契约测试与可复算的预算公式，真实平台实测仍应按设计在目标平台补齐
- 验证：`bash ./verify.sh`（Ruff 通过，**240 passed**）；`python scripts/contract_snapshot.py` 一致；`python examples/equipment/verify.py`（派生副本 **288 passed**、快照一致、构建/校验和/解包直连通过）；`UV_CACHE_DIR=$(mktemp -d) python scripts/verify_derivation.py`（双模块/单模块 **224 passed**，解包直连通过）

## 评审问题与处置

| 编号 | 轴 | 等级 | 问题 | 处置 |
|---|---|---|---|---|
| S01 | Standards | 非阻塞 | async_sdk/sync_sdk 适配器存在重复代码形状 | 保留：两种提交路径的可读性优先，共享校验已集中在 `adapters/common.py` |
| S02 | Standards | 非阻塞 | `register_shared_resources` 的注解仍只表达单参数；`build_gateway` 返回 `object` | 已修：注解分别改为可变参数回调和 `EquipmentGateway` |
| S03 | Standards | 非阻塞 | 硬上限常量与配置校验在多处重复 | 已修：`blocking.py`、`query.py` 从 `policy.py` 引用硬上限；配置的字段级声明保留 |
| S04 | Standards | 非阻塞 | 有测试用固定 sleep 验证线程池上限 | 已修：`test_blocking_executor.py` 改用 Condition 等待；其余超时测试用可控事件与上下界 |
| S05 | Standards | 非阻塞 | 少量未被调用的辅助函数/属性 | 保留或作为内部调试便利，不影响公开契约 |
| F01 | Spec | 重要 | `QueryEquipmentGateway` 的同步查询源在事件循环线程中执行，慢查询会阻塞其他工具 | 已修：同步查询源改走 `CallRunner.run_blocking`；新增事件循环心跳测试 |
| F02 | Spec | 重要 | `CallRunner.budget(timeout_seconds=3600)` 可把总预算延长到策略之外 | 已修：预算作用域参数按 `ExecutionPolicy.timeout_seconds` 截断，仍只能缩短；新增回归测试 |
| F03 | Spec | 重要 | 关闭预算耗尽后 `AppResources.close()` → `gateway.close()` → `runner.aclose()` 可无限等待迟到线程 | 已修：新增 `CallRunner.finish_with(finalizer)`，活动调用存在时立即返回，最后一个真实调用结束后再延迟释放客户端；新增非阻塞延迟关闭测试 |
| F04 | Spec | 重要 | HTTP 4xx 仅凭状态码就判为 `DEPENDENCY_REJECTED / rejected` | 已修：状态码不再单独证明拒绝；只有业务协议 JSON `{"outcome":"rejected"}`（或 `rejected: true`）才返回 rejected，其余非 2xx 为 `DEPENDENCY_UNAVAILABLE / unknown`；测试已覆盖 |
| F05 | Spec | 缺测试 | 缺少同一资源共享额度与不同资源隔离的行为测试 | 已补：`test_capacity_is_shared_within_a_runner_and_isolated_between_resources` |
| F06 | Spec | 证据缺口 | Windows/Linux 实际停服等待窗口未实测 | 未能在 macOS 上执行；已补 `tests/test_shutdown_contract.py`（含 bash -n 与预算接线）及设计公式，留待目标平台实测 |

## 规格覆盖核对

- 默认模板仍只注册 `echo` / `sum_numbers`，默认快照 0.2.0 未变；公共能力只经 `app.extensions` 导出，根测试不导入示例。
- 新增 11 个 `MCP_*` 配置与 `FRAMEWORK_KEYS`、三份标准配置同步；共享 `SHARED_` 配置的显式声明、旧回调兼容与冲突检查通过。
- D03–D06：总预算、排队竞争、取消、阻塞完成后归还名额、HTTP 目标/头/响应大小/压缩解码、受控查询完整性、错误分类与执行状态均有实现和测试。
- D07–D08：`status` / `alarms` 契约、严格输入、四种数据源一致性、归属复核、local 模拟隔离、版本 1.2 快照通过。
- D09–D10：共享关闭预算、延迟释放、Linux/Windows 等待参数接线、独立派生验收、构建白名单与解包官方客户端直连均已验证。

## 说明

- 评审指出的平台实测缺口是本机环境限制，不是代码层面的未决阻塞项；不得将本记录解释为 Windows/Linux 已实测。
- 仓库既有 Windows 脚本与 README 为 CRLF；本次保持原行尾，`git diff --check` 对这些文件的既有 CRLF 行会给出字面 trailing-whitespace 提示，不改换行规范。
