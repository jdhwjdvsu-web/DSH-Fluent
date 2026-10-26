## 2026-10-26：撤销项目自定义审批与单一主入口

用户本轮明确撤销项目自行增加的 R/D/E、Grant、人工审批、执行审批指纹与 LIVE 授权租约，优先于下方历史阶段审批限制。DSH 自主调用 Fluent 工具；保留原始 Case/Data 保护、独立副本、参数与原生状态校验、原生 Gate、计算预算、幂等和不确定写入禁止重放、真实结果与独立验证。不得重新引入审批框架。

当前主源码为 `D:\dsh-fluent\workspace\lease-handoff\20261026-lease-2a3f007e-r3\source`（有独立 Git 检查点）；主网页 `http://127.0.0.1:18838`，专属 Worker 为18839。根目录 `Start DSH Fluent Live.cmd` 和 `Start DSH Fluent Web.cmd` 复用同一主实例。根 `src/` 及其他工作区属于保留历史副本，不是本轮主运行源码，不能误用为已清理版本。

r2 的18836因未完成原生问答任务保留为例外；不自动重放该消息或求解。原任务、Session、历史实验与失败证据均保留，主实例通过新的 Task/Session 引用历史资料，不篡改 DSH 原生指纹以强行恢复。DSH原生安全策略与OS权限策略未改。

本轮只做离线验证、进程整理与服务健康检查，不启动 Fluent 或真实求解。详细清理、测试、PID与回滚记录见 `docs/operations/REMOVE_CUSTOM_APPROVALS_20261026.md`。

# 项目路线与实施约束

本文件只适用于 `D:\dsh-fluent` 及其子目录。

## P5 当前授权与实际边界（2026-10-21）

用户已明确授权 P5 科研先验和受控优化研究，覆盖以下旧“P4后停止”排期。只读审查、真实 DSH 自主候选比较/条件假设、受控 Case 读回和研究封存完成；P5 整体仍 NOT_VERIFIED，真实新 Trial/Job/复算为0。报告 `docs/acceptance/DSH_P5_RESEARCH_QUALIFICATION.md`、`DSH_P5_COMPARATIVE_EXPERIMENT.md`；架构 `docs/architecture/DSH_P5_PHYSICS_PRIOR.md`。证据 `evidence/p5/20261020T154729Z-c16e2b4f/`，两次尝试及错误均不可覆盖。

DSH 自选 Mixing Elbow 并提出有条件的冷流—混合焓温假设，当前 mode NONE。已封存 `p5-proposal-627f2d4093d744e9bf44144f1b354969`，payload SHA f1664846afcd6e20228e4a3bb6da4a49fd6af450ffe103dafa699b132c97f264；仅 CONTENT_SEALED_NOT_EXECUTION_APPROVED，不是已通过原 PriorFusion 的 OptimizationPrior 或批准 FrozenPrior。两组 NONE 固定点草案不能冒充严格先验优化对照。恢复后继任稿遗漏 evidence_quality，实际封存 FAIL，模型明确承认；之后只增加结构错误字段路径并离线通过15测试，未再次真实模型复验该诊断增补。原核心53测试通过。

当前尚缺主科学报告、合格参数域/单位与数值质量、可行动先验关系、完整对照预算/Gate/复算合同；没有提出不完整方案供含糊批准，没有 P5 真实求解授权。不得复用 P4 已消耗批准或 P2 旧批准。继续 P5 时先恢复本轮证据，补齐资格及完整方案，再对具体指纹取得真实写入/求解批准，不能直接启动优化。V4仍NOT_VERIFIED，P2.6仍NOT_RELEASED_EVIDENCE_EXCEPTION，生产NOT_SWITCHED，不自动进入COMSOL/下一阶段或Git提交。

P5 官方 home patch 复用原P2.5上下文设置并合并科研persona，原因是home层会替换Profile的system-prompt config；原patch/DSH内核未改。旧进程未重启。历史21534项哈希保全；旧OS持有的platform.lock只核对元数据/服务身份，不宣称其字节校验。每个新测试仍须唯一目录，并先查旧脚本副作用。

## 当前阶段更新（2026-10-20）

