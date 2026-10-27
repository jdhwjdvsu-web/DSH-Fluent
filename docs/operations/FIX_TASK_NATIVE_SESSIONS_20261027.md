# 原生会话资源与任务隔离修复（2026-10-27，Asia/Shanghai）

已修复网页实例共享原生会话单例及连接状态串用问题。100W、35孔分别完成真实Fluent连接和只读对象核验；本轮初始化、参数修改、求解Job、求解迭代、模型推理请求均为0。原始Case/Data及已有模型资料哈希未变。

主源码为 `D:\dsh-fluent\workspace\session-isolation\20261027\source`；网页18838、专属Worker18839。根 `Start DSH Fluent Live.cmd` / `Start DSH Fluent Web.cmd` 复用同一幂等启动器，默认打开100W录制任务。旧源码、Task/Session、对话、失败记录及数据全部保留。

## 发现与证据

1. 旧 `Controller.native` 是整个网页实例共享的一个OwnedNative。`OwnedNative.connect` 正确拒绝不同Task/Session/Case接管，但上层没有为新Task分配独立实例。点击“加载模型”创建的只读Task仍持有连接，之后科研Task即使选择同一模型也连接失败。
2. 实际占用者是 `p1-task-89a939480af74494bd2954a344ed3432` / `simulation-3e810e1b46e84783b4cf9a6de99316fd`。目标为“读取当前Fluent模型……不修改参数、不初始化、不求解”，绑定100W Case+Data（model-2db79601e9b12364d8dd1368）。原生观察进程28920/40568，Fluent主进程20040/54452，MPI进程52276/84740。它只有一次配对Data加载回执，没有后续参数写入或求解；主实例无活动消息、Campaign、Worker Job。
3. 报错任务为 `p1-task-7e6646dbfa1a4ddfa0792bbb5ed4e929` / `simulation-2669b03dba9042c58ebda9857d5cca3c`，同样绑定100W。事件146、182、211、240重复返回 `NATIVE_SESSION_OWNED_BY_OTHER_RESOURCE`，却被标为recoverable=true。不是Fluent进程存在就能接管，也不是原始Case被操作系统锁定。
4. 旧project_model按model_id借用其他Task的“已连接”状态；前端加载判断只看model.loaded，因而同模型新Task可能误认为自己已经连接。选择另一个模型时，旧目标文字也没有清空。现已修复。
5. “为什么是35孔”：18836保留的r2旧任务 `p1-task-c627421f0e1144fc9a0b98e1cde5e3d3`，目标确实是35孔基线/候选优化，消息状态为RUNTIME_LOST；它不属于18838主实例。本轮主实例5个既有Task均绑定100W，原录制目标在af7cadee…，最新7e6646…的目标文字则是“改变小孔的角度”。没有发现当前主实例把100W实际路由到35孔Case或执行35孔Job的证据；旧网页任务和目标/连接状态投影混淆应与真实模型串线区分。不能仅从“小孔”措辞宣布模型已被替换。

上述只读审计及数据库备份见 `D:\dsh-fluent\evidence\session-isolation-20261027\inventory-before.json`、`task-projections-before.json`、`agent-before.sqlite3`、`native-host-receipts-before.json`、`native-session-before.json`。

## 正常释放与最小修复

确认89a939…仅为已完成的只读加载任务后，通过该拥有者的 `/api/ui/tasks/{task}/capability/disconnect` 正常调用MCP disconnect，再完成其专属观察器清理；没有手工强杀Fluent，释放后无残留Fluent进程。证据为 `normal-release.json`。没有关闭r2或来源不确定的共享服务。

修复继续复用原OwnedNative、MappingRunnerAdapter、Job Controller、Worker、Runner、Gate和独立复算，没有新建Agent、Runner、权限或审批系统：

