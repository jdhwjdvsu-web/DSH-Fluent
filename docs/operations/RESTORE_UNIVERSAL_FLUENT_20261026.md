# 通用 Fluent 执行入口恢复记录（2026-10-26）

本轮完成的是通用执行入口恢复。没有新建 Agent、Runner、审批系统，也没有执行真实 Fluent 求解。当前主源码为 `D:\dsh-fluent\workspace\universal-execution\20261026\source`，主网页为 `http://127.0.0.1:18838/`，专属 Worker 为18839。根目录 `Start DSH Fluent Live.cmd` / `Start DSH Fluent Web.cmd` 均调用这个实例的同一幂等启动器。

## 根因与修复边界

此前审计发现：通用 Runner、MappingRunnerAdapter、Job Controller、Worker 和 Gate 都还存在；失联的是 DSH 当前入口到通用计划编译器的连接。旧 P2 工具没有出现在当前工具集，公共 Broker 的唯一可信计划生产者被绑定为35孔原生基本模式：四个位置变量、wall-liner目标、固定基线/候选两点。Worker准入同时只接受该模式，且全局额度固定为两次。因此100W模型能够读取，却无法生成进入现有执行链的有效计划；自然语言计划也曾被误当成计划ID。

历史上10月20日的100W成功记录是固定基线及独立复算成功，不能证明两个入口角度优化已完成。10月21日 capability-unlock-v2 工作区开始不再携带原 P2Tools/p2_api；10月26日 native-basic 接线进一步把当前入口收窄到35孔固定两点。此前 `1f242ce1` 清理审批后，没有修复这一计划生产者缺口。本次从该提交继续修复，不把旧结果回放为新实验。

改动前建立标签 `checkpoint/pre-universal-execution-20261026`，指向 `1f242ce1555204bc27951f6d5405570d8229c7ee`。分支为 `codex/restore-universal-fluent`。旧 lease-handoff/r3 源码、工作区、Task/Session、数据库和实验数据保留；新主工作区使用独立模型副本及新的Task/Session。

## 统一调用链

```text
同一个原生 DSH 主控
  fluent_connect → simulation_scan（实际模型只读扫描）
  → simulation_prepare(snapshot_id, plan_object)
  → plan_id
  → simulation_submit(plan_id)
  → ExecutionBroker
  → MappingRunnerAdapter
  → FluentJobController / FluentJobClient
  → SingleWorkerJobService / JobStore / FluentJobExecutor
  → 原 FluentExperimentRunner
  → 原 Gate / 原独立复算
  → simulation_status / simulation_results / simulation_verify
```

扫描复用原 strict_read_only 模型扫描代码，发现当前参数、原生报告、物理设置和角度方向分量；同时登记到 model_inspect 可读取的模型能力目录。实际快照、原生回执、Case/Data、代码版本、Task/Session及原生状态代际绑定并校验，不能用自行拼接的快照或过期状态进入执行。

`plan_object` 是结构化对象，其 proposal 使用既有 SimulationTaskObject 模式；DSH可通过 capability_operations 获取完整模式。`simulation_prepare` 编译并返回明确的 `plan_id`，本身不提交Job。提交、状态、结果和验证接口使用该ID，禁止把说明文字或对象当成ID。网页显示计划类型、ID、Trial/复算/迭代预算及真实Job状态，已提交的计划不能由同一按钮重复启动。

35孔的原四变量、wall-liner目标、原生导入/标记和基本模式科学要求移动到模型适配器 `position_execution.py`，保留原能力；模型扫描识别到对应原生控制后才选用它。其既有固定两点、无额外独立复算契约仍是该适配器的科学配置，不再是公共入口或Worker的通用限制。

其他模型通过 `model_execution.py` 进入现有通用编译器。公共执行入口没有硬编码100W、35孔、入口名称、solid_heater或Case身份。100W历史求解/热稳态/Gate约定作为配置保存在 `config/fluent/scientific-presets/thermal-continuation-reference.json`；以Case/Data内容哈希匹配并校验。文件包含历史契约配置，没有历史结果。旧配置里的绝对路径/端点是参考资料，实际编译使用当前独立副本、当前拥有的连接和当前专属Worker。

## 100W两个角度与科学契约

两个变量分别绑定 `ambient_inlet_plus`、`ambient_inlet_minus`，复用既有注册映射 `inlet_direction_angle_xy.v1`，为各变量生成独立映射ID及独立XYZ目标；相同原生参数被两个变量重复写入会被拒绝。

