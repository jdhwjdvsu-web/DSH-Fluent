# 单点诊断原生采集：零迭代验证与发布评审

日期：2026-11-06。分支：`codex/diagnostic-admission-20261106`。本轮代码基线：`7e02bf13`；生产仍为 `d92591aa9516936224aac9c43f2914e9aeabc47e`，未发布。

**结论：零迭代原生 API 验证和隔离回归通过；完整逐步科研采集验收尚未完成。** 已实际加载独立 Case/Data 副本、读取字段、创建原生报告、读回 Courant 1.0→0.5、保存独立文件并校验 SHA256。没有调用迭代或初始化，没有提交真实 Job，没有进入审批，没有修改历史 Campaign 或原始文件。当前没有新的科学 Gate 结果；预备证据状态为 `EVIDENCE_INCOMPLETE`。

## 1. 本轮最小代码差异

在已有单点 v1 上增加采集适配，不增加 Agent、Runner、Worker、调度器或迭代系统。

|代码|变更与目的|
|---|---|
|`src/dsh_fluent/diagnostic_capture.py`|修复 Fluent 返回转义路径时的错误比较；设置前初值读取；限定资格度量；固定适配源码嵌入；保存 ACK 校验；未知计数时保留文件哈希但不生成历史索引|
|`src/dsh_fluent/native_diagnostic_fields.py`|复用原生 solution-variable/field-data/report-definitions，采集分向质量、存储静焓乘积、单侧热流和单元热点；异常保留证据缺失|
|`src/dsh_fluent/codegen.py`|`read_data` 后、数值 setter 前检查 Courant 初值；基础段和扩展段使用相同固定适配；字段快照位于原分段结束后，不增加 iterate|
|原 `runner.py` / `fluent_worker.py`|保存前后检查原会话连续性；记录 Job/Campaign/Trial/Task、输入哈希、实际新增计数、原生索引和数值读回；保存失联不重试|
|原编译器与审批恢复路径|capture 可引用受信任配置 ID `native_profile`；配置按 Case/Data SHA 匹配，其内容和 SHA 进入执行合同、编译指纹和原证据校验；配置变更阻止执行|
|`config/fluent/diagnostic-capture-profiles/100w-native-261.json`|当前输入与 26.1 的明确字段资格、壁面侧选择、采集频率和未完成事项。请求不能提交原生代码或任意表达式|

`thermal_guard.py`、`iteration_extension.py` 和原科学参考配置相对生产没有差异。保留 1000 基础、250 扩展、2500 最大新增、201 点窗口、原阈值和三次审批。普通多点计划没有诊断标记时仍走原路径。

## 2. 真实 API 证据与边界

完整原生请求/回执、关闭凭证、离线复核及哈希索引见本目录 `evidence/`、`FIELD_QUALIFICATION.json`、`EVIDENCE_MANIFEST.json`。原始文件仍保留在隔离分支的 `evidence/native-zero-final/` 和 `evidence/native-enthalpy-probe/`。

最终组合验证实际执行了：读 Data → 读取 Courant 初值 → 设置并读回 0.5 → 创建 report_files/辅助报告 → 读取字段 → 以 continuation 模式检查同一配置 → 保存 Case/Data。请求 AST 审计中迭代、初始化和执行命令调用数均为 0。结束时资源释放成功；原生直接会话 ID/活动文件身份仍是 UNKNOWN，保留原受控载入回执与文件哈希，不捏造原生身份。

|项目|真实测量或检查|资格结论|
|---|---|---|
|最高温、平均温|原生 `volume-max` / `volume-average`，solid_heater、K；report_files：iteration、frequency=1、instantaneous|定义创建和读回通过；每步实际落盘待真实 Job|
|七出口分向质量|`SV_FLUX` 每面 kg/s，真实压力出口；Case 拓扑 c0=fluid_air、c1=外侧；各区 ΣSV_FLUX 与原生 inward-positive 净质量报告相反|当前模型原生 API 通过；不是由净值反推分向量|
|七出口静焓输运|原生 `F_H/SV_H`，J/kg；按质量通量符号分组，乘积 W；保留原始面数组和焓参考温度|原生存储静焓口径可记录；与求解器实际逐面能量输运的等价性未完成，不替代总能量或局部换热|
|单侧壁面热通量|正确 heater c0 侧 `SV_HEAT_FLUX` 是每面 W；除以原生面积得到 W/m²，与 native heat-flux field、原生面积平均报告核对|当前模型原生 API 通过；不重复计入 shadow|
|热点|原生 SV_T 与同一 solid_heater volume-max 一致；SV_CENTROID 与原生 Mesh 的四面体几何中心唯一匹配，取得真正 element ID|当前四面体网格通过；不使用全为 0 的 SV_C_INDEX，不假定数组顺序相同；非四面体/歧义拒绝|
|独立保存|实际 write_case_data 产生 final.cas.h5 / final.dat.h5，独立路径和 SHA256|零迭代副本保存通过；不是已求解 Job 的末场验收|

