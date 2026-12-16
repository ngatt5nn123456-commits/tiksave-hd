import json
import mimetypes
import os
import sys
import webbrowser
from datetime import datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from backend.database import (
    get_all_settings_masked,
    get_db,
    init_db,
    set_setting,
)
from backend.exporter import generate_excel_report
from backend.kol_tracker import (
    create_or_update_kol,
    parse_shopee_ids_from_url,
    scan_and_record_kol_post,
    scan_youtube_channel_for_shopee_links,
)
from backend.seed_data import seed_if_empty
from backend.shopee_affiliate import sync_shopee_affiliate_products, upsert_manual_product
from backend.similarity_engine import get_similar_products, refresh_gemini_embeddings

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"


def query_overview() -> dict:
    with get_db() as conn:
        totals = conn.execute(
            """
            SELECT
                COUNT(*) AS total_products,
                COALESCE(SUM(sold_30d), 0) AS total_sold_30d,
                COALESCE(SUM(revenue_30d), 0) AS total_revenue_30d,
                COALESCE(AVG(commission_rate), 0) AS avg_commission
            FROM products
            """
        ).fetchone()
        kol_totals = conn.execute(
            """
            SELECT
                (SELECT COUNT(*) FROM kols) AS total_kols,
                (SELECT COUNT(*) FROM kol_promotions) AS total_promotions,
                (SELECT COALESCE(SUM(views), 0) FROM kol_promotions) AS total_kol_views
            """
        ).fetchone()

        categories = conn.execute(
            """
            SELECT c.id, c.slug, c.name, c.icon, c.description,
                   COUNT(p.item_id) AS product_count,
                   COALESCE(SUM(p.sold_30d), 0) AS sold_30d,
                   COALESCE(SUM(p.revenue_30d), 0) AS revenue_30d,
                   (SELECT COUNT(DISTINCT kp.kol_id)
                    FROM kol_promotions kp
                    JOIN products p2 ON p2.item_id = kp.item_id
                    WHERE p2.category_id = c.id) AS kol_count
            FROM categories c
            LEFT JOIN products p ON p.category_id = c.id
            GROUP BY c.id
            ORDER BY revenue_30d DESC
            """
        ).fetchall()

        daily_trend = conn.execute(
            """
            SELECT snapshot_date AS date,
                   SUM(daily_sold) AS sold,
                   SUM(daily_revenue) AS revenue
            FROM product_snapshots
            GROUP BY snapshot_date
            ORDER BY snapshot_date ASC
            """
        ).fetchall()

    return {
        "kpis": {
            "total_products": totals["total_products"],
            "total_sold_30d": totals["total_sold_30d"],
            "total_revenue_30d": totals["total_revenue_30d"],
            "avg_commission": round(float(totals["avg_commission"] or 0), 1),
            "total_kols": kol_totals["total_kols"],
            "total_promotions": kol_totals["total_promotions"],
            "total_kol_views": kol_totals["total_kol_views"],
        },
        "categories": [dict(r) for r in categories],
        "market_trend_30d": [dict(r) for r in daily_trend],
    }


