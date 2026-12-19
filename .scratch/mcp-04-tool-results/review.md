# 评审记录

## 评审摘要

- 当前轮次　2 / 3（无追加轮次）
- 本次操作　增量复审（第 2 轮）
- 评审结论　**正式评审通过**（适用版本：`feature/mcp-04-tool-results` @ `d87fa39`；比较基准 `main` @ `38204b2`）
- 未解决阻塞项　0
- 非阻塞建议　0 未处理（R03、R04 已处理）
- 必要验收　54 / 54 通过（T01–T50、T54 沿用第 1 轮证据；T51–T53 外部客户端专项本轮通过）；无证据缺口、无明确取消项、无失败项
- 下一步　本轮评审结束，无待修复项或待补证据；可进入交付/集成

## 问题记录

| 编号 | 等级 | 状态 | 依据与触发条件 | 影响 | 验证方法 |
|---|---|---|---|---|---|
| R01 | P1 | 已关闭（第 2 轮） | `design.md:162` 要求「保留取消和原生协议异常」；`src/app/core/tools.py:95-110` 的 ServiceMCP 已专门原样抛出 `UrlElicitationRequiredError`，但 `_wrap_result_tool` 的 `except Exception`（`tools.py:185-186`、`200-201`）先把 result-enabled 工具抛出的该异常交给 `processor.classify`，变成 `ToolFailure(INTERNAL_ERROR, unknown)`。触发：任何启用 `result=` 的工具抛出 `UrlElicitationRequiredError`（例如 URL elicitation 流程）。未启用 result 的旧路径仍原样抛出，属新增包装引入的回归。 | 客户端收到 `isError=true` 的 `INTERNAL_ERROR`，拿不到 JSON-RPC `-32042` 与 elicitations 数据，URL elicitation 流程无法进行；协议级异常被误报为内部错误。 | 用官方客户端调用一个抛出 `UrlElicitationRequiredError` 的 result-enabled 工具，断言协议错误码 `-32042` 到达客户端而不是 `CallToolResult`；同一工具不启用 result 作对照。评审时临时脚本已复现：result 工具返回 `INTERNAL_ERROR`，未启用 result 的同构工具原样抛出 `UrlElicitationRequiredError`。 |
| R02 | 验收证据缺口 | 已关闭（第 2 轮） | `design.md:270-272` 的 T51–T53 需要 1.30.0 服务端与 2.3.0 独立客户端实测；`design.md:294` 还要求在设备验证入口提供显式的外部客户端解释器选项（未指定时不查找兄弟仓库）。`examples/equipment/verify.py` 没有任何 CLI 参数或外部客户端探测，仓库也找不到 2.3.0 客户端专项实现或记录；`docs/results.md:152` 自己写明该项待验证。 | 跨版本协商、列举、空文本、错误元数据读取以及未知码/非法状态降级都没有通过证据；不能把锁定 SDK 1.30.0 的协议测试当作联合验收。 | 在设备验证入口增加显式外部客户端解释器参数；在 2.3.0 环境执行 T51–T53，记录两端源码、SDK、协商协议、服务名与定义版本、凭据正反例、调用次数、两种超时和 `_meta` 读取。 |
| R03 | P2 | 已处理（非阻塞，第 2 轮） | `design.md:3` 仍写「本文描述待实施的设计」，`design.md:304` 仍写「当前尚未实施 MCP-04，未产生对应的协议或联合验收证据」，`design.md:116` 仍写 `app/tool_error` 待前置专项实测固化。 | 读者可能误以为本交付尚未实施；不影响代码与验收事实。 | 实施后同步设计文档状态即可，不要求复验。 |
| R04 | P2 | 已处理（非阻塞，第 2 轮） | `design.md:189` 要求「快照版本断言同时核对实际装配值，不只传入字面量」，但 `examples/equipment/tests/equipment/test_protocol.py:171` 只把字面量 `"1.3"` 传给 `contract_snapshot(tools, "1.3")`，没有读取实际 Settings 的 `app_service_version` 与快照/三环境比较。 | 若 `verify.py` 写入或三环境定义版本漂移，快照断言仍按字面量通过，无法验证实际装配值。 | 在设备协议测试读取实际装配的 `app_service_version`，并与快照的 `definition_version`（三环境）比较。 |

## 评审历史

### 第 1 轮 · 首次评审

