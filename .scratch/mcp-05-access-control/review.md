# 评审记录

## 评审摘要

- 当前轮次　2 / 3（无追加轮次）
- 本次操作　增量复审（第 2 轮；复验 R01–R09）
- 评审结论　**代码评审通过，验收待完成**（适用版本：`codex/mcp-05-access-control` @ `9ef611f`；比较基准 `main` @ `0fb461d`）
- 未解决阻塞项　0（R01–R03 已关闭；待复验 0）
- 非阻塞建议　未处理 1（R10）；R04–R08 已处理
- 必要验收　62 / 64 通过（T01–T44、T46–T63）；**暂时未完成（待补证）：T45 原生 Windows 复测、T64 MCP-06 T38 联验**；无失败项、无明确取消项
- 下一步　代码评审结束；补齐 T45 Windows 与 T64 联验证据后可按 sdd-review 第 4 节第 4 条转正式评审通过。暂时未完成项的步骤见桌面 `mcp未完成测试.md` §8

> **暂时未完成**：T45 原生 Windows 复测、T64 与 MCP-06 T38 的联合验收（验收证据缺口，未计通过）。补齐前保持「代码评审通过，验收待完成」，不能转正式评审通过。详细步骤见桌面 `mcp未完成测试.md` §8。

## 问题记录

