# 调用审计与运行监控

## 升级和部署

固定地址直连 `/mcp`，三个环境默认停用 Nacos。先检查进程环境和私有覆盖文件，避免沿用旧的注册开关。需要恢复时按[注册指南](onboarding.md)显式设置地址、凭据、Host 白名单和 required 策略。默认验证不收集注册专项。

部署前把下面的新增键同步到三份标准配置。实际凭据只注入进程环境或被忽略的 `.env.<env>.local`。切勿在命令行、URL 或标准配置中放凭据。

| 键，统一加 OBSERVABILITY_ 前缀 | 默认及操作 |
|---|---|
| METRICS_ENABLED | true。关闭后 GET /metrics 返回 404，健康、关联和审计保留 |
| METRICS_TOKEN | 独立 Bearer。启用指标时只有 local 回环可留空，配置后始终校验。错误返回 401。与 SECURITY_BEARER_TOKEN 分开保管 |
| AUDIT_HMAC_SECRET | 使用独立随机密钥，至少 32 字符。注册 access 工具后必须提供，local 回环缺省使用进程临时密钥，重启后无法关联。仅 Demo 无需设置 |
| AUDIT_HMAC_KEY_ID | v1。受控公开版本，最多 64 字符。多实例统一密钥及版本，换钥同时换版本，历史事件保持原样 |
| LOG_FORMAT | local 默认 text，test 和 production 默认 json。LOG_LEVEL 控制运行日志，审计始终输出单行 JSON；审计丢失告警和关闭汇总走独立诊断通道输出至 stderr，不受 LOG_LEVEL 过滤 |
| AUDIT_INCLUDE_START | false。开启后同一请求先输出 tool.started |
| AUDIT_QUEUE_SIZE | 4096 条，可设 1–65536。单条不超过 8192 字节，另计对象开销 |
| AUDIT_DRAIN_TIMEOUT_SECONDS | 5 秒，可设 1–60 秒。Linux 和 Windows 停机预算均加上排空时间 |
| PROPAGATE_CORRELATION | false。仅在下游也可信且确需关联时开启 |

保留原有入口鉴权、委托密钥和 DNS rebinding 防护。先在回环地址验证运行，再配置独立的 Prometheus 凭据文件、TLS 和网络访问边界。示例中令牌文件只含抓取凭据，权限限采集进程读取。

~~~yaml
scrape_configs:
  - job_name: example
    scheme: https
    authorization:
      type: Bearer
      credentials_file: /run/secrets/mcp-metrics
    static_configs:
      - targets: ['mcp.example.invalid:443']
~~~

升级时按事件版本调整日志采集。Linux 查看 .runtime 下的项目日志，Windows 查看 .runtime/windows/。按部署要求限制访问、轮转和清理。Demo 0.2.0 与 equipment 1.4 工具清单不变。旧工具返回后若被 SDK 判为输出不符合 Schema，错误文本统一为 `Tool output validation failed`，避免回显被拒内容。调用方以 isError 判断失败。

## Agent 对接

同一 Run 复用 run_id。每一次实际发起，包括重试和回执查询，都新建 invocation_id。由 Agent 运行时生成两个无业务含义的字符串，全匹配 `[A-Za-z0-9][A-Za-z0-9._:-]{0,127}`。通过每次请求 params._meta 传递。禁止将身份、凭据、业务内容放入这些标识或 HTTP X-Request-ID。示例在已初始化的官方 v1 ClientSession 上运行。

~~~python
from uuid import uuid4

run = uuid4().hex
await session.list_tools()
for _ in range(2):
    result = await session.call_tool(
        "echo", arguments={"text": "probe"},
        meta={"app/run_id": run, "app/invocation_id": uuid4().hex},
    )
~~~

Agent 模板锁定 SDK 2.3.0，MCP 服务锁定 1.30.0。模型发起与业务指定调用都应由 Agent 传输层逐次传 meta。委托、确认和 operation_id 另按[访问控制](access.md)传递。关联标识缺失时保留 null，显式非法值按字段计数并丢弃。部分 SDK 会在发送前省略 null。标识不参与授权或确认摘要。

| 联合验收输入 | 两端核对 |
|---|---|
| 同 Run 并发调用同名工具 | 按 run_id、invocation_id 逐一关联。允许复用 HTTP 标识，每个 MCP request_id 独立 |
| 缺少一个标识，或非法字符串、数组 | 其余字段仍有效，业务按原规则执行。合法值仅供追踪 |
| Agent 派发前拒绝 | 无 MCP 调用。入口 Bearer、Host 或 Origin 拒绝只计安全事件 |
| 授权或确认被拒 | MCP rejected，检查各阶段与 not_sent。Agent 可记录 failed，按公共码核对 |
| 写入后超时或连接断开 | Agent 可为 unknown，MCP 可为 success 或 unknown。禁止自动重放，使用原 operation_id 和新 invocation_id 查询回执 |
| 回执未找到或已完成 | 查询本身可以成功。核对 subject_ref、operation_ref、receipt_found、receipt_execution_state，原写入记录不改写 |

业务只能通过 `app.extensions.current_call_context()` 读取冻结的 request_id、run_id 和 invocation_id，调用外抛 RuntimeError。HTTP 标识沿用既有规则。仅在全局允许且受信 HttpClient 构造时指定 `propagate_correlation=True` 时，向配置同源目标注入 X-Agent-Run-ID、X-Agent-Invocation-ID、X-MCP-Request-ID。禁止逐次指定这些头，禁用重定向，委托和确认不自动转发。

