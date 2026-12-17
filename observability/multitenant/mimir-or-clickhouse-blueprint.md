# Praxis Kubernetes 多租户可观测性选型与容量蓝图（2,000 ~ 5,000 租户）

本文档用于指导 Praxis 部署在 Kubernetes 上、承载数千租户时的可观测性存储选型、隔离策略与容量规划，避免单机模式直接放大引发的基数爆炸与数据库瓶颈。

## 1. 架构分工原则

| 信号类型 | 平台级（SRE / 运维） | 租户级（数千租户隔离） | 禁止事项 |
|---|---|---|---|
| **指标（Metrics）** | Prometheus HA（2 副本）+ Mimir / VictoriaMetrics Cluster | 低频聚合指标走 Mimir（`X-Scope-OrgID`）；用量/计费/报表走 PostgreSQL 分区表或 ClickHouse | 严禁把 `tenant_id` 打在高频业务 Histogram/Counter 上导致千万级序列 OOM |
| **日志（Logs）** | Loki Simple Scalable / Microservices（`auth_enabled: true`）或 ClickHouse | 通过 `X-Scope-OrgID: <tenant_id>` 物理隔离，stream label 仅保留 `{service, env, level}` | 严禁把 `tenant_id`、`trace_id`、`request_id`、`user_id` 作为 Loki 索引标签 |
| **追踪（Traces）** | Tempo Microservices（`multitenancy_enabled: true`）+ OTel Collector 尾采样 | `praxis-monitoring` 后端校验会话后注入 `X-Scope-OrgID` 查询 Tempo/Loki | 严禁全量保留 200 OK 正常 Trace；严禁把单租户 Grafana Viewer 暴露给租户 |
| **监控告警与自监控** | Alertmanager 3 节点集群 + 独立 Namespace `praxis-observability-watchdog` + 集群外 Dead-Man's-Switch | 告警查询与静默按租户授权隔离；基础设施告警只发 `platform-oncall` | 严禁 Watchdog 与 Prometheus 共节点或仅依赖集群内告警通道 |
| **关系型状态库** | 业务库、监控状态库、Grafana 状态库**物理拆库** + PgBouncer（Transaction Pooling） | 审计、告警历史、用量流水按天/月分区（或下沉 ClickHouse） | 严禁数千租户共享单 PG 实例无连接池直连，严禁靠静态 JSON 文件维护数千租户配置 |

## 2. 选型对比：Loki vs ClickHouse（日志）

- **2,000 租户以内、以按 `trace_id`/时间窗排查为主**：推荐 **Loki 原生多租户 + S3 + TSDB v13**（配置见 [loki-multitenant.yaml](loki-multitenant.yaml)），运维简单、与 Grafana/Tempo 天然联动。
- **3,000 ~ 5,000+ 租户、且需要高频全文检索 / 租户级审计聚合分析**：推荐 **ClickHouse（按 `(tenant_id, toDate(timestamp), service)` 排序键 + TTL 30d + S3 冷热分层）**，压缩比可达 8x~12x，跨小时聚合查询比 Loki 快 1~2 个数量级。

## 3. 容量基线估算（按 3,000 活跃租户示例）

假设平均每租户每秒产生 2 条结构化日志（~0.8 KB/条）、1 次链路请求（~4 KB 原始 Span）：

- **日志写入**：`3,000 × 2 × 0.8 KB ≈ 4.8 MB/s`（约 `415 GB/天` 原始日志，压缩后约 `50 ~ 80 GB/天`，30 天 S3 存储约 `1.5 ~ 2.4 TB`）。
  - Loki 建议：Write 3 副本（4C/8G）、Read 3 副本（4C/8G）、Backend 3 副本（2C/4G）；每租户限流 `ingestion_rate_mb: 4`、`max_streams_per_user: 500`。
- **追踪写入（经 OTel Collector 尾采样后）**：错误/5xx/慢请求 100% 保留 + 正常请求 5% 采样 -> 有效留存约 8%~10%，约 `1.2 MB/s`（约 `100 GB/天` 原始，14 天 S3 存储约 `300 ~ 500 GB`）。
  - OTel Collector 网关层（按 `traceID` 负载均衡）3 副本 + 尾采样层 4 副本（4C/8G，`memory_limiter: 6Gi`）。
- **指标存储（Mimir / VictoriaMetrics）**：平台级指标控制在 `50 万 ~ 150 万` 活跃时间序列以内（绝不按租户展开高基数路由桶），2 副本采集 + S3 对象存储长期保留。
- **Watchdog 资源开销**：独立 Namespace 2 副本，每副本 `50m CPU / 64Mi RAM`，配合集群外 Dead-Man's-Switch（每分钟 1 次心跳），开销可忽略不计。
