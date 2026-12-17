"""Publish signed frontend bundles to the local Console acceptance stack."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time
from urllib.request import urlopen

DEPLOY = Path(__file__).resolve().parents[1]
BASE = DEPLOY / ".local/console-acceptance"
CONSOLE = DEPLOY.parent / "praxis-console"
KEYS = Path("/tmp/praxis-v014-e2e/identity")
ORIGIN = "http://127.0.0.1:31800"
FILES = ("app.tar", "catalog.json", "catalog.sig")
SPECIAL = {"praxis-llm-guard": "crates/praxis-llm-guard/assets",
           "praxis-plugins": "backend/internal/governance/assets"}


def modules(folder):
    result = json.loads((folder / "catalog.json").read_bytes())["modules"]
    if not result:
        raise ValueError("empty catalog")
    return result


def stage(owner, stage_dir):
    if not re.fullmatch(r"praxis-[a-z0-9-]+", owner):
        raise ValueError(owner)
    assets = DEPLOY.parent / owner / SPECIAL.get(owner, "backend/internal/httpapi/frontendmodule/assets")
    descriptor = json.loads((assets / "module.json").read_bytes())
    entry = descriptor["frontend_entry"]
    if descriptor["owner_service"] != owner or not entry.endswith(".js"):
        raise ValueError(f"invalid source descriptor for {owner}")
    data = (assets / Path(entry).name).read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if digest != descriptor["content_digest_sha256"]:
        raise ValueError(f"{owner}: build output does not match descriptor")
    folder = stage_dir / owner
    folder.mkdir()
    script = folder / f"sha256-{digest}.js"
    script.write_bytes(data)
    descriptor["frontend_entry"] = entry.rsplit("/", 1)[0] + "/" + script.name
    manifest = folder / "module.json"
    manifest.write_text(json.dumps(descriptor, ensure_ascii=False))
    return manifest, script


def verify(catalog):
    for module in catalog:
        path = module["frontend_entry"]
        digest = module["content_digest_sha256"]
        if not path.startswith("/praxis/modules/") or not path.endswith(f"/sha256-{digest}.js"):
            raise ValueError(f"unversioned content: {path}")
        with urlopen(ORIGIN + path, timeout=8) as response:
            if (response.status != 200 or response.url != ORIGIN + path or
                    response.headers.get_content_type() not in ("text/javascript", "application/javascript") or
                    hashlib.sha256(response.read()).hexdigest() != digest):
                raise ValueError(f"gateway did not serve signed JavaScript: {path}")
    print(f"Verified {len(catalog)} modules via {ORIGIN}", flush=True)


def prepare(work):
    release = work / "release"
    args = ["go", "run", "./cmd/module-catalog-sign", "-revision", f"local-{time.time_ns()}",
            "-private-key", KEYS / "console-module-catalog-signing.key",
            "-trusted-public-key", KEYS / "console-module-catalog-signing.pub",
            "-out-directory", release]
    for current in modules(BASE):
        manifest, script = stage(current["owner_service"], work)
        args.extend(["-descriptor", manifest, "-module", script])
    subprocess.run(args, cwd=CONSOLE / "backend", env=dict(os.environ, GOWORK="off"), check=True)
    dist = CONSOLE / "frontend/dist"
    if not (dist / "index.html").is_file():
        raise ValueError("build Console frontend first")
    subprocess.run(["tar", "-cf", release / "app.tar",
                    *sorted(str(f.relative_to(dist)) for f in dist.rglob("*") if f.is_file())],
                   cwd=dist, env=dict(os.environ, COPYFILE_DISABLE="1"), check=True)
    catalog = modules(release)
    for module in catalog:
        path = module["frontend_entry"]
        dest = BASE / "ux-static" / path.lstrip("/")
        if not dest.resolve().is_relative_to((BASE / "ux-static/praxis/modules").resolve()):
            raise ValueError(path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        source = work / module["owner_service"] / dest.name
        if not dest.exists() or dest.read_bytes() != source.read_bytes():
            source.chmod(0o644)
            source.replace(dest)
    # Do not touch any active bind mount until the gateway serves the entire new catalog.
    verify(catalog)
    return release


def restart():
    subprocess.run([BASE / "dc", "up", "-d", "--no-deps", "--pull", "never",
                    "--force-recreate", "--wait", "--wait-timeout", "75", "console"], check=True)


def verify_running():
    # A restarted container may still have the previous bind-mounted files.
    container = subprocess.check_output([BASE / "dc", "ps", "-q", "console"], text=True).strip()
    if not container:
        raise RuntimeError("Console is not running")
    with tempfile.TemporaryDirectory() as temp:
        for name in FILES:
            path = "/app/frontend/source-owned-app.tar" if name == "app.tar" else f"/run/config/praxis-console/{name}"
            actual = Path(temp) / name
            subprocess.run(["docker", "cp", f"{container}:{path}", actual], check=True)
            if actual.read_bytes() != (BASE / name).read_bytes():
                raise RuntimeError(f"Console mount does not match release: {name}")
    verify(modules(BASE))


def publish(work, deploy):
    release = prepare(work)
    for name in FILES:
        shutil.copy2(BASE / name, work / name)
        (release / name).chmod(0o644)
    try:
        for name in FILES:
            (release / name).replace(BASE / name)
        if deploy:
            restart()
            verify_running()
    except BaseException:
        for name in FILES:
            (work / name).replace(BASE / name)
        if deploy:
            restart()
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["package", "deploy", "verify"], default="deploy", nargs="?")
    action = parser.parse_args().action
    with (BASE / ".publish.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if action == "verify":
            verify_running()
        else:
            with tempfile.TemporaryDirectory(dir=BASE) as work:
                publish(Path(work), action == "deploy")


if __name__ == "__main__":
    main()
