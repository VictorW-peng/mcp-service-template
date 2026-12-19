# 评审记录

## 评审摘要

- 当前轮次　1 / 3（无追加轮次）
- 本次操作　首次评审（完整评审）
- 评审结论　**评审未通过**（适用版本：`feature/mcp-04-tool-results` @ `284a883`；比较基准 `main` @ `38204b2`）
- 未解决阻塞项　1（R01）；待复验 0
- 非阻塞建议　2（R03、R04）
- 必要验收　51 / 54 通过（T01–T50、T54 有测试、快照或实跑证据）；T51–T53 配套专项未验证（验收证据缺口 R02）；无明确取消项、无失败项
- 下一步　实施方修复 R01 并补协议回归，按 R02 补外部客户端解释器选项与 T51–T53 证据后交回复审（复审才计下一轮）

## 问题记录

| 编号 | 等级 | 状态 | 依据与触发条件 | 影响 | 验证方法 |
|---|---|---|---|---|---|
| R01 | P1 | 待修复 | `design.md:162` 要求「保留取消和原生协议异常」；`src/app/core/tools.py:95-110` 的 ServiceMCP 已专门原样抛出 `UrlElicitationRequiredError`，但 `_wrap_result_tool` 的 `except Exception`（`tools.py:185-186`、`200-201`）先把 result-enabled 工具抛出的该异常交给 `processor.classify`，变成 `ToolFailure(INTERNAL_ERROR, unknown)`。触发：任何启用 `result=` 的工具抛出 `UrlElicitationRequiredError`（例如 URL elicitation 流程）。未启用 result 的旧路径仍原样抛出，属新增包装引入的回归。 | 客户端收到 `isError=true` 的 `INTERNAL_ERROR`，拿不到 JSON-RPC `-32042` 与 elicitations 数据，URL elicitation 流程无法进行；协议级异常被误报为内部错误。 | 用官方客户端调用一个抛出 `UrlElicitationRequiredError` 的 result-enabled 工具，断言协议错误码 `-32042` 到达客户端而不是 `CallToolResult`；同一工具不启用 result 作对照。评审时临时脚本已复现：result 工具返回 `INTERNAL_ERROR`，未启用 result 的同构工具原样抛出 `UrlElicitationRequiredError`。 |
| R02 | 验收证据缺口 | 待补证据 | `design.md:270-272` 的 T51–T53 需要 1.30.0 服务端与 2.3.0 独立客户端实测；`design.md:294` 还要求在设备验证入口提供显式的外部客户端解释器选项（未指定时不查找兄弟仓库）。`examples/equipment/verify.py` 没有任何 CLI 参数或外部客户端探测，仓库也找不到 2.3.0 客户端专项实现或记录；`docs/results.md:152` 自己写明该项待验证。 | 跨版本协商、列举、空文本、错误元数据读取以及未知码/非法状态降级都没有通过证据；不能把锁定 SDK 1.30.0 的协议测试当作联合验收。 | 在设备验证入口增加显式外部客户端解释器参数；在 2.3.0 环境执行 T51–T53，记录两端源码、SDK、协商协议、服务名与定义版本、凭据正反例、调用次数、两种超时和 `_meta` 读取。 |
| R03 | P2 | 未处理（非阻塞） | `design.md:3` 仍写「本文描述待实施的设计」，`design.md:304` 仍写「当前尚未实施 MCP-04，未产生对应的协议或联合验收证据」，`design.md:116` 仍写 `app/tool_error` 待前置专项实测固化。 | 读者可能误以为本交付尚未实施；不影响代码与验收事实。 | 实施后同步设计文档状态即可，不要求复验。 |
| R04 | P2 | 未处理（非阻塞） | `design.md:189` 要求「快照版本断言同时核对实际装配值，不只传入字面量」，但 `examples/equipment/tests/equipment/test_protocol.py:171` 只把字面量 `"1.3"` 传给 `contract_snapshot(tools, "1.3")`，没有读取实际 Settings 的 `app_service_version` 与快照/三环境比较。 | 若 `verify.py` 写入或三环境定义版本漂移，快照断言仍按字面量通过，无法验证实际装配值。 | 在设备协议测试读取实际装配的 `app_service_version`，并与快照的 `definition_version`（三环境）比较。 |

## 评审历史

### 第 1 轮 · 首次评审

- 比较基准与交付版本　目标分支 `feature/mcp-04-tool-results`，共同祖先兼比较基准 `main` @ `38204b2`；实施提交 `35e077f`（spec/design）、`bbfe128`（实现）、`284a883`（自查修复）。`git diff 38204b2...HEAD` 为 65 个文件、+4344/−222；`git diff HEAD` 为空，`git status --short` 只有既有的未跟踪 `.scratch/mcp-05-access-control/`（非本任务，未纳入评审）。
- 检查范围与证据　完整读取 spec.md（116 行）、design.md（310 行）、相关 CONTEXT/ADR 与文档变更；沿 `create_app → assemble → ToolRegistry.tool → ServiceMCP.call_tool → ResultProcessor → 官方 FastMCP/SDK 序列化` 追踪成功、失败、限额、输出策略、阶段/状态分类、取消和日志清洗。实跑：`bash ./verify.sh`（Ruff 通过，**360 passed**，1 个既有 Nacos 依赖警告）；`.venv/bin/python examples/equipment/verify.py`（**415 passed**，设备快照一致，local 构建与解包客户端探测通过）；`UV_CACHE_DIR="$PWD/.runtime/review-uv-cache" .venv/bin/python scripts/verify_derivation.py`（双/单派生各 **344 passed**，解包验证通过，exit 0）；`.venv/bin/python scripts/contract_snapshot.py`（demo 0.2.0 快照一致）；`git diff --check 38204b2...HEAD` 无输出。
- 逐项核对验收矩阵：T01–T50、T54 可对应到自动化测试、快照或实跑证据；T51–T53 为配套专项，未验证（R02）。评审时另以临时脚本复现 R01：result-enabled 工具抛 `UrlElicitationRequiredError` 得到 `INTERNAL_ERROR`，未启用 result 的同构工具会原样抛出该异常；并在日志级别 DEBUG 下核对 SDK 载荷诊断已清洗、mcp lowlevel 日志被限级。
- 结论与依据　未解决阻塞项 R01（P1）违反 design 的「保留原生协议异常」；按 sdd-review 第 4 节取第 2 条，评审结论为**评审未通过**。另记 R02 验收证据缺口与 R03、R04 两条非阻塞建议。待实施方修复 R01、补证后按编号交回复审；本轮不自行启动下一轮。
