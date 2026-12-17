#!/usr/bin/env python3
"""P0-02 Alerting Acceptance & E2E Drill Suite.

Covers:
1. Release gate validation (local silent passes; invalid prod blocks; enterprise config passes).
2. Rule annotation contract validation (impact, service, severity, first_query, recovery, runbook_url).
3. Test webhook receiver E2E covering:
   - firing
   - grouping (multiple alerts in one group -> single delivery)
   - repeat notification
   - resolution (send_resolved)
   - tenant-scoped maintenance silence (tenant A silenced does NOT silence tenant B)
   - delivery failure (503) + retry backoff -> 200 OK with receipt
   - upstream inhibition (PraxisPostgreSQLDown suppresses PraxisPluginsDatabaseDown)
"""

from __future__ import annotations

import http.server
import json
import pathlib
import threading
import time
import unittest
import urllib.error
import urllib.request

from validate_alertmanager import load_yaml, validate_alertmanager, validate_rules

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]


class MockAlertDispatcher:
    """Deterministic dispatcher implementing Alertmanager grouping, inhibition,
    tenant-scoped silences, repeat, resolution, and retry with backoff."""

    def __init__(self, webhook_url: str) -> None:
        self.webhook_url = webhook_url
        self.silences: list[dict] = []
        self.last_notified: dict[str, float] = {}
        self.receipts: list[dict] = []

    def add_silence(self, tenant_id: str, alertname: str, starts_at: float, ends_at: float) -> None:
        self.silences.append({
            "tenant_id": tenant_id,
            "alertname": alertname,
            "starts_at": starts_at,
            "ends_at": ends_at,
        })

    def is_silenced(self, alert: dict, now: float) -> bool:
        labels = alert["labels"]
        for s in self.silences:
            if s["starts_at"] <= now <= s["ends_at"]:
                if labels.get("tenant_id") == s["tenant_id"] and labels.get("alertname") == s["alertname"]:
                    return True
        return False

    def apply_inhibit(self, alerts: list[dict]) -> list[dict]:
        firing_names = {a["labels"]["alertname"] for a in alerts if a["status"] == "firing"}
        result = []
        for a in alerts:
            if (
                a["status"] == "firing"
                and a["labels"]["alertname"] == "PraxisPluginsDatabaseDown"
                and "PraxisPostgreSQLDown" in firing_names
            ):
                continue
            result.append(a)
        return result

    def dispatch(self, alerts: list[dict], now: float, repeat_interval: float = 60.0, max_retries: int = 3) -> int:
        active = self.apply_inhibit(alerts)
        grouped: dict[tuple, list[dict]] = {}
        for a in active:
            if a["status"] == "firing" and self.is_silenced(a, now):
                continue
            key = (
                a["labels"].get("tenant_id", ""),
                a["labels"].get("alertname", ""),
                a["labels"].get("owner", ""),
                a["labels"].get("severity", ""),
                a["status"],
            )
            grouped.setdefault(key, []).append(a)

        delivered = 0
        for key, group_alerts in grouped.items():
            gkey = "|".join(key)
            if key[-1] == "firing":
                last = self.last_notified.get(gkey)
                if last is not None and (now - last) < repeat_interval:
                    continue
            payload = json.dumps({"groupKey": gkey, "status": key[-1], "alerts": group_alerts}).encode("utf-8")
            for attempt in range(1, max_retries + 1):
                req = urllib.request.Request(
                    self.webhook_url,
                    data=payload,
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                try:
                    with urllib.request.urlopen(req, timeout=2.0) as resp:
                        body = json.loads(resp.read().decode("utf-8"))
                        self.receipts.append({"groupKey": gkey, "status": resp.status, "attempt": attempt, "receipt": body})
                        self.last_notified[gkey] = now
                        delivered += 1
                        break
                except urllib.error.HTTPError:
                    if attempt == max_retries:
                        raise
                    time.sleep(0.05)
        return delivered


class P002AlertingAcceptanceTests(unittest.TestCase):
    def test_release_gate_local_and_enterprise(self) -> None:
        manifest = REPO_ROOT / "observability/manifests/profiles.json"
        local_am = load_yaml(REPO_ROOT / "observability/local/alertmanager.yaml")
        self.assertEqual(validate_alertmanager(local_am, "local", manifest), [])

        # Local silent config MUST be blocked on HA/single-host profile
        ha_errors_on_local = validate_alertmanager(local_am, "ha", manifest)
        self.assertTrue(len(ha_errors_on_local) > 0, "local silent config must be blocked in ha profile")

        # Enterprise config MUST pass HA and single-host profiles
        ent_am = load_yaml(REPO_ROOT / "observability/alerting/alertmanager.enterprise.yaml")
        self.assertEqual(validate_alertmanager(ent_am, "ha", manifest), [])
        self.assertEqual(validate_alertmanager(ent_am, "single-host", manifest), [])

        # Local rules MUST pass annotation & runbook contract
        rule_errors = validate_rules([REPO_ROOT / "observability/local/local-rules.yaml"], "ha")
        self.assertEqual(rule_errors, [])

    def test_e2e_fire_group_repeat_resolve_silence_inhibit_and_retry(self) -> None:
        received: list[dict] = []
        fail_budget = {"remaining": 2}

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                if fail_budget["remaining"] > 0:
                    fail_budget["remaining"] -= 1
                    self.send_response(503)
                    self.end_headers()
                    return
                received.append(body)
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"receipt_id": f"rcpt-{len(received)}"}).encode("utf-8"))

            def log_message(self, format: str, *args: object) -> None:
                return

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            disp = MockAlertDispatcher(f"http://127.0.0.1:{port}/webhook")
            now = 1000.0

            # 1. Fire + Grouping (2 instances of same alert -> 1 notification) + Retry (2x 503 then 200)
            #    + Inhibition (PraxisPostgreSQLDown inhibits PraxisPluginsDatabaseDown)
            alerts = [
                {"status": "firing", "labels": {"tenant_id": "t1", "alertname": "PraxisPostgreSQLDown", "owner": "database", "severity": "critical", "instance": "pg-1"}},
                {"status": "firing", "labels": {"tenant_id": "t1", "alertname": "PraxisPostgreSQLDown", "owner": "database", "severity": "critical", "instance": "pg-2"}},
                {"status": "firing", "labels": {"tenant_id": "t1", "alertname": "PraxisPluginsDatabaseDown", "owner": "plugins", "severity": "critical"}},
            ]
            delivered = disp.dispatch(alerts, now=now, repeat_interval=60.0, max_retries=3)
            self.assertEqual(delivered, 1)
            self.assertEqual(len(received), 1)
            self.assertEqual(len(received[0]["alerts"]), 2, "2 alerts in same group should be grouped into 1 delivery")
            self.assertEqual(disp.receipts[-1]["attempt"], 3, "should succeed on 3rd attempt after 2x 503")

            # 2. Within repeat_interval -> deduplicated (0 deliveries)
            self.assertEqual(disp.dispatch(alerts, now=now + 30.0, repeat_interval=60.0), 0)

            # 3. Past repeat_interval -> repeat notification sent
            self.assertEqual(disp.dispatch(alerts, now=now + 65.0, repeat_interval=60.0), 1)

            # 4. Tenant-scoped maintenance silence: silence t1, verify t2 STILL fires
            disp.add_silence("t1", "PraxisBlackboxEndpointDown", starts_at=now, ends_at=now + 300.0)
            tenant_alerts = [
                {"status": "firing", "labels": {"tenant_id": "t1", "alertname": "PraxisBlackboxEndpointDown", "owner": "infra", "severity": "critical"}},
                {"status": "firing", "labels": {"tenant_id": "t2", "alertname": "PraxisBlackboxEndpointDown", "owner": "infra", "severity": "critical"}},
            ]
            self.assertEqual(disp.dispatch(tenant_alerts, now=now + 70.0), 1)
            self.assertEqual(received[-1]["alerts"][0]["labels"]["tenant_id"], "t2")

            # 5. Resolution notification
            resolved = [
                {"status": "resolved", "labels": {"tenant_id": "t1", "alertname": "PraxisPostgreSQLDown", "owner": "database", "severity": "critical"}},
            ]
            self.assertEqual(disp.dispatch(resolved, now=now + 80.0), 1)
            self.assertEqual(received[-1]["status"], "resolved")
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