- Controller按 `(task_id, session_id)` 管理独立OwnedNative；连接、扫描、计划编译、后台Campaign、预算、关闭和状态查询均显式取当前Task的实例，不以“当前全局案例”路由。
- 每个Task/Session在 `workspace/.../task-resources/<task>/<session>/` 下拥有独立Case/Data/input/PDF副本。清单绑定原模型版本、源路径及内容哈希；已有副本变动会被拒绝，不覆盖修复，不覆盖其他任务或原始资料。
- 保留原最终资源归属检查；若调用错误实例，返回实际owner/requested身份，错误码明确为NATIVE_SESSION_OWNED_BY_OTHER_RESOURCE，recoverable=false，只有资源状态改变后才重试。不会盲目接管或清除其他任务的状态。
- 单资源启动串行，避免同一任务两个并发连接交错；原操作账本改为按Task加锁，活动任务不会阻止另一任务检查/分配自己的资源。同一Task内幂等、不确定写入、预算及禁止重放不变。
- UI和工具断开只释放自己的实例；活动Campaign禁止断开；停止后的Task仍可通过正常资源释放接口清理。应用关闭仍按原资源义务清理已拥有的实例。
- 模型列表不把别的Task的原生状态当成自己的连接；具体Task投影只显示其自身状态。前端加载检查Task身份，切换模型清空旧目标。workbench_context明确按绑定模型和扫描判断能力，不因“孔/倾角”等词推断另一个案例。
- 新主运行使用新工作区和新的原生DSH Task/Session，未修改旧原生身份指纹以强行恢复；旧研究对话没有复制进新的100W目标。默认启动指向100W任务，35孔有单独Task。

## 真实连接验收与许可证边界

100W真实读取确认存在 `ambient_inlet_plus`、`ambient_inlet_minus` 和 `solid_heater`；35孔真实读取确认存在 `wall-liner`。两个模型使用不同Case哈希、不同Task/Session、不同副本目录和不同MCP端点。断开/失败没有替换另一任务的资源。

尝试让35孔在100W保持连接时独立启动，Fluent Student明确返回：**Maximum licensed number of demo users already reached**，cfd_solve_level2许可被拒绝。该次失败保留在 `real-position-connect-error.json`、`real-isolation.log` 及原生stderr/许可日志；没有用作“并行连接通过”的证据。失败后再次读取100W原生对象和身份，确认原连接仍然可用，未被接管。

随后完成100W只读核验并正常释放，使用新的独立35孔只读Task验证连接/对象，再正常释放35孔，最后重新连接原100W任务用于录制准备。没有删除或重置失败Task的UNCERTAIN账本，没有自动重放失败连接。**实际通过的是分别连接和隔离验证，不是两实例同时占用当前Student许可。** 使用35孔时应先正常释放空闲的100W连接；如存在活动求解或未保存状态，保留它并等待可用许可，不通过强制终止腾出许可。

最终证据 `real-isolation-sequential.json`、`real-sequential.log`、`real-thermal-native-read.json`、`real-position-native-read.json`、`thermal-preserved-after-position-license-failure.json`，均在本轮证据目录。

| 资源 | 验收完成时状态 |
| --- | --- |
| 100W Task | `p1-task-f2ff7aed9acc478589879ed1ab14df5f` |
| 100W DSH Session | `simulation-d65fed653ce64b808d08cfb678fe1fbe` |
| 100W模型 | `model-2db79601e9b12364d8dd1368`，Case+Data，Case SHA dd85338d…，Data SHA 9406eb6d… |
| 100W原生连接 | CONNECTED，只读准备；专属MCP为127.0.0.1:4566；Fluent主进程18708/61328、MPI43640/53160属于同一并行Fluent会话，并非四个案例 |
| 35孔验证Task | `p1-task-71daa637f374469c948a23ec88b4faf5` |
| 35孔DSH Session | `simulation-8d36efe2e4d14845ba378b7386c5476d` |
| 35孔模型 | `model-b9d66e5cb10ac3a018b84e34`，Case+input+燃烧表，Case SHA 9938feb9…；验证端点127.0.0.1:9935已正常释放 |
| 许可拒绝的独立35孔Task | `p1-task-5e36b1be7efe4f3bb88639ac9b933851`，失败记录保留，未复用/重放 |
| 主网页 | 启动进程72340，监听进程23808，18838，HTTP200 |
| 专属Worker | 启动进程17072，监听进程74944，18839，健康，活动/队列/全部Job计数均0 |
| 已退出旧主进程 | 网页85128/57392、Worker56676/78512；旧主关联的DSH桥/子进程也已正常退出 |
| 保留历史服务 | r2网页24556/87508（18836）、Worker84588/50980（18837）；共享MCP16112/30524（18000）及Worker58656/62640（18002），未接管或重启 |

PID/端点为检查时快照。原有有限连接预算仍生效，空闲预算到期会正常释放；这不是新的人工授权。再连接同一Task会建立它自己的新原生实例，不能接管其他任务。

## 自动化测试与未做项目

