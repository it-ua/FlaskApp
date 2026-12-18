"""Build app/static/img/icons.svg: an SVG sprite of Heroicons (outline, 24 px) used by macros/icon.html.

Usage: uv run poe icons. To add an icon, put its name (https://heroicons.com) in ICONS and run it again.
The package comes from the npm registry, checked against its published sha512 integrity.
"""

import base64
import hashlib
import io
import json
import re
import tarfile
import urllib.request
from pathlib import Path

HEROICONS_VERSION = "2.2.0"
ICONS = [
    "arrow-right-start-on-rectangle",  # sign out
    "arrow-uturn-left",  # restore
    "bars-3",  # open the sidebar on mobile
    "check",  # copied
    "check-circle",
    "chevron-double-left",  # collapse the sidebar
    "chevron-double-right",  # expand the sidebar
    "chevron-left",
    "chevron-right",
    "clipboard-document",  # copy a link
    "clock",
    "envelope",
    "exclamation-triangle",
    "home",
    "key",
    "magnifying-glass",
    "no-symbol",
    "pencil-square",  # edit
    "shield-check",
    "squares-2x2",
    "trash",  # delete
    "user-circle",
    "user-plus",
    "users",
]

ROOT = Path(__file__).parent.parent
SPRITE = ROOT / "app" / "static" / "img" / "icons.svg"
LICENSE = ROOT / "app" / "static" / "img" / "icons-LICENSE.txt"
SVG = re.compile(r"<svg([^>]*)>(.*)</svg>", re.DOTALL)
KEPT_ATTRIBUTES = re.compile(r'\s(viewBox|fill|stroke|stroke-width)="[^"]*"')


def download() -> tarfile.TarFile:
    with urllib.request.urlopen(f"https://registry.npmjs.org/heroicons/{HEROICONS_VERSION}") as response:
        dist = json.load(response)["dist"]
    with urllib.request.urlopen(dist["tarball"]) as response:
        data = response.read()
    algorithm, expected = dist["integrity"].split("-", 1)
    if algorithm != "sha512" or base64.b64encode(hashlib.sha512(data).digest()).decode() != expected:
        raise SystemExit("heroicons: integrity check failed")
    return tarfile.open(fileobj=io.BytesIO(data))


def read(archive: tarfile.TarFile, name: str) -> str:
    member = archive.extractfile(f"package/{name}")
    if member is None:
        raise SystemExit(f"heroicons: no {name}")
    return member.read().decode()


def symbol(name: str, svg: str) -> str:
    match = SVG.search(svg)
    if not match:
        raise SystemExit(f"heroicons: {name}.svg is not an SVG")
    attributes = "".join(m.group(0) for m in KEPT_ATTRIBUTES.finditer(match.group(1)))
    return f'  <symbol id="{name}"{attributes}>{" ".join(match.group(2).split())}</symbol>'


def main() -> None:
    with download() as archive:
        symbols = [symbol(name, read(archive, f"24/outline/{name}.svg")) for name in sorted(ICONS)]
        LICENSE.write_text(read(archive, "LICENSE"))
    header = f"<!-- Heroicons {HEROICONS_VERSION} (MIT, see icons-LICENSE.txt), built by scripts/icons.py -->"
    SPRITE.write_text("\n".join([header, '<svg xmlns="http://www.w3.org/2000/svg">', *symbols, "</svg>", ""]))
    print(f"{SPRITE.relative_to(ROOT)}: {len(symbols)} icons")


if __name__ == "__main__":
    main()
