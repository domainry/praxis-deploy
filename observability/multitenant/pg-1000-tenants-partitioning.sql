-- Praxis 1,000-Tenant PostgreSQL Partitioning & Tenant-Prefixed Indexing DDL
-- Apply to the dedicated ledgerAudit database (isolated from core identity/control DB).

-- 1. High-write LLM Usage Ledger partitioned monthly by created_at
CREATE TABLE IF NOT EXISTS llm_usage_ledger (
    id              BIGSERIAL,
    tenant_id       TEXT NOT NULL,
    request_id      TEXT NOT NULL,
    route_key       TEXT NOT NULL,
    prompt_tokens   BIGINT NOT NULL DEFAULT 0,
    output_tokens   BIGINT NOT NULL DEFAULT 0,
    status_code     INT NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (tenant_id, created_at, id)
) PARTITION BY RANGE (created_at);

CREATE INDEX IF NOT EXISTS idx_llm_usage_ledger_tenant_time
    ON llm_usage_ledger (tenant_id, created_at DESC);

CREATE TABLE IF NOT EXISTS llm_usage_ledger_2026_12
    PARTITION OF llm_usage_ledger
    FOR VALUES FROM ('2026-12-01 00:00:00+00') TO ('2027-01-01 00:00:00+00');

-- 2. Guard Evaluation Audit Events partitioned monthly
CREATE TABLE IF NOT EXISTS guard_audit_events (
    id              BIGSERIAL,
    tenant_id       TEXT NOT NULL,
    decision        TEXT NOT NULL,
    policy_id       TEXT NOT NULL,
    request_id      TEXT NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (tenant_id, created_at, id)
) PARTITION BY RANGE (created_at);

CREATE INDEX IF NOT EXISTS idx_guard_audit_events_tenant_time
    ON guard_audit_events (tenant_id, created_at DESC);

CREATE TABLE IF NOT EXISTS guard_audit_events_2026_12
    PARTITION OF guard_audit_events
    FOR VALUES FROM ('2026-12-01 00:00:00+00') TO ('2027-01-01 00:00:00+00');

-- 3. Control Command Audit partitioned monthly
CREATE TABLE IF NOT EXISTS control_command_audit (
    id              BIGSERIAL,
    tenant_id       TEXT NOT NULL,
    command_id      TEXT NOT NULL,
    workspace_id    TEXT NOT NULL,
    status          TEXT NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (tenant_id, created_at, id)
) PARTITION BY RANGE (created_at);

CREATE INDEX IF NOT EXISTS idx_control_command_audit_tenant_time
    ON control_command_audit (tenant_id, created_at DESC);

CREATE TABLE IF NOT EXISTS control_command_audit_2026_12
    PARTITION OF control_command_audit
    FOR VALUES FROM ('2026-12-01 00:00:00+00') TO ('2027-01-01 00:00:00+00');

-- 4. Reference pattern for contention-free node capacity reservation (row-level lock):
-- SELECT node_id, available_cpu, available_mem_mb, available_disk_gb
-- FROM control_node_capacity
-- WHERE pool_id = $1 AND available_cpu >= $2 AND available_mem_mb >= $3
-- ORDER BY available_mem_mb DESC
-- FOR UPDATE SKIP LOCKED
-- LIMIT 1;
