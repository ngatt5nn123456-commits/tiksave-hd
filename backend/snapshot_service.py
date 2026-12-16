from datetime import date, timedelta
from backend.database import get_db


def record_product_snapshot(item_id: int, price: int, historical_sold: int, review_count: int = 0, snapshot_date: str | None = None) -> None:
    """Records or updates a daily snapshot for a product and recomputes 7d/30d revenue metrics."""
    snap_date = snapshot_date or date.today().isoformat()
    with get_db() as conn:
        prev = conn.execute(
            """
            SELECT historical_sold, snapshot_date
            FROM product_snapshots
            WHERE item_id = ? AND snapshot_date < ?
            ORDER BY snapshot_date DESC
            LIMIT 1
            """,
            (item_id, snap_date),
        ).fetchone()

        if prev:
            delta_sold = max(0, historical_sold - int(prev["historical_sold"]))
        else:
            # First-time snapshot for newly discovered product: conservative daily estimate (~1.2% of cumulative or review velocity)
            delta_sold = max(1, int(round(historical_sold * 0.008))) if historical_sold > 0 else 0

        daily_revenue = delta_sold * price

        conn.execute(
            """
            INSERT INTO product_snapshots (
                item_id, snapshot_date, price, historical_sold, daily_sold, daily_revenue, review_count
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(item_id, snapshot_date) DO UPDATE SET
                price = excluded.price,
                historical_sold = excluded.historical_sold,
                daily_sold = excluded.daily_sold,
                daily_revenue = excluded.daily_revenue,
                review_count = excluded.review_count
            """,
            (item_id, snap_date, price, historical_sold, delta_sold, daily_revenue, review_count),
        )

    recompute_product_metrics(item_id)


def recompute_product_metrics(item_id: int) -> dict:
    """Aggregates 7d/30d sold units, estimated revenue, and 7d growth rate from time-series snapshots."""
    today = date.today()
    d_7 = (today - timedelta(days=6)).isoformat()
    d_14 = (today - timedelta(days=13)).isoformat()
    d_30 = (today - timedelta(days=29)).isoformat()

    with get_db() as conn:
        rows_30 = conn.execute(
            """
            SELECT snapshot_date, price, daily_sold, daily_revenue
            FROM product_snapshots
            WHERE item_id = ? AND snapshot_date >= ?
            ORDER BY snapshot_date ASC
            """,
            (item_id, d_30),
        ).fetchall()

        sold_30d = sum(int(r["daily_sold"]) for r in rows_30)
        rev_30d = sum(int(r["daily_revenue"]) for r in rows_30)

        sold_7d = sum(int(r["daily_sold"]) for r in rows_30 if r["snapshot_date"] >= d_7)
        rev_7d = sum(int(r["daily_revenue"]) for r in rows_30 if r["snapshot_date"] >= d_7)

        prev_7d = sum(
            int(r["daily_sold"])
            for r in rows_30
            if d_14 <= r["snapshot_date"] < d_7
        )

        if prev_7d > 0:
            growth_7d = round(((sold_7d - prev_7d) / prev_7d) * 100.0, 1)
        elif sold_7d > 0:
            growth_7d = 100.0
        else:
            growth_7d = 0.0

        conn.execute(
            """
            UPDATE products
            SET sold_7d = ?, sold_30d = ?, revenue_7d = ?, revenue_30d = ?,
                growth_rate_7d = ?, updated_at = CURRENT_TIMESTAMP
            WHERE item_id = ?
            """,
            (sold_7d, sold_30d, rev_7d, rev_30d, growth_7d, item_id),
        )

    return {
        "item_id": item_id,
        "sold_7d": sold_7d,
        "sold_30d": sold_30d,
        "revenue_7d": rev_7d,
        "revenue_30d": rev_30d,
        "growth_rate_7d": growth_7d,
    }
