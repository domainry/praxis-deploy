#!/usr/bin/env python3
"""Generate verdent-private-grade Praxis Enterprise Grafana dashboards backed by live Prometheus/Tempo/Loki metrics."""
import json
import os

OUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dashboards")
os.makedirs(OUT_DIR, exist_ok=True)

PROM = {"type": "prometheus", "uid": "praxis_prometheus"}
LOKI = {"type": "loki", "uid": "praxis_loki"}
TEMPO = {"type": "tempo", "uid": "praxis_tempo"}

DASH_LINKS = [
    {
        "asDropdown": True,
        "icon": "external link",
        "includeVars": False,
        "keepTime": True,
        "tags": ["praxis"],
        "targetBlank": False,
        "title": "Praxis Enterprise 监控面板导航 (01–09)",
        "type": "dashboards",
    }
]

STATUS_MAPPINGS = [
    {
        "type": "value",
        "options": {
            "0": {"text": "健康", "color": "green", "index": 0},
            "1": {"text": "降级", "color": "orange", "index": 1},
            "2": {"text": "不可用", "color": "red", "index": 2},
            "3": {"text": "未知", "color": "purple", "index": 3},
        },
    }
]

UP_MAPPINGS = [
    {
        "type": "value",
        "options": {
            "0": {"text": "异常 / 离线", "color": "red", "index": 0},
            "1": {"text": "正常 / 在线", "color": "green", "index": 1},
        },
    }
]

CIRCUIT_MAPPINGS = [
    {
        "type": "value",
        "options": {
            "0": {"text": "正常闭合 (Closed)", "color": "green", "index": 0},
            "1": {"text": "部分摘除 (Degraded)", "color": "orange", "index": 1},
            "2": {"text": "全部熔断 (Open)", "color": "red", "index": 2},
        },
    }
]


def t_prom(expr, legend="", ref="A", instant=False, fmt="time_series"):
    t = {"refId": ref, "expr": expr, "legendFormat": legend, "datasource": PROM}
    if instant:
        t["instant"] = True
        t["format"] = fmt
    return t


def t_loki(expr, ref="A"):
    return {"refId": ref, "expr": expr, "datasource": LOKI}


def t_tempo(query, limit=25, ref="A"):
    return {"refId": ref, "queryType": "traceql", "query": query, "limit": limit, "tableType": "traces", "datasource": TEMPO}


def thresholds(steps):
    return {"mode": "absolute", "steps": [{"color": c, "value": v} for v, c in steps]}


def row(pid, title, y):
    return {
        "id": pid,
        "title": title,
        "type": "row",
        "collapsed": False,
        "gridPos": {"x": 0, "y": y, "w": 24, "h": 1},
        "panels": [],
    }


def stat_panel(pid, title, x, y, w, h, targets, unit="short", th=None, mappings=None, color_mode="background", decimals=None):
    defaults = {"unit": unit, "thresholds": th or thresholds([(None, "green")])}
    if mappings:
        defaults["mappings"] = mappings
    if decimals is not None:
        defaults["decimals"] = decimals
    return {
        "id": pid,
        "title": title,
        "type": "stat",
        "datasource": PROM,
        "gridPos": {"x": x, "y": y, "w": w, "h": h},
        "targets": targets,
        "fieldConfig": {"defaults": defaults, "overrides": []},
        "options": {
            "colorMode": color_mode,
            "graphMode": "area",
            "justifyMode": "auto",
            "orientation": "auto",
            "reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False},
            "textMode": "auto",
        },
    }


def ts_panel(pid, title, x, y, w, h, targets, unit="short", th=None, mappings=None, fill=12, stack="none", min_val=None, max_val=None):
    defaults = {
        "unit": unit,
        "custom": {
            "drawStyle": "line",
            "lineInterpolation": "smooth",
            "lineWidth": 2,
            "fillOpacity": fill,
            "gradientMode": "opacity",
            "showPoints": "never",
            "spanNulls": True,
            "stacking": {"mode": stack, "group": "A"},
        },
    }
    if th:
        defaults["thresholds"] = th
    if mappings:
        defaults["mappings"] = mappings
    if min_val is not None:
        defaults["min"] = min_val
    if max_val is not None:
        defaults["max"] = max_val
    return {
        "id": pid,
        "title": title,
        "type": "timeseries",
        "datasource": PROM,
        "gridPos": {"x": x, "y": y, "w": w, "h": h},
        "targets": targets,
        "fieldConfig": {"defaults": defaults, "overrides": []},
        "options": {
            "legend": {"displayMode": "table", "placement": "bottom", "showLegend": True, "calcs": ["lastNotNull", "max", "mean"]},
            "tooltip": {"mode": "multi", "sort": "desc"},
        },
    }


def bargauge_panel(pid, title, x, y, w, h, targets, unit="percentunit", th=None, max_val=1):
    defaults = {
        "unit": unit,
        "min": 0,
        "thresholds": th or thresholds([(None, "green"), (0.7, "orange"), (0.85, "red")]),
    }
    if max_val is not None:
        defaults["max"] = max_val
    return {
        "id": pid,
        "title": title,
        "type": "bargauge",
        "datasource": PROM,
        "gridPos": {"x": x, "y": y, "w": w, "h": h},
        "targets": targets,
        "fieldConfig": {"defaults": defaults, "overrides": []},
        "options": {
            "displayMode": "gradient",
            "orientation": "horizontal",
            "reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False},
            "showUnfilled": True,
        },
    }


def table_panel(pid, title, x, y, w, h, targets, ds=PROM, unit=None, mappings=None):
    defaults = {}
    if unit:
        defaults["unit"] = unit
    if mappings:
        defaults["mappings"] = mappings
    return {
        "id": pid,
        "title": title,
        "type": "table",
        "datasource": ds,
        "gridPos": {"x": x, "y": y, "w": w, "h": h},
        "targets": targets,
        "fieldConfig": {"defaults": defaults, "overrides": []},
        "options": {"showHeader": True, "cellHeight": "sm", "footer": {"show": False}},
    }


