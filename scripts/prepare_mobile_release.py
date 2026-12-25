"""Mobile Store (iOS App Store & Google Play) & Custom Domain Release Packager.

Validates all commercial store prerequisites (Capacitor config, PWA manifest, PNG icon dimensions,
Service Worker, Privacy Policy, Terms of Use, Universal Links / App Links) and optionally stages a
native Capacitor bundle stamped with a custom production domain (e.g. https://aviationbriefing.app)
without mutating public/index.html in source control.
"""

import argparse
from html import escape
import json
from pathlib import Path
import shutil
import struct
import sys

PROJECT_DIR = Path(__file__).resolve().parents[1]
PUBLIC_DIR = PROJECT_DIR / "public"
CAPACITOR_CONFIG_PATH = PROJECT_DIR / "capacitor.config.json"
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"

EXPECTED_PNG_SIZES = {
    "favicon-32.png": (32, 32),
    "apple-touch-icon.png": (180, 180),
    "icon-192.png": (192, 192),
    "icon-512.png": (512, 512),
}

REQUIRED_PUBLIC_FILES = (
    "index.html",
    "manifest.json",
    "sw.js",
    "icon.svg",
    "privacy.html",
    "terms.html",
    ".well-known/apple-app-site-association",
    ".well-known/assetlinks.json",
)


def read_png_dimensions(png_path):
    """Read (width, height) directly from a PNG file's IHDR chunk without external libraries."""
    raw = Path(png_path).read_bytes()
    if len(raw) < 24 or raw[:8] != PNG_SIGNATURE or raw[12:16] != b"IHDR":
        raise ValueError(f"Invalid PNG header: {png_path}")
    width, height = struct.unpack(">II", raw[16:24])
    return width, height


def audit_release_readiness(project_dir=PROJECT_DIR):
    """Run all store & custom-domain readiness checks; return {'ok': bool, 'checks': [...], 'errors': [...]}."""
    pub = Path(project_dir) / "public"
    cap_file = Path(project_dir) / "capacitor.config.json"
    checks = []
    errors = []

    for rel in REQUIRED_PUBLIC_FILES:
        target = pub / rel
        if target.is_file() and target.stat().st_size > 0:
            checks.append(f"OK file: public/{rel}")
        else:
            errors.append(f"Missing or empty required file: public/{rel}")

    for png_name, expected_wh in EXPECTED_PNG_SIZES.items():
        png_file = pub / png_name
        if not png_file.is_file():
            errors.append(f"Missing icon PNG: public/{png_name}")
            continue
        try:
            wh = read_png_dimensions(png_file)
            if wh == expected_wh:
                checks.append(f"OK icon {png_name}: {wh[0]}x{wh[1]}")
            else:
                errors.append(f"Icon {png_name} expected {expected_wh}, got {wh}")
        except ValueError as exc:
            errors.append(str(exc))

    if not cap_file.is_file():
        errors.append("Missing capacitor.config.json")
    else:
        cap = json.loads(cap_file.read_text(encoding="utf-8"))
        if cap.get("appId") == "com.aviationbriefing.executive":
            checks.append(f"OK Capacitor appId: {cap['appId']}")
        else:
            errors.append("capacitor.config.json missing valid appId")

    priv_text = (pub / "privacy.html").read_text(encoding="utf-8") if (pub / "privacy.html").is_file() else ""
    if "5.1.1(v)" in priv_text and "Delete Account" in priv_text:
        checks.append("OK Apple Guideline 5.1.1(v) account deletion disclosure")
    else:
        errors.append("privacy.html missing Apple Guideline 5.1.1(v) deletion disclosure")

    return {"ok": not errors, "checks": checks, "errors": errors}


def stage_capacitor_bundle(stage_dir, api_origin="", project_dir=PROJECT_DIR):
    """Copy public/ into stage_dir and stamp <meta name='aerobrief-api-origin'> for native mobile builds."""
    report = audit_release_readiness(project_dir)
    if not report["ok"]:
        raise RuntimeError("Release audit failed: " + "; ".join(report["errors"]))

    clean_origin = str(api_origin or "").strip().rstrip("/")
    if clean_origin and not clean_origin.startswith("https://"):
        raise ValueError("Custom API origin for mobile builds must start with https://")

    dest = Path(stage_dir)
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(Path(project_dir) / "public", dest, ignore=shutil.ignore_patterns("instagram"))

    if clean_origin:
        idx_path = dest / "index.html"
        html = idx_path.read_text(encoding="utf-8")
        target_tag = '<meta name="aerobrief-api-origin" content="">'
        if target_tag not in html:
            raise RuntimeError("index.html missing aerobrief-api-origin meta placeholder")
        stamped = html.replace(target_tag, f'<meta name="aerobrief-api-origin" content="{escape(clean_origin, quote=True)}">', 1)
        idx_path.write_text(stamped, encoding="utf-8")

    return {"staged_dir": str(dest), "api_origin": clean_origin or "default"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Run App Store / Play Store & Custom Domain preflight checks")
    parser.add_argument("--stage-dir", type=Path, help="Optional output folder for native Capacitor web bundle")
    parser.add_argument("--api-origin", default="", help="Custom HTTPS API origin (e.g. https://aviationbriefing.app)")
    args = parser.parse_args()

    report = audit_release_readiness()
    for line in report["checks"]:
        print(f"  [PASS] {line}")
    for err in report["errors"]:
        print(f"  [FAIL] {err}", file=sys.stderr)
    if not report["ok"]:
        return 1

    if args.stage_dir:
        staged = stage_capacitor_bundle(args.stage_dir, api_origin=args.api_origin)
        print(f"Staged native bundle -> {staged['staged_dir']} (API origin: {staged['api_origin']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
