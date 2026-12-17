#!/usr/bin/env python3
"""Out-of-band external watchdog running outside Prometheus's failure domain (P0-01).

Periodically inspects Prometheus /api/v1/targets, /api/v1/rules, and /api/v1/status/runtimeinfo
against the deployment profile manifest, tracks dead-man's-switch heartbeats, scrubs secrets,
and sends deduplicated fault and single-shot recovery notifications to an external webhook.
"""
from __future__ import annotations

import datetime as dt
import http.server
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

SECRET_PATTERNS = [
    re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._~+/=-]+"),
    re.compile(r"(?i)(token|password|secret|apikey|api_key|authorization)(\s*[:=]\s*)([^\s,;\"']+)"),
    re.compile(r"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"),
    re.compile(r"(?i)sk-[A-Za-z0-9_-]{12,}"),
]


def scrub_secrets(text: str) -> str:
    cleaned = text or ""
    cleaned = SECRET_PATTERNS[0].sub(r"\1[REDACTED]", cleaned)
    cleaned = SECRET_PATTERNS[1].sub(r"\1\2[REDACTED]", cleaned)
    cleaned = SECRET_PATTERNS[2].sub("[REDACTED_JWT]", cleaned)
    cleaned = SECRET_PATTERNS[3].sub("[REDACTED_KEY]", cleaned)
    return cleaned


