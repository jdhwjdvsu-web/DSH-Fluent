## 2026-10-26：撤销项目自定义审批与单一主入口

用户本轮明确撤销项目自行增加的 R/D/E、Grant、人工审批、执行审批指纹与 LIVE 授权租约，优先于下方历史阶段审批限制。DSH 自主调用 Fluent 工具；保留原始 Case/Data 保护、独立副本、参数与原生状态校验、原生 Gate、计算预算、幂等和不确定写入禁止重放、真实结果与独立验证。不得重新引入审批框架。

当前主源码为 `D:\dsh-fluent\workspace\lease-handoff\20261026-lease-2a3f007e-r3\source`（有独立 Git 检查点）；主网页 `http://127.0.0.1:18838`，专属 Worker 为18839。根目录 `Start DSH Fluent Live.cmd` 和 `Start DSH Fluent Web.cmd` 复用同一主实例。根 `src/` 及其他工作区属于保留历史副本，不是本轮主运行源码，不能误用为已清理版本。

r2 的18836因未完成原生问答任务保留为例外；不自动重放该消息或求解。原任务、Session、历史实验与失败证据均保留，主实例通过新的 Task/Session 引用历史资料，不篡改 DSH 原生指纹以强行恢复。DSH原生安全策略与OS权限策略未改。

本轮只做离线验证、进程整理与服务健康检查，不启动 Fluent 或真实求解。详细清理、测试、PID与回滚记录见 `docs/operations/REMOVE_CUSTOM_APPROVALS_20261026.md`。

# DSH Simulation Agent 项目记忆

更新时间：2026-10-21（Asia/Shanghai）。

## 最新状态：P5 只读研究与草案封存完成，整体 NOT_VERIFIED

用户明确授权P5，覆盖旧P4后停止排期。原DSH/Optuna/PriorFusion/Worker/Runner/Gate/验证器保留，未新建Agent、优化器或压缩器。新增P5只读研究工具和独立Profile，P3共享入口只加P5 namespace、超时配置和官方home层persona合并；原P2.5上下文patch字节不变、Node main循环逐字不变。home层会替换system-prompt配置的行为已由实际事件证实，P5正确合并原suffix与新persona，不改生产Profile。

证据evidence/p5/20261020T154729Z-c16e2b4f。首轮research-42e287ac7074（9模型请求/23工具/6原生查询）有代理约束未说明、拒绝请求消耗加载和封存遗漏native引用等FAIL，完整保留。修正后第二轮research-5fe7fd6a033d（12模型请求/29工具/8原生查询）真实Cloudyz gpt-5.6-sol自选Mixing Elbow，原生cold=1.0、hot=1.2、温度293.15/313.15，能量/SST开启，原生报告集合为空；区分配置单位与未单独读回的native单位元数据、demo范围与批准可行域、面积平均与质量/焓流平均。真实MCP key+双路径错误后自行改单collection读取，未编造成功。

DSH提出有条件的冷流增加降低混合焓温假设，拒绝借用不适用对流/DB关系，mode NONE。初版版本p5-proposal-627f2d4093d744e9bf44144f1b354969，payload f1664846afcd6e20228e4a3bb6da4a49fd6af450ffe103dafa699b132c97f264，仅CONTENT_SEALED_NOT_EXECUTION_APPROVED。Task p1-task-2f76c785e62445d981bf59eb0cd0d703 / Session simulation-7546d08a2ca24c7da2d417c2a1f85aaf，新SDK19708→23648官方指纹一致；机械13项PASS。物理语义和证据诚实性PASS，但不能据此说完整方案PASS：两个NONE固定点、非配对重复和未齐预算/报告/Gate不满足严格先验Optuna对照。恢复后的继任稿遗漏hypothesis.evidence_quality，封存FAIL，模型承认未产生新版本；其后只加错误字段路径诊断并离线15测试PASS，未再做真实模型复验该增补。原优化/先验/复算53离线测试PASS。

P5整体NOT_VERIFIED，先验趋势/效率/V4均NOT_VERIFIED；没有通过原PriorFusion的OptimizationPrior/PriorValidator或获批FrozenPrior。新真实Trial/Job/求解/复算、参数写入均0。缺主科学报告、权威域/单位、数值资格、可行动关系、完整预算与执行合同，不向用户提交不完整批准，也不将未获批准当拒绝。后续先补资格与具体方案再取新批准，不能复用P4/P2额度。报告docs/architecture/DSH_P5_PHYSICS_PRIOR.md、docs/acceptance/DSH_P5_RESEARCH_QUALIFICATION.md、DSH_P5_COMPARATIVE_EXPERIMENT.md。最终索引final-status.json，全部P5失败与旧证据只读。

21534项旧文件、14个未遍历重解析点、原来源234项/Git、旧监听核查；一个旧OS持有platform.lock只核对元数据/进程身份，不声称字节校验。源代码最小扩展有原字节备份。两轮自有MCP/SDK均退出、0新真实Job、无Case/Gate/审批更改、无生产切换/Git提交。P2.6历史trace丢失事故及NOT_RELEASED_EVIDENCE_EXCEPTION永久保留。未进入COMSOL或下一阶段。

