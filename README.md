# DSH-Fluent

**基于 DeepSeek Harness 开源代码、自主维护运行时的科研仿真智能体。**

用自然语言协作研究模型、查看证据、提出物理先验和参数映射，再由平台审阅、授权与验证。保留 DSH 原生 Agent Loop、Tool Calling、Session / Resume、Profile / Plugin、Token-meter、Compaction 和 ToolResultPruner。

本项目独立维护，**并非 DeepSeek 或 Ansys 官方发行产品**。当前为 Windows 本地 Web 源码预览版 v0.5.0-preview.github01.1。

![v0.5 宽屏 Web 工作台](docs/images/preview-model.png)

截图来自新安装的空数据工作台，沿用 v0.5 的 16:9 界面，不预置私人聊天、模型或计算结果。

## 架构与源码

```mermaid
flowchart LR
  UI[React Web UI] --> API[Python Platform API]
  API --> Bridge[Node SDK Bridge]
  Bridge --> Runtime[自主管理的固定 DSH Runtime]
  Runtime --> Tools[受控工程工具]
  Tools --> Facts[模型身份 / 能力 / 证据 / 草案]
  Tools -. 资格核验与明确批准 .-> Worker[Worker / Fluent MCP / PyFluent]
  Worker --> Fluent[用户本机合法授权的 Fluent]
  Worker --> Verify[Gate / 独立验证]
```

DSH 是唯一智能主控。Platform 负责身份、权限、事件与可信状态，Worker 负责确定性执行，Gate 与独立验证器负责判定。旧领域模块保留兼容性；Web 模式不同时启动第二个 Agent。仓库也保留既有 P2/P3/P4/P5 开发和执行源码供研究，不会在 Web 默认 Profile 启用这些额外入口，其安全与跨机器可用性需要另外验收。

| 目录 | 内容 |
|---|---|
| vendor/deepseek-harness | 完整固定 DSH 源码、原 MIT 和分组件版权 |
| services/dsh-bridge | 原生 SDK Bridge、模型路由和完整性校验 |
| plugins | 原生 Profile、工程工具插件及上下文配置 |
| src/dsh_simulation_agent | Platform、任务会话、审阅、受控开发与验证 |
| src/dsh_fluent、src/dsh_fluent_worker | 领域、PyFluent MCP 连接器、Worker、Gate 和复算 |
| apps/web | React / TypeScript / Vite Web UI |
| config/dsh/security | 固定安全 overlay、锁文件与差异 |
| tests、requirements、third_party | 测试、依赖锁和版权来源清单 |

固定 DSH SHA：687f282e8625c6b8d11ff58211a90524be2e4317。构建和启动不从 DeepSeek GitHub 获取源码，不跟随 main/master。逐文件完整性清单绑定本机构建与 Task/Profile 身份；新版本不强行复用旧 Session。升级由本项目独立选择。

## 已验证与限制

- 前期真实模型已验证对话、自主工具调用、证据引用、草案纠错、原生 Session 恢复和平台重启恢复。各候选的重新验证结果单独记录。
- Web 支持 Task/Session 创建恢复、工具事件/SSE、先验与映射草案的持久审阅。新安装模型和历史目录为空。
- 既有 Fluent 链在指定案例完成真实 Job、Gate、独立复算，以及指定参数 V1/V2/V3；这些私人记录不随仓库分发。
- **Web 预览硬性禁用真实执行放行**。草案审阅不是求解批准，软件支持不等于 Case 或科研问题适用。
- 未完成通用跨电脑 Fluent 自动发现、任意模型映射/优化、通用先验冻结、新任务完整求解放行、V4、生产部署和 Windows 安装包。不保证安装后必然一键连接 Fluent。
- P2.6 保持 NOT_RELEASED_EVIDENCE_EXCEPTION；P5 / V4 为 NOT_VERIFIED，生产 NOT_SWITCHED。公开源码不改变这些结论。

安全资格仅覆盖已验收的本地 Web Profile / SDK 最小路径；上游 Desktop、Office、Website 及其他 Profile 不继承该结论。完整上游开发锁仍有单独披露的告警，见 [安全与构建报告](docs/BUILD_TEST_REPORT.md)。

## 环境与安装

