# DSH-Fluent集中修复与固定入口验收（2026-10-27）

已完成集中整理，100W真实连接、simulation_scan和原定五组计划准备通过。当前正式入口只有 `D:\dsh-fluent\Start DSH Fluent.cmd`，源码固定为 `D:\dsh-fluent\current`；没有新建运行工作区或复制运行数据库。本轮未提交Job、未初始化/迭代/优化、未修改原始Case/Data。

## 连接失败的真实原因与修复

最近几次HTTP409的底层许可日志明确记录：

`DENIED cfd_solve_level2 — Maximum licensed number of demo users already reached.`

例如旧主数据目录的 `native-53f077d16b4e4a50aa6ea914c944b823`（17:03）、`native-0e484294a42a480daa7c88338372e030`（17:15）、`native-3cdc37d2dd4c48c7a68f0e9e4d485d7f`（17:17）。同时另一只读Task已成功加载100W Case/Data并持有Student solver席位。旧网关把实际失败原因折叠成OWNED_CONTROLLED_CONNECT_FAILED，界面反复创建新的“只读加载”Task，进一步触发许可证冲突。成功会话日志证明该模型路径可以读取，未发现本次错误由Case内容或路径不存在引起。

开始整理时各Worker均无活动或排队Job，未发现Fluent进程或未保存的活动模型。旧主网页、r2网页及确认空闲的专属/共享Python服务已正常关闭或在核实空闲后停止；未强制结束任何正在计算或归属不明的Fluent。历史r2的RUNTIME_LOST任务和未收敛证据保留。

复用既有OwnedNative/Controller修复：

- 正式实例按实际Student资源限制使用一个solver席位。切换模型时，仅正常释放确认Task/消息/操作/Job空闲、没有未保存写入、且原生身份连续的自有会话。新Task仍使用独立MCP和Case副本，不接管旧会话。
- 有计算、未保存状态、不确定操作或未知Fluent进程时保留资源并返回明确占用错误。未确认MCP正常断开时保留网关，不用强杀腾出席位。
- 许可证拒绝返回FLUENT_LICENSE_IN_USE/FLUENT_LICENSE_SESSION_BUSY及自有日志位置，标为不可盲重试；启动失败且清理已确认时记为安全拒绝，不制造永久的“未知写入”阻塞。
- 参数写入保守标记未保存；只有成功保存重载读回才清除。初始配对Data加载不被误判为用户未保存修改。
- “加载模型”优先继续该模型当前版本的已有Task；历史版本Task保留查看，不误用为当前原生执行任务。原生模式的全局路由摘要改为工具定义，Case扫描和资源仍按Task分别校验，避免重启后扫描摘要变化导致路由失配。

## 唯一主工程与数据

| 项目 | 当前状态 |
| --- | --- |
| 正式源码 | `D:\dsh-fluent\current`，直接迁移原最新Git工作树，不是新源码副本 |
| 分支 | `codex/stabilize-current`；之后在此Git工作树开发/测试/发布 |
| 唯一根CMD | `D:\dsh-fluent\Start DSH Fluent.cmd` |
| 桌面 | `Start DSH Fluent.lnk` → 上述CMD |
| 网页 | `http://127.0.0.1:18838/`；启动进程55348，监听进程18568 |
| Worker | 18839；启动进程9896，监听进程2232；沿用原JobStore |
| 活动数据库/模型数据 | 原目录 `D:\dsh-fluent\workspace\evidence-release\20261027\source\workspace\ui-v05\primary-isolated-20261027`，仍是原数据库，未复制新运行数据库 |
| 活动JobStore | 原 `D:\dsh-fluent\workspace\evidence-release\20261027\jobs-autonomous` |
| 启动/发布元数据 | 根runtime-assets.json、primary-runtime.json、worker-runtime.json、primary-release.json；凭据/数据不提交Git |

旧“source”位置现在只保留原workspace/evidence数据，启动代码已迁到current。该活动数据目录不能作为无用历史目录删除。其他历史源码工作树、Git对象库、模型、Task/Session、结果及失败证据保留；历史工作树不再作为正式运行入口。