def logs_panel(pid, title, x, y, w, h, expr):
    return {
        "id": pid,
        "title": title,
        "type": "logs",
        "datasource": LOKI,
        "gridPos": {"x": x, "y": y, "w": w, "h": h},
        "targets": [t_loki(expr)],
        "options": {
            "showTime": True,
            "showLabels": True,
            "wrapLogMessage": True,
            "enableLogDetails": True,
            "dedupStrategy": "none",
            "sortOrder": "Descending",
        },
    }


def make_dash(uid, title, tags, panels, templating=None):
    return {
        "uid": uid,
        "title": title,
        "tags": tags,
        "timezone": "browser",
        "schemaVersion": 39,
        "version": 2,
        "refresh": "30s",
        "time": {"from": "now-1h", "to": "now"},
        "links": DASH_LINKS,
        "templating": {"list": templating or []},
        "panels": panels,
    }


def query_var(name, label, query, include_all=True):
    return {
        "name": name,
        "label": label,
        "type": "query",
        "datasource": PROM,
        "definition": query,
        "query": {"query": query, "refId": "StandardVariableQuery"},
        "refresh": 2,
        "includeAll": include_all,
        "multi": True,
        "allValue": ".*",
        "current": {"selected": True, "text": ["All"], "value": ["$__all"]},
    }


# ---------------------------------------------------------------------------
# 01 · 运维总览 (18 panels)
# ---------------------------------------------------------------------------
d01 = make_dash(
    "praxis-enterprise-overview",
    "01 · Praxis Enterprise 运维总览",
    ["praxis", "overview"],
    [
        row(100, "一、全局健康与告警总览", 0),
        stat_panel(1, "采集目标在线 (UP)", 0, 1, 3, 4, [t_prom("sum(up)", "UP")], th=thresholds([(None, "red"), (25, "orange"), (29, "green")])),
        stat_panel(2, "黑盒拨测通过率", 3, 1, 3, 4, [t_prom('avg(probe_success{job="blackbox-http"})', "Blackbox")], unit="percentunit", th=thresholds([(None, "red"), (0.9, "orange"), (1, "green")])),
        stat_panel(3, "PostgreSQL 连接压力", 6, 1, 3, 4, [t_prom("sum(pg_stat_database_numbackends) / clamp_min(max(pg_settings_max_connections), 1)", "PG Conn")], unit="percentunit", th=thresholds([(None, "green"), (0.6, "orange"), (0.8, "red")])),
        stat_panel(4, "可见文件系统最低可用比例", 9, 1, 3, 4, [t_prom('min(node_filesystem_avail_bytes{job="node-exporter",fstype!~"tmpfs|ramfs|overlay|squashfs"} / clamp_min(node_filesystem_size_bytes{job="node-exporter",fstype!~"tmpfs|ramfs|overlay|squashfs"}, 1))', "Disk Free")], unit="percentunit", th=thresholds([(None, "red"), (0.15, "orange"), (0.3, "green")])),
        stat_panel(5, "严重告警 (Critical)", 12, 1, 3, 4, [t_prom('count(ALERTS{alertstate="firing",severity="critical"}) or vector(0)', "Critical")], th=thresholds([(None, "green"), (1, "red")])),
        stat_panel(6, "警告告警 (Warning)", 15, 1, 3, 4, [t_prom('count(ALERTS{alertstate="firing",severity="warning"}) or vector(0)', "Warning")], th=thresholds([(None, "green"), (1, "orange")])),
        stat_panel(17, "观测管线健康率", 18, 1, 3, 4, [t_prom("avg(praxis:monitoring:pipeline_component_up)", "Pipeline")], unit="percentunit", th=thresholds([(None, "red"), (0.8, "orange"), (1, "green")])),
        stat_panel(18, "LLM 熔断器状态", 21, 1, 3, 4, [t_prom('0 * max(domainry_owner_dependency_state{owner="llm_gateway",key="provider_circuit",state="available"}) or 1 * max(domainry_owner_dependency_state{owner="llm_gateway",key="provider_circuit",state="degraded"}) or 2 * max(domainry_owner_dependency_state{owner="llm_gateway",key="provider_circuit",state="unavailable"})', "Circuit")], mappings=CIRCUIT_MAPPINGS, th=thresholds([(None, "green"), (1, "orange"), (2, "red")])),

        row(101, "二、各模块实时健康状态与活跃告警", 5),
        ts_panel(7, "各业务模块健康状态趋势 (0=健康 1=降级 2=不可用 3=未知)", 0, 6, 12, 8, [t_prom("domainry_owner_status", "{{owner}}")], mappings=STATUS_MAPPINGS, th=thresholds([(None, "green"), (1, "orange"), (2, "red"), (3, "purple")]), min_val=0, max_val=3),
        table_panel(8, "当前触发中的活跃告警清单 (Alertmanager / Prometheus)", 12, 6, 12, 8, [t_prom('ALERTS{alertstate="firing"}', "", instant=True, fmt="table")]),

        row(102, "三、核心业务 SLO 与请求事件量", 14),
        ts_panel(9, "核心服务 SLO 成功率趋势", 0, 15, 12, 8, [t_prom('{__name__=~"praxis:.*:slo_success_ratio"}', "{{__name__}}")], unit="percentunit", min_val=0, max_val=1, th=thresholds([(None, "red"), (0.95, "orange"), (0.99, "green")])),
        ts_panel(10, "各服务 SLO 总请求 / 事件量 (5m 窗口)", 12, 15, 12, 8, [t_prom('{__name__=~"praxis:.*:slo_total"}', "{{__name__}}")], unit="short"),
        ts_panel(11, "SLO 失败事件数 (Bad Events)", 0, 23, 12, 7, [t_prom("domainry_owner_slo_bad > 0", "{{owner}} / {{key}}")], unit="short", th=thresholds([(None, "green"), (1, "red")])),
        ts_panel(12, "模块指标采集错误 (Collection Errors)", 12, 23, 12, 7, [t_prom("domainry_owner_collection_error", "{{owner}}")], unit="short", th=thresholds([(None, "green"), (1, "red")])),

        row(103, "四、关键队列堆积与资源容量水位", 30),
        ts_panel(13, "关键业务队列深度", 0, 31, 12, 8, [t_prom("domainry_owner_queue_depth", "{{owner}} / {{key}}")], unit="short"),
        ts_panel(14, "队列最老消息积压时长 (秒)", 12, 31, 12, 8, [t_prom("domainry_owner_queue_oldest_age_seconds", "{{owner}} / {{key}}")], unit="s"),
        bargauge_panel(15, "资源容量利用率 Top 水位", 0, 39, 12, 7, [t_prom("domainry_owner_capacity_utilization_ratio", "{{owner}} / {{key}}")]),
        ts_panel(16, "全平台进程内存占用 Top 10 (RSS)", 12, 39, 12, 7, [t_prom("topk(10, process_resident_memory_bytes)", "{{job}}")], unit="bytes"),
    ],
)

