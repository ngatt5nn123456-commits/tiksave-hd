from datetime import date
import requests
from backend.database import get_db, get_setting

ADDLIVETAG_MARKET_URL = "https://data.addlivetag.com/search/market.php"
ADDLIVETAG_PRODUCT_URL = "https://data.addlivetag.com/product-data/product-data.php"
ADDLIVETAG_BATCH_URL = "https://data.addlivetag.com/product-data/product-data-batch.php"


def _get_api_key(override_key: str | None = None) -> str:
    key = (override_key or "").strip()
    if not key or "••••" in key:
        key = get_setting("addlivetag_api_key", "").strip()
    if not key:
        raise ValueError(
            "Chưa cấu hình AddLiveTag / Sàn Cam API Key. Vui lòng nhập trong mục Cấu hình API."
        )
    return key


def filter_existing_item_ids(item_ids: list[int], api_key: str) -> set[int] | None:
    """
    Verifies which item_ids still exist on Shopee using AddLiveTag product-data-batch.php.
    Returns set of valid item_ids, or None if batch verification is temporarily unavailable.
    """
    if not item_ids:
        return set()
    valid_ids = set()
    try:
        for i in range(0, len(item_ids), 100):
            chunk = [str(x) for x in item_ids[i : i + 100]]
            resp = requests.post(
                ADDLIVETAG_BATCH_URL,
                json={"item_ids": chunk},
                headers={"X-API-Key": api_key, "Content-Type": "application/json"},
                timeout=25,
            )
            if resp.status_code != 200:
                return None
            bdata = resp.json()
            for entry in bdata.get("products") or []:
                pi = entry.get("productInfo") or {}
                if (
                    entry.get("status") in ("success", "stale")
                    and entry.get("dataSource") != "fallback"
                    and pi.get("price")
                    and float(pi.get("price") or 0) > 0
                ):
                    valid_ids.add(int(entry["itemId"]))
        return valid_ids
    except requests.RequestException:
        return None