def query_products(params: dict) -> list[dict]:
    category_id = params.get("category_id")
    search = (params.get("search") or "").strip()
    min_price = params.get("min_price")
    max_price = params.get("max_price")
    min_kols = params.get("min_kols")
    mall_only = params.get("mall_only") == "1"
    sort_by = params.get("sort_by") or "revenue_30d"
    sort_dir = "ASC" if (params.get("sort_dir") or "desc").lower() == "asc" else "DESC"

    allowed_sorts = {
        "revenue_30d": "p.revenue_30d",
        "sold_30d": "p.sold_30d",
        "growth_rate_7d": "p.growth_rate_7d",
        "kol_count": "kol_count",
        "price": "p.price",
        "commission_rate": "p.commission_rate",
        "historical_sold": "p.historical_sold",
    }
    order_col = allowed_sorts.get(sort_by, "p.revenue_30d")

    sql = """
        SELECT p.item_id, p.shop_id, p.category_id, p.name, p.price, p.original_price,
               p.commission_rate, p.historical_sold, p.sold_7d, p.sold_30d,
               p.revenue_7d, p.revenue_30d, p.growth_rate_7d, p.rating, p.review_count,
               p.image_url, p.product_url, p.affiliate_url, p.tags,
               c.name AS category_name, c.icon AS category_icon,
               s.name AS shop_name, s.is_mall, s.location AS shop_location,
               (SELECT COUNT(DISTINCT kp.kol_id) FROM kol_promotions kp WHERE kp.item_id = p.item_id) AS kol_count,
               (SELECT COALESCE(SUM(kp.views), 0) FROM kol_promotions kp WHERE kp.item_id = p.item_id) AS kol_views
        FROM products p
        JOIN categories c ON c.id = p.category_id
        JOIN shops s ON s.shop_id = p.shop_id
        WHERE 1=1
    """
    bind = []
    if category_id and str(category_id).isdigit():
        sql += " AND p.category_id = ?"
        bind.append(int(category_id))
    if search:
        sql += " AND (LOWER(p.name) LIKE ? OR LOWER(p.tags) LIKE ? OR LOWER(s.name) LIKE ?)"
        kw = f"%{search.lower()}%"
        bind.extend([kw, kw, kw])
    if min_price and str(min_price).isdigit():
        sql += " AND p.price >= ?"
        bind.append(int(min_price))
    if max_price and str(max_price).isdigit():
        sql += " AND p.price <= ?"
        bind.append(int(max_price))
    if mall_only:
        sql += " AND s.is_mall = 1"

    sql = f"SELECT * FROM ({sql}) AS sub WHERE 1=1"
    if min_kols and str(min_kols).isdigit():
        sql += " AND kol_count >= ?"
        bind.append(int(min_kols))

    sql += f" ORDER BY {order_col.replace('p.', '')} {sort_dir}"

    with get_db() as conn:
        rows = [dict(r) for r in conn.execute(sql, bind).fetchall()]
        item_ids = [r["item_id"] for r in rows]
        spark_map = {iid: [] for iid in item_ids}
        if item_ids:
            placeholders = ",".join("?" for _ in item_ids)
            snaps = conn.execute(
                f"""
                SELECT item_id, snapshot_date, daily_revenue
                FROM product_snapshots
                WHERE item_id IN ({placeholders})
                ORDER BY snapshot_date ASC
                """,
                item_ids,
            ).fetchall()
            for s in snaps:
                spark_map[s["item_id"]].append(s["daily_revenue"])

    for r in rows:
        r["is_mall"] = bool(r["is_mall"])
        r["sparkline_14d"] = spark_map.get(r["item_id"], [])[-14:]
    return rows


def query_product_detail(item_id: int) -> dict | None:
    with get_db() as conn:
        row = conn.execute(
            """
            SELECT p.*, c.name AS category_name, c.icon AS category_icon,
                   s.name AS shop_name, s.is_mall, s.location AS shop_location, s.shop_url
            FROM products p
            JOIN categories c ON c.id = p.category_id
            JOIN shops s ON s.shop_id = p.shop_id
            WHERE p.item_id = ?
            """,
            (item_id,),
        ).fetchone()
        if not row:
            return None

        snapshots = conn.execute(
            """
            SELECT snapshot_date AS date, price, historical_sold, daily_sold, daily_revenue, review_count
            FROM product_snapshots
            WHERE item_id = ?
            ORDER BY snapshot_date ASC
            """,
            (item_id,),
        ).fetchall()

        kols = conn.execute(
            """
            SELECT kp.id AS promo_id, kp.content_title, kp.content_url, kp.affiliate_short_url,
                   kp.platform, kp.views, kp.likes, kp.estimated_clicks, kp.published_at,
                   k.id AS kol_id, k.name AS kol_name, k.handle, k.followers,
                   k.channel_url, k.avatar_color, k.category_focus
            FROM kol_promotions kp
            JOIN kols k ON k.id = kp.kol_id
            WHERE kp.item_id = ?
            ORDER BY kp.views DESC
            """,
            (item_id,),
        ).fetchall()

    prod = dict(row)
    prod["is_mall"] = bool(prod["is_mall"])
    prod.pop("embedding_json", None)

    distinct_kol_ids = {k["kol_id"] for k in kols}
    prod["kol_count"] = len(distinct_kol_ids)
    prod["snapshots_30d"] = [dict(s) for s in snapshots]
    prod["kol_promotions"] = [dict(k) for k in kols]
    prod["similar_products"] = get_similar_products(item_id, limit=6)
    return prod


