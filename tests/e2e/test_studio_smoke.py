#!/usr/bin/env python3
"""Lightweight headless Playwright smoke test for OpenViking Web Studio core routes.

Verifies zero blank screens, zero uncaught page errors, and zero 5xx API failures
across core Studio pages against a running local OpenViking server.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import time
import urllib.request

from playwright.sync_api import sync_playwright

BASE_URL = os.environ.get("OPENVIKING_SMOKE_URL", "http://127.0.0.1:1933").rstrip("/")
STUDIO_BASE = f"{BASE_URL}/studio"
CORE_ROUTES = (
    "/studio/home",
    "/studio/resources",
    "/studio/skills",
    "/studio/sessions",
    "/studio/monitoring",
    "/studio/request-logs",
    "/studio/plugins",
    "/studio/agents",
    "/studio/settings",
)


def _resolve_api_key() -> str:
    env_key = os.environ.get("OPENVIKING_API_KEY", "").strip()
    if env_key:
        return env_key
    cfg_path = Path.home() / ".gemini" / "config" / "plugins" / "openviking-memory" / "config.json"
    if cfg_path.is_file():
        try:
            data = json.loads(cfg_path.read_text(encoding="utf-8"))
            return str(data.get("api_key") or "").strip()
        except Exception:
            pass
    return ""


def _check_server_alive() -> None:
    req = urllib.request.Request(f"{BASE_URL}/health", method="GET")
    with urllib.request.urlopen(req, timeout=3) as resp:
        if resp.status != 200:
            raise RuntimeError(f"Health check returned HTTP {resp.status}")


def _launch_chromium(p):
    for kwargs in ({"headless": True}, {"headless": True, "channel": "chrome"}, {"headless": True, "channel": "msedge"}):
        try:
            return p.chromium.launch(**kwargs)
        except Exception:
            continue
    return p.chromium.launch(headless=True)


def run_smoke() -> int:
    _check_server_alive()
    api_key = _resolve_api_key()
    failures: list[str] = []
    t_start = time.perf_counter()

    with sync_playwright() as p:
        browser = _launch_chromium(p)
        context = browser.new_context(viewport={"width": 1440, "height": 900})
        if api_key:
            context.set_extra_http_headers({"Authorization": f"Bearer {api_key}"})
        page = context.new_page()

        # Pre-seed auth token in localStorage if available so SPA skips login gate
        page.goto(f"{STUDIO_BASE}/", wait_until="domcontentloaded", timeout=15000)
        if api_key:
            page.evaluate(
                """(k) => {
                    try {
                        localStorage.setItem('ov_api_key', k);
                        localStorage.setItem('openviking_api_key', k);
                    } catch (_) {}
                }""",
                api_key,
            )

        for route in CORE_ROUTES:
            page_errors: list[str] = []
            server_5xx: list[str] = []

            def _on_page_error(exc: Exception) -> None:
                page_errors.append(str(exc))

            def _on_response(resp) -> None:
                if resp.status >= 500 and BASE_URL in resp.url:
                    server_5xx.append(f"{resp.status} {resp.url}")

            page.on("pageerror", _on_page_error)
            page.on("response", _on_response)
            try:
                t0 = time.perf_counter()
                resp = page.goto(f"{BASE_URL}{route}", wait_until="domcontentloaded", timeout=15000)
                page.wait_for_timeout(800)
                status = resp.status if resp is not None else 0
                root_text = page.evaluate(
                    "() => (document.getElementById('root')?.innerText || document.body?.innerText || '').trim()"
                )
                elapsed_ms = (time.perf_counter() - t0) * 1000
                route_errs: list[str] = []
                if status >= 400:
                    route_errs.append(f"HTTP {status}")
                if len(root_text) < 20:
                    route_errs.append(f"blank/short DOM (len={len(root_text)})")
                if page_errors:
                    route_errs.append(f"pageerror={page_errors[:2]}")
                if server_5xx:
                    route_errs.append(f"5xx={server_5xx[:2]}")

                if route_errs:
                    failures.append(f"{route}: {'; '.join(route_errs)}")
                    print(f"  FAIL {route:15s} ({elapsed_ms:5.0f}ms) -> {'; '.join(route_errs)}")
                else:
                    print(f"  PASS {route:15s} ({elapsed_ms:5.0f}ms) text_len={len(root_text)}")
            finally:
                page.remove_listener("pageerror", _on_page_error)
                page.remove_listener("response", _on_response)

        browser.close()

    total_s = time.perf_counter() - t_start
    print(f"\nPlaywright smoke: {len(CORE_ROUTES) - len(failures)}/{len(CORE_ROUTES)} passed in {total_s:.2f}s")
    if failures:
        for f in failures:
            print("  ERROR:", f)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(run_smoke())