## 此前状态：P4 自主原生适配器闭环 V1/V2/V3 通过，V4 未验证

### 最终追加：P4 V3 已获新批准并真实通过

用户之后直接回复批准V2方案2488ceb1866761b88c8c696c25e145d0f70b2b91ccfedb063f500b33d8efd86c。scripts/resume_p4_approved.py重新启动自有进程，先校验全部冻结文件和已staged Bridge字节，不重写原staging；官方buildProfile身份检查和resumeSession正常运行，未删/改身份标记或绕过指纹。Task/Session仍为上述f288原值，代码80fd...不变。原操作DB继续唯一权威，新证据单独存approved-resume-63878884cd14，既有失败/旧批准/旧报告草稿保留。

DSH只调用一次fluent_adapter_test，用自己冻结的adapter7f588...执行原生写入：ambient_inlet_plus总表压0→5Pa并读回5.0Pa。native-exec-b1603b06595443fc91a0285e4c01d81a PASS。可信验证器发现且只发现目标标量变化，其他已覆盖入口/出口/风扇/运行条件/模型/求解方法相同；保存唯一新Case后独立受控重载仍读5Pa，全部已覆盖状态与保存前相同，源Case字节dd853...不变。新输出approved-output.cas.h5 SHA888703e44e4ec169a5cc55fd95333ff91b1322a23228c9fbdac0e34b8b34c242。

原DB恰有1参数写入+1 SAVE_RELOAD且均COMPLETED；approved-independent-review-7d8f903663db.json的18检查PASS，含当前指纹/直接批准/相同SDK身份/新进程/代码未变/原生差异/新保存哈希/重载证明/600秒/清理。批准后保全preservation-95c37d2be0fe.json PASS。DSH最终正确分析单值持久化、比较覆盖范围与V4/全几何网格wall审计未知，没有额外调用或科研/有效范围夸大。

最终本次限定原生参数P4闭环PASS，V1/V2/V3 PASS，V4 NOT_VERIFIED；零初始化/迭代/求解、无新Job、无生产切换。P2.6未放行状态/历史事故不变。唯一批准额度已用完，后续其他写入/求解必须新方案批准。P4到此停止，不进入P5。下文待批准状态是此前过程快照，不得当作最终状态。

用户已明确授权 P4，覆盖历史段落中的旧阶段停止点。固定 DSH 提交/构建、主 Loop、原生上下文机制、原 Worker/Gate/Case/Job 保留；不进入 P5，不自动生产部署，P2.6 仍 NOT_RELEASED_EVIDENCE_EXCEPTION。

P4 证据根：evidence/p4/20261020T134819Z-b030ab34。报告 docs/acceptance/DSH_P4_NATIVE_CAPABILITY_REPORT.md；架构 docs/architecture/DSH_P4_NATIVE_ENGINEERING.md；操作/回退 docs/operations/DSH_P4_START_AND_ROLLBACK.md。新增 p4 原生研究/结构化代理/原生验证模块、P4 Profile，复用 P3 AppContainer/Job、修订/候选 Registry。生成代码无网络/密钥，冻结源码在 RX 运行时；宿主再次校验身份、Case、路径、值、哈希、预算和操作状态。DSH 自己写和修复适配器，Codex 未替它改实验代码。

P4-A research-8b10cb2a5fa5 真实 Cloudyz/gpt-5.6-sol 自主发现100W的 ambient_inlet_plus/minus、表压总压叶路径 momentum.gauge_total_pressure.value、0 Pa/scale1/offset0；可写性、原生上下限未知。真实 Fluent2026R1 新副本受控加载证明通过，直接 Fluent Session ID/活动文件身份仍 UNAVAILABLE/UNKNOWN，不能拿 MCP epoch 冒充。

首次开发 native-development-ddbd31e71b3c：DSH 按显式兼容性故障原样寻址 ambient-inlet-plus，真实 Fluent 返回不存在及相近名称。仅释放自有 SDK，63964→15092，同 Task/Session 恢复后自己查对象/返回结构并修改源码，最终真实读取0Pa；独立验证发现返回父组路径漏.value，因此 V2 FAIL且没有候选，原失败全部保留。后续DSH自己复用前次源码修复、增加待授权write及6个FakeClient测试。只读native错误修复不能冒充已完成write/V3。

最终 native-development-f2885f14bb35：Task p1-task-d36622a17fdd4e81ab097eab79aee48c，Session simulation-0b6f81ab13f74206ad7fb81fdb22c91f，Project dev-711932c448e844ef9f4815a0a626cd36；候选 candidate-d13232467354488dba85c9741ebd53ca。Adapter SHA7f588f7eec80d8dd3d39caf84a9e9bc4cf49cdc424f4c32ac4ba6fae3ee5ea66；源码集合5d84a4bb1ae27774c56f08160a619e813f5c611e1ee7c82b28484a5ba9038cd3。13次真实模型/17次工具，6项DSH测试PASS、严格V2 PASS；验证器除独立实时读取外，还要求同代码/Task/Session/Case的真实查询归档，正确常数不能通过。运行版本80fd1e97f5da318c80651d5489ab5778561c6201e15f01e68a015569194eb274，P25补丁字节不变。

