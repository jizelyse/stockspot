import unittest
from datetime import date, timedelta
from types import SimpleNamespace

from app import models, backtest, planner
from app.server import authorized

CFG = SimpleNamespace(lead_time_days=3, review_days=7, z=1.28, horizon_sim=60)
TODAY = date(2026, 1, 15)


def weekly(n, base=10.0, amp=(0.8, 0.8, 0.9, 1.0, 1.1, 1.4, 1.0)):
    return [base * amp[i % 7] for i in range(n)]


class TestModels(unittest.TestCase):
    def test_seasonal_naive_repeats_last_week(self):
        h = [1, 2, 3, 4, 5, 6, 7, 8]
        self.assertEqual(models.seasonal_naive(h, 3), [2.0, 3.0, 4.0])

    def test_moving_average(self):
        self.assertEqual(models.moving_average([1, 2, 3, 4], 2, 2), [3.5, 3.5])

    def test_ses_flat_series_stays_flat(self):
        self.assertAlmostEqual(models.ses([5.0] * 30, 1, 0.3)[0], 5.0)

    def test_empty_history_is_zero(self):
        for fn in models.MODELS.values():
            self.assertEqual(fn([], 3), [0.0, 0.0, 0.0])

    def test_weekly_ses_learns_weekday_pattern(self):
        hist = weekly(84)
        fc = models.seasonal_ses(hist, 7)
        truth = [10.0 * a for a in (0.8, 0.8, 0.9, 1.0, 1.1, 1.4, 1.0)]
        # shrinkage deliberately pulls the pattern ~25% toward flat with only 12 weeks of data
        for f, t in zip(fc, truth):
            self.assertAlmostEqual(f, t, delta=1.2)
        self.assertEqual(fc.index(max(fc)), 5)   # the busiest weekday is still identified

    def test_croston_on_sporadic_demand(self):
        hist = ([0] * 3 + [2]) * 20           # 2 units every 4th day -> 0.5/day
        self.assertAlmostEqual(models.croston_sba(hist, 1)[0], 0.5, delta=0.1)

    def test_croston_all_zero(self):
        self.assertEqual(models.croston_sba([0] * 40, 2), [0.0, 0.0])

    def test_indices_average_one(self):
        idx = models.seasonal_indices(weekly(70))
        self.assertAlmostEqual(sum(idx) / 7, 1.0)


class TestBacktest(unittest.TestCase):
    def test_origins_end_at_last_possible_fold(self):
        o = backtest.origins(120)
        self.assertEqual(o[-1], 113)
        self.assertTrue(all(b - a == 7 for a, b in zip(o, o[1:])))

    def test_too_short_returns_none(self):
        self.assertIsNone(backtest.select_and_evaluate([3.0] * 50))

    def test_pattern_beats_baseline_on_noisy_weekly_demand(self):
        import random
        rnd = random.Random(1)
        s = [max(0, round(x + rnd.gauss(0, 3))) for x in weekly(120)]
        ev = backtest.select_and_evaluate(s)
        self.assertIsNotNone(ev)
        self.assertLessEqual(ev["holdout_mae"], ev["baseline_mae"] * 1.05)
        self.assertEqual(ev["holdout_folds"], 4)

    def test_holdout_not_used_for_selection(self):
        s = weekly(120)
        ev = backtest.select_and_evaluate(s)
        self.assertEqual(ev["selection_folds"] + ev["holdout_folds"], len(backtest.origins(120)))


class TestPlanner(unittest.TestCase):
    def test_expiry_waste_fifo(self):
        # 10 units expire in 2 days, demand 1/day -> 8 wasted; second batch absorbs later demand
        b = [(10.0, TODAY + timedelta(days=2)), (50.0, TODAY + timedelta(days=100))]
        w = planner.expiry_waste(b, [1.0] * 10, TODAY)
        self.assertEqual(len(w), 1)
        self.assertAlmostEqual(w[0]["units"], 8.0)

    def test_no_waste_when_sold_in_time(self):
        w = planner.expiry_waste([(5.0, TODAY + timedelta(days=10))], [1.0] * 20, TODAY)
        self.assertEqual(w, [])

    def test_no_expiry_batches_never_wasted(self):
        self.assertEqual(planner.expiry_waste([(99.0, None)], [0.1] * 60, TODAY), [])

    def test_days_of_cover(self):
        self.assertEqual(planner.days_of_cover(10, [2.0] * 30), 5.0)
        self.assertIsNone(planner.days_of_cover(1000, [1.0] * 30))
        self.assertEqual(planner.days_of_cover(0, [1.0] * 5), 0.0)

    def _prod(self, qty, exp=None, cost=10.0):
        return {"product_id": 1, "sku": "X", "name": "X", "unit": "pc", "cost_price": cost,
                "reorder_level": 5, "batches": [(float(qty), exp)]}

    def test_reorder_now_when_stock_below_lead_time_demand(self):
        r = planner.plan_product(self._prod(5), [10.0] * 120, TODAY, CFG)
        self.assertEqual(r["status"], "REORDER NOW")
        self.assertGreater(r["suggested_order"], 60)

    def test_ok_when_well_stocked(self):
        r = planner.plan_product(self._prod(500), [10.0] * 120, TODAY, CFG)
        self.assertEqual(r["status"], "OK")
        self.assertEqual(r["suggested_order"], 0)

    def test_out_of_stock(self):
        r = planner.plan_product(self._prod(0), [10.0] * 120, TODAY, CFG)
        self.assertEqual(r["status"], "OUT")

    def test_expired_stock_is_not_sellable(self):
        r = planner.plan_product(self._prod(40, TODAY - timedelta(days=1)), [5.0] * 120, TODAY, CFG)
        self.assertEqual(r["on_hand"], 0)
        self.assertEqual(r["expired_units"], 40)

    def test_expiry_risk_cost(self):
        r = planner.plan_product(self._prod(100, TODAY + timedelta(days=5), cost=20.0), [2.0] * 120, TODAY, CFG)
        self.assertGreater(r["expiry_risk"]["units"], 80)
        self.assertAlmostEqual(r["expiry_risk"]["cost"], r["expiry_risk"]["units"] * 20.0, delta=20)

    def test_sparse_history_flagged_not_crashing(self):
        r = planner.plan_product(self._prod(5), [0.0] * 119 + [1.0], TODAY, CFG)
        self.assertEqual(r["method"], "too_sparse")

    def test_short_history_flagged(self):
        r = planner.plan_product(self._prod(5), [3.0] * 30, TODAY, CFG)
        self.assertEqual(r["method"], "short_history")
        self.assertIsNone(r["backtest"])


class TestAuth(unittest.TestCase):
    def test_token_check(self):
        self.assertTrue(authorized("abc", "abc"))
        self.assertFalse(authorized("abd", "abc"))
        self.assertFalse(authorized(None, "abc"))
        self.assertTrue(authorized(None, ""))


if __name__ == "__main__":
    unittest.main()