# ---------------------------------------------------------------------------
# 02 · 核心业务服务与身份权限 (16 panels)
# ---------------------------------------------------------------------------
d02 = make_dash(
    "praxis-enterprise-services",
    "02 · 核心业务服务、身份权限与插件",
    ["praxis", "services", "identity", "plugins"],
    [
        row(200, "一、服务健康与插件状态 KPI", 0),
        stat_panel(1, "Identity 状态", 0, 1, 4, 4, [t_prom("praxis:identity:owner_status")], mappings=STATUS_MAPPINGS, th=thresholds([(None, "green"), (1, "orange"), (2, "red")])),
        stat_panel(2, "Console 状态", 4, 1, 4, 4, [t_prom("praxis:console:owner_status")], mappings=STATUS_MAPPINGS, th=thresholds([(None, "green"), (1, "orange"), (2, "red")])),
        stat_panel(3, "Secret 状态", 8, 1, 4, 4, [t_prom('domainry_owner_status{owner="secret"}')], mappings=STATUS_MAPPINGS, th=thresholds([(None, "green"), (1, "orange"), (2, "red")])),
        stat_panel(4, "Usage 状态", 12, 1, 4, 4, [t_prom('domainry_owner_status{owner="usage"}')], mappings=STATUS_MAPPINGS, th=thresholds([(None, "green"), (1, "orange"), (2, "red")])),
        stat_panel(5, "Plugins 在线状态", 16, 1, 4, 4, [t_prom("praxis_plugins_up")], mappings=UP_MAPPINGS, th=thresholds([(None, "red"), (1, "green")])),
        stat_panel(6, "Plugins 数据库可用", 20, 1, 4, 4, [t_prom("praxis_plugins_database_up")], mappings=UP_MAPPINGS, th=thresholds([(None, "red"), (1, "green")])),

        row(201, "二、依赖项可用率、错误率与延迟", 5),
        table_panel(7, "所有模块依赖项实时状态表", 0, 6, 12, 8, [t_prom('domainry_owner_dependency_state{owner=~"$owner"} == 1', "", instant=True, fmt="table")]),
        ts_panel(8, "依赖项错误率趋势", 12, 6, 12, 8, [t_prom('domainry_owner_dependency_error_ratio{owner=~"$owner"}', "{{owner}} / {{key}}")], unit="percentunit", min_val=0, max_val=1),
        ts_panel(9, "依赖项调用延迟 (秒)", 0, 14, 12, 8, [t_prom('domainry_owner_dependency_latency_seconds{owner=~"$owner"}', "{{owner}} / {{key}}")], unit="s"),
        ts_panel(10, "核心依赖不可用计数", 12, 14, 12, 8, [t_prom('{__name__=~"praxis:.*:required_dependency_unavailable"}', "{{__name__}}")], unit="short"),

        row(202, "三、身份认证、权限引擎与插件版本治理", 22),
        ts_panel(11, "Identity 容量与安全指标 (会话 / 锁死 / 限流 / 吊销)", 0, 23, 12, 8, [t_prom('domainry_owner_capacity_current{owner="identity"}', "{{key}}")], unit="short"),
        ts_panel(12, "Identity 容量利用率", 12, 23, 12, 8, [t_prom('domainry_owner_capacity_utilization_ratio{owner="identity"}', "{{key}}")], unit="percentunit"),
        ts_panel(13, "插件中心版本状态分布 (praxis-plugins)", 0, 31, 12, 7, [t_prom("praxis_plugins_versions_total", "{{status}}")], unit="short"),
        ts_panel(14, "各模块 SLO Good vs Bad 对比", 12, 31, 12, 7, [t_prom('domainry_owner_slo_good{owner=~"$owner"}', "good {{owner}}/{{key}}", "A"), t_prom('domainry_owner_slo_bad{owner=~"$owner"}', "bad {{owner}}/{{key}}", "B")], unit="short"),
    ],
    templating=[query_var("owner", "模块 (Owner)", "label_values(domainry_owner_status, owner)")],
)

