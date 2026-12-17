"""Prepare the single-tenant local stack. Run from the deployment checkout."""
from pathlib import Path
import json, os, secrets, subprocess
root = Path(__file__).resolve().parents[2]
out = root / '.local/observability'
registry = out/'registry'
registry.mkdir(parents=True, exist_ok=True)
# A small native Linux binary avoids reloading the full macOS bind-mounted service for each probe.
subprocess.run(['go','build','-trimpath','-ldflags=-s -w','-o',str(out/'ready'),str(root/'observability/local/probe/main.go')],
               env=dict(os.environ,GOOS='linux',CGO_ENABLED='0',GOWORK='off'),check=True)
(out/'prometheus.yml').write_text((root/'observability/prometheus/prometheus.yml').read_text().rstrip()+'\n'+(root/'observability/local/prometheus-extra.yaml').read_text())
source=Path(os.environ.get('LOCAL_EDGE_CONFIG',root/'edge/Caddyfile')).read_text()
snippet=(root/'observability/local/edge.caddy').read_text()
(out/'Caddyfile').write_text(source.replace(':31800 {',':31800 {\n'+snippet,1))
rules = Path(os.environ.get("LOCAL_MONITORING_RULES",root.parent/'praxis-monitoring/deploy/observability/prometheus/praxis-monitoring-rules.yaml'))
(out/'rules.yaml').write_bytes(rules.read_bytes())
os.umask(0o077)
profile = {'tenant_id':'tenant-default'}
for key, extra in [('alerts', {'endpoint':'http://127.0.0.1:9093','network_scope':'loopback_development'}),
                   ('prometheus',{'endpoint':'http://127.0.0.1:9090','network_scope':'loopback_development',
                    'jobs':{n:('otel-collector' if n=='collector' else n) for n in ['prometheus','collector','alertmanager','loki','tempo','grafana']}}),
                   ('grafana',{'public_base_url':'http://127.0.0.1:3300','organization_id':1,'tempo_datasource_uid':'praxis_tempo','loki_datasource_uid':'praxis_loki'})]:
    cfg = {'tenants':[{**profile, **extra}]}
    if key=='prometheus': cfg['freshness_seconds']=90
    if key=='grafana': cfg['maximum_window_seconds']=21600
    (registry/(key+'.json')).write_text(json.dumps(cfg))
env = out/'grafana.env'
if not env.exists():
    pwd=secrets.token_hex(24)
    credentials=os.environ['LOCAL_GRAFANA_PASSWORD']
    if not credentials or '\n' in credentials: raise ValueError('Invalid local Grafana password')
    sql=f"CREATE ROLE praxis_grafana LOGIN PASSWORD '{pwd}';\nCREATE DATABASE praxis_grafana OWNER praxis_grafana;\n"
    subprocess.run(['docker','exec','-i',os.environ['LOCAL_POSTGRES_CONTAINER'],'psql','-X','-v','ON_ERROR_STOP=1','-U','praxis_admin','-d','postgres'],input=sql,text=True,check=True)
    env.write_text(f"GF_DATABASE_PASSWORD={pwd}\nGF_SECURITY_ADMIN_USER=grafana-local-bootstrap\nGF_SECURITY_ADMIN_PASSWORD={credentials}\n")

clients = out/'clients.json'
if not clients.exists():
    clients.write_text(json.dumps({"grafana":{
        "secret":secrets.token_hex(32),
        "redirect_uri":"http://127.0.0.1:3300/login/generic_oauth",
        "tenant":"tenant-default","permission":"monitoring.expert_link.read"
    }},indent=2))
secret=json.loads(clients.read_text())["grafana"]["secret"]
if not secret.isalnum() or len(secret)<32:
    raise ValueError("Invalid Grafana OAuth client secret")
lines=[line for line in env.read_text().splitlines() if not line.startswith('GF_AUTH_GENERIC_OAUTH_CLIENT_SECRET=')]
env.write_text("\n".join(lines)+f"\nGF_AUTH_GENERIC_OAUTH_CLIENT_SECRET={secret}\n")

scrape = out/'node-scrape.token'
if not scrape.exists():
    scrape.write_text(secrets.token_hex(32))
