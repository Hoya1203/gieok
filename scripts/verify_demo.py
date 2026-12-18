"""End-to-end check of the Gieok demo in a real browser.

It starts the app (unless --url points at a running one), walks all three sessions
with the same clicks a judge would make, moves the what-if sliders, opens a decision
trace, asks the memory a question, and fails if the console logs an error.

    python scripts/verify_demo.py                 # start the server itself
    python scripts/verify_demo.py --url http://localhost:8000

Needs: pip install -r requirements-dev.txt  &&  playwright install chromium
Exit code 0 means: three plans rendered, memory stayed consistent, no console error.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SHOTS = ROOT / "browser"


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def wait_for(url: str, seconds: float = 30.0) -> None:
    deadline = time.time() + seconds
    while time.time() < deadline:
        try:
            urllib.request.urlopen(url, timeout=1)
            return
        except Exception:
            time.sleep(0.25)
    raise SystemExit(f"server did not answer at {url}")


def output_path() -> Path:
    workspace = ROOT.parents[2]
    if (workspace / "downloads").is_dir():
        return workspace / "downloads" / "contextcon-gieok-demo.png"
    return ROOT / "downloads" / "contextcon-gieok-demo.png"


def shoot(page, name: str, selector: str | None = None) -> Path:
    SHOTS.mkdir(exist_ok=True)
    if selector:
        page.eval_on_selector(selector, "el => el.scrollIntoView({block:'start'})")
        page.evaluate("document.querySelector('#transcript').scrollBy(0,-20)")
    page.wait_for_timeout(350)
    path = SHOTS / f"verify-{name}.png"
    page.screenshot(path=str(path))
    return path


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", help="verify an already running server instead of starting one")
    ap.add_argument("--keep-assets", action="store_true", help="keep intermediate screenshots")
    args = ap.parse_args()

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("playwright is not installed: pip install -r requirements-dev.txt", file=sys.stderr)
        return 2

    proc = None
    base = args.url.rstrip("/") if args.url else None
    if base is None:
        port = free_port()
        base = f"http://127.0.0.1:{port}"
        proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "server.app:app", "--host", "127.0.0.1", "--port", str(port)],
            cwd=ROOT,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    failures: list[str] = []
    console_errors: list[str] = []
    page_errors: list[str] = []
    failed_requests: list[str] = []

    try:
        wait_for(f"{base}/api/health")
        # a clean slate, so the run is repeatable
        req = urllib.request.Request(f"{base}/api/demo/reset", method="POST")
        urllib.request.urlopen(req, timeout=5).read()

        with sync_playwright() as p:
            # Playwright's headless shell needs libnspr4, which this container lacks;
            # the full Chromium build ships every dependency, so point at it when set.
            launch_kwargs: dict[str, object] = {}
            chrome = os.getenv("GIE0K_CHROME", "")
            if chrome and Path(chrome).exists():
                launch_kwargs["executable_path"] = chrome
            browser = p.chromium.launch(**launch_kwargs)
            page = browser.new_page(viewport={"width": 1600, "height": 1120}, device_scale_factor=2)
            page.on(
                "console",
                lambda m: console_errors.append(f"{m.type}: {m.text}")
                if m.type in ("error", "warning")
                else None,
            )
            page.on("pageerror", lambda e: page_errors.append(str(e)))
            page.on("requestfailed", lambda r: failed_requests.append(r.url))

            page.goto(f"{base}/", wait_until="networkidle")
            page.wait_for_selector("#next-btn")
            if "one memory" not in page.inner_text("#stage-title"):
                failures.append("intro headline missing")
            shoot(page, "01-intro")

            # Session 1
            page.click("#next-btn")
            page.wait_for_selector("[data-plan-version='v1']", timeout=8000)
            if not page.is_visible("text=Plan v1"):
                failures.append("plan v1 not rendered")
            if page.inner_text("#mem-active") != "8":
                failures.append("session 1 should hold 8 facts")
            shoot(page, "02-session1", "[data-plan-version='v1']")

            # Session 2
            page.click("#next-btn")
            page.wait_for_selector("[data-plan-version='v2']", timeout=8000)
            if not page.is_visible("[data-diff]"):
                failures.append("plan diff missing in session 2")
            if page.is_visible("text=caught") is False and "ISA" not in page.inner_text(".transcript"):
                failures.append("critic breach not shown")
            if page.inner_text("#mem-active") != "11":
                failures.append(f"session 2 should hold 11 active facts, saw {page.inner_text('#mem-active')}")
            page.eval_on_selector("[data-diff]", "el => el.scrollIntoView({block:'start'})")
            page.evaluate("document.querySelector('#transcript').scrollBy(0,-20)")
            # the memory panel reads top-down, so start it at the first fact
            page.evaluate("document.querySelector('#memory-list').scrollTop = 0")
            page.wait_for_timeout(400)
            hero = output_path()
            hero.parent.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(hero))
            shoot(page, "03-session2-plan", "[data-plan-version='v2']")

            # Session 3
            page.click("#next-btn")
            page.wait_for_selector("[data-plan-version='v3']", timeout=8000)
            if not page.is_visible(".slider-grid"):
                failures.append("what-if sliders missing")
            shoot(page, "04-session3", ".slider-grid")

            # sliders recompute through the API
            before = page.inner_text("#whatif-readout")
            page.fill("input[aria-label='Rate step in percentage points']", "2")
            page.dispatch_event("input[aria-label='Rate step in percentage points']", "input")
            page.wait_for_timeout(700)
            after = page.inner_text("#whatif-readout")
            if before == after:
                failures.append("what-if readout did not change with the rate slider")
            if "88,506" not in after:
                failures.append("2.00pp step should cost 88,506 a month")
            if "+2.00pp absorbed" not in page.inner_text("[data-plan-version='v3']"):
                failures.append("plan v3 headline did not follow the slider")
            if "3,100,000" not in page.inner_text("[data-plan-version='v3']"):
                failures.append("plan v3 total should stay at free cash")
            shoot(page, "05-session3-2pp", ".slider-grid")

            # decision trace
            page.click("text=open JSON")
            page.wait_for_timeout(500)
            trace_text = page.inner_text("#trace-body")
            if "trace_id" not in trace_text:
                failures.append("trace dialog did not load a trace")
            shoot(page, "06-trace")
            page.click("#trace-close")

            # memory recall through chat
            page.fill("#composer-input", "what do you remember about the wedding fund?")
            page.click(".btn-send")
            page.wait_for_selector(".recall-hit", timeout=5000)
            if "wedding" not in page.inner_text(".recall-hits").lower():
                failures.append("recall did not return the wedding constraint")
            shoot(page, "07-recall", ".recall-hits")

            # reset
            page.once("dialog", lambda d: d.accept())
            page.click("#reset-btn")
            page.wait_for_timeout(600)
            if page.inner_text("#mem-active") != "0":
                failures.append("reset did not clear memory")

            browser.close()
    finally:
        if proc is not None:
            proc.send_signal(signal.SIGTERM)
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()

    report = {
        "base": base,
        "hero_screenshot": str(output_path()),
        "console_errors": console_errors,
        "page_errors": page_errors,
        "failed_requests": failed_requests,
        "failures": failures,
    }
    print(json.dumps(report, indent=2))
    if console_errors or page_errors or failed_requests or failures:
        print("\nVERIFY: FAILED", file=sys.stderr)
        return 1
    if not args.keep_assets:
        for path in SHOTS.glob("verify-*.png"):
            path.unlink(missing_ok=True)
    print("\nVERIFY: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
