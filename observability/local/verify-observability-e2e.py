#!/usr/bin/env python3
"""Automated black-box verification for Praxis local observability stack.

Strictly uses REAL live HTTP requests against praxis-v014 services (NO synthetic OTLP span injection):
1. Alloy boundary (stdout + stderr): 0 Runtime --log-driver=none read errors; 0 praxis-runtime-* streams in Loki.
2. All 12 core Praxis containers have OTEL_EXPORTER_OTLP_ENDPOINT configured.
3. Loki 15d retention active in live /config + canonical {env="local"} streams.
4. SINGLE real HTTP request (GET /api/project/status) proves SAME trace_id & request_id across:
   - HTTP 401 + Caddy X-Request-Id header
   - Tempo native praxis-console SPAN_KIND_SERVER span (exact traceId, parentSpanId, status 401)
   - Loki priority="critical" business log with exact same trace_id
   - Loki service_name="praxis-edge" (source="edge") Caddy stdout access log with exact same request_id
5. Real HTTP request to /api/monitoring-management/v1/overview proves native praxis-monitoring SERVER span in Tempo.
"""
import base64
import json
import secrets
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request


def run(cmd, check=True, combine_stderr=False):
    res = subprocess.run(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT if combine_stderr else subprocess.PIPE,
        text=True,
    )
    if check and res.returncode != 0:
        err_out = res.stdout if combine_stderr else res.stderr
        raise RuntimeError(f"Command failed ({res.returncode}): {' '.join(cmd)}\n{err_out}")
    return res.stdout


def docker_wget(container, url):
    return run(["docker", "exec", container, "wget", "-qO-", url])


def decode_id_hex(raw):
    if not raw:
        return ""
    raw = raw.strip()
    try:
        int(raw, 16)
        if len(raw) in (16, 32):
            return raw.lower()
    except ValueError:
        pass
    padded = raw + "=" * (-len(raw) % 4)
    return base64.b64decode(padded).hex()


def attr_str(attr_map, key):
    val = attr_map.get(key, {})
    return str(val.get("stringValue") or val.get("intValue") or "")


def check_alloy_zero_runtime_errors():
    combined = run(
        ["docker", "logs", "--since", "60s", "praxis-v014-alloy-1"],
        check=False,
        combine_stderr=True,
    )
    err_lines = [l for l in combined.splitlines() if "configured logging driver" in l]
    assert len(err_lines) == 0, f"Alloy still reporting logging driver errors: {err_lines[:3]}"
    print("[PASS] 1. Alloy stdout+stderr has 0 Runtime logging-driver read errors in last 60s")


def check_all_services_otlp_env():
    expected = {
        "praxis-v014-console-1",
        "praxis-v014-control-1",
        "praxis-identity-development",
        "praxis-model-development",
        "praxis-v014-usage-1",
        "praxis-v014-guard-1",
        "praxis-v014-secret-1",
        "praxis-v014-plugins-1",
        "praxis-git-broker-development",
        "praxis-v014-monitoring-1",
        "praxis-v014-node-1",
        "praxis-v014-relay-1",
    }
    missing = []
    for c in sorted(expected):
        env_out = run(
            ["docker", "inspect", c, "--format", "{{range .Config.Env}}{{println .}}{{end}}"],
            check=False,
        )
        if "OTEL_EXPORTER_OTLP_ENDPOINT=http://otel-collector:4318" not in env_out:
            missing.append(c)
    assert not missing, f"Containers missing OTEL_EXPORTER_OTLP_ENDPOINT: {missing}"
    print(f"[PASS] 2. All {len(expected)}/12 core Praxis containers have OTEL_EXPORTER_OTLP_ENDPOINT enabled")


def check_loki_canonical_labels_and_retention():
    cfg = docker_wget("praxis-v014-loki-1", "http://127.0.0.1:3100/config")
    assert "retention_period: 15d" in cfg or "retention_period: 360h" in cfg, "Loki retention_period != 15d"

    q = urllib.parse.urlencode({"query": 'sum by (service_name, source, priority) (count_over_time({env="local"}[10m]))'})
    vec = json.loads(docker_wget("praxis-v014-loki-1", f"http://127.0.0.1:3100/loki/api/v1/query?{q}"))
    results = vec.get("data", {}).get("result", [])
    assert len(results) > 0, "No {env='local'} streams found in Loki"
    for item in results:
        svc = item.get("metric", {}).get("service_name", "")
        assert not svc.startswith("praxis-runtime-"), f"Runtime container leaked into Loki: {svc}"
    print(f"[PASS] 3. Loki retention=15d, {len(results)} canonical local streams, 0 runtime leaks")


