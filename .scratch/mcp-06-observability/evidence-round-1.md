# MCP-06 验收记录

2026-12-20，macOS，Python 3.13.6，服务端 MCP 1.30.0。基线 33a3b8e，首次实施 3d1b92a，复审修正 27fd3e7。最终执行 `bash ./verify.sh`，Ruff 和 446 项测试全部通过。ty 1.5.0 对 src/app 的类型检查通过。Demo 0.2.0，设备定义 1.4。未更改依赖和 SDK 版本。

## A · 固定地址服务

| 验收 | 证据 |
|---|---|
| T01–T03 | 单独复核已有任务 00。三份标准文件两个注册开关均为 false。默认 pytest 在收集前排除 tests/nacos，验证进程禁止 v2.nacos 导入与客户端创建。双平台入口静态核对，未运行注册专项 |
| T04–T15 | [协议与调用](../../tests/test_observability.py)使用官方 v1、回环端点和直接调用，覆盖同 Run 10 次及混合 20 次，非法字段、下游双开关、SDK 末端校验、未知工具、列表截断、超限和并发取消 |
| T16–T20 | [授权测试](../../tests/test_access_protocol.py)和[审计测试](../../tests/test_audit_delivery.py)覆盖拒绝、确认、HMAC 分域与换钥、凭据和异常标记。JSON 审计独立于运行日志 |
| T21–T30 | 关闭超时样例 10 次成功，8 条队列满、1 条关闭丢弃、1 条在途未知。另测异步消费者恢复、启动失败、错误接口、故障采集器、5 ms 桶边界、私有注册表和资源状态 |
| T31 | `.venv/bin/python scripts/verify_observability.py` 的真实回环窗口为 5 成功、2 失败、1 拒绝、1 超时、1 未知。finished、calls 增量和 histogram count 增量均 10，ID 逐次核对通过，在途归零，敏感标记扫描通过 |
| T32 | 从 33a3b8e 导出 src、template.json、pyproject.toml 和三份标准配置。执行 `.venv/bin/python scripts/verify_observability.py --stress 300 --baseline .runtime/mcp06-baseline`。同机预热 20 次，基线 P95 3.853 ms，改造后 4.384 ms，增加 0.531 ms。正常队列零丢失。慢写 10 ms、队列 16 条、峰值采样 16，含预热丢弃 196 条，对账通过。仅为本机样本 |
| T35–T36 | 首次实施运行 `scripts/verify_derivation.py`，临时双模块及单模块各通过 423 项。设备 `examples/equipment/verify.py --external-client-python ../agent-service-template/backend/.venv/bin/python` 通过 498 项、四工具快照、构建、解包及 2.3.0 外部探针。白名单排除过程文档、测试与独立验收脚本。macOS 派生验证复用虚拟环境，未在 Windows 新装或运行脚本 |

## B · 真实 MCP-05 代码与可控业务源

- T17、T34 使用实际签名校验、授权与确认消费，使用测试签发器、可变权限表与回执提供器。撤权、拒绝确认、冲突、未知结果、防重放与跨主体查询均有断言。没有连接生产身份系统。
- 与 MCP-05 T64 的联合验收沿用其交接编号 T38。引用会话设计表截止 T36，本条作为补充验收。执行 `.venv/bin/python -m pytest -q tests/test_access_execution.py -k cancel_preserves_dispatch_facts`，四项通过。排队取消得到 cancelled/not_sent，已派发得到 unknown/unknown，已确认完成得到 cancelled/completed。阻塞迟到分支保留 unknown，重放被拒绝，回执独立返回 completed，主体和操作引用一致。每次一个终态，无重复写入。

## C · Agent 对接范围

使用 Agent 虚拟环境中的官方 2.3.0 客户端，通过临时回环端点对同一 Run 并发发起 10 个带 meta 的 probe 调用。10 个公开请求 ID 与调用标识逐一对应。仅验证 SDK 互通。T33 和 T34 中真实 Agent 运行时、派发前拒绝、网络断开与确认流程尚未联调。未改 Agent 工程，未接入 Nacos。
