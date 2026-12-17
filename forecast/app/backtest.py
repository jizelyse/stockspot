"""Rolling-origin backtesting and model selection.

For one product's daily sales history we repeatedly pretend it is some past day, forecast
the next 7 days using only data before that day, and compare with what really sold.

The most recent weeks are a HOLD-OUT: they are never used to choose the model. Choosing a
model on the same weeks you then report would make the result look better than it is.

    |------------- selection folds (choose model) -------------|--- hold-out (report) ---|
"""
from __future__ import annotations

import math
from typing import Dict, List, Optional, Sequence

from .models import BASELINE, COMPLEXITY, MODELS

H = 7
MIN_TRAIN = 28
STEP = 7
HOLDOUT_FOLDS = 4


def origins(n: int, h: int = H, min_train: int = MIN_TRAIN, step: int = STEP) -> List[int]:
    """Forecast origins anchored at the end of the series (last origin = n - h)."""
    out, t = [], n - h
    while t >= min_train:
        out.append(t)
        t -= step
    return sorted(out)


def score(series: Sequence[float], name: str, ts: Sequence[int], h: int = H) -> Dict[str, float]:
    fn = MODELS[name]
    errs: List[float] = []
    abs_err = actual = wk_err = 0.0
    for t in ts:
        fc = fn(series[:t], h)
        act = series[t:t + h]
        e = [a - f for a, f in zip(act, fc)]
        errs.extend(e)
        abs_err += sum(abs(x) for x in e)
        actual += sum(act)
        wk_err += abs(sum(act) - sum(fc))
    days = max(len(errs), 1)
    return {"mae": abs_err / days, "abs_err": abs_err, "actual": actual, "wk_err": wk_err,
            "rmse": math.sqrt(sum(x * x for x in errs) / days), "days": len(errs)}


def select_and_evaluate(series: Sequence[float], h: int = H) -> Optional[dict]:
    """Pick the best model on the selection folds, then report it against the baseline on
    the untouched hold-out folds. Returns None when the history is too short."""
    n = len(series)
    ts = origins(n, h)
    if len(ts) < HOLDOUT_FOLDS + 2:
        return None
    hold, sel = ts[-HOLDOUT_FOLDS:], ts[:-HOLDOUT_FOLDS]
    sel_scores = {name: score(series, name, sel, h)["mae"] for name in MODELS}
    best = min(sel_scores, key=lambda k: (round(sel_scores[k], 9), COMPLEXITY[k], k))
    hb = score(series, best, hold, h)
    hn = score(series, BASELINE, hold, h)
    all_rmse = score(series, best, ts, h)["rmse"]
    skill = (1 - hb["mae"] / hn["mae"]) if hn["mae"] > 1e-9 else 0.0
    return {
        "model": best,
        "selection_mae": {k: round(v, 3) for k, v in sel_scores.items()},
        "selection_folds": len(sel),
        "holdout_folds": len(hold),
        "holdout_mae": hb["mae"],
        "baseline_mae": hn["mae"],
        "skill": skill,                      # 0.25 = 25% lower error than "same as last week"
        "holdout_abs_err": hb["abs_err"],
        "baseline_abs_err": hn["abs_err"],
        "holdout_actual": hb["actual"],
        "holdout_wk_err": hb["wk_err"],
        "baseline_wk_err": hn["wk_err"],
        "sigma_daily": all_rmse,             # typical daily forecast error -> safety stock
    }