| 编号 | 等级 | 状态 | 依据与触发条件 | 影响 | 验证方法 |
|---|---|---|---|---|---|
| R01 | P1 | 已关闭（第 2 轮） | MCP-04 设计 `design.md:162` 要求「保留取消和原生协议异常」，上一轮 R01 已修复该回归（`tests/test_result_protocol.py:235`）。本轮 `src/app/core/tools.py:141` 把原样抛出条件改成 `if not policy and isinstance(error, UrlElicitationRequiredError): raise`。触发：任何声明 `access=`（因此自动启用结果管线）的工具在业务中抛 `UrlElicitationRequiredError`。 | 官方客户端拿到 `CallToolResult(isError=true)` 的 `INTERNAL_ERROR/unknown`，拿不到 JSON-RPC `-32042` 与 `elicitations` 数据，URL elicitation 流程失效；未声明 access 的同构工具仍得到原生协议错误。 | 用官方客户端分别调用带/不带 access 的同构工具；评审脚本 `.runtime/review-agent-life-elicitation.py`：无 access 得到 `MCPERROR -32042 ['elicitations']`，有 access 得到 `INTERNAL_ERROR/unknown`。去掉 `not policy` 条件并补带 access 回归断言。 |
| R02 | P1 | 已关闭（第 2 轮） | `AGENTS.md` 和 `docs/guide.md:87` 指定 `verify.sh --nacos` / `--all` 为离线专项入口。`src/app/core/config.py:72` 按 D11 新增 `mcp_delegation_secret` 后，`Settings.__repr__` 出现字段名 `secret`，使任务 00 的 `tests/nacos/test_nacos_config.py:47` 的 `assert "secret" not in repr(enabled())` 失败。触发：`bash ./verify.sh --nacos` 或 `--all`。 | 文档化离线 Nacos 专项入口 exit 1：`--nacos` 1 failed / 19 passed，`--all` 1 failed / 409 passed；默认入口因此前置收集隔离看不到，任务 00 验收被本交付破坏。 | 实跑上述命令；把断言改为核对真实密码值（唯一 marker）不在 repr 中后重跑 `--nacos` 与 `--all`。 |
| R03 | P1 | 已关闭（第 2 轮） | design `:320` 要求调用上下文令牌「覆盖业务执行」，`:300` 说阻塞 SDK 使用受限执行器，`:353` 要求写适配器报告派发与源端结论，D06 要求业务服务用 `current_access_context()` 复核归属。`CallRunner.run_blocking` 用 `ThreadPoolExecutor.submit(self._run, operation)`（`blocking.py:41-56`）且未 `copy_context()`。触发：受保护业务用 `await runner.run_blocking(op, write=True)` 的阻塞 SDK 适配器，在线程内调用 `current_access_context()` 或 `record_write_outcome(ExecutionState.COMPLETED)`。 | 两个 ContextVar 在线程内都是默认 None：前者抛 `RuntimeError`，后者抛 `no active write`；已用 `write=True` 记派发的写仍停在 `unknown`，返回 `INTERNAL_ERROR/unknown`，阻塞线程无法报告已核实的 completed/rejected。 | `.runtime/review-agent-life-blocking-context.py` 输出 `('ctx-error','RuntimeError')`、`('outcome-error','RuntimeError','no active write')` 及 `INTERNAL_ERROR/unknown`。提交时用 `copy_context()` 传播调用上下文，并补阻塞写 completed/rejected 断言。 |
| R04 | P2 | 已处理（非阻塞，第 2 轮） | design `:320` 要求「不把授权视图泄露给后台任务」，D06 要求输出完成及异常、取消后恢复。`src/app/core/access/context.py:75-88` 只在当前任务 reset，`active_access` 有 `call.closed` 守卫，`request_context.result_scope` 没有。触发：受保护调用中创建的 `asyncio.create_task` 后台任务在调用返回后读取该 ContextVar。 | 后台任务仍读到旧 `mappingproxy({'fields': ('one',)})`（`current_access_context()` 已正确抛 `RuntimeError`）；只残留字段范围，无主体/凭据。 | `.runtime/review-agent-life-scope-leak.py` 复现；给 result_scope 加同等的 closed 守卫或调用结束时清理后再补断言。 |
| R05 | P2 | 已处理（非阻塞，第 2 轮） | D04 要求授权钩子收到「与实际执行值一致的只读参数」；`src/app/core/access/models.py:21-41` 的 `freeze()` 只接受 JSON 风格原语，SDK 校验通过的 `AnyUrl`（如 `HttpUrl` 字段）、`bytes`、`dict[int, str]` 会抛 `ValueError: unsupported authorization value`，`control.py:75-86` 转为 `INTERNAL_ERROR`。 | 合法受保护工具完全不可调用（fail-closed）。 | 构造带 `HttpUrl` 参数的 access 工具，用合法委托调用即复现；建议 freeze 支持 Pydantic URL/字节或转成 JSON 等价物。 |
| R06 | P2 | 已处理（文档约束，第 2 轮） | D07 要求「单进程内按签发方、服务受众及 jti 记录已消费凭证」；`credentials.py:27-32` 的 `Credentials` 每次 `create_app` 新建。触发：同进程、同 secret/issuer/audience 的两个 `create_app` 实例各接受一次同一 jti 的 proof。 | 同进程多实例部署可各重放一次确认；单实例部署不受影响。 | 用同一 secret 建两个 app，以同一 jti 的 proof 各调用一次观察两次成功；建议改为进程级 consumed 记录或明确单实例约束。 |
| R07 | P2 | 已处理（非阻塞，第 2 轮） | `.scratch/mcp-06-observability/design.md:170` 的 failure_stage 枚举是 `input_validation` / `operation_validation` / `execution` / `dependency` / `output_processing` / `protocol` 等；`src/app/core/access/context.py` 的 `AccessCall.stage` 暴露的是 `input` / `operation_id` / `business` / `delivery` 等，MCP-05 design `:367` 承诺向 MCP-06 交失败阶段。 | 任务 06 接入时阶段无法直接入枚举。 | 在 06 集成前对齐映射；本轮仅记建议。 |
| R08 | P2 | 已处理（非阻塞，第 2 轮） | `examples/equipment/tests/equipment/fixtures/results/README.md:1` 仍写「设备调用行为样例（1.3）」，该目录 JSON 样例也没有 `alarm_ref`；全仓测试未引用这些文件。 | 1.3 旧样例与 1.4 文档互相矛盾（只误导读者）。 | 同步样例到 1.4 或删除旧样例；不要求复验。 |
| R09 | 验收证据缺口 | 部分补证（第 2 轮；余 T45、T64） | `.scratch/mcp-05-access-control/` 没有 T01–T64 的逐项证据账（只有 `docs/access.md:57-66` 的 T44 叙述和未跟踪 `.runtime` 日志）。直接断言仅覆盖 39 / 64 项，其余 25 项只部分覆盖或未验证：T04 无错签/错算法，T05/T06 无 delegation 时间/TTL/aud 边界断言（评审临时探针已核对通过）；T13/T56 的三项状态、code、receipt_found 未断言；设备级 T14/T15/T27/T47 授权矩阵、T34/T50 回执负例、T37 混合装配、T41 唯一 marker 全链扫描、T55 缺省/显式摘要、T60 换引用、T35/T51 provider 装配、T42 边界取值、T45 Windows 均未有直接证据（T45 本轮只有 macOS）。 | 这些验收条款不能标记为通过；只可确认本评审实跑的 390 + 448 + 374 passed、快照一致与外部客户端 2.3.0→1.30.0。 | 按设计 T01–T64 为上述缺口补测试/证据清单（含命令、版本、结果）；再按编号交回复验。 |
| R10 | P2 | 未处理（非阻塞） | 第 2 轮 R05 修复把 `src/app/core/access/models.py:23` 的键类型检查由 `isinstance(k, str)` 改为 `type(k) not in (str, int)`。触发：SDK 校验通过的 `dict[StrEnum, str]` 等 `str`/`int` 子类键在授权视图 freeze 时抛 `ValueError: unsupported authorization key`，`control.py` 转成 `INTERNAL_ERROR`。 | 合法受保护工具在特定参数类型下不可调用（fail-closed）；本轮新引入的边界。 | 用 `class K(StrEnum): A="a"` 的 `dict[K, str]` 字段经 SDK 校验后调用，`freeze()` 报 ValueError（评审已复现）。建议改 `isinstance(k, (str, int)) and not isinstance(k, bool)`。 |

