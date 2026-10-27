# 三次科研审批与五页UI恢复记录（2026-10-27）

本次验收进行中。离线测试不是 Fluent 科研成功，真实审批只能由用户在正式UI完成。

## 根因与历史

Git记录显示：6889653f（2026-10-21，jdhwjdvsu-web）发布五页UI基线；538048e0保留了后来的三阶段草稿/审阅实现。
1f242ce1（2026-10-26 18:17，Codex Local）按当时清理自定义审批的指令，删除了ui_reviews与审阅交互，草稿变为CURRENT且不再阻止越级。
0adcc03d（同日23:26，Codex Local）恢复通用Runner，但没有接回科研阶段审批。HistoryPage仍仅展示空/历史投影，未读取当前ExecutionBroker账本。
4e249ac4（2026-10-27 19:40，Codex）清理旧上下文后，loadModel与startChat各自创建任务，使模型加载与研究对话不能贯穿同一Task。

## 本次复用与修复

复用原Store、ui_bindings/ui_drafts、审阅卡、LocalAccess及原生DSH Session，恢复仅prior/mapping/execution三阶段ui_reviews。没有Grant、R/D/E、权限租约、新Agent、手动/自动模式或新Runner。
模型加载Task在分析开始前设置目标后直接进入对话；先验与映射批准后由原run_message继续同一Session。
映射使用原适配器与扫描校验；execution由simulation_prepare生成真实编译合同。第三次真实UI审批立即调用原ExecutionBroker.start；所有提交别名、HTTP入口及dispatch都检查服务端三阶段状态。
审批绑定Task/Session/Case及科学内容、前序审批版本。新证据或技术plan_id更新不制造第四次审批；变更变量、目标、Gate、预算等科学合同会失效。每个批准版本只消费一次有限campaign。
复用MappingRunnerAdapter、Job Controller、Worker、Runner、Gate、原始Case/Data保护和独立复算。35孔解析逻辑只提取原有纯校验供映射使用，未更改配置或求解。
修复campaign输出目录不一致，监控/结果读取当前Task的真实TrialLedger、Job和最终验证结果；DSH完成通知继续原Session做结果分析。
独立初始化探测不能越过科研审批或另行消费求解预算；初始化由获批Runner执行，初始化只读诊断仍可自主调用。

## 回滚与发布

回滚标签：checkpoint/pre-three-scientific-reviews-20261027（4e249ac4）。数据库备份位于D:/dsh-fluent/evidence/three-scientific-reviews-20261027/agent-before.sqlite3。
主源码仍为D:/dsh-fluent/current；不移动数据库，不新增启动入口或主工程。受保护执行代码按scripts/release_primary.py独立测试回执发布，DSH/OS隔离未修改。

## 真实验收

待正式发布后由真实100W模型、DSH自主分析及用户三次UI审批逐项填入；未获三次审批前不提交求解。
100W方案：双入口各±45°，(0,0)、(-45,-45)、(-45,45)、(45,-45)、(45,45)，100W物理条件不变，solid_heater最高温度K，NONE，5次试验+1复算/600秒，保留原Gate。
历史Job job-d130f63a5f20754732d9在本次开始前已SUCCEEDED，是历史证据，不能作为新验收结果。
