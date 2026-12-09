# 用官方 nacos-sdk-python 而不是 Nacos MCP Wrapper

**Status**: accepted

当前工程的依赖是 pydantic>=2.13.4、pydantic-settings>=2.10.1、uvicorn>=0.35.0；nacos-mcp-wrapper-python 1.1.0 精确锁定 pydantic==2.11.3、pydantic-settings==2.9.1、uvicorn==0.34.2，直接冲突。同时 Wrapper 的 NacosMCP 以 mcp.run() 为中心，而本工程自己管理 FastAPI 挂载与生命周期。

因此改用官方 nacos-sdk-python 3.2.0 的 NacosAIService：release_mcp_server 发布定义，register_mcp_server_endpoint 注册端点，get_mcp_server 做版本对账。

**Consequences**：依赖变重（gRPC、aiohttp、a2a-sdk、阿里云 KMS），离线包变大；MCP 管理走 gRPC，需要放行 9848 端口；失去 Wrapper 的「控制台改描述热生效」能力。换来依赖兼容、装配自主和可测试的注册边界。
