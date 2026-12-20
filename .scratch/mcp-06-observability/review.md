# 评审记录

## 评审摘要

- 当前轮次　2 / 3（无追加轮次）。
- 本次操作　第 2 轮增量复审（复验 R01–R04，只查修复差异与受影响回归路径）。保留文末实施方记录。
- 评审结论　**正式评审通过**（适用版本：`codex/mcp-06-observability@98ddcdf`，实现 `1a91869`；比较基准 `main@33a3b8e`）。
- 未解决阻塞项　0（R01–R04 已关闭）。
- 非阻塞建议　1 项 P2，R05 未处理（不要求修复或复验）。
- 必要验收　A 阶段 34 / 34 通过（T01–T32、T35–T36；T10、T14、T21、T23 本轮复验通过，其余沿用第 1 轮证据），无明确取消项。B 阶段 T34 服务端部分有证据。C 阶段 T33、T34 的真实 Agent 部分待联调，单列且不计入 A。Windows 仅静态核对，未验证原生执行。
- 下一步　本轮评审结束，无待修复项；C 阶段真实 Agent 联调另行跟踪。

## 问题记录

| 编号 | 等级 | 状态 | 依据与触发条件 | 影响 | 验证方法 |
|---|---|---|---|---|---|
| R01 | P1 | 已关闭（第 2 轮） | Q19、Q55、Q83，设计 §6.3，T21。[损失告警与关闭汇总](../../src/app/observability/audit.py#L75) 均使用 WARNING，受 [根日志级别](../../src/app/observability/logging.py#L144) 过滤。关闭指标并配置 ERROR，注入一次写入异常，内部 losses=1，标准输出和标准错误均为空。 | 运营人员无法发现审计记录已经丢失。队列满和单条写入失败均受影响。 | 在独立进程中分别用 INFO、ERROR，关闭指标，模拟写入失败和队列满。检查受控原因能限频输出、关闭汇总包含损失总数、业务成功且不重试。诊断应独立于故障队列。 |
| R02 | P1 | 已关闭（第 2 轮） | Q56，设计 §6.3，T23。[默认 JSON 输出](../../src/app/observability/audit.py#L30) 使用事件循环默认执行器，取消消费者无法停止已开始的写入。将排空设为 1 秒，仅让终态输出阻塞 3 秒，lifespan 在 1.003 秒退出，asyncio.run 在 3.001 秒才返回。 | 排空预算只能约束协程。关闭事件循环仍要等待阻塞的输出线程，持续阻塞可能耗尽脚本优雅停机预算。 | 用子进程和可释放的阻塞输出替身，等首次写入开始再关闭。验证整个进程能在关闭预算内退出，在途未知仅计一次，无重复写入或线程堆积。不能只测异步 Sink 或 lifespan 返回。 |
| R03 | P1 | 已关闭（第 2 轮） | Q16、Q48、Q53，设计 §5，T14。[动态授权](../../src/app/core/access/control.py#L70) 在等待决策前就设为 denied。[终态快照](../../src/app/core/tools.py#L237) 在取消时照录。用真实 MCP-05 入口在授权钩子等待时取消，钩子未返回决定，业务调用 0 次，实测 cancelled / not_sent，authorization_status 却是 denied。 | 审计将未取得决定的调用归为明确拒绝，误导权限排查。未发现业务越权执行。 | 用事件同步等待授权钩子进入后取消。验证取消继续传播、只有一条终态、阶段为 authorization、保留 not_sent，未决授权不得标为 denied 或 passed。对照真实拒绝、异常和放行分别为 denied、error、passed。 |
| R04 | P1 | 已关闭（第 2 轮） | Q14、Q69，设计 §5，T10。[旧工具适配](../../src/app/core/tools.py#L128) 在 SDK 校验前设为 execution，仅对 ValidationError 改回输入阶段。[Demo 的校验器](../../src/app/modules/demo/mcp.py#L20) 抛出 PublicToolError 时保留了错误阶段。 | 空文本和空数字列表都在业务前失败，却被审计为执行失败。同一工具缺参则正确记录 input_validation。 | 经 SDK 的 CallToolRequest handler 调用 echo 缺参、空字符串及 sum_numbers 空数组。三者都应只产生一条 failed / input_validation，保留原协议错误。另测真实业务异常仍归 execution，避免按错误文案猜测。 |
| R05 | P2 | 建议 | T29。[现有测试](../../tests/test_audit_delivery.py#L20) 分别覆盖满队列和输出故障。本轮另做的混合场景通过。 | 分开测试较难发现开始事件的失败被错算到终态的回归。 | 建议固化下方 T29 同批次用例，按事件类型分别断言成功、丢弃与失败数，并检查工具总数及在途值。 |

## 评审历史

### 第 1 轮 · 首次评审

- 比较基准与交付版本　2026-12-20，目标分支 main 与共同祖先均为 `33a3b8e`。检查 `git diff main...HEAD`、工作区及未跟踪文件。实施 `3d1b92a`，修正 `27fd3e7`，记录 `0ac7da6`。评审前工作区干净。
- 检查范围　对照 [规格](spec.md) Q1–Q89、[设计](design.md)、[议题](issues/)、项目契约、ADR 和 [实施证据](evidence-round-1.md)，追踪 ASGI 入口、SDK 最终校验、授权及结果快照、上下文隔离、指标、审计消费与关闭、双平台入口及制品。基线已包含 MCP-05 和设备定义 1.4，沿用 Demo 0.2.0。
- 结论与依据　R01–R04 均已用当前版本复现。默认套件通过，补充场景揭示损失不可见、关闭超预算及两种事实记录错误。R05 不阻塞交付。

#### 验收证据

- macOS，Python 3.13.6，MCP 1.30.0。沙箱限制临时回环监听，放行后重跑 `bash ./verify.sh`，Ruff 和 446 / 446 项通过。默认入口未运行 Nacos 专项。T02 双平台收集规则和 T36 脚本语义按静态检查计，不推断原生 Windows 已运行。
- T29 混合故障复核。开启 started，队列容量 2，第一次写入暂停，完成 10 次成功调用后释放并让首条写入失败。开始事件成功 1、队列满 8、写失败 1。终态成功 1、队列满 9。calls 与 histogram count 分别为 10，在途归零。关闭指标且运行级别为 ERROR 后重跑，内部损失 18 条，无可见告警或汇总，见 R01。
- T31 独立执行 `.venv/bin/python scripts/verify_observability.py`，finished、calls、histogram count 均为 10。
- T32 核对 `.runtime/mcp06-baseline` 的 59 个基线文件与 `33a3b8e` 一致，独立执行 `--stress 300 --baseline .runtime/mcp06-baseline`。本机 P95 从 4.467 ms 到 4.339 ms，差值 −0.128 ms，正常零丢失。慢写峰值 16，含预热丢失 186 条。单次样本仅供参考。
- T35–T36 当前版本重跑 `scripts/verify_derivation.py` 与 `examples/equipment/verify.py`，两个入口均成功。双模块、单模块、设备 1.4 快照、构建和解包探针通过。派生单模块 429 项通过，设备 504 项通过，各跳过 1 项开发仓库专用 CLI 测试，原因是开发验收脚本按白名单排除。macOS 复用现有虚拟环境，未重跑外部客户端探针。
- B 阶段复用实际 MCP-05 校验、授权、确认、回执及可控业务源证据。联合取消补充用例 T38 沿用 MCP-05 交接编号，不增加本矩阵分母。真实授权中断另见 R03。
- C 阶段已有 2.3.0 客户端探针证据。仍缺真实 Agent 运行时的模型及业务调用、派发前拒绝、响应丢失和确认回执联调。Nacos 恢复与联调按 Q79–Q81 单列在本期范围外。

### 第 2 轮 · 增量复审（R01–R04 复验）

- 比较基准与交付版本　2026-12-20。比较基准沿用 `main@33a3b8e`，上轮交付 `0ac7da6` → 本轮 `98ddcdf`（代码修复 `1a91869`，本提交仅记录与证据）。`git diff 0ac7da6..HEAD` 为 10 个文件、+417/−36；`git diff --check` 无输出，评审前工作区干净。本轮只查未解决阻塞项、修复差异和受影响回归路径，不重开已通过项。
- 对照讨论　读取用户给出的 ChatGPT 共享讨论《设计 MCP 第 6 项任务方案》：Q1–Q89 的确认结果与 [spec.md](spec.md) 一致，末尾第 1 轮 `$sdd-review` 的 4 项阻塞结论与 [review.md](review.md) 记录一致，没有新增需求或用户决定。
- 检查范围与证据　逐项复核：
  - R01　[logging.py](../../src/app/observability/logging.py#L152) 新增独立 `app.runtime.audit` 诊断 Logger（`propagate=False`、WARNING、`_RuntimeHandler(diagnostic=True)` 写 stderr，不受根级别过滤）；[audit.py](../../src/app/observability/audit.py#L100) 的损失告警、消费者失败和[关闭汇总](../../src/app/observability/audit.py#L179) 改走该通道，[flush_diagnostics](../../src/app/observability/logging.py#L156) 有界等待 50 ms。新回归 [test_audit_process.py:40](../../tests/test_audit_process.py#L40) 参数化 INFO/ERROR；评审独立子进程复跑（关闭指标、队列容量 1、失败 Sink）在两种级别均得到 6 次业务成功、losses=6、Sink 只收到 2 个不同 request_id（未重试），输出各含 1 条 `audit_loss queue_full`、1 条 `audit_loss sink_error` 和 1 条 `audit_close pending=0 in_flight_unknown=0 losses_total=6`，无 `private-marker`。告警受 30 秒限频，关闭汇总包含累计损失总数；[docs/observability.md](../../docs/observability.md) 已同步 stderr 通道说明。
  - R02　[JsonLogAuditSink](../../src/app/observability/audit.py#L24) 改为每 Sink 一个守护 `audit-stdout` 写线程（`Queue(maxsize=2)` + `concurrent.futures.Future` + `asyncio.wrap_future`），[close](../../src/app/observability/audit.py#L160) 取消消费者后 `stop()`，在途超时只计一次 `in_flight_unknown`；[_write_line](../../src/app/observability/logging.py#L97) 对真实 stdout/stderr 使用 `os.write` 和 `_stdout_lock`，`_AuditHandler.handle` 不再取 Handler 锁，避免 `logging.shutdown` 被阻塞写线程拖住。新回归 [test_audit_process.py:78](../../tests/test_audit_process.py#L78) 通过；评审独立子进程把 `sys.stdout` 换成永不放行的阻塞替身：首条 tool.finished 写入阻塞后退出 lifespan，从开始到 lifespan 退出 1.012 s，整个子进程 1.42 s 退出（exit 0），losses=4、unconfirmed=1、只写 1 次，输出 `audit_close pending=3 in_flight_unknown=1 losses_total=4`；新回归另断言阻塞期 `audit-stdout` 线程恒为 1、放行后归 0。
  - R03　[AccessControl.authorize](../../src/app/core/access/control.py#L64) 只在 scope 不满足或真实拒绝时置 denied，钩子异常置 error，放行后置 passed；取消于钩子等待时保持 `not_evaluated`。[test_access_execution.py:331](../../tests/test_access_execution.py#331) 与评审复跑：取消继续传播、仅一条终态、`cancelled / not_sent`、`failure_stage=authorization`、`authentication_status=passed`、`authorization_status=not_evaluated`、无 error_code，业务调用 0 次。对照 scope 拒绝、决策拒绝、钩子异常、放行为 `denied / denied / error / passed`，业务 1 次（新测试 [test_access_execution.py:361](../../tests/test_access_execution.py#L361)）。
  - R04　[ServiceMCP._call_legacy_tool](../../src/app/core/tools.py#L123) 进入 SDK 前按已知工具置 `input_validation`（未知名 `tool_lookup`）；[ToolRegistry._wrap_legacy_tool](../../src/app/core/tools.py#L306) 在 SDK 校验通过并实际调用业务包装函数后才置 `execution`，返回后置 `protocol`。新回归 [test_demo.py:137](../../tests/test_demo.py#L137) 与评审经官方客户端复跑：echo 缺参、echo 空文本、sum_numbers 空数组均为单条 `failed / input_validation`，原协议错误保留；真实业务异常仍为 `execution`，业务只调用 1 次。
  - 回归　`bash ./verify.sh` Ruff 通过、**451 passed**；`bash ./verify.sh --all` **471 passed**（1 条既有 Nacos 依赖 warning）；`.venv/bin/python scripts/verify_observability.py`：`{"stage": "protocol", "sdk": "1.30.0", "finished": 10, "calls": 10, "histogram": 10}`，exit 0；`scripts/verify_derivation.py` 双/单派生各 **433 passed, 1 skipped**；`examples/equipment/verify.py --external-client-python ../agent-service-template/backend/.venv/bin/python`：**508 passed, 1 skipped**，1.4 快照、构建、解包与 2.3.0 外部客户端探针通过。`verify.sh` 新增 5 个回归（446 → 451）。
- 结论与依据　R01–R04 均复验通过，已关闭；未发现本轮修复引入 P0/P1 回归。R05 仍为非阻塞建议。必要验收 A 阶段 34 / 34 通过：T10、T14、T21、T23 本轮经复验路径通过，其余 30 项沿用第 1 轮证据；B 阶段 T34 服务端部分沿用第 1 轮证据；C 阶段 T33/T34 的真实 Agent 联调、Windows 原生执行仍按第 1 轮口径单列，不计入 A。按 sdd-review 第 4 节第 4 条，**正式评审通过**；本轮评审结束。

## 实施方自查原文

### MCP-06 实施评审

基线为 origin/main 的 33a3b8e。对 `git diff 33a3b8e...3d1b92a` 分别进行规范和规格审查。以下记录首次审查的问题与后续修正。证据见[验收记录](evidence-round-1.md)。

#### Standards

| 优先级 | 首次审查发现 | 修正与复验 |
|---|---|---|
| 高 | tools.py 中无 access 的结果工具在执行中取消时错误声称 not_sent，违反 docs/structure.md 对发送证据的定义 | 进入业务设 unknown，执行证据随后覆盖。新增取消回归通过 |
| 中 | 旧工具遇到 CapabilityUnavailableError 后没有保留 not_sent | 标注 dependency 并保留执行状态。与上一项在同一回归中核对 |
| 建议 | 调度层从 asdict 删除若干字段，访问快照新增字段可能越界 | AccessFacts.audit_fields 显式列出允许进入审计的字段 |

#### Spec

| 优先级 | 首次审查发现 | 修正与复验 |
|---|---|---|
| 高 | Q55–56，标准输出阻塞时损失告警可能阻塞事件循环，关闭汇总混算历史损失 | 运行日志独立有界缓冲，关闭分列 pending、in_flight_unknown 和累计损失。满队列与超时测试通过 |
| 高 | Q60，装配接受同步 write | 校验协程方法和单事件签名。同步及错误签名均拒绝 |
| 中 | Q34、Q39，框架命名日志未清洗消息与异常链 | 框架诊断使用固定码和有限字段，DEBUG 标记扫描通过 |
| 中 | 设计 §5–6，403 原因推断过宽，安全事件无限入队 | 依据锁定 SDK 的固定拒绝响应和状态分类，未知归 other。逐类别每秒最多 10 条，15 次拒绝保留全量指标 |
| 中 | 设计 §6，argparse 回显非法选项值 | 使用固定错误文案，异常参数和非法整数测试通过 |

规范共 3 项，最高风险为取消时错误声明未发送。规格共 5 项，最高风险为同步阻塞和错误输出接口。上述问题均已处理。原生 Windows 与完整 Agent 验收另列。

## 实施方修复交付 · 第 1 轮后（第 2 轮已复验）

- 修复提交　`1a91869`。第 1 轮 R01–R04 已逐项修复并补充回归，状态改为待复验；验证细节见 [第 1 轮问题修复证据](evidence-round-2.md)。
- R01　审计损失告警与关闭汇总改走独立 `app.runtime.audit` 诊断通道（stderr），不受 `OBSERVABILITY_LOG_LEVEL` 过滤；INFO/ERROR 独立子进程回归覆盖写入失败与队列满。
- R02　默认 JSON Sink 改为一个守护写线程，不再使用事件循环默认执行器；关闭超时后 `in_flight_unknown` 只计一次，阻塞输出下解释器可在关闭预算内退出；子进程回归覆盖。
- R03　授权状态只在取得实际决定后写入；取消于授权钩子等待时保留 `not_evaluated`，阶段 `authorization`、执行状态 `not_sent`。
- R04　旧工具在 SDK 校验通过并实际进入包装函数后才置 `execution`；校验器抛 `PublicToolError` 归 `input_validation`，真实业务异常仍归 `execution`。
- 验证　`bash ./verify.sh` Ruff 通过、451 passed；`bash ./verify.sh --all` 471 passed；`scripts/verify_observability.py` 通过；`scripts/verify_derivation.py` 双/单派生各 433 passed、1 skipped；设备 verify 508 passed、1 skipped 且 2.3.0 外部客户端探针通过。
