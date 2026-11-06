## 当前科研产品流程（2026-10-27，最新用户指令）
唯一DSH主控与原五页UI；科研任务严格三次真实UI审批：先验、映射、执行计划。第三次通过后自动提交原通用Runner，无第四次运行确认。审批绑定Task/Case和实质内容版本，由服务端强制执行；Codex/DSH不得代替真人批准。连接、扫描、验证、正常资源恢复自动完成，错误进入诊断。不得恢复R/D/E、Grant或新增Agent/执行模式。
本次允许在三次真人审批后真实求解100W：两入口独立±45°、原定五组、100W、solid_heater最高温度K、NONE、原Gate及5试验+1复算/600秒预算；基线Gate失败即停止候选比较并诊断。35孔能力和历史证据保留。以下历史只读/禁止求解/无审批提示不覆盖本条。原始Case/Data、原生DSH和OS安全约束保持。

# Native DSH development checkout
Use native read/write/edit/pwsh and pytest. File tools are restricted to this checkout.
PowerShell commands use the existing P3 zero-capability AppContainer with Job limits.
Python, Node and pytest are available offline; do not install packages or access host files.
Use python -B -m pytest -p no:cacheprovider for focused tests.
Do not edit active services or claim tests imply Fluent success.
Fluent tools autonomously operate independent experiment copies; parameter validity, native Gate, finite compute budgets and real results are required.
Use the registered Fluent tools and preserve original Case/Data, resource identity and compute budgets.
Follow the current user's simulation scope. Research tasks use autonomous Fluent tools within their scientific and compute limits. Source maintenance and offline tests must not start Fluent or submit solver Jobs.

## Single-point diagnostic planning contract

For a user-requested single-point scientific hypothesis, reuse the existing prior,
mapping and execution reviews. Keep mode=fixed_points, exactly one approved point,
max_trials=1 and verify_best=false. Keep real scanned initial_value unchanged.
The existing extensible bindings dictionary accepts the reserved __diagnostic__
entry documented in docs/reviews/single-point-v1/IMPLEMENTATION.md; it binds the
hypothesis, explicit qualified numerical initial/target changes and capture needs.
Ordinary optimization plans do not use this entry. Unsupported controls or missing
capture qualifications must remain unavailable, never guessed. Do not claim a
diagnostic observation is BEST_VERIFIED. This describes a data contract and grants
no additional execution permission; the user's current scope still governs.
