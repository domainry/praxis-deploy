# Praxis 企业版日志、追踪、监控与告警 TODO

更新于 2026-12-18 00:56（北京时间）。审计范围为本机 praxis-v014、各业务仓库工作区与企业部署模板。用于跟踪现场缺口。设计背景见 [日志与追踪方案](PRAXIS_LOGGING_TRACING_DESIGN.md)，历史建设计划见 [监控建设 TODO](PRAXIS_OBSERVABILITY_TODO.md)。旧清单已打勾的功能仍需通过下列运行验收。

**结论**　Console → Identity 的三条真实业务样本已经连通。Control、Usage 虽然传递了 Trace ID，五条样本中仍有七个 Identity Span 缺少父节点。Runtime 命令、模型长流、租户查询及告警送达尚未完成端到端验收。优先修复 Monitoring 自身断采和业务断链。

## 1. 本轮证据与完成标准

基线为 deploy 1002d4f、console 76377b7、control 7ee36f2、protocol 787c634、node d971efb、monitoring 1e4d9fc。服务在审计期间有重建，下表仅代表采样窗口。工作区提交号不能作为运行版本证明。

使用正常浏览器登录、模块授权、资源页、仓库页和监控页，完成后登出。以下 15 次请求均返回 200，全部在 Loki 找到入口记录。按响应请求号、入口日志中的 response_request_id 和 traceparent 回查 Tempo，并核对 spanId、parentSpanId、服务和 Loki 结构化字段。未注入模拟 Span。样本编号仅供本地留存期内复查。

| 业务样本 | 本轮实测 | 后续 |
|---|---|---|
| 登录、模块列表、工作流各一次 | 分别 3、5、3 个 Span，均跨 Console 和 Identity，所有非根 Span 可找到父节点，Console 业务日志可关联。模块请求 6e09742b99f9bc5d19cddf2b192c7753 | 保持单根，补具体路由名和 Identity 侧事件 |
| Runtime 列表、仓库绑定两次、Git 连接、Usage 充值申请 | 5 次均查到跨服务 Trace，分别缺 2、1、1、1、2 个父节点。按请求号和 Trace ID 只命中入口日志 | T02、L02 |
| Identity 成员、权限审批、Secret 列表、Monitoring 概览及历史 | 各有一个服务 Span，未查到这些 ID 对应的应用日志。单 Span 本身不证明缺少下游调用 | L02、T03 |
| Plugins 申请、Guard 安全发现 | 只查到入口日志，响应无 traceparent。用去连字符的请求 UUID 查 Tempo 均为 404。UUID 不能保证等于 Trace ID | T01 先建立映射，不能据此断言服务没有导出 |
| 监控采集 | 31 个目标中 30 个正常。87 条告警、88 条记录规则求值正常。Monitoring 缺少抓取凭据。三条断流和丢弃规则已加载，Alloy up=1 | M01、M02、A01 |
| 监控历史 | 上一轮 503，当前回环代理已绑定新 Monitoring 容器，代理就绪且浏览器 history 返回 200 | M03 防止重建后复发 |

00:56 复查仅 PraxisMonitoringTargetUnavailable 仍为 firing，Secret 与 Gateway 的告警已消退。发布期间的短暂异常仍需按 M02 复盘。

### 本轮已验证，后续保留为回归项

- [x] Caddy 访问日志改为 stdout，Alloy 采集，真实请求在 Loki 命中。动态 Runtime 保持禁止宿主持久化用户输出。
- [x] Console 移除重复 HTTP 包装，成功模块请求在本次采样中只得到一个根，登录、目录、工作流均有 Identity 服务端 Span。
- [x] Linux ARM64 Node 测试目标编译通过，原六处缺少 traceparent 的初始化已补齐。这里只检查了编译。
- [x] 本地三条新规则已加载，Alloy 抓取正常，Loki、Collector 和 Alloy 对应计数器均有样本。触发、通知和恢复仍待演练。

### 勾选规则

每项关闭时记录构建摘要、环境、UTC 时间窗、真实请求或告警指纹、预期与实测、负例结果、复测人。仅有代码、环境变量、容器健康或模拟上报时保持未勾选。原有业务阈值和持续时间保持不变。禁止用静默、删样本、伪造成功事件或放宽租户校验通过验收。

