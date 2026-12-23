# 从按环境打包迁移

## 入口更名和本地 Compose 合并

- 将脚本、自动化和 systemd 配置中的 `bash dev.sh` 改为 `bash service.sh`，Windows 将 `.\dev.ps1` 改为 `.\service.ps1`。开发动作与参数保持不变，旧入口不再保留。正式构建继续使用 `python3.13 scripts/release.py`。
- 本地构建和运行共用 `backend/compose.yaml`。升级时先保存自定义配置，移除旧模板的 `compose.override.yaml`，避免 Docker Compose 自动加载过期配置。生产部署仍使用版本配套的独立编排目录。

## 旧版按环境构建

1. 保留原工程的业务代码、template.json、application.json 和依赖锁。同步新版本的脚本、部署目录、配置校验、Dockerfile、过滤规则及测试。先停旧实例，再更换管理脚本。旧包继续使用原管理入口。
2. 旧清单仅有模板 name 和 version 时仍可开发。按初始化时 README、原模板检出或交付记录，在 application.json 的 template 对象中补上 repository（无凭据 HTTPS 仓库地址）和 commit（当时模板完整的 40 或 64 位十六进制提交）。两项一起填写。无法证明来源时保留旧清单并暂停正式交付。不要使用当前业务 HEAD，也不要重复 init。新副本按[派生指南](../onboarding.md)显式传入来源，只有能确认官方模板检出时才自动推断。
3. 执行 `python3.13 scripts/template.py check`。若项目名含大写或其他非法仓库字符，先协调镜像路径、项目名、PID 和日志路径变更，再修改应用清单。服务定义版本与业务软件版本独立维护。验证通过后提交业务变更，使用新的三段版本和标签。
4. 移除自动化中的 `bash dev.sh build production`、`.\dev.ps1 build local` 及对 `scripts/build_artifact.py` 的调用。按[新命令](README.md)改用 Linux 的 release.py。源码归档后缀改为 -source.tar.gz，取消 BUILD_ENV。运行时选择环境，源码包不再提供开发、Windows 或镜像构建文件。clean 保留 dist。
5. 原 Compose 文件只供开发。生产改用同一交付生成的独立编排目录，配置移到版本目录外。核对原项目名与端口，首次切换前由原管理入口停止旧实例。保留旧编排和配置以便人工恢复。
