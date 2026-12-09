# Nacos 接入首版设计

对应规格见 [spec.md](spec.md)。当前工程直接作为 MCP 开发底座，Nacos 接入作为一个横向能力加入 core/，不绑定 Excel/PDF。

## 1. 定位与结论

当前工程已经是一个可运行、可测试、可打包、Windows 优先的单进程 MCP 服务。它具备作为 MCP 开发底座的全部结构性能力；缺的是 Nacos 注册、离线 wheel 仓库和文档口径三件事。因此不派生新工程，直接在当前工程内扩展。

Excel/PDF 模块保留为「多模块、多工具」的参考实现。业务同事复制工程后，新增或替换 modules/ 下的业务模块，不需要理解 Excel/PDF。

## 2. 技术基线

| 组件 | 版本 | 说明 |
| --- | --- | --- |
| Python | 3.13（x64） | 目标机 Windows 10/11；requires-python >=3.13 |
| MCP Python SDK | mcp==1.30.0 | 沿用当前工程已验证版本 |
| Nacos Python SDK | nacos-sdk-python==3.2.0 | 提供 NacosAIService 的 MCP 发布、查询与端点注册 |
| gRPC | grpcio>=1.67.1 | 1.66.1 没有 cp313 的 Windows wheel；1.67.1 起有 |
| Web | FastAPI、Uvicorn >=0.35 | 与当前工程一致 |
| 配置 | pydantic 2.13.4、pydantic-settings 2.10.1 | 不要降到 Wrapper 要求的 2.11.3 / 2.9.1 |

nacos-sdk-python 3.2.0 的基础依赖（a2a-sdk 0.3.x 引入 google-api-core、httpx-sse、protobuf）与当前工程兼容；主要新增体积来自 grpcio、aiohttp、protobuf 和阿里云 KMS 客户端。

Nacos 客户端使用 8848（HTTP）与 9848（gRPC）两个端口；内网防火墙必须同时放行。SDK 的 MCP 管理走 gRPC，只开 8848 不够。

## 3. 目录结构

在当前工程上新增（不改变现有入口）：

~~~text
src/app/
  core/
    nacos/
      __init__.py
      registry.py            注册编排（发布/注册/对账/关闭）
      client.py              NacosAIService 适配层
      contract.py            工具契约提取与比较
      errors.py              失败分类
scripts/
  verify_nacos.py            跨机验收：发现→连接→list→call
docs/
  nacos-registration/        本规格与设计
wheels/                      cp313-win_amd64 离线依赖（不入 Git）
requirements.lock.txt        带哈希的完整依赖清单（离线包内）
~~~

业务模块仍按现有约定放在 modules/<domain>/，在 mcp.py 里显式注册工具。Excel/PDF 不动。

## 4. 配置模型

在 Settings 中新增 nacos: NacosSettings，沿用双下划线嵌套规则。类默认关闭，test/production 的环境文件打开，保证本机与既有测试不依赖 Nacos：

~~~text
NACOS__ENABLED / SERVER_ADDR / NAMESPACE / USERNAME / PASSWORD
NACOS__PUBLIC_HOST / PUBLIC_PORT / REQUIRED / TIMEOUT_SECONDS
~~~

校验规则：

- enabled=true 时，server_addr、username、password、public_host 必填。
- public_host 不能是 127.0.0.1、localhost、::1。
- public_port 必须在 1–65535。
- 密码用 SecretStr，日志和健康接口只输出「已配置/未配置」。

## 5. 注册时序

create_app() 构建 FastMCP 与工具后，创建 NacosRegistry，注册到 AppResources。lifespan 启动时执行：

1. NACOS__ENABLED=false → 标记 disabled，直接返回。
2. 建立 NacosAIService（ClientConfig 注入地址、命名空间、账号密码，缓存/日志目录指向 .runtime/nacos）。
3. get_mcp_server(name, version)：
   - 不存在 → 继续。
   - 存在且契约一致 → 跳过发布（幂等重启）。
   - 存在但契约不一致 → 抛 NacosConflictError，提示提升 APP__SERVICE_VERSION。
4. release_mcp_server：提交 McpServerBasicInfo（名称、描述、协议、版本）与 McpToolSpecification（工具清单）。
5. register_mcp_server_endpoint：提交 public_host、public_port、版本。
6. 标记 ready；关闭时调用 ai_client.shutdown()。

失败分类（日志与 readiness 共用）：

| 类别 | 触发 | 处理 |
| --- | --- | --- |
| nacos-config | 缺配置或地址非法 | 启动前失败，指出变量名 |
| nacos-auth | 账号/密码错误、无权限 | 降级或退出（看 REQUIRED） |
| nacos-unavailable | 网络不通、超时、gRPC 端口未开 | 降级或退出 |
| nacos-conflict | 同版本工具契约不一致 | 降级或退出，提示升版本 |
| nacos-invalid | 发布被拒、Schema 非法 | 降级或退出 |

