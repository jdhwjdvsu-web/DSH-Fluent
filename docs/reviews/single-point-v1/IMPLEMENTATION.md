# 单点诊断工作流 v1：隔离实现及验收边界

本轮仅使用 `codex/diagnostic-admission-20261106`，复用已有de858db3准入实现。生产仍为d92591aa，未发布、未启动Fluent、未提交真实Job，也没有写入真实审批或历史Campaign。

## 1. 架构与代码差异

两类实验共享：原Task/Session、先验/映射/执行三次审批、PlanObject、编译器、模型参数映射、ExecutionBroker、Job Controller、Worker、FluentExperimentRunner、科学Gate、幂等与恢复、报告接口和归档。

```mermaid
flowchart LR
  T[Task与真实模型扫描] --> P[先验审批]
  P --> M[映射审批：初值/目标/数值变更/监测]
  M --> C[原计划编译器与编译指纹]
  C --> E[执行审批]
  E --> B[原ExecutionBroker]
  B --> J[原Job/Worker/Runner]
  J --> G[原科学Gate]
  G --> A[原归档与报告]
  A --> O[多点：合格集合/最优与复算]
  A --> D[单点：假设验证记录/证据完整性]
```

复用PlanObject已有可扩展bindings字典，增加保留键`__diagnostic__`，不改变原工具JSON schema。内容必须为：kind=`single_point_diagnostic.v1`、非空hypothesis、solver_changes、capture。普通计划没有该键时走原路径；上轮的`diagnostic_inlet_direction_angle_xy`保留为兼容入口。

示例结构（仅接口说明，不是已批准执行计划）：

```json
{
  "__diagnostic__": {
    "kind": "single_point_diagnostic.v1",
    "hypothesis": "同点降低伪时间Courant是否减弱温度慢速往复",
    "solver_changes": {
      "thermal_guard.pseudo_courant": {"initial": 1.0, "target": 0.5}
    },
    "capture": {}
  }
}
```

显式诊断必须是fixed_points、恰好一个完整点、max_trials=1、verify_best=false。它允许目标与真实初值不同，但原resolve_mapping对扫描初值、单位、参数域和独立控制的校验不变。native_initial、approved_target、求解结果parameters分别保留；数值读取另有diagnostic_numerical_readback。恢复时重新构造并校验相同payload及指纹。

诊断mapping合同额外绑定假设、目标点、完整solver_requirements和采集合同；改变这些内容会使旧映射审批失效，不能只换目标后复用执行批准。执行批准仍绑定新编译指纹。普通计划的mapping合同、序列化和工具schema保持兼容；测试包含原固定工具指纹检查。

目前通用控制包括：原模型映射支持的参数目标、明确声明的Courant和初始化方式变更。数值变更须匹配合格参考中的initial及当前target；其余Guard字段、残差和扩展策略继续原校验。未登记数值路径直接拒绝，不开放任意settings字符串或代码。未匹配合格数值参考的模型不能伪填initial；其他数值控制需先走原生资格适配。位置专用Basic路径仍保持原两点合同，本轮没有扩大它的权限。

数值初值的来源是合格参考配置，不能当成这一轮已经重新读取的原生Case状态。目标Courant在求解代码中用原生get_state读取并核对；不一致在迭代前拒绝。初始化记录的是实际发出的初始化操作，不能伪称可读取一个不存在的“初始化模式状态”。

单点仍调用原 `_point_records`，不另建调度或Runner。其结果摘要为SINGLE_POINT_DIAGNOSTIC、GATE_PASS/GATE_FAIL或EVIDENCE_INCOMPLETE，保留原Gate明细，**不生成best_status、BEST_OBSERVED或BEST_VERIFIED，不调用独立最优复算**。页面和报告单列初值、目标、实际读回及数值读回。

主要代码：

- `capability_unlock/diagnostic_workflow.py`：诊断合同、数值参考限制、独立诊断摘要。
- `model_execution.py`、`execution.py`：原编译/审批/恢复路径的最小接入。
- `dsh_fluent/diagnostic_capture.py`：报告文件、每步数据解析、最终保存及manifest。
- `codegen.py`、原`runner.py`：采集setup/扩展连续性/结束保存钩子，不改变原迭代管理。
- `diagnostic_hdf.py`：只读已保存面通量/面焓字段，分清加载场和Job末场。
- 原HistoryPage、reports及report renderer：诊断语义与有界证据摘要；不把完整历史数组塞进PDF单个表格单元。

## 2. 采集适配已经实现的部分

原生report_files选定定义，frequency=1、iteration、instantaneous。仅基础段创建一次；250步扩展核对完全相同的定义与文件路径，不重建或重置。setup位于原read_case/read_data及关闭旧report_files之后。运行模式仍是原799+201与49+201，报告每步记录，不通过增加iterate(1)调用改变Runner计数。

目录由原Runner输出路径分配，不能从审批参数任意指定；路径逃逸/重复目录拒绝。报告解析去重但不平均、不补点；载入Data起点排除，缺点、冲突、非有限、列名/顺序不匹配明确失败或INCOMPLETE。采集缺失不能改变原Gate为PASS。

原停止判定已给出终止原因后，才经原validate_code/run_code通道停写诊断报告并执行write_case_data至独立final.cas.h5/final.dat.h5，随后SHA256归档。基础1000步PASS时不进入扩展，仅增加保存动作，不增加求解迭代。保存响应丢失仍进入原UNCERTAIN/no-replay状态，不盲重试。没有可信执行计数不伪造索引。文件解析问题保留INCOMPLETE，不补造测量。

