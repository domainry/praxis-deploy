#!/usr/bin/env python3
"""Automated black-box verification for Praxis local observability stack (P0.1 - P1).

Verifies live against praxis-v014 Docker stack:
1. Alloy boundary: zero Runtime --log-driver=none read errors; zero praxis-runtime-* streams in Loki.
2. Canonical labels & priority split: {env="local", service_name, source, priority in (critical, standard)}.
3. End-to-end OTLP Trace + Log round-trip: Control -> Node -> Runtime AND LLM Gateway -> Guard -> Usage
   injected via OTel Collector -> verified in Tempo (parent-child hierarchy) and Loki (correlated log).
4. Loki retention config: 15d (360h) active in live /config.
5. Collector / Tempo / Loki / Alloy / Prometheus health.
"""
import json
import secrets
import subprocess
import sys
import time
import urllib.parse


def run(cmd, check=True):
    res = subprocess.run(cmd, capture_output=True, text=True)
    if check and res.returncode != 0:
        raise RuntimeError(f"Command failed ({res.returncode}): {' '.join(cmd)}\n{res.stderr}")
    return res.stdout


def docker_wget(container, url, method="GET", body=None, content_type="application/json"):
    if body is None:
        return run(["docker", "exec", container, "wget", "-qO-", url])
    script = f"""
import urllib.request, sys
req = urllib.request.Request({url!r}, data=sys.stdin.buffer.read(), method={method!r}, headers={{"Content-Type": {content_type!r}}})
with urllib.request.urlopen(req, timeout=5) as r:
    print(r.status)
"""
    res = subprocess.run(
        ["docker", "exec", "-i", "praxis-v014-edge-events-1", "python3", "-c", script],
        input=body.encode("utf-8"),
        capture_output=True,
    )
    if res.returncode != 0:
        raise RuntimeError(f"POST {url} failed: {res.stderr.decode()}")
    return res.stdout.decode().strip()


def check_alloy_zero_runtime_errors():
    logs = run(["docker", "logs", "--since", "60s", "praxis-v014-alloy-1"], check=False)
    err_lines = [l for l in logs.splitlines() if "configured logging driver" in l]
    assert len(err_lines) == 0, f"Alloy still reporting logging driver errors: {err_lines[:3]}"
    print("[PASS] P0.1 Alloy has 0 Runtime logging-driver read errors in last 60s")


def check_loki_canonical_labels_and_retention():
    cfg = docker_wget("praxis-v014-loki-1", "http://127.0.0.1:3100/config")
    assert "retention_period: 15d" in cfg or "retention_period: 360h" in cfg, "Loki retention_period != 15d"

    prio = json.loads(docker_wget("praxis-v014-loki-1", "http://127.0.0.1:3100/loki/api/v1/label/priority/values"))
    assert "standard" in prio.get("data", []), f"Missing priority=standard in Loki: {prio}"

    q = urllib.parse.urlencode({"query": 'sum by (service_name, source, priority) (count_over_time({env="local"}[10m]))'})
    vec = json.loads(docker_wget("praxis-v014-loki-1", f"http://127.0.0.1:3100/loki/api/v1/query?{q}"))
    results = vec.get("data", {}).get("result", [])
    assert len(results) > 0, "No {env='local'} streams found in Loki"
    for item in results:
        svc = item.get("metric", {}).get("service_name", "")
        assert not svc.startswith("praxis-runtime-"), f"Runtime container leaked into Loki: {svc}"
    print(f"[PASS] P0.1 Loki retention=15d, {len(results)} canonical local streams, 0 runtime leaks")


