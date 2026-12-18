#!/usr/bin/env python3
"""Strict k3s Observability & Business-Path E2E Verifier (Zero Synthetic Spans).

Unlike probe-only checks, this verifier strictly checks HTTP status codes,
parses Tempo OTLP JSON (service.name + SPAN_KIND_SERVER + traceId + parentSpanId),
verifies Alloy CRI Loki ingestion (env="k3s"), checks Prometheus 180 rules and
zero LLMGateway critical alerts, and — when LOCAL_CONSOLE_PROBE_LOGIN &
LOCAL_CONSOLE_PROBE_PASSWORD are provided — executes an authenticated HTTP 200
business journey across Console, Identity, Monitoring, Control, and Guard.
"""
import base64
import http.cookiejar
import json
import os
import secrets
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request


def decode_id_hex(val: str) -> str:
    if not val:
        return ""
    if len(val) in (16, 32) and all(c in "0123456789abcdefABCDEF" for c in val):
        return val.lower()
    return base64.b64decode(val).hex()


def attr_str(attrs: dict, key: str) -> str:
    v = attrs.get(key)
    if isinstance(v, dict):
        return str(v.get("stringValue", ""))
    return ""


def verify_tempo_span(trace_id: str, expected_service: str, expected_parent_span_id: str | None = None, timeout_s: int = 12) -> bool:
    for _ in range(timeout_s):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:3200/api/traces/{trace_id}", timeout=5) as r:
                doc = json.loads(r.read())
            for batch in doc.get("batches", []):
                res_attrs = {a["key"]: a["value"] for a in batch.get("resource", {}).get("attributes", [])}
                if attr_str(res_attrs, "service.name") != expected_service:
                    continue
                for ss in batch.get("scopeSpans", []):
                    for sp in ss.get("spans", []):
                        if sp.get("kind") != "SPAN_KIND_SERVER":
                            continue
                        if decode_id_hex(sp.get("traceId", "")) != trace_id:
                            continue
                        if expected_parent_span_id and decode_id_hex(sp.get("parentSpanId", "")) != expected_parent_span_id:
                            continue
                        return True
        except Exception:
            pass
        time.sleep(1)
    return False


def verify_loki_log(service_name: str, needle: str, priority: str | None = None, timeout_s: int = 10) -> bool:
    now_ns = int(time.time() * 1e9)
    start_ns = now_ns - 300 * 10**9
    selector = f'env="k3s", service_name="{service_name}"'
    if priority:
        selector += f', priority="{priority}"'
    q = urllib.parse.urlencode({"query": f'{{{selector}}} |= "{needle}"', "start": str(start_ns), "end": str(now_ns), "limit": "5"})
    for _ in range(timeout_s):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:3100/loki/api/v1/query_range?{q}", timeout=5) as r:
                d = json.loads(r.read())
            if d.get("data", {}).get("result"):
                return True
        except Exception:
            pass
        time.sleep(1)
    return False


def check_k3s_pods():
    out = subprocess.check_output(["kubectl", "-n", "praxis", "get", "pods", "-o", "json"], text=True)
    items = json.loads(out).get("items", [])
    not_ready = []
    for p in items:
        name = p["metadata"]["name"]
        phase = p["status"].get("phase")
        owners = p["metadata"].get("ownerReferences", [])
        if phase == "Succeeded" and any(o.get("kind") == "Job" for o in owners):
            continue
        cs = p["status"].get("containerStatuses", [])
        if phase != "Running" or not cs or not all(c.get("ready") for c in cs):
            not_ready.append(f"{name}({phase})")
    assert not not_ready, f"K3s pods not Ready: {not_ready}"
    print(f"[PASS] 1. All {len(items)}/{len(items)} k3s pods in namespace 'praxis' are Running & Ready")


def check_host_endpoints():
    for name, url in [
        ("Grafana", "http://127.0.0.1:3300/api/health"),
        ("Prometheus", "http://127.0.0.1:9090/-/ready"),
        ("Loki", "http://127.0.0.1:3100/ready"),
        ("Tempo", "http://127.0.0.1:3200/ready"),
        ("Alertmanager", "http://127.0.0.1:9093/-/ready"),
    ]:
        with urllib.request.urlopen(url, timeout=5) as r:
            assert r.status == 200, f"{name} returned {r.status}"
    print("[PASS] 2. All 5 observability endpoints (Grafana/Prometheus/Loki/Tempo/Alertmanager) returned HTTP 200")