已验证 Windows x64：Python 3.13.13、Node 24.16.0、npm 11.13.0，pnpm 11.28.5。其他平台未验收。建议较短安装路径并启用 Git 长路径。安装后可运行 python scripts/check_environment.py 只读检查版本与组件；它不连接 Fluent 或发送模型请求。

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install --require-hashes -r requirements\windows-py313.lock.txt
.venv\Scripts\python.exe -m pip install --no-deps --no-build-isolation .
cd apps\web
npm ci
npm test
npm run build
cd ..\..
.venv\Scripts\python.exe -m pytest tests -q
```

首次安装依赖需要网络。Python 锁限定 Windows x64 / CPython 3.13，校验轮子 SHA256；npm/pnpm 按 integrity / frozen lock 获取。不要直接升级已验收环境。

构建随仓库提供的完整 DSH 固定源码：

```powershell
cd tools
npm ci
cd ..
.venv\Scripts\python.exe scripts\bootstrap_dsh.py --build
```

先校验完整源码与安全 overlay，再编译并记录本机构建身份。不克隆官方仓库，不下载商业 Fluent。原生构建编译其工作区资源不代表其他 Profile 已验收。缓存齐备时可传 --offline --store-dir 本机缓存路径。详见 [独立构建](docs/INDEPENDENT_BUILD.md)。

## 模型配置

复制 config/dsh/model.example.json 为 config/dsh/model.json，填写自己的服务商、协议、模型名、HTTPS Base URL、输出和上下文参数。当前安全资格限已验证的 OpenAI 兼容路由；上下文容量须向提供方核实。

密钥只通过本机进程环境 DSH_FLUENT_API_KEY 提供，不能写入代码、JSON、浏览器或 Git。发布版不隐式读取 .env、其他进程凭据或旧工作台 Credential Manager，不附带私人代理。

```powershell
$credential = Read-Host "模型 API Key" -AsSecureString
$env:DSH_FLUENT_API_KEY = [System.Net.NetworkCredential]::new('', $credential).Password
.venv\Scripts\python.exe -I -B -X utf8 scripts\start_preview.py
Remove-Item Env:DSH_FLUENT_API_KEY
```

缺少密钥/路由时明确报错，不回退为假模型。付费在线验证不作为所有使用者的强制安装条件。

## 启动、停止与测试

```powershell
.venv\Scripts\python.exe -I -B -X utf8 scripts\start_preview.py
# 已启动时重新获取单次本机票据：
.venv\Scripts\python.exe -I -B scripts\open_preview.py
# 另一终端退出自己启动的实例：
.venv\Scripts\python.exe -I -B scripts\stop_preview.py
```

也可双击 Start Web Preview.cmd。默认 http://127.0.0.1:8798/，仅本机；启动器交付单次认证票据，直接访问不自动授权。Ctrl+C 优雅退出自有 SDK，不接管或终止别人的 Worker / 求解器。不要反向代理到公网或局域网。

前端测试 npm test / npm run build；后端 python -m pytest tests -q；完整性审计 python scripts/audit_export.py。原生机制 Fixture 与真实模型分别报告。

## Fluent 连接

使用者自行安装并合法授权 Fluent，单独安装兼容的 PyFluent / 官方 PyFluent MCP，配置本机连接、Case 副本、权限与预算。历史环境为 Fluent 2026 R1 / 26.1、PyFluent 0.42.1、PyFluent MCP 0.5.0；默认预览不安装这些组件，也不开新求解。

源码包含连接器与受控执行实现。不会自动扫描未知实例、启动求解或复用旧批准；HDF5 签名不等于已加载或原生能力存在。未安装 Fluent 时保持未连接/未扫描。

不分发商业程序、许可、真实科研 Case/Data、Session/Task 数据库、私人研究证据或凭据。

## 常见问题

| 错误 | 处理 |
|---|---|
| LOCAL_AUTH_REQUIRED | 使用启动器 / open_preview.py 获取新票据 |
| MODEL_CREDENTIAL_MISSING / MODEL_ROUTE_NOT_CONFIGURED | 本机进程配置自己的密钥与非秘密路由 |
| DSH_RUNTIME_NOT_INSTALLED / identity mismatch | 显式构建固定源码，勿移除指纹 |
| PREVIEW_PORT_BUSY | 选择独立端口或只退出自有实例 |
| UI_CODE_CHANGED_USE_NEW_WORKSPACE | 新代码使用新工作区与 Task |
| PREVIEW_EXECUTION_DISABLED | 当前硬性拒绝求解，草案审阅不是执行批准 |

## 许可和后续方向

已确认有许可权的新增部分采用 [MIT](LICENSE)。DeepSeek MIT、迁移派生代码 Apache-2.0 和其他组件许可分别保留，见 [许可范围](LICENSE.md)、[NOTICE](NOTICE)、[第三方声明](THIRD_PARTY_NOTICES.md)。不宣称拥有原作者版权或商标。

后续完善跨环境连接资格、受控实验、可复现先验对照研究，以及复用同一 Runtime 的桌面封装。均需独立验收，当前不承诺通用科研有效性。