## 评审历史

### 第 1 轮 · 首次评审（完整评审）

- 比较基准与交付版本　目标分支 `codex/mcp-05-access-control`，比较基准兼共同祖先 `main` @ `0fb461d`。分支含前置任务 00 提交 `87ad266`（MCP-06 三环境默认停用注册与收集隔离）、实施提交 `5bdcddd`、边界修复提交 `52d67c7`（HEAD）。`git diff main...HEAD` 为 64 个文件、+2741/−286；`git diff HEAD` 为空；`git status --short` 只有未跟踪的 `.scratch/mcp-05-access-control/`（spec/design，无 review.md）与 `.scratch/mcp-06-observability/`。`git diff --check` 只有既有 Windows CRLF 提示。
- 检查范围与证据　完整读取 spec（203 行）、design（494 行）、相关 CONTEXT/ADR 与变更文档；沿 `ServiceMCP.call_tool → AccessControl.authenticate → 严格输入 → SDK 校验 → _wrap_result_tool → AccessControl.authorize → WriteEvidence → ResultProcessor/OutputPolicy → 错误归类 → observe_access` 追成功、失败、确认、取消路径，并核对 equipment 1.4、配置与环境文件、测试。实跑：`bash ./verify.sh` Ruff 通过、**390 passed**；`scripts/contract_snapshot.py` Demo 0.2.0 一致；`.venv/bin/python examples/equipment/verify.py --external-client-python ../agent-service-template/backend/.venv/bin/python` **448 passed**、1.4 快照一致、构建/解包与 2.3.0 客户端（协议 2025-11-25）T44 通过；`UV_CACHE_DIR=... .venv/bin/python scripts/verify_derivation.py` 双/单派生各 **374 passed**；`bash ./verify.sh --nacos` **1 failed / 19 passed**、`--all` **1 failed / 409 passed**（R02）。评审探针复现 R01（官方客户端有无 access 对照）、R03、R04，并直测 delegation 边界/TTL/skew。
- 结论与依据　未解决阻塞项 3：R01（P1，UrlElicitationRequiredError 回归）、R02（P1，`--nacos` 验证入口失败）、R03（P1，阻塞线程丢失授权/写证据上下文）；另有 R04–R08 非阻塞建议与 R09 验收证据缺口。按 sdd-review 第 4 节第 2 条，**评审未通过**。本轮评审结束；实施方按编号修复 R01–R03、补 R09 证据后交回第 2 轮增量复审。

