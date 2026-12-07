from __future__ import annotations

import io
import json
import ssl
import urllib.parse
import urllib.request
from pathlib import Path

from PIL import Image, ImageOps

try:
    import certifi
    ssl._create_default_https_context = lambda: ssl.create_default_context(cafile=certifi.where())  # mac python has no certs by default
except ImportError:
    pass

HERE = Path(__file__).resolve().parent
OUT = HERE / "photos"
API = "https://commons.wikimedia.org/w/api.php"
UA = "instrumentify-demo-seed/1.0 (https://instrumentify.org)"  # wikimedia blocks requests with no ua



FILES = {
    "trumpet": "File:Natural Trumpet MET DP341873.jpg",
    "trombone": "File:Trombone - DPLA - f8c586b36462d28a62ee04eda44a641d.jpg",
    "alto-sax": "File:Alto Saxophone MET 243598.jpg",
    "clarinet": "File:Clarinet Bb.JPG",
    "flute": "File:Eight Flute1.JPG",
    "cello": "File:A Cello Being Played.JPG",
    "violin": "File:Violin (139307167).jpeg",
    "viola": "File:Viola 1884 John C. Harris DP-19235-001.jpg",
    "snare": "File:Snare Drum MET 239826.jpg",
    "french-horn": "File:French horn blue background.jpg",
    "tuba": "File:Tuba-1784641.jpg",
    "oboe": "File:Oboe MET DP158081.jpg",
    "bassoon": "File:Bassoon MET DP218094.jpg",
    "euphonium": "File:Euphonium1.JPG",
    "double-bass": "File:Double Bass MET 231788.jpg",
}


def api(params: dict) -> dict:
    params.update({"format": "json"})
    req = urllib.request.Request(API + "?" + urllib.parse.urlencode(params), headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.load(resp)


def fetch(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=120) as resp:
        return resp.read()


def main() -> int:
    OUT.mkdir(exist_ok=True)
    got = []
    for slug, title in FILES.items():
        d = api({"action": "query", "titles": title, "prop": "imageinfo",
                    "iiprop": "url|extmetadata", "iiurlwidth": 1400})  #thumburl comes back 1400 wide
        pg = next(iter(d["query"]["pages"].values()))
        if "imageinfo" not in pg:
            print("missing:", title)
            continue
        ii = pg["imageinfo"][0]
        md = ii.get("extmetadata", {})
        lic_name = md.get("LicenseShortName", {}).get("value", "?")
        artist = md.get("Artist", {}).get("value", "unknown")
        import re
        artist = re.sub(r"<[^>]+>", "", artist).strip()[:80] or "unknown"  # artist comes back as html
        blob = fetch(ii.get("thumburl") or ii["url"])
        img = ImageOps.exif_transpose(Image.open(io.BytesIO(blob))).convert("RGB")  # fix sideways phone pics
        img.thumbnail((1400, 1400))
        dst = OUT / f"{slug}.jpg"
        img.save(dst, "JPEG", quality=82, optimize=True, progressive=True)
        got.append((slug, title, lic_name, artist, ii["descriptionurl"]))
        print(f"{slug:12s} {img.size[0]}x{img.size[1]} {dst.stat().st_size // 1024} KB  {lic_name}")
    md_lines = ["# Demo photo attribution", "",
             "Photos used as sample instrument pictures in the browser demo. All are CC0 or public domain, from Wikimedia Commons.", "",
             "| file | source | license | author |", "|---|---|---|---|"]

    for slug, title, lic, artist, url in got:
        md_lines.append(f"| `{slug}.jpg` | [{title}]({url}) | {lic} | {artist} |")
    (OUT / "ATTRIBUTION.md").write_text("\n".join(md_lines) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