def check_single_request_loki_tempo_and_edge_correlation():
    trace_id = secrets.token_hex(16)
    parent_span_id = secrets.token_hex(8)
    traceparent = f"00-{trace_id}-{parent_span_id}-01"

    req = urllib.request.Request(
        "http://127.0.0.1:31800/api/project/status",
        headers={"traceparent": traceparent},
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            status = resp.status
            req_ids = resp.headers.get_all("X-Request-Id") or []
    except urllib.error.HTTPError as err:
        status = err.code
        req_ids = err.headers.get_all("X-Request-Id") or []

    assert status == 401, f"Expected 401 for /api/project/status, got {status}"
    assert len(req_ids) >= 1, "Missing X-Request-Id header from Caddy"
    caddy_req_id = req_ids[0].strip()

    # 1. Verify Tempo has native praxis-console SERVER span for this EXACT trace_id
    found_span = None
    for _ in range(12):
        time.sleep(1)
        out = run(
            ["docker", "exec", "praxis-v014-loki-1", "wget", "-qO-", f"http://tempo:3200/api/traces/{trace_id}"],
            check=False,
        )
        if not out.strip():
            continue
        doc = json.loads(out)
        for batch in doc.get("batches", []):
            res_attrs = {a["key"]: a["value"] for a in batch.get("resource", {}).get("attributes", [])}
            if attr_str(res_attrs, "service.name") != "praxis-console":
                continue
            for ss in batch.get("scopeSpans", []):
                for sp in ss.get("spans", []):
                    sp_attrs = {a["key"]: a["value"] for a in sp.get("attributes", [])}
                    if (
                        sp.get("kind") == "SPAN_KIND_SERVER"
                        and decode_id_hex(sp.get("traceId", "")) == trace_id
                        and decode_id_hex(sp.get("parentSpanId", "")) == parent_span_id
                        and attr_str(sp_attrs, "http.response.status_code") == "401"
                    ):
                        found_span = sp
                        break
        if found_span:
            break
    assert found_span is not None, f"Native praxis-console 401 SERVER span not found in Tempo for {trace_id}"

    # 2. Verify Loki has priority="critical" app log for this EXACT SAME trace_id
    loki_app_ok = False
    for _ in range(8):
        q = urllib.parse.urlencode({"query": f'{{env="local", service_name="praxis-console", priority="critical"}} |= "{trace_id}"', "limit": "5"})
        data = json.loads(docker_wget("praxis-v014-loki-1", f"http://127.0.0.1:3100/loki/api/v1/query_range?{q}"))
        if data.get("data", {}).get("result"):
            loki_app_ok = True
            break
        time.sleep(1)
    assert loki_app_ok, f"Same-request critical app log not found in Loki for trace_id={trace_id}"

    # 3. Verify Loki has Caddy stdout edge access log for this EXACT SAME request_id (zero UDP!)
    loki_edge_ok = False
    for _ in range(8):
        q = urllib.parse.urlencode({"query": f'{{env="local", service_name="praxis-edge", source="edge"}} |= "{caddy_req_id}"', "limit": "5"})
        data = json.loads(docker_wget("praxis-v014-loki-1", f"http://127.0.0.1:3100/loki/api/v1/query_range?{q}"))
        if data.get("data", {}).get("result"):
            loki_edge_ok = True
            break
        time.sleep(1)
    assert loki_edge_ok, f"Caddy stdout edge log not found in Loki for request_id={caddy_req_id}"
    print(f"[PASS] 4. SINGLE request correlated across Tempo (praxis-console 401) + Loki critical app log + Caddy stdout edge log (trace_id={trace_id}, req_id={caddy_req_id})")


def check_monitoring_native_span_in_tempo():
    trace_id = secrets.token_hex(16)
    parent_span_id = secrets.token_hex(8)
    req = urllib.request.Request(
        "http://127.0.0.1:31800/api/monitoring-management/v1/overview",
        headers={"traceparent": f"00-{trace_id}-{parent_span_id}-01"},
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            status = resp.status
    except urllib.error.HTTPError as err:
        status = err.code
    assert status == 401, f"Expected 401 for /api/monitoring-management/v1/overview, got {status}"

    found = False
    for _ in range(10):
        time.sleep(1)
        out = run(
            ["docker", "exec", "praxis-v014-loki-1", "wget", "-qO-", f"http://tempo:3200/api/traces/{trace_id}"],
            check=False,
        )
        if not out.strip():
            continue
        doc = json.loads(out)
        for batch in doc.get("batches", []):
            res_attrs = {a["key"]: a["value"] for a in batch.get("resource", {}).get("attributes", [])}
            if attr_str(res_attrs, "service.name") != "praxis-monitoring":
                continue
            for ss in batch.get("scopeSpans", []):
                for sp in ss.get("spans", []):
                    if (
                        sp.get("kind") == "SPAN_KIND_SERVER"
                        and decode_id_hex(sp.get("traceId", "")) == trace_id
                        and decode_id_hex(sp.get("parentSpanId", "")) == parent_span_id
                    ):
                        found = True
                        break
        if found:
            break
    assert found, f"Native praxis-monitoring SERVER span not found in Tempo for {trace_id}"

    loki_mon_ok = False
    for _ in range(8):
        q = urllib.parse.urlencode({"query": f'{{env="local", service_name="praxis-monitoring", priority="critical"}} |= "{trace_id}"', "limit": "5"})
        data = json.loads(docker_wget("praxis-v014-loki-1", f"http://127.0.0.1:3100/loki/api/v1/query_range?{q}"))
        if data.get("data", {}).get("result"):
            loki_mon_ok = True
            break
        time.sleep(1)
    assert loki_mon_ok, f"praxis-monitoring critical app log not found in Loki for trace_id={trace_id}"
    print(f"[PASS] 5. Real HTTP request correlated across Tempo + Loki critical app log for praxis-monitoring ({trace_id})")


def check_untraced_client_single_request_id_roundtrip():
    """P0-6: Normal client sends NO traceparent; response MUST have exactly ONE X-Request-Id,
    and that single ID alone must reverse-lookup Edge log + Loki critical log + Tempo trace."""
    req = urllib.request.Request("http://127.0.0.1:31800/api/project/status")
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            status = resp.status
            req_ids = resp.headers.get_all("X-Request-Id") or []
    except urllib.error.HTTPError as err:
        status = err.code
        req_ids = err.headers.get_all("X-Request-Id") or []

    assert status == 401, f"Expected 401 for untraced /api/project/status, got {status}"
    assert len(req_ids) == 1, f"Expected EXACTLY 1 X-Request-Id header, got {len(req_ids)}: {req_ids}"
    single_id = req_ids[0].strip()

    # 1. Reverse-lookup Tempo trace using ONLY the single response X-Request-Id
    tempo_ok = False
    for _ in range(12):
        time.sleep(1)
        out = run(
            ["docker", "exec", "praxis-v014-loki-1", "wget", "-qO-", f"http://tempo:3200/api/traces/{single_id}"],
            check=False,
        )
        if out.strip() and "praxis-console" in out:
            tempo_ok = True
            break
    assert tempo_ok, f"Untraced single X-Request-Id {single_id} not found in Tempo"

    # 2. Reverse-lookup Console critical log in Loki using ONLY single_id
    loki_app_ok = False
    for _ in range(8):
        q = urllib.parse.urlencode({"query": f'{{env="local", service_name="praxis-console", priority="critical"}} |= "{single_id}"', "limit": "5"})
        data = json.loads(docker_wget("praxis-v014-loki-1", f"http://127.0.0.1:3100/loki/api/v1/query_range?{q}"))
        if data.get("data", {}).get("result"):
            loki_app_ok = True
            break
        time.sleep(1)
    assert loki_app_ok, f"Untraced single X-Request-Id {single_id} not found in Loki critical app log"

    # 3. Reverse-lookup Caddy stdout edge log in Loki using ONLY single_id
    loki_edge_ok = False
    for _ in range(8):
        q = urllib.parse.urlencode({"query": f'{{env="local", service_name="praxis-edge", source="edge"}} |= "{single_id}"', "limit": "5"})
        data = json.loads(docker_wget("praxis-v014-loki-1", f"http://127.0.0.1:3100/loki/api/v1/query_range?{q}"))
        if data.get("data", {}).get("result"):
            loki_edge_ok = True
            break
        time.sleep(1)
    assert loki_edge_ok, f"Untraced single X-Request-Id {single_id} not found in Caddy stdout edge log"
    print(f"[PASS] 6. UNTRACED client single X-Request-Id ({single_id}) reverse-looked up across Edge + Loki critical + Tempo")


def check_live_prometheus_stall_alerts_alloy_and_loopback():
    """P0-6 + P0-2: Verify live Prometheus loaded all 3 stall/drop alert rules, scrapes Alloy (up==1),
    and monitoring-loopback can reach Prometheus (fixing history 503)."""
    rules = json.loads(docker_wget("praxis-v014-loki-1", "http://prometheus:9090/api/v1/rules"))
    names = {r["name"] for g in rules["data"]["groups"] for r in g["rules"]}
    for alert in ("PraxisLogIngestionStalled", "PraxisTraceIngestionStalled", "PraxisAlloyDroppedLogEntries"):
        assert alert in names, f"Alert {alert} not loaded in live Prometheus"

    alloy_up = json.loads(
        docker_wget("praxis-v014-loki-1", "http://prometheus:9090/api/v1/query?query=up%7Bjob%3D%22alloy%22%7D")
    )
    res = alloy_up.get("data", {}).get("result", [])
    assert res and res[0]["value"][1] == "1", f"up{{job='alloy'}} != 1: {alloy_up}"

    loopback = docker_wget("praxis-v014-monitoring-loopback-1", "http://127.0.0.1:9090/api/v1/query?query=up")
    assert '"status":"success"' in loopback, f"monitoring-loopback cannot reach Prometheus: {loopback[:200]}"
    print(f"[PASS] 7. Live Prometheus loaded {len(names)} rules (incl. 3 stall/drop alerts), up{{job='alloy'}}==1, monitoring-loopback OK")


def check_all_seven_go_services_export_live_tempo_spans():
    """P0-1/P0-4/T06: Send real HTTP requests to all 9 Go services and verify every single one
    exports a native OTLP SERVER span into Tempo (proving no stale binary without OTLP exporter)."""
    endpoints = [
        ("praxis-console",     "http://127.0.0.1:31800/api/project/status", None),
        ("praxis-monitoring",  "http://127.0.0.1:31800/api/monitoring-management/v1/overview", None),
        ("praxis-control",     "http://127.0.0.1:31800/api/control-management/v1/runtimes", None),
        ("praxis-identity",    "http://127.0.0.1:31800/api/identity-management/v1/users", None),
        ("praxis-llm-usage",   "http://127.0.0.1:31800/api/usage-management/v1/accounts", None),
        ("praxis-secret",      "http://127.0.0.1:31800/api/secret-management/v1/secrets", None),
        ("praxis-llm-gateway", "http://127.0.0.1:31800/api/model-management/v1/models", None),
        ("praxis-git-broker",  "http://git-broker:31950/api/git-broker-management/v1/connections", "praxis-v014-edge-events-1"),
        ("praxis-plugins",     "http://plugins:31950/api/plugins-management/v1/plugins", "praxis-v014-edge-events-1"),
        ("praxis-llm-guard",   "http://guard:31930/api/llm-guard-management/v1/findings", "praxis-v014-edge-events-1"),
    ]
    sent = []
    for svc, url, via_container in endpoints:
        tid = secrets.token_hex(16)
        sid = secrets.token_hex(8)
        tp = f"00-{tid}-{sid}-01"
        if via_container:
            run(
                [
                    "docker", "exec", via_container, "python3", "-c",
                    f"import urllib.request, urllib.error\n"
                    f"req = urllib.request.Request({url!r}, headers={{'traceparent': {tp!r}}})\n"
                    f"try: urllib.request.urlopen(req, timeout=5)\n"
                    f"except urllib.error.HTTPError: pass\n",
                ],
                check=False,
            )
        else:
            req = urllib.request.Request(url, headers={"traceparent": tp})
            try:
                with urllib.request.urlopen(req, timeout=5) as resp:
                    _ = resp.status
            except urllib.error.HTTPError:
                pass
        sent.append((svc, tid, sid))

    missing = []
    for svc, tid, sid in sent:
        found = False
        for _ in range(10):
            out = run(
                ["docker", "exec", "praxis-v014-loki-1", "wget", "-qO-", f"http://tempo:3200/api/traces/{tid}"],
                check=False,
            )
            if out.strip():
                try:
                    doc = json.loads(out)
                except Exception:
                    doc = {}
                for batch in doc.get("batches", []):
                    res_attrs = {a["key"]: a["value"] for a in batch.get("resource", {}).get("attributes", [])}
                    if attr_str(res_attrs, "service.name") != svc:
                        continue
                    for ss in batch.get("scopeSpans", []):
                        for sp in ss.get("spans", []):
                            if (
                                sp.get("kind") == "SPAN_KIND_SERVER"
                                and decode_id_hex(sp.get("traceId", "")) == tid
                                and decode_id_hex(sp.get("parentSpanId", "")) == sid
                            ):
                                found = True
                                break
                if found:
                    break
            time.sleep(1)
        if not found:
            missing.append(svc)
    assert not missing, f"Services failed strict Tempo SERVER span verification (service.name+traceId+parentSpanId): {missing}"
    print(f"[PASS] 8. All {len(endpoints)}/{len(endpoints)} core services strictly verified in Tempo (service.name + SPAN_KIND_SERVER + traceId + parentSpanId)")


def check_t02_t03_l02_m01_strict():
    """T02 + T03 + L02 + M01: Verify zero phantom span_id on Control, route :id normalization,
    structured app log in Loki with matching span_id, and 31/31 Prometheus targets UP."""
    tid = secrets.token_hex(16)
    sid = secrets.token_hex(8)
    req = urllib.request.Request(
        "http://127.0.0.1:31800/api/control-management/v1/runtimes/rt_1234567890abcdef",
        headers={"traceparent": f"00-{tid}-{sid}-01"},
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            hdrs = {k.lower(): v for k, v in r.headers.items()}
    except urllib.error.HTTPError as e:
        hdrs = {k.lower(): v for k, v in e.headers.items()}
    resp_tp = hdrs.get("traceparent", "")
    parts = resp_tp.split("-")
    assert len(parts) == 4 and parts[1] == tid, f"Invalid Control traceparent: {resp_tp}"
    resp_span_id = parts[2]

    span_ids, span_names = [], []
    for _ in range(10):
        out = run(["docker", "exec", "praxis-v014-loki-1", "wget", "-qO-", f"http://tempo:3200/api/traces/{tid}"], check=False)
        if out.strip():
            doc = json.loads(out)
            span_ids = [decode_id_hex(sp.get("spanId", "")) for b in doc.get("batches", []) for ss in b.get("scopeSpans", []) for sp in ss.get("spans", [])]
            span_names = [sp.get("name", "") for b in doc.get("batches", []) for ss in b.get("scopeSpans", []) for sp in ss.get("spans", [])]
            if resp_span_id in span_ids:
                break
        time.sleep(1)
    assert resp_span_id in span_ids, f"T02 phantom span_id {resp_span_id} not in Tempo {span_ids}"
    assert any(":id" in n and "rt_1234567890abcdef" not in n for n in span_names), f"T03 route not normalized: {span_names}"

    loki_ok = False
    for _ in range(8):
        q = urllib.parse.urlencode({"query": f'{{env="local", service_name="praxis-control"}} |= "{tid}"', "limit": "5"})
        res = json.loads(docker_wget("praxis-v014-loki-1", f"http://127.0.0.1:3100/loki/api/v1/query_range?{q}"))
        for stream in res.get("data", {}).get("result", []):
            for _, line in stream.get("values", []):
                if resp_span_id in line and ":id" in line:
                    loki_ok = True
                    break
        if loki_ok:
            break
        time.sleep(1)
    assert loki_ok, f"L02 praxis-control app log with span_id={resp_span_id} not found in Loki"

    targets = json.loads(docker_wget("praxis-v014-loki-1", "http://prometheus:9090/api/v1/targets"))["data"]["activeTargets"]
    down = [t["labels"].get("job") for t in targets if t["health"] != "up"]
    assert not down, f"M01 Prometheus targets not 100% UP, down={down}"
    print(f"[PASS] 9. T02 zero-orphan + T03 :id route + L02 Control app log + M01 {len(targets)}/{len(targets)} Prometheus targets UP")


def main():
    check_alloy_zero_runtime_errors()
    check_all_services_otlp_env()
    check_loki_canonical_labels_and_retention()
    check_single_request_loki_tempo_and_edge_correlation()
    check_monitoring_native_span_in_tempo()
    check_untraced_client_single_request_id_roundtrip()
    check_live_prometheus_stall_alerts_alloy_and_loopback()
    check_all_seven_go_services_export_live_tempo_spans()
    check_t02_t03_l02_m01_strict()
    print("ALL 9/9 REAL-TRAFFIC OBSERVABILITY E2E CHECKS PASSED")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        sys.exit(1)