def check_prometheus_rules_and_alerts():
    with urllib.request.urlopen("http://127.0.0.1:9090/api/v1/rules", timeout=5) as r:
        rules = [rule["name"] for g in json.loads(r.read())["data"]["groups"] for rule in g["rules"]]
    assert len(rules) >= 180, f"Expected >=180 Prometheus rules, got {len(rules)}"
    for req_rule in (
        "PraxisServiceTelemetryTargetDown",
        "PraxisExpectedCoreTargetAbsent",
        "PraxisAlloyCriticalLogWriteDropped",
        "PraxisAlloyRateLimitDroppedLines",
        "PraxisServiceOTLPSpanDropped",
        "PraxisServiceOTLPExportFailed",
        "PraxisServiceOTLPMetricsAbsent",
        "PraxisMonitoringCollectorMetricsAbsent",
    ):
        assert req_rule in rules, f"Missing required alert rule: {req_rule}"

    with urllib.request.urlopen("http://127.0.0.1:9090/api/v1/targets", timeout=5) as r:
        targets = json.loads(r.read())["data"]["activeTargets"]
    down_targets = [t["labels"].get("job", "") for t in targets if t["health"] != "up"]
    assert not down_targets, f"Prometheus targets DOWN: {down_targets}"

    for metric_expr in (
        'praxis_node_otlp_spans_dropped_total',
        'praxis_node_otlp_export_failed_total',
        'praxis_llm_guard_otlp_spans_dropped_total',
        'praxis_llm_guard_otlp_export_failed_total',
        'praxis_service_otlp_spans_dropped_total{service="praxis-control"}',
        'praxis_service_otlp_export_failed_total{service="praxis-control"}',
        'praxis_service_otlp_spans_dropped_total{service="praxis-identity"}',
        'praxis_service_otlp_export_failed_total{service="praxis-identity"}',
        'praxis_service_otlp_spans_dropped_total{service="praxis-console"}',
        'praxis_service_otlp_export_failed_total{service="praxis-console"}',
        'praxis_service_otlp_spans_dropped_total{service="praxis-monitoring"}',
        'praxis_service_otlp_export_failed_total{service="praxis-monitoring"}',
        'praxis_service_otlp_spans_dropped_total{service="praxis-llm-gateway"}',
        'praxis_service_otlp_export_failed_total{service="praxis-llm-gateway"}',
        'praxis_service_otlp_spans_dropped_total{service="praxis-llm-usage"}',
        'praxis_service_otlp_export_failed_total{service="praxis-llm-usage"}',
        'praxis_service_otlp_spans_dropped_total{service="praxis-secret"}',
        'praxis_service_otlp_export_failed_total{service="praxis-secret"}',
        'praxis_service_otlp_spans_dropped_total{service="praxis-plugins"}',
        'praxis_service_otlp_export_failed_total{service="praxis-plugins"}',
        'praxis_service_otlp_spans_dropped_total{service="praxis-git-broker"}',
        'praxis_service_otlp_export_failed_total{service="praxis-git-broker"}',
        'praxis:monitoring:collector_delivery_failures_5m',
        'domainry_owner_signal_availability{owner="monitoring",key="identity",availability="available"} == 1',
    ):
        mq = urllib.parse.urlencode({"query": metric_expr})
        with urllib.request.urlopen(f"http://127.0.0.1:9090/api/v1/query?{mq}", timeout=5) as r:
            res = json.loads(r.read()).get("data", {}).get("result", [])
        assert res, f"Expected live Prometheus series for: {metric_expr}"

    with urllib.request.urlopen("http://127.0.0.1:9090/api/v1/alerts", timeout=5) as r:
        alerts = json.loads(r.read())["data"]["alerts"]
    crit_firing = [
        a["labels"].get("alertname")
        for a in alerts
        if a["state"] == "firing" and a["labels"].get("severity") == "critical"
    ]
    assert not crit_firing, f"Critical Prometheus alerts firing: {crit_firing}"
    stale_firing = [
        a["labels"].get("alertname")
        for a in alerts
        if a["state"] == "firing" and a["labels"].get("alertname") == "PraxisMonitoringTypedSnapshotStale"
    ]
    assert not stale_firing, "PraxisMonitoringTypedSnapshotStale is still firing"
    print(f"[PASS] 3. k3s Prometheus loaded {len(rules)} rules, {len(targets)}/{len(targets)} targets UP, Node/Guard OTLP + Collector + Monitoring Identity metrics live, 0 critical alerts firing")