真实审批事故边界要保留：用户批准 edb75e240b59549eebdb9d3d06a15feaa5ee9e91e8d22dd719219c849c85f5a3（native-development-39ff2f05879d副本），但写前完整快照预检失败，执行表为空，0次参数写入/保存/求解。原因本机官方MCP默认5000字符状态上限，setup.models实际5039字符，被省略；批准前未先完成此预检是流程不足。只对新独立MCP配置官方 FLUIDS_AGENT_MAX_STATE_BYTES=65536 后全快照预检PASS，两个固定赋值/保存片段官方validate_code均parse_ok。未改官方源码/旧服务。中间94b6e16fb04b预检PASS但harness因前一失败运行无导出JSON中止，未调用模型；修复为只读读取前一DB，不改历史。

新具体方案2488ceb1866761b88c8c696c25e145d0f70b2b91ccfedb063f500b33d8efd86c，见docs/acceptance/DSH_P4_EXECUTION_REVIEW_V2.md：仅f2885f14bb35新副本ambient_inlet_plus总压0→5Pa、1次参数写入、2核/600秒/0求解，保存新Case独立重载。已提出新批准问题，但答复尚未到；等待结束仅释放自有测试进程，不表示拒绝/批准。V3 BLOCKED_NO_CURRENT_P4_WRITE_APPROVAL，真实write/save/reload均NOT_RUN，V4 NOT_VERIFIED。旧批准不能迁移到新Task/副本/版本；恢复须尊重官方Session指纹，不能强行绕过。

离线6项执行器、16项批准/幂等、3项独立验证器负向与11项P3回归通过，OS镜像安全探针通过；Fixture不当作真实Fluent。4605基线中仅2个获准P3当前源扩展，原字节备份匹配，其余历史证据/Case/Job/Session未变；原目录242文件/Git状态相同，DSH vendor干净。首次保全脚本因Git参数不同误报FAIL，使用原--untracked-files=all复查相同，保留误报收据。旧18000/30524、18002/62640、18010/10396、8795/4612及创建时间未变，8795仍是之前来源未归属的P26候选，不等于放行。本轮自有进程均退出，无新Job、无真实参数写入、无Git提交推送。

## 当前权威路线

用户已指定《DSH Simulation Agent：总体架构与技术实施方案 V1.0》为整体架构指示文档，要求后续实施遵循。原文已逐字节归档：

[总体架构与技术实施方案 V1.0](docs/architecture/DSH-Simulation-Agent-V1.0-2026-10-20.txt)。

后续开始架构或实施工作前，先完整阅读原文。本文用于快速恢复上下文，不能替代原文。与此前 `docs/02-target-architecture.md`、`docs/10-dsh-native-simulation-agent.md` 的建议发生冲突时，以用户采纳的 V1.0 为准；用户后续明确的新指示优先。

## 不变的项目边界

- 全部增量工作在 `D:\dsh-fluent`。原 `D:\Vegapunk`、`D:\Vegapunk-Fluent` 及电脑内原版 DSH 保持只读，不覆盖或迁回。
- 使用新项目独立下载的 DSH，固定提交 `687f282e8625c6b8d11ff58211a90524be2e4317`。
- DSH 是完整模式唯一的 Agent 推理与工具编排主控。现 V3/LangGraph 保留兼容入口，不与 DSH 同时驱动同一任务。
- 保留原五页工作台及现有 Python 领域模块、Fluent Worker/Runner、幂等提交、ORPHANED 处理、质量门禁和独立复算；不重写第二套 Runner。
- DSH 负责智能决策，平台负责授权和确定性验证，求解器提供实际计算。对话完成、Session 空闲与 Fluent Job 完成分别处理。

## 第一版范围：只做 P0 + P1

- P0：只读核查现有代码、固定 DSH、V3、模型桥、Worker、存储和测试；保存基线，明确新旧模式隔离与接口，不影响运行任务。
- P1：一个主 Agent、一个 `simulation-agent` profile；完整 DSH Agent Loop、持久 Session、原生工具注册与平台事件桥。
- 首版工具：能力查询、只读 Case 检查、映射验证、简单数值计算。首版不启动真实求解、不开放自动代码开发、不接入第二求解器。
- 成功标准：真实 Agent 自主连续选择多个工具，依据返回结果修订分析，事件持久化且重启后恢复；不将工具顺序写死在 Python 脚本中伪装 Agent。
- 优先沿用实际目录、现有 SQLite（先核查）及 DSH Session，五页 UI 仅接必要事件；目标目录树不构成移动文件的指令。
- 固定 SDK 不具备原生逐 Prompt 取消和审批回调。P1 可记录停止并拒绝后续工程操作，不能宣称已经中断模型生成或停止求解器。

