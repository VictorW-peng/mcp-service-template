# 评审记录

## 评审摘要

- 当前轮次　1 / 3（SDD 正式评审；实施阶段另有 1 次 code-review 双轴自查，已保留在评审历史，不计 SDD 轮次）
- 本次操作　首次评审（完整评审）；随后 Linux、Windows T31 证据核对（不计轮）
- 评审结论　**正式评审通过**（适用版本：`feature/mcp-03-business-integration` @ `3e1c758`；比较基准 `feature/mcp-02-tool-contract` @ `9cccb5b`）
- 未解决阻塞项　0
- 非阻塞建议　2（R02、R03）
- 必要验收　34 / 34 通过；无证据缺口、无明确取消项、无失败项、无待复验阻塞项（R01 已关闭）
- 下一步　本轮评审结束，无待修复项或待补证据；可进入交付/集成

## 问题记录

| 编号 | 等级 | 状态 | 依据与触发条件 | 影响 | 验证方法 |
|---|---|---|---|---|---|
| R01 | 验收证据缺口 | 已关闭 | `design.md:190`、`design.md:261`（T31）要求 Linux 与 Windows 各自验证正常、超过旧 4 秒窗口及超时场景。Linux 见「Linux T31 证据核对」；Windows 见「Windows T31 证据核对」（Windows 11 / build 26100，aarch64）。两平台均实测正常停服、越窗请求、晚结束线程、预算耗尽、ASGI 等待界、外层超时诊断和身份不符拒绝 | 证据已补齐，无剩余影响 | 已实测通过，无需复验 |
| R02 | P2 | 未处理（非阻塞） | `src/app/core/execution/blocking.py:41-56` 的 `_pending` 只在 `submit` 中增加、只在 `_run` 的 finally 中减少；排队中的 Future 被 `cancel()` 后 `_run` 不执行。可由 `CallRunner(policy, max_concurrency=10)` 且 `blocking_max_workers=2` 时超时触发（`src/app/core/execution/runner.py:449-452` 的 `future.cancel()` 返回 True 分支）；默认配置下 active 上限与 worker 数相等，设备示例路径不会形成排队，故不阻塞 | 该边界配置下 `BlockingExecutor.pending` 永久为 1，`wait_idle()` / `runner.aclose()` 无法完成 | 用 2 条阻塞工作占满 2 线程，第三条在 max_concurrency 许可下入池排队并超时，检查 `pending` 与 `aclose()`；修复时在 Future 的 done callback 里对已取消的排队项也归还 pending |
| R03 | P2 | 未处理（非阻塞） | `design.md:5` 仍写「文件清单、接口和验证步骤是计划，尚未实施」；`design.md:277` 仍写「正式评审人、评审结论、工时：待填。尚未进行 MCP-03 实施验收。」 | 读者可能误以为本交付尚未实施；不影响代码与验收事实 | 实施后同步设计文档状态即可，不要求复验 |

## 评审历史

### 第 1 轮 · 首次 SDD 完整评审

- 比较基准与交付版本　目标分支 `feature/mcp-02-tool-contract` @ `9cccb5b`（共同祖先 `9cccb5b`）；实施提交 `fdffd0e`、评审修复 `48455c5`、评审记录 `3e1c758`；开始与结束均 `git status --short` 干净、无未跟踪交付物。评审范围为 `git diff 9cccb5b...HEAD` 的 75 个文件（`fdffd0e` 后仅 `48455c5` 修复与 `3e1c758` 记录）；已对照 ChatGPT 分享中的 48 项确认决策、`spec.md`、`design.md`、`CONTEXT.md`、ADR 与验收测试。
- 检查范围与证据　完整阅读需求、spec、design、ADR、实现与测试；沿 `status` / `alarms` 的真实入口追到服务、适配器、资源与执行层：需求、设计、实现一致，未发现新的 P0/P1。实跑：`bash ./verify.sh`（Ruff 通过，**240 passed**，1 条既有 Nacos 依赖警告）；`.venv/bin/python scripts/contract_snapshot.py`（默认快照一致）；`.venv/bin/python examples/equipment/verify.py`（派生副本 **288 passed**，设备快照一致，local 构建、校验和、解包官方客户端直连通过）；`UV_CACHE_DIR=$(mktemp -d) .venv/bin/python scripts/verify_derivation.py`（**224 passed**，通用派生、构建与解包直连通过）；`git diff --check` 无失败，仅有 Windows 文件沿用 CRLF 的既有行尾提示。
- 结论与依据　无未解决阻塞项。前次实施阶段自查的 F01–F04 修复（同步查询走阻塞执行器、预算作用域只能缩短、`finish_with` 延迟关闭、HTTP 4xx 不凭状态码判拒绝）在 `48455c5` 已复核并带回归测试；F05 已补共享额度/资源隔离的 runner 级测试；F06 与设计 T31 同一项证据缺口仍然开放（R01）。按 sdd-review 第 4 节取第 3 条：**代码评审通过，验收待完成**，不能视为正式评审通过。