- 两者任务范围均为 −30°～+30°，单位deg，先验为NONE。
- 角度是Fluent笛卡尔XY方向：+X为0°，绕+Z逆时针为正，Z分量为0；这是全局XY角度，不是两个面的法向夹角。
- 映射为 `(x, y, z) = (cos(θπ/180), sin(θπ/180), 0)`。两个入口使用各自θ，不把一个角度或一组向量复制给另一个入口。
- 扫描读取实际XYZ，要求完整、单位化且Z为0；原始角度由atan2(y,x)反算。计划初始值必须与实测一致，不能凭空假设。历史100W基线为两入口(1,0,0)，对应0°/0°；录制前仍须重新扫描确认。
- 示例候选 +20°/−10° 分别得到约 `(0.939693, 0.342020, 0)` 和 `(0.984808, −0.173648, 0)`；离线测试验证分量独立且正确。既有Runner代码生成器保留写入后的原生XYZ读回及不一致报错；本轮没有在真实Fluent中执行该写入。
- 优化目标为 solid_heater 的 volume-max temperature，单位K；温度原生单位也必须实测为K、scale=1、offset=0。
- 保留100W功率及其他物理条件，不新增功率或其他物理量为优化变量。匹配配置要求保留原1000步起始求解、none初始化/配对Data续算、原迭代扩展策略、残差、质量守恒及100W热稳态Guard；不得在准备时弱化Gate。独立复算复用原实现、重载基线，不继承候选求解状态。

对于尚未识别的报告、单位、方向或未满足的数值契约，工具返回具体缺项，不制造通过证据。真实模型扫描是否完整、配对Data续算是否合适，仍需用户启动实际Fluent后确认；可复用 fluent_initialization_diagnose 检查，不强制把100W改成35孔的hybrid初始化。

## 预算与证据

Trial次数来自计划，不再在公共执行层固定为两次。固定点计划要求点数等于max_trials；优化继续复用原Optuna实现，使用有限max_trials和时间。独立复算额外占用一次预算，在提交前纳入总数。示例：仅基线+独立复算=2个Job；基线+一个候选+最佳点独立复算=3个Job。35孔既有两点契约仍为2个Job。

Broker在启动前保留整个计划的迭代和时间额度，逐Trial/复算防重试；Worker继续保留独立资源上限，并从持久JobStore核对每计划次数及预算不被改写，重启后也不能多提交一次。不同计划不再误共用一个已耗尽的两次额度。任务停止、失败后状态不确定、幂等ID、原始资源/证据变更仍会阻止重放，这些不是人工授权步骤。

基线Gate失败会停止固定点链，不继续候选或复算。结果查询返回新计划的持久Job、Gate和结果路径。`simulation_verify`读取/核验提交时已预算的独立复算回执，本身不会偷偷发起另一次未预算求解。只在真实完成且Gate与独立复算合格后才能报告BEST_VERIFIED；历史328.1621301873353K仅作为历史审计资料，未进入新工作区结果。

## 修改文件与复用模块

以下路径相对于主源码目录：

| 文件 | 修改用途 |
| --- | --- |
| `src/dsh_simulation_agent/capability_unlock/model_execution.py`（新增） | 实际扫描、快照登记/校验、模型绑定和既有通用计划编译器接线 |
| `src/dsh_simulation_agent/capability_unlock/position_execution.py`（新增） | 从公共Broker迁出的原35孔计划适配器 |
| `src/dsh_simulation_agent/capability_unlock/execution.py` | 统一准备/提交/查询；复用同一个固定点循环、Runner/Gate及独立复算；计划预算 |
| `src/dsh_simulation_agent/capability_unlock/tools.py` | 六个通用工具注册、完整结构化模式、能力目录登记、可信运行资产路径 |
| `src/dsh_simulation_agent/capability_unlock/operations.py` | 以计划核算实验迭代额度，保留幂等和不确定状态约束 |
| `src/dsh_simulation_agent/capability_unlock/app.py` | 网页真实Job状态投影及模型Data状态说明 |
| `src/dsh_simulation_agent/ui_v05/domain.py` | 从持久快照恢复模型能力目录 |
| `src/dsh_simulation_agent/native_standard.py` | 创建新独立原生边界目录的父目录；原生策略不变 |
| `src/dsh_fluent/pre_simulation/variables.py` | 既有规范角度映射支持独立变量ID |
| `src/dsh_fluent/mapping_runtime.py` | 校验上述独立映射仍与既有注册映射一致；不开放任意映射 |
| `src/dsh_fluent_worker/job_service.py` | 持久化每计划预算检查及幂等复用 |
| `config/fluent/scientific-presets/thermal-continuation-reference.json`（新增） | 迁入原100W求解/Gate配置，无结果和新工作流 |
| `apps/web/src/components/DevelopmentPanel.tsx` | 计划ID/预算/Job结果展示及防重复提交 |
| `scripts/run_primary_worker.py` | 去除固定2次全局上限，保留资源上限和单Worker |
| `scripts/launch_primary.py` | 新主工作区，继续使用原幂等启动器 |
| `deployment/Start DSH Fluent Live.cmd` | 主入口指向新源码 |
| `AGENTS.md` | 去除把本次维护范围误当未来科研禁令的旧提示 |
| `tests/test_universal_execution.py`（新增） | 同入口双模型、原Gate契约、独立角度、真实内部执行链及预算离线验收 |
| `docs/operations/RESTORE_UNIVERSAL_FLUENT_20261026.md`（本文件） | 修复、测试、启动及回滚记录 |
| `deployment/pre-universal-entrypoints/AGENTS.md`、`PROJECT_MEMORY.md`、`Start DSH Fluent Live.cmd`、`Start DSH Fluent Web.cmd`、`Start Lease Handoff Development.cmd`（新增备份） | 根维护说明及外部启动入口的修改前副本，供回滚 |