## 后续阶段顺序

| 阶段 | 内容 |
|---|---|
| P2 | 用 100W 成熟案例回归，完成真实、授权、可追溯的 Fluent 单点闭环及独立复算；先定位核实案例，不用之前的 Mixing Elbow 自动替代指定基准 |
| P3 | 自主语义映射，目录发现、原生参数/DSL/模型副本读回；无需预先指定参数 ID |
| P4 | 隔离开发、受限 Python、独立测试、扩展注册与回退；此阶段仍暂不开放核心系统和生产 Gate 修改 |
| P5 | 自主物理先验和 Optuna 优化；固定预算、重复试验对照无先验策略，量化效果 |
| P6 | 求解器无关接口、多软件、许可证/实例调度及安装封装 |

## 能力与证据契约

- 目录区分软件能力与当前 Case 实例绑定，由 DSH 主动查询，不能把答案预写进 Prompt。语义映射必须符合真实物理含义，不以能运行的替代参数冒充用户目标。
- 先验区分硬边界、Agent 建议区间、已验证事实。DSH 可更新建议，对硬边界提出修改请求；证据不足允许 UNKNOWN / INSUFFICIENT。
- P4 扩展使用任务开发副本及版本注册。验证状态：DRAFT、STATIC_VALIDATED、NATIVE_READBACK_VALIDATED、CASE_VALIDATED、SCOPE_VALIDATED；状态由独立验证记录支持。
- 明确四类事实：DSH Session、Task/PlanVersion、Job、Artifact。
- 批准绑定 Case、参数映射、Objective、Gate、扩展版本与预算；执行前提变化必须重新验证并判断是否需要新批准。

## 历史归档范围

此前已验证在线模型、官方 Mixing Elbow 真实只读扫描和待审查规划；完整 DSH 主控、动态开发与完整求解闭环尚未实现，不能把旧成果记成 P1/P2 已完成。

2026-10-20 用户此次只要求阅读和保存记忆，未要求实施 P0/P1。本次仅归档原文并新增项目记忆/入口说明，不改代码、配置、依赖、服务、任务、审批或求解器状态。后续用户明确要求继续实施时，按上述范围推进。

## 最新实施状态：P0/P1（2026-10-20）

用户随后提交了明确的 P0/P1 开发任务书，已归档 `docs/architecture/DSH_P0_P1_TASK_2026-10-20.txt`，授权实际代码与离线测试。已新增隔离的 `dsh_simulation_agent` 包、完整 DSH SDK 桥、`simulation-agent` profile/五个只读工具、持久 Task/Session、事件 API/SSE 和独立最小监视入口。

P0 和 P1 离线集成通过：真实固定 DSH 运行、可控模型多轮工具调用、错误恢复、Session/平台重启恢复均已验证。全回归 1134 passed/13 skipped；新 P1 19 passed；旧 UI 52 passed。当前新进程没有模型密钥，真实在线多轮模型验收为 NOT_VERIFIED，不得把旧单次 Cloudyz 验证当成本轮通过。

现有 V3、旧桥、领域/Worker、原五页、Case/审批未修改。首批 140 个文件哈希一致；旧状态 71 文件中仅原服务背景心跳自行更新，启动身份和工程权威状态不变。原目录 234 个受检文件与原 Git 状态也未变化。

启动新模式：根目录 `Start Simulation Agent.cmd`，本机隐藏输入密钥，默认仅回环 8793。QA 临时实例已关闭，不自动启动或停止旧服务。实现与回退见 `docs/architecture/DSH_AGENT_V1_ARCHITECTURE.md`，验收见 `docs/acceptance/DSH_P1_REPORT.md`。后续先补齐 P1 在线验收；未经新任务指示不进入 P2。

## 最新实施状态：P1.5 PASS，P2 待具体批准（2026-10-20）

用户随后明确授权先 P1.5，再有条件进入 P2。P1.5 已使用用户本机隐藏输入后的真实 Cloudyz / gpt-5.6-sol 通过 A/B/C/D，独立 MODEL_BEHAVIOR_PASS；完整证据 `evidence/p15/20261020T082733Z-0c80c83a/`，报告 `docs/acceptance/DSH_P15_ONLINE_REPORT.md`。没有预写工具顺序或正确能力 ID，未用 Fixture 冒充在线模型。

P2 安全代码已实施：独立 simulation-agent-p2 profile、6 个执行工具、不可变 Plan/指纹、单独人工批准、既有持久 Worker Job、幂等/恢复、原 Gate 和独立复算评估；原五页工作台接 DSH 对话、审批及实际 Job 状态。42 Agent 测试、80 复用服务测试和 52 原 UI 测试通过；P2 端到端测试的模型与求解器明确为 Fixture。

