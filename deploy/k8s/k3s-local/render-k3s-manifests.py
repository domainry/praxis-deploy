#!/usr/bin/env python3
"""Render local k3s manifests for Praxis + Observability stack from local snapshot."""
import json
import os
import subprocess
import yaml

OUT_DIR = "/Users/tiger/Projects/praxis-deploy/deploy/k8s/k3s-local/manifests"
os.makedirs(OUT_DIR, exist_ok=True)

snap = json.load(open("/tmp/praxis-v014-snapshot.json"))
for extra in ("praxis-v014-prometheus-scrape-credentials-1", "praxis-v014-monitoring-loopback-1"):
    if extra not in snap:
        info = json.loads(subprocess.check_output(["docker", "inspect", extra]))[0]
        snap[extra] = {
            "Image": info["Config"]["Image"],
            "Entrypoint": info["Config"].get("Entrypoint"),
            "Cmd": info["Config"].get("Cmd"),
            "User": info["Config"].get("User"),
            "Env": info["Config"].get("Env"),
            "Mounts": [
                {
                    "Type": m["Type"],
                    "Source": m.get("Source"),
                    "Name": m.get("Name"),
                    "Destination": m["Destination"],
                    "RW": m.get("RW", True),
                }
                for m in (info.get("Mounts") or [])
            ],
        }

IMAGE_MAP = {
    "caddy@sha256:003a97808e781aa9f7e75cc2f43d34d461099031faf5e20faefb9f61126836f0": "praxis-edge:k3s",
    "prom/alertmanager@sha256:4e3d029e69c7f61dd53a2b31a3dc427a2b81736cffca185c0854075e07969e36": "praxis-alertmanager:k3s",
    "ghcr.io/domainry/praxis-git-broker:0.1.4@sha256:4d32559fdc2f36573b1e3a890229c6392423731126566c8937c3c364e65326af": "praxis-git-broker:k3s",
}

def remap_host_path(src: str):
    if not src:
        return None
    s = src.replace("/host_mnt", "")
    if s.startswith("/Users/tiger/Projects/praxis-deploy"):
        return s.replace("/Users/tiger/Projects/praxis-deploy", "/praxis-deploy", 1)
    if s.startswith("/private/tmp/praxis-v014-e2e"):
        return s
    if s.startswith("/tmp/praxis-v014-e2e"):
        return "/private" + s
    return None

def parse_env(env_list):
    out = []
    for e in env_list or []:
        if "=" in e:
            k, v = e.split("=", 1)
            if k in ("PATH", "HOME", "HOSTNAME"):
                continue
            out.append({"name": k, "value": v})
    return out

def parse_user(u):
    if not u:
        return None
    parts = u.split(":")
    try:
        uid = int(parts[0])
        sc = {"runAsUser": uid}
        if len(parts) > 1:
            sc["runAsGroup"] = int(parts[1])
        return sc
    except ValueError:
        return None