# ---------------------------------------------------------------------------
# 03 · LLM 网关、模型路由与熔断 (15 panels)
# ---------------------------------------------------------------------------
d03 = make_dash(
    "praxis-enterprise-llm-gateway",
    "03 · LLM 网关、模型路由与熔断",
    ["praxis", "llm-gateway", "circuit-breaker"],
    [
        row(300, "一、模型路由与熔断器核心 KPI", 0),
        stat_panel(1, "网关模块健康状态", 0, 1, 4, 4, [t_prom("praxis:llm_gateway:owner_status")], mappings=STATUS_MAPPINGS, th=thresholds([(None, "green"), (1, "orange"), (2, "red")])),
        stat_panel(2, "上游熔断器状态 (provider_circuit)", 4, 1, 4, 4, [t_prom('0 * max(domainry_owner_dependency_state{owner="llm_gateway",key="provider_circuit",state="available"}) or 1 * max(domainry_owner_dependency_state{owner="llm_gateway",key="provider_circuit",state="degraded"}) or 2 * max(domainry_owner_dependency_state{owner="llm_gateway",key="provider_circuit",state="unavailable"})')], mappings=CIRCUIT_MAPPINGS, th=thresholds([(None, "green"), (1, "orange"), (2, "red")])),
        stat_panel(3, "熔断摘除比例", 8, 1, 4, 4, [t_prom('domainry_owner_dependency_error_ratio{owner="llm_gateway",key="provider_circuit"}')], unit="percentunit", th=thresholds([(None, "green"), (0.01, "orange"), (0.5, "red")])),
        stat_panel(4, "模型调用 SLO 成功率", 12, 1, 4, 4, [t_prom('praxis:llm_gateway:slo_success_ratio{key="llm_gateway.model_call"} or praxis:llm_gateway:slo_success_ratio')], unit="percentunit", th=thresholds([(None, "red"), (0.95, "orange"), (0.99, "green")])),
        stat_panel(5, "Settlement Outbox 积压", 16, 1, 4, 4, [t_prom("praxis:llm_gateway:settlement_queue_depth")], th=thresholds([(None, "green"), (10, "orange"), (100, "red")])),
        stat_panel(6, "网关内存占用 (RSS)", 20, 1, 4, 4, [t_prom('process_resident_memory_bytes{job="praxis-llm-gateway"}')], unit="bytes", th=thresholds([(None, "green"), (536870912, "orange"), (1073741824, "red")])),

        row(301, "二、路由并发、限流与熔断依赖趋势", 5),
        ts_panel(7, "LLM 网关依赖状态分布 (provider / circuit / secret / usage)", 0, 6, 12, 8, [t_prom('domainry_owner_dependency_state{owner="llm_gateway"}', "{{key}} ({{state}})")]),
        ts_panel(8, "LLM 网关依赖错误率", 12, 6, 12, 8, [t_prom('domainry_owner_dependency_error_ratio{owner="llm_gateway"}', "{{key}}")], unit="percentunit", min_val=0, max_val=1),
        ts_panel(9, "路由并发与 RPM 速率当前值", 0, 14, 12, 8, [t_prom('domainry_owner_capacity_current{owner="llm_gateway"}', "{{key}} (current)", "A"), t_prom('domainry_owner_capacity_effective_limit{owner="llm_gateway"}', "{{key}} (limit)", "B")], unit="short"),
        ts_panel(10, "路由并发与速率利用率", 12, 14, 12, 8, [t_prom('domainry_owner_capacity_utilization_ratio{owner="llm_gateway"}', "{{key}}")], unit="percentunit", min_val=0, max_val=1),

        row(302, "三、用量结算队列 (Settlement Outbox) 与 SLO 明细", 22),
        ts_panel(11, "Settlement Outbox 流入 vs 完成速率", 0, 23, 12, 7, [t_prom('domainry_owner_queue_arrival_rate{owner="llm_gateway"}', "arrival/s", "A"), t_prom('domainry_owner_queue_completion_rate{owner="llm_gateway"}', "completion/s", "B")], unit="ops"),
        ts_panel(12, "Settlement Outbox 最老消息延迟与排空 ETA", 12, 23, 12, 7, [t_prom("praxis:llm_gateway:settlement_queue_oldest_age_seconds", "oldest_age_s", "A"), t_prom('domainry_owner_queue_drain_eta_seconds{owner="llm_gateway"}', "drain_eta_s", "B")], unit="s"),
        logs_panel(13, "LLM 网关实时日志流 (Loki)", 0, 30, 24, 8, '{service_name=~".*gateway.*|.*model.*"}'),
    ],
)

