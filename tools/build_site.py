#!/usr/bin/env python3
"""Build the instrumentify.org static site into _site/.

What it does
  1. Copies site/ verbatim.
  2. Packs the Flask app (app/, templates/, static/, app.py, ...) plus demo
     config and seed data into _site/demo/app-<hash>.zip, rewriting hard-coded
     absolute URLs so the app can be mounted under /demo/app.
  3. Downloads the pure-Python wheels the browser needs (Flask & co.) into
     _site/demo/wheels/ so the demo never depends on PyPI at runtime.
  4. Writes _site/demo/manifest.json, _site/CNAME and _site/.nojekyll.

Usage: python tools/build_site.py [--out _site] [--no-wheels]
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"
DEMO_TOOLS = ROOT / "tools" / "demo"

DOMAIN = "instrumentify.org"
MOUNT = "/demo/app"

PYODIDE_VERSION = "0.27.7"
PYODIDE_BASE = f"https://cdn.jsdelivr.net/pyodide/v{PYODIDE_VERSION}/full/"
# Packages that ship with Pyodide (native or already built) and are loaded with loadPackage.
PYODIDE_PACKAGES = ["micropip", "bcrypt", "pillow", "jinja2", "markupsafe", "click"]
# Pure-Python wheels vendored from PyPI (installed with micropip, deps=False).
WHEEL_REQUIREMENTS = [
    "flask==3.0.2",
    "werkzeug==3.1.4",
    "itsdangerous==2.2.0",
    "blinker==1.9.0",
    "flask-wtf==1.2.1",
    "wtforms==3.1.1",
]

BUNDLE_DIRS = ["app", "templates", "static"]
BUNDLE_FILES = ["app.py", "wsgi.py"]
EXCLUDE_DIR_NAMES = {"__pycache__", ".pytest_cache"}
TEXT_REWRITE_SUFFIXES = {".html", ".js", ".css"}


def route_prefixes() -> set[str]:
    """First path segments of every route/blueprint prefix, scanned from source."""
    segments: set[str] = {"static", "api"}
    pattern = re.compile(r"""(?:route|url_prefix\s*=)\s*\(?\s*['"]/([A-Za-z0-9_.-]+)""")
    for py in [ROOT / "app.py", *sorted((ROOT / "app").rglob("*.py"))]:
        for match in pattern.finditer(py.read_text(encoding="utf-8", errors="ignore")):
            segments.add(match.group(1))
    return segments


def make_rewriter(segments: set[str]):
    alternation = "|".join(sorted(map(re.escape, segments), key=len, reverse=True))
    # Quoted absolute paths: "/login", '/admin/...', `/api/...`, plus bare "/" in href/action.
    quoted = re.compile(rf"""(["'`])/(?=(?:{alternation})(?:[/?#"'`]|$))""")
    root_attr = re.compile(r"""\b(href|action)=(["'])/(["'])""")

    def rewrite(text: str) -> str:
        text = quoted.sub(lambda m: f"{m.group(1)}{MOUNT}/", text)
        text = root_attr.sub(lambda m: f"{m.group(1)}={m.group(2)}{MOUNT}/{m.group(3)}", text)
        return text

    return rewrite


def iter_bundle_files():
    for d in BUNDLE_DIRS:
        base = ROOT / d
        for path in sorted(base.rglob("*")):
            if path.is_dir():
                continue
            if any(part in EXCLUDE_DIR_NAMES for part in path.relative_to(ROOT).parts):
                continue
            if path.suffix == ".pyc":
                continue
            if d == "static" and "uploads" in path.relative_to(base).parts:
                continue  # demo uploads come from the seed instead
            yield path, path.relative_to(ROOT).as_posix()
    for f in BUNDLE_FILES:
        yield ROOT / f, f


def build_bundle(seed_dir: Path) -> bytes:
    rewrite = make_rewriter(route_prefixes())
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for path, arcname in iter_bundle_files():
            if path.suffix in TEXT_REWRITE_SUFFIXES:
                z.writestr(arcname, rewrite(path.read_text(encoding="utf-8")))
            else:
                z.write(path, arcname)
        # Demo config: config_example + overrides.
        for cfg in sorted((ROOT / "config_example").glob("*.py")):
            text = cfg.read_text(encoding="utf-8")
            override = DEMO_TOOLS / "config_overrides" / cfg.name
            if override.exists():
                text += "\n\n# ---- demo overrides ----\n" + override.read_text(encoding="utf-8")
            z.writestr(f"config/{cfg.name}", text)
        # Seed data (CSVs, uploads, feature settings, demo accounts).
        for path in sorted(seed_dir.rglob("*")):
            if path.is_file():
                z.write(path, path.relative_to(seed_dir).as_posix())
        z.write(DEMO_TOOLS / "demo_bridge.py", "demo_bridge.py")
    return buf.getvalue()


def fetch_wheels(dest: Path, download: bool = True) -> list[str]:
    """Copy the vendored wheels into dest, downloading missing ones into .cache/wheels first."""
    dest.mkdir(parents=True, exist_ok=True)
    cache = ROOT / ".cache" / "wheels"
    cache.mkdir(parents=True, exist_ok=True)

    def stem(req: str) -> str:
        name, version = req.split("==")
        return name.replace("-", "_").lower() + "-" + version + "-"

    def find(req: str):
        return next((p for p in cache.glob("*.whl") if p.name.lower().startswith(stem(req))), None)

    missing = [r for r in WHEEL_REQUIREMENTS if find(r) is None]
    if missing and download:
        subprocess.run(
            [sys.executable, "-m", "pip", "download", "--no-deps", "--only-binary=:all:",
             "--python-version", "3.12", "--platform", "any", "-d", str(cache), *missing],
            check=True,
        )
    names = []
    for req in WHEEL_REQUIREMENTS:
        wheel = find(req)
        if wheel is None:
            raise SystemExit(f"wheel for {req} not found in {cache} (run without --no-wheels)")
        shutil.copy2(wheel, dest / wheel.name)
        names.append(wheel.name)
    return names


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="_site")
    parser.add_argument("--no-wheels", action="store_true", help="never download; fail if a wheel is missing from .cache/wheels")
    args = parser.parse_args()

    out = (ROOT / args.out).resolve()
    seed_dir = ROOT / ".cache" / "demo-seed"
    subprocess.run([sys.executable, str(DEMO_TOOLS / "demo_seed.py"), "--out", str(seed_dir)], check=True)

    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(SITE, out)

    demo_out = out / "demo"
    bundle = build_bundle(seed_dir)
    digest = hashlib.sha256(bundle).hexdigest()[:10]
    bundle_name = f"app-{digest}.zip"
    (demo_out / bundle_name).write_bytes(bundle)

    wheels = fetch_wheels(demo_out / "wheels", download=not args.no_wheels)

    accounts = json.loads((seed_dir / "demo_accounts.json").read_text())
    manifest = {
        "bundle": bundle_name,
        "wheels": wheels,
        "pyodideBase": PYODIDE_BASE,
        "pyodidePackages": PYODIDE_PACKAGES,
        "mount": MOUNT,
        "start": accounts.get("start", "/"),
    }
    (demo_out / "manifest.json").write_text(json.dumps(manifest, indent=2))
    (out / "CNAME").write_text(DOMAIN + "\n")
    (out / ".nojekyll").write_text("")
    size_mb = sum(p.stat().st_size for p in out.rglob("*") if p.is_file()) / 1e6
    print(f"built {out} ({size_mb:.1f} MB): bundle {bundle_name} ({len(bundle)/1e3:.0f} KB), {len(wheels)} wheels")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
