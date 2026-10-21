# Desktop-01：独立后续阶段设计

本文件只是设计与任务清单，不包含 Electron 实现或安装包。桌面端复用当前 React、Python Platform、Node SDK Bridge、固定 DSH 和既有受控 Fluent 链；Electron 不成为第二个 Agent 主控，不捆绑商业 Fluent。

1. 首启检测锁定 Python/Node/DSH、操作系统、依赖完整性、Fluent/PyFluent/MCP及合法许可；缺失时明确降级。
2. 主进程只管理本应用拥有的本机服务、专用端口/用户数据目录、一次性身份交接及优雅退出；不可接管同端口陌生服务。
3. renderer 启用 contextIsolation、关闭 nodeIntegration、最小 preload，IPC schema与能力白名单；限制导航、窗口、文件及下载，禁止不可信网页取得 Node/Fluent 权限。
4. Task/Session由原账本和 DSH 恢复；设备认证与任务归属迁移必须显式核验。模型路由/代码/Case变化不能绕过指纹。
5. UI关闭、Agent停止、STOP_REQUESTED与独立Job停止分别处理；提交后的Job先查原Worker账本，不重复求解，不把退出记为SOLVER_STOPPED；ORPHANED按原规则诊断。
6. 密钥使用系统凭据库或显式环境注入，不进入 renderer、IPC日志、安装包和更新包。设计多服务商路由绑定、权限撤销与本机恢复。
7. 安装、签名、自动更新、回退和用户数据备份分离；升级冻结依赖/内核版本并独立兼容性验收。只有用户授权才切换生产或变更真实预算/审批。
8. 发布审查包括最小权限、无秘密构建、升级失败恢复、进程归属、持久Job退出策略及干净Windows机器复现。