# ---------------------------------------------------------------------------
# 04 · 研发环境、Node 资源池与安全护栏 (15 panels)
# ---------------------------------------------------------------------------
d04 = make_dash(
    "praxis-enterprise-runtime-node",
    "04 · 研发环境、Node 资源池与安全护栏",
    ["praxis", "control", "node", "guard"],
    [
        row(400, "一、研发环境与安全护栏核心 KPI", 0),
        stat_panel(1, "Control 健康状态", 0, 1, 4, 4, [t_prom("praxis:control:owner_status")], mappings=STATUS_MAPPINGS, th=thresholds([(None, "green"), (1, "orange"), (2, "red")])),
        stat_panel(2, "Node 健康状态", 4, 1, 4, 4, [t_prom("praxis:node:owner_status")], mappings=STATUS_MAPPINGS, th=thresholds([(None, "green"), (1, "orange"), (2, "red")])),
        stat_panel(3, "Relay 健康状态", 8, 1, 4, 4, [t_prom("praxis:relay:owner_status")], mappings=STATUS_MAPPINGS, th=thresholds([(None, "green"), (1, "orange"), (2, "red")])),
        stat_panel(4, "Guard 健康状态", 12, 1, 4, 4, [t_prom("praxis:guard:owner_status")], mappings=STATUS_MAPPINGS, th=thresholds([(None, "green"), (1, "orange"), (2, "red")])),
        stat_panel(5, "Control 命令队列积压", 16, 1, 4, 4, [t_prom("max(praxis:control:command_queue_depth)")], th=thresholds([(None, "green"), (1, "orange"), (5, "red")])),
        stat_panel(6, "Guard 人工复核积压", 20, 1, 4, 4, [t_prom("max(praxis:guard:review_queue_depth)")], th=thresholds([(None, "green"), (1, "orange"), (5, "red")])),

        row(401, "二、Node 资源池容量压力与 SLO", 5),
        bargauge_panel(7, "Node / Control 容量利用率", 0, 6, 12, 8, [t_prom('domainry_owner_capacity_utilization_ratio{owner=~"node|control|runtime"}', "{{owner}} / {{key}}")]),
        ts_panel(8, "Node 容量压力趋势 & 剩余空间 (Headroom)", 12, 6, 12, 8, [t_prom("praxis:node:capacity_pressure", "pressure {{key}}", "A"), t_prom('domainry_owner_capacity_headroom{owner="node"}', "headroom {{key}}", "B")]),
        ts_panel(9, "Node / Control / Guard SLO 成功率", 0, 14, 12, 7, [t_prom("praxis:node:slo_success_ratio", "node {{key}}", "A"), t_prom("praxis:control:slo_success_ratio", "control {{key}}", "B"), t_prom("praxis:guard:slo_success_ratio", "guard {{key}}", "C")], unit="percentunit", min_val=0, max_val=1),
        ts_panel(10, "Node 容量耗尽预计时间 (ETA 秒)", 12, 14, 12, 7, [t_prom('domainry_owner_capacity_exhaustion_eta_seconds{owner=~"node|control"}', "{{owner}} / {{key}}")], unit="s"),

        row(402, "三、Control 命令队列、Relay 队列与 Guard 复核队列", 21),
        ts_panel(11, "队列堆积深度对比 (Control / Guard / Relay)", 0, 22, 12, 8, [t_prom("praxis:control:command_queue_depth", "control_cmd", "A"), t_prom("praxis:guard:review_queue_depth", "guard_review", "B"), t_prom("praxis:relay:queue_depth", "relay", "C")]),
        ts_panel(12, "最老消息积压时长 (秒)", 12, 22, 12, 8, [t_prom("praxis:control:command_queue_oldest_age_seconds", "control_oldest_s", "A"), t_prom("praxis:guard:review_queue_oldest_age_seconds", "guard_oldest_s", "B")], unit="s"),
        logs_panel(13, "Control / Guard / Node 实时错误日志 (Loki)", 0, 30, 24, 8, '{service_name=~".*control.*|.*guard.*|.*node.*"} |~ "(?i)(error|warn|fail|stalled|timeout)"'),
    ],
)

# ---------------------------------------------------------------------------
# 05 · 进程资源、Go 运行时与抓取健康 (14 panels)
# ---------------------------------------------------------------------------
d05 = make_dash(
    "praxis-enterprise-runtime-resources",
    "05 · 进程资源、Go 运行时与抓取健康",
    ["praxis", "process", "go-runtime"],
    [
        row(500, "一、全服务进程 CPU 与内存", 0),
        ts_panel(1, "各服务 CPU 使用率 (cores)", 0, 1, 12, 8, [t_prom('rate(process_cpu_seconds_total{job=~"$job"}[5m])', "{{job}}")], unit="short"),
        ts_panel(2, "各服务常驻内存 (RSS)", 12, 1, 12, 8, [t_prom('process_resident_memory_bytes{job=~"$job"}', "{{job}}")], unit="bytes"),
        bargauge_panel(3, "文件句柄使用率 (Open FDs / Max FDs)", 0, 9, 12, 7, [t_prom('process_open_fds{job=~"$job"} / process_max_fds{job=~"$job"}', "{{job}}")]),
        ts_panel(4, "网络收发吞吐 (Bytes/s)", 12, 9, 12, 7, [t_prom('rate(process_network_receive_bytes_total{job=~"$job"}[5m])', "rx {{job}}", "A"), t_prom('rate(process_network_transmit_bytes_total{job=~"$job"}[5m])', "tx {{job}}", "B")], unit="Bps"),

        row(501, "二、Go 运行时 GC 与调度性能", 16),
        ts_panel(5, "Go GC 单次暂停耗时 (Quantiles)", 0, 17, 12, 8, [t_prom('go_gc_duration_seconds{job=~"$job",quantile="0.75"}', "p75 {{job}}", "A"), t_prom('go_gc_duration_seconds{job=~"$job",quantile="1"}', "max {{job}}", "B")], unit="s"),
        ts_panel(6, "Go GC 周期触发速率 (/s)", 12, 17, 12, 8, [t_prom('rate(go_gc_cycles_total_gc_cycles_total{job=~"$job"}[5m])', "{{job}}")], unit="ops"),
        ts_panel(7, "Go GC CPU 占比 (Mark Assist / Dedicated)", 0, 25, 12, 7, [t_prom('rate(go_cpu_classes_gc_total_cpu_seconds_total{job=~"$job"}[5m])', "{{job}}")], unit="short"),
        ts_panel(8, "进程运行时间 (Uptime)", 12, 25, 12, 7, [t_prom('time() - process_start_time_seconds{job=~"$job"}', "{{job}}")], unit="s"),

        row(502, "三、Prometheus 抓取延迟与基数", 32),
        ts_panel(9, "各服务 /metrics 抓取耗时 (秒)", 0, 33, 12, 7, [t_prom('scrape_duration_seconds{job=~"$job"}', "{{job}}")], unit="s"),
        ts_panel(10, "各服务单次抓取指标样本数", 12, 33, 12, 7, [t_prom('scrape_samples_scraped{job=~"$job"}', "{{job}}")], unit="short"),
    ],
    templating=[query_var("job", "抓取任务 (Job)", "label_values(up, job)")],
)