### 第 2 轮 · 增量复审（R01–R09 复验与证据补充）

- 比较基准与交付版本　比较基准沿用 `main` @ `0fb461d`；上轮实施版本 `52d67c7` → 本轮 `9ef611f`（`eaf9648` 修复、`9ef611f` 证据映射）。`git diff 52d67c7..HEAD` 为 19 个文件、+931/−51；`git diff HEAD` 为空；`git status --short` 仅未跟踪的 `.scratch/mcp-05-access-control/{spec,design,review}.md` 与 `.scratch/mcp-06-observability/`。本轮为增量复审，只复核未解决阻塞项、修复差异与受影响回归路径。
- 检查范围与证据　逐项复核：
  - R01　`src/app/core/tools.py:141` 去掉 `not policy` 守卫；`tests/test_result_protocol.py:235` 增加带 access 的同构工具，官方客户端收到 `-32042` 和同一 `elicitationId`，观察事实 `failure_stage=="protocol"`。评审重跑旧探针：无 access 与有 access 均为 `-32042 ['elicitations']`。
  - R02　`tests/nacos/test_nacos_config.py:46` 改为核对唯一密码 marker 不在 repr。实跑 `bash ./verify.sh --nacos` **20 passed**、`--all` **437 passed**，均 exit 0。
  - R03　`src/app/core/execution/blocking.py:48` 每次提交用 `copy_context().run`；新增 `test_blocking_write_preserves_principal_and_outcome`（completed/rejected、双主体不串、退出后无权限），并扩展取消测试核对迟到 `write outcome is final`、回执 completed 与终态不回写。评审重跑旧探针：线程内 `current_access_context()` 得 u1、`record_write_outcome` 成功；退出后抛 RuntimeError。
  - R04　`request_context.result_scope` 改为持 `_Projection` 的可撤销包装，reset 时清空共享投影；重跑 scope-leak 探针，后台任务读得 `None`，`current_access_context()` 仍抛 RuntimeError。
  - R05　`freeze()` 现接受 `AnyUrl`（转 SDK 规范化字符串）、`bytes` 与整数键；新增 `tests/test_access_credentials.py`（签名/算法/声明类型/时间边界、TTL 与消费临界区过期、缺省与显式摘要区分）。另记 R10 边界。
  - R06　按文字方案在 `docs/access.md` 明确每个签发方和受众只允许一个存活应用实例、同进程重复 `create_app` 各自独立、多实例须共享原子消费存储。
  - R07　stage 改为 `input_validation` / `operation_validation` / `execution` / `dependency` / `protocol` 等，并新增六种前置拒绝的 AccessFacts 断言（状态、阶段、公开 ID、计数、无未验证主体）。
  - R08　设备 1.4 样例与 `alarm_ref` 更新并接回协议断言。
  - R09　提交 `.scratch/mcp-05-access-control/evidence-round-1.md`（105 行、逐项 T01–T64，132 个链接锚点均对上测试函数）；T45 原生 Windows 与 T64 MCP-06 联验仍注明待补证。
  - 回归　`bash ./verify.sh` Ruff 通过、**417 passed**；`bash ./verify.sh --nacos` **20 passed**；`bash ./verify.sh --all` **437 passed**；`scripts/contract_snapshot.py` 一致；`scripts/verify_derivation.py` 双/单派生各 **401 passed**；`examples/equipment/verify.py --external-client-python ...` **476 passed**、1.4 快照与构建解包通过、外部客户端 T44 通过；`git diff --check 52d67c7..HEAD` 通过。
- 结论与依据　R01–R03 已复核关闭，R04–R08 已处理，R09 补证至 62 / 64。剩余 T45（原生 Windows 未复测）与 T64（MCP-06 T38 未联验）为验收证据缺口。未发现本轮修复引入 P0/P1（新记 R10 P2 边界）。按 sdd-review 第 4 节第 3 条，**代码评审通过，验收待完成**。本轮评审结束。
