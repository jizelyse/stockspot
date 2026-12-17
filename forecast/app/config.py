import os
from dataclasses import dataclass


def _i(name: str, default: int) -> int:
    return int(os.environ.get(name, default))


def _f(name: str, default: float) -> float:
    return float(os.environ.get(name, default))


@dataclass(frozen=True)
class Config:
    db_host: str
    db_name: str
    db_user: str
    db_pass: str
    db_tz: str
    token: str
    lead_time_days: int      # days between ordering and delivery
    review_days: int         # how often the owner reviews / places orders
    z: float                 # service-level factor: 1.28 ~ 90%, 1.65 ~ 95%
    history_days: int
    horizon_sim: int         # days simulated for cover and expiry risk
    cache_seconds: int
    port: int


def load() -> Config:
    e = os.environ.get
    return Config(
        db_host=e("DB_HOST", "127.0.0.1"),
        db_name=e("DB_NAME", "stockspot"),
        db_user=e("FORECAST_DB_USER", "forecast_ro"),
        db_pass=e("FORECAST_DB_PASS", ""),
        db_tz=e("DB_TZ_OFFSET", "+08:00"),
        token=e("FORECAST_TOKEN", ""),
        lead_time_days=_i("LEAD_TIME_DAYS", 3),
        review_days=_i("REVIEW_DAYS", 7),
        z=_f("SERVICE_LEVEL_Z", 1.28),
        history_days=_i("HISTORY_DAYS", 120),
        horizon_sim=_i("SIM_HORIZON_DAYS", 60),
        cache_seconds=_i("CACHE_SECONDS", 300),
        port=_i("PORT", 8000),
    )
