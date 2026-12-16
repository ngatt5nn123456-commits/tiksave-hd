import hashlib
import json
import time
import requests
from backend.database import get_db, get_setting
from backend.snapshot_service import record_product_snapshot

SHOPEE_AFFILIATE_ENDPOINT = "https://open-api.affiliate.shopee.vn/graphql"


def build_shopee_signature(app_id: str, app_secret: str, payload_str: str, timestamp: int | None = None) -> tuple[str, int]:
    """
    Generates official Shopee Affiliate Open API v2 Authorization header:
    Authorization: SHA256 Credential={AppId}, Timestamp={Timestamp}, Signature={SHA256(AppId + Timestamp + Payload + Secret)}
    """
    ts = timestamp if timestamp is not None else int(time.time())
    factor = f"{app_id}{ts}{payload_str}{app_secret}"
    signature = hashlib.sha256(factor.encode("utf-8")).hexdigest()
    header = f"SHA256 Credential={app_id}, Timestamp={ts}, Signature={signature}"
    return header, ts


def sync_shopee_affiliate_products(keyword: str, category_id: int, limit: int = 20) -> dict:
    """
    Fetches live product offers from Shopee Affiliate Open API v2 and upserts them into local analytics DB.
    Requires shopee_app_id and shopee_app_secret configured in app_settings.
    """
    app_id = get_setting("shopee_app_id", "").strip()
    app_secret = get_setting("shopee_app_secret", "").strip()
    if not app_id or not app_secret:
        raise ValueError(
            "Chưa cấu hình Shopee Affiliate AppId & Secret. Vui lòng nhập trong mục Cấu hình API."
        )

    graphql_query = """
    query ProductOfferQuery($keyword: String, $limit: Int) {
      productOfferV2(keyword: $keyword, sortType: 2, limit: $limit) {
        nodes {
          itemId
          shopId
          shopName
          productName
          priceMin
          priceMax
          commissionRate
          sales
          ratingStar
          imageUrl
          productLink
          offerLink
        }
      }
    }
    """
    body_obj = {
        "query": graphql_query,
        "variables": {"keyword": keyword, "limit": min(max(limit, 1), 50)},
    }
    payload_str = json.dumps(body_obj, separators=(",", ":"), ensure_ascii=False)
    auth_header, _ = build_shopee_signature(app_id, app_secret, payload_str)

    resp = requests.post(
        SHOPEE_AFFILIATE_ENDPOINT,
        data=payload_str.encode("utf-8"),
        headers={
            "Content-Type": "application/json; charset=utf-8",
            "Authorization": auth_header,
        },
        timeout=20,
    )
    resp.raise_for_status()
    data = resp.json()
    if "errors" in data and data["errors"]:
        err_msg = data["errors"][0].get("message", "Shopee GraphQL API error")
        raise RuntimeError(f"Lỗi từ Shopee Affiliate API: {err_msg}")

    nodes = (((data.get("data") or {}).get("productOfferV2") or {}).get("nodes")) or []
    synced_items = []

    with get_db() as conn:
        for node in nodes:
            item_id = int(node["itemId"])
            shop_id = int(node["shopId"])
            shop_name = node.get("shopName") or f"Shopee Shop {shop_id}"
            name = node.get("productName") or f"Sản phẩm {item_id}"
            price = int(float(node.get("priceMin") or 0))
            orig_price = max(price, int(float(node.get("priceMax") or price)))
            comm_raw = float(node.get("commissionRate") or 0)
            comm_pct = round(comm_raw * 100.0 if comm_raw <= 1.0 else comm_raw, 2)
            sales = int(node.get("sales") or 0)
            rating = round(float(node.get("ratingStar") or 4.8), 1)
            image_url = node.get("imageUrl") or ""
            product_link = node.get("productLink") or f"https://shopee.vn/product/{shop_id}/{item_id}"
            offer_link = node.get("offerLink") or product_link

            conn.execute(
                """
                INSERT INTO shops (shop_id, name, is_mall, rating, shop_url)
                VALUES (?, ?, 0, ?, ?)
                ON CONFLICT(shop_id) DO UPDATE SET
                    name = excluded.name,
                    rating = excluded.rating
                """,
                (shop_id, shop_name, rating, f"https://shopee.vn/shop/{shop_id}"),
            )

            conn.execute(
                """
                INSERT INTO products (
                    item_id, shop_id, category_id, name, price, original_price,
                    commission_rate, historical_sold, rating, image_url,
                    product_url, affiliate_url, tags, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(item_id) DO UPDATE SET
                    name = excluded.name,
                    price = excluded.price,
                    original_price = excluded.original_price,
                    commission_rate = excluded.commission_rate,
                    historical_sold = excluded.historical_sold,
                    rating = excluded.rating,
                    image_url = excluded.image_url,
                    product_url = excluded.product_url,
                    affiliate_url = excluded.affiliate_url,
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
                    sales,
                    rating,
                    image_url,
                    product_link,
                    offer_link,
                    keyword,
                ),
            )
            synced_items.append((item_id, price, sales))

    for item_id, price, sales in synced_items:
        record_product_snapshot(item_id=item_id, price=price, historical_sold=sales)

    return {"synced_count": len(synced_items), "keyword": keyword, "category_id": category_id}


def upsert_manual_product(payload: dict) -> dict:
    """Allows importing or adding a Shopee product manually (or via CSV) without needing API credentials."""
    item_id = int(payload["item_id"])
    shop_id = int(payload.get("shop_id") or 299999)
    shop_name = (payload.get("shop_name") or f"Shop #{shop_id}").strip()
    category_id = int(payload["category_id"])
    name = payload["name"].strip()
    price = int(payload["price"])
    original_price = max(price, int(payload.get("original_price") or price))
    commission_rate = float(payload.get("commission_rate") or 10.0)
    historical_sold = int(payload.get("historical_sold") or 0)
    rating = float(payload.get("rating") or 4.9)
    tags = (payload.get("tags") or "").strip()
    product_url = (payload.get("product_url") or f"https://shopee.vn/product/{shop_id}/{item_id}").strip()
    affiliate_url = (payload.get("affiliate_url") or product_url).strip()

    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO shops (shop_id, name, is_mall, rating, shop_url)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(shop_id) DO UPDATE SET name = excluded.name
            """,
            (shop_id, shop_name, int(bool(payload.get("is_mall", False))), rating, f"https://shopee.vn/shop/{shop_id}"),
        )

        conn.execute(
            """
            INSERT INTO products (
                item_id, shop_id, category_id, name, price, original_price,
                commission_rate, historical_sold, rating, product_url, affiliate_url, tags, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(item_id) DO UPDATE SET
                category_id = excluded.category_id,
                name = excluded.name,
                price = excluded.price,
                original_price = excluded.original_price,
                commission_rate = excluded.commission_rate,
                historical_sold = excluded.historical_sold,
                product_url = excluded.product_url,
                affiliate_url = excluded.affiliate_url,
                tags = excluded.tags,
                updated_at = CURRENT_TIMESTAMP
            """,
            (
                item_id,
                shop_id,
                category_id,
                name,
                price,
                original_price,
                commission_rate,
                historical_sold,
                rating,
                product_url,
                affiliate_url,
                tags,
            ),
        )

    record_product_snapshot(item_id=item_id, price=price, historical_sold=historical_sold)
    return {"item_id": item_id, "product_url": product_url}
