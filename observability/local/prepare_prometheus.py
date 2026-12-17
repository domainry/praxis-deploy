"""Publish a complete, validated local Prometheus directory in one rename."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUTPUT = ROOT / ".local/observability"
RULE = "rules/praxis-monitoring-rules.yaml"
PROMTOOL = "prom/prometheus@sha256:da69494562e9fa47571082e3f58f1441f39c5056095f374105ba71480a32245e"


def inputs():
    rules = Path(os.environ.get("LOCAL_MONITORING_RULES",
        ROOT.parent / "praxis-monitoring/deploy/observability/prometheus" / Path(RULE).name))
    base = (HERE.parent / "prometheus/prometheus.yml").read_text()
    extra = (HERE / "prometheus-extra.yaml").read_text()
    reference = "  - /etc/prometheus/" + RULE
    if base.count(reference) != 1 or "job_name: prometheus" not in base or "job_name: alertmanager" not in extra:
        raise ValueError("Missing Prometheus jobs or rule reference")
    config = base.replace(reference, reference + "\n  - /etc/prometheus/rules/local.yaml")
    return {"prometheus.yml": config.rstrip() + "\n" + extra,
            RULE: rules.read_text(), "rules/local.yaml": (HERE / "local-rules.yaml").read_text()}


def validate(stage):
    # Credentials are provisioned only at container startup. Validate all
    # referenced rules separately because --syntax-only skips file access.
    tool = ["docker", "run", "--rm", "--network", "none", "--entrypoint", "/bin/promtool",
            "-v", f"{stage}:/etc/prometheus:ro", PROMTOOL, "check"]
    subprocess.run(tool + ["config", "--syntax-only", "/etc/prometheus/prometheus.yml"], check=True)
    subprocess.run(tool + ["rules", "/etc/prometheus/" + RULE,
                           "/etc/prometheus/rules/local.yaml"], check=True)


def verify_profile_manifest(files, profile_name="local"):
    manifest_path = HERE.parent / "manifests/profiles.json"
    if not manifest_path.exists():
        return
    profile = json.loads(manifest_path.read_text())["profiles"][profile_name]
    prom_text = files.get("prometheus.yml", "")
    found_jobs = set(re.findall(r"^\s*-\s+job_name:\s*([A-Za-z0-9_.-]+)", prom_text, re.M))
    missing_jobs = [j for j in profile.get("required_jobs", []) if j not in found_jobs]
    if missing_jobs:
        raise ValueError(f"Missing required jobs for profile '{profile_name}': {missing_jobs}")
    all_rules = "\n".join(v for k, v in files.items() if k.startswith("rules/"))
    found_groups = set(re.findall(r"^\s*-\s+name:\s*([A-Za-z0-9_.-]+)", all_rules, re.M))
    missing_groups = [g for g in profile.get("required_rule_groups", []) if g not in found_groups]
    if missing_groups:
        raise ValueError(f"Missing required rule groups for profile '{profile_name}': {missing_groups}")


def publish(files, output=OUTPUT):
    verify_profile_manifest(files, os.environ.get("PRAXIS_OBSERVABILITY_PROFILE", "local"))
    output.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix="prometheus-", dir=output))
    link = output / (stage.name + ".link")
    try:
        stage.chmod(0o755)
        (stage / "rules").mkdir(mode=0o755)
        (stage / "rules").chmod(0o755)
        sums = {}
        for name, text in files.items():
            required = r"^\s*- job_name:" if name == "prometheus.yml" else r"^\s*- alert:"
            if not re.search(required, text, re.M):
                raise ValueError(f"Missing jobs or alerts in {name}")
            path = stage / name
            path.write_text(text)
            path.chmod(0o444)
            sums[name] = hashlib.sha256(text.encode()).hexdigest()
        validate(stage)
        subprocess.run(["go", "build", "-trimpath", "-ldflags=-s -w", "-o", str(stage / "guard"),
                        str(HERE / "prometheus-guard/main.go")],
                       env=dict(os.environ, GOOS="linux", CGO_ENABLED="0", GOWORK="off"), check=True)
        (stage / "guard").chmod(0o555)
        manifest = stage / "checksums.json"
        manifest.write_text(json.dumps(sums))
        manifest.chmod(0o444)
        link.symlink_to(stage.name)
        link.replace(output / "prometheus")
    except Exception:
        link.unlink(missing_ok=True)
        shutil.rmtree(stage)
        raise


if __name__ == "__main__":
    publish(inputs())