额外数值读回与采集/保存均处于原Job生命周期内，未另加执行进程或预算系统；elapsed_seconds覆盖保存阶段。2700秒预算不能因采集而自动扩大。

## 3. 原生能力验证层级

|项目|本轮真实证据|结论|
|---|---|---|
|Fluent 26.1报告文件字段、write_case_data接口|安装SDK settings_261真实类元数据；无Fluent进程|SDK形状验证通过，不等于运行时验收|
|基础/扩展同定义、每步文件、早停及保存|固定假solver/假settings边界执行测试|协议与归档逻辑通过，模拟记录不是求解数据|
|七出口面质量/面焓读取|按原Case/Data SHA读取真实HDF分区与face IDs|7出口均可读取并分向归约；仅LOADED_INPUT_ONLY|
|新Job的逐步温度文件及索引|没有新Job|待真实原生验收|
|七出口正反向质量/焓的运行时采集|尚无当前Job合格报告或导出资格|未完成；不能用净值替代|
|加热体单侧壁面热通量|未完成side/单位/字段读回校验|NOT_AVAILABLE，不以全局热净量代替|
|热点cell ID和坐标|归约可处理真实坐标与并列最大；未接入原生坐标导出|未完成，不用节点最大值或假坐标代替|
|真实Job结束时保存及SHA|原SDK+假边界测试通过；没有真实保存请求|待原生验收|

真实HDF检查见native-input-field-check.json。它来自原生2500步加载初场，不是新诊断末场或本次新增历史。face SV_FLUX、SV_H经真实ID映射逐面计算；不从净值、回流面积或总热量反推分向量。储存单位及焓参考仍需原生API资格核实，结果明确为raw_storage_directional，不包装为合格新实验测量。负焓不决定流向，按质量通量符号分组；零反向焓不代表无反向质量。

**因此不能声明全部原生采集前置已通过。** 目前报告适配仅接受已登记报告名；required_metrics不能被已登记报告覆盖时，编译拒绝，不生成一个虚假的完整采集计划。七出口运行时分向、局部热通量、热点导出仍需原生适配资格，不会借未验证表达式或UDF凑齐。

后续最小路径：在原报告定义/字段导出体系登记这些度量，核实face法向、质量及焓单位、wall/shadow单侧、热点单元定义；在独立副本上做零迭代API验证，再验证基础及扩展的同定义追加与保存。此轮禁止启动Fluent，因此只完成SDK、假边界和真实已保存输入场验证。

官方API依据：[report_files_child](https://fluent.docs.pyansys.com/version/stable/api/solver/_autosummary/settings/report_files_child.html)、[报告文件格式与频率](https://ansyshelp.ansys.com/public/Views/Secured/corp/v242/en/flu_ug/flu_ug_reporting_sec_monitoring_solution.html)。

## 4. 测试与故障恢复

主回归129项通过：通用/旧角度诊断、原统一执行与版本审批、原固定工具schema、原监控、Runner扩展、HTTP响应丢失、幂等Job提交、Worker终止与未知保护。独立追加原寻优编排/控制器/有效性/Spec回归21项通过，包含既有Optuna与独立复算假Runner测试。

最后采集专项16项通过：包含原生SDK形状、首段/扩展同定义、缺失值、HDF分区、数值读回拒绝、保存响应丢失、待审批持久化恢复、不产生最优状态及原Runner1000PASS早停。专项与主集有重叠，不将数字相加冒充唯一测试数。前端35项及TypeScript/Vite构建通过。

原故障恢复与Job幂等机制未替换。诊断编译持久化后重启恢复，仍等待第三阶段审批；未审批修改目标、数值、Gate或多点混入会拒绝。保存失联沿用原FluentStateUncertainError。测试中的审批与Job全是临时库/模拟边界，不是真实审批或真实求解。

## 5. Courant=0.5实例及正式审批门槛

首例仍为双入口真实初角0°、目标-45°，相同Case/Data SHA，NONE、100W，唯一数值变化C=1→0.5，1000+250至2500新增步、原Gate、2700秒。最终原生读回目前为NOT_RUN，不能填目标值冒充测量。

SCIENTIFIC_BRIEF.json只保存这些科学约束及未完成事项，不是正式PlanObject，也没有Task/Session/审批ID。**按用户要求，原生采集前置未全部通过，故本轮不生成正式执行计划、不进入真实三阶段审批。** 上轮历史APPROVAL_PACKET属于当时草案，不能作为本实现的正式批准或新指纹复用。

正式材料生成前还需：七出口运行时分向采集、局部热通量、热点、原生文件追加/末场保存验收，以及适配资格进入编译合同。其后再由原平台生成先验、映射、执行材料，绑定当前代码及精确科学/采集指纹。1000步PASS正常早停，任何固定长度额外诊断仍需独立计划和三阶段审批。

## 6. 发布建议与未解决问题

本分支不直接合入生产。建议暂不发布诊断工作流为“已原生验收”能力；待上述采集适配补齐后走独立发布评审。可以审阅当前代码差异与离线证据，但不能把SDK/假数据通过等同于100W真实实验通过。

没有改历史Campaign、科学Gate、原多点停止或复算策略。长期两类实验共用执行链的边界已实现；本实例完整原生采集与正式审批仍未完成，真实Fluent计算为0。
