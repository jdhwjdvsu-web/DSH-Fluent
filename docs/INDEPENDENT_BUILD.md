# 固定源码与独立构建

仓库包含完整固定 DSH 源码。上游 SHA / tree、16,297 个原始路径、摘要、Git modes 和 14 个符号链接目标文本保存在 config/dsh/runtime-source.json。除两份安全 overlay 依赖元数据外，原生源码未改；符号链接按 Windows core.symlinks=false 存为原目标文本。

Node Bridge 固定清单 SHA256，逐文件验证并拒绝重定向。构建记录绑定源码清单、overlay 和六个核心产物，Task/Profile 身份包含源码基线，不强行恢复旧版本 Session。此一致性校验不是对能修改整个仓库的管理员的隔离，也不是远程签名体系。

首次按 README 从固定锁获取依赖。已有缓存时，保存并校验 npm cache、pnpm store、pnpm full registry policy metadata 和 Windows Python wheels。pnpm 11 的 --offline 仍需要供应链元数据，不能通过关闭策略绕过；SheetJS URL tarball 也须按锁校验。

- Python：pip install --no-index --find-links 本机轮子目录 --require-hashes -r requirements/windows-py313.lock.txt
- npm：npm ci --offline --cache 本机缓存
- DSH：python scripts/bootstrap_dsh.py --build --offline --store-dir 本机 pnpm store

维护者在同一 Windows 主机的新目录、独立 HOME/缓存/虚拟环境完成过离线编译，未复制原生编译产物。工具链仍是已安装的 Node/Python/Git；不是全新 VM、OS 断网或便携安装包验收。包缓存不随源码仓库分发，没有缓存的首次安装仍需注册表网络。

核心 SDK/CLI 和本项目 React dist 可按已记录构建比较。上游其他 UI 的 CSS 模块含绝对路径，因此不能宣称跨目录的整个上游所有产物逐字节相同，也不能扩展为跨平台兼容。

上游更新默认不合并。维护新的源码/补丁/锁/构建身份，经过安全、原生插件、Session、模型和 Web 回归后再升级。旧工作区与任务保留原运行时；回退保留相应 Task SQLite 与原生 Session。Job 独立查询，不因 Agent 恢复自动重提。
