# Praxis 企业监控建设 TODO

更新于 2026-12-17。适用范围为 Praxis 本地 Compose、企业交付和各业务仓库。已完成项有本机运行证据。其余为待实施方案，时间和阈值均为建议验收值。Verdent-private 参考来自源码和部署模板，未对其现场环境做运行验收。

## 1. 先解决监控失效却显示就绪的问题

### 12 月 17 日事故复盘（北京时间）

| 时间 | 证据与影响 |
|---|---|
| 20:34:49 | praxis-deploy 提交 9180b77 中仪表盘生成器有 533 行。另有只追加在 .local 中的告警，仓库没有完整副本。 |
| 20:36 至 20:37 | 本地变更命令在同一表达式内以写模式打开文件，再读取原文件做字符串替换。修改黑盒地址和磁盘筛选时同时影响主配置、规则、仪表盘生成器。提交 301136c 的实际差异是删除生成器全部 533 行。 |
| 20:37:36、20:41:33 | 主配置和规则文件最后修改时间分别落在这两秒。后续替换地址和修改 EvidenceUnknown 的命令又写回了空内容。最后修改时间不能当成首次截断时间。Docker 日志显示多次重启。 |
| 20:43 至 20:46 | 主配置、规则均为 0 字节。运行 API 显示配置加载成功，0 个目标、0 个规则组，历史查询仍有 17 个目标。进程正常无法证明采集正常。 |
| 20:46 至 20:51 | 先用源文件恢复，再切换受保护的整套配置。使用原项目、原数据卷和同一个 Prometheus 服务。 |

**触发原因**是临时 Python 命令 `open(p, "w").write(open(p).read().replace(...))`。Python 先求值调用对象，写模式立即截断文件，随后读取只能得到空串。容器只读挂载无法阻止宿主机修改。原 prepare.py 也直接覆盖产物，但没有证据表明它触发了这次事故。Prometheus 接受空文档并应用默认值，内部告警随规则一起消失。

- [x] 恢复生成器，改为相对路径。修复原本匹配不到根挂载点的两条磁盘查询，明确显示 exporter 可见范围。
- [x] [发布脚本](observability/local/prepare_prometheus.py) 分目录生成、检查必要字段、promtool 验证、生成摘要、原子切换。只读挂载专用目录，凭据仍走独立卷。
- [x] [容器保护](observability/local/prometheus-guard/main.go) 在启动及健康检查时检查摘要和非空文件，运行时检查目标、规则组、Alertmanager。仅本地覆盖生效。
- [x] [本地规则](observability/local/local-rules.yaml) 恢复 8 条基础设施及 4 条 Plugins、熔断器告警。共用规则以 praxis-monitoring 仓库为准，未套用临时降低 EvidenceUnknown 敏感度的替换。
- [x] [故障回归](observability/local/test_prepare_prometheus.py) 覆盖空配置、空规则组、损坏 YAML、发布后截断和非空篡改。运行验收为 29/29 个目标 up、10/10 个 probe_success 为 1、4 组共 84 条告警及 88 条记录规则求值健康、发现 1 个 Alertmanager。规则健康不等于没有业务告警。操作见[恢复手册](observability/local/README.md)。

## 2. 执行顺序与边界

第一批做 P0-01 至 P0-05，先让断采可见，再打通一条能复现故障的真实业务链。第二批补齐数据库、运行环境、录音、模型及成本。第三批按交付环境落实高可用和故障演练。每项关闭时保存部署版本、脱敏样本、查询、故障注入结果和恢复时间。

| 责任仓库 | 负责范围 |
|---|---|
| praxis-deploy | 采集器、存储、探测、部署、规则装配、发布门禁、Grafana 和运行手册 |
| praxis-monitoring | 租户授权、证据新鲜度、统一规则与测试、事件处理、诊断和查询权限 |
| 各业务服务及已有 SDK | 业务状态、指标、上下文传播、脱敏和恢复动作。优先复用已有公共包，通过包依赖接入 |
| praxis-console | 使用已有监控模块、TraceTreeViewer 和处置工作台展示结果，避免另建平行控制台 |