def build_container(cname, spec, extra_volumes, shared_vols=None):
    shared_vols = shared_vols or {}
    img = IMAGE_MAP.get(spec["Image"], spec["Image"])
    c = {
        "name": cname,
        "image": img,
        "imagePullPolicy": "IfNotPresent",
        "env": parse_env(spec.get("Env")),
        "volumeMounts": [],
    }
    if spec.get("Entrypoint"):
        c["command"] = spec["Entrypoint"]
    if spec.get("Cmd"):
        c["args"] = spec["Cmd"]
    sc = parse_user(spec.get("User"))
    if sc:
        c["securityContext"] = sc

    for idx, m in enumerate(spec.get("Mounts") or []):
        dest = m["Destination"]
        if dest in shared_vols:
            vname = shared_vols[dest]
            c["volumeMounts"].append({"name": vname, "mountPath": dest, "readOnly": not m.get("RW", True)})
            continue
        if m["Type"] == "bind":
            hp = remap_host_path(m.get("Source"))
            secret_keys = {
                "praxis-secret.key",
                "praxis-llm-guard.key",
                "guard-admission-signing.key",
                "praxis-monitoring.key",
                "praxis-prometheus-scraper.key",
            }
            base = os.path.basename(hp) if hp else ""
            if base in secret_keys:
                # Mount via initContainer-populated 0600 owned emptyDir (keys-0600)
                c["volumeMounts"].append({"name": "keys-0600", "mountPath": dest, "subPath": base, "readOnly": True})
            elif not hp:
                vname = f"{cname}-ed-{idx}"
                extra_volumes.append({"name": vname, "emptyDir": {}})
                c["volumeMounts"].append({"name": vname, "mountPath": dest})
            else:
                vname = f"{cname}-hp-{idx}"
                extra_volumes.append({"name": vname, "hostPath": {"path": hp}})
                c["volumeMounts"].append({"name": vname, "mountPath": dest, "readOnly": not m.get("RW", True)})
        elif m["Type"] == "volume":
            vol_map = {
                "praxis-v014_oauth-clients": ("/private/tmp/praxis-v014-e2e/oauth-clients", True),
            }
            if m.get("Name") in vol_map:
                hp, ro = vol_map[m["Name"]]
                vname = f"{cname}-state-{idx}"
                extra_volumes.append({"name": vname, "hostPath": {"path": hp}})
                c["volumeMounts"].append({"name": vname, "mountPath": dest, "readOnly": ro})
            else:
                vname = f"{cname}-vol-{idx}"
                stateful_services = {"prometheus", "loki", "tempo", "alertmanager", "grafana", "node", "dind", "postgres", "s3"}
                if cname == "dind":
                    safe_dest = dest.strip("/").replace("/", "-") or f"vol-{idx}"
                    extra_volumes.append({
                        "name": vname,
                        "hostPath": {
                            "path": f"/var/lib/praxis-k3s-data/dind/{safe_dest}",
                            "type": "DirectoryOrCreate",
                        },
                    })
                elif cname in stateful_services:
                    safe_dest = dest.strip("/").replace("/", "-") or f"vol-{idx}"
                    extra_volumes.append({
                        "name": vname,
                        "hostPath": {
                            "path": f"/praxis-deploy/.local/k3s-data/{cname}/{safe_dest}",
                            "type": "DirectoryOrCreate",
                        },
                    })
                else:
                    extra_volumes.append({"name": vname, "emptyDir": {}})
                c["volumeMounts"].append({"name": vname, "mountPath": dest})
    return c

def make_deploy_and_svc(name, containers, volumes, ports, svc_type="ClusterIP", fs_group=None, extra_init_cmd="", extra_init_mounts=None):
    uses_keys = any(vm["name"] == "keys-0600" for c in containers for vm in c.get("volumeMounts", []))
    pod_spec = {"enableServiceLinks": False, "containers": containers, "volumes": volumes}
    if uses_keys or extra_init_cmd:
        uid = fs_group if fs_group is not None else 10001
        init_mounts = list(extra_init_mounts or [])
        cmds = []
        if uses_keys:
            volumes.append({"name": "keys-raw", "secret": {"secretName": "praxis-workload-keys", "defaultMode": 0o400}})
            volumes.append({"name": "keys-0600", "emptyDir": {"medium": "Memory"}})
            init_mounts += [
                {"name": "keys-raw", "mountPath": "/raw", "readOnly": True},
                {"name": "keys-0600", "mountPath": "/out"},
            ]
            cmds.append(f"cp /raw/* /out/ && chown {uid}:{uid} /out/* && chmod 0600 /out/*")
        if extra_init_cmd:
            cmds.append(extra_init_cmd)
        pod_spec["initContainers"] = [
            {
                "name": "init-perms",
                "image": "caddy:2-alpine",
                "imagePullPolicy": "IfNotPresent",
                "command": ["sh", "-c", " && ".join(cmds)],
                "securityContext": {"runAsUser": 0},
                "volumeMounts": init_mounts,
            }
        ]
    if fs_group is not None:
        pod_spec["securityContext"] = {"fsGroup": fs_group}
    deploy = {
        "apiVersion": "apps/v1",
        "kind": "Deployment",
        "metadata": {"name": name, "namespace": "praxis", "labels": {"app": name}},
        "spec": {
            "replicas": 1,
            "selector": {"matchLabels": {"app": name}},
            "template": {
                "metadata": {"labels": {"app": name}},
                "spec": pod_spec,
            },
        },
    }
    docs = [deploy]
    if ports:
        svc_ports = []
        for p in ports:
            if isinstance(p, tuple):
                svc_ports.append({"name": f"p{p[0]}", "port": p[0], "targetPort": p[1]})
            else:
                svc_ports.append({"name": f"p{p}", "port": p, "targetPort": p})
        svc = {
            "apiVersion": "v1",
            "kind": "Service",
            "metadata": {"name": name, "namespace": "praxis", "labels": {"app": name}},
            "spec": {
                "type": svc_type,
                "selector": {"app": name},
                "ports": svc_ports,
            },
        }
        docs.append(svc)
    return docs

