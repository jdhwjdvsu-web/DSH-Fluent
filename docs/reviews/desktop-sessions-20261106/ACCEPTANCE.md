# DSH-Fluent 独立窗口与可操作网页验收

日期：2026-11-06。工作分支：`codex/diagnostic-admission-20261106`。
本轮基于 `e83d5f8394c07513dfe8509ed4c3b230f8874d5a` 的未提交修复；未合并、推送或发布生产。

## 运行入口

- 本机：<http://127.0.0.1:18848/?fresh=1>；服务保持运行，真实在线模型，`offline_fixture=false`。
- 桌面 `DSH-Fluent.lnk` 已指向本隔离分支的 `scripts/launch_isolated.py --port 18848`，通过 pythonw 无控制台启动。
- 数据、授权文件、日志、浏览器专用配置均在本分支 `workspace/ui-v05/desktop-18848`，不进入 Git。
- 服务与验收用 CDP 分别仅监听 `127.0.0.1:18848`、`127.0.0.1:18849`，未开放 LAN/Tailscale。
- 浏览器授权使用原有一次性本机票据；票据不写入本报告和无密钥验收记录。从其他浏览器直接访问时可能需要通过桌面入口授权。

## 根因及修复

原快捷方式仍经过生产启动器；`webbrowser.open` 不保证独立窗口。前端的全局任务/模型/重新授权指针以及 `fresh=1` 与重新授权恢复逻辑冲突，可能恢复旧任务。后端也没有独立的窗口到 Task 绑定。新窗口授权会旋转共享 Cookie/CSRF，导致旧窗口失去有效操作凭据。服务重启还存在端口已释放、工作区锁尚未释放的竞争。

本次修改：

1. 每次启动生成独立 `launch` 标识，用 Chrome 专用持久配置与 `--new-window` 打开真正的新窗口。
2. 后端持久保存 owner 限定的 `ui_window_workspaces`；空白窗口的 `task_id=null`。刷新及服务重启仍使用同一个 launch 和工作会话。
3. 模型选择与恢复意图改用带 launch 命名空间的 sessionStorage；不删除全局存储、历史或认证。原有按 Task 保存的未决操作回执保持原样。
4. 新窗口票据仍为一次性票据；仅在同 owner、有效本机 epoch 且已有授权有效时保留 Cookie/CSRF。显式重新授权仍正常旋转凭据，保留原安全回归。
5. 启动器只采用可验证身份的自身服务，等待其正常结束；不终止未知进程，不覆盖生产实例指针。
6. 主动点击历史入口时查看真实只读快照；不把归档 Job 投影为当前任务。不导入生产任务作为可执行任务。
7. 四个受原生安全资格校验的 sandbox 文件仅规范 LF，并加入 `.gitattributes`，其 Git 内容无逻辑差异。未放宽资格校验。

这里的 `ui-session-*` 是浏览器**工作会话**，不是虚构的 Fluent Session 或原生 DSH Task Session。真正创建任务后沿用原 Task/Session 执行链。打开空白窗口不创建 Task、Job 或审批。

## 真实界面验证

使用现有 Playwright 连接专用 Chrome，通过 Windows ShellExecute 执行**实际桌面 .lnk 文件**，再验证窗口与页面结果；不是只构造 URL。没有宣称以鼠标完成字面双击。使用 CDP 原生 windowId 验证是不同窗口。

| 项目 | 结果 |
|---|---|
| 旧窗口有真实在线对话 | 模型实际回复“网页对话连接正常”，未使用模拟回复 |
| 第一次快捷方式打开 | 新 Session，空白输入，无旧 Task、审批卡或 Job |
| 新窗口刷新 | Session 不变，无旧 Task 回绑 |
| 第二次快捷方式打开 | 又一个独立窗口及 Session |
| 连续两次启动 | 两个不同原生 windowId、两个不同 Session |
| 旧窗口保护 | 消息与审批阶段投影摘要不变，原 Task 保留 |
| 旧 localStorage 指针注入 | 引用真实测试 Task 的旧指针被忽略；原值及存储哨兵保留 |
| 旧窗口认证 | 新窗口打开前后旧窗口 Cookie/CSRF 继续有效 |
| 服务重启 | 新窗口保留自身空白 Session，旧窗口仅恢复自身 Task |
| 前后端健康 | bootstrap、models、tasks、archive、task、monitor、report 均 HTTP 200 |
| 五页导航 | 全部通过，0 JavaScript pageerror |
| 报告按钮 | 当前隔离 Task 的真实报告接口生成 PDF；报告不包含虚构 Job 或求解结果 |

