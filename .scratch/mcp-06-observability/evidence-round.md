# MCP-06 验收与修复证据

本文件汇总 MCP-06 首次交付验收、第 1 轮问题修复、R06/R07 修复及 R08 修复的实施证据。评审轮次与结论见 [review.md](review.md)；各节保留对应轮次的原始记录与数值。

## 首次交付验收

2026-12-20，macOS，Python 3.13.6，服务端 MCP 1.30.0。基线 33a3b8e，首次实施 3d1b92a，复审修正 27fd3e7。最终执行 `bash ./verify.sh`，Ruff 和 446 项测试全部通过。ty 1.5.0 对 src/app 的类型检查通过。Demo 0.2.0，设备定义 1.4。未更改依赖和 SDK 版本。

### A · 固定地址服务

| 验收 | 证据 |
|---|---|
| T01–T03 | 单独复核已有任务 00。三份标准文件两个注册开关均为 false。默认 pytest 在收集前排除 tests/nacos，验证进程禁止 v2.nacos 导入与客户端创建。双平台入口静态核对，未运行注册专项 |
| T04–T15 | [协议与调用](../../tests/test_observability.py)使用官方 v1、回环端点和直接调用，覆盖同 Run 10 次及混合 20 次，非法字段、下游双开关、SDK 末端校验、未知工具、列表截断、超限和并发取消 |
| T16–T20 | [授权测试](../../tests/test_access_protocol.py)和[审计测试](../../tests/test_audit_delivery.py)覆盖拒绝、确认、HMAC 分域与换钥、凭据和异常标记。JSON 审计独立于运行日志 |
| T21–T30 | 关闭超时样例 10 次成功，8 条队列满、1 条关闭丢弃、1 条在途未知。另测异步消费者恢复、启动失败、错误接口、故障采集器、5 ms 桶边界、私有注册表和资源状态 |
| T31 | `.venv/bin/python scripts/verify_observability.py` 的真实回环窗口为 5 成功、2 失败、1 拒绝、1 超时、1 未知。finished、calls 增量和 histogram count 增量均 10，ID 逐次核对通过，在途归零，敏感标记扫描通过 |
| T32 | 从 33a3b8e 导出 src、template.json、pyproject.toml 和三份标准配置。执行 `.venv/bin/python scripts/verify_observability.py --stress 300 --baseline .runtime/mcp06-baseline`。同机预热 20 次，基线 P95 3.853 ms，改造后 4.384 ms，增加 0.531 ms。正常队列零丢失。慢写 10 ms、队列 16 条、峰值采样 16，含预热丢弃 196 条，对账通过。仅为本机样本 |
| T35–T36 | 首次实施运行 `scripts/verify_derivation.py`，临时双模块及单模块各通过 423 项。设备 `examples/equipment/verify.py --external-client-python ../agent-service-template/backend/.venv/bin/python` 通过 498 项、四工具快照、构建、解包及 2.3.0 外部探针。白名单排除过程文档、测试与独立验收脚本。macOS 派生验证复用虚拟环境，未在 Windows 新装或运行脚本 |

### B · 真实 MCP-05 代码与可控业务源

- T17、T34 使用实际签名校验、授权与确认消费，使用测试签发器、可变权限表与回执提供器。撤权、拒绝确认、冲突、未知结果、防重放与跨主体查询均有断言。没有连接生产身份系统。
- 与 MCP-05 T64 的联合验收沿用其交接编号 T38。引用会话设计表截止 T36，本条作为补充验收。执行 `.venv/bin/python -m pytest -q tests/test_access_execution.py -k cancel_preserves_dispatch_facts`，四项通过。排队取消得到 cancelled/not_sent，已派发得到 unknown/unknown，已确认完成得到 cancelled/completed。阻塞迟到分支保留 unknown，重放被拒绝，回执独立返回 completed，主体和操作引用一致。每次一个终态，无重复写入。

### C · Agent 对接范围

使用 Agent 虚拟环境中的官方 2.3.0 客户端，通过临时回环端点对同一 Run 并发发起 10 个带 meta 的 probe 调用。10 个公开请求 ID 与调用标识逐一对应。仅验证 SDK 互通。T33 和 T34 中真实 Agent 运行时、派发前拒绝、网络断开与确认流程尚未联调。未改 Agent 工程，未接入 Nacos。

