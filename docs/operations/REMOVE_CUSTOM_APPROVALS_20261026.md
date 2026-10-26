# DSH-Fluent 自定义审批清理与主实例恢复（2026-10-26）

## 交付状态

主源码：`D:\dsh-fluent\workspace\lease-handoff\20261026-lease-2a3f007e-r3\source`，分支 `codex/remove-custom-approvals`。原项目根目录没有 Git，本轮在选定 r3 源码内创建 Git，接入已有发布历史并在修改前建立检查点。只清理此主运行源码；根 `src/`、r1/r2、其他历史开发副本、历史数据库、实验数据全部保留，不能把历史副本视为本轮已清理版本。

主网页：[打开当前研究任务](http://127.0.0.1:18838/?task=p1-task-cc854c67cc154396a8a44978d8e1733b)；Worker `http://127.0.0.1:18839/mcp`。当前 DSH 使用真实 native-standard，非离线 fixture，凭据可用；真实 SDK 就绪检查注册 62 个工具。未发送模型消息，未连接、初始化或运行真实 Fluent。原始绑定资源逐一 SHA-256 校验未变，求解迭代 0。

## Git 追溯：能确认的提交与归属边界

| 仓库 / 提交 | Git 作者与时间（+08:00） | 已确认内容 |
|---|---|---|
| `D:/Vegapunk-Fluent` / `e8aea8d6c9a395fd753365bf146b29d0e3210e3a` | `Codex <codex@local>`，2026-08-30 21:37:54 | `vegapunk/fluent/directive.py` 引入 `approved/approved_by/approved_at`、`assert_approved()`，未批准的 OptimizationDirective 拦截 |
| 同仓库 / `b3cb16af9344431b95322892055f15d871862834` | `Codex <codex@local>`，2026-09-28 00:11:18 | V3 人工审批图节点 `human_approval_gate`、`execution_approval.py`、审批指纹、执行封签和审批相关测试；审批身份进入 Frozen Prior 等路径 |
| 同仓库 / `ac63e511dc6c994911fa43312840f7ac66d1eaf2` | `Codex <codex@local>`，2026-10-09 10:32:32 | 扩展先验、执行绑定、UI 生命周期和审批前后的校验；仍保留显式审批身份要求。这是后续累积检查点，不能将所有首次引入都归到该提交 |
| `D:/dsh-fluent/github-prep/20261021T113630Z-a3de8ac8/ci-gates-source` / `6889653f` | `jdhwjdvsu-web <301808516+jdhwjdvsu-web@users.noreply.github.com>`，2026-10-21 20:35:25 | 发布源码基线，包含继承的执行审批模块；作者是提交发布者，不证明其本人设计了所有继承逻辑 |
| 同发布库 / `b8a9e734`、`31492f05` | 同发布者，2026-10-21 20:51:14、21:08:37 | CI 修复，并非 R/D/E、Grant 或 LIVE 租约的来源提交 |

后续 R/D/E、Grant、Web 人工批准、LIVE 授权租约和 handoff 机制是在无 Git 的 workspace 副本中逐步加入，当前 r3 有完整实现。已检查本地可用 Git 历史及现有副本；没有可靠提交记录可逐项确定这些后续改动的作者和首次提交，不冒认作者。Git 作者栏只能证明提交署名，不能辨认具体人类操作者。

## 清理范围与保留机制

- 删除 `capability_unlock/authorization.py`、`approvals.py`，移除 Grant 的申请、批准、撤销、状态机、授权预算与授权数据库依赖；工具参数不再接收 grant，API 不再提供 grants/reviews/research-session 审批入口，聊天不再解析批准指令。
- 删除 `dsh_fluent/execution_approval.py`，移除 V3 人工审批图节点、OptimizationDirective 审批字段、Runner/Job 的执行批准封签字段，以及先验/执行绑定中的审批身份。历史条件人工确认端点和确认人字段删除；语义配置改成普通科学输入，范围来源、单位、数值、模型版本和证据仍须有效。
- 删除前端 `ResourceApprovals.tsx`、`TrustedGrantReview.tsx`、`ResearchSessionReview.tsx`；连接、初始化、参数操作、保存重载和经过科学校验的运行直接走工具。科研证据视图保留，DSH 原生工具审批界面保留。
- 删除 OwnedNative 的 LIVE 授权租约、续租、审批探针与人工 handoff 依赖。连接资源寿命与运行时间改为已有任务的有限计算预算，不含审批人、授权级别或授权状态。运行仍由原有 Runner、Job Worker、Gate 和独立验证完成。
- 新增 `execution_validation.py` 仅提取原审批模块内仍必要的科学校验；`resources.py` 仅保留独立路径与文件身份校验；`operations.py` 仅持久化幂等、实际操作状态与迭代计数。这些记录没有授权级别、审批人或人工批准标志，不是新权限框架。
- `effusion_confirmation.py` 调整为 `effusion_configuration.py`：保留目标/角度/范围/单位/来源/原生几何资格校验，删除人工确认开关与全局审批中间件。科学限定语义先验不能冒充原生几何资格或仿真结果。
- 保留原始 Case/Data 不可覆盖、资源哈希漂移检测、独立导入与实验输出、拒绝重解析点/越界路径、合法参数和真实原生状态校验；保留 Gate、残差/守恒/热稳定约束、有限时间/迭代/Trial 预算、失败停止、不确定写入不重放、幂等 Job 与独立结果验证。
- 原生 DSH SDK、原生 approval policy、原生 AppContainer/OS 权限策略没有放宽；`p3/sandbox.py`、`dsh_fluent/validity.py`、`credentials.py` 已逐字节确认与修改前一致。桥接文件仅改科研 persona 文案，native UI 仅清理旧 R/D/E 提示。本地网页访问票据、Task/Session 归属、原生身份/代际连续性和进程互斥锁保留，它们不是本轮删除的科研人工审批。

## 活动数据库与遗留依赖

主实例使用新的独立 workspace：`D:\dsh-fluent\workspace\lease-handoff\20261026-lease-2a3f007e-r3\source\workspace\ui-v05\primary-autonomous-20261026-v3`，Task `p1-task-cc854c67cc154396a8a44978d8e1733b`，Session `simulation-e6aee4b398774f8ca12983e94348916c`。迁移只复制已绑定的科研目标与资源到独立副本；旧会话、原始日志和历史执行记录均保留，不自动重放旧消息，不修改原生 DSH 指纹以强行恢复旧 Session。

新的主数据库不创建 `ui_reviews`、Grants 或审批表；执行操作表仅含 task/key/request/operation/iterations/state/result；JobSpec 不含 execution_approval。主工具、API、Runner 不再导入删除的审批模块，也不读取旧授权数据库。源码中的文件/计划/先验 digest 仍用于科学内容与幂等身份，不具有人工批准含义。

**遗留存在但不属于主依赖：**历史源码、旧库及 r2 保留旧审批实现和数据；根历史源码未覆盖。原生 DSH approval 仍按用户要求保留。没有在原历史数据库上执行破坏性 DROP/迁移；新主实例直接使用无旧审批字段的新 schema。

## 主入口与进程整理

`D:/dsh-fluent/Start DSH Fluent Live.cmd`、`Start DSH Fluent Web.cmd`、r3 的 `Start Lease Handoff Development.cmd` 统一到本主源码 `scripts/launch_primary.py`。源码内 `scripts/start_user_development.ps1` 同样复用主入口。未发现桌面上另一个同名快捷方式，已处理实际项目启动入口。

启动器以 PID + 创建时间 + 完整命令行确认归属；使用现有 WorkspaceLease 作短暂启动互斥，识别已有主进程并复用，不按名字批量杀 Python/Node，不强占未知端口。专属 Worker 用原有 `dsh_fluent_worker`，并校验源码快照和 jobs 根目录。重复运行真实 CMD 入口后主 PID 未变。

| 保留的进程组 | Wrapper PID | 实际监听 PID | 端口 | 处理 |
|---|---:|---:|---|---|
| r3 最终主网页 | 24072 | 78916 | 18838 | 唯一指定主实例，具备完整 DSH、Runner、35 孔适配器、Gate |
| r3 专属 Worker | 27280 | 44972 | 18839 | 空闲、健康，source-bound endpoint 校验通过 |
| r2 未完成会话网页 | 24556 | 87508 | 18836 | 保留的历史任务例外，不作为主入口 |
| r2 Worker | 84588 | 50980 | 18837 | 随未完成任务保留，未提交 Job |
| 共享/归属未证实专属的根服务 | 16112 / 58656（包装进程） | 30524 / 62640 | 18000 / 18002 | 不能证明无其他调用方，保留；相关宿主也保留 |

初始记录中的 68 个项目进程在整理及主服务切换后退出（含专属 SDK 子进程/控制台），PID 与创建时间联合核对。12 个旧 Web 服务通过各自本地 shutdown API 请求退出；只有已确认的空闲专属 Worker 子进程才被结束。原 r3 主进程组和本轮中间 v2 维护实例先查空闲，再切换最终 v3。**这不等于当前机器只有一个 Web 进程：r2 未完成任务是明确保留的例外，18000/18002 为共享归属例外。**

### r2 误判与恢复记录

初次进程审计漏扫 `.sqlite3` 扩展名，将 r2 误判为空闲并关闭。后续完整数据库复查发现原生问答未完成，已恢复 r2 网页和 Worker，保留原任务、消息、Session 与日志；没有提交回答、自动重放消息或启动求解。原消息 `p1-message-6a89ff6b-6343-454c-af38-80532f768a2b` 的恢复状态为 `RUNTIME_LOST`，不声称原计算/模型进程从未中断。此失误已向用户说明。当前不再结束 r2；后续是否续接由实际任务决定。

所有源码、历史副本和实验数据均未删除。未发现 Fluent / fl_mpi / cortex 进程，没有终止正在计算的 Fluent。

完整 PID、创建时间、命令行、源码、端口、活动任务、源功能标识与退出清单见：

- `D:\dsh-fluent\evidence\approval-cleanup-20261026\PROCESS_INVENTORY.md`
- `D:\dsh-fluent\evidence\approval-cleanup-20261026\final-process-audit.json`
- 初始审计 `process-audit.json`、关闭记录 `instance-consolidation.json`、扩展名修正后的 `sqlite3-task-audit.json`、恢复记录 `restored-r2.json`、最终切换 `v3-switch.json`

## 自动化测试与验证范围

最终源码：后端 **451 passed / 4 skipped / 11 deselected / 30 warnings**，61.54 秒；前端 **4 passed**，TypeScript/Vite 生产构建成功。

```powershell
# 使用项目现有 platform_python，避免系统 Python 缺少依赖
$env:PYTHONPATH='src'
& '<runtime-assets.json 的 platform_python>' -B -m pytest -m 'not network' -q -p no:cacheprovider --basetemp '<新独立测试目录>'
# apps/web 目录
npm run build
npm test
```

覆盖连接/读取/参数修改/初始化工具调度、真正 OwnedNative 连接与保存重载代码（原生边界为测试替身）、35 孔坐标与参数约束、Runner/Worker/Job 调用链、原始文件漂移及不可覆盖、路径隔离、Gate、预算耗尽、重复请求幂等、不确定结果禁止重放、历史科研配置不再依赖人工确认和审批 API/schema 缺失。新增旧入口回归验证科学输入仍会阻止无证据范围和离线伪装的真实证据。

4 项跳过因为分发副本没有可写的上游 vendor Git；11 项独立网络 fixture 集成用例需要另起专用原生测试服务，本轮没有启动。警告是依赖弃用/实验 API 提示。最初一次 final-02 使用了系统 Python（缺 psutil）导致收集失败，改回现有 platform_python 后通过；所有失败日志保留。未把测试替身结果当成真实 Fluent 求解成功。

最终在线健康检查：HTML/API HTTP 200，真实 SDK 62 工具就绪，Worker healthy、active_job_id=null、queued_jobs=[]，endpoint/source snapshot 校验通过。无模型请求、无 Fluent 进程、原始资源哈希不变、0 迭代。浏览器启动已打开主任务；自动 DOM 接管超时，未声称做了完整视觉验收。

证据：`D:\dsh-fluent\evidence\approval-cleanup-20261026\final-04.log`、`final-04.xml`、`primary-runtime-verification.json`。测试没有启动真实 Fluent 求解，也没有改写原始 Case/Data。

## 回滚

- 代码修改前：tag `checkpoint/pre-approval-cleanup-20261026`，commit `538048e046bf63ea914f315da8a2739dc5e9040e`。
- 根启动器及项目说明原件：tag `checkpoint/pre-primary-launcher-20261026`，commit `22155cec55964b3b8845ca3f1295fbb06d7ac712`，位于 `deployment/previous-launchers/`；旧 PowerShell 入口另在 `97fa074` 保存。
- 先确认无任务/求解，再正常停止本主网页与其空闲专属 Worker。用新目录 `git worktree add --detach <新回滚目录> checkpoint/pre-approval-cleanup-20261026` 检查旧源码；不要在运行目录执行 reset/覆盖。恢复入口时从备份逐项复制，明确指向选定回滚源码和独立 workspace。旧科研 DB/Session 未删除，可离线检查；不要自动重放消息或未确认结果的 Job。
- 完整 runtime、私有配置、vendor 与实验数据不进入本 Git；它们原位保留。主运行源码存在绝对路径 runtime-assets 依赖，这次没有重构部署或环境。

## 修改文件完整清单

以下是本轮最终代码/测试/配置/启动器变更（140 条，包含 rename）；此外本报告与 `deployment/previous-launchers/` 的修改前原件已纳入 Git。工作区外修改是上述三个 CMD 入口及根 `AGENTS.md`、`PROJECT_MEMORY.md` 的当前状态前置说明；后者保留原历史正文。外部工具脚本和完整执行证据位于 `D:/dsh-fluent/tools/` 与证据目录，不作为运行权限框架。

```text
A	.gitignore
M	AGENTS.md
M	apps/web/src/api.ts
M	apps/web/src/components/AgentChat.tsx
M	apps/web/src/components/DevelopmentPanel.tsx
M	apps/web/src/components/ModelGoal.tsx
M	apps/web/src/components/NativeRuntime.tsx
D	apps/web/src/components/ResearchSessionReview.tsx
D	apps/web/src/components/ResourceApprovals.tsx
M	apps/web/src/components/ReviewPanel.tsx
M	apps/web/src/components/Sidebar.tsx
M	apps/web/src/components/SourceChanges.tsx
M	apps/web/src/components/StartChat.tsx
D	apps/web/src/components/TrustedGrantReview.tsx
M	apps/web/src/components/shared.tsx
M	apps/web/src/main.tsx
A	deployment/Start DSH Fluent Live.cmd
M	plugins/simulation-agent-development/profile.json
M	plugins/simulation-agent-ui-v05/profile.json
M	plugins/simulation-agent/p2-profile.json
M	pyproject.toml
M	scripts/acceptance_research.py
A	scripts/launch_primary.py
A	scripts/run_primary_worker.py
M	scripts/start_native_standard.py
A	scripts/start_user_development.ps1
M	scripts/upload_browser_acceptance.mjs
M	scripts/upload_browser_resume.mjs
M	services/dsh-bridge/native-standard.mjs
M	src/dsh_fluent/adaptive.py
M	src/dsh_fluent/agent_graph.py
M	src/dsh_fluent/agent_state.py
M	src/dsh_fluent/angle_screening.py
M	src/dsh_fluent/application_service.py
M	src/dsh_fluent/capability_registry.py
M	src/dsh_fluent/controller.py
M	src/dsh_fluent/directive.py
D	src/dsh_fluent/execution_approval.py
M	src/dsh_fluent/execution_context.py
A	src/dsh_fluent/execution_validation.py
M	src/dsh_fluent/experiment_orchestrator.py
M	src/dsh_fluent/formal_optimization.py
M	src/dsh_fluent/native_axis_group.py
M	src/dsh_fluent/native_control_discovery.py
M	src/dsh_fluent/native_numerical_qualification.py
M	src/dsh_fluent/numerical_policy.py
M	src/dsh_fluent/optimizer.py
M	src/dsh_fluent/perforated_wall_position.py
M	src/dsh_fluent/planning.py
M	src/dsh_fluent/planning_attempts.py
M	src/dsh_fluent/position_qualification.py
M	src/dsh_fluent/pre_simulation/effusion.py
R064	src/dsh_fluent/pre_simulation/effusion_confirmation.py	src/dsh_fluent/pre_simulation/effusion_configuration.py
M	src/dsh_fluent/pre_simulation/effusion_semantic.py
M	src/dsh_fluent/pre_simulation/execution_binding.py
M	src/dsh_fluent/pre_simulation/execution_inputs.py
M	src/dsh_fluent/pre_simulation/forced_convection_prior.py
M	src/dsh_fluent/pre_simulation/generic.py
M	src/dsh_fluent/pre_simulation/integration.py
M	src/dsh_fluent/pre_simulation/intent_semantics.py
M	src/dsh_fluent/pre_simulation/native_hole_tags.py
M	src/dsh_fluent/pre_simulation/prior.py
M	src/dsh_fluent/pre_simulation/schema.py
M	src/dsh_fluent/pre_simulation/semantic.py
M	src/dsh_fluent/pre_simulation/solver_policy.py
M	src/dsh_fluent/pre_simulation/validation.py
M	src/dsh_fluent/pre_simulation/variables.py
M	src/dsh_fluent/pre_simulation/workflow.py
M	src/dsh_fluent/run_diagnostics.py
M	src/dsh_fluent/runner.py
M	src/dsh_fluent/scientific_validation.py
M	src/dsh_fluent/simulation_agent.py
M	src/dsh_fluent/task_lifecycle.py
M	src/dsh_fluent/task_registry.py
M	src/dsh_fluent/verification.py
M	src/dsh_fluent/web.py
M	src/dsh_fluent/web_formal.py
M	src/dsh_fluent/web_prior.py
M	src/dsh_fluent/web_semantic.py
M	src/dsh_fluent_worker/fluent_worker.py
M	src/dsh_fluent_worker/job_store.py
M	src/dsh_fluent_worker/observable_mcp.py
M	src/dsh_simulation_agent/api.py
M	src/dsh_simulation_agent/capability_unlock/app.py
D	src/dsh_simulation_agent/capability_unlock/approvals.py
D	src/dsh_simulation_agent/capability_unlock/authorization.py
M	src/dsh_simulation_agent/capability_unlock/execution.py
M	src/dsh_simulation_agent/capability_unlock/maintenance.py
M	src/dsh_simulation_agent/capability_unlock/native.py
A	src/dsh_simulation_agent/capability_unlock/operations.py
M	src/dsh_simulation_agent/capability_unlock/proxy.py
M	src/dsh_simulation_agent/capability_unlock/research_session.py
A	src/dsh_simulation_agent/capability_unlock/resources.py
M	src/dsh_simulation_agent/capability_unlock/tools.py
M	src/dsh_simulation_agent/native_standard.py
M	src/dsh_simulation_agent/p2.py
M	src/dsh_simulation_agent/p2_gateway.py
M	src/dsh_simulation_agent/p4/controlled.py
M	src/dsh_simulation_agent/p4/native.py
M	src/dsh_simulation_agent/p4/tools.py
M	src/dsh_simulation_agent/p5/research.py
M	src/dsh_simulation_agent/store.py
M	src/dsh_simulation_agent/ui_v05/app.py
M	src/dsh_simulation_agent/ui_v05/domain.py
M	src/dsh_simulation_agent/ui_v05/source_changes.py
M	src/dsh_simulation_agent/ui_v05/uploads.py
A	tests/fluent/conftest.py
M	tests/fluent/test_agent_v3.py
A	tests/fluent/test_autonomous_configuration.py
A	tests/fluent/test_closed_loop_continuity.py
A	tests/fluent/test_controller.py
M	tests/fluent/test_experiment_orchestrator_v3.py
A	tests/fluent/test_job_service.py
M	tests/fluent/test_planning.py
A	tests/fluent/test_runtime_lifetime.py
A	tests/fluent/test_spec.py
A	tests/fluent/test_validity.py
M	tests/native_standard/test_development_rd.py
M	tests/native_standard/test_native_integration.py
M	tests/native_standard/test_subdirectory.py
M	tests/source_changes/test_workflow.py
M	tests/test_capability_unlock.py
M	tests/test_capability_v3.py
M	tests/test_development_upload.py
M	tests/test_fgm_resources.py
M	tests/test_initialization_probe.py
M	tests/test_lease_handoff.py
M	tests/test_m2_report_diagnostics.py
M	tests/test_m3_fixed_execution.py
M	tests/test_m3_native_tagging.py
M	tests/test_m3_report_fidelity.py
M	tests/test_m3_report_platform_contract.py
M	tests/test_native_basic_execution.py
M	tests/test_native_case_face_join.py
M	tests/test_native_decomposition_admission.py
M	tests/test_native_marking_collector.py
M	tests/test_position_native_decomposition.py
M	tests/test_preview_security.py
M	tests/test_release01c.py
M	tests/test_research_session.py
```