# ---------------------------------------------------------------------------
# 06 · 监控采集管线（对标 verdent-private 09） (20 panels)
# ---------------------------------------------------------------------------
d06 = make_dash(
    "praxis-enterprise-observability-pipeline",
    "06 · 观测采集管线（Prom / OTel / Tempo / Loki / AM）",
    ["praxis", "observability", "pipeline"],
    [
        row(600, "一、观测管线 6 大组件健康状态", 0),
        stat_panel(1, "Prometheus", 0, 1, 4, 3, [t_prom('up{job="prometheus"}')], mappings=UP_MAPPINGS, th=thresholds([(None, "red"), (1, "green")])),
        stat_panel(2, "Alertmanager", 4, 1, 4, 3, [t_prom('up{job="alertmanager"}')], mappings=UP_MAPPINGS, th=thresholds([(None, "red"), (1, "green")])),
        stat_panel(3, "OTel Collector", 8, 1, 4, 3, [t_prom('up{job="otel-collector"}')], mappings=UP_MAPPINGS, th=thresholds([(None, "red"), (1, "green")])),
        stat_panel(4, "Tempo", 12, 1, 4, 3, [t_prom('up{job="tempo"}')], mappings=UP_MAPPINGS, th=thresholds([(None, "red"), (1, "green")])),
        stat_panel(5, "Loki", 16, 1, 4, 3, [t_prom('up{job="loki"}')], mappings=UP_MAPPINGS, th=thresholds([(None, "red"), (1, "green")])),
        stat_panel(6, "Grafana", 20, 1, 4, 3, [t_prom('up{job="grafana"}')], mappings=UP_MAPPINGS, th=thresholds([(None, "red"), (1, "green")])),

        row(601, "二、Prometheus 规则评估与查询引擎", 4),
        ts_panel(7, "规则评估失败与漏跑 (5m)", 0, 5, 12, 7, [t_prom("praxis:monitoring:prometheus_rule_failures_5m", "failures", "A"), t_prom("praxis:monitoring:prometheus_rule_missed_iterations_5m", "missed", "B")], unit="short", th=thresholds([(None, "green"), (1, "red")])),
        ts_panel(8, "Prometheus 查询 P95 耗时与样本读取速率", 12, 5, 12, 7, [t_prom("histogram_quantile(0.95, sum by (le) (rate(prometheus_engine_query_duration_histogram_seconds_bucket[5m])))", "query_p95_s")], unit="s"),

        row(602, "三、OTel Collector 吞吐、队列与丢弃", 12),
        ts_panel(9, "OTel Collector Exporter 队列利用率", 0, 13, 12, 7, [t_prom("otelcol_exporter_queue_size / clamp_min(otelcol_exporter_queue_capacity, 1)", "{{exporter}}")], unit="percentunit", min_val=0, max_val=1, th=thresholds([(None, "green"), (0.7, "orange"), (0.9, "red")])),
        ts_panel(10, "OTel Span 发送成功 vs 失败速率", 12, 13, 12, 7, [t_prom("sum(rate(otelcol_exporter_sent_spans_total[5m]))", "sent_spans/s", "A"), t_prom("sum(rate(otelcol_exporter_send_failed_spans_total[5m]))", "failed_spans/s", "B")], unit="ops"),
        ts_panel(11, "OTel Log 接收 vs 发送 vs 失败速率", 0, 20, 12, 7, [t_prom("sum(rate(loki_write_sent_entries_total[5m]))", "alloy_sent_entries/s", "A"), t_prom("sum(rate(loki_write_dropped_entries_total[5m]))", "alloy_write_dropped_entries/s", "B"), t_prom("sum(rate(loki_process_dropped_lines_total[5m]))", "alloy_process_dropped_lines/s", "C")], unit="ops"),
        ts_panel(12, "OTel Collector 内存 RSS 与 Heap", 12, 20, 12, 7, [t_prom("otelcol_process_memory_rss_bytes", "rss", "A"), t_prom("otelcol_process_runtime_heap_alloc_bytes", "heap_alloc", "B")], unit="bytes"),

        row(603, "四、Tempo 链路摄取与丢弃监控", 27),
        ts_panel(13, "Tempo 接收 Span 速率与字节吞吐", 0, 28, 12, 7, [t_prom("sum(rate(tempo_distributor_spans_received_total[5m]))", "spans/s", "A")], unit="ops"),
        ts_panel(14, "Tempo 丢弃 Span / 写入失败 (5m)", 12, 28, 12, 7, [t_prom("praxis:monitoring:tempo_rejected_5m", "rejected_5m", "A"), t_prom("sum(rate(tempo_discarded_spans_total[5m]))", "discarded/s", "B"), t_prom("sum(rate(tempo_distributor_ingester_append_failures_total[5m]))", "append_fail/s", "C")], unit="ops"),

        row(604, "五、Loki 日志存储与 Alertmanager 告警投递", 35),
        ts_panel(15, "Loki 缓存命中与 Compactor 清理状态", 0, 36, 12, 7, [t_prom("sum(rate(loki_cache_hits[5m]))", "cache_hits/s", "A"), t_prom("loki_boltdb_shipper_compactor_running", "compactor_running", "B")], unit="short"),
        ts_panel(16, "Alertmanager 活跃告警与接收速率", 12, 36, 12, 7, [t_prom("sum by (state) (alertmanager_alerts)", "alerts_{{state}}", "A"), t_prom("sum(rate(alertmanager_alerts_received_total[5m]))", "received/s", "B")], unit="short"),
    ],
)

