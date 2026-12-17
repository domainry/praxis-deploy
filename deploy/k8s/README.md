# Praxis Kubernetes HA（1,000+ 租户）预发布与生产部署手册

## 1. 部署前准备（Prerequisites）

- Kubernetes 1.28+、Helm 3.14+、已配置默认加密 `StorageClass`
- 3 组隔离 PostgreSQL 数据库（或独立实例）：
  - `core`：`praxis-identity`、`praxis-control`、`praxis-secret`、`praxis-console`
  - `ledgerAudit`：`praxis-llm-usage`、`praxis-llm-guard`（启用月度分区）
  - `observability`：`praxis-monitoring`、`grafana`
- 3 节点 Redis Sentinel/Cluster（TLS + 密码认证），用于 LLM Gateway 多副本限流与 Control WebSocket Pub/Sub
- S3 / OSS 对象存储桶：
  - `praxis-observability-loki`（按天 `24h` 分区、默认与上限 15 天自动清理）
  - `praxis-observability-tempo`（14 天保留）
  - 业务对象桶（强制 `tenants/{tenant_id}/` 前缀边界与 `_praxis-obs-canary/` 隔离探针前缀）

## 2. 一键初始化与门禁检查

```bash
# 1) 检查并创建隔离 Namespace、校验外部 Secret、应用 PG 分区表 DDL
DRY_RUN=true bash deploy/k8s/bootstrap-k8s-prereqs.sh
# 正式执行（请先通过 ExternalSecrets/Vault 注入 Secret）：
PRAXIS_PG_LEDGER_ADMIN_DSN="postgres://..." bash deploy/k8s/bootstrap-k8s-prereqs.sh

# 2) 运行全部 HA/告警/Helm 预检门禁并安装
EXTRA_VALUES=/path/to/cluster-overrides.yaml bash deploy/k8s/install-ha.sh
```

## 3. 回滚

```bash
helm rollback praxis-ha 0 -n praxis-system
```