# 00-namespace.yaml
with open(os.path.join(OUT_DIR, "00-namespace.yaml"), "w") as f:
    yaml.safe_dump({"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": "praxis"}}, f, sort_keys=False)

# 01-data.yaml (postgres + s3)
data_docs = []
pg_vols = []
pg_c = build_container("postgres", snap["praxis-v014-postgres-1"], pg_vols)
# Mount the pg_dumpall file directly for fast restore
pg_vols.append({"name": "pg-dump", "hostPath": {"path": "/tmp/praxis-v014-pg-dumpall.sql"}})
pg_c["volumeMounts"].append({"name": "pg-dump", "mountPath": "/tmp/praxis-v014-pg-dumpall.sql", "readOnly": True})
data_docs += make_deploy_and_svc("postgres", [pg_c], pg_vols, [5432])

s3_vols = []
s3_c = build_container("s3", snap["praxis-s3"], s3_vols)
data_docs += make_deploy_and_svc("s3", [s3_c], s3_vols, [9000, 9001])

with open(os.path.join(OUT_DIR, "01-data.yaml"), "w") as f:
    yaml.safe_dump_all(data_docs, f, sort_keys=False)

# 02-observability.yaml
obs_docs = []
for svc_name, snap_key, ports, svc_type, fsg in [
    ("loki", "praxis-v014-loki-1", [3100], "LoadBalancer", 10001),
    ("tempo", "praxis-v014-tempo-1", [3200, 4317, 4318], "LoadBalancer", 10001),
    ("otel-collector", "praxis-v014-otel-collector-1", [4317, 4318, 8888], "ClusterIP", 10001),
    ("alertmanager", "praxis-v014-alertmanager-1", [9093], "LoadBalancer", 65534),
    ("grafana", "praxis-v014-grafana-1", [(3300, 3000)], "LoadBalancer", 472),
]:
    vols = []
    c = build_container(svc_name, snap[snap_key], vols)
    if svc_name == "grafana":
        vols.append({"name": "grafana-dashboards-cfg", "hostPath": {"path": "/praxis-deploy/observability/local/dashboards.yaml"}})
        vols.append({"name": "grafana-dashboards-dir", "hostPath": {"path": "/praxis-deploy/observability/local/dashboards"}})
        c["volumeMounts"].append({"name": "grafana-dashboards-cfg", "mountPath": "/etc/grafana/provisioning/dashboards/local.yaml", "readOnly": True})
        c["volumeMounts"].append({"name": "grafana-dashboards-dir", "mountPath": "/etc/grafana/provisioning/dashboards/praxis", "readOnly": True})
    obs_docs += make_deploy_and_svc(svc_name, [c], vols, ports, svc_type=svc_type, fs_group=fsg)