## 第 1 轮问题修复（R01–R04）

2026-12-20，macOS，Python 3.13.6，MCP 1.30.0。第 1 轮评审适用 `codex/mcp-06-observability@0ac7da6`；本轮修复提交 `1a91869`。按第 1 轮 R01–R04 逐项修复并补回归，交第 2 轮增量复审。未变更依赖、锁文件、工具快照或配置键。

### R01　损失告警与关闭汇总不可见

- 修复：在 [logging.py](../../src/app/observability/logging.py#L152) 新增独立 `app.runtime.audit` 诊断 Logger（`propagate=False`、WARNING 级）和 `_RuntimeHandler(diagnostic=True)`（[114 行](../../src/app/observability/logging.py#L114)）；诊断由其自身的有界缓冲线程写 stderr，不走运行日志的根级别过滤，也不进入故障审计队列。`flush_diagnostics()`（[156 行](../../src/app/observability/logging.py#L156)）在关闭汇总后最多等待 50 ms。`_loss` 的限频告警、消费者失败和 [close() 的汇总](../../src/app/observability/audit.py#L160) 均改用该通道（[100 行](../../src/app/observability/audit.py#L100)、[147 行](../../src/app/observability/audit.py#L147)、[180 行](../../src/app/observability/audit.py#L180)）。[observability.md](../../docs/observability.md#L15) 已说明 stderr 独立诊断通道。
- 回归：[`test_losses_visible_without_metrics`](../../tests/test_audit_process.py#L40) 以 INFO、ERROR 参数化，在 `-I` 独立子进程运行。关闭指标、队列容量 1；首条写入挂起后释放并抛出 RuntimeError，期间再完成 5 次成功调用。断言 6 次业务调用均成功；Sink 只收到 2 个不同 request_id（未重试）；`audit.losses == 6`；输出各含 1 条 `audit_loss queue_full`、1 条 `audit_loss sink_error` 和 1 条 `audit_close pending=0 in_flight_unknown=0 losses_total=6`，且不含 `private-marker`。
- 对照：`0ac7da6` 上同一回归的 ERROR 参数失败（无可见诊断），INFO 参数通过；`1a91869` 上 INFO、ERROR 均通过。

### R02　阻塞的 JSON 输出拖住解释器退出

- 修复：[JsonLogAuditSink](../../src/app/observability/audit.py#L24) 改为每个 Sink 一个名为 `audit-stdout` 的守护写线程，加 `Queue(maxsize=2)` 与 `concurrent.futures.Future`，经 `asyncio.wrap_future` 等待，不再使用事件循环默认执行器。[close()](../../src/app/observability/audit.py#L160) 超时取消消费协程后将在途写入记为一次 `in_flight_unknown`，再发 `None` 哨兵并停止 Sink。
- [logging.py](../../src/app/observability/logging.py#L97) 对真实的 `sys.__stdout__` / `sys.__stderr__` 使用 `os.write`，避免在写线程里持有 `TextIOWrapper` 的锁而被解释器最终刷新拖住；`_stdout_lock` 串行化写入。[`_AuditHandler.handle`](../../src/app/observability/logging.py#L165) 不再持有 Handler 锁，因为 `logging.shutdown()` 会逐个获取该锁。
- 回归：[`test_blocked_json_output_does_not_hold_interpreter_open`](../../tests/test_audit_process.py#L78) 在独立子进程把 `sys.stdout` 换成可释放的阻塞替身，让首条 `tool.finished` 输出阻塞，读到进入标志后才退出 lifespan（排空 1 秒）。断言关闭段在 2.5 秒内完成（从关闭前的时间戳到 `closed`）、`writes == 1`、`losses == 4`、`unconfirmed == 1`、`audit_write_failures_total{reason="in_flight_unknown"} == 1`、`audit_close pending=3 in_flight_unknown=1 losses_total=4`。阻塞期间及 3 次排队调用后 `audit-stdout` 线程始终为 1；释放后线程归 0，没有重复写入或线程堆积。
- 对照：`0ac7da6` 上同一回归失败（解释器等阻塞写线程）；`1a91869` 上通过。

### R03　取消时把未决授权标成 denied

- 修复：[AccessControl.authorize](../../src/app/core/access/control.py#L64) 不再在等待决策前预设 `authorization="denied"`；只在 scope 不满足或真实拒绝时置 `denied`（[73 行](../../src/app/core/access/control.py#L73)、[90 行](../../src/app/core/access/control.py#L90)），钩子异常置 `error`（[85 行](../../src/app/core/access/control.py#L85)），放行后才置 `passed`（[92 行](../../src/app/core/access/control.py#L92)）。取消发生在钩子等待期间时保留 `not_evaluated`，阶段为 `authorization`，执行证据仍为 `not_sent`。
- 回归：[`test_cancel_async_authorization_before_sync_execution`](../../tests/test_access_execution.py#L331) 以 Event 等授权钩子进入后取消任务；断言取消继续传播、Sink 仅一条终态（`cancelled` / `not_sent`）、`failure_stage == authorization`、`authentication_status == passed`、`authorization_status == not_evaluated`、无错误码，业务调用 0 次。新增 [`test_authorization_outcome_reflects_the_actual_decision`](../../tests/test_access_execution.py#L361) 对照 scope 拒绝、决策拒绝、钩子异常和放行为 denied、denied、error、passed。
- 对照：`0ac7da6` 上取消用例报 `authorization_status` 为 `denied`；`1a91869` 上通过。

### R04　校验器抛 PublicToolError 时失败阶段错记为 execution

- 修复：[ServiceMCP._call_legacy_tool](../../src/app/core/tools.py#L123) 在调用 SDK 前设置已知工具的 `input_validation`（未知名 `tool_lookup`），[129 行](../../src/app/core/tools.py#L129)；[`_wrap_legacy_tool`](../../src/app/core/tools.py#L306) 只在 SDK 校验通过并实际调用工具函数后才置 `execution`（[312 行](../../src/app/core/tools.py#L312)），返回后置 `protocol`（[316 行](../../src/app/core/tools.py#L316)）。阶段由调用边界决定，不按错误文案猜测。
- 回归：[`test_legacy_validation_and_execution_have_distinct_audit_stages`](../../tests/test_demo.py#L137) 经官方客户端（SDK 的 CallToolRequest handler）调用 echo 缺参、echo 空文本、sum_numbers 空数组及真实业务异常。前三个均只产生一条 `failed / input_validation`，保留原公共协议文案；真实业务异常归 `execution`，业务只被调用一次。
- 对照：`0ac7da6` 上校验器抛 PublicToolError 的两个用例阶段为 execution；`1a91869` 上通过。

### 其它验证

- `bash ./verify.sh`：Ruff 通过，**451 passed**（第 1 轮 446 项 + 5 个新增回归），exit 0。
- `bash ./verify.sh --all`：**471 passed**，1 条既有 warning，exit 0。
- `.venv/bin/python scripts/verify_observability.py`：`{"stage": "protocol", "sdk": "1.30.0", "finished": 10, "calls": 10, "histogram": 10}`，exit 0。
- `UV_CACHE_DIR=.runtime/uv-cache .venv/bin/python scripts/verify_derivation.py`：双模块、单模块派生各 **433 passed, 1 skipped**；快照、构建、解包探针通过。
- `.venv/bin/python examples/equipment/verify.py --external-client-python ../agent-service-template/backend/.venv/bin/python`：**508 passed, 1 skipped**；设备 1.4 快照、解包与 2.3.0 外部客户端探针通过。
- 红绿对照：在 `0ac7da6` 的临时 worktree 上放入新回归，得到 4 failed / 1 passed（INFO 参数在旧版本通过）；应用 `1a91869` 后通过。原始日志在 `.runtime/mcp06-r2-*.log`（未入版本控制）。`git diff --check` 无输出。

## R06、R07 修复

2026-12-20，macOS，Python 3.13.6，MCP 1.30.0。基线为 `main@f101f22`，修复分支为 `codex/mcp-06-r06-r07`。以下为实施方自测，未增加正式评审轮次。

### R06 · T09

- 修复前，官方客户端收到响应后，工具创建的子任务仍可调用 `build_result_meta` 读取原请求 ID。异常退出后，复制的结果调用状态也未失效。
- `192580f` 在[请求上下文](../../src/app/core/request_context.py)和[结果处理器](../../src/app/core/results/processor.py)中使用可撤销的共享绑定。退出时清空本层绑定并恢复外层。HTTP 与工具标识各自按原有作用域失效。
- [协议回归](../../tests/test_access_protocol.py#L428)通过官方客户端并发调用 3 次。每次调用内的结果、访问和调用标识一致，3 个独立结果与 3 条终态一一对应。响应和终态全部到达后再放行子任务，三个公开读取入口均抛出 `RuntimeError`。
- [异常退出回归](../../tests/test_result_models.py#L190)验证复制的内层上下文不能读取结果元数据或调用状态，外层上下文仍可用。两项测试在修复前均失败，修复后通过。

### R07 · T23

- [真实管道回归](../../tests/test_audit_process.py#L142)在独立进程填满 stdout 管道，提交 3 条终态，等首条开始写入后再关闭。基线仅 1 秒排空通过，默认 5 秒和 6 秒均未正确报告在途未知。
- `192580f` 让[审计消费者](../../src/app/observability/audit.py)在单条写入超时后保留后续队列，并以实际写线程状态判断关闭时仍在途的事件。1、5、6 秒排空均报告 `pending=2 in_flight_unknown=1 losses_total=3`。指标中 shutdown 为 2，in_flight_unknown 为 1，timeout 为 0。关闭后释放管道只写出首条。另用阻塞替身等到单条超时后才发起 1 秒排空，结果相同。
- [运行期恢复回归](../../tests/test_audit_process.py#L217)在首条超时后释放阻塞，3 条按原顺序各写一次。关闭时无积压和在途写入，保留历史未知 1 次。
- [写线程取件前取消回归](../../tests/test_audit_process.py#L260)在 `192580f` 复现未开始事件被误计为未知。`97c5376` 按 Future 取消结果识别未开始的写入。汇总为 `pending=1 in_flight_unknown=0 losses_total=1`，恢复线程后无输出。

### 实施方自查

### Standards

未发现明确的项目规范违反。1 项维护性建议涉及消费者与关闭逻辑重复判断默认输出类型，已在 `97c5376` 中将类型识别集中于初始化。

### Spec

发现 1 项边界遗漏，即写线程取件前取消的分类。已由 `97c5376` 修复并补充回归。R06 未发现遗漏。

### 验证范围

- `bash ./verify.sh` 通过 Ruff 和 458 项测试。
- `ty check --python .venv src/app` 通过。
- `.venv/bin/python scripts/verify_observability.py` 的 finished、calls、histogram 均为 10。
- 未运行 Nacos 专项、原生 Windows 或真实 Agent 联调。未变更工具契约、配置或依赖。

## 追加第 2 轮 · R08 修复

- 版本　基线 `a2a8ece`，修复 `b295d2d`。macOS、Python 3.13.6、MCP 1.30.0。
- 复现　[取件前暂停回归](../../tests/test_audit_process.py#L260) 连续提交 3 条终态，首条交接后等待 150 ms，关闭返回后才放行。修复前默认 5 秒和 6 秒排空都抛出 `queue.Full`，1 秒单事件用例通过。
- 修复　[默认审计输出](../../src/app/observability/audit.py#L48) 只保留一个交接位置。取消成功后回收尚未取走的任务，已取走的任务由写线程检查取消状态。关闭使用 Python 3.13 的 `Queue.shutdown()` 唤醒写线程，无需占用交接位置。已开始的写入沿用 R07 的未知交付处理。
- 对账　修复后 5 秒和 6 秒均记录 1 条 timeout、2 条 shutdown，各输出一次 `audit_close pending=2 in_flight_unknown=0 losses_total=3`。两层队列清空，放行后线程退出，无迟到输出。1 秒单事件用例仍通过。仅在原生线程入口暂停的默认配置探针关闭耗时 5.004 秒，计数一致。
- 恢复　[连续超时回归](../../tests/test_audit_process.py#L322) 在交接后的首次等待处连续触发 5 次超时，放行后只输出后续正常调用的 1 条终态，写线程正常退出。
- 验证　`bash ./verify.sh` 通过 Ruff 和 461 项测试。应用源码 ty 检查通过。`.venv/bin/python scripts/verify_observability.py` 的 finished、calls、histogram 均为 10。未运行 Nacos 专项、原生 Windows 或真实 Agent 联调。
