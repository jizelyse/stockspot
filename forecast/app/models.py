"""Demand-forecasting models: small, explainable, dependency-free.

Every model has the signature  fn(history, horizon) -> list[float]
where `history` is daily units sold (oldest first, last item = yesterday) and the
result is the expected units per day for the next `horizon` days.

Why classical models and not a neural network? A corner shop has tens of products and
a few months of data. At that size, simple models are usually as accurate as deep
models, cheap to run on a 1 GB VM, and the owner can be told *why* a number came out.
Model choice is made per product by backtesting (see backtest.py), not by hand.
"""
from __future__ import annotations

from typing import Callable, Dict, List, Sequence

Series = Sequence[float]
PERIOD = 7  # weekly seasonality


def _mean(xs: Series) -> float:
    return sum(xs) / len(xs) if len(xs) else 0.0


# --- Baseline: what a shopkeeper does without a model -----------------------------
def seasonal_naive(hist: Series, h: int, period: int = PERIOD) -> List[float]:
    """Next week looks like last week (same weekday, one week ago)."""
    n = len(hist)
    if n == 0:
        return [0.0] * h
    if n < period:
        return [float(hist[-1])] * h
    return [float(hist[n - period + (i % period)]) for i in range(h)]


# --- Level-only models -------------------------------------------------------------
def moving_average(hist: Series, h: int, window: int) -> List[float]:
    if not len(hist):
        return [0.0] * h
    return [_mean(hist[-window:])] * h


def ses(hist: Series, h: int, alpha: float) -> List[float]:
    """Simple exponential smoothing: recent days weigh more than old ones."""
    if not len(hist):
        return [0.0] * h
    level = _mean(hist[: min(PERIOD, len(hist))])
    for x in hist:
        level = alpha * x + (1 - alpha) * level
    return [level] * h


# --- Weekly pattern + smoothed level --------------------------------------------------
def seasonal_indices(hist: Series, period: int = PERIOD, shrink: float = 4.0) -> List[float]:
    """Weekday multipliers (1.0 = average day). Shrunk toward 1.0 when there are few weeks,
    so one odd Saturday cannot invent a pattern."""
    n, overall = len(hist), _mean(hist)
    if n < 2 * period or overall <= 0:
        return [1.0] * period
    weeks = n / period
    w = weeks / (weeks + shrink)
    idx = [1 + w * (_mean(hist[j::period]) / overall - 1) for j in range(period)]
    s = _mean(idx)
    return [max(i / s, 0.05) for i in idx]


def seasonal_ses(hist: Series, h: int, alpha: float = 0.2, period: int = PERIOD) -> List[float]:
    if not len(hist):
        return [0.0] * h
    idx = seasonal_indices(hist, period)
    deseason = [x / idx[i % period] for i, x in enumerate(hist)]
    level = ses(deseason, 1, alpha)[0]
    n = len(hist)
    return [level * idx[(n + k) % period] for k in range(h)]


# --- Intermittent demand (many zero days) -------------------------------------------------
def croston_sba(hist: Series, h: int, alpha: float = 0.1) -> List[float]:
    """Croston with the Syntetos-Boylan bias correction: smooths the size of a sale and the
    gap between sales separately. Built for slow movers such as frozen goods."""
    z = p = None
    q = 1
    for x in hist:
        if x > 0:
            if z is None:
                z, p = float(x), float(q)
            else:
                z += alpha * (x - z)
                p += alpha * (q - p)
            q = 1
        else:
            q += 1
    if z is None or not p:
        return [0.0] * h
    return [(1 - alpha / 2) * z / p] * h


BASELINE = "seasonal_naive"

MODELS: Dict[str, Callable[[Series, int], List[float]]] = {
    BASELINE: seasonal_naive,
    "moving_avg_7": lambda x, h: moving_average(x, h, 7),
    "moving_avg_28": lambda x, h: moving_average(x, h, 28),
    "ses_0.1": lambda x, h: ses(x, h, 0.1),
    "ses_0.3": lambda x, h: ses(x, h, 0.3),
    "weekly_ses": seasonal_ses,
    "croston_sba": croston_sba,
}

# Used only to break ties: prefer the simpler model when scores are equal.
COMPLEXITY = {BASELINE: 0, "moving_avg_7": 1, "moving_avg_28": 1, "ses_0.1": 2, "ses_0.3": 2,
              "croston_sba": 3, "weekly_ses": 4}

DESCRIPTIONS = {
    BASELINE: "Same as last week (baseline)",
    "moving_avg_7": "7-day average",
    "moving_avg_28": "28-day average",
    "ses_0.1": "Smoothed average (slow to react)",
    "ses_0.3": "Smoothed average (quick to react)",
    "weekly_ses": "Weekday pattern + smoothed level",
    "croston_sba": "Slow-mover model (sporadic sales)",
}
