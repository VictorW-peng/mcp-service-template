# MCP-06 第 1 轮问题修复证据

2026-12-20，macOS，Python 3.13.6，MCP 1.30.0。第 1 轮评审适用 `codex/mcp-06-observability@0ac7da6`；本轮修复提交 `1a91869`。按第 1 轮 R01–R04 逐项修复并补回归，交第 2 轮增量复审。未变更依赖、锁文件、工具快照或配置键。

## R01　损失告警与关闭汇总不可见

- 修复：在 [logging.py](../../src/app/observability/logging.py#L152) 新增独立 `app.runtime.audit` 诊断 Logger（`propagate=False`、WARNING 级）和 `_RuntimeHandler(diagnostic=True)`（[114 行](../../src/app/observability/logging.py#L114)）；诊断由其自身的有界缓冲线程写 stderr，不走运行日志的根级别过滤，也不进入故障审计队列。`flush_diagnostics()`（[156 行](../../src/app/observability/logging.py#L156)）在关闭汇总后最多等待 50 ms。`_loss` 的限频告警、消费者失败和 [close() 的汇总](../../src/app/observability/audit.py#L160) 均改用该通道（[100 行](../../src/app/observability/audit.py#L100)、[147 行](../../src/app/observability/audit.py#L147)、[180 行](../../src/app/observability/audit.py#L180)）。[observability.md](../../docs/observability.md#L15) 已说明 stderr 独立诊断通道。
- 回归：[`test_losses_visible_without_metrics`](../../tests/test_audit_process.py#L40) 以 INFO、ERROR 参数化，在 `-I` 独立子进程运行。关闭指标、队列容量 1；首条写入挂起后释放并抛出 RuntimeError，期间再完成 5 次成功调用。断言 6 次业务调用均成功；Sink 只收到 2 个不同 request_id（未重试）；`audit.losses == 6`；输出各含 1 条 `audit_loss queue_full`、1 条 `audit_loss sink_error` 和 1 条 `audit_close pending=0 in_flight_unknown=0 losses_total=6`，且不含 `private-marker`。
- 对照：`0ac7da6` 上同一回归的 ERROR 参数失败（无可见诊断），INFO 参数通过；`1a91869` 上 INFO、ERROR 均通过。

## R02　阻塞的 JSON 输出拖住解释器退出

- 修复：[JsonLogAuditSink](../../src/app/observability/audit.py#L24) 改为每个 Sink 一个名为 `audit-stdout` 的守护写线程，加 `Queue(maxsize=2)` 与 `concurrent.futures.Future`，经 `asyncio.wrap_future` 等待，不再使用事件循环默认执行器。[close()](../../src/app/observability/audit.py#L160) 超时取消消费协程后将在途写入记为一次 `in_flight_unknown`，再发 `None` 哨兵并停止 Sink。
- [logging.py](../../src/app/observability/logging.py#L97) 对真实的 `sys.__stdout__` / `sys.__stderr__` 使用 `os.write`，避免在写线程里持有 `TextIOWrapper` 的锁而被解释器最终刷新拖住；`_stdout_lock` 串行化写入。[`_AuditHandler.handle`](../../src/app/observability/logging.py#L165) 不再持有 Handler 锁，因为 `logging.shutdown()` 会逐个获取该锁。
- 回归：[`test_blocked_json_output_does_not_hold_interpreter_open`](../../tests/test_audit_process.py#L78) 在独立子进程把 `sys.stdout` 换成可释放的阻塞替身，让首条 `tool.finished` 输出阻塞，读到进入标志后才退出 lifespan（排空 1 秒）。断言关闭段在 2.5 秒内完成（从关闭前的时间戳到 `closed`）、`writes == 1`、`losses == 4`、`unconfirmed == 1`、`audit_write_failures_total{reason="in_flight_unknown"} == 1`、`audit_close pending=3 in_flight_unknown=1 losses_total=4`。阻塞期间及 3 次排队调用后 `audit-stdout` 线程始终为 1；释放后线程归 0，没有重复写入或线程堆积。
- 对照：`0ac7da6` 上同一回归失败（解释器等阻塞写线程）；`1a91869` 上通过。

## R03　取消时把未决授权标成 denied

- 修复：[AccessControl.authorize](../../src/app/core/access/control.py#L64) 不再在等待决策前预设 `authorization="denied"`；只在 scope 不满足或真实拒绝时置 `denied`（[73 行](../../src/app/core/access/control.py#L73)、[90 行](../../src/app/core/access/control.py#L90)），钩子异常置 `error`（[85 行](../../src/app/core/access/control.py#L85)），放行后才置 `passed`（[92 行](../../src/app/core/access/control.py#L92)）。取消发生在钩子等待期间时保留 `not_evaluated`，阶段为 `authorization`，执行证据仍为 `not_sent`。
- 回归：[`test_cancel_async_authorization_before_sync_execution`](../../tests/test_access_execution.py#L331) 以 Event 等授权钩子进入后取消任务；断言取消继续传播、Sink 仅一条终态（`cancelled` / `not_sent`）、`failure_stage == authorization`、`authentication_status == passed`、`authorization_status == not_evaluated`、无错误码，业务调用 0 次。新增 [`test_authorization_outcome_reflects_the_actual_decision`](../../tests/test_access_execution.py#L361) 对照 scope 拒绝、决策拒绝、钩子异常和放行为 denied、denied、error、passed。
- 对照：`0ac7da6` 上取消用例报 `authorization_status` 为 `denied`；`1a91869` 上通过。

## R04　校验器抛 PublicToolError 时失败阶段错记为 execution

- 修复：[ServiceMCP._call_legacy_tool](../../src/app/core/tools.py#L123) 在调用 SDK 前设置已知工具的 `input_validation`（未知名 `tool_lookup`），[129 行](../../src/app/core/tools.py#L129)；[`_wrap_legacy_tool`](../../src/app/core/tools.py#L306) 只在 SDK 校验通过并实际调用工具函数后才置 `execution`（[312 行](../../src/app/core/tools.py#L312)），返回后置 `protocol`（[316 行](../../src/app/core/tools.py#L316)）。阶段由调用边界决定，不按错误文案猜测。
- 回归：[`test_legacy_validation_and_execution_have_distinct_audit_stages`](../../tests/test_demo.py#L137) 经官方客户端（SDK 的 CallToolRequest handler）调用 echo 缺参、echo 空文本、sum_numbers 空数组及真实业务异常。前三个均只产生一条 `failed / input_validation`，保留原公共协议文案；真实业务异常归 `execution`，业务只被调用一次。
- 对照：`0ac7da6` 上校验器抛 PublicToolError 的两个用例阶段为 execution；`1a91869` 上通过。

## 其它验证

- `bash ./verify.sh`：Ruff 通过，**451 passed**（第 1 轮 446 项 + 5 个新增回归），exit 0。
- `bash ./verify.sh --all`：**471 passed**，1 条既有 warning，exit 0。
- `.venv/bin/python scripts/verify_observability.py`：`{"stage": "protocol", "sdk": "1.30.0", "finished": 10, "calls": 10, "histogram": 10}`，exit 0。
- `UV_CACHE_DIR=.runtime/uv-cache .venv/bin/python scripts/verify_derivation.py`：双模块、单模块派生各 **433 passed, 1 skipped**；快照、构建、解包探针通过。
- `.venv/bin/python examples/equipment/verify.py --external-client-python ../agent-service-template/backend/.venv/bin/python`：**508 passed, 1 skipped**；设备 1.4 快照、解包与 2.3.0 外部客户端探针通过。
- 红绿对照：在 `0ac7da6` 的临时 worktree 上放入新回归，得到 4 failed / 1 passed（INFO 参数在旧版本通过）；应用 `1a91869` 后通过。原始日志在 `.runtime/mcp06-r2-*.log`（未入版本控制）。`git diff --check` 无输出。
