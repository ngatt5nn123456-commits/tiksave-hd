import json
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if os.environ.get("VERCEL") or os.environ.get("VERCEL_ENV"):
    DATA_DIR = Path("/tmp/shopee_analytics_data")
else:
    DATA_DIR = BASE_DIR / "data"
DB_PATH = DATA_DIR / "shopee_analytics.db"


def ensure_data_dir() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)


@contextmanager
def get_db():
    ensure_data_dir()
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    with get_db() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS categories (
                id INTEGER PRIMARY KEY,
                slug TEXT NOT NULL UNIQUE,
                name TEXT NOT NULL,
                icon TEXT DEFAULT '📦',
                description TEXT DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS shops (
                shop_id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                is_mall INTEGER DEFAULT 0,
                rating REAL DEFAULT 4.8,
                location TEXT DEFAULT 'TP. Hồ Chí Minh',
                shop_url TEXT DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS products (
                item_id INTEGER PRIMARY KEY,
                shop_id INTEGER NOT NULL,
                category_id INTEGER NOT NULL,
                name TEXT NOT NULL,
                price INTEGER NOT NULL,
                original_price INTEGER NOT NULL,
                commission_rate REAL DEFAULT 0.0,
                historical_sold INTEGER DEFAULT 0,
                sold_7d INTEGER DEFAULT 0,
                sold_30d INTEGER DEFAULT 0,
                revenue_7d INTEGER DEFAULT 0,
                revenue_30d INTEGER DEFAULT 0,
                growth_rate_7d REAL DEFAULT 0.0,
                rating REAL DEFAULT 4.8,
                review_count INTEGER DEFAULT 0,
                stock INTEGER DEFAULT 100,
                image_url TEXT DEFAULT '',
                product_url TEXT NOT NULL,
                affiliate_url TEXT DEFAULT '',
                tags TEXT DEFAULT '',
                embedding_json TEXT DEFAULT '',
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (shop_id) REFERENCES shops(shop_id) ON DELETE CASCADE,
                FOREIGN KEY (category_id) REFERENCES categories(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS product_snapshots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                item_id INTEGER NOT NULL,
                snapshot_date TEXT NOT NULL,
                price INTEGER NOT NULL,
                historical_sold INTEGER NOT NULL,
                daily_sold INTEGER NOT NULL DEFAULT 0,
                daily_revenue INTEGER NOT NULL DEFAULT 0,
                review_count INTEGER NOT NULL DEFAULT 0,
                UNIQUE(item_id, snapshot_date),
                FOREIGN KEY (item_id) REFERENCES products(item_id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS kols (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                handle TEXT NOT NULL UNIQUE,
                platform TEXT NOT NULL DEFAULT 'YouTube',
                followers INTEGER DEFAULT 0,
                category_focus TEXT DEFAULT '',
                channel_url TEXT DEFAULT '',
                avatar_color TEXT DEFAULT '#ee4d2d',
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS kol_promotions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                kol_id INTEGER NOT NULL,
                item_id INTEGER NOT NULL,
                content_title TEXT NOT NULL,
                content_url TEXT NOT NULL,
                affiliate_short_url TEXT DEFAULT '',
                platform TEXT NOT NULL DEFAULT 'YouTube',
                views INTEGER DEFAULT 0,
                likes INTEGER DEFAULT 0,
                estimated_clicks INTEGER DEFAULT 0,
                published_at TEXT NOT NULL,
                UNIQUE(kol_id, item_id, content_url),
                FOREIGN KEY (kol_id) REFERENCES kols(id) ON DELETE CASCADE,
                FOREIGN KEY (item_id) REFERENCES products(item_id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS app_settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP
            );

            CREATE INDEX IF NOT EXISTS idx_products_category ON products(category_id);
            CREATE INDEX IF NOT EXISTS idx_products_rev30d ON products(revenue_30d DESC);
            CREATE INDEX IF NOT EXISTS idx_snapshots_item_date ON product_snapshots(item_id, snapshot_date);
            CREATE INDEX IF NOT EXISTS idx_kol_promo_item ON kol_promotions(item_id);
            CREATE INDEX IF NOT EXISTS idx_kol_promo_kol ON kol_promotions(kol_id);
            """
        )


def get_setting(key: str, default: str = "") -> str:
    with get_db() as conn:
        row = conn.execute("SELECT value FROM app_settings WHERE key = ?", (key,)).fetchone()
        if row and row["value"]:
            return row["value"]
    env_val = os.environ.get(key.upper(), "").strip()
    return env_val if env_val else default


def set_setting(key: str, value: str) -> None:
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO app_settings (key, value, updated_at)
            VALUES (?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = CURRENT_TIMESTAMP
            """,
            (key, value),
        )


def get_all_settings_masked() -> dict:
    keys = [
        "shopee_app_id",
        "shopee_app_secret",
        "youtube_api_key",
        "gemini_api_key",
        "addlivetag_api_key",
        "shopee_affiliate_id",
        "shopee_sub_id",
    ]
    result = {}
    for k in keys:
        val = get_setting(k, "")
        if "secret" in k or "key" in k:
            result[k] = ("••••••••" + val[-4:]) if len(val) > 4 else ("••••" if val else "")
            result[f"{k}_configured"] = bool(val)
        else:
            result[k] = val
            result[f"{k}_configured"] = bool(val)
    return result
