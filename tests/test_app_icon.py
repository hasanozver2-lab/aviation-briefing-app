"""One drawing, the black tail fin, is the home-screen icon, the tab icon and the mark in the header."""

import re
import struct
from pathlib import Path

import pytest

PUBLIC = Path(__file__).resolve().parent.parent / "public"
SVG = (PUBLIC / "icon.svg").read_text(encoding="utf-8")
# A maskable icon may be cut to a circle of this radius (80% of a 512 px icon).
SAFE_RADIUS = 204.8


def test_header_mark_and_icon_are_the_same_drawing():
    symbol = re.search(r'<symbol id="icon-brand".*?</symbol>', (PUBLIC / "index.html").read_text(encoding="utf-8"))[0]
    fin = re.search(r'fill="#fff" d="([^"]+)"', SVG)[1]
    assert f'd="{fin}"' in symbol


def test_round_android_icon_does_not_cut_the_fin():
    scale = float(re.search(r"scale\(([\d.]+)\)", SVG)[1])
    for x, y in ((92, 392), (420, 120)):
        assert scale * ((x - 256) ** 2 + (y - 256) ** 2) ** 0.5 <= SAFE_RADIUS


@pytest.mark.parametrize("name,size", [("icon-512.png", 512), ("icon-192.png", 192), ("apple-touch-icon.png", 180), ("favicon-32.png", 32)])
def test_png_sizes(name, size):
    header = (PUBLIC / name).read_bytes()[:24]
    assert header[:8] == b"\x89PNG\r\n\x1a\n" and struct.unpack(">II", header[16:24]) == (size, size)


def test_installed_app_fetches_the_new_icon_files():
    """The offline worker downloads its files again only when its own text changes."""
    version = re.search(r"reader\.css\?v=(\d+)", (PUBLIC / "sw.js").read_text(encoding="utf-8"))[1]
    assert int(version) >= 3
