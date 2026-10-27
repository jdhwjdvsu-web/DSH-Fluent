# 100W计划准备路径修复与独立发布（2026-10-27）

已部署至当前18838主入口，并用100W真实模型的新扫描回执完成准备验收。`simulation_status`返回 **PREPARED**，计划ID为 `execution-601a7f86b337485b89b711fbb106db19`。本轮没有提交Job、初始化、参数修改或真实求解。

## 修复与发布边界

根因是 `ExecutionBroker._evidence_path` 只识别workspace与科学配置目录；`model_execution.current_snapshot` 已正确校验controller.evidence里的原生回执，但stage_qualified第二次收集证据时将其当作workspace路径，触发PATH_OUTSIDE_WORKSPACE。

复用了原Task `p1-task-1bf5e4f4ae644872865db678f8fc0d2b` 开发目录中DSH已提出的execution.py候选，生产逻辑增加4行，其中可执行变化只有：

```python
if path.is_relative_to(c.evidence):
    return safe_path(c.evidence, path, exists=True)
```

其余为解释注释。发布文件与DSH候选逐字节一致，SHA256为 `29a604492d775962b7212d44880f489b2d422094409dc791255bd6dac0f9ecbd`。受信根来自服务端Controller，不接受工具参数指定目录。绝对路径、文件存在性、目录边界、`..`、Junction/重解析点检查继续由原safe_path负责；未知根仍被拒绝。

DSH自助提交的 `PRIVILEGED_CHANGE_REQUIRES_INDEPENDENT_RELEASE_QUALIFICATION` 拒绝是受保护代码边界。本次按用户要求进行独立平台发布：Git检查点、独立源码工作树、候选审查/冻结、主工程环境测试、独立发布收据、空闲服务切换、Worker源文件身份检查、实际DSH工具注册及真实计划准备验证。没有修改source_changes.classify、把拒绝改成通过，或伪造自助候选的QUALIFIED状态。

`resources.py`的safe_path、model_execution的Task/Session/源代码/原始文件/快照/原生代际及回执哈希校验、原Runner/Controller/Gate、P3隔离和原生DSH桥均与上一主版本逐字节相同。证据为 `independent-release-qualification.json`。

## 已确认方案原样保留

冻结了原事件411中最后一次固定五点simulation_prepare的整个plan_object，而不是重新设计实验。原件为本轮证据目录的 `confirmed-plan-object.json`。发布前后按同一规范化算法得到SHA256：

`952ca6d65c43bec8316bf44850b7e9a34d68c96405dccf8261d0765fcb6a7f42`

| 项目 | 保留值 |
| --- | --- |
| 两个独立变量 | fan_plus_angle → ambient_inlet_plus；fan_minus_angle → ambient_inlet_minus |
| 两者范围 | 各−45°～+45°，deg，初值0°；原XY方向映射 |
| 五组顺序（plus, minus） | (0,0)、(-45,-45)、(-45,45)、(45,-45)、(45,45) |
| 目标 | 最小化solid_heater的volume-max temperature，K；报告vp-volume-solid-heater-temperature-max-0cd0ed0c53 |
| 模式/先验 | fixed_points / NONE |
| 次数/时间 | 5次试验＋1次独立复算，600秒；maximum_failed_trials=2 |
| 求解/Gate/物理 | 原1000步起始、原迭代扩展、原热Guard/质量/残差Gate、100W及其他条件不变；派生最大总迭代预算15000 |

迁移只改变技术运行目录、Task/Session及新扫描ID。Case/Data内容、整个plan_object和科学配置均未改写。旧Task、Session、DSH修复候选、错误事件和扫描资料保留。新工作区重新扫描实际100W，没有把旧扫描ID或历史结果当成新证据；也没有编辑原生身份文件强行恢复旧Session。

## Python、临时目录与测试

使用主工程启动器同一环境：

`D:\dsh-fluent\workspace\chat-apply\dev-20261023T150855Z-bf985a92\envs\python\Scripts\python.exe`

已实际验证pydantic 2.14.1、pytest 9.1.1可导入。原受限execution-runtime的精简Python确实缺少pydantic，不用于此次受信平台发布测试；未安装新包、修改该运行时或放宽AppContainer/OS权限。测试以 `-B -p no:cacheprovider --basetemp <本轮独立证据目录>` 执行，使用受信主工程进程及专用临时目录，避免让受限开发进程访问宿主pytest私有临时目录。

DSH候选自带回归最初仍把evidence放在workspace内部，不能复现真实错误。保留其测试并将fixture的原生回执移到workspace之外：修复前实际失败PATH_OUTSIDE_WORKSPACE（`before-fix.log`），应用候选后通过。