100W 原 Case/Data 只读复制到 `cases/100w-p2/`。Case SHA `dd85338d13aeb069645a44550ff5a03eb1ced72e00f17a2567b7944052ee15b8`；Data SHA `9406eb6db44f427357952656ffb64a2d72203a86ad8cb6ed2ddafa0aae26794b`。实际 Fluent 副本只读预检通过（6 个方向分量、3 个正式报告），不初始化/不迭代；旧记录现已过期，提交前需重新获取 120 秒内的证据，Runner 仍核对实际重载回执。

**没有真实求解批准，没有真实 Job 提交，P2 总体 BLOCKED，真实 Gate/复算 NOT_RUN。** 正式 Task `p1-task-7a4d507f31be41ac995270012bfe7a95`；Plan `p2-plan-8ee3d0c677d84ac3b2efa55c6ae23d32` v1；指纹 `46ad01e9caeb94faa0ceca480a3b79b645aade5b671146753d06541e3472997e`。具体 Case、固定方向 (1,0,0)、1 主计算 + 1 复算、合计最多 5000 迭代/7200 秒，详见 `docs/acceptance/DSH_P2_EXECUTION_REVIEW.md`。执行代码变更将使此批准对象失效，不能只照抄指纹。

用户的 P1 服务 8793 保留，本轮自有 observable MCP 18010 空闲且 disconnected；旧 Worker 18002 未重启。P2 新入口 `Start Simulation Agent P2.cmd`（8794），需用户在本机隐藏输入密钥，禁止从 P1 进程提取。正式工作区为 `workspace/simulation-agent-p2`。代码没有自动后台求解；收到精确批准且新进程就绪后，再让真实 DSH 编排，并保存真实证据。

保全：原目录 234 文件/原 Git 状态、新项目旧实现 140 文件/P1 原始证据未变；旧服务仅追加访问日志与同身份心跳，日志完整原前缀哈希已核对。旧严格脚本会将日志增加视为变化，保持该脚本原样，见 `evidence/p2/preservation.json` 的独立核验。真实作业不确定、超时、ORPHANED 不自动重提；STOP_REQUESTED 不表示底层 Solver 已停止。P2 完成后停止，不进入 P3/P4。


## P2 实际执行完成（2026-10-20）

用户明确批准前述v1具体指纹并本机启动P2。真实Cloudyz / gpt-5.6-sol自主提交100W主Job `job-50c2f1db1b53c27d67ff` 和独立复算 `job-a5b8c39eb0fdf230f6dd`，各1000次迭代、双Gate PASS，均328.1621301873353 K，差0 K≤原1e-6 K。原独立验证trusted通过，合计2000次迭代，无额外求解。工程闭环PASS，物理有效性NOT_VERIFIED、改善NOT_ASSESSED。

真实恢复：仅释放自有空闲SDK时原Job继续RUNNING；同一Task/Session恢复并处理预检过期错误后提交复算。复算提交后曾因完整诊断约40万字符造成CONTEXT_WINDOW_EXCEEDED；旧Bridge误标agent_idle，无人工长上下文稳定性FAIL。操作员用固定DSH原生、无模型的工具结果裁剪器追加展示替换（先副本验证、原日志完整前缀不变），在同一Session用有哈希的实际摘录恢复最终真实模型分析。不能省略这次人工介入或宣称自主科研已完成。

原执行版本aba71d932571769c7c63f990af54f52356c67e9e8e24ae01375e42cd98cc4ddb的141源文件已归档。作业完成后新增有界结果投影、错误终止识别，44项Agent测试通过；实际模型上下文投影793023→12700字符，Gate/原结果不变。新代码版本01e9165c6a045b789ed7c422718ce32bc37cce5a7d54f6c8b6ae2b063f193cc4，旧批准对新代码不可复用。用户当前进程未热替换/重启，新启动才加载修复；没有为修复重算。

证据evidence/p2/online/20261020T094558-518555Z，真实报告docs/acceptance/DSH_P2_REAL_FLUENT_REPORT.md，最终模型说明DSH_FINAL_ANALYSIS.md。原目录234文件、旧实现140文件及P1证据保全，仅授权新增两个Job和正常访问/心跳。P1/P2用户服务保留，Fluent已正常断开。本次在P2停止，不进入P3/P4。

## P2.5 最新路线与阶段验收（2026-10-20）

用户随后明确授权P2.5：优先完全复用固定DSH原生token-meter、compaction-basic、必要时原生ToolResultPruner；禁止改内核及在Python/Node建立第二套Session压缩。保留有界结果投影和原始证据，只读复用P2已完成Job，独立进程验收；不重算Fluent、不改生产服务、不进入P3/P4。

只读根因：默认摘要maxTokens65536、retain19660，配对保留的大结果导致早期只选中129token短前缀；后续surface193227/总压力236932，摘要自身溢出。原生摘要曾成功，不能误说未启用。配置中的131072是本地声明，服务商真实极限NOT_VERIFIED。

