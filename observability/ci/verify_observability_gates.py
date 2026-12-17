#!/usr/bin/env python3
"""Unified Observability CI Gate (P0-05).

Runs:
1. promtool test rules on local-rules.test.yaml
2. promtool test rules on praxis-monitoring/deploy/observability/prometheus/praxis-monitoring-rules.test.yaml
3. validate_alertmanager.py on local & enterprise (ha) profiles
4. Idempotent generate-dashboards.py check (byte-for-byte identical across 2 consecutive runs)
"""

from __future__ import annotations

import hashlib
import json
import pathlib
import subprocess
import sys

DEPLOY_ROOT = pathlib.Path(__file__).resolve().parents[2]
MONITORING_ROOT = DEPLOY_ROOT.parent / "praxis-monitoring"
PROM_IMAGE = "prom/prometheus@sha256:da69494562e9fa47571082e3f58f1441f39c5056095f374105ba71480a32245e"


def run(cmd: list[str], cwd: pathlib.Path = DEPLOY_ROOT) -> None:
    print(f"==> {' '.join(cmd)}")
    res = subprocess.run(cmd, cwd=cwd, text=True, capture_output=True)
    if res.returncode != 0:
        print(res.stdout)
        print(res.stderr, file=sys.stderr)
        raise SystemExit(res.returncode)
    if res.stdout.strip():
        print(res.stdout.strip())


def hash_dir(directory: pathlib.Path) -> dict[str, str]:
    hashes: dict[str, str] = {}
    for p in sorted(directory.glob("*.json")):
        hashes[p.name] = hashlib.sha256(p.read_bytes()).hexdigest()
    return hashes


def main() -> int:
    # 1. promtool test rules on local-rules.test.yaml
    run([
        "docker", "run", "--rm", "--entrypoint", "/bin/promtool",
        "-v", f"{DEPLOY_ROOT / 'observability/local'}:/rules:ro",
        PROM_IMAGE, "test", "rules", "/rules/local-rules.test.yaml",
    ])

    # 2. promtool test rules on praxis-monitoring-rules.test.yaml
    mon_rules_dir = MONITORING_ROOT / "deploy/observability/prometheus"
    if (mon_rules_dir / "praxis-monitoring-rules.test.yaml").exists():
        run([
            "docker", "run", "--rm", "--entrypoint", "/bin/promtool",
            "-v", f"{mon_rules_dir}:/rules:ro",
            PROM_IMAGE, "test", "rules", "/rules/praxis-monitoring-rules.test.yaml",
        ])

    # 2b. promtool test rules on p1-extended-rules.test.yaml
    run([
        "docker", "run", "--rm", "--entrypoint", "/bin/promtool",
        "-v", f"{DEPLOY_ROOT / 'observability/rules'}:/rules:ro",
        PROM_IMAGE, "test", "rules", "/rules/p1-extended-rules.test.yaml",
    ])

    # 3. Alertmanager & rule contract gates
    run([
        sys.executable, "observability/alerting/validate_alertmanager.py",
        "--config", "observability/local/alertmanager.yaml",
        "--rules", "observability/local/local-rules.yaml",
        "--profile", "local",
    ])
    run([
        sys.executable, "observability/alerting/validate_alertmanager.py",
        "--config", "observability/alerting/alertmanager.enterprise.yaml",
        "--rules", "observability/local/local-rules.yaml",
        "--rules", "observability/rules/p1-extended-rules.yaml",
        "--profile", "ha",
    ])
    run([sys.executable, "observability/ha/validate_ha_delivery.py", "helm/praxis-code/values-ha.yaml"])

    # 4. Idempotent dashboard generator check
    dash_dir = DEPLOY_ROOT / "observability/local/dashboards"
    gen = DEPLOY_ROOT / "observability/local/generate-dashboards.py"
    run([sys.executable, str(gen)])
    h1 = hash_dir(dash_dir)
    run([sys.executable, str(gen)])
    h2 = hash_dir(dash_dir)
    if not h1 or h1 != h2:
        print("FAIL: generate-dashboards.py is not idempotent!", file=sys.stderr)
        return 1

    print(json.dumps({
        "status": "ok",
        "dashboards_idempotent": len(h1),
        "gates": ["promtool_local", "promtool_monitoring", "alertmanager_local", "alertmanager_ha", "dashboards_idempotent"],
    }))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