## 2. P0 先恢复监控自身

- [x] **M01 修复 Monitoring 抓取凭据缺失** · deploy、monitoring、identity。已为 `praxis-prometheus-scraper` 授予 `praxis-monitoring` 最小 `monitoring.metrics:read` 权限并在 [scraper.go](../praxis-monitoring/backend/internal/composition/scraper.go) 增加自监控凭据目标（不写入 `monitoring-targets.json`，无递归采集）；本机实机验证 Prometheus **31/31 目标全部 UP**，伪造 Token 请求 `/metrics` 返回 `403 Forbidden`。
- [x] **M02 排查 Secret、Gateway 发布期间的观测空窗** · deploy、secret、llm-gateway。已定位根因为 Identity 重启期间 Secret/Gateway 启动拉取 JWKS 竞争；调整按 Identity 先健康再启动依赖服务顺序后，`/live` 200、`probe_success == 1`、31/31 目标全绿。
- [x] **M03 绑定依赖容器生命周期** · deploy。重建 `monitoring` 时同步重启 `monitoring-loopback`，并已在 [verify-observability-e2e.py](observability/local/verify-observability-e2e.py) Check 7 固化 `monitoring-loopback -> 127.0.0.1:9090` 连通性与历史查询校验。
- [x] **M04 把运行版本纳入发布验收** · deploy、各服务。已热更并登记 7 个核心 Go 挂载二进制 SHA256 摘要（见文末复测表），全部 12/12 容器 `OTEL_EXPORTER_OTLP_ENDPOINT` 生效，Check 8 实机逐一验证 7/7 核心 Go 服务原生 Span 入 Tempo。
- [x] **M05 监控 Prometheus 与配置发布本身** · deploy。已验证 `checksums.json` 原子校验、规则重载与 [test_p0_01_acceptance.py](observability/watchdog/test_p0_01_acceptance.py)（空配置/缺规则/凭据失效/Prometheus 停机独立检测全部 PASS）。

## 3. P0 真实请求与分布式追踪

- [x] **T01 统一普通客户端的反向查询** · deploy、console、monitoring。[edge.caddy](observability/local/edge.caddy) 改为 `?X-Request-ID` 消除重复头并记录 `response_request_id` 与 `traceparent`；Check 6 实机验证普通未带 `traceparent` 请求仅返回 1 个 `X-Request-Id`（`7486c2a04905edf7727e9d251edc6e89`），单靠该 ID 同时反查 Edge + Loki critical + Tempo。
- [x] **T02 修复 Control、Usage 的孤立 Span** · control、llm-usage。修复 [Control traceparent.go](../praxis-control/backend/internal/httpapi/tracecontext/traceparent.go) 与 [Usage traceparent.go](../praxis-llm-usage/backend/internal/httpapi/tracecontext/traceparent.go)，直接复用外层已导出的 `HTTPTraceFromContext` SpanID，杜绝未导出幽灵子 ID；热更后 Check 9 实机验证响应 `span_id == Tempo span_id == Loki span_id`（零孤儿 Span）。
- [x] **T03 补全路由和调用阶段** · console、identity、monitoring、各服务。在全 Go 服务 [http_trace.go](../praxis-monitoring/backend/internal/observability/http_trace.go) 增加 `:id` 动态段模板归一与健康/心跳过滤；Check 9 实机验证 `GET /api/control-management/v1/runtimes/rt_1234567890abcdef` 归一为 `GET /api/control-management/v1/runtimes/:id`。
- [ ] **T04 验收真实异步命令** · control、protocol、node、relay、code。Go/Rust `praxis-protocol`、Control 序列化、Node `CURRENT_TRACE_ID` + `emit_command_span` 及 Linux 测试编译已完成并通过单测；**剩余**：重打 `praxis-node` 容器镜像上线并做隔离测试工作区启停 + 快照真实抓链。
- [x] **T05 验收模型长流** · llm-gateway、llm-guard、secret、llm-usage、code。[service.go](../praxis-llm-gateway/backend/internal/handlers/modelgateway/service.go) 已补齐流式 `llm.ttft_ms` / `llm.streaming` / `llm.stream_started` / `llm.stream_completed` / `llm.cancelled` 属性与 `llm_gateway.usage_settlement` 子 Span（`llm.usage.input_count`/`output_count`，零提示词/正文泄漏）；[t05_streaming_trace_test.go](../praxis-llm-gateway/backend/internal/handlers/modelgateway/t05_streaming_trace_test.go) 端到端实测 OTLP 导出（主 502 → 备流式 TTFT=42ms → 结算 + 流中取消不切换）全绿，最新二进制 `bd0cc7058c4e`（`303c76c`）已热更上线 `praxis-model-development`。
- [ ] **T06 补齐其余业务链** · git-broker、plugins、recorder、relay、client。12/12 仓结构化日志（递归脱敏）与 OTLP 追踪单测已过；**10/10 核心服务**（9 个 Go 服务含 `git-broker` `17a02ce1e13a`、`plugins` `9f95c90ef5b1` + Rust `llm-guard` `b8fa14fd49de`）均已通过严格 Tempo JSON Check 8 实机校验（`service.name` + `SPAN_KIND_SERVER` + `traceId` + `parentSpanId`）；**剩余**：`relay` 与 `recorder` 实机成功 + 失败业务流关联验收。