最小补丁plugins/simulation-agent/p25-context.patch.yml：原生自动摘要threshold=.5/headroom4096/retain2048/maxTokens2048；原生pruner阈值32768/head16384/tail8192。只用于独立测试的DSH_HOME官方home层，生产Profile未改。验证还发现Node异步订阅可能落后于session/wait响应，已补turn/end转发屏障后再发idle（10秒未确认则失败），没有压缩逻辑。

离线真实DSH+显式模型Fixture的37轮/3次自动摘要、原生裁剪、有限overflow恢复/失败、不同SDK进程恢复、完整工程事实一致性通过；44原Agent回归通过。证据evidence/p25/20261020-fixture-native-accepted/offline-review.json；报告docs/acceptance/DSH_P25_CONTEXT_REPORT.md。真实在线长会话仍NOT_VERIFIED，不可用Fixture或工具变短冒充通过。未重启8793/8794/Worker/MCP，旧Case/Job/Session/P1/P2证据保全。

用户另外明确授权API密钥本机持久保存，未来在线测试复用Cloudyz https://ai.cloudyz.top/v1 / gpt-5.6-sol。新增Configure Model API Key.cmd隐藏输入并存Windows当前用户凭据管理器（不写明文文件/Git）；P1/P2/P2.5入口读取同路由凭据，优先进程显式环境变量。临时假凭据读写/路由绑定2测试通过。不得提取原服务进程密钥；Fixture不改为真实付费调用。

## P2.5 最终独立验收（2026-10-20）

用户已完成本机密钥保存，后续测试自动读取Windows凭据管理器；认证/models为HTTP200，确认gpt-5.6-sol存在，但未给出容量字段。

首轮真实37轮/4次原生摘要及恢复的机制通过，但模型在裁剪后声称读完整归档并混淆Agent上下文与Fluent执行状态，明确记录MODEL_BEHAVIOR_FAIL（evidence/p25/20261020T113220Z/behavior-review.json），不得隐去。最小修正只在官方system-prompt.personaSuffix加入裁剪可见范围、对应证据类型的通用规则，无数值/正确答案/工具顺序。

修正后真实复验evidence/p25/20261020T114807Z：19轮、2次原生自动摘要（总压力69625→29635、67396→29536），同Task/Session新SDK恢复且工具调用不重复，关键Case/Job/温度/单位/迭代/Gate与复算事实准确；独立raw场景原生prune一次222918→11634，模型明确承认省略内容不可见，不能用求解器重载证明对话上下文保护。机械核查和独立MODEL_BEHAVIOR_PASS，gate.json为独立验收范围PASS。当前补丁的Fixture机制复验亦PASS（20261020-fixture-profile-final），44Agent回归与2凭据测试通过。

真实Task p1-task-67a7ff4aeb3c401881304b6a62f76757，Session simulation-d61e858e010d4ced804db6d3ec14e601。模型请求摘要上限2048，但服务usage显示2099–2471输出token，服务最大容量及上限执行/计量口径仍NOT_VERIFIED。真实受保护会话无自然溢出；错误恢复、有限失败及异常传播由真实DSH+显式故障Fixture验证，不能冒充自然在线错误。

所有独立测试Node进程已退出，原生产监听身份、旧Case/Job/Session及P1/P2证据前后相同；原目录234/旧核心140文件额外保全PASS。未启动Fluent、未新增Job、未修改Gate/审批、未生产启用新Profile、未Git提交/推送。报告docs/acceptance/DSH_P25_CONTEXT_REPORT.md；停在P2.5，不进入P3/P4。未来生产启用要尊重Profile/Bridge指纹与新Session身份，不能绕过旧Session保护。

## P2.6 最终：技术PASS，候选未放行（2026-10-20）

用户授权P2.6最小受控启用准备，未授权生产切换。复用P2.5最终补丁，不改内核/结果工具/压缩机制。候选native-context-1.0.0，有效Profile simulation-agent-context-v1，发布清单SHA256 61877c8eb6c37b88257dda062ef180bf4561cb00789a460d018af035309f82ce；24项源码/配置/构建/归档哈希冻结并另存快照。只支持READ_ONLY_COMPLETED_JOB_CANDIDATE，不能把完整P2执行模式认为已启用。旧入口/Profile默认不启用候选，禁止绕过旧Session指纹。

独立真实Cloudyz证据evidence/p26/20261020T120904Z：主场景21轮、2次原生自动摘要（66210→30565、69572→30876），独立raw场景1次原生prune（222941→11657）；新Task p1-task-aaa9621193334deb9fbe41d63fce66c4 / Session simulation-b1744d115b8e462d98259577a2e2294a，同Session新SDK恢复无重复工具，两个真实Job关键事实和限制准确，独立MODEL_BEHAVIOR_PASS。仅中断自有SDK的真实故障测试正确标failed/RuntimeError并可恢复；不是自然上下文溢出。50项回归通过，输出隔离修复后定向1项通过。摘要usage2114/2056大于声明2048；服务容量和输出上限执行/计量仍NOT_VERIFIED。