def sync_addlivetag_market(
    keyword: str,
    category_id: int,
    limit: int = 20,
    sort: str = "revenue_30d",
    api_key: str | None = None,
) -> dict:
    """Fetches real Shopee market products from data.addlivetag.com/search/market.php and upserts them."""
    key = _get_api_key(api_key)
    resp = requests.get(
        ADDLIVETAG_MARKET_URL,
        params={
            "q": keyword.strip(),
            "limit": min(max(int(limit), 1), 100),
            "sort": sort,
        },
        headers={"X-API-Key": key},
        timeout=20,
    )
    if resp.status_code == 401 or resp.status_code == 403:
        raise ValueError("API Key AddLiveTag không hợp lệ hoặc đã hết hạn.")
    if resp.status_code == 429:
        raise RuntimeError("Đã vượt giới hạn tốc độ gọi API AddLiveTag (429). Vui lòng thử lại sau ít phút.")
    resp.raise_for_status()

    data = resp.json()
    if data.get("status") != "success":
        raise RuntimeError(data.get("message") or "Lỗi trả về từ AddLiveTag Market API.")

    raw_products = data.get("products") or []
    candidates = [
        p for p in raw_products
        if p.get("itemId") and p.get("productName") and float(p.get("price") or p.get("priceMin") or 0) > 0
    ]
    valid_ids = filter_existing_item_ids([int(p["itemId"]) for p in candidates], key)
    if valid_ids is not None:
        products = [p for p in candidates if int(p["itemId"]) in valid_ids]
    else:
        products = candidates
    skipped_count = len(raw_products) - len(products)

    today_str = date.today().isoformat()
    synced_count = 0
    normalized_items = []

    with get_db() as conn:
        cat_row = conn.execute("SELECT name, icon FROM categories WHERE id = ?", (category_id,)).fetchone()
        cat_name = cat_row["name"] if cat_row else "Ngành hàng"
        cat_icon = cat_row["icon"] if cat_row else "📦"

        for p in products:
            item_id = int(p["itemId"])
            shop_id = int(p.get("shopId") or 299999)
            shop_name = (p.get("shopName") or f"Shop #{shop_id}").strip()
            name = (p.get("productName") or f"Sản phẩm #{item_id}").strip()
            price = int(round(float(p.get("price") or p.get("priceMin") or 0)))
            orig_price = max(price, int(round(float(p.get("priceMax") or price))))

            comm_raw = float(p.get("commissionRate") or 0)
            comm_pct = round(comm_raw * 100.0 if comm_raw <= 1.0 else comm_raw, 2)

            sold_30d = int(p.get("sold30d") or p.get("sales") or 0)
            sold_7d = int(p.get("sold7d") or round(sold_30d / 4.2))
            historical_sold = int(p.get("historicalSold") or sold_30d)
            revenue_30d = int(p.get("revenue30d") or (sold_30d * price))
            revenue_7d = int(round(revenue_30d / 4.2)) if sold_30d > 0 else 0

            growth_raw = float(p.get("growth") or 0)
            growth_pct = round(growth_raw * 100.0 if abs(growth_raw) <= 5.0 else growth_raw, 1)

            rating = round(float(p.get("rating") or 4.8), 1)
            image_url = p.get("imageUrl") or ""
            product_url = p.get("productLink") or f"https://shopee.vn/product/{shop_id}/{item_id}"
            is_mall = 1 if "official" in shop_name.lower() or "mall" in shop_name.lower() else 0

            conn.execute(
                """
                INSERT INTO shops (shop_id, name, is_mall, rating, shop_url)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(shop_id) DO UPDATE SET
                    name = excluded.name,
                    rating = excluded.rating
                """,
                (shop_id, shop_name, is_mall, rating, f"https://shopee.vn/shop/{shop_id}"),
            )

            conn.execute(
                """
                INSERT INTO products (
                    item_id, shop_id, category_id, name, price, original_price,
                    commission_rate, historical_sold, sold_7d, sold_30d,
                    revenue_7d, revenue_30d, growth_rate_7d, rating, image_url,
                    product_url, affiliate_url, tags, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(item_id) DO UPDATE SET
                    name = excluded.name,
                    price = excluded.price,
                    original_price = excluded.original_price,
                    commission_rate = excluded.commission_rate,
                    historical_sold = excluded.historical_sold,
                    sold_7d = excluded.sold_7d,
                    sold_30d = excluded.sold_30d,
                    revenue_7d = excluded.revenue_7d,
                    revenue_30d = excluded.revenue_30d,
                    growth_rate_7d = excluded.growth_rate_7d,
                    rating = excluded.rating,
                    image_url = excluded.image_url,
                    product_url = excluded.product_url,
                    updated_at = CURRENT_TIMESTAMP
                """,
                (
                    item_id,
                    shop_id,
                    category_id,
                    name,
                    price,
                    orig_price,
                    comm_pct,
                    historical_sold,
                    sold_7d,
                    sold_30d,
                    revenue_7d,
                    revenue_30d,
                    growth_pct,
                    rating,
                    image_url,
                    product_url,
                    product_url,
                    keyword.strip(),
                ),
            )

            daily_sold = max(1, int(round(sold_30d / 30.0))) if sold_30d > 0 else 0
            conn.execute(
                """
                INSERT INTO product_snapshots (
                    item_id, snapshot_date, price, historical_sold, daily_sold, daily_revenue, review_count
                ) VALUES (?, ?, ?, ?, ?, ?, 0)
                ON CONFLICT(item_id, snapshot_date) DO UPDATE SET
                    price = excluded.price,
                    historical_sold = excluded.historical_sold,
                    daily_sold = excluded.daily_sold,
                    daily_revenue = excluded.daily_revenue
                """,
                (item_id, today_str, price, historical_sold, daily_sold, daily_sold * price),
            )
            synced_count += 1
            normalized_items.append(
                {
                    "item_id": item_id,
                    "shop_id": shop_id,
                    "category_id": category_id,
                    "name": name,
                    "price": price,
                    "original_price": orig_price,
                    "commission_rate": comm_pct,
                    "historical_sold": historical_sold,
                    "sold_7d": sold_7d,
                    "sold_30d": sold_30d,
                    "revenue_7d": revenue_7d,
                    "revenue_30d": revenue_30d,
                    "growth_rate_7d": growth_pct,
                    "rating": rating,
                    "review_count": 0,
                    "image_url": image_url,
                    "product_url": product_url,
                    "affiliate_url": product_url,
                    "tags": keyword.strip(),
                    "category_name": cat_name,
                    "category_icon": cat_icon,
                    "shop_name": shop_name,
                    "is_mall": bool(is_mall),
                    "shop_location": "Việt Nam",
                    "kol_count": 0,
                    "kol_views": 0,
                    "sparkline_14d": [daily_sold * price] * 14 if daily_sold > 0 else [],
                }
            )

    return {
        "synced_count": synced_count,
        "skipped_count": skipped_count,
        "keyword": keyword,
        "cached": bool(data.get("cached")),
        "products": normalized_items,
    }