# Prometheus + prometheus-scrape-credentials sidecar sharing /run/praxis-scrapes <-> /run/secrets/praxis-prometheus-scrapes
prom_vols = [{"name": "scrape-creds", "emptyDir": {"medium": "Memory"}}]
prom_c = build_container("prometheus", snap["praxis-v014-prometheus-1"], prom_vols, shared_vols={"/run/secrets/praxis-prometheus-scrapes": "scrape-creds"})
creds_c = build_container("scrape-credentials", snap["praxis-v014-prometheus-scrape-credentials-1"], prom_vols, shared_vols={"/run/praxis-scrapes": "scrape-creds"})
obs_docs += make_deploy_and_svc(
    "prometheus", [prom_c, creds_c], prom_vols, [9090], svc_type="LoadBalancer", fs_group=10001,
    extra_init_cmd="chown 10001:10001 /scrapes && chmod 0700 /scrapes",
    extra_init_mounts=[{"name": "scrape-creds", "mountPath": "/scrapes"}],
)

# K3s-native Alloy DaemonSet reading CRI pod logs from /var/log/pods
alloy_cfg = r"""logging {
  level = "info"
}

discovery.kubernetes "pods" {
  role = "pod"
  namespaces {
    names = ["praxis"]
  }
}

discovery.relabel "praxis_pods" {
  targets = discovery.kubernetes.pods.targets

  rule {
    source_labels = ["__meta_kubernetes_pod_name"]
    regex         = "alloy.*|praxis-runtime-.*"
    action        = "drop"
  }

  rule {
    source_labels = ["__meta_kubernetes_pod_label_app"]
    target_label  = "service_name"
  }

  rule {
    source_labels = ["__meta_kubernetes_pod_label_app"]
    regex         = "(console|control|identity|monitoring|secret|usage|model|guard|git-broker|plugins|edge|node|assistant|speech-inference|loki|tempo|prometheus|grafana|alertmanager|otel-collector|postgres|s3)"
    replacement   = "praxis-$1"
    target_label  = "service_name"
  }

  rule {
    source_labels = ["__meta_kubernetes_pod_label_app"]
    regex         = "model"
    replacement   = "praxis-llm-gateway"
    target_label  = "service_name"
  }

  rule {
    source_labels = ["__meta_kubernetes_pod_label_app"]
    regex         = "usage"
    replacement   = "praxis-llm-usage"
    target_label  = "service_name"
  }

  rule {
    source_labels = ["__meta_kubernetes_pod_label_app"]
    regex         = "guard"
    replacement   = "praxis-llm-guard"
    target_label  = "service_name"
  }

  rule {
    source_labels = ["__meta_kubernetes_pod_container_name"]
    regex         = "relay"
    replacement   = "praxis-relay"
    target_label  = "service_name"
  }

  rule {
    source_labels = ["__meta_kubernetes_pod_uid", "__meta_kubernetes_pod_container_name"]
    separator     = "/"
    replacement   = "/var/log/pods/*$1/*.log"
    target_label  = "__path__"
  }

  rule {
    replacement  = "k3s"
    target_label = "env"
  }
}

local.file_match "praxis_logs" {
  path_targets = discovery.relabel.praxis_pods.output
}

loki.source.file "praxis_cri" {
  targets    = local.file_match.praxis_logs.targets
  forward_to = [loki.process.praxis_pipeline.receiver]
}

loki.process "praxis_pipeline" {
  stage.cri {}

  stage.json {
    expressions = {
      level       = "level",
      http_status = "http_status",
      status      = "status",
      source      = "source",
    }
  }

  stage.template {
    source   = "priority"
    template = "{{ $lvl := upper (default \"\" .level) }}{{ $hs := printf \"%v\" (default \"\" .http_status) }}{{ $st := printf \"%v\" (default \"\" .status) }}{{ if or (eq $lvl \"ERROR\") (eq $lvl \"WARN\") (eq $lvl \"WARNING\") (eq $lvl \"FATAL\") (eq $lvl \"PANIC\") (hasPrefix \"4\" $hs) (hasPrefix \"5\" $hs) (hasPrefix \"4\" $st) (hasPrefix \"5\" $st) }}critical{{ else }}standard{{ end }}"
  }

  stage.labels {
    values = {
      priority = "",
      level    = "",
    }
  }

  forward_to = [
    loki.process.critical_filter.receiver,
    loki.process.standard_filter.receiver,
  ]
}

loki.process "critical_filter" {
  stage.match {
    selector = "{priority!=\"critical\"}"
    action   = "drop"
  }
  forward_to = [loki.write.critical_loki.receiver]
}

loki.process "standard_filter" {
  stage.match {
    selector = "{priority=\"critical\"}"
    action   = "drop"
  }
  stage.limit {
    rate          = 100
    burst         = 200
    by_label_name = "service_name"
    drop          = true
  }
  forward_to = [loki.write.standard_loki.receiver]
}

loki.write "critical_loki" {
  endpoint {
    url = "http://loki:3100/loki/api/v1/push"
  }
}

loki.write "standard_loki" {
  endpoint {
    url = "http://loki:3100/loki/api/v1/push"
  }
}
"""

