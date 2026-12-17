import csv
import io
import re
from datetime import date
from urllib.parse import unquote
import requests
from backend.database import get_db, get_setting

# Regex patterns for all standard Shopee product & affiliate URL formats
URL_EXTRACT_RE = re.compile(
    r"https?://(?:s\.shopee\.vn|(?:vn\.)?shp\.ee|(?:www\.)?shopee\.vn)/[^\s<>\"')\]]+",
    re.IGNORECASE,
)

# 1) https://shopee.vn/Ten-San-Pham-i.200101.310001
SLUG_ITEM_RE = re.compile(r"-i\.(\d+)\.(\d+)", re.IGNORECASE)
# 2) https://shopee.vn/product/200101/310001 or universal-link/product/200101/310001
PRODUCT_PATH_RE = re.compile(r"/product/(\d+)/(\d+)", re.IGNORECASE)
# 3) Query/encoded param item_id or aff-<shop_id>-<item_id>
AFF_PATTERN_RE = re.compile(r"aff-(\d+)-(\d+)", re.IGNORECASE)
KOL_SHORT_RE = re.compile(r"kol\d+p(\d+)", re.IGNORECASE)


def parse_shopee_ids_from_url(url: str) -> tuple[int | None, int | None]:
    """Extracts (shop_id, item_id) directly from a full or decoded Shopee URL."""
    decoded = unquote(url)
    for pattern in (SLUG_ITEM_RE, PRODUCT_PATH_RE, AFF_PATTERN_RE):
        m = pattern.search(decoded)
        if m:
            return int(m.group(1)), int(m.group(2))

    m_kol = KOL_SHORT_RE.search(decoded)
    if m_kol:
        return None, int(m_kol.group(1))
    return None, None


def resolve_short_shopee_url(url: str, timeout: float = 8.0) -> str:
    """Follows standard HTTP redirect headers on short affiliate URLs (s.shopee.vn / shp.ee) to obtain target URL."""
    shop_id, item_id = parse_shopee_ids_from_url(url)
    if item_id is not None:
        return url

    try:
        resp = requests.head(
            url,
            allow_redirects=True,
            timeout=timeout,
            headers={"User-Agent": "ShopeeAffiliateLinkResolver/1.0"},
        )
        if resp.url and resp.url != url:
            return resp.url
    except requests.RequestException:
        pass
    return url


def extract_shopee_items_from_text(text: str, resolve_network: bool = True) -> list[dict]:
    """Scans text (video description, post caption, comment) and extracts resolved Shopee product references."""
    raw_urls = URL_EXTRACT_RE.findall(text or "")
    results = []
    seen = set()

    for raw_url in raw_urls:
        clean_url = raw_url.rstrip(".,;!?")
        resolved_url = resolve_short_shopee_url(clean_url) if resolve_network else clean_url
        shop_id, item_id = parse_shopee_ids_from_url(resolved_url)
        key = (clean_url, item_id)
        if key in seen:
            continue
        seen.add(key)
        results.append(
            {
                "original_url": clean_url,
                "resolved_url": resolved_url,
                "shop_id": shop_id,
                "item_id": item_id,
            }
        )
    return results


