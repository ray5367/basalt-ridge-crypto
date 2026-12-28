import math
import unittest

from bot import build_basket, coin_signal, regime_scale


def series(start, daily, days=30, wiggle=0.004):
    out, price = [], start
    for i in range(days):
        price *= 1 + daily + wiggle * math.sin(i * 1.7)
        out.append(price)
    return out


class SignalTests(unittest.TestCase):
    def test_uptrend_scores_positive(self):
        sig = coin_signal(series(100, 0.006))
        self.assertGreater(sig["score"], 0)
        self.assertGreater(sig["week"], 0)

    def test_downtrend_scores_negative(self):
        sig = coin_signal(series(100, -0.006))
        self.assertLess(sig["score"], 0)

    def test_short_series_rejected(self):
        self.assertIsNone(coin_signal([1.0, 2.0, 3.0]))

    def test_basket_caps_and_minimum(self):
        signals = {}
        for i in range(12):
            signals[f"C{i}-USD"] = {"price": 10.0, "vol": 0.01 + i * 0.001,
                                    "week": 0.05, "month": 0.1,
                                    "score": 2.0 - i * 0.1}
        basket = build_basket(signals, gross=9000)
        self.assertLessEqual(len(basket), 10)
        self.assertTrue(all(220 <= v <= 1500 for v in basket.values()))

    def test_basket_empty_when_all_negative(self):
        signals = {"BTC-USD": {"price": 1, "vol": 0.02, "week": -0.1,
                               "month": -0.2, "score": -1.0}}
        self.assertEqual(build_basket(signals), {})

    def test_regime_scale_shrinks_in_storm(self):
        calm = {"A": {"vol": 0.015}, "B": {"vol": 0.018}}
        storm = {"A": {"vol": 0.06}, "B": {"vol": 0.07}}
        self.assertEqual(regime_scale(calm), 1.0)
        self.assertEqual(regime_scale(storm), 0.25)


if __name__ == "__main__":
    unittest.main()
