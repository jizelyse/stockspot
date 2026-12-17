"""Read-only data access. The service connects as a MariaDB user that only has SELECT."""
from __future__ import annotations

from datetime import date, timedelta
from typing import Dict, List

import pymysql
import pymysql.cursors


def connect(cfg):
    return pymysql.connect(
        host=cfg.db_host, user=cfg.db_user, password=cfg.db_pass, database=cfg.db_name,
        charset="utf8mb4", cursorclass=pymysql.cursors.DictCursor,
        connect_timeout=5, read_timeout=20, init_command=f"SET time_zone='{cfg.db_tz}'",
    )


def load_snapshot(conn, history_days: int) -> dict:
    """One consistent read: today's date (per the database), products, batches, daily sales."""
    with conn.cursor() as c:
        c.execute("SELECT CURDATE() AS d")
        today: date = c.fetchone()["d"]
        c.execute("SELECT product_id, sku, product_name, unit, cost_price, reorder_level "
                  "FROM products WHERE is_archived = 0 ORDER BY product_name")
        products = c.fetchall()
        c.execute("SELECT product_id, quantity_on_hand, expiry_date FROM stock_batches WHERE quantity_on_hand > 0")
        batches = c.fetchall()
        # Demand = units sold (type OUT). Waste and adjustments are not demand. Today is
        # excluded because it is incomplete.
        c.execute("SELECT product_id, DATE(moved_at) AS d, -SUM(quantity) AS q FROM stock_movements "
                  "WHERE type = 'OUT' AND moved_at >= CURDATE() - INTERVAL %s DAY AND moved_at < CURDATE() "
                  "GROUP BY product_id, DATE(moved_at)", (history_days,))
        sales = c.fetchall()

    start = today - timedelta(days=history_days)
    series: Dict[int, List[float]] = {p["product_id"]: [0.0] * history_days for p in products}
    for r in sales:
        i = (r["d"] - start).days
        if r["product_id"] in series and 0 <= i < history_days:
            series[r["product_id"]][i] += float(r["q"])
    by_prod: Dict[int, list] = {p["product_id"]: [] for p in products}
    for b in batches:
        if b["product_id"] in by_prod:
            by_prod[b["product_id"]].append((float(b["quantity_on_hand"]), b["expiry_date"]))
    return {"today": today, "products": products, "batches": by_prod, "series": series}
