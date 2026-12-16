from backend.database import get_db
from backend.similarity_engine import get_similar_products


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
        "revenue_30d": "revenue_30d",
        "sold_30d": "sold_30d",
        "growth_rate_7d": "growth_rate_7d",
        "kol_count": "kol_count",
        "price": "price",
        "commission_rate": "commission_rate",
        "historical_sold": "historical_sold",
    }
    order_col = allowed_sorts.get(sort_by, "revenue_30d")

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

    sql += f" ORDER BY {order_col} {sort_dir}"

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
