# 评审记录

## 评审摘要

- 当前轮次　1 / 3（另有用户授权追加轮次 0；第 1 轮后证据核对，不计轮）
- 本次操作　用户决定记录（本轮跳过 A2 Windows 验收）
- 评审结论　正式评审通过（适用版本：`feature/mcp-01-module-assembly` → `28743e2`）
- 未解决阻塞项　0
- 非阻塞建议　0（R01 已复验关闭）
- 必要验收　10 / 11 通过；1 项经用户明确取消（A2 的 Windows 原生入口验证，用户确认本轮跳过）；无失败项
- 下一步　本轮评审结束。Windows 原生入口验证作为平台专项留到有 Windows 环境时再补；可进入 `/doc-sync` 收尾

## 问题记录

| 编号 | 等级 | 状态 | 依据与触发条件 | 影响 | 验证方法 |
|---|---|---|---|---|---|
| R01 | P2 | 已复验通过（关闭） | A3 的“重复键”要求原先没有自动化用例覆盖；`src/app/core/environment.py:46-47` 已有拒绝逻辑 | 已补回归保护 | 新增 `tests/test_config.py::test_duplicate_environment_key_is_rejected`（local / test / production 三环境参数化）；在 596a0b4 + 工作区改动上运行 `pytest tests/test_config.py` 22 passed、`bash ./verify.sh` 103 passed |

## 评审历史

### 第 1 轮 · 首次评审

- 比较基准与交付版本　目标分支 `main`（67588fd）；共同祖先同一提交；实施提交 `2003f92`、`3f1e2b8`、`596a0b4`；工作区干净，无未跟踪交付物
- 检查范围与证据　完整阅读 spec、design、ADR-0001–0004、CONTEXT.md、AGENTS.md 及相关文档；审查 `git diff main...HEAD`（52 个文件）。在 596a0b4 重跑 `bash ./verify.sh`（Ruff 通过，100 passed）和 `scripts/verify_derivation.py`（双模块 92 passed → 单模块 92 passed → build local → 解包 → 官方客户端 probe 全部通过），并做 A3 重复键手工探针。A1–A11 逐项对照测试与结果：A1、A3–A11 通过；A2 部分通过（Linux `/proc` 旧进程保护和 Windows 控制测试因 macOS 主机未执行），A3 重复键缺自动化用例
- 结论与依据　无 P0/P1 阻塞项。前次 code-review 发现的身份回退、必要资源重复启动、三环境字段校验、Nacos 调用拦截、制品过滤与凭据校验等问题均已在 596a0b4 修复并有对应回归测试。代码评审通过；因 A2 的跨平台原生入口验收证据待补，结论为「代码评审通过，验收待完成」。P2 R01 不阻塞

### 第 1 轮后 · R01 证据核对（不计轮）

- 比较基准与交付版本　在 596a0b4 基础上，工作区仅有 `tests/test_config.py` 的新增用例（+18 行），无实现改动
- 检查范围与证据　审阅该 diff；运行 `pytest tests/test_config.py` 22 passed、`bash ./verify.sh` 103 passed；R01 对应的重复键拒绝行为已由自动化用例固定
- 结论与依据　R01 已复验关闭，无新增阻塞项；A2 的跨平台证据缺口未变，结论保持「代码评审通过，验收待完成」

### 第 1 轮后 · A2 Linux 原生入口证据核对（不计轮）

- 比较基准与交付版本　596a0b4 + 工作区 `tests/test_config.py` 改动，rsync 到 RHEL 9.3 aarch64 虚拟机（Linux 5.14.0-362.8.1.el9_3.aarch64），Python 3.13.18，uv 0.14.0
- 检查范围与证据　`bash ./install.sh` 成功；`bash ./verify.sh` 在 Linux 上 103 passed；`.venv/bin/python scripts/verify_derivation.py` 通过。`bash ./start.sh local` 后 `/health/readiness` 返回 200；重复 start 返回 already running 且 PID 不变；`restart.sh local`、`stop.sh` 正常。将无关存活进程的 PID 写入当前 PID 记录后，start.sh 与 stop.sh 均以 rc=1 报 PID identity mismatch，进程未被信号；其他工程名的 .pid 记录也被拒绝
- 结论与依据　A2 的 Linux 部分通过，无新增阻塞项。A2 的 Windows 原生入口验证仍待补，结论保持「代码评审通过，验收待完成」

### 第 1 轮后 · 用户决定（不计轮）

- 用户 2026-12-19 确认本轮跳过 A2 的 Windows 原生入口验证，并指示将该项记录在案；按「经用户明确取消的处理」记为取消项，不记为通过证据
- 影响　必要验收 10 / 11 通过，A2 Windows 验收 1 项经用户明确取消，无未解决阻塞项；按 sdd-review 结论 4 判为「正式评审通过」
- 适用范围　本轮结论适用于 596a0b4 + 工作区 `tests/test_config.py`；Windows 原生入口验证留作后续平台专项，有 Windows 环境时再补

## 实施方修复记录

- R01：在 596a0b4 基础上新增 `tests/test_config.py::test_duplicate_environment_key_is_rejected`（local / test / production 三环境参数化）；`bash ./verify.sh` 103 passed；已提交为 `28743e2`（test: 补充环境配置重复键校验用例），并已按上一条证据核对复验通过。