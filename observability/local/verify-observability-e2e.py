#!/usr/bin/env python3
"""Automated black-box verification for Praxis local observability stack.

Strictly uses REAL live HTTP requests against praxis-v014 services (NO synthetic OTLP span injection):
1. Alloy boundary (stdout + stderr): 0 Runtime --log-driver=none read errors; 0 praxis-runtime-* streams in Loki.
2. All 12 core Praxis containers have OTEL_EXPORTER_OTLP_ENDPOINT=http://otel-collector:4318 configured.
3. Real traced HTTP request -> Caddy X-Request-Id + native praxis-monitoring SPAN_KIND_SERVER in Tempo
   with strict verification of traceId, parentSpanId, service.name, and http.response.status_code.
4. Real HTTP 401 request -> Loki priority="critical" classification (proving status/http_status 4xx/5xx routing).
5. Loki 15d retention active in live /config.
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


def check_real_http_trace_in_tempo():
    trace_id = secrets.token_hex(16)
    parent_span_id = secrets.token_hex(8)
    traceparent = f"00-{trace_id}-{parent_span_id}-01"

    req = urllib.request.Request(
        "http://127.0.0.1:31800/api/monitoring-management/v1/overview",
        headers={"traceparent": traceparent},
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            status = resp.status
            headers = dict(resp.headers.items())
    except urllib.error.HTTPError as err:
        status = err.code
        headers = dict(err.headers.items())

    assert status == 401, f"Expected 401 unauthenticated response, got {status}"
    lower_headers = {k.lower(): v for k, v in headers.items()}
    assert "x-request-id" in lower_headers, f"Missing X-Request-Id header from Caddy: {headers}"
    resp_tp = lower_headers.get("traceparent", "")
    assert trace_id in resp_tp, f"Response Traceparent missing trace_id {trace_id}: {resp_tp}"

    found_span = None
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
            attrs = {a["key"]: a["value"].get("stringValue", "") for a in batch.get("resource", {}).get("attributes", [])}
            if attrs.get("service.name") != "praxis-monitoring":
                continue
            for ss in batch.get("scopeSpans", []):
                for sp in ss.get("spans", []):
                    if (
                        sp.get("name") == "GET /api/monitoring-management/v1/overview"
                        and sp.get("kind") == "SPAN_KIND_SERVER"
                        and decode_id_hex(sp.get("traceId", "")) == trace_id
                        and decode_id_hex(sp.get("parentSpanId", "")) == parent_span_id
                    ):
                        found_span = sp
                        break
        if found_span:
            break

    assert found_span is not None, f"Real praxis-monitoring SERVER span not found in Tempo for {trace_id}"
    sp_attrs = {a["key"]: a["value"].get("stringValue", "") for a in found_span.get("attributes", [])}
    assert sp_attrs.get("http.response.status_code") == "401", f"Unexpected span status_code attr: {sp_attrs}"
    print(f"[PASS] 4. Real HTTP request produced native praxis-monitoring SERVER span in Tempo ({trace_id})")


def check_real_401_classified_as_critical_in_loki():
    trace_id = secrets.token_hex(16)
    parent_span_id = secrets.token_hex(8)
    req = urllib.request.Request(
        "http://127.0.0.1:31800/api/project/status",
        headers={"traceparent": f"00-{trace_id}-{parent_span_id}-01"},
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            status = resp.status
    except urllib.error.HTTPError as err:
        status = err.code
    assert status == 401, f"Expected 401 for /api/project/status, got {status}"

    matched = False
    for _ in range(10):
        time.sleep(1)
        q = urllib.parse.urlencode({"query": f'{{env="local", priority="critical"}} |= "{trace_id}"', "limit": "5"})
        raw = docker_wget("praxis-v014-loki-1", f"http://127.0.0.1:3100/loki/api/v1/query_range?{q}")
        data = json.loads(raw)
        if data.get("data", {}).get("result"):
            matched = True
            break
    assert matched, f"Real 401 log for trace_id={trace_id} was NOT classified as priority=critical in Loki"
    print(f"[PASS] 5. Real HTTP 401 log classified as priority=critical in Loki ({trace_id})")


def main():
    check_alloy_zero_runtime_errors()
    check_all_services_otlp_env()
    check_loki_canonical_labels_and_retention()
    check_real_http_trace_in_tempo()
    check_real_401_classified_as_critical_in_loki()
    print("ALL REAL-TRAFFIC OBSERVABILITY E2E CHECKS PASSED")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        sys.exit(1)
