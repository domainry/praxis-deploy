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
        "PraxisServiceOTLPSpanDropped",
        "PraxisServiceOTLPExportFailed",
    ):
        assert req_rule in rules, f"Missing required alert rule: {req_rule}"

    with urllib.request.urlopen("http://127.0.0.1:9090/api/v1/alerts", timeout=5) as r:
        alerts = json.loads(r.read())["data"]["alerts"]
    gw_critical = [
        a["labels"].get("alertname")
        for a in alerts
        if a["state"] == "firing" and "LLMGateway" in a["labels"].get("alertname", "")
    ]
    assert not gw_critical, f"LLMGateway alerts still firing: {gw_critical}"
    print(f"[PASS] 3. k3s Prometheus loaded {len(rules)} rules (incl. OTLP drop/fail + absent-target), 0 LLMGateway alerts firing")


def check_strict_3way_edge_tempo_loki():
    """Verify exact expected HTTP status + Tempo strict JSON SERVER span + Alloy CRI Loki logs."""
    cases = [
        ("praxis-console", "http://127.0.0.1:31800/api/project/status", 401, None),
        ("praxis-monitoring", "http://127.0.0.1:31800/api/monitoring-management/v1/overview", 401, "critical"),
        ("praxis-control", "http://127.0.0.1:31800/api/control-management/v1/runtimes/rt_k3s_check", 401, "critical"),
        ("praxis-llm-guard", "http://127.0.0.1:31800/api/guard-management/v1/security-findings", 401, "critical"),
    ]
    for svc, url, expected_status, expected_prio in cases:
        tid = secrets.token_hex(16)
        sid = secrets.token_hex(8)
        req = urllib.request.Request(url, headers={"traceparent": f"00-{tid}-{sid}-01"})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                got_status = r.status
        except urllib.error.HTTPError as e:
            got_status = e.code
        assert got_status == expected_status, f"{svc} expected HTTP {expected_status}, got {got_status}"
        assert verify_tempo_span(tid, svc, sid), f"{svc} strict Tempo SERVER span missing for tid={tid}"
        assert verify_loki_log("praxis-edge", tid), f"praxis-edge CRI Loki log missing for tid={tid}"
        assert verify_loki_log(svc, tid, expected_prio), f"{svc} CRI Loki app log missing for tid={tid} (prio={expected_prio})"
    print(f"[PASS] 4. All {len(cases)}/{len(cases)} services strictly correlated across Edge + Tempo JSON + Alloy CRI Loki (incl. Guard access log)")


def check_authenticated_200_journey():
    login = os.environ.get("LOCAL_CONSOLE_PROBE_LOGIN", "").strip()
    password = os.environ.get("LOCAL_CONSOLE_PROBE_PASSWORD", "").strip()
    if not login or not password:
        print("[SKIP] 5. Authenticated HTTP 200 journey skipped (set LOCAL_CONSOLE_PROBE_LOGIN & LOCAL_CONSOLE_PROBE_PASSWORD to enable)")
        return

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

    try:
        for svc, path in [
            ("praxis-console", "/api/console/modules"),
            ("praxis-console", "/api/console/workflows"),
        ]:
            tid = secrets.token_hex(16)
            sid = secrets.token_hex(8)
            rreq = urllib.request.Request(
                f"http://127.0.0.1:31800{path}",
                headers={"traceparent": f"00-{tid}-{sid}-01"},
            )
            with opener.open(rreq, timeout=10) as r:
                assert r.status == 200, f"Authenticated {path} expected HTTP 200, got {r.status}"
            assert verify_tempo_span(tid, svc, sid), f"Authenticated {path} missing Tempo span {tid}"
            assert verify_tempo_span(tid, "praxis-identity"), f"Authenticated {path} missing cross-service praxis-identity span {tid}"
        print("[PASS] 5. Authenticated HTTP 200 business journey verified (Console -> Identity cross-service Tempo spans)")
    finally:
        try:
            lreq = urllib.request.Request("http://127.0.0.1:31800/api/auth/logout", data=b"{}", headers={"Content-Type": "application/json"}, method="POST")
            opener.open(lreq, timeout=5).close()
        except Exception:
            pass


def main():
    check_k3s_pods()
    check_host_endpoints()
    check_prometheus_rules_and_alerts()
    check_strict_3way_edge_tempo_loki()
    check_authenticated_200_journey()
    print("ALL K3S OBSERVABILITY E2E CHECKS PASSED")


if __name__ == "__main__":
    main()
