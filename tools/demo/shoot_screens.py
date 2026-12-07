from __future__ import annotations

import io
import sys
import time
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8766"  #serve _site locally first
OUT = Path(__file__).resolve().parents[2] / "site" / "img"
OUT.mkdir(parents=True, exist_ok=True)

SHOTS = [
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
    im = Image.open(io.BytesIO(png)).convert("RGB")
    im.save(OUT / f"{name}.webp", "WEBP", quality=82, method=6)


with sync_playwright() as p:
    br = p.chromium.launch()
    ctx = br.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=1)  # 1x so the webps stay small
    host = ctx.new_page()
    host.goto(BASE + "/demo/")
    t0 = time.time()
    while time.time() - t0 < 180:  # pyodide takes a while to boot
        if host.evaluate("document.getElementById('loader').dataset.state || ''") == "done":
            break
        host.wait_for_timeout(400)
    else:
        raise SystemExit("demo did not boot")
    host.wait_for_timeout(800)

    page = ctx.new_page()
    logged_in = False
    for name, path, auth in SHOTS:
        if auth and not logged_in:
            page.goto(BASE + "/demo/app/__demo/login-as/admin", wait_until="load")
            logged_in = True
        elif not auth and logged_in:
            page.goto(BASE + "/demo/app/__demo/logout", wait_until="load")
            logged_in = False
        page.goto(BASE + "/demo/app" + path, wait_until="networkidle")
        page.wait_for_timeout(700)

        if name == "requests":  # expand one so the shot isnt just headers
            page.click("#heading2 button")
            page.wait_for_timeout(600)
        save_webp(page.screenshot(), name)
        print(f"{name:12s} {page.url.replace(BASE, '')}  {page.title()}")
    br.close()
print("done ->", OUT)