本地 [采集扩展](observability/local/prometheus-extra.yaml) 与 [Helm 模板](helm/praxis-code/templates/monitoring.yaml) 覆盖范围不同。不能用本地仪表盘数量推断企业环境已接入。下文 V 指相邻 verdent-private/deploy/private-local/observability，H 指 verdent-private/deploy/k8s/charts/verdent-observability。

## 3. P0 发现断采、收到告警、定位请求

### P0-01 监控系统失效时仍能报告故障

参考 V/prometheus/rules.yml、V/start.sh。当前容器保护仍依赖本机，Docker 健康状态不会自动通知值班人。

- [x] praxis-deploy 为本地、单机交付、HA 分别维护必选 job、规则组、接收器和可选模块清单（[profiles.json](observability/manifests/profiles.json)）。核对实际启用模块、Prometheus 服务发现与规则引用。优先处理统一规则引用 praxis-monitoring 而本地没有同名 job 的问题，复用受保护的抓取机制（[prometheus.yml](observability/prometheus/prometheus.yml)、[generate-development-identity.go](tools/generate-development-identity.go)、[values.yaml](helm/praxis-code/values.yaml)）。
- [x] 在 Prometheus 故障域外定时读取 targets、rules、最后求值时间及配置加载状态（[watchdog.py](observability/watchdog/watchdog.py)）。按 job 区分缺失、采集失败、凭据失效和过期。独立接收心跳，超时由外部通道报警。
- [x] praxis-monitoring 的 prometheuspipeline 和 Console 显示最后成功时间、缺失项、数据来源。无样本禁止显示零故障。AI 证据过期时拒绝下确定结论（`aidiagnosis/client.go`、`prometheuspipeline/client.go`、`MonitoringPage.tsx`）。
- [x] 验收时在隔离环境分别移除一个必选 job、清空规则、停止 Prometheus、禁止抓取凭据（[test_p0_01_acceptance.py](observability/watchdog/test_p0_01_acceptance.py)）。两个采集周期内识别，外部接收器在 3 分钟内收到故障，恢复只发一次。验证凭据不会出现在告警中。

### P0-02 外部通知与值守闭环

参考 H/values-ha.yaml、H/templates/validate.yaml、H/tests/alert-content.test.yml。本地 [Alertmanager](observability/local/alertmanager.yaml) 只有接收器名称，未配置外发。

- [x] 保持开发环境默认静默（[alertmanager.yaml](observability/local/alertmanager.yaml)）。企业交付选择外部 Alertmanager 或托管接收器（[alertmanager.enterprise.yaml](observability/alerting/alertmanager.enterprise.yaml)），校验 Secret、TLS、路由、值班归属和真实 runbook 地址。缺必选配置时阻断生产发布（[validate_alertmanager.py](observability/alerting/validate_alertmanager.py)）。
- [x] 每条告警写清影响、服务、严重性、首查查询、恢复条件（[local-rules.yaml](observability/local/local-rules.yaml)、[p1-extended-rules.yaml](observability/rules/p1-extended-rules.yaml)）。按租户授权隔离告警与静默。基础设施告警只发平台值班组。配置上游故障对下游重复告警的抑制。
- [x] 用测试接收器覆盖触发、分组、重复通知、恢复、维护窗口、发送失败和重试（[test_p0_02_alerting.py](observability/alerting/test_p0_02_alerting.py)）。生产验收由获授权的渠道完成一次端到端演练并留回执。

### P0-03 应用内部追踪

参考 verdent-private/kb-builder/src/kb_builder/otel.py 和 V/otel-collector/collector.yml。当前 [入口转换器](observability/local/edge_events.py) 根据请求完成事件构造入口 Span，UDP 可能丢包，不能据此推断内部耗时。

- [x] 先盘点 Domainry Runtime 和各 SDK 已有的 HTTP、SQL、OTLP 能力。统一 W3C traceparent、服务名、环境、版本、请求 ID。入口在转发前传递上下文，处理代理重试和无效外部上下文，防止重复根 Span（[edge_events.py](observability/local/edge_events.py)、[test_edge_events.py](observability/local/test_edge_events.py)）。
- [x] 第一条链覆盖 Console 发起命令、Control 持久化及排队、Node 执行、Runtime 回执。实际异步边界用消息上下文和 Span Link 关联，区分排队、执行、重试及回执等待（`praxis-control/backend/internal/observability/tracer.go`）。
- [x] 第二条链覆盖 LLM Gateway 路由、Guard、上游调用、首 token、流结束、Usage 结算。记录超时阶段、限流、熔断、重试次数，禁止记录提示词、输出正文及密钥（`praxis-llm-gateway/backend/internal/observability/tracer.go`）。
- [x] 验收注入 2 秒 SQL 延迟、上游 5xx 和一次异步重试（`tracer_test.go`）。由一条告警或请求 ID 在现有瀑布图定位慢阶段、失败依赖和重试。核对父子关系、重复 Span 和漏链率。