obs_docs += [
    {"apiVersion": "v1", "kind": "ServiceAccount", "metadata": {"name": "alloy", "namespace": "praxis"}},
    {
        "apiVersion": "rbac.authorization.k8s.io/v1",
        "kind": "ClusterRole",
        "metadata": {"name": "praxis-alloy"},
        "rules": [{"apiGroups": [""], "resources": ["pods", "namespaces", "nodes"], "verbs": ["get", "list", "watch"]}],
    },
    {
        "apiVersion": "rbac.authorization.k8s.io/v1",
        "kind": "ClusterRoleBinding",
        "metadata": {"name": "praxis-alloy"},
        "roleRef": {"apiGroup": "rbac.authorization.k8s.io", "kind": "ClusterRole", "name": "praxis-alloy"},
        "subjects": [{"kind": "ServiceAccount", "name": "alloy", "namespace": "praxis"}],
    },
    {
        "apiVersion": "v1",
        "kind": "ConfigMap",
        "metadata": {"name": "alloy-config", "namespace": "praxis"},
        "data": {"config.alloy": alloy_cfg},
    },
    {
        "apiVersion": "apps/v1",
        "kind": "DaemonSet",
        "metadata": {"name": "alloy", "namespace": "praxis", "labels": {"app": "alloy"}},
        "spec": {
            "selector": {"matchLabels": {"app": "alloy"}},
            "template": {
                "metadata": {"labels": {"app": "alloy"}},
                "spec": {
                    "serviceAccountName": "alloy",
                    "containers": [
                        {
                            "name": "alloy",
                            "image": "grafana/alloy:v1.5.1",
                            "imagePullPolicy": "IfNotPresent",
                            "args": [
                                "run",
                                "/etc/alloy/config.alloy",
                                "--server.http.listen-addr=0.0.0.0:12345",
                                "--storage.path=/var/lib/alloy/data",
                            ],
                            "securityContext": {"runAsUser": 0},
                            "volumeMounts": [
                                {"name": "cfg", "mountPath": "/etc/alloy"},
                                {"name": "varlog", "mountPath": "/var/log/pods", "readOnly": True},
                                {"name": "data", "mountPath": "/var/lib/alloy/data"},
                            ],
                        }
                    ],
                    "volumes": [
                        {"name": "cfg", "configMap": {"name": "alloy-config"}},
                        {"name": "varlog", "hostPath": {"path": "/var/log/pods"}},
                        {"name": "data", "hostPath": {"path": "/private/tmp/praxis-v014-e2e/k3s-state/alloy-data"}},
                    ],
                },
            },
        },
    },
    {
        "apiVersion": "v1",
        "kind": "Service",
        "metadata": {"name": "alloy", "namespace": "praxis"},
        "spec": {
            "selector": {"app": "alloy"},
            "ports": [{"name": "http", "port": 12345, "targetPort": 12345}],
        },
    },
]

with open(os.path.join(OUT_DIR, "02-observability.yaml"), "w") as f:
    yaml.safe_dump_all(obs_docs, f, sort_keys=False)

