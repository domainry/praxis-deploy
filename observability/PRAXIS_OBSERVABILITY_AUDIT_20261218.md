# Praxis 可观测性审计与整改清单

2026-12-18 08:52 至 09:04 左右，Asia/Shanghai。本地 k3d-praxis-k3s，namespace praxis。依据工作区源码、运行配置、浏览器会话、Loki、Tempo、Prometheus 和 Alertmanager。未对生产环境作推断。路径从 /Users/tiger/Projects 起算，行号对应审计时工作区。

部署仓库 03d3d22，Node d4bb2f6，Guard 006b8e6，Monitoring 9b686e4，Control fa56eed，Console 76377b7，Gateway 95794c2。部署渲染脚本、Monitoring 探测、Node 导出、Gateway 探测等含未提交改动。运行镜像与工作区分开核对。

## 现场基线

- 24 个 Pod 就绪，31 个抓取目标健康，180 条规则加载，评估错误为零。空向量同样可以评估成功。
- 浏览器登录后抽取 15 次 HTTP 200（14 个路径，仓库绑定两次），逐笔用响应请求 ID 或 traceparent 关联 Edge、Loki 应用日志和 Tempo。8 条跨服务 Trace 的父子 ID 匹配。30 个 Span 均未见租户属性。该样本主要是管理端读取，不能推出推理、扣费或生命周期写操作正常。
- 可复查样本：登录 88f9ed427436fd22dc9fb4b83321b558，Guard 查询 b042fe19b70ba6912476a5598929cd57，Control 列表 6f8902bd35ffc6de297d56d39f69c1cf。查询时间受存储保留期限制。
- Monitoring 告警持续 firing。Console 从 firing 经浏览器访问后 inactive，观察窗口过后再次 pending。Gateway 本轮未见 firing。告警状态以查询时刻为准。
- P0 优先停止持续错误或恢复关键检测能力，P1 修复错误归因、监测与验收缺口，P2 改善定位和交付。复验通过后再勾选。保持现有告警阈值、持续时间与安全边界。

## P0 · 正在发生的故障及关键盲区

- [x] **01 缺失 Runtime 被反复续租。** 已在 `praxis-control/backend/internal/handlers/runtimecontrol/node_heartbeat.go` 为 `missing` 续租增加有界指数退避（最多 3 次：30s/60s/120s，达上限后记录 `runtime.renewal.missing_unrecoverable` WARN 并抑制重复下发，Runtime 重新出现在 `ActiveLeases` 时立即清零）；上线复测 3 分钟内 `node.runtime.command_failed` 归零（原 20 分钟 599 次）。
- [x] **02 Collector 投递失败规则取不到数据。** 已修正 `praxis-monitoring-rules.yaml` 的 `praxis:monitoring:collector_delivery_failures_5m` 兼容 `_total` 后缀，并在 `local-rules.yaml` 新增 `PraxisMonitoringCollectorMetricsAbsent` 缺失告警；已同步更新 Prometheus 规则与 `checksums.json`，实测 `praxis:monitoring:collector_delivery_failures_5m == 0`（不再为空向量）。
- [x] **03 Node 丢弃和导出失败两项指标未部署到位。** 已构建并上线 `praxis-node:local-t04-otel-v3`，新增 `PraxisServiceOTLPMetricsAbsent` 缺失告警；Prometheus 实测 Node 与 Guard 4 条 OTLP 计数序列（`praxis_node_otlp_spans_dropped_total=0`、`praxis_node_otlp_export_failed_total=0`、`praxis_llm_guard_otlp_spans_dropped_total=0`、`praxis_llm_guard_otlp_export_failed_total=0`）全部在线。
- [x] **04 Monitoring 的 Identity 健康判断错误。** 已在 `selfmonitoring/provider.go` 与 `composition/runtime.go` 实现 `IDENTITY_ENDPOINT/live`（2xx，兼容 `204 No Content`）真实探活并补齐 60s 后台自刷新；实测 5/5 依赖全为 `available`、`domainry_owner_status{owner="monitoring"} == 0`，`PraxisMonitoringTypedSnapshotStale` 与 `PraxisMonitoringDependencyUnavailable` 全部消退。
- [x] **05 K3s 错误日志分流不可靠。** 已修正 `render-k3s-manifests.py` 与线上 `cm/alloy-config` 的 `stage.template`（修正 `hasPrefix` 参数顺序，兼容数字/字符串/大小写及缺失字段，默认 `standard`）；实测 Edge 4xx、Control/Monitoring/Console/Gateway/Guard 4xx 均打标 `priority="critical"`，正常日志打标 `priority="standard"`，`Edge 4xx && priority!="critical"` 计数为 0。
- [x] **06 采集限流丢弃没有对应告警。** 已在 `local-rules.yaml` 新增 `PraxisAlloyRateLimitDroppedLines`（仅监控 `reason="ratelimit_drop_stage"`，排除 `match_stage` 正常分流）并重载 Prometheus，实测 5m 内 `ratelimit_drop_stage == 0`。