def check_strict_3way_edge_tempo_loki():
    """Verify exact expected HTTP status + Tempo strict JSON SERVER span + Alloy CRI Loki logs."""
    cases = [
        ("praxis-console", "http://127.0.0.1:31800/api/project/status", (401,), "critical"),
        ("praxis-identity", "http://127.0.0.1:31800/api/identity-management/v1/members", (400, 401), "critical"),
        ("praxis-monitoring", "http://127.0.0.1:31800/api/monitoring-management/v1/overview", (400, 401), "critical"),
        ("praxis-control", "http://127.0.0.1:31800/api/control-management/v1/runtimes", (400, 401), "critical"),
        ("praxis-llm-gateway", "http://127.0.0.1:31800/api/model-management/v1/providers", (404,), "critical"),
        ("praxis-llm-usage", "http://127.0.0.1:31800/api/usage-management/v1/summary", (400, 404), "critical"),
        ("praxis-llm-guard", "http://127.0.0.1:31800/api/guard-management/v1/security-findings", (400, 401), "critical"),
        ("praxis-secret", "http://127.0.0.1:31800/api/secret-management/v1/secrets", (400, 404), "critical"),
        ("praxis-plugins", "http://127.0.0.1:31800/api/plugins-management/v1/plugins", (400, 404), "critical"),
        ("praxis-git-broker", "http://127.0.0.1:31800/api/git/v1/connections", (400, 401), "critical"),
    ]
    for svc, url, expected_statuses, expected_prio in cases:
        tid = secrets.token_hex(16)
        sid = secrets.token_hex(8)
        req = urllib.request.Request(
            url,
            headers={"traceparent": f"00-{tid}-{sid}-01", "X-Tenant-ID": "spoofed-tenant-probe"},
        )
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                got_status = r.status
        except urllib.error.HTTPError as e:
            got_status = e.code
        assert got_status in expected_statuses, f"{svc} expected HTTP in {expected_statuses}, got {got_status}"
        assert verify_tempo_span(tid, svc, sid), f"{svc} strict Tempo SERVER span missing for tid={tid}"
        assert verify_loki_log("praxis-edge", tid, "critical"), f"praxis-edge CRI Loki critical log missing for tid={tid}"
        assert verify_loki_log(svc, tid, expected_prio), f"{svc} CRI Loki app log missing for tid={tid} (prio={expected_prio})"
        # Anti-spoofing check: forged X-Tenant-ID must never be written to Tempo span
        with urllib.request.urlopen(f"http://127.0.0.1:3200/api/traces/{tid}", timeout=5) as r:
            tdoc = json.loads(r.read())
        for b in tdoc.get("batches", []):
            for ss in b.get("scopeSpans", []):
                for sp in ss.get("spans", []):
                    for a in sp.get("attributes", []):
                        if a.get("key") == "praxis.tenant_id":
                            assert a.get("value", {}).get("stringValue") != "spoofed-tenant-probe", f"{svc} accepted forged X-Tenant-ID!"
    assert verify_loki_log("praxis-console", "dependency_call", "standard"), "praxis-console standard priority log missing"
    print(f"[PASS] 4. All {len(cases)}/{len(cases)} services strictly correlated across Edge(critical) + Tempo JSON(anti-spoof) + Alloy CRI Loki(critical/standard)")