用户最新明确授权 P4 原生 Fluent 能力开发，覆盖下段旧“P3后停止”的排期。本轮已完成真实 P4-A、自主适配器开发/真实 API 错误修复、严格 V2、获新批准的 V3 与测试候选，V4仍未验证。报告 `docs/acceptance/DSH_P4_NATIVE_CAPABILITY_REPORT.md`，架构 `docs/architecture/DSH_P4_NATIVE_ENGINEERING.md`。证据 `evidence/p4/20261020T134819Z-b030ab34/`。

**最终更新：用户已随后明确批准 V2 方案，V3 已真实 PASS。** 新证据 `approved-resume-63878884cd14/`；同一冻结代码及 Task/Session 经原生指纹检查正常恢复，DSH 仅一次总压0→5Pa写入，独立前后比较/新Case保存/重新加载读回5Pa通过，零求解，V4仍NOT_VERIFIED。新输出SHA256 888703e44e4ec169a5cc55fd95333ff91b1322a23228c9fbdac0e34b8b34c242，输入副本不变。18项批准后核验、保全均PASS。该批准额度已消耗，不可继续写入；完成P4后停止，不进入P5。以下“等待批准”段落是保留的过程记录，非最终状态。

第一份 P4 方案已获批准，但在写入前因 MCP 默认 5000 字符状态上限省略 5039 字符的 models 快照而被拦截，实际参数写入 0 次。只对独立 MCP 配置官方 FLUIDS_AGENT_MAX_STATE_BYTES=65536，完整只读预检通过；新方案 `2488ceb1866761b88c8c696c25e145d0f70b2b91ccfedb063f500b33d8efd86c` 尚待新的直接批准，见 `docs/acceptance/DSH_P4_EXECUTION_REVIEW_V2.md`。不得把旧批准迁移到新 Task/副本/代码，不得因等待超时当作已批准。新批准未到时停在真实写入之前；P2.6 仍未放行，不进入 P5。

历史 P4 运行也不得覆盖。既有 P3 回归默认仍指向 P3 工作区，P4 中运行时必须设置 DSH_P3_TEST_NAMESPACE=p4、DSH_P3_TEST_SECURITY 为新 P4 的安全收据，并使用唯一 pytest basetemp。先检查任何旧脚本的真实输出和数据库副作用。

用户最新P3任务书 `docs/architecture/DSH_P3_TASK_2026-10-20.txt` 明确将隔离开发、自修复与测试候选注册纳入P3，覆盖下面旧路线中“P4才开放扩展开发”的排期。P3只在独立工作区执行，不能改生产Worker/Gate/审批/原始Case或自动真实求解。P2.6仍未放行；P3验收与权限限制见 `docs/acceptance/DSH_P3_REPORT.md`。P3完成后不自行进入生产部署或P4。

`evidence/p1`、`p2`、`p25`、`p26`、已完成P3运行以及历史Case/Job/Session均只读。运行既有测试前必须检查实际输出、数据库及进程副作用；新测试使用唯一临时路径并解析Junction/符号链接/重解析点，不能只检查路径字符串前缀。

## 每次开始工作先恢复项目记忆

1. 阅读根目录 `PROJECT_MEMORY.md`。
2. 进行架构或实施工作前，完整阅读用户指定的权威原文：`docs/architecture/DSH-Simulation-Agent-V1.0-2026-10-20.txt`。
3. 此 V1.0 取代较早架构建议中的冲突内容；用户后续明确指示优先。原文归档保持原样，路线更新另作版本记录。

## 必须遵守

- 全部变更限于新项目，原 `D:\Vegapunk`、`D:\Vegapunk-Fluent` 和原版 DSH 只读。
- 首版仅 P0 + P1：一个 `simulation-agent` 主 Agent，完整 DSH Loop、持久会话、多工具自主调用及事件/恢复验证；Fluent 首版只读。
- P2 才进行授权真实求解；P4 才开放扩展代码开发，且仍不开放核心系统及生产 Gate 修改；P6 再开展多软件和封装。
- 使用独立 DSH 固定提交 `687f282e8625c6b8d11ff58211a90524be2e4317`。保留现有五页 UI 与 Python 领域/执行能力，不另造 Runner，不机械搬目录。
- 完整 DSH 模式不得与 V3 双主控；保留旧模式及现有运行任务。
- 不把写死的工具调用流程当作真实 Agent；不把 Agent 空闲当作 Job 完成；取消和审批能力按固定 SDK 实际契约说明。
- 阅读/记忆文档不表示用户授权立即实施下一阶段。按当前用户请求控制工作范围。