# ---------------------------------------------------------------------------
# 07 · 链路追踪与慢调用治理 (8 panels)
# ---------------------------------------------------------------------------
d07 = make_dash(
    "praxis-enterprise-traces",
    "07 · 链路追踪、慢调用与关联日志",
    ["praxis", "traces", "tempo", "loki"],
    [
        row(700, "一、慢调用与异常链路治理 (>250ms / status=error)", 0),
        table_panel(1, "Top 25 慢调用链路 (TraceQL > 250ms，点击 TraceID 展开瀑布树)", 0, 1, 12, 10, [t_tempo("{ duration > 250ms }", 25)], ds=TEMPO),
        table_panel(2, "Top 25 异常报错链路 (TraceQL status=error)", 12, 1, 12, 10, [t_tempo("{ status = error }", 25)], ds=TEMPO),

        row(701, "二、全平台最近链路浏览", 11),
        table_panel(3, "所有服务最近 30 条链路 (点击 TraceID 查看调用树与服务拓扑图)", 0, 12, 24, 10, [t_tempo("{ }", 30)], ds=TEMPO),

        row(702, "三、关联错误日志流（含 TraceID 一键跳转 Tempo）", 22),
        logs_panel(4, "全平台 Warn / Error 实时日志流 (点击 Derived Field 跳转对应 Trace)", 0, 23, 24, 10, '{service_name=~".+"} |~ "(?i)(error|warn|fail|timeout|503|409|circuit|stalled)"'),
    ],
)

# ---------------------------------------------------------------------------
# 08 · PostgreSQL 数据库与 S3 对象存储 (14 panels)
# ---------------------------------------------------------------------------
d08 = make_dash(
    "praxis-enterprise-database-storage",
    "08 · PostgreSQL 数据库与 S3 对象存储",
    ["praxis", "database", "postgresql", "s3"],
    [
        row(800, "一、PostgreSQL 与 S3 对象存储核心 KPI", 0),
        stat_panel(1, "PostgreSQL 在线状态", 0, 1, 4, 4, [t_prom("pg_up")], mappings=UP_MAPPINGS, th=thresholds([(None, "red"), (1, "green")])),
        stat_panel(2, "当前活跃连接数", 4, 1, 4, 4, [t_prom("sum(pg_stat_database_numbackends)")], th=thresholds([(None, "green"), (60, "orange"), (85, "red")])),
        stat_panel(3, "连接池使用率", 8, 1, 4, 4, [t_prom("sum(pg_stat_database_numbackends) / clamp_min(max(pg_settings_max_connections), 1)")], unit="percentunit", th=thresholds([(None, "green"), (0.6, "orange"), (0.8, "red")])),
        stat_panel(4, "Buffer 缓存命中率", 12, 1, 4, 4, [t_prom("sum(pg_stat_database_blks_hit) / clamp_min(sum(pg_stat_database_blks_hit) + sum(pg_stat_database_blks_read), 1)")], unit="percentunit", th=thresholds([(None, "red"), (0.9, "orange"), (0.98, "green")])),
        stat_panel(5, "死锁计数 (5m)", 16, 1, 4, 4, [t_prom("sum(increase(pg_stat_database_deadlocks[5m])) or vector(0)")], th=thresholds([(None, "green"), (1, "red")])),
        stat_panel(6, "S3 / MinIO 健康探针", 20, 1, 4, 4, [t_prom('probe_success{job="blackbox-http",instance=~".*praxis-s3.*"}')], mappings=UP_MAPPINGS, th=thresholds([(None, "red"), (1, "green")])),

        row(801, "二、分库连接数、事务速率与缓存效率", 5),
        ts_panel(7, "各业务库活跃连接数 (numbackends)", 0, 6, 12, 8, [t_prom('pg_stat_database_numbackends{datname=~"praxis_.*|postgres"}', "{{datname}}")]),
        ts_panel(8, "事务提交 vs 回滚速率 (TPS)", 12, 6, 12, 8, [t_prom('sum by (datname) (rate(pg_stat_database_xact_commit{datname=~"praxis_.*"}[5m]))', "commit {{datname}}", "A"), t_prom('sum by (datname) (rate(pg_stat_database_xact_rollback{datname=~"praxis_.*"}[5m]))', "rollback {{datname}}", "B")], unit="ops"),
        ts_panel(9, "各业务库元组读写速率 (Rows/s)", 0, 14, 12, 8, [t_prom('sum by (datname) (rate(pg_stat_database_tup_fetched{datname=~"praxis_.*"}[5m]))', "fetched {{datname}}", "A"), t_prom('sum by (datname) (rate(pg_stat_database_tup_inserted{datname=~"praxis_.*"}[5m]) + rate(pg_stat_database_tup_updated{datname=~"praxis_.*"}[5m]))', "writes {{datname}}", "B")], unit="ops"),
        ts_panel(10, "各业务库锁数量与冲突 (pg_locks)", 12, 14, 12, 8, [t_prom('sum by (datname, mode) (pg_locks_count{datname=~"praxis_.*"})', "{{datname}} · {{mode}}")]),

        row(802, "三、S3 对象存储探针耗时与慢 DB 链路", 22),
        ts_panel(11, "S3 / MinIO 探针响应延迟 (秒)", 0, 23, 12, 7, [t_prom('probe_duration_seconds{job="blackbox-http",instance=~".*praxis-s3.*"}', "s3_probe_s")], unit="s"),
        table_panel(12, "慢数据库调用链路 (TraceQL db.system != '' && duration > 50ms)", 12, 23, 12, 7, [t_tempo('{ span.db.system != "" && duration > 50ms }', 20)], ds=TEMPO),
    ],
)