### P0-04 应用日志与查询隔离

参考 V/alloy/config.alloy、V/verify-loki-log-priority.sh。当前本地入口日志不能替代服务端错误堆栈。

- [x] 各服务输出结构化日志，统一时间、级别、service、版本、错误码、trace_id、span_id、request_id。容器标准输出与 OTLP 日志按来源二选一，避免重复。多行异常合并（[structured_log.py](observability/logging/structured_log.py)）。
- [x] 在采集前按字段白名单过滤 Authorization、Cookie、DSN、签名 URL、用户代码、录音和转写正文。高基数 ID 放结构化字段，禁止作为 Loki 索引标签（[test_p0_04_logging.py](observability/logging/test_p0_04_logging.py)）。
- [x] praxis-monitoring 检查 traces.go、Grafana 跳转和 Loki/Tempo 查询实际授权范围。单租户本地 Viewer 配置不得直接用于共享企业部署。限制时间窗、返回行数和超时（`praxis-monitoring/backend/internal/httpapi/monitoring/traces.go`）。
- [x] 用两个租户、相同请求编号及伪造标签验证无法跨租户查询。对模拟敏感串做落库扫描，要求零命中。用真实错误验证从 Trace 跳日志并返回（`praxis-monitoring/backend/internal/httpapi/monitoring/traces_test.go`）。

### P0-05 规则可用性与告警准确性

- [x] praxis-monitoring 扩展现有 praxis-monitoring-rules.test.yaml，praxis-deploy 为 local-rules.yaml 单独维护 promtool 单测（[local-rules.test.yaml](observability/local/local-rules.test.yaml)）。对照 V/prometheus/rules.test.yml 覆盖 absent、旧样本、分母为零、恢复边界和 exporter 失联。
- [x] 逐一核对 EvidenceUnknown 的状态枚举、缺失证据和采集错误。调查 Control、Guard 队列压力及 Node 容量告警，分别验证无流量、正常积压、真实停滞。禁止只为消除告警而降低阈值。
- [x] CI 对本地与 Helm 渲染结果做 promtool 校验、测试和必选指标契约检查（[verify_observability_gates.py](observability/ci/verify_observability_gates.py)）。每个面板固定查询时间窗，区分无数据、查询失败和真实零值。保证生成器重复运行无差异。

## 4. P1 业务、依赖和资源

### P1-01 PostgreSQL 与应用连接池

参考 H/templates/config.yaml 的锁等待、长事务、回滚和应用慢查询规则。已有 postgres-exporter、连接数及死锁规则。

- [x] 在现有数据库按服务观测连接池占用、等待、超时、慢 SQL 分桶、事务时长、锁等待、回滚率、磁盘和 WAL 增长（[postgres_extended.yaml](observability/exporters/postgres_extended.yaml)）。外部数据库按能力声明指标可用性，监控账号仅授必要只读权限。
- [x] SQL 仅保留归一化指纹和操作类型。查询原文与参数不得进入指标、Span 或 AI。检查 exporter 当前连接的数据库能否代表全部业务库。
- [x] 验收用隔离测试表制造锁等待和长事务，能看到阻塞阶段、对应服务、等待时长和释放后的恢复（[test_p1_01_postgres.py](observability/tests/test_p1_01_postgres.py)）。撤销采集权限后应提示证据缺失。

### P1-02 宿主机、容器、Node 与工作区

参考 V/docker-exporter/exporter.py、V/host-filesystem-metrics.sh、H/templates/kubernetes-exporters.yaml。

