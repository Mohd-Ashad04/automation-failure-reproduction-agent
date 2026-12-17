"""Generate fixed AFRA-only browser failures and independent control observations."""

import argparse
import json
import re
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import Browser, Error, Route, expect, sync_playwright

ORIGIN = "http://afra.invalid"
BUTTON = '<button id="a">Go</button>'
CASES = tuple(f"P{i:02d}" for i in range(1, 9))


def trial(browser: Browser, case: str, faulty: bool) -> tuple[object, str]:
    context = browser.new_context(service_workers="block", accept_downloads=False, offline=True)
    page = context.new_page()
    page.set_default_timeout(4000)
    failure_events = []
    page.on("requestfailed", lambda request: failure_events.append(request.failure))
    unexpected = []

    def route(request: Route) -> None:
        url = request.request.url
        if url == ORIGIN + "/":
            request.fulfill(
                content_type="text/html", body='<link rel="icon" href="data:,"><main></main>'
            )
        elif url == ORIGIN + "/favicon.ico":
            request.fulfill(status=204)
        elif url == ORIGIN + "/x" and case in {"P05", "P07"}:
            if faulty:
                request.abort("connectionrefused")
            else:
                request.fulfill(content_type="text/plain", body="ready")
        else:
            unexpected.append(url)
            request.abort()

    try:
        context.route("**/*", route)
        page.goto(ORIGIN + "/")
        markup = BUTTON
        if faulty:
            markup = {
                "P01": '<button id="b">Go</button>',
                "P02": BUTTON.replace("<button", "<button hidden"),
                "P03": BUTTON * 2,
                "P04": BUTTON.replace("Go", "Wait"),
                "P08": BUTTON.replace("<button", "<button disabled"),
            }.get(case, BUTTON)
        page.locator("main").evaluate("(el, html) => el.innerHTML = html", markup)
        target = page.locator("#a")
        if faulty and case == "P06":
            page.close()
        # Read rendered state independently of the action/assertion that will fail.
        if case in {"P01", "P03"}:
            observed = target.count()
        elif case == "P02":
            observed = target.is_visible()
        elif case == "P04":
            observed = target.inner_text()
        elif case == "P08":
            observed = target.is_enabled()
        else:
            observed = page.is_closed()
        message = ""
        try:
            if case == "P04":
                expect(target).to_have_text("Go", timeout=4000)
            elif case == "P05":
                page.goto(ORIGIN + "/x")
            elif case == "P07":
                observed = page.evaluate("async () => (await fetch('/x')).text()")
            else:
                target.click()
        except (Error, AssertionError) as exc:
            # Keep Playwright diagnostics only. Drop SDK's assertion source traceback.
            message = re.sub(r"\x1b\[[0-9;]*m", "", str(exc)).split("Stack:")[0].strip()
        if case in {"P05", "P07"}:
            if faulty:
                observed = failure_events
            elif case == "P05":
                observed = page.locator("body").inner_text()
        if unexpected or bool(message) != faulty:
            raise RuntimeError(
                f"{case}: faulty={faulty}, unexpected requests={len(unexpected)}, action error={message[:1500]}"
            )
        return observed, message
    finally:
        context.close()


def report(message: str) -> dict:
    attempt = {"status": "failed", "errors": [{"message": message}] if message else []}
    return {
        "suites": [
            {
                "title": "sample",
                "specs": [
                    {
                        "title": "operation",
                        "file": "sample.spec",
                        "tests": [
                            {
                                "projectName": "chromium",
                                "status": "unexpected",
                                "results": [attempt],
                            }
                        ],
                    }
                ],
            }
        ]
    }


def generate(destination: Path) -> None:
    if destination.exists():
        raise ValueError("Choose a fresh capture directory")
    reports, witnesses = {}, {}
    with TemporaryDirectory() as scratch, sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, downloads_path=scratch, chromium_sandbox=True)
        try:
            for case in CASES:
                healthy, _ = trial(browser, case, False)
                injected, message = trial(browser, case, True)
                reports[case] = report(message)
                witnesses[case] = {"control": healthy, "fault": injected}
            metadata = {"playwright": version("playwright"), "chromium": browser.version}
        finally:
            browser.close()
    # A missing-error variant of the same verified assertion trial.
    reports["P09"] = report("")
    witnesses["P09"] = witnesses["P04"]
    destination.mkdir(parents=True, exist_ok=False)
    for name, value in (("reports", reports), ("witnesses", witnesses), ("versions", metadata)):
        (destination / (name + ".json")).write_text(
            json.dumps(value, indent=2) + "\n", encoding="utf-8"
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    generate(parser.parse_args().destination)
