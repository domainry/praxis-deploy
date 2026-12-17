"""Run one real loopback Console journey. The browser owns all observations."""
import os
import sys
import time
import argparse
import fcntl
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright

ORIGIN = "http://localhost:31800"
EXPECTED = {"login_shell", "identity_dependency", "module_catalog", "module_asset_load", "page_availability"}


def check(login, password):
    outcomes = {}
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(locale="en-US", service_workers="block")
        origin = urlsplit(ORIGIN)

        def local_only(route):
            url = urlsplit(route.request.url)
            if (url.scheme, url.netloc) == (origin.scheme, origin.netloc):
                route.continue_()
            else:
                route.abort()

        page.route("**/*", local_only)
        page.set_default_timeout(15000)

        def observe(response):
            if response.url == ORIGIN + "/api/console/observations" and response.request.method == "POST":
                event = response.request.post_data_json
                kind = event.get("kind")
                if kind in EXPECTED:
                    outcomes[kind] = outcomes.get(kind, True) and response.ok and event.get("outcome") == "succeeded"

        page.on("response", observe)
        try:
            page.goto(ORIGIN, wait_until="domcontentloaded")
            account = page.locator('input[autocomplete="username"]')
            account.wait_for()
            if page.url.split("/", 3)[:3] != ORIGIN.split("/"):
                raise RuntimeError("unexpected login origin")
            account.fill(login)
            page.locator('input[autocomplete="current-password"]').fill(password)
            page.locator('button[type="submit"]').click()
            page.locator(".account-trigger").wait_for()
            page.locator(".source-module-mount:not(.is-pending)").first.wait_for()
            for _ in range(150):
                if EXPECTED == outcomes.keys():
                    break
                page.wait_for_timeout(100)
        finally:
            try:
                trigger = page.locator(".account-trigger")
                if trigger.is_visible():
                    trigger.click()
                    with page.expect_response(ORIGIN + "/api/auth/logout") as logout:
                        page.locator("#account-popover .is-danger").click()
                    if not logout.value.ok:
                        raise RuntimeError("Console logout failed")
            finally:
                browser.close()
    if set(outcomes) != EXPECTED or not all(outcomes.values()):
        print("Missing", sorted(EXPECTED - outcomes.keys()), "Failed", sorted(k for k in outcomes if not outcomes[k]), file=sys.stderr)
        raise RuntimeError("missing or failed Console observations")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--watch", action="store_true", help="repeat every three minutes")
    args = parser.parse_args()
    login = os.environ.pop("LOCAL_CONSOLE_PROBE_LOGIN")
    password = os.environ.pop("LOCAL_CONSOLE_PROBE_PASSWORD")
    local = Path(__file__).resolve().parents[2] / ".local/observability"
    local.mkdir(parents=True, exist_ok=True)
    with (local / "console-journey.pid").open("a+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        lock.truncate(0)
        lock.write(str(os.getpid()))
        lock.flush()
        while True:
            # Stop on failure to avoid repeated login attempts with a revoked credential.
            check(login, password)
            print(time.strftime("%F %T"), "Console journey passed (5 browser signals)", flush=True)
            if not args.watch:
                break
            time.sleep(180)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print("Console journey failed:", type(error).__name__, file=sys.stderr)
        sys.exit(1)