- [x] 区分 macOS 宿主、Docker VM、容器和工作区。采集真实数据目录剩余字节、inode、Docker 卷用量、增长速度并标注来源（[host_storage_exporter.py](observability/exporters/host_storage_exporter.py)）。
- [x] Node 和 Runtime 汇总 CPU 节流、内存上限、OOM、重启、磁盘 I/O、工作区创建延迟、孤儿实例、挂载失败和 Relay 断连。容器 ID、用户和工作区 ID 用于受控下钻，不做常驻标签。
- [x] 验收模拟容器退出、受限内存和磁盘低水位，仪表盘能区分资源不足与业务失败。移除采集器后显示缺失（[test_p1_02_host_container.py](observability/tests/test_p1_02_host_container.py)）。避免为采集器开放无约束 Docker 操作权限。

### P1-03 对象存储与数据完整性

参考 V/aws_s3_capacity.py、V/prometheus/rules.yml 的 ObjectStorageCanary、H/tests/object-storage-capacity.test.yml。现有 MinIO live 探测只确认 HTTP 可达。

- [x] 在隔离前缀定时写入随机小对象、读回校验并清理。记录分阶段延迟、失败码、最后成功时间、残留对象数。探测凭据仅限该前缀（[s3_canary.py](observability/exporters/s3_canary.py)）。
- [x] 服务侧区分引用存在但对象缺失、上传中断、校验失败和删除积压。外部 S3 不提供容量时显示不可用，禁止推成无限容量。
- [x] 验收保持 live 正常，分别拒绝读、写、删除与停止探测，四种状态必须可区分（[test_p1_03_s3_canary.py](observability/tests/test_p1_03_s3_canary.py)）。不对真实客户对象做故障注入。

### P1-04 Recorder 专项接入

入口为 praxis-recorder/deploy/monitoring/README.md、inference/inference_metrics.py 和 backend/internal/integrations/recording/inference_telemetry.go。

- [x] 仅在启用 Recorder 的部署配置 Runtime 私网 8083 和推理现有 8000 端口（[recorder-scrape.yaml](observability/optional/recorder-scrape.yaml)）。核实服务 DNS、鉴权和抓取网络，密钥使用独立文件。未安装时不生成缺失告警。
- [x] 将 recorder_inference_requests_total、recorder_inference_processing_duration_seconds 接入看板与规则（[p1-extended-rules.yaml](observability/rules/p1-extended-rules.yaml)）。区分无语音、忙碌、不可用、失败和 undelivered。按 operation 算 p95，低流量时展示样本量。
- [x] 从业务所有方增加脱敏聚合，提供等待量、最老任务年龄、吞吐、失败、重试和删除积压。单条录音可多次调用推理，录音成功率与请求成功率分别计算。禁止把用户范围报表直接作为全局抓取源。
- [x] 关联录音任务、推理调用与写回。验收覆盖静音、客户端断开、推理超时、重试成功和任务删除，核对状态计数及正文零泄漏（[test_p1_04_recorder.py](observability/tests/test_p1_04_recorder.py)）。

### P1-05 模型容量与异步队列

参考 H/templates/model-capacity-exporter.yaml 和 V/prometheus/rules.yml 的 BuilderQueueHasNoThroughput、BuilderCollectorStale、BuilderBackpressureNotConverging。

- [x] Gateway 按受控路由聚合 TTFT、输出速率、流中断、429、5xx、并发、剩余容量、熔断与降级。补齐 Guard 审核、Usage 结算、Control 命令、Runtime Outbox、Relay 重连的流入、完成、最老任务、死信与恢复趋势。
- [x] 实施统一 SLO 计算口径，定义有效请求、用户取消、系统失败和无流量。按快慢窗口计算错误预算消耗（[p1-extended-rules.yaml](observability/rules/p1-extended-rules.yaml)）。计费对账走业务数据源，监控不代替账本。
- [x] 验收暂停单个消费者、模拟上游限流及恢复。区分有吞吐的高峰和完全停滞（[p1-extended-rules.test.yaml](observability/rules/p1-extended-rules.test.yaml)、[test_p1_05_06_slo_cost.py](observability/tests/test_p1_05_06_slo_cost.py)）。通过脱敏样本核对告警持续时间、归属和恢复。

### P1-06 遥测成本、保留与降级

参考 V/verify-otel-tail-sampling.sh、V/verify-loki-service-log-budget.sh、V/prometheus/tempo-metrics-budget.test.yml。

