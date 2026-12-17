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
from backend.addlivetag_client import find_similar_across_shops, lookup_addlivetag_product, sync_addlivetag_market
from backend.database import get_all_settings_masked, init_db, set_setting
from backend.exporter import generate_excel_report
from backend.kol_tracker import (
    bulk_import_kol_csv,
    create_or_update_kol,
    parse_shopee_ids_from_url,
    scan_and_record_kol_post,
    scan_youtube_channel_for_shopee_links,
)
from backend.queries import (
    query_kols,
    query_overview,
    query_product_detail,
    query_products,
)
from backend.seed_data import seed_if_empty
from backend.shopee_affiliate import sync_shopee_affiliate_products, upsert_manual_product
from backend.similarity_engine import refresh_gemini_embeddings


def _ensure_shopee_db():
    init_db()
    seed_if_empty()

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

        if path.startswith("/api/shopee/"):
            _ensure_shopee_db()
            flat_qs = {k: v[0] for k, v in qs.items() if v}
            try:
                if path == "/api/shopee/overview":
                    self._send_json(200, query_overview())
                elif path == "/api/shopee/products":
                    self._send_json(200, {"items": query_products(flat_qs)})
                elif path.startswith("/api/shopee/products/"):
                    item_str = path.split("/api/shopee/products/", 1)[1].strip("/")
                    if not item_str.isdigit():
                        self._send_json(400, {"error": "Mã sản phẩm không hợp lệ"})
                        return
                    detail = query_product_detail(int(item_str))
                    if not detail:
                        self._send_json(404, {"error": "Không tìm thấy sản phẩm"})
                        return
                    self._send_json(200, detail)
                elif path == "/api/shopee/kols":
                    self._send_json(200, {"items": query_kols()})
                elif path == "/api/shopee/settings":
                    self._send_json(200, get_all_settings_masked())
                elif path == "/api/shopee/export/excel":
                    cat_id = int(flat_qs["category_id"]) if flat_qs.get("category_id", "").isdigit() else None
                    search = flat_qs.get("search", "")
                    xlsx_bytes = generate_excel_report(category_id=cat_id, search=search)
                    self.send_response(200)
                    self.send_header(
                        "Content-Type",
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    )
                    self.send_header("Content-Disposition", 'attachment; filename="shopee_analytics.xlsx"')
                    self.send_header("Content-Length", str(len(xlsx_bytes)))
                    self.end_headers()
                    self.wfile.write(xlsx_bytes)
                else:
                    self._send_json(404, {"error": "Endpoint Shopee không tồn tại"})
            except Exception as exc:
                self._send_json(500, {"error": str(exc)})
            return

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

        if path.startswith("/api/shopee/"):
            _ensure_shopee_db()
            try:
                if path == "/api/shopee/products/manual":
                    if body.get("product_url") and not body.get("item_id"):
                        s_id, i_id = parse_shopee_ids_from_url(body["product_url"])
                        if i_id:
                            body["item_id"] = i_id
                        if s_id and not body.get("shop_id"):
                            body["shop_id"] = s_id
                    if not body.get("item_id") or not body.get("name"):
                        self._send_json(400, {"error": "Cần nhập Link Shopee hợp lệ và Tên sản phẩm."})
                        return
                    res = upsert_manual_product(body)
                    self._send_json(200, {"ok": True, **res})
                elif path == "/api/shopee/sync/shopee":
                    keyword = (body.get("keyword") or "").strip()
                    category_id = int(body.get("category_id") or 101)
                    limit = int(body.get("limit") or 20)
                    if not keyword:
                        self._send_json(400, {"error": "Vui lòng nhập từ khóa ngành hàng cần đồng bộ."})
                        return
                    res = sync_shopee_affiliate_products(keyword=keyword, category_id=category_id, limit=limit)
                    self._send_json(200, {"ok": True, **res})
                elif path == "/api/shopee/sync/addlivetag":
                    keyword = (body.get("keyword") or "").strip()
                    category_id = int(body.get("category_id") or 101)
                    limit = int(body.get("limit") or 20)
                    sort = (body.get("sort") or "revenue_30d").strip()
                    if not keyword:
                        self._send_json(400, {"error": "Vui lòng nhập từ khóa sản phẩm/ngành hàng cần lấy."})
                        return
                    res = sync_addlivetag_market(
                        keyword=keyword,
                        category_id=category_id,
                        limit=limit,
                        sort=sort,
                        api_key=body.get("api_key"),
                    )
                    self._send_json(200, {"ok": True, **res})
                elif path == "/api/shopee/addlivetag/lookup":
                    url_or_id = (body.get("url") or body.get("item_id") or "").strip()
                    if not url_or_id:
                        self._send_json(400, {"error": "Vui lòng dán link Shopee hoặc nhập Item ID."})
                        return
                    info = lookup_addlivetag_product(url_or_id, api_key=body.get("api_key"))
                    self._send_json(200, {"ok": True, "product": info})
                elif path == "/api/shopee/addlivetag/similar-shops":
                    name = (body.get("name") or "").strip()
                    if not name:
                        self._send_json(400, {"error": "Thiếu tên sản phẩm để tìm shop tương tự."})
                        return
                    items = find_similar_across_shops(
                        product_name=name,
                        exclude_item_id=int(body.get("item_id") or 0),
                        exclude_shop_id=int(body.get("shop_id") or 0),
                        target_price=int(body.get("price") or 0),
                        limit=int(body.get("limit") or 5),
                        api_key=body.get("api_key"),
                    )
                    self._send_json(200, {"ok": True, "items": items})
                elif path == "/api/shopee/kols":
                    if not body.get("name") or not body.get("handle"):
                        self._send_json(400, {"error": "Vui lòng nhập tên và handle của KOL."})
                        return
                    kol = create_or_update_kol(body)
                    self._send_json(200, {"ok": True, "kol": kol})
                elif path == "/api/shopee/kols/scan-text":
                    res = scan_and_record_kol_post(body)
                    self._send_json(200, {"ok": True, **res})
                elif path == "/api/shopee/kols/import-csv":
                    res = bulk_import_kol_csv(body.get("csv_text") or "")
                    self._send_json(200, {"ok": True, **res})
                elif path == "/api/shopee/kols/scan-youtube":
                    kol_id = int(body["kol_id"])
                    channel_id = (body.get("youtube_channel_id") or "").strip()
                    if not channel_id:
                        self._send_json(400, {"error": "Vui lòng nhập YouTube Channel ID (ví dụ UC...)."})
                        return
                    res = scan_youtube_channel_for_shopee_links(
                        kol_id=kol_id,
                        youtube_channel_id=channel_id,
                        max_videos=int(body.get("max_videos") or 10),
                    )
                    self._send_json(200, {"ok": True, **res})
                elif path == "/api/shopee/settings":
                    for k in (
                        "shopee_app_id",
                        "shopee_app_secret",
                        "youtube_api_key",
                        "gemini_api_key",
                        "addlivetag_api_key",
                        "shopee_affiliate_id",
                        "shopee_sub_id",
                    ):
                        if k in body and isinstance(body[k], str):
                            val = body[k].strip()
                            if "••••" not in val:
                                set_setting(k, val)
                    self._send_json(200, {"ok": True, "settings": get_all_settings_masked()})
                elif path == "/api/shopee/ai/embed":
                    count = refresh_gemini_embeddings()
                    self._send_json(200, {"ok": True, "embedded_products": count})
                else:
                    self._send_json(404, {"error": "Endpoint Shopee không tồn tại"})
            except ValueError as ve:
                self._send_json(400, {"error": str(ve)})
            except Exception as exc:
                self._send_json(500, {"error": str(exc)})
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
