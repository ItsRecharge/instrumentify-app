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
PYODIDE_PACKAGES = ["micropip", "bcrypt", "pillow", "jinja2", "markupsafe", "click"]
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
    segs: set[str] = {"static", "api"}
    rx = re.compile(r"""(?:route|url_prefix\s*=)\s*\(?\s*['"]/([A-Za-z0-9_.-]+)""")  # first path segment of every route
    for src in [ROOT / "app.py", *sorted((ROOT / "app").rglob("*.py"))]:
        for m in rx.finditer(src.read_text(encoding="utf-8", errors="ignore")):
            segs.add(m.group(1))
    return segs


def make_rewriter(segments: set[str]):
    alts = "|".join(sorted(map(re.escape, segments), key=len, reverse=True))
    q_rx = re.compile(rf"""(["'`])/(?=(?:{alts})(?:[/?#"'`]|$))""")
    attr_rx = re.compile(r"""\b(href|action)=(["'])/(["'])""")  #links to just /


    def rewrite(text: str) -> str:
        text = q_rx.sub(lambda m: f"{m.group(1)}{MOUNT}/", text)
        text = attr_rx.sub(lambda m: f"{m.group(1)}={m.group(2)}{MOUNT}/{m.group(3)}", text)
        return text

    return rewrite


def iter_bundle_files():
    for d in BUNDLE_DIRS:
        base = ROOT / d
        for p in sorted(base.rglob("*")):
            if p.is_dir():
                continue
            if any(part in EXCLUDE_DIR_NAMES for part in p.relative_to(ROOT).parts):
                continue
            if p.suffix == ".pyc":
                continue
            if d == "static" and "uploads" in p.relative_to(base).parts:  # dont ship anyones uploads
                continue
            yield p, p.relative_to(ROOT).as_posix()
    for fn in BUNDLE_FILES:
        yield ROOT / fn, fn


def build_bundle(seed_dir: Path) -> bytes:
    rw = make_rewriter(route_prefixes())
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for p, arc in iter_bundle_files():
            if p.suffix in TEXT_REWRITE_SUFFIXES:  # only text files get the mount prefix
                z.writestr(arc, rw(p.read_text(encoding="utf-8")))
            else:
                z.write(p, arc)
        for c in sorted((ROOT / "config_example").glob("*.py")):
            txt = c.read_text(encoding="utf-8")
            ovr = DEMO_TOOLS / "config_overrides" / c.name
            if ovr.exists():
                txt += "\n\n# ---- demo overrides ----\n" + ovr.read_text(encoding="utf-8")
            z.writestr(f"config/{c.name}", txt)
        for p in sorted(seed_dir.rglob("*")):
            if p.is_file():
                z.write(p, p.relative_to(seed_dir).as_posix())
        z.write(DEMO_TOOLS / "demo_bridge.py", "demo_bridge.py")  # worker.js runs this one
    return buf.getvalue()


def fetch_wheels(dest: Path, download: bool = True) -> list[str]:
    dest.mkdir(parents=True, exist_ok=True)
    cache_dir = ROOT / ".cache" / "wheels"
    cache_dir.mkdir(parents=True, exist_ok=True)

    def stem(req: str) -> str:
        nm, ver = req.split("==")
        return nm.replace("-", "_").lower() + "-" + ver + "-"

    def find(req: str):
        return next((p for p in cache_dir.glob("*.whl") if p.name.lower().startswith(stem(req))), None)

    todo = [r for r in WHEEL_REQUIREMENTS if find(r) is None]  # only download whats not cached
    if todo and download:
        subprocess.run(
            [sys.executable, "-m", "pip", "download", "--no-deps", "--only-binary=:all:",
             "--python-version", "3.12", "--platform", "any", "-d", str(cache_dir), *todo],  # 3.12 bc thats what pyodide 0.27 runs
            check=True,
        )
    got = []
    for req in WHEEL_REQUIREMENTS:
        whl = find(req)
        if whl is None:
            raise SystemExit(f"wheel for {req} not found in {cache_dir} (run without --no-wheels)")
        shutil.copy2(whl, dest / whl.name)
        got.append(whl.name)
    return got


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="_site")
    ap.add_argument("--no-wheels", action="store_true", help="never download; fail if a wheel is missing from .cache/wheels")
    args = ap.parse_args()

    out = (ROOT / args.out).resolve()
    seed = ROOT / ".cache" / "demo-seed"
    subprocess.run([sys.executable, str(DEMO_TOOLS / "demo_seed.py"), "--out", str(seed)], check=True)

    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(SITE, out)

    demo_dir = out / "demo"
    bundle = build_bundle(seed)
    h = hashlib.sha256(bundle).hexdigest()[:10]  # hash in the name so browsers dont use an old zip
    bname = f"app-{h}.zip"
    (demo_dir / bname).write_bytes(bundle)

    whls = fetch_wheels(demo_dir / "wheels", download=not args.no_wheels)

    accts = json.loads((seed / "demo_accounts.json").read_text())
    mf = {
        "bundle": bname,
        "wheels": whls,
        "pyodideBase": PYODIDE_BASE,
        "pyodidePackages": PYODIDE_PACKAGES,
        "mount": MOUNT,
        "start": accts.get("start", "/"),
    }
    (demo_dir / "manifest.json").write_text(json.dumps(mf, indent=2))
    (out / "CNAME").write_text(DOMAIN + "\n")  #custom domain for pages
    (out / ".nojekyll").write_text("")
    mb = sum(p.stat().st_size for p in out.rglob("*") if p.is_file()) / 1e6
    print(f"built {out} ({mb:.1f} MB): bundle {bname} ({len(bundle)/1e3:.0f} KB), {len(whls)} wheels")
    return 0



if __name__ == "__main__":
    raise SystemExit(main())
