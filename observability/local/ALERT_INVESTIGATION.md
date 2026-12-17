# 本地 Praxis 告警排查记录

2026-12-17 21:13 起，北京时间。使用现有 praxis-v014 实例。未改动 PromQL、持续时间、告警路由或静默。以下记录区分即时恢复和长期修复。

| 告警 | 直接证据 | 处置与未完成事项 |
|---|---|---|
| PraxisSecretEvidenceUnknown | value_store 只统计最近 5 分钟内的读写删，无调用时 Total 为 0。实际后端为 encrypted_database。 | 已在运行的 Secret 上线只读检查。无调用时验证加密表及所需列的 SELECT 权限，不取出任何密文。探测失败返回 unavailable。该检查不证明解密、写入或外部 KMS 正常。 |
| PraxisLLMGatewayEvidenceUnknown | secret、usage 只从 Use、Admit、Settle 获取证据。 | 已上线空闲探测。复用两个业务客户端的固定地址和网络策略，核对 /ready 状态码、契约和状态。不会发起模型调用或结算，不覆盖窗口内真实失败。授权和业务可用性仍由真实调用证明。 |
| PraxisConsoleEvidenceUnknown | 5 分钟没有浏览器事件时，登录、Identity、目录、资产、页面均 unknown。 | 真实 Chrome 旅程已观测 5 个成功事件。单次运行只覆盖当前窗口。持续运行需要单独的本地巡检身份，避免把管理员登录常驻化。 |
| PraxisIdentityEvidenceUnknown | 唯一测试 OIDC qa_e2e_oidc 指向 https://sso.example.com，关联外部账号数为 0，未采到回调。 | 备份后核对无外部账号、登录事务和企业域名关联，在 Identity 数据库按租户、键、revision=2、类型及 issuer 删除唯一一行。实测 SSO 为 not_configured。若需要 SSO，应配置真实 IdP 并验证完整登录与回调。不能用普通密码登录代替。 |
| PraxisControlCommandQueueStalled | qa-cloud-home 已停用，项目退出名单无此账号。Control 重试 start，Identity 两分钟内拒绝 60 次。未下发所以 attempt 为 0。 | 核对账号、节点和代次后，通过 Control 现有 RequestRemoteRuntimeIdleStop 执行停用流程。start 以 owner_disabled 失败，stop 完成。三类队列均归零。长期应把 Identity 停用事件传给 Control，区分明确拒绝和临时错误，幂等执行已有停机流程。 |
| PraxisGuardReviewQueueStalled | 8 个未终审 finding，4 个直接注入、4 个间接注入，源决定为 block。阻断和人工终审是两件事。 | 经授权通过 Guard 正式审核接口逐条拒绝，理由为 insufficient_context。逐条关联复查 block、reject、insufficient_context 共 8 条。待审深度已归零。验收脚本应对模拟输入使用 simulate，确需真实拦截的验收须配套终审。不得清表或过滤测试样本。 |
| PraxisRuntimeEvidenceUnknown | Runtime 在消息进入时才检查本地签名准入，90 秒后观测过期。steer 分支原先未记录结果。 | 已构建 praxis-code-runtime:local-admission-probe。闲时重新验证受信文件的权限、内容和验签器配置，与进程加载副本比较。保留新鲜调用失败。旧实例仍绑定原摘要，需要通过受控镜像更新及工作区检查点后再验收。 |
| PraxisNodeCapacityCritical | 8 份预留总计 14 核、14 GiB，而实际容量为 10 核、约 7.75 GiB。7 台已停机，停止不释放绑定资源。数据盘实际使用约 98%，告警线为 90%。 | 备份后清退 6 个停用 QA 实例，保留管理员及另一个归属待核实的历史预留。清理 Praxis 闲置 Rust 构建缓存。CPU 预留 140% → 40%，内存 约 181% → 51.6%，磁盘约 98% → 86.5%。 |

**新增 PraxisRuntimeObservationMissing**。qa-cloud-flow 的容器已退出，但 Node 保留 ready，租约也已过期。Node 的心跳过滤过期租约，采集却仍按 ready 发起。已调用 Node inspect 核对容器，按实际返回的 runtime、owner、node、镜像和 fencing revision 校验，用 Control 的 RecordObservation 和 ReconcileNodeCommands 同步停止状态。未伪造检查点。当前只有 1 个应采集 Runtime，1 个成功。长期应由 Node 在租约过期后继续核对本地容器生命周期，不能仅从监控中过滤掉。