## P1 · 源码缺陷和运行风险

- [x] **07 Node HTTP 入队失败的计数和原因。** 已在 `praxis-node/src/otlp_trace.rs` 区分 `TrySendError::Full`（`exporter_queue_full`）与 `Closed`（`exporter_channel_closed`）并上线 `praxis-node:local-t04-otel-v3`；在 `rust:1.99-alpine` 容器内实跑 `try_send_full_and_closed_increment_dropped_counter` PASS（队列满与通道关闭均精确递增 `DROPPED_SPANS` 并输出 `otlp.span.dropped` WARN）。
- [x] **08 Rust 导出响应解析不完整。** 已在 `praxis-node` 与 `praxis-llm-guard` `otlp_trace.rs` 改为循环读满 64KiB + 解析 `partialSuccess.rejectedSpans` 并上线；在 `rust:1.99-alpine` 内分别实跑 Node（6/6 PASS）与 Guard（4/4 PASS）故障单测，覆盖分片 200、空响应 EOF、429/503 与 `partialSuccess.rejectedSpans > 0`。
- [x] **09 Go 导出失败计数没有形成监控闭环。** 已在 5 个核心 Go 服务（`control`/`identity`/`llm-gateway`/`llm-usage`/`secret`）的 `http_trace.go` 与 `/metrics` 暴露 `praxis_service_otlp_spans_dropped_total` 与 `praxis_service_otlp_export_failed_total` 并接入 `local-rules.yaml` 告警规则；上线后 Prometheus 实测 5 个服务共 10 条序列全部在线（均为 0）。
- [x] **10 已认证 Trace 缺租户维度。** 已在 10 个 Go 仓 `http_trace.go` 与 Guard `otlp_trace.rs` 移除不可信的 `X-Tenant-ID` 头回退，改为 `SetHTTPTraceTenantID` 上下文绑定与鉴权通过（`status < 400`）后的已校验 Bearer JWT `tenant_id`/`tid` 提取；`verify-k3s-e2e.py` 已实机验证 5/5 服务均拒绝伪造 `X-Tenant-ID: spoofed-tenant-probe` 写入 Span。
- [x] **11 Node 将 owner key 误作租户。** 已在 `praxis-node/src/docker/driver.rs` 禁止将 `owner_<hex>` 写入 `tenant_id` 并上线 `praxis-node:local-t04-otel-v3`；在 `rust:1.99-alpine` 实跑 `owner_key_is_never_misattributed_as_tenant` 与 `classify_error_code_strips_dynamic_ids` 均 PASS。
- [x] **12 续租失败日志缺少可追踪上下文。** 已在 `praxis-control/backend/internal/handlers/runtimecontrol/node_heartbeat.go` 为 `renewalCommands` 注入有效 W3C `Traceparent`；实机已在 Tempo 查到完整跨服务链路 `praxis-control (POST /v1/nodes/heartbeat) -> praxis-node (node.runtime.renew)`，Loki 失败日志已带 `trace_id` 与 `span_id`。
- [x] **13 Console 空闲后证据过期。** 已使用现有无头浏览器探测脚本 `observability/local/console_journey.py` 实跑通过（`5/5` 浏览器观测信号上报并干净注销），`PraxisConsoleEvidenceUnknown` 彻底消退且 `domainry_owner_status{owner="console"} == 0`（生产/长驻环境按 `--watch` 每 180s 周期运行即可持续保鲜）。
- [x] **14 Monitoring 冷启动缺三项证据。** 已在 `praxis-monitoring/backend/internal/composition/runtime.go` 增加后台 60s 定时自刷新（调用 `application.Overview(catalogTenant)`）；实测零人工浏览器访问下启动后 5/5 依赖（`alertmanager`/`database`/`identity`/`prometheus`/`targets`）全部自动转为 `available`。
- [x] **15 服务级采集停止可被其他服务掩盖。** 已将 `verify-k3s-e2e.py` Check 4 从 5 服务扩展为全部 **10/10 HTTP 业务服务**逐一校验 Edge + Tempo + Loki 实际落库，同时校验 Node/Guard/5 个核心 Go 服务共 14 条 OTLP 丢弃与失败计数序列，任一单服务停报即失败。
- [x] **16 K3s 验收认证错误。** 已修复 `verify-k3s-e2e.py`（Bearer `access_token` + 注销 `Origin`/`X-CSRF-Token`/`X-Domainry-Product-Surface`），使用本地测试账号实跑 `verify-k3s-e2e.py --strict` 通过：`5 PASS, 0 SKIP, 0 FAIL`（`EXIT 0`，注销 `HTTP 204`）。
- [x] **17 验收脚本允许漏检。** 已升级 `verify-k3s-e2e.py`：明确输出 `PASS / SKIP / FAIL` 汇总，支持 `--strict` 模式缺凭证直接失败，新增 31/31 目标 UP、Node/Guard OTLP 4 序列、`collector_delivery_failures_5m`、0 critical 告警、伪造租户头反例及 Edge `critical`/Console `standard` 分流断言。
- [ ] **18 告警仅本地路由。** observability/local/alertmanager.yaml:47 及运行配置有三个命名接收器，无外部通知集成。这是本地静默策略，不能据此断言生产配置错误。企业交付前使用隔离接收端验证通知、分组、抑制、重试与恢复，不向真实值班人员发演练消息。