# ---------------------------------------------------------------------------
# 09 · 宿主机、黑盒拨测与接口治理 (14 panels)
# ---------------------------------------------------------------------------
d09 = make_dash(
    "praxis-enterprise-infra-blackbox",
    "09 · 宿主机资源、黑盒拨测与接口治理",
    ["praxis", "infrastructure", "blackbox", "host"],
    [
        row(900, "一、宿主机与黑盒拨测核心 KPI", 0),
        stat_panel(1, "宿主机 CPU 使用率", 0, 1, 4, 4, [t_prom('1 - avg(rate(node_cpu_seconds_total{job="node-exporter",mode="idle"}[5m]))')], unit="percentunit", th=thresholds([(None, "green"), (0.7, "orange"), (0.85, "red")])),
        stat_panel(2, "宿主机内存使用率", 4, 1, 4, 4, [t_prom('1 - node_memory_MemAvailable_bytes{job="node-exporter"} / clamp_min(node_memory_MemTotal_bytes{job="node-exporter"}, 1)')], unit="percentunit", th=thresholds([(None, "green"), (0.75, "orange"), (0.88, "red")])),
        stat_panel(3, "可见文件系统最低可用比例", 8, 1, 4, 4, [t_prom('min(node_filesystem_avail_bytes{job="node-exporter",fstype!~"tmpfs|ramfs|overlay|squashfs"} / clamp_min(node_filesystem_size_bytes{job="node-exporter",fstype!~"tmpfs|ramfs|overlay|squashfs"}, 1))')], unit="percentunit", th=thresholds([(None, "red"), (0.15, "orange"), (0.3, "green")])),
        stat_panel(4, "系统 1m Load Average", 12, 1, 4, 4, [t_prom('node_load1{job="node-exporter"}')], th=thresholds([(None, "green"), (8, "orange"), (16, "red")])),
        stat_panel(5, "黑盒拨测全部通过率 (10 端点)", 16, 1, 4, 4, [t_prom('avg(probe_success{job="blackbox-http"})')], unit="percentunit", th=thresholds([(None, "red"), (0.9, "orange"), (1, "green")])),
        stat_panel(6, "最慢端点拨测延迟", 20, 1, 4, 4, [t_prom('max(probe_duration_seconds{job="blackbox-http"})')], unit="s", th=thresholds([(None, "green"), (0.25, "orange"), (1.0, "red")])),

        row(901, "二、全平台 10 大核心端点黑盒拨测 (Blackbox HTTP)", 5),
        table_panel(7, "10 大核心服务 + S3 实时拨测状态表", 0, 6, 12, 8, [t_prom('probe_success{job="blackbox-http"}', "", instant=True, fmt="table")], mappings=UP_MAPPINGS),
        ts_panel(8, "各核心端点黑盒拨测总耗时 (秒)", 12, 6, 12, 8, [t_prom('probe_duration_seconds{job="blackbox-http"}', "{{instance}}")], unit="s", th=thresholds([(None, "green"), (0.25, "orange"), (1.0, "red")])),
        ts_panel(9, "HTTP 阶段耗时分解 (Connect / Processing / Transfer)", 0, 14, 12, 7, [t_prom('probe_http_duration_seconds{job="blackbox-http"}', "{{instance}} · {{phase}}")], unit="s"),
        ts_panel(10, "各端点返回 HTTP 状态码", 12, 14, 12, 7, [t_prom('probe_http_status_code{job="blackbox-http"}', "{{instance}}")]),

        row(902, "三、宿主机 CPU / 内存 / 磁盘 / 网络", 21),
        ts_panel(11, "宿主机 CPU 模式分解 (user / system / iowait)", 0, 22, 12, 8, [t_prom('avg by (mode) (rate(node_cpu_seconds_total{job="node-exporter",mode!="idle"}[5m]))', "{{mode}}")], unit="percentunit"),
        ts_panel(12, "宿主机内存使用明细 (Total / Available / Cached)", 12, 22, 12, 8, [t_prom('node_memory_MemTotal_bytes{job="node-exporter"}', "Total", "A"), t_prom('node_memory_MemAvailable_bytes{job="node-exporter"}', "Available", "B"), t_prom('node_memory_Cached_bytes{job="node-exporter"}', "Cached", "C")], unit="bytes"),
        ts_panel(13, "宿主机磁盘可用空间 (Bytes)", 0, 30, 12, 7, [t_prom('node_filesystem_avail_bytes{job="node-exporter",fstype!~"tmpfs|overlay|squashfs"}', "{{mountpoint}}")], unit="bytes"),
        ts_panel(14, "宿主机网络收发速率 (Bytes/s)", 12, 30, 12, 7, [t_prom('sum by (device) (rate(node_network_receive_bytes_total{job="node-exporter",device!="lo"}[5m]))', "rx {{device}}", "A"), t_prom('sum by (device) (rate(node_network_transmit_bytes_total{job="node-exporter",device!="lo"}[5m]))', "tx {{device}}", "B")], unit="Bps"),
    ],
)

all_dashboards = {
    "praxis-overview.json": d01,
    "praxis-services.json": d02,
    "praxis-llm-gateway.json": d03,
    "praxis-runtime-node.json": d04,
    "praxis-runtime-resources.json": d05,
    "praxis-observability-pipeline.json": d06,
    "praxis-traces.json": d07,
    "praxis-database-storage.json": d08,
    "praxis-infra-blackbox.json": d09,
}

total_panels = 0
for fname, dash in all_dashboards.items():
    p = os.path.join(OUT_DIR, fname)
    with open(p, "w") as f:
        json.dump(dash, f, ensure_ascii=False, indent=2)
    cnt = sum(1 for x in dash["panels"] if x.get("type") != "row")
    total_panels += cnt
    print(f"Wrote {fname:40} | {dash['title']:38} | panels={cnt}")
print(f"TOTAL: {len(all_dashboards)} dashboards, {total_panels} real panels")