- 最终全量离线：**472 passed、4 skipped、30 warnings**，101.68秒，见 `final-04.log/xml`。4跳过为缺少可选vendor checkout；未运行network标记及两个收集时触碰原生实例的集成模块（`test_native_integration.py`、`test_subdirectory.py`）。
- 新隔离验收及相关回归45项通过：不同模型/同模型多Task不同实例与副本，状态不串用，释放不影响另一任务，停止后正常释放，活动Campaign不得终止，篡改副本不得覆盖恢复，资源冲突不可盲目重试，以及另一Task活动不阻塞本任务资源操作。
- 原通用100W与35孔计划、Runner调用链、Gate、预算、独立复算和保存重载离线回归仍通过。
- 前端构建成功，4项测试通过。切换模型清目标及按Task判断加载状态属于本次前端修复。
- 初次隔离工作区遗漏忽略的冻结安全收据，补齐原收据；首次全量仅因证据父目录未创建而有1项写文件失败，创建本轮证据目录后完整重跑通过。未修改安全策略或放宽测试断言，失败日志保留。
- 实际DSH SDK初始化及68工具注册通过，未发送任何科研消息或模型请求；新主Task消息数0；Worker Job数0。真实初始化、参数写入、保存重载、求解和结果验证本轮未运行，不能由本轮连接验收宣称CFD成功。

原 `src/dsh_fluent/runner.py`、`controller.py`、`validity.py`、DSH原生桥、P3 sandbox及credentials未改。原始文件保护、已有Gate、预算和真实证据要求继续有效。

## 修改文件

相对于主源码目录：

| 文件 | 用途 |
| --- | --- |
| `capability_unlock/sessions.py`（位于src/dsh_simulation_agent，新） | Task副本清单和显式会话选择；复用OwnedNative |
| `capability_unlock/app.py` | 会话容器、Task状态投影、安全释放及关闭 |
| `capability_unlock/native.py` | 单资源连接串行、归属冲突详情、资源证据记录 |
| `capability_unlock/resources.py` | 结构化资源冲突异常，沿用写前安全拒绝类型 |
| `capability_unlock/tools.py` | 显式Task路由、不可盲目重试错误、按绑定模型研究提示 |
| `capability_unlock/operations.py` | 保留原账本，按Task串行 |
| `capability_unlock/execution.py`、`model_execution.py`、`position_execution.py` | 统一编译/后台执行引用各自Task实例；算法、Runner和科学适配契约不变 |
| `src/dsh_simulation_agent/ui_v05/app.py` | Task资源投影传入Task身份 |
| `apps/web/src/main.tsx` | 清理切模型时的旧目标，加载判断核对Task |
| `scripts/launch_primary.py`、`deployment/Start DSH Fluent Live.cmd` | 新主工作区及兼容启动入口 |
| `tests/test_task_native_sessions.py`（新） | Task隔离与生命周期验收 |
| `tests/test_capability_v3.py`、`test_development_upload.py`、`test_fgm_resources.py`、`test_m2_report_diagnostics.py`、`test_m3_report_platform_contract.py`、`test_universal_execution.py` | 原测试显式选择目标Task实例；不再测试共享单例 |
| 本报告 | 发现、验收、状态与回滚记录 |

源码之外更新根AGENTS/PROJECT_MEMORY、Live/Web启动入口及旧r3兼容启动入口，根目录保存本报告副本。修改前副本在本轮证据目录的 `entrypoints-before/`。没有修改其他项目或r2安全约束，凭据、模型、运行时依赖和数据库未提交Git。

## 录制入口与回滚

双击 `D:\dsh-fluent\Start DSH Fluent Live.cmd`，默认打开：

`http://127.0.0.1:18838/?task=p1-task-f2ff7aed9acc478589879ed1ab14df5f`

页面应显示100W Case+Data及双入口散热目标。预算到期时可点“连接与读取”重新建立该任务自己的连接。随后让DSH扫描/准备计划，确认模型、两个独立角度及预算，再由用户启动已有“运行计划”；本轮没有替用户开始求解。

35孔需使用它自己的任务链接：`http://127.0.0.1:18838/?task=p1-task-71daa637f374469c948a23ec88b4faf5`。当前Student许可下，先正常断开空闲100W，才能加载35孔；不在100W任务中切换Case或混用它的计划ID。旧18836是历史35孔入口，不用于本次100W录制。

修改前Git检查点 `checkpoint/pre-session-isolation-20261027` 指向 `0adcc03dd208369ad51520b0b1da0b6aee4c5258`；修复分支 `codex/fix-task-native-isolation`。旧20261026工作区和资源完全保留。回滚先确认新任务无计算/未保存状态，正常释放并关闭服务，再恢复证据备份中的入口；不要改写运行中源码或删除原生身份文件以复用Session。回滚将重新带回单例问题，不能冒充已修复版本。
