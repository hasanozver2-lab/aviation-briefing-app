"""Vercel function for the public briefing endpoint."""

from http.server import BaseHTTPRequestHandler
import json
import sys
import urllib.parse
from pathlib import Path

API_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(API_DIR))
import _engine as engine
import _commercial as commercial
import _telemetry as telemetry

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
        query = urllib.parse.parse_qs(parsed.query)
        mode = query.get("mode", ["daily"])[0]
        if query.get("refresh", ["false"])[0].lower() in ("true", "1") or parsed.path.endswith("/refresh"):
            self.send_json({"error": "Briefing refreshes run in GitHub Actions."}, 405)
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
            self.send_json(data, cache_control="no-cache, no-store, must-revalidate, max-age=0")
        except engine.BriefingNotFound as exc:
            self.send_json({"error": str(exc)}, 404)
        except ValueError as exc:
            self.send_json({"error": str(exc)}, 400)
        except Exception:
            self.send_json({"error": "Briefing generation failed"}, 500)

    def do_POST(self):
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            length = 0
        if length <= 0:
            self.do_GET()
            return
        if length > MAX_POST_BYTES:
            self.send_json({"error": "Payload too large."}, 413)
            return
        try:
            raw_body = self.rfile.read(length).decode("utf-8")
            payload = json.loads(raw_body)
            result = commercial.handle_commercial_action(payload, headers=getattr(self, "headers", None))
            self.send_json(result, 200)
        except PermissionError as exc:
            self.send_json({"error": str(exc)}, 403)
        except (json.JSONDecodeError, ValueError) as exc:
            self.send_json({"error": str(exc)}, 400)
        except Exception:
            self.send_json({"error": "Account action failed."}, 500)

    def send_json(self, data, status=200, cache_control="no-store"):
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Cache-Control", cache_control)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(json.dumps(data, ensure_ascii=False).encode("utf-8"))