- 聚焦回归：**61 passed**，覆盖外部evidence回执、原生35孔入口、统一执行、会话隔离、保存重载及预算。
- 全量必要离线回归：**487 passed、4 skipped、30 warnings**，68.09秒，见 `final.log/xml`。4项跳过为可选vendor checkout缺失；未运行network标记及收集时接触真实实例的 `test_native_integration.py` / `test_subdirectory.py`。
- 新安全负向用例：相对路径、未知根、相似名称兄弟目录、`..`、不存在文件、目录本身、真实Windows Junction逃逸均拒绝；错误Task/Session、原生回执篡改仍拒绝。五组独立角度和原600秒预算通过编译验证。
- 前端没有逻辑或构建依赖变化，使用上一已验证构建。

## 当前实例真实验收

当前主源码：`D:\dsh-fluent\workspace\evidence-release\20261027\source`。主网页18838，专属Worker18839；新的技术Task/Session为：

- Task：`p1-task-a2f7f574b18c42038be14a5d83f3a25d`
- Session：`simulation-0ef364130f1e48e0ac41f49ad2e95ae7`
- 模型：`model-2db79601e9b12364d8dd1368`，Case SHA dd85338d…、Data SHA 9406eb6d…
- 新快照：`aded78a35806c2f32aff7c86e82c213b8b2c0dd8a3848ce1de2f78c8f893b7f5`

通过实际DSH SDK注册的工具接口，以该拥有者、Task/Session身份调用simulation_scan、simulation_prepare、simulation_status；未发模型消息或伪造工具回执。实际原生扫描回执位于：

`source/evidence/ui-v05/native-35bfde13c9/native-b9012f00bd3f4eb09582bc4e218cc171/host-5aefacf88bd6414aa55fb6966a576a20.json`

这是controller.evidence下真实存在、哈希匹配且**位于workspace之外**的文件。原生回执SHA256为 `8cf4d69c72f026e1e27f66d2a26631c2f1d678d99bb6a749145f3f3c2cfc4007`。它已被正常纳入计划证据，路径错误消失。

工具返回计划ID，simulation_status返回PREPARED；五组参数与冻结对象逐项相同，5+1、600秒和15000最大迭代额度未变。68个工具注册正常；Worker活动、队列及全部Job计数均0；新Task消息数0、求解迭代请求0、原始资源哈希未变。记录见 `real-prepare-acceptance.json`、`real-simulation_scan.json`、`real-simulation_prepare.json`、`real-simulation_status.json`。

切换前旧主服务无活动消息、Campaign、Worker Job或Fluent进程。旧网页72340/23808及空闲Worker17072/74944正常退出；新网页启动进程58576、Worker启动进程72712。历史r2及共享服务保持不动。根Live/Web及旧r3兼容启动入口已指向新主源码，重复启动仍复用同一实例。

## 文件、启动与回滚

主源码修改文件：

1. `src/dsh_simulation_agent/capability_unlock/execution.py`：复用DSH的4行候选。
2. `tests/test_universal_execution.py`：保留DSH回归，并将fixture回执放到独立evidence根。
3. `tests/test_execution_evidence_roots.py`：新增根路径、穿越/Junction、身份、篡改和五组计划回归。
4. `deployment/Start DSH Fluent Live.cmd`：指向本次发布。
5. 本报告。

源码外更新根AGENTS/PROJECT_MEMORY、Live/Web入口及旧r3兼容入口；备份在本轮证据目录 `entrypoints-before/`。凭据、计划数据、模型副本、数据库和测试证据不进入Git。计划原件也已原样放入新Task开发目录的 `confirmed-plan-object.json`，供需要重新准备时读取。

双击 `D:\dsh-fluent\Start DSH Fluent Live.cmd`，会打开新的100W任务：

`http://127.0.0.1:18838/?task=p1-task-a2f7f574b18c42038be14a5d83f3a25d`

在“Fluent实验副本”展开计划并核对上述计划ID，再由用户亲自点击“运行计划”。本轮未点击或提交。现有连接预算和快照新鲜度仍生效；若录制前连接已超时，让DSH读取工作目录下 `confirmed-plan-object.json`，原样重新扫描/准备，保留五组/Gate/预算，不自动提交。PREPARED证明准备链可用，不表示求解或结果Gate已经通过。

Git检查点 `checkpoint/pre-evidence-path-release-20261027` 指向 `5376bfb9623d543bb3be2fc293c0cdc86ff97a3e`；分支 `codex/fix-native-evidence-root`。旧源码及工作区保留。回滚须先确认无计算/未保存状态并正常释放资源，再恢复原入口；不要改写运行中的源码或原生身份指纹。

本轮证据根：`D:\dsh-fluent\evidence\evidence-path-release-20261027`。
