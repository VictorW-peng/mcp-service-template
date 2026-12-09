# 注册失败默认降级，由 readiness 表达不可用

**Status**: accepted

注册失败有两种合理策略：启动即退出，或继续运行但标记未就绪。业务同事第一次接 Nacos 时，最常见的失败是账号、网络和版本冲突；直接退出会让服务无法用 /health 自查，也不利于在目标机上排障。

因此默认降级：进程继续运行，nacos 能力状态进入 /health/readiness 并返回 503；NACOS__REQUIRED=true 时改为启动非零退出，供生产使用。

**Consequences**：进程管理器必须把 readiness 当作可用性判据，不能只看端口；平台验收要以发现+调用为准，而不是「进程在跑」。
