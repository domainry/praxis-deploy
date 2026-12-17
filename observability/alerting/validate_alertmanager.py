#!/usr/bin/env python3
"""Enterprise Alertmanager & Alert Rule Release Gate (P0-02).

Validates:
- Dev/local profile stays silent by default (no accidental external webhooks unless opted in).
- Enterprise (single-host / ha) profiles BLOCK release when required Secret refs,
  TLS settings, platform-oncall infrastructure route, inhibit_rules, or runbook URLs
  are missing or contain placeholders.
- Every alert rule defines: impact, service, severity, first_query, recovery, runbook_url.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys
from typing import Any

try:
    import yaml  # type: ignore
except ImportError:  # pragma: no cover
    yaml = None

PLACEHOLDER_PATTERNS = (
    "<YOUR_",
    "REPLACE_WITH",
    "TODO",
    "example.com",
    "localhost",
    "127.0.0.1",
)

REQUIRED_RULE_LABELS = ("severity", "owner", "service")
REQUIRED_RULE_ANNOTATIONS = ("summary", "impact", "first_query", "recovery", "runbook_url")


def load_yaml(path: pathlib.Path) -> dict[str, Any]:
    raw = path.read_text(encoding="utf-8")
    if yaml is not None:
        doc = yaml.safe_load(raw)
        if not isinstance(doc, dict):
            raise ValueError(f"{path} did not parse as a YAML mapping")
        return doc
    raise RuntimeError("PyYAML is required for validate_alertmanager.py")


def has_placeholder(value: str) -> bool:
    upper = value.upper()
    return any(p.upper() in upper for p in PLACEHOLDER_PATTERNS)


def validate_alertmanager(
    am_doc: dict[str, Any],
    profile: str,
    manifest_path: pathlib.Path | None = None,
) -> list[str]:
    errors: list[str] = []
    allow_silent = profile == "local"
    required_receivers = ["console"] if profile == "local" else ["platform-oncall"]

    if manifest_path and manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        prof = manifest.get("profiles", {}).get(profile)
        if prof:
            allow_silent = bool(prof.get("allow_silent_receiver", allow_silent))
            required_receivers = list(prof.get("required_receivers", required_receivers))

    route = am_doc.get("route") or {}
    receivers = am_doc.get("receivers") or []
    inhibit_rules = am_doc.get("inhibit_rules") or []

    if not route or not route.get("receiver"):
        errors.append("alertmanager: missing top-level route.receiver")

    if not inhibit_rules:
        errors.append("alertmanager: inhibit_rules must define upstream->downstream suppression")

    # Verify infrastructure alerts route to platform-oncall
    infra_routed = False
    for sub in route.get("routes") or []:
        matchers = sub.get("matchers") or []
        if any('scope = "infrastructure"' in str(m) or "scope=\"infrastructure\"" in str(m) for m in matchers):
            if sub.get("receiver") == "platform-oncall":
                infra_routed = True
            else:
                errors.append("alertmanager: infrastructure route must target platform-oncall receiver")
    if not infra_routed:
        errors.append("alertmanager: missing route isolating scope=\"infrastructure\" to platform-oncall")

    rec_by_name = {r.get("name"): r for r in receivers if isinstance(r, dict) and r.get("name")}
    for req in required_receivers:
        if req not in rec_by_name:
            errors.append(f"alertmanager: required receiver {req!r} is missing")

    if not allow_silent:
        # Enterprise/production release gate: require external delivery, secret refs, TLS, no placeholders
        global_tls = ((am_doc.get("global") or {}).get("http_config") or {}).get("tls_config") or {}
        for req in required_receivers:
            rec = rec_by_name.get(req)
            if not rec:
                continue
            webhooks = rec.get("webhook_configs") or []
            emails = rec.get("email_configs") or []
            pds = rec.get("pagerduty_configs") or []
            slacks = rec.get("slack_configs") or []
            if not (webhooks or emails or pds or slacks):
                errors.append(f"alertmanager: production receiver {req!r} has no external delivery channel configured")
                continue
            for idx, wh in enumerate(webhooks):
                url = str(wh.get("url") or "")
                url_file = str(wh.get("url_file") or "")
                http_cfg = wh.get("http_config") or {}
                tls_cfg = http_cfg.get("tls_config") or global_tls
                if not url and not url_file:
                    errors.append(f"alertmanager: {req}.webhook_configs[{idx}] missing url or url_file")
                if url:
                    if not url.startswith("https://"):
                        errors.append(f"alertmanager: {req}.webhook_configs[{idx}] url must use https://")
                    if has_placeholder(url):
                        errors.append(f"alertmanager: {req}.webhook_configs[{idx}] url contains placeholder")
                if not (url_file or http_cfg.get("bearer_token_file") or http_cfg.get("authorization", {}).get("credentials_file")):
                    errors.append(f"alertmanager: {req}.webhook_configs[{idx}] must reference credentials via secret file")
                if not tls_cfg or tls_cfg.get("insecure_skip_verify") is True:
                    errors.append(f"alertmanager: {req}.webhook_configs[{idx}] requires verified TLS config")
                if wh.get("send_resolved") is not True:
                    errors.append(f"alertmanager: {req}.webhook_configs[{idx}] must enable send_resolved: true")
    else:
        # Local/dev profile: verify silent by default (no hardcoded external URLs)
        for name, rec in rec_by_name.items():
            for wh in rec.get("webhook_configs") or []:
                url = str(wh.get("url") or "")
                if url and not has_placeholder(url) and not url.startswith("http://127.0.0.1"):
                    errors.append(f"alertmanager: local dev receiver {name!r} should remain silent by default")

    return errors


def validate_rules(rule_paths: list[pathlib.Path], profile: str) -> list[str]:
    errors: list[str] = []
    for path in rule_paths:
        doc = load_yaml(path)
        for group in doc.get("groups") or []:
            for rule in group.get("rules") or []:
                alert_name = rule.get("alert")
                if not alert_name:
                    continue
                labels = rule.get("labels") or {}
                annotations = rule.get("annotations") or {}
                for req_label in REQUIRED_RULE_LABELS:
                    if not str(labels.get(req_label) or "").strip():
                        errors.append(f"rule {alert_name}: missing required label {req_label!r}")
                for req_ann in REQUIRED_RULE_ANNOTATIONS:
                    val = str(annotations.get(req_ann) or "").strip()
                    if not val:
                        errors.append(f"rule {alert_name}: missing required annotation {req_ann!r}")
                    elif req_ann == "runbook_url":
                        if not re.match(r"^https://[^\s]+$", val) or has_placeholder(val):
                            errors.append(f"rule {alert_name}: invalid or placeholder runbook_url {val!r}")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate Alertmanager and alert rules for release gate")
    parser.add_argument("--config", required=True, help="Path to alertmanager YAML")
    parser.add_argument("--rules", action="append", default=[], help="Path(s) to Prometheus alert rule YAML")
    parser.add_argument("--manifest", default="observability/manifests/profiles.json", help="Profiles manifest JSON")
    parser.add_argument("--profile", choices=["local", "single-host", "ha"], required=True)
    args = parser.parse_args()

    am_doc = load_yaml(pathlib.Path(args.config))
    manifest_path = pathlib.Path(args.manifest)
    errors = validate_alertmanager(am_doc, args.profile, manifest_path if manifest_path.exists() else None)
    if args.rules:
        errors.extend(validate_rules([pathlib.Path(p) for p in args.rules], args.profile))

    if errors:
        for e in errors:
            print(f"FAIL: {e}", file=sys.stderr)
        return 1
    print(json.dumps({"status": "ok", "profile": args.profile, "config": args.config, "rules_checked": len(args.rules)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