26个旧操作入口已移至 `D:\dsh-fluent\archive\startup-20261027\`，保留原相对路径和文件哈希，清单见 `archived-launchers.json`。包括根Live/Web、旧Services、P2/P25/P26、Stop/Test/Configure入口及历史工作区顶层启动器。已封存版本/证据包内部的脚本继续作为历史资料保留，不删除其源码或破坏封存证据。根目录当前仅有一个CMD。

启动器核验独立发布源码摘要、实际PID/创建时间/命令行、源码目录、端口、Worker健康、默认Task和模型归属。源码变化或端口属于其他实例时拒绝错误复用，不自动重启未知进程。重复启动两次均为网页55348、Worker9896，没有新网页服务、Worker或Fluent实例。启动动作不连接Fluent或发送模型消息。

受保护源码仍通过独立测试及发布校验；DSH自助受保护代码分类未移除。`scripts/release_primary.py`校验源码、基线构建、测试报告哈希及实际JUnit结果，在服务空闲关闭后为**同一个数据目录**登记合格平台版本并保留前版记录。它不重写DSH原生Session/profile指纹，也不改变求解授权。以后不再以复制源码、数据库和运行工作区来发布修复。

本次一次性路径迁移为两个视频建立了同库中的当前版本Task，原Task/Session及原生身份文件原样保留为历史；没有编辑原生指纹强行续用。新Task不是新数据库或新平台实例。

## 科研方案与真实验收

100W完整plan_object的规范SHA256保持：

`952ca6d65c43bec8316bf44850b7e9a34d68c96405dccf8261d0765fcb6a7f42`

两个入口独立、各−45°～+45°；五组顺序为(0,0)、(-45,-45)、(-45,45)、(45,-45)、(45,45)。目标仍最小化solid_heater的volume-max temperature K；NONE、100W功率、原Gate、物理设置、5次试验+1次独立复算、600秒及最大总迭代15000均未变。

| 任务 | 身份/结果 |
| --- | --- |
| 100W视频Task | `p1-task-3ca8e670abce45ab89d86247ccd40c1f` |
| 35孔视频Task | `p1-task-133f9d2bfdd541a3a9ad481bdbe6b9c5` |
| 100W模型 | model-2db79601e9b12364d8dd1368，Case SHA dd85338d…，Data SHA 9406eb6d… |
| 35孔模型 | model-b9d66e5cb10ac3a018b84e34，Case SHA 9938feb9…及原input/燃烧表 |
| 计划 | `execution-d354c1514a364181934977f9ebc74af7`，simulation_status为PREPARED |

真实过程：35孔先建立自己的MCP/Case连接，确认空闲后正常释放；100W建立另一个独立连接并加载配对Data，simulation_scan读取两个入口和solid_heater；随后通过实际DSH注册工具接口，用新扫描回执及原plan_object生成上述计划。未通过模型对话提交科研消息，也未调用simulation_submit。

PATH_OUTSIDE_WORKSPACE修复保留并已在current生效：本次真实回执位于current/evidence/ui-v05下、workspace之外，仍通过该显式证据根的safe_path校验。Task/Session、源码、代际、文件哈希、新鲜度及目录穿越/Junction校验不变。没有关闭Gate或复用旧扫描/结果冒充新计算。

验收时100W已连接、扫描并准备成功；35孔会话已正常释放；Worker活动/排队/全部Job计数均0；原始资源哈希不变。证据位于 `D:\dsh-fluent\evidence\current-consolidation-20261027`：`real-acceptance.json`、`normal-idle-handoff.json`、`position-independent-connection.json`、`real-simulation_scan/prepare/status.json`。验证脚本一次因SQL查询未显式排序而断言失败，按事件ID核对后确认实际调用顺序正确；没有重新提交Job或修改实验。

## 测试与剩余边界

- 后端全量离线：**497通过、4跳过**，75.04秒（final-04.xml/log）。4跳过为可选vendor缺失；未运行network及两个收集时接触原生实例的集成模块。
- 启动器Origin头修正后聚焦发布/资源回归：**10通过**（release-05.xml/log）；此前相关聚焦23项通过。
- 前端：**4通过**，构建成功。
- 正确Python为原主工程envs/python/Scripts/python.exe，现有pydantic/pytest可用；测试使用独立basetemp。没有安装新依赖或放宽OS/AppContainer权限。
- 覆盖许可证诊断、未知进程不接管、活动/未保存/不确定状态不回收、正常断开失败保留、模型与Task隔离、重启扫描路由稳定、发布源码/测试报告防篡改，以及原Runner/Gate/预算/路径防护回归。

仍然存在且保留的边界：Student只能同时一个solver会话；活动/未保存/未知会话不能自动回收；连接预算和快照新鲜度到期必须重新扫描准备。35孔历史科学未收敛问题未处理。PREPARED不代表CFD或Gate已通过，本轮没有真实求解结果。

## 用户操作与回滚

1. 双击根CMD或桌面快捷方式，进入唯一18838平台；默认是上述100W任务。
2. 查看“Fluent实验副本”中的计划ID、五组角度及预算，然后由用户亲自点击“运行计划”。若录制前连接已超时，让DSH按原confirmed-plan-object.json重新扫描/准备，不调整方案或自动提交。
3. 拍35孔时选择它自己的Task。系统只正常释放可确认空闲的100W会话；有未保存/计算状态时保留并报告，不能共享两案例原生会话。

当前Git检查点 `checkpoint/pre-current-consolidation-20261027` 指向71af69a4；旧入口和文档备份在启动归档中，前平台构建记录在原数据目录platform-releases中。需回滚时先核实无活动/未保存状态并正常释放，通过合格发布恢复相容源码/构建；不要在运行中重写源码、修改原生指纹或删除原数据目录。历史Git对象库和保留工作树不得当作重复数据随意删除。