## 事件和故障排查

事件版本 1 的共同字段为 event_type、event_version、UTC timestamp、service_name、service_version、environment、http_request_id。transport.rejected 记录 reason 和 response_status，correlation.invalid 记录 field 和可用 request_id。两类安全事件按原因或字段每秒最多输出 10 条，指标保留全部次数。tool.started 增加 module_name、tool_name、read_only 和逐次标识。tool.finished 在 SDK 校验后归并一次，按 request_id 关联[结果及错误元数据](results.md)。旧工具不增加协议字段。

- 身份通过后记录 subject_kind、合法公开 application_id、按用途隔离的 HMAC-SHA256 引用及 audit_key_id。身份、授权、确认各有独立状态。缺证据的字段为空。参数、正文、业务码、原始主体、操作和凭据均不进入事件。
- status 取 success、failed、rejected、timeout、unknown、cancelled。写入可能已发送且结果未知时优先 unknown。执行证据 execution_state 与调用状态独立。读超时可以同时具有 unknown 执行状态。拒绝码为 UNAUTHENTICATED、ACCESS_DENIED、CONFIRMATION_REQUIRED、CONFIRMATION_INVALID。操作冲突归 failed。结合 error_code 和 failure_stage 定位失败。
- duration_ms 从分派到最终结果，排除网络交付。成功结果工具记录最终 output_bytes，列表记录实际 item_count、truncated、truncation_reason。未知工具统一归入 unknown。
- 应用装配可注入 `create_app(audit_sink=...)`。实现 `async def write(self, event)`，接收冻结的白名单事件，必须响应取消，阻塞 I/O 应隔离。外部客户端由共享资源托管。默认 app.audit 单行输出到 stdout。队列满丢最新，单条写入超时为 5 秒，无重试。默认 stdout 写线程取件前超时，撤回该事件并计一次 `timeout`。已开始写入且超时后仍在写的事件只计一次 `in_flight_unknown`。写线程空闲前，后续事件留在有界队列中，排空到期仍未开始的按 `shutdown` 逐条计入丢弃，关闭汇总中的 `pending` 表示这部分数量。消费者异常按 1–30 秒退避恢复。关闭先停止流量、结束业务，再排空队列，最后释放共享资源。已进入阻塞写的事件可能迟到。审计丢失告警和关闭汇总由独立诊断通道输出至 stderr，不受 LOG_LEVEL 过滤，也不进入故障审计队列。
- 按无在途的同一窗口核对 finished、calls 增量及直方图 count。差额排查队列积压、queue_full、oversize、invalid_event、shutdown、sink_error、timeout、in_flight_unknown。开启 started 时按事件类型分别核对，写失败总数包含两类。进程崩溃可能丢失记录，业务权威证据由源端保存。

## 指标与告警

替换 example 为 OBSERVABILITY_METRICS_NAMESPACE，留空时由服务名派生。依次为每工具速率、P95 秒数、错误比例（零流量时无值）、访问拒绝、写入未知、资源异常、未就绪、消费者离线、队列占用、丢弃和写入异常。按部署流量设置告警阈值和持续时间。错误计数排除纯取消，未知写入应优先核对回执。

~~~promql
sum by (module,tool) (rate(example_tool_calls_total[5m]))
histogram_quantile(0.95,sum by (le,module,tool) (rate(example_tool_call_duration_seconds_bucket[5m])))
sum by (module,tool) (rate(example_tool_errors_total[5m])) / (sum by (module,tool) (rate(example_tool_calls_total[5m])) > 0)
increase(example_tool_calls_total{status="rejected"}[5m])
increase(example_tool_calls_total{status="unknown"}[5m]) > 0
example_resource_status{state="error"} == 1
example_service_ready == 0
example_audit_consumer_up == 0
example_audit_queue_size / example_audit_queue_capacity
sum by (reason,event_type) (increase(example_audit_events_dropped_total[5m]))
sum by (reason) (increase(example_audit_write_failures_total[5m]))
~~~

资源状态只读取现有快照，四态互斥。可选资源错误可能仍就绪。抓取不探测外部系统，Nacos 不生成资源序列。另可检查 tool_calls_in_progress、transport_rejections_total、correlation_invalid_total 和 audit_consumer_restarts_total。

## 验证

开发副本使用以下入口，均不接入真实注册中心。Windows 使用 `.\service.ps1 verify`，独立脚本使用 `.venv` 下的 `Scripts/python.exe`。

~~~bash
bash ./service.sh verify
.venv/bin/python scripts/verify_observability.py
.venv/bin/python scripts/verify_observability.py --stress 300 --baseline /path/to/trusted/mcp05
~~~

独立脚本在临时进程中直连回环端口，检查初始化、清单、十次混合调用、标识、审计与指标增量。压力模式可选 100–1000 次，另有 20 次预热。可省略基线参数，比较时只使用可信的旧工程源码，采用相同解释器、参数和 SDK。正常及慢写模式报告 P95、队列峰值采样和含预热的丢失数。建议增量不超过 2 毫秒，受机器负载影响。脚本和测试夹具不入发布包。真实 Agent 联调按上表独立验收。
