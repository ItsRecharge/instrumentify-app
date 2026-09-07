#!/usr/bin/env python3
"""Capture marketing screenshots from the browser demo.

Serve _site locally (python -m http.server 8766 -d _site), then run this. It opens the demo host page so the
service worker has a backend, signs in as the director, and screenshots the real app at 1440x900 into site/img/*.webp.
"""
from __future__ import annotations

import io
import sys
import time
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8766"
OUT = Path(__file__).resolve().parents[2] / "site" / "img"
OUT.mkdir(parents=True, exist_ok=True)

SHOTS = [  # (file, path, signed in?)
    ("landing", "/", False),
    ("catalog", "/catalog", False),
    ("login", "/login", False),
    ("dashboard", "/admin/dashboard", True),
    ("instruments", "/admin/instruments", True),
    ("add", "/admin/add-instrument", True),
    ("history", "/admin/instrument-history/VLN-002", True),
    ("requests", "/admin/checkout-requests", True),
    ("settings", "/admin/settings", True),
]


def save_webp(png: bytes, name: str) -> None:
    img = Image.open(io.BytesIO(png)).convert("RGB")
    img.save(OUT / f"{name}.webp", "WEBP", quality=82, method=6)


with sync_playwright() as p:
    browser = p.chromium.launch()
    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=1)
    host = ctx.new_page()
    host.goto(BASE + "/demo/")
    t0 = time.time()
    while time.time() - t0 < 180:
        if host.evaluate("document.getElementById('loader').dataset.state || ''") == "done":
            break
        host.wait_for_timeout(400)
    else:
        raise SystemExit("demo did not boot")
    host.wait_for_timeout(800)

    page = ctx.new_page()
    signed_in = False
    for name, path, needs_login in SHOTS:
        if needs_login and not signed_in:
            page.goto(BASE + "/demo/app/__demo/login-as/admin", wait_until="load")
            signed_in = True
        elif not needs_login and signed_in:
            page.goto(BASE + "/demo/app/__demo/logout", wait_until="load")
            signed_in = False
        page.goto(BASE + "/demo/app" + path, wait_until="networkidle")
        page.wait_for_timeout(700)
        if name == "requests":  # open the first real request so the screenshot shows the approve/deny actions
            page.click("#heading2 button")
            page.wait_for_timeout(600)
        save_webp(page.screenshot(), name)
        print(f"{name:12s} {page.url.replace(BASE, '')}  {page.title()}")
    browser.close()
print("done ->", OUT)
