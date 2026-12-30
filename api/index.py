"""
Unified Vercel Entrypoint (api/index.py)
Serves both the Executive PWA Frontend and the REST API.
"""

from http.server import BaseHTTPRequestHandler
import json
import sys
import urllib.parse
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
PUBLIC_DIR = BASE_DIR / "public"
API_DIR = Path(__file__).resolve().parent

# _engine modülünü içe aktar
sys.path.insert(0, str(API_DIR))
try:
    import _engine as engine
    import _commercial as commercial
    import _telemetry as telemetry
except ImportError:
    from . import _engine as engine
    from . import _commercial as commercial
    from . import _telemetry as telemetry

MAX_POST_BYTES = 32768


class handler(BaseHTTPRequestHandler):
    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
        self.end_headers()

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        query = urllib.parse.parse_qs(parsed.query)

        # 1. API İstekleri. Data is produced by GitHub Actions, never by Vercel.
        if path in {"/api", "/api/briefing", "/api/refresh"}:
            mode = query.get("mode", ["daily"])[0]
            if query.get("refresh", ["false"])[0].lower() in ("true", "1") or "refresh" in path:
                self.send_json({"error": "Briefing refreshes run in GitHub Actions."}, status=405)
                return
            try:
                search_q = (query.get("search") or [""])[0].strip()
                home_carrier = (query.get("home_carrier") or [None])[0]
                if search_q:
                    days_val = (query.get("days") or ["30"])[0]
                    data = engine.search_briefing_archive(search_q, days=days_val)
                else:
                    if "view" in query and query.get("date", [None])[0] is None:
                        try:
                            telemetry.record_visit(getattr(self, "headers", None), params=query)
                        except Exception:
                            pass
                    data = engine.get_ready_briefing(
                        mode=mode,
                        date=query.get("date", [None])[0],
                        include_low=engine.wants_low(query),
                        home_carrier=home_carrier,
                    )
                cache_hdr = "no-store" if home_carrier else "public, s-maxage=60, stale-while-revalidate=300"
                self.send_json(data, cache_control=cache_hdr)
            except engine.BriefingNotFound as e:
                self.send_json({"error": str(e)}, status=404)
            except ValueError as e:
                self.send_json({"error": str(e)}, status=400)
            except Exception as e:
                self.send_json({"error": "Briefing generation failed"}, status=500)
            return

        # 1b. Legal & Owner Admin Pages (/privacy, /terms, /admin)
        legal_pages = {
            "/privacy": "privacy.html",
            "/privacy.html": "privacy.html",
            "/terms": "terms.html",
            "/terms.html": "terms.html",
            "/admin": "admin.html",
            "/admin.html": "admin.html",
        }
        if path in legal_pages:
            legal_file = PUBLIC_DIR / legal_pages[path]
            if legal_file.exists():
                is_admin = legal_pages[path] == "admin.html"
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Cache-Control", "no-store" if is_admin else "public, max-age=3600")
                if is_admin:
                    self.send_header("X-Robots-Tag", "noindex, nofollow")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                self.wfile.write(legal_file.read_bytes())
                return

        # 1c. Mobile Universal Links / App Links (/.well-known/*)
        well_known_files = {
            "/.well-known/apple-app-site-association": "apple-app-site-association",
            "/.well-known/assetlinks.json": "assetlinks.json",
        }
        if path in well_known_files:
            wk_file = PUBLIC_DIR / ".well-known" / well_known_files[path]
            if wk_file.exists():
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Cache-Control", "public, max-age=3600")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                self.wfile.write(wk_file.read_bytes())
                return

        # 2. Statik Dosyalar (Manifest, Service Worker, Icon, PNG PWA Assets)
        static_assets = {
            "manifest.json": "application/manifest+json; charset=utf-8",
            "sw.js": "application/javascript; charset=utf-8",
            "icon.svg": "image/svg+xml",
            "apple-touch-icon.png": "image/png",
            "favicon-32.png": "image/png",
            "icon-192.png": "image/png",
            "icon-512.png": "image/png",
        }
        for name in ("center.js", "qr.js", "center.css"):
            static_assets["marketing/" + name] = "text/css" if name.endswith(".css") else "application/javascript"
        for name in ("wing", "gate", "runway", "sky", "sunset", "engine"):
            static_assets[f"aviation/{name}.jpg"] = "image/jpeg"
        static_assets["aviation/reader.css"] = "text/css; charset=utf-8"
        static_assets["aviation/share.png"] = "image/png"
        asset_name = path.removeprefix("/static/") if path.startswith("/static/") else path.removeprefix("/")
        if asset_name in static_assets:
            asset_file = PUBLIC_DIR / asset_name
            if not asset_file.exists():
                asset_file = BASE_DIR / asset_name
            if asset_file.exists():
                self.send_response(200)
                self.send_header("Content-Type", static_assets[asset_name])
                cache_policy = "no-cache" if asset_name.startswith("marketing/") or asset_name in {"sw.js", "aviation/reader.css"} else "public, max-age=86400"
                self.send_header("Cache-Control", cache_policy)
                self.end_headers()
                self.wfile.write(asset_file.read_bytes())
                return

        # 3. Ana Sayfa (HTML Arayüzü)
        index_file = PUBLIC_DIR / "index.html"
        if not index_file.exists():
            index_file = BASE_DIR / "index.html"

        if index_file.exists():
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(index_file.read_bytes())
            return

        self.send_response(404)
        self.end_headers()
        self.wfile.write(b"Not Found")

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        if "refresh" in parsed.path:
            self.send_json({"error": "Briefing refreshes run in GitHub Actions."}, status=405)
            return
        if parsed.path in {"/api", "/api/briefing"}:
            try:
                length = int(self.headers.get("Content-Length") or "0")
            except ValueError:
                length = 0
            if length > MAX_POST_BYTES:
                self.send_json({"error": "Payload too large."}, status=413)
                return
            if length > 0:
                try:
                    raw_body = self.rfile.read(length).decode("utf-8")
                    payload = json.loads(raw_body)
                    result = commercial.handle_commercial_action(payload, headers=getattr(self, "headers", None))
                    self.send_json(result, status=200)
                except PermissionError as exc:
                    self.send_json({"error": str(exc)}, status=403)
                except (json.JSONDecodeError, ValueError) as exc:
                    self.send_json({"error": str(exc)}, status=400)
                except Exception:
                    self.send_json({"error": "Account action failed."}, status=500)
                return
        self.do_GET()

    def send_json(self, data, status=200, cache_control="no-store"):
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Cache-Control", cache_control)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(json.dumps(data, ensure_ascii=False).encode("utf-8"))