def lookup_addlivetag_product(url_or_id: str, api_key: str | None = None) -> dict:
    """Looks up a single Shopee product by URL (including s.shopee.vn/vn.shp.ee) or item_id."""
    key = _get_api_key(api_key)
    val = url_or_id.strip()
    params = {"item_id": val} if val.isdigit() else {"url": val}

    resp = requests.get(
        ADDLIVETAG_PRODUCT_URL,
        params=params,
        headers={"X-API-Key": key},
        timeout=20,
    )
    if resp.status_code in (401, 403):
        raise ValueError("API Key AddLiveTag không hợp lệ hoặc đã hết hạn.")
    resp.raise_for_status()

    data = resp.json()
    info = data.get("productInfo")
    if data.get("status") != "success" or not info:
        raise ValueError(data.get("message") or "Không tìm thấy thông tin sản phẩm từ Sàn Cam API.")
    if info.get("dataSource") == "fallback" or not info.get("price") or float(info.get("price") or 0) <= 0:
        raise ValueError("Sản phẩm này không còn tồn tại hoặc đã ngừng bán trên Shopee.")

    price = int(round(float(info.get("price") or 0)))
    comm_amount = float(info.get("commission") or 0)
    comm_rate = round((comm_amount / price) * 100.0, 2) if price > 0 and comm_amount > 0 else 8.0
    cat_path = info.get("catPath") or []

    return {
        "item_id": int(info["itemId"]),
        "shop_id": int(info.get("shopId") or 299999),
        "shop_name": (info.get("shopName") or "").strip(),
        "name": (info.get("productName") or "").strip(),
        "price": price,
        "historical_sold": int(info.get("sales") or 0),
        "commission_rate": comm_rate,
        "rating": round(float(info.get("rating") or 4.8), 1),
        "image_url": info.get("imageUrl") or "",
        "product_url": info.get("productLink") or val,
        "tags": ", ".join(cat_path),
        "is_xtra": bool(info.get("isXtra")),
    }


