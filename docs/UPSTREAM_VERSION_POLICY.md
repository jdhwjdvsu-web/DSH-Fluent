# 上游升级与回退

固定 DSH 687f282e8625c6b8d11ff58211a90524be2e4317；完整源码本地维护，构建不克隆官方 GitHub。依赖仍需已有缓存或固定注册表下载。默认不跟随 main/master。

release-01b-security-1 只改两份依赖元数据，原始/修复摘要与 diff 保留。原生 Agent Loop / Session / Profile / Plugin / Context 不重写。包装变化单独记录，不能冒称所有旧构建字节未变。

升级先审来源许可、API/Session/Plugin/依赖变化，建立新基线和构建，完成安全负向与兼容回归；真实模型和商业 Fluent 单列。不得删除指纹强行恢复旧 Task。

保留旧源码、锁、构建、Profile、Task 数据库和原生 Session；Job 恢复先查询不重提。P2.6 例外不因升级或公开而解除。安全资格只适用于已验收 Web/SDK 最小配置，其他运行模式须独立评估。