### 第 1 轮后 · Linux T31 证据核对（不计轮）

- 适用版本　同一交付版本 `3e1c758`（未改代码）。在用户提供的 Linux 虚拟机（Red Hat Enterprise Linux 9.3 Plow，aarch64，内核 `5.14.0-362.8.1.el9_3.aarch64`）的临时派生副本中，`bash ./install.sh` 后 `bash ./verify.sh` 实跑 **240 passed**。副本临时加入 `shutdown_probe` 模块和 `slow_async` / `late_blocking` 工具，经真实 `start.sh local` / `stop.sh` 入口做进程级实测；探针只在 VM 副本（`/home/aiappserver/mcp03-acceptance/root`），未进入仓库。
- 等待窗口　默认 `MCP_SHUTDOWN_TIMEOUT_SECONDS=15` 时 `start.sh` 写出的 `.runtime/<project>.wait-seconds` 为 **45**，并传 `--timeout-graceful-shutdown 15`；设为 2 秒时为 **19**（`ceil(x)+x+15`）。45 秒窗口大于旧 Linux 的 30 秒外层等待，且在预算内完整覆盖 15 秒业务关闭。

| 场景 | 结果 |
|---|---|
| 正常停服（默认 15 秒） | `stop.sh` **1.047s**、rc 0；就绪下线、PID 与 wait 记录清除 |
| 在途慢请求（默认 15 秒） | 5.5 秒的 `slow_async` 在发出 SIGTERM 后成功返回 `slept`，`stop.sh` **6.065s**、rc 0；跨过 4 秒窗口仍完成 |
| ASGI 等待界（默认 15 秒） | 60 秒预算的 `slow_async_long(30)` 在 stop 后 **16.113s** 被 uvicorn 以 `timeout graceful shutdown exceeded` 取消（日志命中），`stop.sh` rc 0、进程组消失；`slow_async_long_finished` 未出现 |
| 晚结束线程（默认 15 秒） | `late_blocking` 0.5 秒返回 `DEPENDENCY_TIMEOUT: 上游结果未知`，线程 5.5 秒后才结束；`stop.sh` **5.089s**、rc 0，`thread_finished` 在停服完成前出现（未提前释放名额） |
| 预算耗尽（15 秒默认值） | `late_blocking(120)` 调用 0.5 秒超时后停服：`stop.sh` **16.136s** 后 rc 0、进程组消失；不等待 120 秒，线程未结束即随进程退出 |
| 超时诊断（设为 2 秒，窗口 19 秒） | 挂起资源 close 使关停超过窗口：`stop.sh` **19.113s** 后 rc 1，stderr 为 `Process group still exists after 19 seconds; retained PID file for diagnosis.`，PID 记录保留；随后清理测试进程组 |
| 身份不符 | 将 PID 记录改成无关 sleep 进程：`stop.sh` rc 1、输出 `PID identity mismatch; refusing to signal process.`，该进程仍存活、真实服务仍 ready；恢复原 PID 后正常停服 1.043s、rc 0 |

- 结论　Linux 的 T31 场景通过：正常/超过旧窗口/线程晚结束/预算耗尽/ASGI 等待界/外层超时诊断/身份核验均符合 D09 与设计；未发现新的 P0/P1。当时 R01 由「Linux、Windows 未测」缩小为「仅 Windows 未测」，结论仍为**代码评审通过，验收待完成**。

### 第 1 轮后 · Windows T31 证据核对（不计轮）

- 适用版本　同一交付版本 `3e1c758`（未改代码）。用户提供的 Windows 测试机：Windows 11（10.0.26100），ARM64，主机名 WIN11ARM64。经 WinRM 在 `C:\mcp03-acceptance\root` 的临时派生副本中，`windows/install.ps1` 后 `windows/verify.ps1` 实跑：Windows 生命周期/清理契约 **25 passed**；pytest **239 passed, 1 skipped**（跳过项为 Linux 专项）。副本临时加入与 Linux 相同的 `shutdown_probe` 工具（`slow_async`、`slow_async_long`、`late_blocking`）和一个按环境变量启用的挂起 close 资源，经真实 `windows/start.ps1 local` / `windows/stop.ps1`（CTRL_BREAK → Job Object）入口做进程级实测；探针只在 VM 副本，未进入仓库。
- 等待窗口　启动记录 `shutdownSeconds=15`。按现有 `Get-ShutdownBudgets` 公式（`common.ps1`）：`InnerWaitMs = (ceil(15)+15+5)*1000 = 35000` 毫秒、`OuterWaitSeconds = ceil(15+15+15) = 45` 秒（原 4 秒内层窗口已解除）。实测 `stop.ps1` 总耗时含 Windows PowerShell 启动/`Get-CimInstance` 轮询约 4 秒固定成本；下方「停服耗时」是 `stop.ps1` 子进程总耗时。