所有字段快照都是**加载原始 0°/0° 场后的零新增迭代状态**，不是 -45°/-45° 的求解结果，也不是末场。以下数值不得混入下一次新增 1～N 的趋势或 Gate 窗口。

### 分向和单位定义

原生 API 返回 SI：kg/s、J/kg、W/m²、m、K，scale=1、offset=0。质量正方向沿出口原生面法向向外；正反向分组只使用 `SV_FLUX` 的符号。

计算推导为 `m_out=Σmax(m,0)`、`m_in=-Σmin(m,0)`；存储静焓乘积为 `H_out=Σmax(m,0)h`、`H_in=-Σmin(m,0)h`。焓可以为负，不能用焓的符号决定流向。以上乘积是从真实逐面值计算得到，不能称为原生直接输出的分向报告。

补充原生核查确认七出口 backflow_total_temperature 均为 298.15 K，焓参考温度也是 298.15 K。出口 01/04 的反向质量非零，而存储静焓乘积为零；这与参考温度存在一致的解释，但不证明求解器的总能量反向通量为零。

原生后处理 `enthalpy` 与 SV_H 存在差异：01 最大 451.951477 J/kg、04 最大 762.953003 J/kg，其他出口约 2.08～2.47 J/kg。已保留两套实际字段，未用新容差强行声明等价。只读核对安装头文件确认 `F_H→C_H→SV_H` 与 `F_FLUX→SV_FLUX`，没有编写或编译 UDF。

另外创建了各出口原生 `flux-heattransfer` 报告：其无后缀 Net 包含全域 User Energy Source=100 W；真正选定边界分量应保留 `(without-sources)`。本轮明确保留全部分量，没有把约 83～87 W 的 Net 冒充单出口热流。边界总热流与静焓乘积也有小差别；量的定义不同，不能据此认定数值异常或宣称逐面等价。完整原始返回见 `enthalpy-probe-response.json`。

### 壁面与热点

加热体选定侧为 zone 20、37、44、50、58 和 113；最后一项真实名称是 `interface-3_s_54-shadow`，它才是 heater 侧，因此不能简单地排除所有名字含 shadow 的面。

前五个面邻接 fluid_air，最后一个邻接 solid_housing，二者分别记录。加载场中六侧向外热率合计 99.999469589 W，其中固体接触约 94.9665 W；不能将全部六侧或全局 100 W 称为局部对流换热。原生 heat-flux 正向指向所选 c0 区域，heater 向外时取反。wall/shadow 之间约 1e-5～1.2e-4 W 的不平衡作为测量保留，未修改 Gate。

热点实测：cell ID=42541、zone ID=2，坐标 m 为 `[0.5444278755944478, -8.894922691431025e-18, 0.043836539647744505]`；SV_T=327.98937147971975 K，volume-max=327.9893714797198 K。这只是载入初场热点，不是目标点最终热点。

## 3. Courant 与独立保存

从实际加载的 Fluent 读取初值 **1.0**，设置目标 **0.5** 后再次原生读取 **0.5**。路径：`solution.controls.pseudo_time_method_local_time_step.pseudo_time_courant_number`，量纲 1。此次记录证明隔离副本中的真实前后状态；下一次真实 Job 仍必须再次读取，不能直接复用该测量充当新 Job 初值。

Case SHA256：`dd85338d13aeb069645a44550ff5a03eb1ced72e00f17a2567b7944052ee15b8`。

Data SHA256：`9406eb6db44f427357952656ffb64a2d72203a86ad8cb6ed2ddafa0aae26794b`。

实际独立保存路径及完整 SHA256 见 `evidence/readback-and-save.json`。保存后 67427 个 cell 的 SV_T、SV_H 与输入按相同全局 ID 范围逐值完全相等，最大变化为 0；这与零迭代调用审计一致。文件名 final 仅用于验证保存接口，明确标记 `ZERO_ITERATION_API_ONLY_NOT_JOB_FINAL`，Job ID=null。

