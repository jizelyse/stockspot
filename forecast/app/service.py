from __future__ import annotations

import threading
import time
from datetime import datetime, timezone

from . import repo
from .planner import plan_product, summarize

_STATUS_ORDER = {"OUT": 0, "REORDER NOW": 1, "ORDER SOON": 2, "OK": 3, "NO DEMAND": 4}


def build_report(snapshot: dict, cfg) -> dict:
    """Pure: snapshot in, JSON-serialisable report out."""
    plans = []
    for p in snapshot["products"]:
        prod = {"product_id": p["product_id"], "sku": p["sku"], "name": p["product_name"], "unit": p["unit"],
                "cost_price": float(p["cost_price"]), "reorder_level": int(p["reorder_level"]),
                "batches": snapshot["batches"].get(p["product_id"], [])}
        plans.append(plan_product(prod, snapshot["series"][p["product_id"]], snapshot["today"], cfg))
    plans.sort(key=lambda x: (_STATUS_ORDER.get(x["status"], 9), -x["expiry_risk"]["cost"], x["name"]))
    for p in plans:
        fe = p["expiry_risk"]["first_expiry"]
        p["expiry_risk"]["first_expiry"] = fe.isoformat() if fe else None
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "as_of": snapshot["today"].isoformat(),
        "settings": {"lead_time_days": cfg.lead_time_days, "review_days": cfg.review_days,
                     "service_level_z": cfg.z, "history_days": cfg.history_days},
        "summary": summarize(plans),
        "products": plans,
    }


def compute(cfg) -> dict:
    conn = repo.connect(cfg)
    try:
        snap = repo.load_snapshot(conn, cfg.history_days)
    finally:
        conn.close()
    return build_report(snap, cfg)


class Cache:
    """Recompute at most once per `ttl` seconds; concurrent requests share one computation."""

    def __init__(self, ttl: int):
        self.ttl, self._lock, self._at, self._val = ttl, threading.Lock(), 0.0, None

    def get(self, fn):
        with self._lock:
            if self._val is None or time.monotonic() - self._at > self.ttl:
                self._val, self._at = fn(), time.monotonic()
            return self._val