代表性真实身份：

- 旧工作会话：`ui-session-db4a323a339b42fa9cf1fcd437250f0e`，windowId `2095364844`。
- 新工作会话：`ui-session-d4c061212a594864b24b42900a68e937`，windowId `2095364846`。
- 再次启动：`ui-session-376032d3ab8947f0bc1eab8307404e29`，windowId `2095364848`。
- 隔离在线连接验收 Task：`p1-task-9584161f27d24f6d83c039dd2f8cf3a0`。明确要求不调用工具、不求解、不生成审批。

## 历史与边界

主动历史入口可查询原有 6 个任务、20 条审批、10 个 Job、25 份已保存报告；实际下载一份历史 PDF 成功。归档对话保留用户消息与原事件中 assistant/message 的可见文本，不包含隐藏推理或 provider replay。报告按 SHA256 校验。

归档是有时间标记的生产只读快照，**不会随未来生产修改实时刷新**。当前隔离实例新建的任务独立保存，可主动恢复。原始生产记录没有删除或覆盖。

当前没有运行 Job，所以空白窗口不显示迭代曲线、Gate 或旧求解结果；缺少实际计数仍显示未知。未启动 Fluent、提交真实 Job 或进行真实审批。本轮不宣称完成“活动真实求解期间曲线自动更新”和“实际审批提交”的界面验收；相应机制仅由现有离线回归覆盖。

## 测试及安全复核

- 后端相关完整回归：**212 passed**；另增加历史可见回复/隐私测试：**1 passed**。两份 JUnit 记录分开保存。
- 前端最终代码：**36 passed**；TypeScript 检查与 Vite 构建通过。
- 原单点诊断、多点寻优、Gate、幂等、执行恢复、安全授权和新增窗口隔离测试包含在后端范围内；求解相关测试使用假求解器，不冒充真实求解。
- 生产 HEAD 保持 `d92591aa9516936224aac9c43f2914e9aeabc47e`，生产 Git 工作区干净。
- 84 个受保护输入/历史证据文件哈希无变化；生产数据库哈希与只读快照一致。
- 原 10 个 Job 状态保持 7 SUCCEEDED、3 ORPHANED；没有重新提交历史 Job。
- 最终检查无 Fluent/cortex/mpi 求解进程；隔离数据库仅 1 个连接验收 Task、0 审批、0 草案、8 个窗口工作会话。

本机可复查材料位于仓库 `evidence/window-session-tests/`（运行证据目录按项目规则不提交）：

- `browser/acceptance.json`：真实浏览器验收记录。
- `browser/verified-{model,agent,monitor,results,evidence}.png`：五页截图。
- `browser/old-online-conversation.png`、`verified-retained-history.png`、`after-restart-fresh-window.png`：对话、历史、重启截图。
- `full-command.json`、`full.xml`、`privacy.xml`、`frontend.log`、`build.log`：回归记录。
- `safety.json`：最终保护性核对。
- `changes.patch`、`changed-files.json`：包含新增文件的完整代码差异及文件清单。
- `DSH-Fluent.original.lnk`：原快捷方式备份。数据库、浏览器配置、凭据、求解文件均不在代码差异内。

复跑浏览器验收需设置 `PLAYWRIGHT_MODULE` 为本机已有 Playwright 模块路径；`desktop-window.acceptance.cjs` 支持 prepare/windows/report/concurrent/restart/legacy-storage/health 阶段。prepare 会创建隔离在线对话 Task，不会提交求解；不要将其当作纯只读测试。

## 修改文件分组

- 启动与快捷方式：`scripts/launch_isolated.py`、`create_desktop_shortcut.ps1`、`start_native_standard.py`、`.gitattributes`。
- 工作会话及授权：`ui_v05/workspaces.py`、`app.py`、`security.py`。
- 历史只读入口：`ui_v05/history_archive.py`、`scripts/stage_visible_history.py`、`ArchiveHistory.tsx`。
- 前端窗口绑定：`main.tsx`、`windowSession.ts`、`executionVersions.ts`、`Sidebar.tsx`。
- 测试：`test_window_workspaces.py`、`test_visible_history_archive.py`、`window-session.test.ts`、`execution-versions.test.ts`、`desktop-window.acceptance.cjs`。

没有修改科学 Gate、Runner/Worker、审批规则、历史 Campaign 或原始 Case/Data。代理审批功能没有继续开发。
