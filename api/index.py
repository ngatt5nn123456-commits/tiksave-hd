import base64
import hashlib
import hmac
import io
import json
import os
import sys
import tempfile
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed
from http.server import BaseHTTPRequestHandler
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import segno
import yt_dlp
import server as core

# On Vercel, filesystem is read-only except /tmp
TMP_DATA = Path(tempfile.gettempdir()) / "tiksave_data"
TMP_DATA.mkdir(parents=True, exist_ok=True)
core.DATA_DIR = TMP_DATA
core.COOKIES_FILE = TMP_DATA / "cookies.txt"
core.SETTINGS_FILE = TMP_DATA / "settings.json"

STREAM_SECRET = os.environ.get("STREAM_SECRET", "tiksave-hd-default-hmac-key-2026").encode("utf-8")


def stateless_register_token(
    url: str,
    headers: dict,
    cookie_header: str,
    filename: str,
    filesize: int | None = None,
    content_type: str = "video/mp4",
) -> str:
    req_headers = dict(headers or {})
    if cookie_header and "Cookie" not in req_headers:
        req_headers["Cookie"] = cookie_header
    if "User-Agent" not in req_headers:
        req_headers["User-Agent"] = (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        )

    payload = {
        "u": url,
        "h": req_headers,
        "f": filename,
        "c": content_type,
        "exp": int(time.time()) + 3600 * 3,
    }
    raw_json = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    payload_b64 = base64.urlsafe_b64encode(raw_json).decode("ascii").rstrip("=")
    sig_hex = hmac.new(STREAM_SECRET, payload_b64.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{payload_b64}.{sig_hex}"


# Override token generator with stateless HMAC token for serverless Vercel deployment
core.register_stream_token = stateless_register_token


class handler(BaseHTTPRequestHandler):
    def _send_json(self, status_code: int, payload: dict):
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(raw)

    def _read_json_body(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        return json.loads(self.rfile.read(length).decode("utf-8"))

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Range")
        self.end_headers()

    def _resolve_path(self):
        parsed = urllib.parse.urlparse(self.path)
        qs = urllib.parse.parse_qs(parsed.query)
        path = qs.get("__path", [parsed.path])[0]
        return path, qs

    def do_GET(self):
        path, qs = self._resolve_path()

        if path == "/api/info":
            host = self.headers.get("Host") or ""
            proto = self.headers.get("X-Forwarded-Proto") or "https"
            primary = f"{proto}://{host}" if host else ""
            settings = core.load_settings()
            self._send_json(
                200,
                {
                    "ok": True,
                    "lan_ips": [],
                    "access_urls": [primary] if primary else [],
                    "primary_url": primary,
                    "has_cookies_file": core.COOKIES_FILE.exists() and core.COOKIES_FILE.stat().st_size > 10,
                    "settings": settings,
                    "ytdlp_version": yt_dlp.version.__version__,
                    "cloud": True,
                },
            )
            return

        if path == "/api/qr":
            qr_data = qs.get("data", ["https://vercel.com"])[0]
            buf = io.BytesIO()
            qr = segno.make(qr_data, error="m")
            qr.save(buf, kind="svg", scale=6, border=2, dark="#0f172a", light="#ffffff")
            svg_bytes = buf.getvalue()
            self.send_response(200)
            self.send_header("Content-Type", "image/svg+xml; charset=utf-8")
            self.send_header("Content-Length", str(len(svg_bytes)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(svg_bytes)
            return

        self._send_json(404, {"ok": False, "error": "Endpoint không tồn tại"})

    def do_POST(self):
        path, _qs = self._resolve_path()

        try:
            body = self._read_json_body()
        except Exception as e:
            self._send_json(400, {"ok": False, "error": f"JSON không hợp lệ: {e}"})
            return

        if path == "/api/analyze":
            raw_text = str(body.get("text") or body.get("url") or "")
            urls = body.get("urls")
            if not isinstance(urls, list) or not urls:
                urls = core.extract_urls_from_text(raw_text)

            if not urls:
                self._send_json(400, {"ok": False, "error": "Không tìm thấy đường dẫn TikTok hợp lệ nào."})
                return

            urls = urls[:15]
            settings = core.load_settings()

            # Allow optional client-side cookies passed in request
            if body.get("sessionid"):
                sid = str(body["sessionid"]).strip()
                core.COOKIES_FILE.write_text(
                    "\n".join(
                        [
                            "# Netscape HTTP Cookie File",
                            f".tiktok.com\tTRUE\t/\tTRUE\t2147483647\tsessionid\t{sid}",
                            f".tiktok.com\tTRUE\t/\tTRUE\t2147483647\tsessionid_ss\t{sid}",
                            f".tiktok.com\tTRUE\t/\tTRUE\t2147483647\tsid_tt\t{sid}",
                        ]
                    )
                    + "\n",
                    encoding="utf-8",
                )
                settings["cookie_mode"] = "file"

            results = [None] * len(urls)
            max_workers = min(3, len(urls))
            with ThreadPoolExecutor(max_workers=max_workers) as pool:
                future_to_idx = {
                    pool.submit(core.resolve_single_tiktok_url, u, settings, False): idx
                    for idx, u in enumerate(urls)
                }
                for fut in as_completed(future_to_idx):
                    idx = future_to_idx[fut]
                    try:
                        results[idx] = fut.result()
                    except Exception as exc:
                        results[idx] = {"ok": False, "input_url": urls[idx], "error": str(exc)}

            self._send_json(
                200,
                {
                    "ok": True,
                    "total": len(results),
                    "items": results,
                },
            )
            return

        if path == "/api/settings":
            cookies_content = body.get("cookies_txt")
            if isinstance(cookies_content, str):
                if cookies_content.strip():
                    core.COOKIES_FILE.write_text(cookies_content.strip() + "\n", encoding="utf-8")
                elif body.get("clear_cookies"):
                    core.COOKIES_FILE.unlink(missing_ok=True)

            session_id = str(body.get("sessionid") or "").strip()
            if session_id:
                core.COOKIES_FILE.write_text(
                    "\n".join(
                        [
                            "# Netscape HTTP Cookie File",
                            f".tiktok.com\tTRUE\t/\tTRUE\t2147483647\tsessionid\t{session_id}",
                            f".tiktok.com\tTRUE\t/\tTRUE\t2147483647\tsessionid_ss\t{session_id}",
                            f".tiktok.com\tTRUE\t/\tTRUE\t2147483647\tsid_tt\t{session_id}",
                        ]
                    )
                    + "\n",
                    encoding="utf-8",
                )
                body["cookie_mode"] = "file"

            updated = core.save_settings(body)
            self._send_json(
                200,
                {
                    "ok": True,
                    "settings": updated,
                    "has_cookies_file": core.COOKIES_FILE.exists() and core.COOKIES_FILE.stat().st_size > 10,
                },
            )
            return

        self._send_json(404, {"ok": False, "error": "Endpoint không tồn tại"})