源码树以外还同步更新了 `D:\dsh-fluent\AGENTS.md`、`PROJECT_MEMORY.md`、`Start DSH Fluent Live.cmd`、`Start DSH Fluent Web.cmd` 和旧r3目录的 `Start Lease Handoff Development.cmd`。根目录保存本报告副本。这些说明明确当前入口及当前授权范围，保留历史记录；不修改其他项目约束。运行配置、凭据、依赖、模型副本、数据库和证据不进入Git。

原 `runner.py`、`controller.py`、`validity.py`、`p3/sandbox.py`、`credentials.py`、`services/dsh-bridge/native-standard.mjs` 与旧主源码物理文件逐字节一致。复用了原模型扫描/参数规则/报告目录、SimulationTaskObject、compile_resolved_experiment、MappingRunnerAdapter、FluentJobController、JobStore、FluentJobExecutor、FluentExperimentRunner、Optuna、Gate及独立复算，没有第二套实现。也未恢复R/D/E、Grant、审批指纹或LIVE授权租约。

## 自动化验收与实际范围

证据目录：`D:\dsh-fluent\evidence\universal-execution-20261026`。

- 后端最终全量离线回归：**467 passed，4 skipped，30 warnings**，73.06秒，见 `final-11.log` / `final-11.xml`。4项为缺少可选vendor Git checkout的测试；警告来自依赖弃用和Optuna实验特性。
- 使用 `pytest -m 'not network'`；另显式排除 `tests/native_standard/test_native_integration.py` 和 `test_subdirectory.py`，因为它们收集时即读取实例并生成原生集成证据，不能作为本轮离线验收执行。没有把网络或真实原生求解测试记为通过。
- 前端 `npm run build` 成功；`npm test` **4 passed**。
- 第一步：100W和35孔均通过相同Broker.compile/通用prepare入口离线生成计划；原35孔原生基本模式、目标和导入/标记约束回归通过。
- 第二步：100W原求解/报告/热Guard/质量Gate契约逐项核对通过；真实MappingRunnerAdapter → Job Controller/Client → Worker/JobStore/Executor → Gate → 独立复算链路通过。仅Fluent边界和RPC传输由离线替身替代。1点+复算产生2个持久Job，2点+复算产生3个持久Job；使用新合成数值，明确验证结果不是历史温度。
- 第三步：两个入口独立角度映射、原代码生成器写后读回检查、候选Runner/Gate接受、复算和计划预算通过；错误别名、非法范围、初值不符、单位错误、热Guard/100W功率/质量Gate被弱化、预算不足、文字冒充对象/ID、资源变更及陈旧快照均拒绝。持久Worker重启后仍拒绝第4个超预算Job。
- 主实例运行就绪检查：HTTP200、实际原生DSH SDK初始化、68个注册工具（含六个新通用工具）、凭据可用、非离线fixture、Worker健康；初始化未向模型发送科研消息，也未连接Fluent。新主Task消息数0、模型请求0、求解迭代0、Worker Job数0；检查时无Fluent进程。原始模型资源哈希未变。见 `primary-readiness.json`。