- 比较基准与交付版本　目标分支 `feature/mcp-04-tool-results`，共同祖先兼比较基准 `main` @ `38204b2`；实施提交 `35e077f`（spec/design）、`bbfe128`（实现）、`284a883`（自查修复）。`git diff 38204b2...HEAD` 为 65 个文件、+4344/−222；`git diff HEAD` 为空，`git status --short` 只有既有的未跟踪 `.scratch/mcp-05-access-control/`（非本任务，未纳入评审）。
- 检查范围与证据　完整读取 spec.md（116 行）、design.md（310 行）、相关 CONTEXT/ADR 与文档变更；沿 `create_app → assemble → ToolRegistry.tool → ServiceMCP.call_tool → ResultProcessor → 官方 FastMCP/SDK 序列化` 追踪成功、失败、限额、输出策略、阶段/状态分类、取消和日志清洗。实跑：`bash ./verify.sh`（Ruff 通过，**360 passed**，1 个既有 Nacos 依赖警告）；`.venv/bin/python examples/equipment/verify.py`（**415 passed**，设备快照一致，local 构建与解包客户端探测通过）；`UV_CACHE_DIR="$PWD/.runtime/review-uv-cache" .venv/bin/python scripts/verify_derivation.py`（双/单派生各 **344 passed**，解包验证通过，exit 0）；`.venv/bin/python scripts/contract_snapshot.py`（demo 0.2.0 快照一致）；`git diff --check 38204b2...HEAD` 无输出。
- 逐项核对验收矩阵：T01–T50、T54 可对应到自动化测试、快照或实跑证据；T51–T53 为配套专项，未验证（R02）。评审时另以临时脚本复现 R01：result-enabled 工具抛 `UrlElicitationRequiredError` 得到 `INTERNAL_ERROR`，未启用 result 的同构工具会原样抛出该异常；并在日志级别 DEBUG 下核对 SDK 载荷诊断已清洗、mcp lowlevel 日志被限级。
- 结论与依据　未解决阻塞项 R01（P1）违反 design 的「保留原生协议异常」；按 sdd-review 第 4 节取第 2 条，评审结论为**评审未通过**。另记 R02 验收证据缺口与 R03、R04 两条非阻塞建议。待实施方修复 R01、补证后按编号交回复审；本轮不自行启动下一轮。

### 第 2 轮 · 增量复审（R01 修复，T51–T53 补证，R03/R04 处理）

- 比较基准与交付版本　比较基准沿用 `main` @ `38204b2`；上轮实施版本 `284a883` → 本轮 `d87fa39`。新增 `f374c30`（R01 修复、外部客户端入口与补证、R03/R04）、`6890e52`（外部证据计数改为客户端观察）、`d87fa39`（证据 request_id 同步）。`git diff 284a883..HEAD` 为 11 个文件、+891/−12；`git diff HEAD` 为空，`git status --short` 仍只有既有的未跟踪 `.scratch/mcp-05-access-control/`（非本任务）。本轮为增量复审，只查修复差异和受影响的回归路径，不重开已通过项。
- 检查范围与证据　逐项复核：
  - R01　`src/app/core/tools.py:185-187`、`202-204` 在两个包装器的 `except Exception` 前新增 `except UrlElicitationRequiredError: raise`；`tests/test_result_protocol.py:235` 用官方客户端分别调用 result-enabled 与 legacy 工具，断言 `McpError.error.code == URL_ELICITATION_REQUIRED == -32042` 且 `elicitations` 数据完整。`bash ./verify.sh`：**361 passed**（含新增测试；Ruff 通过，1 个既有 Nacos 依赖警告）。
  - R02　`examples/equipment/verify.py` 新增显式 `--external-client-python`（未指定仅打印跳过，不自动查找）与 `examples/equipment/external_client_probe.py`；证据见 [evidence-external-client.md](evidence-external-client.md) 与 `.json`。本轮以 `../agent-service-template/backend/.venv/bin/python` 实跑：`examples/equipment/verify.py --external-client-python ...` 通过，**417 passed**，设备快照、build、unpacked probe 与外部客户端 T51–T53 均通过。外部环境：agent-service-template @ `8bd1b3d35bc1963d1a946ad2e56850527ade7a83`、Python 3.13.6、mcp 2.3.0、httpx2 2.18.0、pydantic 2.14.4；协商协议 2025-11-25。standard `client_call_counts={status:1,alarms:4}`，faults 四个故障各 1，timeouts `alarms:2`；依赖超时 8.03s（DEPENDENCY_TIMEOUT/unknown），客户端先超时 1.0s（TimeoutError，随后会话仍可用）；无凭据/错凭据 401；T52 的 `_meta` 四键完整；T53 四种畸形结果均未归为成功。本轮另跑 `scripts/verify_derivation.py`：双/单派生各 **345 passed**，解包验证通过；`scripts/contract_snapshot.py` 仍一致。
  - R03　`design.md:3`、`:116`、`:301`、`:304` 已改为「已经实施/已核对」的状态；R04　`examples/equipment/tests/equipment/test_protocol.py:194` 新增断言，用 `build_settings()` 读 `.env.local` 后比较实际 `app.state.settings.app_service_version == snapshot["definition_version"] == "1.3"`，并遍历 `standard_files(ROOT)` 的三环境；`test_all_sources...` 改为传实际 `app.state.settings.app_service_version`。
- 结论与依据　R01 经回归测试复核通过；R02 的 T51–T53 证据及设计要求的显式外部客户端入口补齐；R03、R04 已处理；未发现新增 P0/P1。必要验收 54 / 54 通过（T01–T50、T54 沿用第 1 轮证据，T51–T53 本轮通过）。按 sdd-review 第 4 节取第 4 条，**正式评审通过**，本轮评审结束。
