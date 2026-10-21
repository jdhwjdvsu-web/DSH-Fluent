# GitHub-01 公开源码范围

拟公开 jdhwjdvsu-web/DSH-Fluent，Public。源码版本 v0.5.0-preview.github01.1。首次仅提交干净白名单源码，不导入旧 Git 历史、tag 或 Release。

包含完整固定 DSH 底座、独立安全 overlay、React Web、Platform、SDK Bridge、Fluent 连接器、受控执行/验证源码、测试、安装文档及许可证。文件与摘要以 SOURCE_MANIFEST.json 为准。源码不等于已编译安装包；需要自行安装固定依赖和合法授权的 Fluent，并配置自己的模型服务。

新增许可由维护者明确确认为 MIT，署名 DSH-Fluent contributors。DeepSeek MIT、原 Apache-2.0 领域/Worker 及第三方许可保留；上游 Montserrat 字体的 OFL 在其 src/styles/Montserrat-OFL.txt，vendored 基础库各自 LICENSE、DevTools BSD 与其他 notice 均随源码保留。

不分发模型密钥、令牌、代理配置、个人聊天、Task/Session 数据库、研究 Case/Data、内部真实事件、商业 Fluent 或任何有效执行批准。上游自身公开的合成测试快照与 Office 测试样本保留，原始 blob/来源已核对，不是本项目用户会话或研究资产。

已完成干净构建、45 个完整分发后端测试、前端测试、实际浏览器和新包装版本真实模型/Session 验证。具体范围与限制见 BUILD_TEST_REPORT.md。

安全资格限已验收 Web Profile。P2.6 仍 NOT_RELEASED_EVIDENCE_EXCEPTION；其他上游模式与额外工程入口不自动取得资格；P5/V4 仍 NOT_VERIFIED，生产 NOT_SWITCHED。

正式公开需要维护者针对最终文件清单、许可、仓库和提交范围再作一次明确批准。此文档本身不是批准记录。