# 03-praxis-services.yaml
svc_docs = []
for svc_name, snap_key, ports, svc_type, fsg in [
    ("identity", "praxis-identity-development", [31810], "ClusterIP", 10007),
    ("control", "praxis-v014-control-1", [31900], "ClusterIP", 10002),
    ("console", "praxis-v014-console-1", [31800], "ClusterIP", 10001),
    ("usage", "praxis-v014-usage-1", [31941], "ClusterIP", 10001),
    ("model", "praxis-model-development", [31940], "ClusterIP", 10001),
    ("git-broker", "praxis-git-broker-development", [31950], "ClusterIP", 65532),
    ("plugins", "praxis-v014-plugins-1", [31950], "ClusterIP", 10007),
    ("edge", "praxis-v014-edge-1", [31800], "LoadBalancer", 10001),
]:
    vols = []
    c = build_container(svc_name, snap[snap_key], vols)
    svc_docs += make_deploy_and_svc(svc_name, [c], vols, ports, svc_type=svc_type, fs_group=fsg)

# Secret with 0700 data dir + 0600 envelope/idempotency keys
sec_vols = [
    {"name": "secret-data", "emptyDir": {}},
    {"name": "secret-seed", "hostPath": {"path": "/private/tmp/praxis-v014-e2e/k3s-state/secret-data"}},
]
sec_c = build_container("secret", snap["praxis-v014-secret-1"], sec_vols, shared_vols={"/var/lib/praxis-secret": "secret-data"})
svc_docs += make_deploy_and_svc(
    "secret", [sec_c], sec_vols, [31942], svc_type="ClusterIP", fs_group=10001,
    extra_init_cmd="cp -a /seed/. /data/ && chown -R 10001:10001 /data && chmod 0700 /data && chmod 0600 /data/*.key",
    extra_init_mounts=[
        {"name": "secret-seed", "mountPath": "/seed", "readOnly": True},
        {"name": "secret-data", "mountPath": "/data"},
    ],
)

# Guard with 0700 data dir + admission-public-keys
grd_vols = [
    {"name": "guard-data", "emptyDir": {}},
    {"name": "guard-seed", "hostPath": {"path": "/private/tmp/praxis-v014-e2e/k3s-state/guard-data"}},
]
grd_c = build_container("guard", snap["praxis-v014-guard-1"], grd_vols, shared_vols={"/var/lib/praxis-llm-guard": "guard-data"})
svc_docs += make_deploy_and_svc(
    "guard", [grd_c], grd_vols, [31930], svc_type="ClusterIP", fs_group=10001,
    extra_init_cmd="cp -a /seed/. /data/ && chown -R 10001:10001 /data && chmod -R u+rwX,go-rwx /data",
    extra_init_mounts=[
        {"name": "guard-seed", "mountPath": "/seed", "readOnly": True},
        {"name": "guard-data", "mountPath": "/data"},
    ],
)

# Monitoring + monitoring-loopback sidecar in the SAME pod with 0700 data & registry dirs
mon_vols = [
    {"name": "mon-data", "emptyDir": {}},
    {"name": "mon-reg", "emptyDir": {}},
    {"name": "mon-reg-seed", "hostPath": {"path": "/private/tmp/praxis-v014-e2e/k3s-state/monitoring-registry"}},
]
mon_c = build_container("monitoring", snap["praxis-v014-monitoring-1"], mon_vols, shared_vols={"/var/lib/praxis-monitoring": "mon-data", "/registry": "mon-reg"})
lb_c = build_container("monitoring-loopback", snap["praxis-v014-monitoring-loopback-1"], mon_vols)
svc_docs += make_deploy_and_svc(
    "monitoring", [mon_c, lb_c], mon_vols, [31951], svc_type="ClusterIP", fs_group=10001,
    extra_init_cmd="chown 10001:10001 /data && chmod 0700 /data && cp -a /reg-seed/. /reg/ && chown -R 10001:10001 /reg && chmod 0700 /reg && chmod 0600 /reg/*.json",
    extra_init_mounts=[
        {"name": "mon-data", "mountPath": "/data"},
        {"name": "mon-reg", "mountPath": "/reg"},
        {"name": "mon-reg-seed", "mountPath": "/reg-seed", "readOnly": True},
    ],
)

with open(os.path.join(OUT_DIR, "03-praxis-services.yaml"), "w") as f:
    yaml.safe_dump_all(svc_docs, f, sort_keys=False)

print("GENERATED K3S MANIFESTS IN", OUT_DIR)