必须保留事故：全量回归中的旧tests/simulation_agent/test_p2_full_dsh.py硬编码输出，覆盖evidence/p2/full-dsh-offline-trace.json（纯离线Fixture）。原SHA256 497f83ff2a90175cdf8f962e25314073c8b916cde8f9d96d7fae147cf1065dd1；覆盖后4c8fc7de90d8cb10aa21b54aece97b9d30489dea6a653e6bbc96d2fd47a0b0bf。原字节无可用备份，未恢复，不可用新Fixture替代。测试输出改为DSH_TEST_EVIDENCE或pytest临时目录并复验。实际Case/Job/Gate/审批及565项P2.5证据未变，但广义保全FAIL。用户明确答复“没有备份，保留未放行状态”。最终独立技术PASS、controlled_enable_readiness=NOT_RELEASED_EVIDENCE_EXCEPTION、production_status=NOT_SWITCHED；不得声称已准备放行或PRODUCTION_ENABLED。

8793/8794本轮开始已未监听，结束也未监听；Worker18002 PID62640及MCP18010 PID10396创建时间未变。候选独立测试进程已全部释放，无新Fluent连接/求解，无Case/Gate/审批/历史Job变更，无生产重启/替换，无Git提交推送。最终readiness为evidence/p26/readiness.json，报告docs/acceptance/DSH_P26_CONTROLLED_ENABLE_REPORT.md，回退说明docs/operations/DSH_P26_START_AND_ROLLBACK.md。按用户要求停在P2.6，不进入P3。

## P3 当前用户授权与最终验收（2026-10-20）

用户最新明确任务书已归档docs/architecture/DSH_P3_TASK_2026-10-20.txt：本次P3同时包含自主语义映射、隔离开发、自修复及测试候选注册，覆盖旧V1把自修复排到P4的排期。固定DSH提交/构建不变；不改内核、压缩、Fluent Runner，不进行生产部署或真实求解。P2.6继续NOT_RELEASED_EVIDENCE_EXCEPTION，原trace缺失事故及保全FAIL保持不变。

P3新增隔离模块src/dsh_simulation_agent/p3、独立Profile/plugins、现有API/Store/Bridge的实验入口，原Node main循环完整复用，P2.5原生补丁字节不变。Software/Case能力分离、几何UNKNOWN投影、提案及ID约束、真实CAS文件写入、独立验证和候选Registry由Platform强制。DSH没有通用PowerShell；生成代码在每次唯一Windows AppContainer/Job运行，环境无密钥、无网络capability、目录/重解析点校验、资源/模型/工具预算持久化。

保护首次测试失败必须保留：递归ACL配置跟随测试Junction，给一次性保护镜像授予写权限；未攻击真实资产、未开放开发权限。修复为授权前拒绝重解析点树，Junction专项测试在授权后建立；复验覆盖覆盖/穿越/Junction/子进程/旧trace/Case/Job镜像均拒绝。实际旧回归写入表达式的镜像测试、内存/进程/超时限制通过；原始失败保存在evidence/p3/20261020T124612Z-4dafeaf7/security-initial-failure/。

首轮真实online-20261020T125954Z-9fa46cf2：DSH自己新写的B适配器两次独立失败后修复通过；C代码修复也通过，但把测试ID/哈希当提案ID，多次登记被拒绝，整体FAIL，模型还错误归因接口。工具补强正式JSON Schema、提案ID来源/命名空间及恢复信息、几何UNKNOWN语义，未提供正确代码、能力ID或预定工具顺序；同功能需求新Task完整复验。

最终真实online-20261020T130930Z-984ec5da：31模型请求、41工具调用、7次测试执行、3个测试候选；11项离线约束测试通过。A自主发现、区分理论软件/当前Case/代理几何，正确UNKNOWN；B自己研究并生成批量deg/rad方向适配器及测试，15独立检查PASS；C自己补测试发现单位错误，释放自有SDK后同Task/Session恢复，修改代码并通过17项独立检查，再生成注释版本、登记两版并回退首版。Codex未替DSH写/修最终adapter。最终代码身份3c6c134e7389d87a3c247930cc4b1e2768bce888bbc66fec7831f2d08b9793d6；C Task p1-task-3019144a111e4d5c844bf42c48d06d57 / Session simulation-7af965172b384d719044cb3e65dee496，Bridge42540→9668。P3工程PASS、SELF_REPAIR及MODEL_BEHAVIOR_PASS；只支持已验证两类数值契约，V1 PASS，V2/V3/V4 NOT_VERIFIED，未实时Fluent读回或求解。

3927项历史/冻结文件及原目录234项源码/Git状态核查通过，vendor干净。Worker18002 PID62640、MCP18010 PID10396不变，8793/8794未监听。注意环境监听集合并非完全不变：本轮期间8795出现独立P2.6候选PID4612（原start_simulation_agent_p26.py），来源NOT_ATTRIBUTED，不属于P3；仅只读核查、未接管/停止，不等于P2.6放行或生产切换。两轮P3自有进程和临时AppContainer profiles均已退出。无Case/Gate/审批/历史Job修改，无Git提交推送。