def check_authenticated_200_journey(strict: bool = False) -> str:
    login = os.environ.get("LOCAL_CONSOLE_PROBE_LOGIN", "").strip()
    password = os.environ.get("LOCAL_CONSOLE_PROBE_PASSWORD", "").strip()
    if not login or not password:
        if strict:
            raise AssertionError("Strict mode requires LOCAL_CONSOLE_PROBE_LOGIN and LOCAL_CONSOLE_PROBE_PASSWORD")
        print("[SKIP] 5. Authenticated HTTP 200 journey skipped (set LOCAL_CONSOLE_PROBE_LOGIN & LOCAL_CONSOLE_PROBE_PASSWORD, or pass --strict to enforce)")
        return "SKIP"

    cj = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
    login_body = json.dumps({"login": login, "password": password}).encode()
    req = urllib.request.Request(
        "http://127.0.0.1:31800/api/auth/login",
        data=login_body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with opener.open(req, timeout=10) as r:
        assert r.status == 200, f"Login failed with HTTP {r.status}"
        login_payload = json.loads(r.read() or b"{}")
    access_token = (
        login_payload.get("access_token")
        or (login_payload.get("session") or {}).get("access_token")
        or ""
    ).strip()
    assert access_token, "Login response missing access_token"
    auth_headers = {"Authorization": f"Bearer {access_token}"}

    try:
        for svc, path in [
            ("praxis-console", "/api/console/modules"),
            ("praxis-console", "/api/console/workflows"),
        ]:
            tid = secrets.token_hex(16)
            sid = secrets.token_hex(8)
            hdrs = {"traceparent": f"00-{tid}-{sid}-01", **auth_headers}
            rreq = urllib.request.Request(
                f"http://127.0.0.1:31800{path}",
                headers=hdrs,
            )
            with opener.open(rreq, timeout=10) as r:
                assert r.status == 200, f"Authenticated {path} expected HTTP 200, got {r.status}"
            assert verify_tempo_span(tid, svc, sid), f"Authenticated {path} missing Tempo span {tid}"
            assert verify_tempo_span(tid, "praxis-identity"), f"Authenticated {path} missing cross-service praxis-identity span {tid}"
            # Verify no orphan parentSpanId references exist within the multi-service trace
            with urllib.request.urlopen(f"http://127.0.0.1:3200/api/traces/{tid}", timeout=5) as tr:
                tdoc = json.loads(tr.read())
            all_spans = [
                sp
                for b in tdoc.get("batches", [])
                for ss in b.get("scopeSpans", [])
                for sp in ss.get("spans", [])
            ]
            span_ids = {decode_id_hex(sp.get("spanId", "")) for sp in all_spans}
            for sp in all_spans:
                pid = decode_id_hex(sp.get("parentSpanId", ""))
                if pid and pid != sid:
                    assert pid in span_ids, f"Orphan parentSpanId={pid} in trace {tid} (span={sp.get('name')})"
            assert verify_loki_log("praxis-edge", tid, "standard"), f"Authenticated {path} missing Edge standard log {tid}"
            assert verify_loki_log(svc, tid), f"Authenticated {path} missing {svc} app Loki log {tid}"
            assert verify_loki_log("praxis-identity", tid), f"Authenticated {path} missing praxis-identity app Loki log {tid}"
            # Verify every SERVER spanId in Console & Identity correlates directly to an app log line in Loki
            for b in tdoc.get("batches", []):
                res_attrs = {a["key"]: a["value"] for a in b.get("resource", {}).get("attributes", [])}
                b_svc = attr_str(res_attrs, "service.name")
                if b_svc not in (svc, "praxis-identity"):
                    continue
                for ss in b.get("scopeSpans", []):
                    for sp in ss.get("spans", []):
                        if sp.get("kind") != "SPAN_KIND_SERVER":
                            continue
                        sp_id = decode_id_hex(sp.get("spanId", ""))
                        if sp_id:
                            assert verify_loki_log(b_svc, sp_id), f"Authenticated {path} {b_svc} spanId={sp_id} missing in app Loki logs"
        print("[PASS] 5. Authenticated HTTP 200 business journey verified (Bearer auth + Console -> Identity cross-service Tempo spans + Edge/App SpanID Loki)")
        return "PASS"
    finally:
        csrf_token = ""
        for cookie in cj:
            if "csrf" in cookie.name.lower() and cookie.value:
                csrf_token = cookie.value
                break
        logout_headers = {
            "Content-Type": "application/json",
            "Origin": "http://127.0.0.1:31800",
            "X-Domainry-Product-Surface": "business_workspace",
            **auth_headers,
        }
        if csrf_token:
            logout_headers["X-CSRF-Token"] = csrf_token
        lreq = urllib.request.Request(
            "http://127.0.0.1:31800/api/auth/logout",
            data=b"{}",
            headers=logout_headers,
            method="POST",
        )
        with opener.open(lreq, timeout=5) as lr:
            assert lr.status in (200, 204), f"Logout returned unexpected HTTP {lr.status}"


def main():
    strict = "--strict" in sys.argv
    check_k3s_pods()
    check_host_endpoints()
    check_prometheus_rules_and_alerts()
    check_strict_3way_edge_tempo_loki()
    auth_status = check_authenticated_200_journey(strict=strict)
    if auth_status == "PASS":
        print("SUMMARY: 5 PASS, 0 SKIP, 0 FAIL — ALL K3S OBSERVABILITY E2E CHECKS PASSED")
    else:
        print("SUMMARY: 4 PASS, 1 SKIP (authenticated journey), 0 FAIL — PASS --strict WITH CREDENTIALS FOR FULL SIGN-OFF")


if __name__ == "__main__":
    main()
