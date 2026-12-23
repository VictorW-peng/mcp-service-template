# MCP Service Template

本仓库是单进程 MCP 服务模板。服务实现集中在 [backend/](backend/AGENTS.md)：它是自包含的服务根目录，源码、测试、配置、依赖与开发脚本都在其中。正式交付只在 Linux 用 [release.py](backend/scripts/release.py) 从干净的派生业务标签构建，见[交付指南](docs/releases/README.md)。模板级文档、示例和议题位于本目录。

## 目录边界

- `backend/` — 完整服务根目录，遵循 [backend/AGENTS.md](backend/AGENTS.md)。`backend/template.json` 是模板版本来源；在 `backend/` 内执行 `bash service.sh` 或 `.\service.ps1`。
- `docs/` — 模板文档，索引见 [docs/README.md](docs/README.md)。
- `examples/equipment/` — 可选设备巡检示例，默认不注册、不进入构建白名单。
- `.scratch/` — 议题与规格，见 [docs/agents/issue-tracker.md](docs/agents/issue-tracker.md)。

跨项目通用要求见 `standards/README.md`（初始化时从维护仓库复制到项目根 `standards/`）；本项目自己的初始化、框架/业务规范和契约测试仍由本项目维护。

## Agent skills

### Issue tracker

议题以 Markdown 文件保存在 `.scratch/<feature>/` 下。见 [docs/agents/issue-tracker.md](docs/agents/issue-tracker.md)。

### Triage labels

沿用五个默认 triage 标签（`needs-triage`、`needs-info`、`ready-for-agent`、`ready-for-human`、`wontfix`）。见 [docs/agents/triage-labels.md](docs/agents/triage-labels.md)。

### Domain docs

单上下文（single-context）：根目录 `CONTEXT.md` + `docs/adr/`。见 [docs/agents/domain.md](docs/agents/domain.md)。

调用审计由实例级 SDK handler 统一收口，约定见 [docs/observability.md](docs/observability.md)。