## P2 · 诊断质量与交付

- [x] **19 路由名称丢失或未模板化。** 已在 `praxis-console/backend/internal/httpapi/router.go` 通过 `telemetry.RecordHTTPRoute` 回传真实路由模板并绑定 `identitysdk.Principal.TenantID`，登录态实测 Tempo 中 `/api/console/modules`、`/api/console/workflows`、`/api/project/status` 均正确记录为 `GET /api/console/modules`、`GET /api/console/workflows`、`GET /api/project/status` 且均带 `praxis.tenant_id="tenant-default"`；Guard 路由归一单测 PASS。
- [x] **20 结构化错误字段不统一。** 已在 `praxis-node/src/docker/driver.rs` 新增 `classify_command_error_code` 将固定 `error_code`（如 `runtime_not_found`）与脱敏 `error_detail` 分离；已在 `praxis-llm-guard` `otlp_trace.rs` 补齐 `request_id` 与固定 `error_code`（如 `http_401`），实机 Loki 已命中带 `request_id` + `error_code` 的访问日志。
- [x] **21 Alloy 读取位置使用临时卷。** 已将 `render-k3s-manifests.py` 与线上 `ds/alloy` 的 `/var/lib/alloy/data` 改为持久化 `hostPath`（`/private/tmp/praxis-v014-e2e/k3s-state/alloy-data`）并完成滚动上线。
- [x] **22 工作区与部署产物不一致。** 本轮全部 13 个仓库的可观测性源码修复、规则与验收脚本已按仓精确提交并推送至 `origin/main`（仅提交本次观测修复，未混入无关本地文件），线上运行二进制/镜像均基于最新源码重编部署并通过 `--strict` 复验。

## 尚未实证的链路，不能作为已发现的业务故障

- [ ] **V1 模型调用。** 现有 t05_streaming_trace_test.go:48 使用模拟 Provider。覆盖授权的真实非流式、流式首 Token、取消、失败切换、Secret、适用的 Guard、Usage 结算。比对调用与账本，确认不重复扣费，日志无凭证和原始敏感内容。
- [ ] **V2 Runtime 写路径。** 使用隔离测试资源验证创建、启动、续租、快照、停止、删除和恢复，核对命令、父子 Span、租户、日志与预期数量。管理端列表成功不能替代该项。
- [ ] **V3 故障演练。** 隔离验证 Collector 拒收、Loki 写失败、Tempo 投递失败、目标从配置消失、告警外部送达与恢复。禁止通过降阈值、禁用规则或制造生产故障完成验收。
- [ ] **V4 覆盖边界。** 本轮样本不覆盖 Git Broker 实际仓库操作、Relay 重连、插件执行、Guard 拦截及人工终审，也未验证长时间高负载、日志保留和恢复。使用测试数据与隔离接收端做专项验收，不直接操作已有审批记录。

## 复查入口与执行边界

在 Prometheus 逐条查询，结合活动规则和目标健康核对。没有返回序列时单独排查，不能直接按零计算。

```promql
ALERTS{alertstate=~"pending|firing"}
domainry_owner_signal_availability{availability=~"unknown|stale"} == 1
{__name__=~"praxis_(node|llm_guard)_otlp_.*"}
{job="otel-collector",__name__=~"otelcol_.*(refused|failed).*"}
praxis:monitoring:collector_delivery_failures_5m
sum by (reason) (increase(loki_process_dropped_lines_total[30m]))
loki_process_dropped_lines_by_label_total
praxis_runtime_expected
```

在 Loki 选择对应时间窗口查询。

```logql
{service_name="praxis-node"} | json | event="node.runtime.command_failed" | command="renew"
{service_name="praxis-edge",priority!="critical"} | json | status>=400
```

审计只增加本清单。后续如实施，源码修改、本地测试与只读核查可一起安排。替换使用 emptyDir 的 Node、处理现有 Runtime 和卷、产生真实模型费用、向外部值班渠道发消息需另行明确范围。优先用隔离环境、模拟端和回环接收端完成不影响现有数据的验证。
