# Python MCP Template

Windows 原生安装、验证、构建、启停与清理见 [windows/](windows/README.md)，Linux 继续使用原 `.sh`。

独立纯 Python 工程，无 React。一个 ASGI 应用、统一 /mcp 入口和一套依赖，Excel/PDF 共用配置、客户端与生命周期；与两套 Web 应用分别构建和运行。

```bash
bash ./install.sh
bash ./verify.sh
bash ./build.sh production
bash ./start.sh local
bash ./restart.sh local
bash ./stop.sh
```

在本目录执行。Python >=3.13/uv，Linux 管理进程；不能跨系统复制 .venv。dist/ 输出源码归档与 SHA-256；真实配置、数据、缓存及凭据不入包。

- [文档索引](docs/README.md)。
- [使用与配置指南](docs/guide.md)：工具、鉴权、依赖、运行与交付。
- [模块结构与开发边界](docs/structure.md)。
- [协作规则](AGENTS.md)。