def query_kols() -> list[dict]:
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT k.*,
                   COUNT(DISTINCT kp.item_id) AS product_count,
                   COUNT(kp.id) AS post_count,
                   COALESCE(SUM(kp.views), 0) AS total_views,
                   COALESCE(SUM(kp.estimated_clicks), 0) AS total_clicks
            FROM kols k
            LEFT JOIN kol_promotions kp ON kp.kol_id = k.id
            GROUP BY k.id
            ORDER BY total_views DESC, k.followers DESC
            """
        ).fetchall()
    return [dict(r) for r in rows]


class AnalyticsRequestHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        # Keep console logs clean
        sys.stdout.write(f"[{datetime.now().strftime('%H:%M:%S')}] {fmt % args}\n")

    def _send_json(self, payload: dict | list, status: int = 200) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _read_json_body(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        body = self.rfile.read(length).decode("utf-8")
        return json.loads(body) if body else {}

    def _serve_static(self, rel_path: str) -> None:
        if rel_path in ("", "/"):
            rel_path = "index.html"
        else:
            rel_path = rel_path.lstrip("/")

        target = (STATIC_DIR / rel_path).resolve()
        if not str(target).startswith(str(STATIC_DIR.resolve())) or not target.is_file():
            self.send_error(HTTPStatus.NOT_FOUND, "File not found")
            return

        ctype, _ = mimetypes.guess_type(str(target))
        if not ctype:
            ctype = "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
            ctype += "; charset=utf-8"

        content = target.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        qs = {k: v[0] for k, v in parse_qs(parsed.query).items() if v}

        try:
            if path == "/api/overview":
                self._send_json(query_overview())
            elif path == "/api/products":
                self._send_json({"items": query_products(qs)})
            elif path.startswith("/api/products/"):
                item_str = path.split("/api/products/", 1)[1].strip("/")
                if not item_str.isdigit():
                    self._send_json({"error": "Mã sản phẩm không hợp lệ"}, 400)
                    return
                detail = query_product_detail(int(item_str))
                if not detail:
                    self._send_json({"error": "Không tìm thấy sản phẩm"}, 404)
                    return
                self._send_json(detail)
            elif path == "/api/kols":
                self._send_json({"items": query_kols()})
            elif path == "/api/settings":
                self._send_json(get_all_settings_masked())
            elif path == "/api/export/excel":
                cat_id = int(qs["category_id"]) if qs.get("category_id", "").isdigit() else None
                search = qs.get("search", "")
                xlsx_bytes = generate_excel_report(category_id=cat_id, search=search)
                filename = f"shopee_analytics_{datetime.now().strftime('%Y%m%d_%H%M')}.xlsx"
                self.send_response(HTTPStatus.OK)
                self.send_header(
                    "Content-Type",
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
                self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
                self.send_header("Content-Length", str(len(xlsx_bytes)))
                self.end_headers()
                self.wfile.write(xlsx_bytes)
            else:
                self._serve_static(path)
        except Exception as exc:
            self._send_json({"error": str(exc)}, 500)

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path
        try:
            body = self._read_json_body()

            if path == "/api/products/manual":
                # Auto-extract shop_id & item_id if user pasted a Shopee product link
                if body.get("product_url") and not body.get("item_id"):
                    s_id, i_id = parse_shopee_ids_from_url(body["product_url"])
                    if i_id:
                        body["item_id"] = i_id
                    if s_id and not body.get("shop_id"):
                        body["shop_id"] = s_id
                if not body.get("item_id") or not body.get("name"):
                    self._send_json({"error": "Cần nhập Link Shopee hợp lệ (hoặc Item ID) và Tên sản phẩm."}, 400)
                    return
                res = upsert_manual_product(body)
                self._send_json({"ok": True, **res})

            elif path == "/api/sync/shopee":
                keyword = (body.get("keyword") or "").strip()
                category_id = int(body.get("category_id") or 101)
                limit = int(body.get("limit") or 20)
                if not keyword:
                    self._send_json({"error": "Vui lòng nhập từ khóa ngành hàng cần đồng bộ."}, 400)
                    return
                res = sync_shopee_affiliate_products(keyword=keyword, category_id=category_id, limit=limit)
                self._send_json({"ok": True, **res})

            elif path == "/api/kols":
                if not body.get("name") or not body.get("handle"):
                    self._send_json({"error": "Vui lòng nhập tên và handle của KOL."}, 400)
                    return
                kol = create_or_update_kol(body)
                self._send_json({"ok": True, "kol": kol})

            elif path == "/api/kols/scan-text":
                res = scan_and_record_kol_post(body)
                self._send_json({"ok": True, **res})

            elif path == "/api/kols/scan-youtube":
                kol_id = int(body["kol_id"])
                channel_id = (body.get("youtube_channel_id") or "").strip()
                if not channel_id:
                    self._send_json({"error": "Vui lòng nhập YouTube Channel ID (ví dụ UC...)."}, 400)
                    return
                res = scan_youtube_channel_for_shopee_links(
                    kol_id=kol_id,
                    youtube_channel_id=channel_id,
                    max_videos=int(body.get("max_videos") or 10),
                )
                self._send_json({"ok": True, **res})

            elif path == "/api/settings":
                for k in ("shopee_app_id", "shopee_app_secret", "youtube_api_key", "gemini_api_key"):
                    if k in body and isinstance(body[k], str):
                        val = body[k].strip()
                        # Ignore masked placeholder values
                        if "••••" not in val:
                            set_setting(k, val)
                self._send_json({"ok": True, "settings": get_all_settings_masked()})

            elif path == "/api/ai/embed":
                count = refresh_gemini_embeddings()
                self._send_json({"ok": True, "embedded_products": count})

            else:
                self._send_json({"error": "Endpoint không tồn tại"}, 404)
        except ValueError as ve:
            self._send_json({"error": str(ve)}, 400)
        except Exception as exc:
            self._send_json({"error": str(exc)}, 500)


def create_server(host: str = "127.0.0.1", port: int = 8686) -> ThreadingHTTPServer:
    init_db()
    seed_if_empty()
    return ThreadingHTTPServer((host, port), AnalyticsRequestHandler)


def main():
    port = int(os.environ.get("PORT", "8686"))
    host = os.environ.get("HOST", "127.0.0.1")
    no_browser = "--no-browser" in sys.argv

    server = create_server(host=host, port=port)
    url = f"http://{host}:{port}"
    print("=" * 64)
    print("  SHOPEE ANALYTICS & KOL TRACKER (MÔ HÌNH KALODATA)")
    print(f"  Đang chạy tại: {url}")
    print("  Nhấn Ctrl+C để dừng chương trình.")
    print("=" * 64)

    if not no_browser:
        try:
            webbrowser.open(url)
        except Exception:
            pass

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nĐã dừng máy chủ.")
        server.server_close()


if __name__ == "__main__":
    main()