| 场景 | 结果 |
|---|---|
| 正常停服（默认 15 秒） | `windows/stop.ps1` **4.986s**、rc 0；state 记录清除、就绪下线、无残留进程 |
| 在途慢请求（默认 15 秒） | 5.5 秒 `slow_async` 在发出停止后成功返回 `slept`，`stop.ps1` **6.306s**、rc 0；跨过旧 4 秒窗口仍完成 |
| 晚结束线程（默认 15 秒） | `late_blocking` 0.5 秒返回 `DEPENDENCY_TIMEOUT: 上游结果未知`，线程 5.5 秒后才结束；`stop.ps1` **5.528s**、rc 0，`thread_finished` 在停服完成前出现 |
| 预算耗尽（15 秒默认值） | `late_blocking(120)` 0.5 秒超时后停服：`stop.ps1` **20.968s** 后 rc 0（含约 4 秒 PowerShell 启动成本），state 清除、线程未结束即退出 |
| ASGI 等待界（默认 15 秒） | 60 秒预算的 `slow_async_long(30)` 被 uvicorn 以 `timeout graceful shutdown exceeded` 取消（日志命中），`stop.ps1` **19.843s**、rc 0、state 清除 |
| 外层超时诊断（设为 2 秒，窗口 19 秒） | 暂停 worker 模拟不响应：`stop.ps1` **23.167s** 后 rc 1，stderr 含 `Stop timed out after 19 seconds; identity record and logs retained. No unrelated process was terminated.`，state 保留；恢复 worker 后再次 stop rc 0、state 清除 |
| 身份不符 | 将 state.processId 改成无关 sleep 进程：`stop.ps1` rc 1、`Process identity mismatch; no process was changed.`，该进程仍存活、真实服务仍 ready；恢复原 state 后正常停服 3.867s、rc 0 |

- 结论　Windows 的 T31 场景通过（正常/越窗/晚线程/预算耗尽/ASGI 等待界/外层超时诊断/身份核验）；未发现新的 P0/P1。T31 的 Linux 与 Windows 证据均已补齐，**R01 关闭**；必要验收 34 / 34 通过，按 sdd-review 第 4 节第 4 条，评审结论改为**正式评审通过**。


### 第 0 轮 · 实施阶段 code-review 双轴自查（前次记录，保留，不计 SDD 轮次）

- 比较基准与交付版本　`9cccb5b` → 实施 `fdffd0e` → 评审修复 `48455c5`；Standards 与 Spec 两个独立子代理并行审查后修复并复验。原记录保存在 `git show 3e1c758:.scratch/mcp-03-business-integration/review.md`。
- 原结论：无硬性工程标准违规；F01–F04 已修复并有回归测试，F05 已补证据，F06（Windows/Linux 停服实测）当时未关闭；S01、S05 为非阻塞建议（S02–S04 已修）。该自查使用 code-review 命名，不构成本 skill 的正式 SDD 评审记录，故本轮按首次 SDD 评审处理。
- 原问题编号与处置（保留）：
  - F01 同步查询源在事件循环线程执行 → 已改走 `CallRunner.run_blocking`；F02 `budget(timeout_seconds=3600)` 可延长总预算 → 已按 `ExecutionPolicy.timeout_seconds` 截断；F03 关闭预算耗尽后可无限等待迟到线程 → 已加 `CallRunner.finish_with(finalizer)` 延迟释放；F04 HTTP 4xx 仅凭状态码判 `DEPENDENCY_REJECTED` → 已改为只认业务协议拒绝，其余非 2xx 为 `DEPENDENCY_UNAVAILABLE / unknown`；F05 共享额度与资源隔离测试 → 已补；F06 Windows/Linux 真实停服未实测 → 本轮 Linux 与 Windows 均已补（见 R01，已关闭）。
  - S01 重复适配器形状（保留）；S02 注解（已修）；S03 上限常量重复（已修）；S04 固定 sleep（已修）；S05 未调用辅助函数（保留）。

### 补充说明

- 「代码评审通过，验收待完成」只结束本轮代码评审；R01 补证后按证据核对处理，不自动进入下一轮评审。
- 之前 `review.md` 的「轮次：1 / 1」不是 SDD 模板的累计轮次；本轮按本 skill 的「没有正式评审记录时做首次完整评审」重新计数。若后续按累计代码评审口径计，累计不超过默认 3 轮上限。
- 2026-12-19 的 Linux 与 Windows T31 证据核对明确不计轮：只核对新增证据适用的版本、范围和结果，未重开已通过项，未修改实现。
- Windows T31 证据核对完成后，R01 关闭，按 sdd-review 第 4 节第 4 条结束评审为「正式评审通过」；R02、R03 仍为不要求修复的 P2。
