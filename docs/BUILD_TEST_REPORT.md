# GitHub-01 构建与安全范围

候选 v0.5.0-preview.github01.1。固定 DSH 687f282e8625c6b8d11ff58211a90524be2e4317，release-01b-security-1 overlay 保留。源码、构建和实际运行身份分别记录；公开源码不是生产部署。

## 当前独立验证

| 项目 | 结果 |
|---|---|
| 完整固定 DSH 源码 | 16,297 个原始路径；两份依赖 metadata 使用已审查 overlay |
| 原生编译 | 9 gates PASS；核心 SDK/CLI/锁共六个摘要与前期固定版本一致 |
| 前端 | 4 tests、TypeScript、Vite build PASS |
| 完整分发后端 | 45 tests PASS，另有新增 Git 换行回归及源码身份相关测试重新验证，包括安全负向、导入边界、拒绝执行、源码与 Session 身份、安装资源 |
| 实际 Edge 浏览器 | 1920×1080，12 checks PASS，页面、刷新、跨浏览器隔离、SSE、XSS Fixture、退出 |
| 原生 SDK 机制 | 明确的本地模型 Fixture；3 SDK 进程、2 次原生 resume PASS |
| 本候选真实在线模型 | 4 轮、14 原生 model steps、15 自主工具；刷新、原生 resume、独立平台重启 PASS |
| 在线研究草案 | 自主发布 NONE / BLOCKED 先验及映射；合法成功证据引用，保留未知参数，无执行授权 |
| Fluent | 本轮未连接、无写入、无 Job、无求解 |
| 历史资产与生产 | 514 个已验收源文件/清单、22,682 个历史文件、旧报告及源码归档校验未变；三个原生产监听身份未变 |

在线模型面对真实 NO_NATIVE_SCAN_MODEL_NOT_LOADED 工具错误后如实报告证据缺口，并继续研究和发布受阻草案。本次没有出现无效 event ID 错误，故不能把前期该错误修复记录冒充本次又触发了一遍。此次未强制重测长会话压缩；原生上下文配置与固定实现保留。Cloudyz 实际上下文容量和提供方输出计量仍 NOT_VERIFIED。

## 依赖安全

本轮重新查询：DSH 生产锁告警 0；本项目前端和 pnpm 工具 npm audit 告警 0；111 个固定 Python 版本 OSV querybatch 未发现已知告警。审计不是未知漏洞或可利用性不存在的证明。

完整上游锁仍为 5 High / 7 Moderate / 1 Low，13 条 advisory 与前期逐项风险清单一致，涉及 Website 的 Vite/esbuild、Office/Desktop 的 uuid/extract-zip、测试 node-forge、打包 sprintf-js 和其他 UI KaTeX。详见 third_party/DEPENDENCY_RISK_REGISTER.json 和本次原始审计。没有笼统忽略，也未把默认 Web/SDK 路径的资格推广到这些模式。

http-cache-semantics 4.3.0：公告的受影响边界与注册表“无告警”不能独立证明每项机制已修复。前期独立探针发现特定 max-stale 行为并未因升级消失，公告还存在维护者争议。当前 Web/SDK 配置不挂载 OTel 路径，也没有相应共享 got HTTP 缓存；结论依赖具体配置，不是该库全局安全保证。

安全 overlay 保留原生 Agent Loop、Plugin、Session、Context；MCP HTTP Server 与 stdio/SDK 协议分别评估。没有启用实验性共享 taskStore HTTP 服务；不能将某版本的默认未开启输入限制当作本项目无条件防护。

## 保留的限制

离线构建是在同一 Windows 主机的新目录、HOME、缓存和虚拟环境；JS 网络 guard、离线包管理器、无效外部代理不是 OS 防火墙或全新 VM。首次安装缓存不齐仍需网络。

DSH 构建原生支持 DSH_CLIENT_COMMIT_HASH：本包装在验证完整源码后显式传入固定上游 SHA，避免源码导出依赖 Git HEAD，无需改上游源码。三份 Windows .cmd 文件按上游 .gitattributes 在工作树为 CRLF，Git blob 保持 LF；14 个符号链接作为原目标文本分发。完整性基线如实记录这些表示方式。

核心摘要一致不等于整个上游产物跨目录逐字节可复现：部分 UI CSS 路径和 chunk 哈希会变化。没有证明其他平台或额外 Profile 的兼容性。

分发还保留既有 P2/P3/P4/P5 实现和旧领域资源；仅证明其可安装/导入，不自动给予默认 Web 执行权限或其他入口完整安全资格。旧批准与原始研究数据均未随仓库分发。

P2.6 = NOT_RELEASED_EVIDENCE_EXCEPTION；V4/P5 = NOT_VERIFIED；生产 NOT_SWITCHED。

Git 源码分发补充：上游 pnpm-workspace.yaml 的 Git 属性会将等价 CRLF 规范为 LF。源码审计仅接受清单明确记录的等价摘要；bootstrap 在核对固定 descriptor、完整源码清单和安全 payload 后，只恢复规范化等价的两份依赖 metadata。非等价编辑、重定向及变动的安全 payload 仍硬拒绝。源码导出不会因此要求新的上游 Git 仓库。
