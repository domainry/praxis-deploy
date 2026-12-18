#!/usr/bin/env python3
"""Lightweight real HTTP synthetic probe for Praxis Console observations.

Executes real requests against Console & Identity via Edge (login shell HTML,
Bearer login, module catalog, module asset load) and reports the true outcome
for each of the 5 Console monitoring signals to POST /api/console/observations.
"""
import http.cookiejar
import json
import os
import re
import sys
import urllib.error
import urllib.request

CONTRACT_VERSION = "praxis-console-observation-event-v1"


def main() -> int:
    base_url = os.environ.get("CONSOLE_PROBE_BASE_URL", "http://127.0.0.1:31800").rstrip("/")
    login = os.environ.get("LOCAL_CONSOLE_PROBE_LOGIN", "").strip()
    password = os.environ.get("LOCAL_CONSOLE_PROBE_PASSWORD", "").strip()
    if not login or not password:
        print("Missing LOCAL_CONSOLE_PROBE_LOGIN or LOCAL_CONSOLE_PROBE_PASSWORD", file=sys.stderr)
        return 1

    outcomes: dict[str, bool] = {}

    # 1. Check page availability (GET / HTML) and login_shell (shell JS bundle HTTP 200)
    shell_html = ""
    try:
        shell_req = urllib.request.Request(
            f"{base_url}/",
            headers={"Accept": "text/html,application/xhtml+xml"},
        )
        with urllib.request.urlopen(shell_req, timeout=10) as r:
            shell_html = r.read().decode("utf-8", errors="replace")
            outcomes["page_availability"] = r.status == 200 and "<html" in shell_html.lower()
    except Exception:
        outcomes["page_availability"] = False

    shell_js_match = re.search(r'<script[^>]+src="(/assets/[^"]+)"', shell_html)
    if outcomes["page_availability"] and shell_js_match:
        try:
            with urllib.request.urlopen(f"{base_url}{shell_js_match.group(1)}", timeout=10) as r:
                outcomes["login_shell"] = r.status == 200 and len(r.read(256)) > 0
        except Exception:
            outcomes["login_shell"] = False
    else:
        outcomes["login_shell"] = False

    # 2. Check real login (identity dependency)
    cj = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
    access_token = ""
    try:
        req = urllib.request.Request(
            f"{base_url}/api/auth/login",
            data=json.dumps({"login": login, "password": password}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with opener.open(req, timeout=10) as r:
            payload = json.loads(r.read() or b"{}")
            access_token = (
                payload.get("access_token")
                or (payload.get("session") or {}).get("access_token")
                or ""
            ).strip()
            outcomes["identity_dependency"] = r.status == 200 and bool(access_token)
    except Exception:
        outcomes["identity_dependency"] = False

    if not access_token:
        print(f"Console probe failed at login: outcomes={outcomes}", file=sys.stderr)
        return 1

    try:
        # 3. Check module catalog (no Cookie header, Bearer only)
        catalog_doc = None
        try:
            req = urllib.request.Request(
                f"{base_url}/api/console/modules",
                headers={"Authorization": f"Bearer {access_token}"},
            )
            with urllib.request.urlopen(req, timeout=10) as r:
                catalog_doc = json.loads(r.read() or b"{}")
                outcomes["module_catalog"] = r.status == 200 and bool(catalog_doc)
        except Exception:
            outcomes["module_catalog"] = False

        # 4. Check a real remote module frontend_entry asset from /api/console/modules (no shell fallback)
        asset_path = ""
        if isinstance(catalog_doc, dict):
            modules = catalog_doc.get("modules") or catalog_doc.get("items") or []
            if isinstance(modules, list):
                for m in modules:
                    if isinstance(m, dict):
                        for key in ("frontend_entry", "entry_url", "entryUrl", "asset_url", "assetUrl", "script_url"):
                            val = m.get(key)
                            if isinstance(val, str) and val.startswith("/"):
                                asset_path = val
                                break
                    if asset_path:
                        break

        if asset_path:
            try:
                req = urllib.request.Request(
                    f"{base_url}{asset_path}",
                    headers={"Authorization": f"Bearer {access_token}"},
                )
                with urllib.request.urlopen(req, timeout=10) as r:
                    body = r.read(256)
                    outcomes["module_asset_load"] = r.status == 200 and len(body) > 0
            except Exception:
                outcomes["module_asset_load"] = False
        else:
            outcomes["module_asset_load"] = False

        # 5. Report all 5 true outcomes to POST /api/console/observations (Bearer only, NO Cookie)
        for kind, ok in outcomes.items():
            body = json.dumps(
                {
                    "contract_version": CONTRACT_VERSION,
                    "kind": kind,
                    "outcome": "succeeded" if ok else "failed",
                }
            ).encode("utf-8")
            obs_req = urllib.request.Request(
                f"{base_url}/api/console/observations",
                data=body,
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "Content-Type": "application/json",
                },
                method="POST",
            )
            with urllib.request.urlopen(obs_req, timeout=10) as r:
                if r.status not in (200, 204):
                    raise RuntimeError(f"observation {kind} returned HTTP {r.status}")
    finally:
        csrf = ""
        for c in cj:
            if "csrf" in c.name.lower() and c.value:
                csrf = c.value
                break
        logout_headers = {
            "Content-Type": "application/json",
            "Origin": base_url,
            "X-Domainry-Product-Surface": "business_workspace",
            "Authorization": f"Bearer {access_token}",
        }
        if csrf:
            logout_headers["X-CSRF-Token"] = csrf
        try:
            lreq = urllib.request.Request(
                f"{base_url}/api/auth/logout",
                data=b"{}",
                headers=logout_headers,
                method="POST",
            )
            opener.open(lreq, timeout=10).close()
        except Exception:
            pass

    failed = [k for k, v in outcomes.items() if not v]
    if failed:
        print(f"Console synthetic probe failed signals: {failed}", file=sys.stderr)
        return 1
    print(f"Console synthetic probe passed (5/5 signals reported): {sorted(outcomes.keys())}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