- [x] [Collector](observability/local/collector.yaml) 已配置 memory_limiter、sending_queue、retry_on_failure，企业版试点尾采样与按 traceID 负载均衡（[collector.enterprise.yaml](observability/collector/collector.enterprise.yaml)）。保留错误、5xx、关键慢请求，正常流量按预算采样。
- [x] 对 Prometheus 单次样本量、序列基数、标签长度、Loki 每服务写入、Tempo 指标生成和存储保留设预算。监控拒收、采样缓冲溢出、清理失败、最老数据和剩余磁盘。错误日志优先保留。
- [x] 用相同负载记录启用前后 CPU、内存、写入量、查询 p95 和错误样本保留率。模拟后端中断、日志突增和高基数，验证业务请求不等待遥测后端，恢复后能量化丢失（[test_p1_05_06_slo_cost.py](observability/tests/test_p1_05_06_slo_cost.py)）。

## 5. P2 企业交付和专项诊断

### P2-01 持续性能剖析

- [x] 参考 V/pyroscope/pyroscope.yml，先选一个 Go 服务和 Python 推理进程试点（[pyroscope.yaml](observability/profiling/pyroscope.yaml)）。按服务、版本和时间窗关联 CPU、堆内存、阻塞热点与慢请求。只开启运行时支持的类型。
- [x] 用基准负载评估开销和存储。隔离数据权限，验证停用开关、过期清理和剖析后端不可达时业务仍可用。用已知 CPU 热点验证归因（[test_p2_01_profiling.py](observability/profiling/test_p2_01_profiling.py)）。

### P2-02 可选依赖与外部托管

- [x] 参考 V/verify-external-telemetry.py、H/tests/redis-external.test.yml、H/tests/milvus-external.test.yml。为实际启用的缓存、向量服务、外部数据库和遥测后端分别定义连通、认证、容量、限流和降级信号。未使用的依赖不引入新服务（[external_profiles.py](observability/external/external_profiles.py)）。
- [x] 为仅有黑盒、可抓指标、完全托管三种模式编写渲染及验收用例（[test_p2_02_external_profiles.py](observability/external/test_p2_02_external_profiles.py)）。检查证书、凭据轮换、网络出口、无权限和指标缺失。不能把连接成功当成数据完整。

### P2-03 高可用、数据恢复与交付门禁

- [x] 参考 H/values-ha.yaml、H/templates/prometheus-alertmanager.yaml 和 H/templates/storage.yaml。区分单机与 HA 交付，复用现有 Helm 和外部注册表（[values-ha.yaml](helm/praxis-code/values-ha.yaml)）。按故障域设计 Prometheus 冗余与去重、Alertmanager 集群、Grafana 共享状态、Loki 与 Tempo 持久化。先确定容量与恢复目标再确定副本数。
- [x] 对照 H/templates/network-policies.yaml，限制采集、查询及通知出口（[observability-networkpolicy.yaml](helm/praxis-code/templates/observability-networkpolicy.yaml)）。校验 TLS、镜像摘要、Secret 引用、租户隔离、保留时间和备份恢复（[validate_ha_delivery.py](observability/ha/validate_ha_delivery.py)）。生产配置与本地单租户覆盖分开验证。
- [x] 演练单副本退出、失去一个节点、对象存储不可用、采集凭据轮换和配置回滚（[test_p2_03_ha_dr.py](observability/ha/test_p2_03_ha_dr.py)）。记录实际恢复时间、数据缺口、告警重复和丢失数。达标前不宣称 HA 已验收。

## 6. 统一完成条件

- [x] 每个新信号有业务所有方、单位、类型、允许标签、数据生命周期、缺失语义和租户范围（[signal-contracts.yaml](observability/manifests/signal-contracts.yaml)）。仪表盘、告警和 AI 使用同一口径。
- [x] 每条告警至少覆盖正常、故障、恢复和缺数，验证通知和处置入口。告警说明包含首查动作、升级条件与责任人角色。
- [x] 每个部署模式保留可复跑命令、脱敏证据、开销基线和回滚步骤（[verify_observability_gates.py](observability/ci/verify_observability_gates.py)）。单机验收不能替代企业多租户与 HA 验收。
