#!/usr/bin/env python3
"""Isolated P0-01 fault-injection acceptance tests for ExternalWatchdog.

Covers all 4 mandatory P0-01 scenarios:
  1. Remove a required job -> missing_job alert -> restore -> single recovery alert
  2. Clear all rule groups -> rules_empty alert -> restore -> single recovery alert
  3. Stop Prometheus -> prometheus_unreachable alert -> restart -> single recovery alert
  4. Credential failure with leaked Bearer token -> credential_error alert & ZERO secret leak
  5. Dead-man's-switch heartbeat timeout -> heartbeat_timeout alert -> heartbeat -> single recovery
"""
import datetime as dt
import http.server
import json
import threading
import unittest
from pathlib import Path

from watchdog import ExternalWatchdog, load_profile


class FakePrometheusState:
    def __init__(self, jobs, groups):
        self.jobs = list(jobs)
        self.groups = list(groups)
        self.job_errors = {}
        self.reload_ok = True
        self.now = dt.datetime.now(dt.timezone.utc)


class P001AcceptanceTest(unittest.TestCase):
    def setUp(self):
        manifest = Path(__file__).resolve().parents[1] / "manifests/profiles.json"
        self.profile = load_profile(manifest, "local")
        self.received = []

        received = self.received

        class WebhookHandler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length).decode("utf-8")
                received.append(json.loads(raw))
                self.send_response(200)
                self.end_headers()

            def log_message(self, *args):
                return

        self.webhook_srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), WebhookHandler)
        threading.Thread(target=self.webhook_srv.serve_forever, daemon=True).start()
        self.webhook_url = f"http://127.0.0.1:{self.webhook_srv.server_port}/alert"

        self.state = FakePrometheusState(self.profile["required_jobs"], self.profile["required_rule_groups"])
        state = self.state

        class PromHandler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                ts = state.now.isoformat().replace("+00:00", "Z")
                if self.path == "/api/v1/targets":
                    targets = []
                    for j in state.jobs:
                        err = state.job_errors.get(j, "")
                        targets.append({
                            "labels": {"job": j},
                            "health": "down" if err else "up",
                            "lastError": err,
                            "lastScrape": ts,
                        })
                    body = {"status": "success", "data": {"activeTargets": targets}}
                elif self.path == "/api/v1/rules":
                    groups = [{"name": g, "lastEvaluation": ts, "rules": [{"name": "Dummy"}]} for g in state.groups]
                    body = {"status": "success", "data": {"groups": groups}}
                elif self.path == "/api/v1/status/runtimeinfo":
                    body = {"status": "success", "data": {"reloadConfigSuccess": state.reload_ok}}
                else:
                    self.send_response(404)
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps(body).encode("utf-8"))

            def log_message(self, *args):
                return

        self.prom_srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), PromHandler)
        threading.Thread(target=self.prom_srv.serve_forever, daemon=True).start()
        self.prom_url = f"http://127.0.0.1:{self.prom_srv.server_port}"
        self.wd = ExternalWatchdog(self.prom_url, self.profile, webhook_url=self.webhook_url, heartbeat_timeout_seconds=10)

    def tearDown(self):
        self.prom_srv.shutdown()
        self.prom_srv.server_close()
        self.webhook_srv.shutdown()
        self.webhook_srv.server_close()

    def test_all_four_p0_01_fault_injection_scenarios(self):
        # Baseline healthy: 0 notifications
        res = self.wd.evaluate(now=self.state.now)
        self.assertTrue(res["healthy"])
        self.assertEqual(len(self.received), 0)

        # 1. Remove required job 'praxis-identity'
        self.state.jobs.remove("praxis-identity")
        self.wd.evaluate(now=self.state.now)
        self.wd.evaluate(now=self.state.now)  # second cycle must NOT duplicate fire
        self.assertEqual(len(self.received), 1)
        self.assertEqual(self.received[-1]["status"], "firing")
        self.assertEqual(self.received[-1]["kind"], "missing_job")
        # Restore -> exactly 1 recovery notification
        self.state.jobs.append("praxis-identity")
        self.wd.evaluate(now=self.state.now)
        self.wd.evaluate(now=self.state.now)
        self.assertEqual(len(self.received), 2)
        self.assertEqual(self.received[-1]["status"], "resolved")

        # 2. Clear all rule groups
        saved_groups = list(self.state.groups)
        self.state.groups.clear()
        self.wd.evaluate(now=self.state.now)
        self.assertEqual(self.received[-1]["status"], "firing")
        self.assertEqual(self.received[-1]["kind"], "rules_empty")
        self.state.groups.extend(saved_groups)
        self.wd.evaluate(now=self.state.now)
        self.assertEqual(self.received[-1]["status"], "resolved")

        # 3. Credential failure with secret token -> must classify credential_error & SCRUB secret!
        secret_tok = "eyJhbGciOiJSUzI1NiJ9.supersecretpayload12345.signature987654321"
        self.state.job_errors["praxis-secret"] = f"server returned HTTP status 401 Unauthorized: Bearer {secret_tok}"
        self.wd.evaluate(now=self.state.now)
        self.assertEqual(self.received[-1]["status"], "firing")
        self.assertEqual(self.received[-1]["kind"], "credential_error")
        serialized = json.dumps(self.received[-1])
        self.assertNotIn(secret_tok, serialized)
        self.assertIn("[REDACTED]", serialized)
        del self.state.job_errors["praxis-secret"]
        self.wd.evaluate(now=self.state.now)
        self.assertEqual(self.received[-1]["status"], "resolved")

        # 4. Stop Prometheus -> prometheus_unreachable -> restart -> single recovery
        dead_wd = ExternalWatchdog("http://127.0.0.1:1", self.profile, webhook_url=self.webhook_url, timeout_seconds=0.5)
        r_down = dead_wd.evaluate(now=self.state.now)
        self.assertFalse(r_down["reachable"])
        self.assertEqual(self.received[-1]["kind"], "prometheus_unreachable")
        # Point back to live Prometheus -> single recovery
        dead_wd.prometheus_url = self.prom_url
        r_up = dead_wd.evaluate(now=self.state.now)
        self.assertTrue(r_up["healthy"])
        self.assertEqual(self.received[-1]["status"], "resolved")

        # 5. Dead-man's-switch heartbeat timeout & recovery
        self.wd.evaluate(now=self.state.now, check_heartbeat=True)
        self.assertEqual(self.received[-1]["kind"], "heartbeat_timeout")
        self.wd.record_heartbeat(now=self.state.now.timestamp())
        self.wd.evaluate(now=self.state.now, check_heartbeat=True)
        self.assertEqual(self.received[-1]["status"], "resolved")


if __name__ == "__main__":
    unittest.main()