## 6. 工具清单从哪来

不维护第二份 YAML。启动时调用 mcp.list_tools() 取得 name/description/inputSchema，转换为 Nacos 的 McpTool 列表。契约比较只看：

- 工具名称集合与数量
- 参数名、类型、必填性
- 协议

描述文字不参与比较（Nacos 也不要求一致）。这样升级说明文字不会误触发版本冲突。

若 mcp.list_tools() 在锁定的 SDK 版本上不可用，退回显式注册表：register_tools() 返回工具元数据，由装配层收集。两条路都保持「业务同事只写 @mcp.tool()」。

## 7. 版本与幂等

- 版本唯一来源：APP__SERVICE_VERSION。
- 同一版本 + 同一契约：重复启动成功，不重发定义。
- 同一版本 + 不同契约：拒绝注册，报 [nacos-conflict]。
- 新版本：正常发布，旧版本保留；调用方固定版本即可回退。
- 文档写明：只改函数体、不改参数，不需要升版本；改工具名/参数/必填性，必须升版本。

## 8. 健康与就绪

/health/readiness 增加 nacos 能力状态：

~~~json
{
  "status": "not-ready",
  "modules": ["excel", "pdf"],
  "capabilities": {"nacos": "error"}
}
~~~

AppResources 已实现「单个能力失败不影响其他能力、状态进 readiness」的语义，注册失败自然得到 503，无需另写一套健康逻辑。NACOS__REQUIRED=true 时在启动阶段检查状态并直接退出。

## 9. 离线依赖

离线包交付 wheels/、requirements.lock.txt 和 uv.exe。

约束：

- wheels/ 不入 Git，由离线包交付；.gitignore 增加 wheels/。
- 源码归档（build_artifact.py）不包含 wheels/；离线包单独构建。
- install.sh 与 windows/project.ps1 的 install 动作增加 offline 分支：检测 wheels/ 存在则加 --no-index --find-links，否则维持在线安装。
- 新增依赖会带入 grpcio、aiohttp、protobuf 等，构建时记录 wheel 文件数与体积。

## 10. Windows 运行

沿用当前工程的进程管理：.runtime/windows/service.json、PID 与进程身份核验、start/stop/verify。生产常驻可选 NSSM 或计划任务，模板只提供脚本，不替运维选型。

## 11. 测试策略

| 层级 | 内容 |
| --- | --- |
| 单元 | 配置校验、契约比较、失败分类；用假 AI 客户端注入成功/冲突/超时 |
| 装配 | create_app 后 readiness 随假注册结果变化；REQUIRED 时启动退出 |
| 协议 | 沿用现有 MCP 协议测试：initialize、tools/list、tools/call |
| 离线 | 断网安装与 verify.ps1；wheel 完整性 |
| 集成 | scripts/verify_nacos.py 对真实 Nacos 做发现+调用 |

真实 Nacos 联调单独记录环境、版本、结果，不进入默认单元测试。

## 12. 验收命令

~~~bash
bash ./install.sh
bash ./verify.sh
bash ./start.sh local
bash ./start.sh test
python scripts/verify_nacos.py --version 1.0.0 --tool <tool> --args '<json>' --expect <value>
~~~

跨机验收：第二台机器只配置发现凭据，执行同一命令。

## 13. 风险与待验证

| 风险 | 影响 | 验证方式 |
| --- | --- | --- |
| NacosAIService 的 MCP 接口在 3.2.0 与 3.3.1 服务端上的实际行为 | 发布/注册可能字段不符 | 先在测试 Nacos 上做冒烟，再写装配 |
| 端点存活由 SDK 维护还是需要显式心跳 | 端点可能被标不健康 | 观察 3 个心跳周期；必要时补 HTTP 心跳 |
| gRPC 9848 端口未放行 | 客户端连不上 | 联调前与运维确认 |
| 3.13 的 grpcio/aiohttp/protobuf wheel | 离线装不上 | 在目标 Windows 上生成并校验 wheel 清单 |
| 新增 nacos-sdk 与现有 pydantic/fastapi/httpx 的解析冲突 | 锁文件无法生成 | 在有网环境跑 uv lock，记录解析结果 |
| 工具 Schema 提取依赖 list_tools() | 版本差异导致取不到 | 单元测试锁定行为，必要时退回显式注册表 |
| 同版本契约比较口径过严 | 正常重启被误判冲突 | 只比名称/类型/必填/协议，不比描述 |

## 14. 未决事项

- 业务工程是否需要裁剪 Excel/PDF：模板保留，派生工程可自行删除，不提供自动裁剪脚本。
- 生产常驻方式（NSSM、计划任务或容器）由运维决定，模板只保证前台进程可用。
- Nacos 审核 Pipeline 是否启用：首版按「直接发布」实现，启用审核后再接草稿接口。
