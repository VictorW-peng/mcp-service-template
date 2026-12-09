# 当前工程直接作为 MCP 开发底座，不派生新工程

**Status**: accepted；其中「Excel/PDF 保留为参考」这一段已被 [ADR-0004](0004-template-ships-no-business-modules.md) supersede

当前工程已经有单入口、FastMCP + streamable-http 的 /mcp 端点、Bearer 鉴权、AppResources 生命周期、三环境配置、Windows 启停脚本、151 项测试和白名单构建。为了接 Nacos 再派生一个最小工程，会复制这些能力并长期维护两份脚本和依赖锁，收益只是少几个业务模块。

因此在当前工程内新增 core/nacos/ 作为横向能力，Excel/PDF 保留为「多模块、多工具」的参考；业务同事复制工程后新增或替换 modules/ 下的模块。

**Consequences**：离线包继续包含 Excel/PDF 的重依赖（PyMuPDF、openpyxl、reportlab 等），体积不会因为 Nacos 模板而下降；派生工程如不需要这些模块，需自行裁剪。通用修复只维护一处。
