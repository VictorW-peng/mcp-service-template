# MCP Service Template

一个可运行、可测试、可打包的单进程 MCP 服务模板。启动时把工具契约和运行端点登记到 Nacos，供 Agent 按版本发现和调用；业务模块直接替换 `src/app/modules/demo/`。

```bash
bash ./install.sh
bash ./verify.sh
bash ./build.sh production
bash ./start.sh local
bash ./restart.sh local
bash ./stop.sh
```

Python >=3.13、uv；Linux 管理进程，不能跨系统复制 .venv。Windows 原生安装、验证、构建、启停与清理见 [windows/](windows/README.md)。

`dist/` 输出源码归档与 SHA-256；真实配置、凭据和运行数据不入包。

- [文档索引](docs/README.md)。
- [使用与配置指南](docs/guide.md)：工具、鉴权、依赖、运行与交付。
- [模块结构与开发边界](docs/structure.md)。
- [工具结果、错误与数据量控制](docs/results.md)。
- [协作规则](AGENTS.md)。