## 清退与一致性核验

本机备份目录位于项目同级的 `praxis-backups/monitoring-20261217-2131`，包含 Control、Node、Identity、Guard 的数据库归档及 6 个工作卷和容器元数据。已检查 pg_restore 可读性、卷归档目录和 SHA-256，未执行整库恢复演练。备份含敏感数据，仅限本机使用。需要恢复时按 scope 和原始 owner 对应提取，避免覆盖同期其他用户的变更。

停用账号无法走普通用户删除流程。按租户、用户、代次、节点及停机状态锁定 6 条记录，确认无会话、快照和在途命令，事务内清除 5 个空工作区映射，写入 Control 删除队列，由原有签名通道下发。6 个容器均已移除，Node 日志却只有 2 次删除成功。另 4 张专用网络均缺 Identity 连接，删除路径在移除容器后仍要求所有开发服务在线。Node 过滤过期租约，Control 的 confirmNodeRemovals 又把一次心跳缺席当作已完成，导致 4 份预留残留。

逐一核对网络归属标签、连接白名单、卷名哈希、容器引用及 Control 状态后，移除 4 张专用网络、6 个已备份工作卷，按清单在 Node 事务中清理对应的 4 组停止记录、启动回执及预留，保留历史日志和 fencing。Node 源码已将拆除校验与运行时网络校验分开，检查专属桥、归属、不可变网络 ID、没有 Runtime 占用及无外来连接，支持断点重试。回归测试通过。当前旧版 Node 仍在运行，未把现用数据库切换至另一存储版本。后续 Control 应要求签名删除回执，避免仅从心跳推断删除。

## 复测

使用现有 Prometheus 查询下列指标。先查原始证据，再等记录和告警规则完成下一轮求值。检查数据新鲜度，避免把旧的成功样本当成恢复。

```promql
ALERTS{alertstate=~"firing|pending"}
domainry_owner_dependency_state{owner=~"llm_gateway|secret|identity"}
domainry_owner_signal_availability{owner=~"console|runtime"}
praxis:control:command_queue_depth
praxis:guard:review_queue_depth
domainry_owner_capacity_utilization_ratio{owner="node"}
praxis_runtime_expected
praxis_runtime_scrape_success
```

[Console 探测脚本](console_journey.py) 使用 Python Playwright 和本机 Chrome，仅访问本地 Console。通过进程环境提供 LOCAL_CONSOLE_PROBE_LOGIN、LOCAL_CONSOLE_PROBE_PASSWORD。默认运行一次，--watch 每 180 秒重复一次，使用文件锁防止重复运行，遇到错误退出。巡检登录会产生真实登录审计和浏览器样本。不要把凭据写进仓库。若页面失败，应排查登录、模块签名、页面挂载和事件上报，禁止手动提交成功事件。

### 21:39 本机复核

- 29 个抓取目标全部健康，84 条告警和 88 条记录规则求值无错误。21:39:42 查询 ALERTS 仅剩 PraxisRuntimeEvidenceUnknown，无 pending。
- 21:39:02 Console 单次检查成功，包括 5 类事件及登出 HTTP 响应。未开启周期登录，空闲时仍会复发。
- 逐项检查 6 个 QA 实例，容器、网络、工作卷、Node 记录、预留和启动回执均无残留。Node 的 23 个 Docker 单测通过。
- 管理员实例依然运行旧镜像，采集成功但 runtime.message_admission 的 availability 为 2。候选镜像摘要为 sha256:bc159feb54e0bb437c54a03ae200932cbd2e207c95729b162fa3508bc4d06ef5，按摘要执行 --version 成功，未做工作区在线升级验证。Control 的 sql_repository.go 会拒绝直接改镜像，projects.go 的 request_upgrade 和 sql_cloud.go 的 provisionApprovedUpgrade 仅允许扩容。应先支持审批绑定目标镜像摘要、现有规格摘要及代次，备份并安全停机后通过原命令队列重建，核对 launch receipt、工作区、会话与空闲超过 90 秒的准入证据。不得关闭 requireCloudApproval。
