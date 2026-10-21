# 修改声明

项目新增模块和 UI：MIT，DSH-Fluent contributors。
迁移的 Apache-2.0 文件保留原版权，并添加文件头修改声明；包名转换和平台集成并非原作者原版。
固定 DSH 687f282e 源码内核无改动。pnpm-lock.yaml / pnpm-workspace.yaml 采用 release-01b-security-1；差异与原始哈希位于 config/dsh/security/release-01b。
上游 14 个符号链接以 Git core.symlinks=false 的原目标文本存储，清单位于 runtime-source.json；未将链接指向仓库外。
GitHub-01 只调整本项目源码分发校验、构建包装、测试可移植性、许可与文档，不实现新的 Agent 或 Session 系统。