def parse_rfc3339(raw: str) -> dt.datetime | None:
    if not raw or raw.startswith("0001-01-01"):
        return None
    s = raw.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    # Truncate nanoseconds to microseconds for Python fromisoformat
    m = re.match(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(\.\d+)?([+-]\d{2}:\d{2})$", s)
    if m:
        frac = (m.group(2) or "")[:7]
        s = m.group(1) + frac + m.group(3)
    try:
        return dt.datetime.fromisoformat(s)
    except ValueError:
        return None


def classify_target_error(last_error: str) -> str:
    low = (last_error or "").lower()
    if any(tok in low for tok in ("401", "403", "unauthorized", "forbidden", "credential", "token", "no such file")):
        return "credential_error"
    return "scrape_failed"


class ExternalWatchdog:
    def __init__(
        self,
        prometheus_url: str,
        profile: dict[str, Any],
        webhook_url: str = "",
        heartbeat_timeout_seconds: float = 120.0,
        timeout_seconds: float = 5.0,
    ) -> None:
        self.prometheus_url = prometheus_url.rstrip("/")
        self.profile = profile
        self.webhook_url = webhook_url.strip()
        self.heartbeat_timeout_seconds = heartbeat_timeout_seconds
        self.timeout_seconds = timeout_seconds
        self._lock = threading.Lock()
        self._active_faults: dict[str, dict[str, Any]] = {}
        self._last_heartbeat_at: float | None = None
        self.last_success_at: str | None = None
        self.last_check_result: dict[str, Any] = {}

    def record_heartbeat(self, now: float | None = None) -> None:
        with self._lock:
            self._last_heartbeat_at = time.time() if now is None else now

    def _get_json(self, path: str) -> dict[str, Any]:
        req = urllib.request.Request(self.prometheus_url + path, headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=self.timeout_seconds) as resp:
            if resp.status != 200:
                raise RuntimeError(f"HTTP {resp.status}")
            return json.loads(resp.read().decode("utf-8"))

    def evaluate(self, now: dt.datetime | None = None, check_heartbeat: bool = False) -> dict[str, Any]:
        now = now or dt.datetime.now(dt.timezone.utc)
        max_stale = float(self.profile.get("max_stale_seconds", 90))
        required_jobs = list(self.profile.get("required_jobs", []))
        required_groups = list(self.profile.get("required_rule_groups", []))
        faults: dict[str, dict[str, Any]] = {}

        if check_heartbeat:
            with self._lock:
                hb = self._last_heartbeat_at
            if hb is None or (now.timestamp() - hb) > self.heartbeat_timeout_seconds:
                faults["heartbeat:timeout"] = {
                    "kind": "heartbeat_timeout",
                    "severity": "critical",
                    "summary": "Monitoring dead-man's-switch heartbeat timed out",
                    "detail": f"No heartbeat received within {self.heartbeat_timeout_seconds}s",
                }

        try:
            targets_resp = self._get_json("/api/v1/targets")
            rules_resp = self._get_json("/api/v1/rules")
            runtime_resp = self._get_json("/api/v1/status/runtimeinfo")
        except Exception as exc:
            faults["prometheus:unreachable"] = {
                "kind": "prometheus_unreachable",
                "severity": "critical",
                "summary": "Prometheus API is unreachable from external watchdog",
                "detail": scrub_secrets(str(exc)),
            }
            return self._reconcile(faults, now, reachable=False)

        rt_data = runtime_resp.get("data", {})
        if rt_data.get("reloadConfigSuccess") is False:
            faults["prometheus:config_reload_failed"] = {
                "kind": "config_reload_failed",
                "severity": "critical",
                "summary": "Prometheus last config reload failed",
                "detail": "reloadConfigSuccess=false",
            }

        # Group active targets by job
        active_targets = targets_resp.get("data", {}).get("activeTargets", [])
        by_job: dict[str, list[dict[str, Any]]] = {}
        for t in active_targets:
            job = (t.get("labels") or {}).get("job", "")
            if job:
                by_job.setdefault(job, []).append(t)

        for job in required_jobs:
            job_targets = by_job.get(job, [])
            if not job_targets:
                faults[f"job:{job}"] = {
                    "kind": "missing_job",
                    "job": job,
                    "severity": "critical",
                    "summary": f"Required Prometheus job '{job}' is missing",
                    "detail": "Job not found in /api/v1/targets",
                }
                continue
            unhealthy = [t for t in job_targets if t.get("health") != "up"]
            if unhealthy:
                err_text = scrub_secrets(str(unhealthy[0].get("lastError", "")))
                kind = classify_target_error(err_text)
                faults[f"job:{job}"] = {
                    "kind": kind,
                    "job": job,
                    "severity": "critical",
                    "summary": f"Prometheus job '{job}' failed ({kind})",
                    "detail": err_text or f"health={unhealthy[0].get('health')}",
                }
                continue
            # Check freshness of lastScrape
            stale = False
            for t in job_targets:
                ls = parse_rfc3339(str(t.get("lastScrape", "")))
                if ls is None or (now - ls).total_seconds() > max_stale:
                    stale = True
                    break
            if stale:
                faults[f"job:{job}"] = {
                    "kind": "stale",
                    "job": job,
                    "severity": "warning",
                    "summary": f"Prometheus job '{job}' scrape is stale",
                    "detail": f"lastScrape older than {int(max_stale)}s",
                }

        # Check rules & evaluation freshness
        groups = rules_resp.get("data", {}).get("groups", [])
        if not groups:
            faults["rules:empty"] = {
                "kind": "rules_empty",
                "severity": "critical",
                "summary": "Prometheus has zero loaded rule groups",
                "detail": "All alerting and recording rules are missing",
            }
        else:
            by_group = {g.get("name", ""): g for g in groups}
            for gname in required_groups:
                grp = by_group.get(gname)
                if not grp or not grp.get("rules"):
                    faults[f"rule_group:{gname}"] = {
                        "kind": "missing_rule_group",
                        "group": gname,
                        "severity": "critical",
                        "summary": f"Required rule group '{gname}' is missing or empty",
                        "detail": "Group absent in /api/v1/rules",
                    }
                    continue
                le = parse_rfc3339(str(grp.get("lastEvaluation", "")))
                if le is not None and (now - le).total_seconds() > max_stale:
                    faults[f"rule_group:{gname}"] = {
                        "kind": "rule_group_stale",
                        "group": gname,
                        "severity": "warning",
                        "summary": f"Rule group '{gname}' evaluation is stale",
                        "detail": f"lastEvaluation older than {int(max_stale)}s",
                    }

        return self._reconcile(faults, now, reachable=True)

    def _reconcile(self, current_faults: dict[str, dict[str, Any]], now: dt.datetime, reachable: bool) -> dict[str, Any]:
        notifications: list[dict[str, Any]] = []
        with self._lock:
            # Fire newly appearing or changed-kind faults
            for key, fault in current_faults.items():
                prev = self._active_faults.get(key)
                if prev is None or prev.get("kind") != fault.get("kind"):
                    notifications.append({
                        "status": "firing",
                        "fault_key": key,
                        "observed_at": now.isoformat(),
                        **fault,
                    })
            # Resolve faults that disappeared (send exactly once!)
            for key, prev in list(self._active_faults.items()):
                if key not in current_faults:
                    notifications.append({
                        "status": "resolved",
                        "fault_key": key,
                        "observed_at": now.isoformat(),
                        "kind": prev.get("kind"),
                        "severity": prev.get("severity"),
                        "summary": f"Resolved: {prev.get('summary', key)}",
                        "detail": "Signal returned to healthy state",
                    })
            self._active_faults = dict(current_faults)
            if reachable and not current_faults:
                self.last_success_at = now.isoformat()
            result = {
                "checked_at": now.isoformat(),
                "reachable": reachable,
                "healthy": reachable and len(current_faults) == 0,
                "last_success_at": self.last_success_at,
                "active_faults": current_faults,
                "notifications_sent": len(notifications),
            }
            self.last_check_result = result

        for note in notifications:
            self._deliver(note)
        return result

    def _deliver(self, payload: dict[str, Any]) -> None:
        if not self.webhook_url:
            return
        safe_body = scrub_secrets(json.dumps(payload, ensure_ascii=False)).encode("utf-8")
        req = urllib.request.Request(
            self.webhook_url,
            data=safe_body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_seconds):
                pass
        except Exception:
            # Never crash watchdog loop on transient webhook failure
            pass


def load_profile(manifest_path: Path, profile_name: str) -> dict[str, Any]:
    doc = json.loads(manifest_path.read_text())
    return doc["profiles"][profile_name]


def main() -> None:
    manifest = Path(os.environ.get("PRAXIS_OBSERVABILITY_MANIFEST", Path(__file__).resolve().parents[1] / "manifests/profiles.json"))
    profile_name = os.environ.get("PRAXIS_OBSERVABILITY_PROFILE", "local")
    prom_url = os.environ.get("PRAXIS_WATCHDOG_PROMETHEUS_URL", "http://prometheus:9090")
    webhook_url = os.environ.get("PRAXIS_WATCHDOG_WEBHOOK_URL", "")
    interval = float(os.environ.get("PRAXIS_WATCHDOG_INTERVAL_SECONDS", "30"))
    listen_port = int(os.environ.get("PRAXIS_WATCHDOG_PORT", "9199"))

    wd = ExternalWatchdog(prom_url, load_profile(manifest, profile_name), webhook_url=webhook_url)

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            if self.path == "/heartbeat":
                wd.record_heartbeat()
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"status":"ok"}')
                return
            self.send_response(404)
            self.end_headers()

        def do_GET(self) -> None:
            if self.path in ("/healthz", "/status"):
                body = json.dumps(wd.last_check_result, ensure_ascii=False).encode("utf-8")
                self.send_response(200 if wd.last_check_result.get("healthy") else 503)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(404)
            self.end_headers()

        def log_message(self, format: str, *args: Any) -> None:
            return

    server = http.server.ThreadingHTTPServer(("0.0.0.0", listen_port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    while True:
        wd.evaluate()
        time.sleep(interval)


if __name__ == "__main__":
    main()
