#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
TikTok HD Downloader & Shopping Cart Detector Backend
Supports:
- Single & batch TikTok URL resolution (short vt.tiktok.com, vm.tiktok.com, full @user/video/id)
- Accurate TikTok Shop ("Gắn giỏ hàng") vs Non-Cart ("Không gắn giỏ") detection via itemStruct
- HD No-Watermark streaming download proxy (iPhone iOS Safari & Android Chrome compatible)
- Optional cookie configuration (cookies.txt or browser cookies) for restricted TikTok Shop videos
"""

import hashlib
import http.cookiejar
import json
import mimetypes
import os
import re
import socket
import sys
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
import uuid
import io
from concurrent.futures import ThreadPoolExecutor, as_completed
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import segno
import yt_dlp

import tempfile

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "public"
if os.environ.get("VERCEL") or os.environ.get("AWS_LAMBDA_FUNCTION_NAME"):
    _WRITABLE_BASE = Path(tempfile.gettempdir()) / "tiksave_data"
    DATA_DIR = _WRITABLE_BASE
    DOWNLOADS_DIR = _WRITABLE_BASE / "downloads"
else:
    DATA_DIR = BASE_DIR / "data"
    DOWNLOADS_DIR = BASE_DIR / "downloads"
COOKIES_FILE = DATA_DIR / "cookies.txt"
SETTINGS_FILE = DATA_DIR / "settings.json"

try:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    DOWNLOADS_DIR.mkdir(parents=True, exist_ok=True)
except OSError:
    pass

# In-memory cache of resolved media tokens for authenticated streaming to phones
# token -> { url, headers, cookies, filename, filesize, content_type, created_at }
STREAM_CACHE = {}
STREAM_CACHE_LOCK = threading.Lock()
STREAM_TTL_SECONDS = 3600 * 3  # 3 hours

# Regex to extract all TikTok URLs from messy pasted share text
TIKTOK_URL_RE = re.compile(
    r'https?://(?:www\.|m\.|vm\.|vt\.)?tiktokv?\.com/[^\s"\'<>]+',
    re.IGNORECASE,
)

NON_SHOP_KEYWORDS = (
    "capcut",
    "lv_",
    "lemon8",
    "wikipedia",
    "poi",
    "location",
    "effect",
    "sticker",
    "prop",
    "green_screen",
    "greenscreen",
    "duet",
    "stitch",
    "template",
    "sound_sync",
)

SHOP_KEYWORDS = (
    "ec/pdp",
    "ecom",
    "product_id",
    "tiktokshop",
    "shop",
    "shopping",
    "cart",
    "goods_id",
    "promotion_id",
    "showcase",
    "affiliate",
    "anchor_product",
    "anchor_shop",
    "mall",
)

SHOP_ANCHOR_TYPES = {33, 35, 55, 56, 63, 10001}
NON_SHOP_ANCHOR_TYPES = {28, 29, 40, 45, 64}  # CapCut, Effects, Templates, POI


def load_settings() -> dict:
    default = {
        "cookie_mode": "none",  # "none" | "file" | "browser"
        "browser_name": "edge",  # "edge" | "chrome" | "firefox"
        "save_copy_on_server": False,
    }
    if SETTINGS_FILE.exists():
        try:
            loaded = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
            default.update(loaded)
        except Exception:
            pass
    return default


def save_settings(new_settings: dict) -> dict:
    current = load_settings()
    for k in ("cookie_mode", "browser_name", "save_copy_on_server"):
        if k in new_settings:
            current[k] = new_settings[k]
    SETTINGS_FILE.write_text(json.dumps(current, indent=2, ensure_ascii=False), encoding="utf-8")
    return current


def _is_wifi_lan_ip(ip: str) -> bool:
    if ip.startswith("192.168.") or ip.startswith("10."):
        return True
    m = re.match(r"^172\.(\d+)\.", ip)
    if m and 16 <= int(m.group(1)) <= 31:
        return True
    return False


def get_lan_ips() -> list[str]:
    ips = []
    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
            ip = info[4][0]
            if not ip.startswith("127.") and not ip.startswith("169.254."):
                if ip not in ips:
                    ips.append(ip)
    except Exception:
        pass
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        primary = s.getsockname()[0]
        s.close()
        if primary and not primary.startswith("127.") and primary not in ips:
            ips.insert(0, primary)
    except Exception:
        pass
    # Prioritize standard Wi-Fi LAN IPs (192.168.x.x / 10.x.x.x / 172.16-31.x.x) ahead of VPN/Tailscale (100.x.x.x)
    ips.sort(key=lambda x: (0 if _is_wifi_lan_ip(x) else 1))
    return ips or ["127.0.0.1"]


def extract_urls_from_text(raw_text: str) -> list[str]:
    """Extract unique TikTok URLs in order from arbitrary pasted text."""
    found = TIKTOK_URL_RE.findall(raw_text or "")
    cleaned = []
    seen = set()
    for u in found:
        u = u.rstrip(".,;:!?)]}»\"'")
        if u not in seen:
            seen.add(u)
            cleaned.append(u)
    return cleaned


def sanitize_filename(text: str, max_len: int = 70) -> str:
    if not text:
        return "tiktok_video"
    clean = re.sub(r'[\\/*?:"<>|\r\n\t]+', " ", text)
    clean = re.sub(r"\s+", " ", clean).strip(" ._-")
    if len(clean) > max_len:
        clean = clean[:max_len].rstrip(" ._-")
    return clean or "tiktok_video"


def register_stream_token(
    url: str,
    headers: dict,
    cookie_header: str,
    filename: str,
    filesize: int | None = None,
    content_type: str = "video/mp4",
) -> str:
    now = time.time()
    token = uuid.uuid4().hex
    req_headers = dict(headers or {})
    if cookie_header and "Cookie" not in req_headers:
        req_headers["Cookie"] = cookie_header
    if "User-Agent" not in req_headers:
        req_headers["User-Agent"] = (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        )

    with STREAM_CACHE_LOCK:
        # Prune expired tokens
        expired = [k for k, v in STREAM_CACHE.items() if now - v["created_at"] > STREAM_TTL_SECONDS]
        for k in expired:
            STREAM_CACHE.pop(k, None)
        STREAM_CACHE[token] = {
            "url": url,
            "headers": req_headers,
            "filename": filename,
            "filesize": filesize,
            "content_type": content_type,
            "created_at": now,
        }
    return token


def try_parse_json(raw):
    if isinstance(raw, (dict, list)):
        return raw
    if isinstance(raw, str) and raw.strip()[:1] in ("{", "["):
        try:
            return json.loads(raw)
        except Exception:
            return None
    return None


def analyze_shopping_cart(item_struct: dict) -> dict:
    """
    Inspect TikTok itemStruct to accurately detect whether the video has a
    TikTok Shop shopping cart ("Có gắn giỏ hàng") vs regular/non-cart ("Không gắn giỏ"),
    and extract attached product cards when available.
    """
    if not isinstance(item_struct, dict) or not item_struct:
        return {
            "has_cart": False,
            "cart_confidence": "unknown",
            "is_ad": False,
            "products": [],
            "other_anchors": [],
            "badge_label": "Không gắn giỏ",
        }

    products = []
    other_anchors = []

    is_ec_video = bool(
        item_struct.get("isECVideo") in (True, 1, "1", "true")
        or (isinstance(item_struct.get("commerceInfo"), dict) and item_struct["commerceInfo"].get("isECVideo"))
    )
    is_ad = bool(item_struct.get("isAd") in (True, 1, "1", "true"))

    raw_anchors = item_struct.get("anchors") or []
    if not isinstance(raw_anchors, list):
        raw_anchors = []

    for anc in raw_anchors:
        if not isinstance(anc, dict):
            continue

        anc_type = anc.get("type")
        keyword = str(anc.get("keyword") or "").strip()
        desc = str(anc.get("description") or "").strip()
        schema = str(anc.get("schema") or "")
        subtype = str(anc.get("subtype") or anc.get("componentKey") or "")
        extra_raw = anc.get("extra")
        log_extra_raw = anc.get("logExtra")

        # Build combined inspection text
        combined_lower = " ".join(
            [
                keyword,
                desc,
                schema,
                subtype,
                str(extra_raw or ""),
                str(log_extra_raw or ""),
            ]
        ).lower()

        is_known_non_shop = (
            anc_type in NON_SHOP_ANCHOR_TYPES
            or any(nk in combined_lower for nk in NON_SHOP_KEYWORDS)
        )
        has_shop_signal = (
            anc_type in SHOP_ANCHOR_TYPES
            or any(sk in combined_lower for sk in SHOP_KEYWORDS)
        )

        # Extract thumbnail/icon URL if present
        thumb_url = None
        for icon_field in ("thumbnail", "icon"):
            icon_obj = anc.get(icon_field)
            if isinstance(icon_obj, dict):
                ulist = icon_obj.get("urlList") or icon_obj.get("url_list") or []
                if ulist and isinstance(ulist, list):
                    thumb_url = ulist[0]
                    break

        if has_shop_signal and not (anc_type in NON_SHOP_ANCHOR_TYPES and "product_id" not in combined_lower):
            # Parse product metadata from extra / logExtra / schema
            extra_parsed = try_parse_json(extra_raw)
            log_parsed = try_parse_json(log_extra_raw)

            # extra is sometimes a list of product JSON objects or nested stringified JSON!
            candidate_items = []
            if isinstance(extra_parsed, list):
                candidate_items.extend(x for x in extra_parsed if isinstance(x, dict))
            elif isinstance(extra_parsed, dict):
                if isinstance(extra_parsed.get("products"), list):
                    candidate_items.extend(x for x in extra_parsed["products"] if isinstance(x, dict))
                else:
                    candidate_items.append(extra_parsed)

            if not candidate_items:
                candidate_items = [{}]

            for item in candidate_items:
                inner_extra = try_parse_json(item.get("extra")) if isinstance(item, dict) else None
                merged = {}
                if isinstance(log_parsed, dict):
                    merged.update(log_parsed)
                if isinstance(item, dict):
                    merged.update(item)
                if isinstance(inner_extra, dict):
                    merged.update(inner_extra)

                prod_id = (
                    merged.get("product_id")
                    or merged.get("productId")
                    or merged.get("goods_id")
                    or merged.get("item_id")
                )
                if not prod_id:
                    m_pid = re.search(r"product_id[=:][\s\"']*(\d{10,22})", combined_lower)
                    if m_pid:
                        prod_id = m_pid.group(1)

                prod_title = (
                    merged.get("title")
                    or merged.get("product_name")
                    or merged.get("seo_title")
                    or merged.get("keyword")
                    or keyword
                    or desc
                    or "Sản phẩm TikTok Shop"
                )
                price_str = (
                    merged.get("format_price")
                    or merged.get("price_str")
                    or merged.get("real_price")
                    or merged.get("price")
                    or ""
                )
                shop_name = merged.get("shop_name") or merged.get("seller_name") or ""
                cover = merged.get("cover") or merged.get("image_url") or thumb_url

                products.append(
                    {
                        "title": str(prod_title).strip(),
                        "product_id": str(prod_id) if prod_id else None,
                        "price": str(price_str).strip() if price_str else None,
                        "shop_name": str(shop_name).strip() if shop_name else None,
                        "thumbnail": cover,
                        "anchor_type": anc_type,
                        "description": desc or None,
                    }
                )
        else:
            if keyword or desc:
                other_anchors.append(
                    {
                        "keyword": keyword or desc,
                        "description": desc,
                        "type": anc_type,
                        "is_non_shop": is_known_non_shop,
                    }
                )

    # Also check stickersOnItem / textExtra / caption hashtags for explicit shop product links if isECVideo is True
    has_cart = bool(is_ec_video or len(products) > 0)

    if has_cart and not products:
        products.append(
            {
                "title": "Sản phẩm gắn trong giỏ hàng TikTok Shop",
                "product_id": None,
                "price": None,
                "shop_name": None,
                "thumbnail": None,
                "anchor_type": "isECVideo",
                "description": "TikTok đánh dấu đây là video bán hàng (E-Commerce)",
            }
        )

    if has_cart:
        count_txt = f" ({len(products)} SP)" if len(products) > 1 else ""
        badge_label = f"Có gắn giỏ hàng{count_txt}"
    else:
        badge_label = "Không gắn giỏ"

    return {
        "has_cart": has_cart,
        "is_ec_video": is_ec_video,
        "is_ad": is_ad,
        "products_count": len(products),
        "products": products,
        "other_anchors": other_anchors,
        "badge_label": badge_label,
    }


def build_ydl_opts(settings: dict) -> dict:
    opts = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "socket_timeout": 20,
    }
    mode = settings.get("cookie_mode", "none")
    if mode == "file" and COOKIES_FILE.exists() and COOKIES_FILE.stat().st_size > 10:
        opts["cookiefile"] = str(COOKIES_FILE)
    elif mode == "browser":
        browser_name = settings.get("browser_name", "edge")
        opts["cookiesfrombrowser"] = (browser_name,)
    return opts


def cookiejar_header_for_url(cookiejar: http.cookiejar.CookieJar, target_url: str) -> str:
    try:
        req = urllib.request.Request(target_url)
        cookiejar.add_cookie_header(req)
        return req.get_header("Cookie") or ""
    except Exception:
        # Fallback: join all tiktok cookies
        pairs = []
        for c in cookiejar:
            if "tiktok" in (c.domain or ""):
                pairs.append(f"{c.name}={c.value}")
        return "; ".join(pairs)


def select_best_formats(formats: list[dict]) -> dict:
    """
    Categorize yt-dlp TikTok formats into:
    - ultra_hd: Highest resolution non-watermarked video WITH audio (1080p / 720p HEVC or H.264)
    - mobile_hd: Best H.264 (avc1/h264) non-watermarked MP4 WITH audio (100% compatible with iOS Photos & Android)
    - watermarked: Fallback if non-watermarked not present
    - audio: Original soundtrack (MP3/M4A)
    - all_qualities: Clean deduplicated list for UI selector
    """
    video_muxed = []
    audio_only = []
    watermarked = []

    for f in formats or []:
        url = f.get("url")
        if not url:
            continue
        fid = str(f.get("format_id") or "")
        note = str(f.get("format_note") or "").lower()
        vcodec = str(f.get("vcodec") or "none").lower()
        acodec = str(f.get("acodec") or "none").lower()

        if "unplayable" in note or vcodec == "bytevc2":
            continue

        if vcodec == "none" and acodec != "none":
            audio_only.append(f)
            continue

        if vcodec != "none":
            # Skip video-only streams since ffmpeg isn't required/installed when muxed streams exist
            if acodec == "none":
                continue
            if fid == "download" or "watermarked" in note:
                watermarked.append(f)
            else:
                video_muxed.append(f)

    def res_score(f):
        w = f.get("width") or 0
        h = f.get("height") or 0
        short_side = min(w, h) if (w and h) else (h or w or 0)
        tbr = f.get("tbr") or 0
        fsize = f.get("filesize") or 0
        is_h264 = 1 if "264" in str(f.get("vcodec") or "").lower() else 0
        return (short_side, tbr, fsize, is_h264)

    def h264_score(f):
        vcodec = str(f.get("vcodec") or "").lower()
        is_h264 = 1 if ("264" in vcodec or "avc" in vcodec) else 0
        w = f.get("width") or 0
        h = f.get("height") or 0
        short_side = min(w, h) if (w and h) else (h or w or 0)
        tbr = f.get("tbr") or 0
        return (is_h264, short_side, tbr)

    video_muxed_sorted = sorted(video_muxed, key=res_score, reverse=True)
    h264_sorted = sorted(video_muxed, key=h264_score, reverse=True)

    ultra_hd = video_muxed_sorted[0] if video_muxed_sorted else (watermarked[0] if watermarked else None)
    mobile_hd = h264_sorted[0] if h264_sorted else ultra_hd
    best_audio = audio_only[-1] if audio_only else None

    # Build clean quality options deduplicated by (short_side, codec_family)
    seen_tiers = set()
    quality_list = []
    for f in video_muxed_sorted:
        w = f.get("width") or 0
        h = f.get("height") or 0
        short_side = min(w, h) if (w and h) else (h or w or 0)
        vc = "H.265" if ("265" in str(f.get("vcodec")) or "hev" in str(f.get("vcodec"))) else "H.264"
        label_res = (
            "1080p Full HD"
            if short_side >= 1000
            else "720p HD"
            if short_side >= 700
            else "540p HD"
            if short_side >= 500
            else f"{short_side}p" if short_side else "HD"
        )
        tier_key = (label_res, vc)
        if tier_key in seen_tiers:
            continue
        seen_tiers.add(tier_key)
        quality_list.append(
            {
                "tier_label": f"{label_res} ({vc})",
                "resolution": f"{w}x{h}" if (w and h) else label_res,
                "short_side": short_side,
                "codec": vc,
                "filesize": f.get("filesize"),
                "tbr": f.get("tbr"),
                "format": f,
            }
        )

    return {
        "ultra_hd": ultra_hd,
        "mobile_hd": mobile_hd,
        "audio": best_audio,
        "qualities": quality_list,
    }


def _resolve_short_url_if_needed(raw_url: str) -> tuple[str, str | None, str | None]:
    """Follow vt.tiktok.com / vm.tiktok.com / /t/ redirect if needed and extract (final_url, uploader, video_id)."""
    m = re.search(r"tiktokv?\.com/(?:@([\w.\-]+)/(?:video|photo)|embed/v2|share/video|v)/(\d{15,22})", raw_url)
    if m:
        return raw_url, m.group(1) or "_", m.group(2)
    try:
        req = urllib.request.Request(
            raw_url,
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_4 like Mac OS X) "
                    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4 Mobile/15E148 Safari/604.1"
                )
            },
        )
        with urllib.request.urlopen(req, timeout=12) as resp:
            final_url = resp.geturl()
            m2 = re.search(
                r"tiktokv?\.com/(?:@([\w.\-]+)/(?:video|photo)|embed/v2|share/video|v)/(\d{15,22})",
                final_url,
            )
            if m2:
                return final_url, m2.group(1) or "_", m2.group(2)
            return final_url, None, None
    except Exception:
        return raw_url, None, None


def _extract_ssstik_fallback(target_url: str, item_struct: dict | None = None) -> dict | None:
    """
    Fallback extractor for TikTok Shop / E-Commerce videos where TikTok's web
    itemStruct withholds playAddr/bitrateInfo (MEDIA_WITHHELD).
    Returns { 'formats': [...], 'headers': {...} } or None.
    """
    ua = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    )
    try:
        home_req = urllib.request.Request("https://ssstik.io/en-1", headers={"User-Agent": ua})
        with urllib.request.urlopen(home_req, timeout=10) as r:
            home_html = r.read().decode("utf-8", errors="ignore")
        m_tt = re.search(r"s_tt\s*=\s*'([^']+)'", home_html) or re.search(r"tt:'([^']+)'", home_html)
        tt = m_tt.group(1) if m_tt else "YzVoaFE0"

        post_data = urllib.parse.urlencode({"id": target_url, "locale": "en", "tt": tt}).encode("utf-8")
        post_req = urllib.request.Request(
            "https://ssstik.io/abc?url=dl",
            data=post_data,
            headers={
                "User-Agent": ua,
                "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
                "Origin": "https://ssstik.io",
                "Referer": "https://ssstik.io/en-1",
                "HX-Request": "true",
            },
            method="POST",
        )
        with urllib.request.urlopen(post_req, timeout=14) as r2:
            resp_html = r2.read().decode("utf-8", errors="ignore")

        vid_meta = (item_struct or {}).get("video") if isinstance(item_struct, dict) else {}
        if not isinstance(vid_meta, dict):
            vid_meta = {}
        w = int(vid_meta.get("width") or 576)
        h = int(vid_meta.get("height") or 1024)
        fsize = int(vid_meta.get("size") or 0) or None

        formats = []
        seen_urls = set()
        for m in re.finditer(r'<a[^>]*href="(https?://[^"]+)"[^>]*>(.*?)</a>', resp_html, re.S):
            tag = m.group(0)
            href = m.group(1).replace("&amp;", "&")
            if href in seen_urls:
                continue
            seen_urls.add(href)
            tag_lower = tag.lower()
            text_clean = re.sub(r"<[^>]+>", "", m.group(2)).strip().lower()

            if "music" in tag_lower or "mp3" in text_clean:
                formats.append(
                    {
                        "format_id": "audio",
                        "url": href,
                        "ext": "mp3",
                        "vcodec": "none",
                        "acodec": "mp3",
                    }
                )
            elif "without_watermark" in tag_lower or "watermark" in text_clean or "tikcdn.io" in href:
                is_hd_tag = "hd" in tag_lower or "hd" in text_clean
                formats.append(
                    {
                        "format_id": "ssstik_hd" if is_hd_tag else "ssstik_mp4",
                        "url": href,
                        "ext": "mp4",
                        "vcodec": "h264",
                        "acodec": "aac",
                        "width": w,
                        "height": h,
                        "filesize": fsize,
                        "tbr": 1500 if is_hd_tag else 1000,
                    }
                )

        if any(f.get("vcodec") != "none" for f in formats):
            return {"formats": formats, "headers": {"User-Agent": ua}}
        return None
    except Exception:
        return None


def resolve_single_tiktok_url(raw_url: str, settings: dict | None = None, _allow_auto_retry: bool = True) -> dict:
    """
    Resolve a single TikTok link (short or full), extract HD no-watermark video streams,
    and inspect raw itemStruct for TikTok Shop cart ("gắn giỏ hàng") & product details.
    """
    if settings is None:
        settings = load_settings()

    ydl_opts = build_ydl_opts(settings)

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            tiktok_ie = ydl.get_info_extractor("TikTok")
            info = None
            extract_err = None

            try:
                info = ydl.extract_info(raw_url, download=False)
                if info and info.get("_type") == "playlist" and info.get("entries"):
                    entries = list(info["entries"])
                    if entries:
                        info = entries[0]
            except Exception as e_inner:
                extract_err = e_inner

            if info:
                video_id = str(info.get("id") or "")
                uploader = info.get("uploader") or info.get("creator") or "_"
                webpage_url = info.get("webpage_url") or f"https://www.tiktok.com/@{uploader}/video/{video_id}"
            else:
                final_url, uploader, video_id = _resolve_short_url_if_needed(raw_url)
                if not video_id:
                    raise extract_err or ValueError("Không thể phân giải đường dẫn TikTok này.")
                uploader = uploader or "_"
                webpage_url = f"https://www.tiktok.com/@{uploader}/video/{video_id}"

            # Fetch raw itemStruct via TikTokIE using the SAME YoutubeDL session & cookiejar!
            item_struct = {}
            try:
                canonical_url = f"https://www.tiktok.com/@{uploader}/video/{video_id}"
                item_struct, _status = tiktok_ie._extract_web_data_and_status(
                    canonical_url, video_id, fatal=False
                )
            except Exception:
                item_struct = {}

            if uploader == "_" and isinstance(item_struct.get("author"), dict):
                uploader = item_struct["author"].get("uniqueId") or uploader
                webpage_url = f"https://www.tiktok.com/@{uploader}/video/{video_id}"

            cart_info = analyze_shopping_cart(item_struct)
            selected = select_best_formats((info or {}).get("formats") or [])

            base_headers = dict((info or {}).get("http_headers") or {})
            if "Referer" not in base_headers:
                base_headers["Referer"] = webpage_url

            # Fallback 1: Public ssstik extractor for TikTok Shop (isECVideo) MEDIA_WITHHELD posts
            if not selected["ultra_hd"]:
                fb = _extract_ssstik_fallback(webpage_url or raw_url, item_struct)
                if fb and fb.get("formats"):
                    selected = select_best_formats(fb["formats"])
                    base_headers = dict(fb.get("headers") or base_headers)
                    if not info and isinstance(item_struct, dict):
                        author_obj = item_struct.get("author") if isinstance(item_struct.get("author"), dict) else {}
                        stats_obj = item_struct.get("stats") if isinstance(item_struct.get("stats"), dict) else {}
                        music_obj = item_struct.get("music") if isinstance(item_struct.get("music"), dict) else {}
                        video_obj = item_struct.get("video") if isinstance(item_struct.get("video"), dict) else {}
                        info = {
                            "id": video_id,
                            "title": (item_struct.get("desc") or "")[:72] or f"TikTok #{video_id}",
                            "description": item_struct.get("desc") or "",
                            "uploader": author_obj.get("uniqueId") or uploader,
                            "channel": author_obj.get("nickname") or uploader,
                            "uploader_url": f"https://www.tiktok.com/@{author_obj.get('uniqueId') or uploader}",
                            "duration": video_obj.get("duration") or 0,
                            "timestamp": item_struct.get("createTime"),
                            "view_count": stats_obj.get("playCount") or 0,
                            "like_count": stats_obj.get("diggCount") or 0,
                            "comment_count": stats_obj.get("commentCount") or 0,
                            "repost_count": stats_obj.get("shareCount") or 0,
                            "save_count": stats_obj.get("collectCount") or 0,
                            "track": music_obj.get("title") or "Âm thanh gốc",
                            "artists": [music_obj.get("authorName")] if music_obj.get("authorName") else [],
                            "thumbnail": video_obj.get("cover") or video_obj.get("originCover"),
                        }
                        uploader = info["uploader"]
                        webpage_url = f"https://www.tiktok.com/@{uploader}/video/{video_id}"

            # Fallback 2: Auto-retry with local cookies/browser if still withheld
            if not selected["ultra_hd"] and _allow_auto_retry and settings.get("cookie_mode") == "none":
                if COOKIES_FILE.exists() and COOKIES_FILE.stat().st_size > 10:
                    retry_res = resolve_single_tiktok_url(
                        raw_url, {**settings, "cookie_mode": "file"}, _allow_auto_retry=False
                    )
                    if retry_res.get("ok") and retry_res.get("downloads", {}).get("ultra_hd"):
                        return retry_res
                for cand_browser in ("edge", "chrome"):
                    try:
                        retry_res = resolve_single_tiktok_url(
                            raw_url,
                            {**settings, "cookie_mode": "browser", "browser_name": cand_browser},
                            _allow_auto_retry=False,
                        )
                        if retry_res.get("ok") and retry_res.get("downloads", {}).get("ultra_hd"):
                            return retry_res
                    except Exception:
                        pass

            # Check if video stream was still withheld by TikTok (common on certain locked Shop/EC posts without cookies)
            if not selected["ultra_hd"]:
                is_ec = cart_info.get("has_cart")
                desc_fallback = (item_struct.get("desc") if isinstance(item_struct, dict) else "") or ""
                hint = (
                    "Video gắn giỏ hàng này đang bị TikTok khóa luồng tải khách (MEDIA_WITHHELD). "
                    "Hãy bấm nút 'Cài đặt Cookie' ở góc trên để dán Session/Cookie TikTok và tải HD bình thường."
                    if is_ec
                    else "Bài đăng này là dạng Ảnh trượt (Slideshow) hoặc không có luồng video."
                )
                return {
                    "ok": False,
                    "needs_cookie": is_ec,
                    "input_url": raw_url,
                    "webpage_url": webpage_url,
                    "video_id": video_id,
                    "title": desc_fallback or f"TikTok #{video_id}",
                    "author": {"username": uploader, "nickname": uploader},
                    "cart": cart_info,
                    "error": hint,
                }

            cart_tag = "[GIO-HANG]" if cart_info["has_cart"] else "[KHONG-GIO]"
            desc_text = info.get("description") or info.get("title") or ""
            base_fname = sanitize_filename(f"{cart_tag}_{uploader}_{video_id}_{desc_text[:35]}", max_len=85)

            def make_download_entry(fmt_dict, suffix="", ext="mp4", ctype="video/mp4"):
                if not fmt_dict:
                    return None
                f_url = fmt_dict["url"]
                f_headers = dict(base_headers)
                f_headers.update(fmt_dict.get("http_headers") or {})
                cookie_hdr = cookiejar_header_for_url(ydl.cookiejar, f_url)
                fname = f"{base_fname}{suffix}.{ext}"
                token = register_stream_token(
                    url=f_url,
                    headers=f_headers,
                    cookie_header=cookie_hdr,
                    filename=fname,
                    filesize=fmt_dict.get("filesize"),
                    content_type=ctype,
                )
                w = fmt_dict.get("width") or 0
                h = fmt_dict.get("height") or 0
                short_side = min(w, h) if (w and h) else (h or w or 0)
                vc = str(fmt_dict.get("vcodec") or "")
                codec_name = "H.265" if ("265" in vc or "hev" in vc) else ("H.264" if "264" in vc else vc.upper())
                return {
                    "token": token,
                    "download_url": f"/api/stream/{token}",
                    "filename": fname,
                    "filesize": fmt_dict.get("filesize"),
                    "width": w,
                    "height": h,
                    "short_side": short_side,
                    "codec": codec_name,
                    "is_hd": short_side >= 700,
                }

            ultra_entry = make_download_entry(selected["ultra_hd"], suffix="_UltraHD")
            mobile_entry = make_download_entry(selected["mobile_hd"], suffix="_HD")

            audio_fmt = selected["audio"]
            audio_ext = (audio_fmt.get("ext") if audio_fmt else "m4a") or "m4a"
            audio_ctype = "audio/mpeg" if audio_ext == "mp3" else "audio/mp4"
            audio_entry = make_download_entry(audio_fmt, suffix="_Audio", ext=audio_ext, ctype=audio_ctype)

            quality_options = []
            for q in selected["qualities"]:
                q_entry = make_download_entry(
                    q["format"],
                    suffix=f"_{q['short_side']}p" if q["short_side"] else "_HD",
                )
                if q_entry:
                    quality_options.append(
                        {
                            "label": q["tier_label"],
                            "resolution": q["resolution"],
                            "codec": q["codec"],
                            "filesize": q["filesize"],
                            "download_url": q_entry["download_url"],
                            "filename": q_entry["filename"],
                        }
                    )

            # Proxy cover thumbnail so phone browsers never hit TikTok CDN CORS/hotlink blocks
            thumb_raw = info.get("thumbnail")
            thumb_proxy = None
            if thumb_raw:
                thumb_cookie = cookiejar_header_for_url(ydl.cookiejar, thumb_raw)
                t_tok = register_stream_token(
                    url=thumb_raw,
                    headers=base_headers,
                    cookie_header=thumb_cookie,
                    filename=f"cover_{video_id}.jpg",
                    content_type="image/jpeg",
                )
                thumb_proxy = f"/api/stream/{t_tok}?inline=1"

            return {
                "ok": True,
                "input_url": raw_url,
                "webpage_url": webpage_url,
                "video_id": video_id,
                "title": info.get("title") or desc_text or f"TikTok #{video_id}",
                "description": desc_text,
                "author": {
                    "username": uploader,
                    "nickname": info.get("channel") or uploader,
                    "url": info.get("uploader_url") or f"https://www.tiktok.com/@{uploader}",
                },
                "duration": info.get("duration") or 0,
                "timestamp": info.get("timestamp"),
                "stats": {
                    "views": info.get("view_count") or 0,
                    "likes": info.get("like_count") or 0,
                    "comments": info.get("comment_count") or 0,
                    "shares": info.get("repost_count") or 0,
                    "saves": info.get("save_count") or 0,
                },
                "music": {
                    "track": info.get("track") or "Âm thanh gốc",
                    "artist": ", ".join(info.get("artists") or []) if info.get("artists") else uploader,
                },
                "thumbnail": thumb_proxy,
                "cart": cart_info,
                "downloads": {
                    "ultra_hd": ultra_entry,
                    "mobile_hd": mobile_entry,
                    "audio": audio_entry,
                    "qualities": quality_options,
                },
            }

    except Exception as exc:
        err_msg = str(exc)
        if "login" in err_msg.lower() or "permission" in err_msg.lower():
            err_msg = "Video riêng tư hoặc yêu cầu đăng nhập TikTok. Hãy cấu hình Cookie trong mục Cài đặt."
        return {
            "ok": False,
            "input_url": raw_url,
            "error": err_msg,
        }


class AppRequestHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        sys.stdout.write(f"[{self.log_date_time_string()}] {fmt % args}\n")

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
        body = self.rfile.read(length)
        return json.loads(body.decode("utf-8"))

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Range")
        self.end_headers()

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path == "/api/info":
            port = self.server.server_port
            ips = get_lan_ips()
            urls = [f"http://{ip}:{port}" for ip in ips]
            settings = load_settings()
            self._send_json(
                200,
                {
                    "ok": True,
                    "lan_ips": ips,
                    "access_urls": urls,
                    "primary_url": urls[0],
                    "port": port,
                    "has_cookies_file": COOKIES_FILE.exists() and COOKIES_FILE.stat().st_size > 10,
                    "settings": settings,
                    "ytdlp_version": yt_dlp.version.__version__,
                },
            )
            return

        if path == "/api/qr":
            qs = urllib.parse.parse_qs(parsed.query)
            qr_data = qs.get("data", ["http://localhost:8686"])[0]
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

        if path.startswith("/api/stream/"):
            token = path.split("/api/stream/", 1)[1].strip("/")
            qs = urllib.parse.parse_qs(parsed.query)
            inline = qs.get("inline", ["0"])[0] == "1"
            self._handle_stream(token, inline=inline)
            return

        # Serve static PWA files
        self._serve_static(path)

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        try:
            body = self._read_json_body()
        except Exception as e:
            self._send_json(400, {"ok": False, "error": f"JSON không hợp lệ: {e}"})
            return

        if path == "/api/analyze":
            raw_text = str(body.get("text") or body.get("url") or "")
            urls = body.get("urls")
            if not isinstance(urls, list) or not urls:
                urls = extract_urls_from_text(raw_text)

            if not urls:
                self._send_json(
                    400,
                    {
                        "ok": False,
                        "error": "Không tìm thấy đường dẫn TikTok hợp lệ nào. Hãy dán link video TikTok (vd: https://vt.tiktok.com/... hoặc https://www.tiktok.com/@.../video/...).",
                    },
                )
                return

            # Limit single batch to 30 links to protect memory/rate-limits
            urls = urls[:30]
            settings = load_settings()

            results = [None] * len(urls)
            max_workers = min(3, len(urls))
            with ThreadPoolExecutor(max_workers=max_workers) as pool:
                future_to_idx = {
                    pool.submit(resolve_single_tiktok_url, u, settings): idx
                    for idx, u in enumerate(urls)
                }
                for fut in as_completed(future_to_idx):
                    idx = future_to_idx[fut]
                    try:
                        results[idx] = fut.result()
                    except Exception as exc:
                        results[idx] = {"ok": False, "input_url": urls[idx], "error": str(exc)}

            cart_count = sum(1 for r in results if r and r.get("ok") and r.get("cart", {}).get("has_cart"))
            no_cart_count = sum(1 for r in results if r and r.get("ok") and not r.get("cart", {}).get("has_cart"))
            fail_count = sum(1 for r in results if not r or not r.get("ok"))

            self._send_json(
                200,
                {
                    "ok": True,
                    "total": len(results),
                    "cart_count": cart_count,
                    "no_cart_count": no_cart_count,
                    "fail_count": fail_count,
                    "items": results,
                },
            )
            return

        if path == "/api/settings":
            cookies_content = body.get("cookies_txt")
            if isinstance(cookies_content, str):
                if cookies_content.strip():
                    COOKIES_FILE.write_text(cookies_content.strip() + "\n", encoding="utf-8")
                elif body.get("clear_cookies"):
                    COOKIES_FILE.unlink(missing_ok=True)

            # Also allow quick paste of raw sessionid cookie
            session_id = str(body.get("sessionid") or "").strip()
            if session_id:
                netscape_lines = [
                    "# Netscape HTTP Cookie File",
                    f".tiktok.com\tTRUE\t/\tTRUE\t2147483647\tsessionid\t{session_id}",
                    f".tiktok.com\tTRUE\t/\tTRUE\t2147483647\tsessionid_ss\t{session_id}",
                    f".tiktok.com\tTRUE\t/\tTRUE\t2147483647\tsid_tt\t{session_id}",
                ]
                COOKIES_FILE.write_text("\n".join(netscape_lines) + "\n", encoding="utf-8")
                body["cookie_mode"] = "file"

            updated = save_settings(body)
            self._send_json(
                200,
                {
                    "ok": True,
                    "settings": updated,
                    "has_cookies_file": COOKIES_FILE.exists() and COOKIES_FILE.stat().st_size > 10,
                },
            )
            return

        self._send_json(404, {"ok": False, "error": "Endpoint không tồn tại"})

    def _handle_stream(self, token: str, inline: bool = False):
        with STREAM_CACHE_LOCK:
            entry = STREAM_CACHE.get(token)

        if not entry:
            self._send_json(404, {"ok": False, "error": "Link tải đã hết hạn, vui lòng phân tích lại link."})
            return

        upstream_headers = dict(entry["headers"])
        client_range = self.headers.get("Range")
        if client_range:
            upstream_headers["Range"] = client_range

        req = urllib.request.Request(entry["url"], headers=upstream_headers, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=30) as upstream:
                status = upstream.status
                self.send_response(status)

                ctype = upstream.headers.get("Content-Type") or entry["content_type"]
                clen = upstream.headers.get("Content-Length")
                crange = upstream.headers.get("Content-Range")
                aranges = upstream.headers.get("Accept-Ranges") or "bytes"

                self.send_header("Content-Type", ctype)
                if clen:
                    self.send_header("Content-Length", clen)
                if crange:
                    self.send_header("Content-Range", crange)
                self.send_header("Accept-Ranges", aranges)
                self.send_header("Access-Control-Allow-Origin", "*")

                if not inline:
                    fname = entry["filename"]
                    ascii_fallback = re.sub(r"[^\x20-\x7E]", "_", fname)
                    encoded_fname = urllib.parse.quote(fname)
                    self.send_header(
                        "Content-Disposition",
                        f"attachment; filename=\"{ascii_fallback}\"; filename*=UTF-8''{encoded_fname}",
                    )
                else:
                    self.send_header("Cache-Control", "public, max-age=3600")

                self.end_headers()

                settings = load_settings()
                save_local = (
                    not inline
                    and not client_range
                    and settings.get("save_copy_on_server")
                    and entry["content_type"].startswith("video/")
                )
                local_fp = None
                if save_local:
                    local_fp = open(DOWNLOADS_DIR / entry["filename"], "wb")

                try:
                    while True:
                        chunk = upstream.read(65536)
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        if local_fp:
                            local_fp.write(chunk)
                finally:
                    if local_fp:
                        local_fp.close()

        except (BrokenPipeError, ConnectionResetError):
            # Client cancelled or finished range probe
            return
        except urllib.error.HTTPError as he:
            try:
                self._send_json(he.code, {"ok": False, "error": f"TikTok CDN trả về lỗi HTTP {he.code}"})
            except Exception:
                pass
        except Exception as exc:
            try:
                self._send_json(502, {"ok": False, "error": f"Lỗi tải luồng video: {exc}"})
            except Exception:
                pass

    def _serve_static(self, req_path: str):
        if req_path in ("", "/"):
            req_path = "/index.html"

        safe_rel = os.path.normpath(req_path.lstrip("/"))
        target = (STATIC_DIR / safe_rel).resolve()

        if not str(target).startswith(str(STATIC_DIR.resolve())) or not target.is_file():
            self._send_json(404, {"ok": False, "error": "Không tìm thấy trang"})
            return

        ctype, _ = mimetypes.guess_type(str(target))
        if target.suffix == ".js":
            ctype = "application/javascript; charset=utf-8"
        elif target.suffix == ".css":
            ctype = "text/css; charset=utf-8"
        elif target.suffix == ".html":
            ctype = "text/html; charset=utf-8"
        elif target.suffix == ".json":
            ctype = "application/manifest+json; charset=utf-8"
        elif target.suffix == ".svg":
            ctype = "image/svg+xml"

        data = target.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", ctype or "application/octet-stream")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(data)


def run_server(host: str = "0.0.0.0", port: int = 8686):
    server = ThreadingHTTPServer((host, port), AppRequestHandler)
    ips = get_lan_ips()
    print("=" * 62)
    print("  TIKTOK HD DOWNLOADER & NHẬN DIỆN GIỎ HÀNG (MOBILE WEB APP)")
    print("=" * 62)
    print(f"  - Mở trên máy tính này : http://localhost:{port}")
    for ip in ips:
        print(f"  - Mở trên điện thoại   : http://{ip}:{port}")
    print("  (Điện thoại chỉ cần kết nối cùng mạng Wi-Fi hoặc bấm nút QR trên web)")
    print("=" * 62)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nĐang tắt máy chủ...")
        server.server_close()


if __name__ == "__main__":
    env_port = int(os.environ.get("PORT", "8686"))
    run_server(port=env_port)
