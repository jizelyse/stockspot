"""Turns forecasts into decisions: when to reorder, how much, and what may expire unsold.

Pure functions (no database, no clock) so every rule is unit-testable.
"""
from __future__ import annotations

import math
from datetime import date, timedelta
from typing import Dict, List, Optional, Sequence, Tuple

from .backtest import select_and_evaluate
from .models import DESCRIPTIONS, MODELS

MIN_DAYS_FOR_BACKTEST = 70   # 2 selection + 4 hold-out folds of 7 days after a 28-day warm-up
MIN_UNITS_TO_MODEL = 10      # fewer total sales than this in the window = too sparse to model

Batch = Tuple[float, Optional[date]]  # (quantity, expiry date or None)


def expiry_waste(batches: Sequence[Batch], forecast: Sequence[float], today: date) -> List[dict]:
    """Simulate selling forecast demand first-expiry-first-out and report units that
    reach their expiry date unsold. Batches with no expiry date are sold last."""
    stock = sorted(([q, e] for q, e in batches if q > 0),
                   key=lambda s: (s[1] is None, s[1] or date.max))
    wasted: List[dict] = []
    for d, demand in enumerate(forecast):
        day = today + timedelta(days=d)
        for s in stock:
            if s[1] is not None and s[1] <= day and s[0] > 1e-9:
                wasted.append({"expiry": s[1], "units": s[0]})
                s[0] = 0.0
        for s in stock:
            if demand <= 1e-12:
                break
            take = min(s[0], demand)
            s[0] -= take
            demand -= take
    return wasted


def days_of_cover(on_hand: float, forecast: Sequence[float]) -> Optional[float]:
    """Days until forecast demand uses up the stock (fractional); None if it lasts the whole horizon."""
    if on_hand <= 0:
        return 0.0
    cum = 0.0
    for i, f in enumerate(forecast):
        if cum + f >= on_hand:
            return round(i + (on_hand - cum) / f, 1) if f > 0 else float(i)
        cum += f
    return None


def plan_product(prod: dict, hist: Sequence[float], today: date, cfg) -> dict:
    """prod: product_id, sku, name, unit, cost_price, reorder_level, batches[(qty, expiry)]."""
    n, total = len(hist), sum(hist)
    ev = None
    note = ""
    if total < MIN_UNITS_TO_MODEL:
        model, method = "moving_avg_28", "too_sparse"
        note = "Fewer than 10 units sold in the history window; treat the numbers as rough."
    elif n < MIN_DAYS_FOR_BACKTEST:
        model, method = "moving_avg_7", "short_history"
        note = f"Only {n} days of history (need {MIN_DAYS_FOR_BACKTEST} to backtest); using a 7-day average."
    else:
        ev = select_and_evaluate(hist)
        model, method = (ev["model"], "backtested") if ev else ("moving_avg_28", "short_history")

    fc = [max(0.0, x) for x in MODELS[model](hist, cfg.horizon_sim)]
    rate = sum(fc[:7]) / 7.0

    sellable = [(q, e) for q, e in prod["batches"] if q > 0 and (e is None or e > today)]
    expired_units = sum(q for q, e in prod["batches"] if q > 0 and e is not None and e <= today)
    on_hand = sum(q for q, _ in sellable)

    sigma = ev["sigma_daily"] if ev else math.sqrt(max(rate, 0.1))
    lead, review = cfg.lead_time_days, cfg.review_days
    safety = cfg.z * sigma * math.sqrt(lead)
    reorder_point = rate * lead + safety
    target = rate * (lead + review) + safety

    if rate < 0.02:
        status = "NO DEMAND" if on_hand > 0 else "OK"
        suggested = 0
    elif on_hand <= 0:
        status, suggested = "OUT", math.ceil(target)
    elif on_hand <= reorder_point:
        status, suggested = "REORDER NOW", math.ceil(target - on_hand)
    elif on_hand <= target:
        status, suggested = "ORDER SOON", math.ceil(target - on_hand)
    else:
        status, suggested = "OK", 0

    waste = expiry_waste(sellable, fc, today)
    risk_units = sum(w["units"] for w in waste)
    risk = {
        "units": int(round(risk_units)),
        "cost": round(risk_units * prod["cost_price"], 2),
        "first_expiry": min((w["expiry"] for w in waste), default=None),
    }
    if risk["units"] < 1:
        risk = {"units": 0, "cost": 0.0, "first_expiry": None}

    bt = None
    if ev:
        bt = {
            "holdout_mae": round(ev["holdout_mae"], 3),
            "baseline_mae": round(ev["baseline_mae"], 3),
            "skill": round(ev["skill"], 3),
            "holdout_abs_err": round(ev["holdout_abs_err"], 3),
            "baseline_abs_err": round(ev["baseline_abs_err"], 3),
            "holdout_actual": round(ev["holdout_actual"], 3),
            "holdout_wk_err": round(ev["holdout_wk_err"], 3),
            "baseline_wk_err": round(ev["baseline_wk_err"], 3),
            "selection_folds": ev["selection_folds"],
            "holdout_folds": ev["holdout_folds"],
            "selection_mae": ev["selection_mae"],
        }

    return {
        "product_id": prod["product_id"], "sku": prod["sku"], "name": prod["name"], "unit": prod["unit"],
        "on_hand": int(round(on_hand)), "expired_units": int(round(expired_units)),
        "reorder_level": prod["reorder_level"],
        "avg_daily": round(rate, 2),
        "days_of_cover": days_of_cover(on_hand, fc),
        "reorder_point": round(reorder_point, 1), "safety_stock": round(safety, 1),
        "suggested_order": int(max(0, suggested)),
        "status": status,
        "expiry_risk": risk,
        "model": model, "model_label": DESCRIPTIONS[model], "method": method, "note": note,
        "backtest": bt,
        "history": [round(x, 2) for x in hist[-28:]],
        "forecast": [round(x, 2) for x in fc[:14]],
    }


def summarize(products: Sequence[dict]) -> dict:
    bt = [p["backtest"] for p in products if p["backtest"]]
    act = sum(b["holdout_actual"] for b in bt)
    m_err = sum(b["holdout_abs_err"] for b in bt)
    b_err = sum(b["baseline_abs_err"] for b in bt)
    m_wk = sum(b["holdout_wk_err"] for b in bt)
    b_wk = sum(b["baseline_wk_err"] for b in bt)
    return {
        "products": len(products),
        "reorder_now": sum(1 for p in products if p["status"] in ("REORDER NOW", "OUT")),
        "order_soon": sum(1 for p in products if p["status"] == "ORDER SOON"),
        "expiry_risk_units": sum(p["expiry_risk"]["units"] for p in products),
        "expiry_risk_cost": round(sum(p["expiry_risk"]["cost"] for p in products), 2),
        "backtested_products": len(bt),
        "beats_baseline": sum(1 for b in bt if b["holdout_mae"] < b["baseline_mae"] - 1e-9),
        "holdout_wape_model": round(m_err / act, 3) if act else None,
        "holdout_wape_baseline": round(b_err / act, 3) if act else None,
        "holdout_week_wape_model": round(m_wk / act, 3) if act else None,
        "holdout_week_wape_baseline": round(b_wk / act, 3) if act else None,
    }
