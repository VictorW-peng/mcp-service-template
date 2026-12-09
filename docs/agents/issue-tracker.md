# Issue tracker: 本地 Markdown

本仓库的议题与规格以 Markdown 文件保存在 `.scratch/` 下。

## 约定

- 每个功能一个目录：`.scratch/<feature-slug>/`
- 规格文件为 `.scratch/<feature-slug>/spec.md`
- 实现议题一票一文件，位于 `.scratch/<feature-slug>/issues/<NN>-<slug>.md`，从 `01` 编号，禁止合并成单个 tickets 文件
- 每个议题文件顶部用 `Status:` 行记录 triage 状态（角色字符串见 `triage-labels.md`）
- 评论与会话历史追加到文件末尾的 `## Comments` 标题下

## 当技能要求“发布到议题跟踪器”

在 `.scratch/<feature-slug>/` 下新建文件（必要时创建目录）。

## 当技能要求“获取相关票据”

读取对应路径的文件；用户通常会直接给出路径或编号。

## 寻路（wayfinding）操作

供 `/wayfinder` 使用：**地图**是一个文件，**子票据**一票一文件。

- **地图**：`.scratch/<effort>/map.md`（Notes / Decisions-so-far / Fog 正文）。
- **子票据**：`.scratch/<effort>/issues/NN-<slug>.md`，从 `01` 编号，正文为问题；`Type:` 行记录类型（`research`/`prototype`/`grilling`/`task`），`Status:` 行记录 `claimed`/`resolved`。
- **阻塞**：顶部 `Blocked by: NN, NN` 行；所列文件全部 `resolved` 即解除阻塞。
- **前沿（frontier）**：扫描 `.scratch/<effort>/issues/`，取未关闭、未阻塞、未认领的最小号文件。
- **认领**：先设 `Status: claimed` 再开工。
- **解决**：在 `## Answer` 标题下追加答案，设 `Status: resolved`，并把上下文指针（要点 + 链接）追加到 `map.md` 的 Decisions-so-far。