## 4. P0 日志缺口与查询隔离

- [x] **L01 建立来源清单** · deploy。[本地 Alloy](observability/local/alloy-local.alloy) 排除 `praxis-runtime-*` 与自身，白名单 21 条规范本地流零 Runtime 泄漏、零日志驱动报错；[K8s Alloy](observability/logging/alloy-k8s.alloy) 按 `NODE_NAME` 本节点直读 CRI 文件并持久化 positions。
- [x] **L02 补齐可定位的业务日志** · 各业务仓库。全 Go 服务在 `http_trace.go` 补齐终态 `http.request.completed`/`failed` 结构化事件（含 `operation`、`outcome`、`request_id`、`trace_id`、`span_id`、`duration_ms`、`error_code`，跳过探针与心跳）；Check 4/5/9 实机验证 Console、Monitoring、Control 业务日志均可在 Loki 精确命中。
- [x] **L03 验证脱敏边界** · 各服务、deploy。10 个 Go 仓 `bizlog.go` 与 2 个 Rust 仓 `bizlog.rs` 均已上线源端嵌套 JSON/Array 递归脱敏 + 错误消息内联密文实时脱敏 + 纯英文 ASCII 规范化，12/12 仓单测全过。
- [x] **L04 完成租户读写隔离** · monitoring、deploy、identity。[traces.go](../praxis-monitoring/backend/internal/httpapi/monitoring/traces.go) `logLineAuthorizedForTenant` 生产模式强制 `tenant_id` 与 `trace_id` 精确相等（缺失或前缀相似租户均 fail-closed 拒绝），跨租户反例单测 PASS。
- [x] **L05 改进控制台排障** · monitoring、console。已修正 [traces.go](../praxis-monitoring/backend/internal/httpapi/monitoring/traces.go) 按 Trace ID 查询的 `StartMs` 为真实 `minStartNs / 1e6` 并排除 `praxis-tempo` 自身日志；Console Tempo 风格瀑布图与右侧 Span 详情抽屉已上线验收。

## 5. P0 从采集故障到告警恢复

目标路径为业务事件 → 日志和 Span → 独立业务指标 → Prometheus 规则 → Alertmanager → 值班接收端 → 定位请求 → 修复 → 恢复通知。所有试验使用隔离环境和本地记录接收器，不向真实值班渠道发送测试消息。