这些结果证明软件接线和离线科学契约正确，**不代表真实Fluent已经求解成功**。仍需实测：当前版本的模型扫描/温度单位/报告完整性；两个压力入口原生XYZ写入读回与全局坐标符合实际模型；保存重载后的参数和配对Data状态；100W续算、热/质量/残差Gate；独立复算及温度差；35孔真实导入/标记/初始化后验证。真实保存重载和求解本轮没有运行。

## 主实例与保留进程

切换前检查旧主Task无排队或运行消息、无运行Campaign，旧Worker无活动/队列/历史Job，且无Fluent求解进程。旧网页通过内部关闭接口退出，随后只关闭确认归属该旧主实例的空闲Worker。

| 操作 | PID / 端口 |
| --- | --- |
| 保留的新主网页 | 启动进程85128，监听进程57392，18838 |
| 保留的新专属Worker | 启动进程56676，监听进程78512，18839 |
| 退出的旧主网页 | 启动进程24072，原监听进程78916 |
| 关闭的旧空闲Worker | 27280、44972 |

重复调用启动器仍使用同一组新PID。r2未完成历史会话（18836/18837）以及归属不确定的共享18000/18002服务未关闭；没有强行处理不确定任务，也没有声称系统中所有历史实例已被删除。只有18838是现在指定的DSH主入口。PID为本轮就绪检查时记录，重启后可能变化。

## 用户在网页亲自启动的步骤

1. 双击 `D:\dsh-fluent\Start DSH Fluent Live.cmd`。它会为当前主工作区打开带本地登录票据的页面，并选中新的100W任务；不用旧收藏页的登录片段。页面地址为 `http://127.0.0.1:18838/?task=p1-task-af7cadee74a24f8e82aa28f4e797669f`。直接打开无登录态时请用启动入口登录。
2. 在聊天中让同一DSH连接并执行 simulation_scan；也可先点“Fluent 实验副本”的“连接与读取”。连接会启动Fluent读取独立副本，但不等于求解。录制前核对选中的100W模型、报告、两个方向及初始化诊断。
3. 先准备计划。可使用下面的文字，DSH应调用simulation_prepare而不是只输出一段计划说明：

   > 读取当前100W独立副本并执行simulation_scan。先只准备固定基线计划，不提交：ambient_inlet_plus与ambient_inlet_minus分别用独立角度变量，范围均为−30°到+30°，按当前实测全局XY方向反算初值，+X为0°、逆时针为正、Z=0。目标为solid_heater的volume-max temperature，单位K，先验NONE。保持100W功率及其他物理条件，使用扫描匹配的原求解与Gate配置；需要时先做初始化诊断。max_trials=1，另预算1次独立复算，总时间7200秒。返回结构化计划的plan_id、实际角度/方向、目标及总预算；准备完成后先等待我在网页点击运行。

4. 在“Fluent 实验副本”展开计划，检查PREPARED、plan_id、1次计算+1次复算、真实求解/Gate配置。点击该计划的“运行计划”才开始实际基线及其独立复算。也可在聊天中明确要求DSH对该ID调用simulation_submit，二者进入同一链。这是已有的任务启动方式，没有新增人工审批层。
5. 用simulation_status/results/verify或网页Job状态读取真实结果；DSH会话暂时空闲不表示Job已完成。确认新Job成功、Gate通过、独立复算合格及结果证据后再录制候选。
6. 候选计划仍走同一套工具：重新连接/扫描当前副本，准备fixed_points计划，max_trials=2，points为当前原始基线和你选择的一对独立角度（例如+20°/−10°仅为演示，不是优化结论），另1次独立复算，共3个Job，并设置足够但有限的总时间（例如14400秒）。若使用optimization模式，则明确给出N个Trial和1次复算，继续使用原Optuna；不再限制为两个Trial。每个新计划都独立预算，且不得把上一计划历史结果当成本计划的新基线。

如实际Gate无法在预算内通过，应保留失败结果并停止，不自动放宽阈值或扩大预算。不要在启动前承诺降低温度或BEST_VERIFIED。

## 回滚

检查点保留旧主完整已提交源码。新分支内的修复可通过Git回看或撤销；不要在运行进程中直接重写源码。

需要恢复旧运行入口时，先确认新主Task/Worker完全空闲并正常关闭，再从 `deployment/pre-universal-entrypoints/` 恢复根AGENTS/PROJECT_MEMORY与原入口文件（旧r3启动入口恢复到旧r3目录），然后启动保留的r3。旧工作区未删除，新运行证据也应继续保留。回滚到检查点会同时恢复旧35孔入口限制，不能把它当成100W修复版本。