def find_similar_across_shops(
    product_name: str,
    exclude_item_id: int = 0,
    exclude_shop_id: int = 0,
    target_price: int = 0,
    limit: int = 5,
    api_key: str | None = None,
) -> list[dict]:
    """
    Searches AddLiveTag Market API for up to 5 DIFFERENT Shopee shops selling the same/closest product,
    verifies they still exist on Shopee, and ranks by name similarity + sales.
    """
    import re

    key = _get_api_key(api_key)
    cleaned = re.sub(r"\[[^\]]*\]|\([^\)]*\)", " ", product_name or "")
    words = [w for w in re.split(r"\s+", cleaned.strip()) if w]
    target_tokens = {w.lower() for w in re.findall(r"\w+", (product_name or "").lower()) if len(w) > 1}

    queries = []
    if len(words) >= 6:
        queries.append(" ".join(words[:7]))
    if len(words) >= 3:
        queries.append(" ".join(words[:4]))
    if not queries and product_name:
        queries.append(product_name.strip()[:80])

    raw_candidates = []
    seen_items = {int(exclude_item_id)} if exclude_item_id else set()
    for q in queries:
        resp = requests.get(
            ADDLIVETAG_MARKET_URL,
            params={"q": q, "limit": 40, "sort": "revenue_30d"},
            headers={"X-API-Key": key},
            timeout=15,
        )
        if resp.status_code != 200:
            continue
        for p in resp.json().get("products") or []:
            iid = int(p.get("itemId") or 0)
            sid = int(p.get("shopId") or 0)
            price = int(round(float(p.get("price") or p.get("priceMin") or 0)))
            if not iid or iid in seen_items or sid == int(exclude_shop_id or 0) or price <= 0:
                continue
            seen_items.add(iid)
            raw_candidates.append(p)
        if len(raw_candidates) >= 15:
            break

    # Rank by lexical similarity with original product name + revenue weight
    scored = []
    for p in raw_candidates:
        cand_name = (p.get("productName") or "").strip()
        cand_tokens = {w.lower() for w in re.findall(r"\w+", cand_name.lower()) if len(w) > 1}
        if target_tokens and cand_tokens:
            overlap = len(target_tokens & cand_tokens) / len(target_tokens | cand_tokens)
        else:
            overlap = 0.0
        scored.append((overlap, int(p.get("revenue30d") or 0), p))

    scored.sort(key=lambda x: (round(x[0], 2), x[1]), reverse=True)

    # Deduplicate by shopId first (take top ~10 different shops to batch-verify existence)
    unique_shop_candidates = []
    seen_shops = {int(exclude_shop_id)} if exclude_shop_id else set()
    for overlap, _, p in scored:
        sid = int(p.get("shopId") or 0)
        if sid in seen_shops:
            continue
        seen_shops.add(sid)
        unique_shop_candidates.append((overlap, p))
        if len(unique_shop_candidates) >= max(10, limit * 2):
            break

    valid_ids = filter_existing_item_ids([int(p["itemId"]) for _, p in unique_shop_candidates], key)

    results = []
    for overlap, p in unique_shop_candidates:
        iid = int(p["itemId"])
        if valid_ids is not None and iid not in valid_ids:
            continue
        sid = int(p.get("shopId") or 0)
        price = int(round(float(p.get("price") or p.get("priceMin") or 0)))
        comm_raw = float(p.get("commissionRate") or 0)
        comm_pct = round(comm_raw * 100.0 if comm_raw <= 1.0 else comm_raw, 2)
        price_diff_pct = (
            round(((price - target_price) / target_price) * 100.0, 1)
            if target_price > 0
            else 0.0
        )
        results.append(
            {
                "item_id": iid,
                "shop_id": sid,
                "shop_name": (p.get("shopName") or f"Shop #{sid}").strip(),
                "name": (p.get("productName") or "").strip(),
                "price": price,
                "price_diff_pct": price_diff_pct,
                "commission_rate": comm_pct,
                "sold_30d": int(p.get("sold30d") or p.get("sales") or 0),
                "revenue_30d": int(p.get("revenue30d") or 0),
                "rating": round(float(p.get("rating") or 4.8), 1),
                "product_url": p.get("productLink") or f"https://shopee.vn/product/{sid}/{iid}",
                "similarity_pct": min(99.0, max(55.0, round(overlap * 125.0, 1))),
            }
        )
        if len(results) >= limit:
            break

    return results