def create_or_update_kol(payload: dict) -> dict:
    name = payload["name"].strip()
    handle = payload["handle"].strip()
    if not handle.startswith("@"):
        handle = "@" + handle
    platform = (payload.get("platform") or "YouTube").strip()
    followers = int(payload.get("followers") or 0)
    category_focus = (payload.get("category_focus") or "").strip()
    channel_url = (payload.get("channel_url") or "").strip()

    palette = ["#e11d48", "#ea580c", "#2563eb", "#059669", "#7c3aed", "#db2777"]
    color = palette[abs(hash(handle)) % len(palette)]

    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO kols (name, handle, platform, followers, category_focus, channel_url, avatar_color)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(handle) DO UPDATE SET
                name = excluded.name,
                platform = excluded.platform,
                followers = CASE WHEN excluded.followers > 0 THEN excluded.followers ELSE kols.followers END,
                category_focus = CASE WHEN excluded.category_focus != '' THEN excluded.category_focus ELSE kols.category_focus END,
                channel_url = CASE WHEN excluded.channel_url != '' THEN excluded.channel_url ELSE kols.channel_url END
            """,
            (name, handle, platform, followers, category_focus, channel_url, color),
        )
        row = conn.execute("SELECT * FROM kols WHERE handle = ?", (handle,)).fetchone()
        return dict(row)


def scan_and_record_kol_post(payload: dict) -> dict:
    """
    Parses a KOL post/video description containing Shopee links and binds matched products to that KOL.
    """
    kol_id = int(payload["kol_id"])
    content_title = (payload.get("content_title") or "Bài đăng review gắn link Shopee").strip()
    content_url = (payload.get("content_url") or f"https://social.local/post/{int(date.today().strftime('%Y%m%d'))}").strip()
    description_text = payload.get("description_text") or ""
    views = int(payload.get("views") or 0)
    likes = int(payload.get("likes") or 0)
    published_at = (payload.get("published_at") or date.today().isoformat()).strip()
    resolve_network = bool(payload.get("resolve_network", True))
    post_platform = (payload.get("platform") or "").strip()

    extracted = extract_shopee_items_from_text(description_text, resolve_network=resolve_network)
    matched_products = []
    unmatched_links = []

    with get_db() as conn:
        kol_row = conn.execute("SELECT * FROM kols WHERE id = ?", (kol_id,)).fetchone()
        if not kol_row:
            raise ValueError("Không tìm thấy KOL đã chọn.")

        for ref in extracted:
            item_id = ref["item_id"]
            if not item_id:
                unmatched_links.append({**ref, "reason": "Không tách được item_id từ link rút gọn"})
                continue

            prod = conn.execute("SELECT item_id, name FROM products WHERE item_id = ?", (item_id,)).fetchone()
            if not prod:
                unmatched_links.append({**ref, "reason": f"Sản phẩm #{item_id} chưa có trong danh mục theo dõi"})
                continue

            est_clicks = max(10, int(round(views * 0.025))) if views > 0 else 150
            conn.execute(
                """
                INSERT INTO kol_promotions (
                    kol_id, item_id, content_title, content_url, affiliate_short_url,
                    platform, views, likes, estimated_clicks, published_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(kol_id, item_id, content_url) DO UPDATE SET
                    content_title = excluded.content_title,
                    views = excluded.views,
                    likes = excluded.likes,
                    estimated_clicks = excluded.estimated_clicks
                """,
                (
                    kol_id,
                    item_id,
                    content_title,
                    content_url,
                    ref["original_url"],
                    kol_row["platform"] if not post_platform else post_platform,
                    views,
                    likes,
                    est_clicks,
                    published_at,
                ),
            )
            matched_products.append(
                {
                    "item_id": item_id,
                    "product_name": prod["name"],
                    "affiliate_url": ref["original_url"],
                }
            )

    return {
        "total_links_found": len(extracted),
        "matched_count": len(matched_products),
        "matched_products": matched_products,
        "unmatched_links": unmatched_links,
    }


def scan_youtube_channel_for_shopee_links(kol_id: int, youtube_channel_id: str, max_videos: int = 10) -> dict:
    """
    Uses official Google YouTube Data API v3 to scan recent videos of a KOL channel,
    extract Shopee Affiliate links from video descriptions, and link them to tracked products.
    """
    api_key = get_setting("youtube_api_key", "").strip()
    if not api_key:
        raise ValueError("Chưa cấu hình YouTube Data API Key trong mục Cấu hình API.")

    search_resp = requests.get(
        "https://www.googleapis.com/youtube/v3/search",
        params={
            "part": "id",
            "channelId": youtube_channel_id.strip(),
            "order": "date",
            "type": "video",
            "maxResults": min(max(max_videos, 1), 25),
            "key": api_key,
        },
        timeout=15,
    )
    search_resp.raise_for_status()
    search_data = search_resp.json()
    video_ids = [
        item["id"]["videoId"]
        for item in (search_data.get("items") or [])
        if item.get("id", {}).get("videoId")
    ]
    if not video_ids:
        return {"videos_scanned": 0, "matched_count": 0, "matched_products": []}

    videos_resp = requests.get(
        "https://www.googleapis.com/youtube/v3/videos",
        params={
            "part": "snippet,statistics",
            "id": ",".join(video_ids),
            "key": api_key,
        },
        timeout=15,
    )
    videos_resp.raise_for_status()
    videos_data = videos_resp.json()

    total_matched = []
    for vid in videos_data.get("items") or []:
        vid_id = vid["id"]
        snippet = vid.get("snippet") or {}
        stats = vid.get("statistics") or {}
        desc = snippet.get("description") or ""
        if "shopee" not in desc.lower() and "shp.ee" not in desc.lower():
            continue

        res = scan_and_record_kol_post(
            {
                "kol_id": kol_id,
                "content_title": snippet.get("title") or f"YouTube Video {vid_id}",
                "content_url": f"https://www.youtube.com/watch?v={vid_id}",
                "description_text": desc,
                "views": int(stats.get("viewCount") or 0),
                "likes": int(stats.get("likeCount") or 0),
                "published_at": (snippet.get("publishedAt") or "")[:10] or date.today().isoformat(),
                "resolve_network": True,
            }
        )
        total_matched.extend(res["matched_products"])

    return {
        "videos_scanned": len(video_ids),
        "matched_count": len(total_matched),
        "matched_products": total_matched,
    }


def bulk_import_kol_csv(csv_text: str) -> dict:
    """
    Imports multi-platform KOL promotions (Facebook, Instagram, TikTok, YouTube, Threads) from CSV.
    Columns: kol_name, handle, platform, followers, content_title, content_url, views, shopee_url
    """
    reader = csv.DictReader(io.StringIO((csv_text or "").strip()))
    if not reader.fieldnames:
        raise ValueError("File/nội dung CSV trống hoặc thiếu dòng tiêu đề.")

    imported_kols = 0
    matched_promos = 0
    skipped = 0

    for row in reader:
        norm = {str(k).strip().lower(): (v or "").strip() for k, v in row.items() if k}
        kol_name = norm.get("kol_name") or norm.get("ten_kol") or norm.get("name") or ""
        handle = norm.get("handle") or ""
        platform = norm.get("platform") or norm.get("nen_tang") or "Facebook"
        followers = int(float(norm.get("followers") or 0))
        content_title = norm.get("content_title") or norm.get("tieu_de") or f"Bài đăng {platform}"
        content_url = norm.get("content_url") or norm.get("link_bai_dang") or ""
        views = int(float(norm.get("views") or norm.get("luot_xem") or 0))
        shopee_url = norm.get("shopee_url") or norm.get("link_shopee") or ""

        if not kol_name or not shopee_url:
            skipped += 1
            continue
        if not handle:
            handle = "@" + re.sub(r"[^a-zA-Z0-9_]", "", kol_name.lower())[:20]

        kol = create_or_update_kol(
            {
                "name": kol_name,
                "handle": handle,
                "platform": platform,
                "followers": followers,
                "channel_url": content_url,
            }
        )
        imported_kols += 1

        res = scan_and_record_kol_post(
            {
                "kol_id": kol["id"],
                "platform": platform,
                "content_title": content_title,
                "content_url": content_url or f"https://social.local/{platform.lower()}/{kol['id']}",
                "description_text": shopee_url,
                "views": views,
                "resolve_network": True,
            }
        )
        matched_promos += res["matched_count"]

    return {
        "imported_kols": imported_kols,
        "matched_promos": matched_promos,
        "skipped": skipped,
    }