最终报告docs/acceptance/DSH_P3_REPORT.md；架构/保护docs/architecture/DSH_P3_AUTONOMOUS_MAPPING.md、DSH_P3_SELF_REPAIR_SECURITY.md。独立收据evidence/p3/20261020T124612Z-4dafeaf7/independent-review-238d174713a7438baac404126fe5f5b8.json。未来P3证据也视为只读历史；新运行必须唯一目录，不能重放旧副作用或修改原记录。停在P3，不自动生产部署或进入P4。


## 2026-10-23 V3 受控候选加载：离线范围完成，未切换18811

用户授权只做最小离线修复与验证，禁止真实Fluent/35孔加载写入/求解。独立源码位于 workspace/candidate-loader/20261023T022440Z-ebcd781a/source；版本v3.1-candidate-loader.1。复用development_source_*、P3 AppContainer/Job、原ApprovalService，新增build/人工精确指纹批准/deploy/status/rollback；只加载有界离线Platform ASGI实例并退出，不是持久或可连接Fluent的候选宿主。原Agent/Bridge/Profile/Context/Web UI/资源Grants/Worker/Gate未改。

最终106项离线测试通过，含42新增、19 V3、15资源授权、13导入、17Web安全；裸函数0收集和全skip均不能算有效测试。report_policy精确元数据白名单/前缀边界、report_diagnostics保留inactive根因UNKNOWN和缺Data非已证明因果；适配器明确D/RD主grant，原生读可显式同身份research_grant R，不自动合并权限，旧mode返回结构化错误。未运行真实模型或Fluent。

旧18811仍PID56576，受检385项原源码/配置/当前Task及导入和原生证据哈希未变；非全历史字节审计。旧Task p1-task-688cc09453444717aa6a823069288a02与Session simulation-8c2c848028cb4fb3b6b80db313974e72保留，不可绕过新代码指纹强行resume。默认独立启动入口使用18812；用户若要18811必须手动正常停旧服务后以新工作区冷启动，当前未执行。报告docs/acceptance/DSH_V3_CANDIDATE_LOADING_OFFLINE_REPORT.md，步骤docs/operations/DSH_CANDIDATE_LOADER_USER_TEST.md；全部真实Fluent与持久候选服务能力仍NOT_VERIFIED。P2.6继续NOT_RELEASED_EVIDENCE_EXCEPTION。无Git提交/推送或生产切换。


## 2026-10-23 Native Development 18813：受限研发候选

用户认可原生Standard架构，禁止继续开发替代Agent/开发工具。新独立候选workspace/native-development/dev-20261023-7b62c9d4/source，18813，原18811/PID56576与18812/PID66684不变。固定DSH SHA与安全overlay不变，无内核修改。原生SessionController＋Standard编码工具＋Fluent插件＋v0.5界面；ctx.sandbox复用原P3 AppContainer/Job，零网络capability，路径guard限定研发副本，danger-full-access拒绝。完整Windows恶意代码隔离仍不宣称通过。

42离线自动测试通过。真实Cloudyz/gpt-5.6-sol在同Task p1-task-545ec5522aa3467eb3e536a03c5c6026 / Session simulation-fcc49bffa473476aac21d355030707c7自主read/edit/write/pwsh修复缺陷示例，原测试未改；冷重启后正常pytest collected2/2passed，无编辑重放。成功Session23模型步骤/25工具调用，非单次HTTP；之前注册失败0步骤、网络超时1步骤、工作目录/TRANSPORT失败10步骤均保留。工程搜索曾把无匹配误判空目录，反馈后自主查全目录纠正，不能写首次发现全PASS。

修复原生llm-pi-ai重复注册、复用已有网络设置、AppContainer真实workdir、固定依赖缺失元数据。元数据补齐38文件，原可执行源码不变，Session指纹未绕过。新研发Profile关闭离线硬阻塞但保持R/D/E；离线Profile继续拒绝Fluent。R/D准备与Native适配器目录复用原资格收据/现有P4执行链，不装回旧Development工具框架。审批真实接入，当前最终Task grants为0；无真实Fluent、Case加载、Report、孔位、初始化、求解、Optuna或Job。463项原文件哈希一致；原P2.6 NOT_RELEASED_EVIDENCE_EXCEPTION及生产NOT_SWITCHED保持。无Git提交推送。

报告docs/acceptance/DSH_NATIVE_DEVELOPMENT_REPORT.md；用户35孔步骤docs/operations/DSH_NATIVE_DEVELOPMENT_USER_TEST.md。证据候选同级evidence，source-manifest.json SHA5830bb3c436ee743858d558873ce4f8091b180690675d39733535e824a58829d；Profile SHA01e8cb15d2416717d6dde09d664e173197e2d8572e62b1c7727c63dde044c623。启动source/Start Native Development.cmd，停source/Stop Native Development.cmd；只loopback。后续真实35孔由用户亲自验收，不能沿用旧审批或声称本轮Fluent/V4通过。
