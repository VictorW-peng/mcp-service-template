# 模板不内置业务模块

**Status**: accepted

模板的用途是给别人复制成自己的工程。内置 Excel/PDF 业务模块会让人误以为这些工具是模板的一部分，也会把 PyMuPDF、openpyxl、reportlab 等重依赖和 Dify/MinIO 的部署前提带进每一个派生工程。

因此模板只保留 core/、observability/、scripts/（含 Linux/Windows 开发入口实现）这些与业务无关的骨架，外加一个 modules/demo/ 示例模块，演示 schema → service → 限额 → 错误码这条链路；业务模块由派生工程自己新建。

**Consequences**：模板的 MCP 工具清单从 9 个变成示例工具，APP_SERVICE_VERSION 必须随之提升，否则同一版本号的旧契约会在注册时被判为冲突；派生工程如需文件处理能力，应把它当作自己的业务模块重新设计，而不是从模板继承。