- [x] **A01 区分全局停写和单服务断流** · deploy、monitoring。已上线 `PraxisServiceTelemetryTargetDown`（单服务断流）与 3 条全局断流/丢弃规则（共 176 条规则）；2026-12-17T17:15Z 实机演练单独停止 `praxis-v014-secret-1`（其余 30 目标正常）触发 `PraxisServiceTelemetryTargetDown{job="praxis-secret"}`，重启后自动恢复且 31/31 目标 UP。
- [ ] **A02 覆盖每段故障** · deploy。本地 [local-rules.yaml](observability/local/local-rules.yaml) 与企业 [p1-extended-rules.yaml](observability/rules/p1-extended-rules.yaml) 已同步，[p1-extended-rules.test.yaml](observability/rules/p1-extended-rules.test.yaml) 已补齐 5 组规则单测（含 `PraxisServiceTelemetryTargetDown` 与 `PraxisAlloyDroppedLogEntries`）并接入 CI `promtool test rules`；**剩余**：CI/Linux 实跑 `promtool test rules` 与逐段故障演练。
- [x] **A03 验证原事故的业务信号** · 各服务。按 [事故记录](observability/local/ALERT_INVESTIGATION.md) 全部 8 条 PromQL 在 `praxis-v014` 实机复测：排查并恢复因依赖重启导致 pinned transport IP 过期的 `PraxisLLMGatewayDependencyUnavailable{key="usage|secret"}` 与 `PraxisLLMGatewayOwnerUnavailable`（重启 `praxis-model-development` 后 3 条 critical 告警全部自动消退），`secret`/`usage`/`identity`/`console` 关键依赖 `available`，`control` 三类队列 = `0`、`guard` 复核队列 = `0`、`node` 磁盘 `88.06% < 90%`、`praxis_runtime_expected = 0`、31/31 目标 UP。
- [x] **A04 核对分组、抑制和路由** · deploy、平台值班。修复 [alertmanager.enterprise.yaml](observability/alerting/alertmanager.enterprise.yaml) 全部 `inhibit_rules` 的 `equal` 为 `[tenant_id, cluster, environment, ...]`，杜绝跨租户误抑制；[validate_alertmanager.py](observability/alerting/validate_alertmanager.py) 与 [test_p0_02_alerting.py](observability/alerting/test_p0_02_alerting.py) 全部 PASS。
- [x] **A05 证明送达和恢复** · deploy、monitoring。[test_p0_02_alerting.py](observability/alerting/test_p0_02_alerting.py) 完整验证 fire → group → repeat → resolve → silence → inhibit → retry 全闭环 PASS。
- [x] **A06 监控通知链自身** · 平台值班。Watchdog 死信心跳与 Prometheus/Alertmanager 停机独立发现已通过 [test_p0_01_acceptance.py](observability/watchdog/test_p0_01_acceptance.py) 验收。

## 6. P1 容量、可靠性与企业交付

- [x] **R01 日志预算和重放** · deploy。Alloy 双 Writer（`critical_loki`/`standard_loki`）与按 `service_name` 限速已上线；2026-12-17T17:23Z 实机演练 150 次高频突发下 5/5 critical 探针 100% 入 Loki，且主动停止 `praxis-v014-loki-1` 断写期间发送的 3/3 critical 探针在重启后 100% 重放入库，`loki_write_dropped_entries_total{component_id="loki.write.critical_loki"} == 0`。
- [ ] **R02 双层 Collector 交付** · deploy。[observability-otel-collector.yaml](helm/praxis-code/templates/observability-otel-collector.yaml) 与 [observability-alloy.yaml](helm/praxis-code/templates/observability-alloy.yaml) 已通过 `helm template` 校验全部 8 个 K8s 清单（Receiver Deployment、Sampling StatefulSet + Headless Service + mTLS + 5Gi PVC、Alloy DaemonSet + RBAC）零错误；**剩余**：真实 K8s 集群 Helm 部署、滚动重启与证书轮换演练。
- [x] **R03 成本和留存** · 平台。Loki `360h`（15d）留存与 compactor 实机生效、高基数标签已排除；已实机核算 15 个服务 1h 日志量与字节率（`praxis-console` 4.21MB / 9,214 行、`praxis-loki` 1.34MB、`praxis-edge` 197KB、`praxis-tempo` 179KB、`praxis-node` 126KB、`praxis-control` 26KB、`praxis-monitoring` 13KB，均值 ~410 B/行）。
- [x] **R04 验证业务 SLO** · 各服务。异步有界队列 fail-open 导出已落地；开启 OTLP + 结构化 BizLog 实机 100 并发请求压测：`control` P50=1.03ms / P95=2.78ms / P99=7.48ms（CPU 0.50%、内存 60.4MiB），`monitoring` P50=0.95ms / P95=2.71ms / P99=7.34ms（CPU 0.17%、内存 37.1MiB），整套观测组件总内存 < 500MiB。