正式 Runner 中，只有同步执行响应返回且会话连续性通过后才保存；保存响应丢失或缺少明确 ACK，进入原 UNCERTAIN，不重放保存/求解，不接管未知会话。计数未知时可在已确认安全返回的会话中保存文件，但实际新增数保留 null、历史不拟合、证据 INCOMPLETE。文件路径与哈希、输入、Task、Job、Trial、实际计数和停止原因在原 manifest 中关联。

离线复核命令（不会连接 Fluent）：

```powershell
D:/dsh-fluent/.venv-fluent/Scripts/python.exe -B -X utf8 scripts/verify_native_zero_api_evidence.py evidence/native-zero-final --identity D:/dsh-fluent/evidence/review-100w-20261104/input-identity.json --profile config/fluent/diagnostic-capture-profiles/100w-native-261.json
```

## 4. 回归与兼容性

后端/离线 **184 passed**，前端 **35 passed**，TypeScript/Vite build 通过。这是有范围的发布回归，不是仓库所有测试，也不是 Fluent 求解验收。完整唯一用例清单及日志哈希见 `TEST_RESULTS.json`、`evidence/regression.xml`。

覆盖：普通多点/Optuna/独立复算原路径，单点唯一目标与初值分离，原科学合同/审批保护，资格文件指纹与重启恢复，Job 幂等提交，原 Worker 终止检查，基础 1000 与 250 扩展，真实 201 点窗口大小的假边界回放，1000 PASS 早停，文件连续追加及排除载入起点，重复/冲突/空数据、未知计数、日志恢复、保存 ACK 丢失和断线时不保存/不接管。

假求解器的早停只执行一段；需要扩展时执行 1000+250，文件记录新增 1～1250，原生起点 2500 不进入历史。保存发生在停止判定后，不触发额外迭代。字段适配测试另覆盖正反质量与负焓、单位不符、非有限值、质量报告符号不符、wall/shadow 重复、热点口径不一致、ID 歧义和不支持网格时拒绝。

## 5. 发布评审与实验前置条件

**已实现、已测试但未发布**：最小适配、初/目标读回分离、输入匹配资格、原恢复与幂等保护、保存归档。生产没有变更。原始输入和历史证据 84 个文件哈希未变，原 10 个 Job 保留（7 SUCCEEDED、3 ORPHANED）；没有新增真实 Job、没有 CREATED/RUNNING Job，原生会话清理后无 Fluent/cortex/mpi 残留。

**明确待真实 Job 验证**：每一次实际迭代是否均写入报告、真实文件首行/索引、扩展后的真正追加/刷新、无覆盖无重置、原生字段在迭代后的更新与热点变化、结束保存时字段/计数与该 Job 的对应、采集开销能否纳入原 2700 秒预算。本轮零迭代不可能完成这些测量，不以假求解器代替。

**当前字段证据限制**：出口记录的是定义清楚的原生存储静焓乘积，尚未完成其与求解器实际逐面能量输运的等价性资格。辅助面字段目前每个原分段结束采一次（基础 1000、各 250）；温度原生报告每步记录。不能把段末快照包装成每步出口/壁面/热点历史，也不足以单独证明回流与温度漂移的因果关系。若后续需要更高频面字段，需先资格验证原生导出机制并在原审批中明确采样与预算；本轮不增加求解分段或后台执行系统。

**发布建议：暂缓作为“完整科研证据已经验收”的能力发布。** 已完成的代码和原生证据可审阅；先明确并完成焓流口径资格，再由原平台形成正式计划。文件中的静焓度量不能被配置成未经资格的 solver-energy 度量；编译器会拒绝缺失的 required_metrics。后续首次真实 Job 负责逐步/追加验收，若缺失则保留原 Gate 明细并标记 EVIDENCE_INCOMPLETE，不能通过多迭代或放宽阈值补成 PASS。

下一实验科学约束不变：真实初角 0°/0°、目标 -45°/-45°、同一 Case/Data SHA、NONE、100 W，仅 Courant 1→0.5；1000+250 至最多 2500，2700 秒，原 Gate。按计算最多有 6 个扩展段；1000 PASS 即正常停止。仍是单点，不产生 BEST_VERIFIED，不自动扩展为寻优或独立最优复算。

本轮**没有生成可执行 PlanObject、没有 Task/Job/审批 ID、没有进入真实三阶段审批**。`PRECONDITIONS.json` 是科学约束与前置清单，不是执行计划。真实初值与目标在后续三阶段材料中分别保存；任何科学/采集定义变化按原规则重新审批。