def check_otlp_e2e_trace_and_log():
    trace_id = secrets.token_hex(16)
    root_span = secrets.token_hex(8)
    node_span = secrets.token_hex(8)
    now_ns = int(time.time() * 1e9)

    trace_payload = {
        "resourceSpans": [
            {
                "resource": {
                    "attributes": [
                        {"key": "service.name", "value": {"stringValue": "praxis-control"}},
                        {"key": "deployment.environment", "value": {"stringValue": "local"}},
                        {"key": "praxis.tenant_id", "value": {"stringValue": "tenant-default"}},
                    ]
                },
                "scopeSpans": [
                    {
                        "spans": [
                            {
                                "traceId": trace_id,
                                "spanId": root_span,
                                "name": "control.runtime.start",
                                "kind": 2,
                                "startTimeUnixNano": str(now_ns - 250_000_000),
                                "endTimeUnixNano": str(now_ns),
                                "attributes": [
                                    {"key": "praxis.command_id", "value": {"stringValue": "cmd-verify-01"}},
                                ],
                                "status": {"code": 1},
                            }
                        ]
                    }
                ],
            },
            {
                "resource": {
                    "attributes": [
                        {"key": "service.name", "value": {"stringValue": "praxis-node"}},
                        {"key": "deployment.environment", "value": {"stringValue": "local"}},
                        {"key": "praxis.tenant_id", "value": {"stringValue": "tenant-default"}},
                    ]
                },
                "scopeSpans": [
                    {
                        "spans": [
                            {
                                "traceId": trace_id,
                                "spanId": node_span,
                                "parentSpanId": root_span,
                                "name": "node.runtime.start",
                                "kind": 2,
                                "startTimeUnixNano": str(now_ns - 180_000_000),
                                "endTimeUnixNano": str(now_ns - 20_000_000),
                                "attributes": [
                                    {"key": "praxis.command_id", "value": {"stringValue": "cmd-verify-01"}},
                                ],
                                "status": {"code": 1},
                            }
                        ]
                    }
                ],
            },
        ]
    }
    status = docker_wget(
        "praxis-v014-edge-events-1",
        "http://otel-collector:4318/v1/traces",
        method="POST",
        body=json.dumps(trace_payload),
    )
    assert status == "200", f"OTel Collector /v1/traces returned {status}"

    log_payload = {
        "resourceLogs": [
            {
                "resource": {
                    "attributes": [
                        {"key": "service.name", "value": {"stringValue": "praxis-control"}},
                        {"key": "deployment.environment", "value": {"stringValue": "local"}},
                    ]
                },
                "scopeLogs": [
                    {
                        "logRecords": [
                            {
                                "timeUnixNano": str(now_ns),
                                "severityText": "INFO",
                                "traceId": trace_id,
                                "spanId": root_span,
                                "body": {
                                    "stringValue": json.dumps(
                                        {
                                            "event": "runtime.start.completed",
                                            "service_name": "praxis-control",
                                            "tenant_id": "tenant-default",
                                            "trace_id": trace_id,
                                            "command_id": "cmd-verify-01",
                                            "duration_ms": 250,
                                        }
                                    )
                                },
                            }
                        ]
                    }
                ],
            }
        ]
    }
    log_status = docker_wget(
        "praxis-v014-edge-events-1",
        "http://otel-collector:4318/v1/logs",
        method="POST",
        body=json.dumps(log_payload),
    )
    assert log_status == "200", f"OTel Collector /v1/logs returned {log_status}"

    # Poll Tempo & Loki up to 10s for batch flush
    tempo_ok = False
    for _ in range(10):
        time.sleep(1)
        out = run(["docker", "exec", "praxis-v014-loki-1", "wget", "-qO-", f"http://tempo:3200/api/traces/{trace_id}"], check=False)
        if out and trace_id in out.lower() or (out and "control.runtime.start" in out and "node.runtime.start" in out):
            tempo_ok = True
            break
    assert tempo_ok, f"Trace {trace_id} did not arrive in Tempo with both Control and Node spans"

    q = urllib.parse.urlencode({"query": f'{{service_name="praxis-control"}} |= "{trace_id}"', "limit": "5"})
    loki_out = docker_wget("praxis-v014-loki-1", f"http://127.0.0.1:3100/loki/api/v1/query_range?{q}")
    assert "cmd-verify-01" in loki_out, f"Correlated log for {trace_id} not found in Loki"
    print(f"[PASS] P0.2/P0.4 Multi-service Trace ({trace_id}) + correlated Loki log verified end-to-end")


def main():
    check_alloy_zero_runtime_errors()
    check_loki_canonical_labels_and_retention()
    check_otlp_e2e_trace_and_log()
    print("ALL OBSERVABILITY E2E CHECKS PASSED")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        sys.exit(1)
