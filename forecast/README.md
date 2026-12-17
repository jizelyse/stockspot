# StockSpot forecast service

A small Python service that turns stock-movement history into decisions: **what to reorder, how much, and what may
expire unsold.** Standard library plus PyMySQL. Runs as its own container.

## API
| Endpoint | Auth | Purpose |
| --- | --- | --- |
| `GET /health` | none | Liveness and database reachability (Docker HEALTHCHECK) |
| `GET /forecast` | `X-Forecast-Token` header | Full report as JSON, cached 5 minutes |

## How it works
1. **Demand** = units sold per day (`stock_movements` of type `OUT`) for the last 120 days, up to yesterday.
2. **Candidate models** (`app/models.py`): same-as-last-week (the baseline), 7- and 28-day averages, two exponential
   smoothers, weekday-pattern + smoothed level, and Croston-SBA for slow movers.
3. **Selection** (`app/backtest.py`): rolling-origin backtest, 7-day horizon. The model with the lowest error on the
   earlier folds is chosen. **The most recent 4 weeks are never used for choosing**; they are the hold-out on which accuracy
   is reported against the baseline.
4. **Decisions** (`app/planner.py`), with lead time L=3 days, review period R=7 days, service factor z=1.28 (about 90%):
   * safety stock = z x (typical forecast error) x sqrt(L)
   * reorder point = forecast/day x L + safety stock; target = forecast/day x (L + R) + safety stock
   * status: REORDER NOW (stock at or below the reorder point), ORDER SOON (below target), OK, OUT
   * expiry risk: sell stock first-expiry-first-out at the forecast rate and count units left on each expiry date

Settings (environment): `LEAD_TIME_DAYS`, `REVIEW_DAYS`, `SERVICE_LEVEL_Z`, `HISTORY_DAYS`, `CACHE_SECONDS`.

## Limits (read before trusting a number)
* The demo history is **synthetic** (`database/gen_demo_history.py`). Accuracy figures on it show the pipeline works; they
  say nothing about a real shop. Re-run the backtest on real sales before quoting any number.
* Days with no stock record zero sales (censored demand), so demand can be understated.
* Promotions, holidays and price changes are not modelled. Incoming purchase orders are not counted in the expiry simulation.
* Daily forecasts are noisy. On the demo data, 7-day *total* error is about the same as the baseline; the gain is in daily
  accuracy and in the safety-stock sizing.
* Classical statistical models, not deep learning. That is deliberate at this data size.

## Tests
`python3 -m unittest discover -s tests -t . -v` (24 tests: models, backtest, planner rules, token check).
