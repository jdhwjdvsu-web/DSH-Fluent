# 交付一：迭代计数最小修复与验收

范围：隔离工作树 `D:\dsh-fluent\monitor-counts-20261104`，分支 `codex/monitor-iteration-counts-20261104`，基于生产提交 `b0bae6cc67bbc977ce3efe92b50daa09fa630389`。未发布、未改生产、未连接Fluent或提交Job。

## 变更与数据合同

原 `actualIterations()` 在本次新增数缺失时回退到图表原生迭代数。这会把Data载入前的历史2500步计入本次工作。现在取消该回退，未知保持null，页面明确显示“未知”。

只读monitor API在每个Job上新增字段：

|字段|含义|
|---|---|
|iterations_added|本次真实新增数；不是请求数|
|native_iteration_start / native_iteration_latest|载入后的原生起点 / 最新有证据的原生计数|
|segment_index|既有Runner的1000步基础段或250步扩展段序号|
|segment_iterations_completed / requested|当前段已执行 / 当前段计划；分母不冒充完成量|
|counter_source / counter_status|原Worker结果或原日志来源；verified、last_verified、unknown|

旧`iterations`和图表`point.iteration`不变。完成时优先Worker `iterations_actual`，分段已执行数来自`iteration_checks`相邻累计实际数的差；没有检查证据不以整除/取模伪造分段。运行中使用既有`parse_iteration_statistics`，验证首行剩余计数、单调0/1递增和跨事务起点连续；重复打印起始行不计工作，不按残差行数计数，也不拼接多个attempt日志。日志跳号、截断且失去起点时不以请求数补齐。

求解日志通常在一个串行段返回后才保存；因此首段尚未返回且没有可靠记录时显示未知。此修复不承诺逐步实时进度，也不新增Worker遥测或迭代调度器。

## 断线、迟到与切换

- 前端仅在同Task、执行版本、Job、原生起点一致时防止旧检查点覆盖较新的计数；只保留计数字段，新的Job状态、错误及事件游标继续生效。
- 迟到低原生编号的历史点仍入原图表和原游标；KPI不再使用最大SQLite ID代表最新迭代。
- 若日志回退落后于已保存历史，后端利用原`monitor_samples`识别冲突，本次新增/分段显示未知；原生数可保留历史测量值并标注“最后核验记录，等待同步”。不清空历史，不新建计数数据库或改样本ID。
- 当前Task/版本之外的旧快照不参与页面计数；Job切换不继承另一Job的计数。
- 断线时已有可靠值只表示最后核验值；未知不会被旧缓存填成“当前进度”。

## 前后对照

下表使用真实Job归档离线重放，属于“真实测量上的投影计算”，不是新Fluent求解或生产页面验收。

|场景|旧显示/风险|新显示|
|---|---|---|
|基线日志已返回、最终result尚未到|“实际迭代3500”|新增1000；原生3500；第1段1000/1000|
|候选最后段日志已返回、result尚未到|“实际迭代5000”|新增2500；原生5000；第7段250/250|
|请求250但无执行证据|可能由其他累计值兜底|新增未知；分段未知|
|先收到3750，再补齐原生3500的历史|可能倒退到3500|保留核验过的新增1250/原生3750，历史样本和游标仍补齐|
|原日志截断、重新打开浏览器|可能把旧段当最新进度|新增/分段未知，明确历史核验状态|

真实重放证明见 `evidence/real-job-replay.json`：基线和候选均由“Worker result”及“仅完整stdout”独立得到一致的1000/3500/1000与2500/5000/250。

## 回归结果

- 后端32项通过：新增8项计数/监控投影用例，加既有backend_stability和development_upload回归。覆盖空数据、请求值/非法值、重复残差、同Job断线重放、分段连续性、Job切换、多attempt、日志截断/跳号/重置、Worker实际结果优先、已有历史游标不变及日志回退。
- 前端33项通过：原图表缺口/降采样/源身份、迟到事件、未知恢复、Job/Task/版本/起点切换；另通过真实React组件SSR检查三种计数标签、未知及断线文案。
- TypeScript检查和Vite构建通过。没有进行生产浏览器/真实求解联调，离线测试不等于科学验收。
- 日志位于 `evidence/counter-regression.xml`、`evidence/frontend-tests.log`、`evidence/frontend-build.log`。

变更仅计数投影、KPI呈现及测试；没有修改Runner、Worker、科学Gate、审批、图表算法、曲线源文件、事件游标或Campaign停止逻辑。

## 限制与发布边界

此分支只完成离线验收，生产仍是原提交。若批准后续发布，应走原发布回归与无活动Job检查流程；本次不进行切换。当前对多个attempt或缺失计数起点采用保守未知，不自行猜测或自动恢复求解。
