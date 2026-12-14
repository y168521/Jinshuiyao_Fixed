# -*- coding: utf-8 -*-
"""JS-20261215-06 技术因子字段对齐引擎真实产出（先红后绿）。

tech_engine 产出:
  rsi → {"rsi": 数值, "signal": overbought/oversold/neutral}
  macd → {"signal": buy/sell/hold, "trend": bull/bear}
  kdj → {"golden_cross": bool, "signal": overbought/oversold/neutral}
  bollinger → {"position": 0~1浮点, "signal": lower_touch/upper_touch/mid}

但 stock_screener 原来读 rsi_list / cross / position=="lower" 等不存在的字段，
导致 RSI/MACD金叉/KDJ/布林 四处加分恒不触发。逐处对齐并端到端验证。
"""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.abspath(os.path.join(_HERE, "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from domains.stock.stock_screener import StockScreener  # noqa: E402


class TestTechFieldAlignment(unittest.TestCase):

    def setUp(self):
        self.s = StockScreener()

    def test_rsi_extreme_reads_real_value(self):
        """RSI=15(超卖)应触发加分，原来读 rsi_list 恒失效。"""
        base = self.s._score_momentum({}, {"rsi": {"rsi": 50, "signal": "neutral"}})
        oversold = self.s._score_momentum({}, {"rsi": {"rsi": 15, "signal": "oversold"}})
        self.assertGreater(oversold, base, "RSI超卖应加分——读rsi_list时恒相等")

    def test_macd_buy_signal_adds_score(self):
        """MACD signal=buy(金叉)应加分，原来读 cross 恒失效。"""
        hold = {"macd": {"trend": "bull", "signal": "hold"}}
        buy = {"macd": {"trend": "bull", "signal": "buy"}}
        self.assertGreater(self.s._score_technical(buy, []),
                           self.s._score_technical(hold, []))

    def test_kdj_golden_cross_adds_score(self):
        """KDJ golden_cross=True 应加分，原来读 cross 恒失效。"""
        no = {"kdj": {"golden_cross": False, "signal": "neutral"}}
        yes = {"kdj": {"golden_cross": True, "signal": "neutral"}}
        self.assertGreater(self.s._score_technical(yes, []),
                           self.s._score_technical(no, []))

    def test_bollinger_lower_touch_adds_score(self):
        """布林 signal=lower_touch 应加分，原来读 position=='lower' 恒失效。"""
        mid = {"bollinger": {"position": 0.5, "signal": "mid"}}
        low = {"bollinger": {"position": 0.05, "signal": "lower_touch"}}
        self.assertGreater(self.s._score_technical(low, []),
                           self.s._score_technical(mid, []))

    def test_end_to_end_engine_output_feeds_scores(self):
        """端到端：引擎真实产出直接喂两个评分函数，不崩且分数合理。"""
        from domains.stock.engines.tech_engine import TechnicalEngine
        import pandas as pd
        eng = TechnicalEngine()
        closes = [10 + i * 0.1 for i in range(60)]
        df = pd.DataFrame({
            "close": closes,
            "high": [c + 0.2 for c in closes],
            "low": [c - 0.2 for c in closes],
            "volume": [1000] * 60,
        })
        ind = eng.calculate(df)
        # 引擎真实产出直接喂两个评分函数，不应抛异常
        m = self.s._score_momentum({}, ind)
        t = self.s._score_technical(ind, [])
        self.assertTrue(0 <= m <= 100 and 0 <= t <= 100)


if __name__ == "__main__":
    unittest.main()