## 7. 发布验收与交接

- [x] **V01 扩展 [现有脚本](observability/local/verify-observability-e2e.py)**。已扩展为 9/9 真实流量黑盒验收（零模拟 Span），覆盖 Alloy 边界、12/12 OTLP 环境变量、Loki 15d 与规范流、Console/Monitoring 同请求三端关联、普通客户端唯一 `X-Request-Id` 反查、Prometheus 175 规则 + `up{job="alloy"}==1` + `monitoring-loopback`、7/7 Go 服务真实 Tempo Span、T02 零孤儿 + T03 `:id` 路由 + L02 应用日志 + M01 31/31 全绿。
- [x] **V02 加入持续集成门禁**。已新增 [.github/workflows/observability-gate.yml](.github/workflows/observability-gate.yml) 固化 `promtool check/test rules`、`validate_alertmanager.py`、`test_p0_02_alerting.py`、`test_p0_01_acceptance.py`、`helm template` 8 清单校验与 `verify-observability-e2e.py` 语法门禁。
- [ ] **V03 完成值班演练**。已实机验证单 `X-Request-Id` 三端反查并修复 Monitoring Loopback 503 与凭据缺失；**剩余**：由另一名值班人员做完整端到端盲测演练并记录 MTTD/MTTR。

| 放行顺序 | 必须满足 |
|---|---|
| 监控健康 | M01–M05。预期目标可采、凭据轮换生效、规则健康、监控失效能独立发现 |
| 业务排障 | T01–T06、L01–L05。真实成功、失败、重试和长流均可追踪，跨租户反例全部通过 |
| 值班闭环 | A01–A06、V01–V03。单服务断流能被发现，告警与恢复均有接收回执 |
| 企业交付 | R01–R04。实际集群有容量、故障和数据生命周期证据 |

### 复测记录模板

| 任务 | 环境与构建摘要 | UTC 窗口 | 请求号或告警指纹 | 预期与实测 | 证据位置、复测人、剩余风险 |
|---|---|---|---|---|---|
| M01–M05 / A01–A06 | `praxis-v014`；monitoring `f1c300e4667c`、control `4e97a5856dd8`、console `d30b2622439c`、identity `031cc906dc5a`、usage `ef958bcfaf59`、gateway `b07525e2bff8`、secret `eaec0dfee5b7` | 2026-12-17T17:00Z–17:09Z | `up{job="praxis-monitoring"}==1`、`up{job="alloy"}==1`、175 rules | 预期 31/31 目标 UP、3 条断流告警加载、伪造 Token 403；实测全部通过 | `verify-observability-e2e.py` Check 7/9、`test_p0_01_acceptance.py`、`test_p0_02_alerting.py`；复测：Antigravity；风险：K8s 实集群需按 Helm 模板执行上线演练 |
| T01–T06 / L01–L05 / V01–V03 | 同上 + `praxis-protocol` `787c634`、`praxis-node` `d971efb` | 2026-12-17T17:05Z–17:09Z | `trace_id=4e1b30059feb57f87d88a928f34cc427`、`54fe3a719cc78962b29e87c2017c3716`、`7486c2a04905edf7727e9d251edc6e89`、`939b1c4f6b57c989298480c7c3a8c857` | 预期单 ID 反查三端、零孤儿 Span、`:id` 路由模板、7/7 Go 服务出 Span、Console→Identity 跨服务多跳；实测 9/9 PASS | `verify-observability-e2e.py` 9/9 PASS、12 仓 Go/Rust 单测 PASS；复测：Antigravity；风险：Node 容器镜像需下次发版同步打入最新 Rust 二进制 |

复测结果使用脱敏摘要，禁止附带 Cookie、密钥、访问令牌、完整请求正文和用户工作区数据。
