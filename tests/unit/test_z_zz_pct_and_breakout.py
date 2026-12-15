# -*- coding: utf-8 -*-
"""JS-20261217-01 两个口径bug（先红后绿）：
1) 股票GUI的涨跌%其实是"距MA5偏离"，应为真当日涨跌(需prev_close)
2) 遗漏分析：号码从未出现(avg=0)时突破分恒0，本该是最强预警
"""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.abspath(os.path.join(_HERE, "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)


class TestStockPct(unittest.TestCase):
    """问题1: 引擎要产出prev_close，才能算真当日涨跌。"""

    def test_engine_exposes_prev_close(self):
        import pandas as pd
        from domains.stock.engines.tech_engine import TechnicalEngine
        closes = [10 + i * 0.1 for i in range(60)]
        df = pd.DataFrame({
            "close": closes, "high": [c + 0.2 for c in closes],
            "low": [c - 0.2 for c in closes], "volume": [1000] * 60,
        })
        ind = TechnicalEngine().calculate(df)
        self.assertAlmostEqual(ind.get("prev_close"), closes[-2], places=4,
                               msg="引擎须产出昨收，GUI才能算真涨跌而非距MA5偏离")
        self.assertAlmostEqual(ind.get("latest_price"), closes[-1], places=4)


class TestBreakoutScore(unittest.TestCase):
    """问题2: 从未出现的号(avg=0)应拿到高突破分，不是0。"""

    def test_never_appeared_gets_high_breakout(self):
        from engines.miss_analyzer import MissAnalyzer
        # 0,1,2,3 前20期每隔1期出、后20期不出 -> 它们有avg、current大
        # 9 从未出现 -> avg=0、current=40，本该突破分最高
        history = []
        for i in range(40):
            nums = "00,01,02,03" if (i < 20 and i % 2 == 0) else "01,02,03,04"
            history.append({"nums": nums, "period": 1000 + i})
        history = list(reversed(history))  # analyze 要 index0=最新

        ma = MissAnalyzer("福彩3D")
        result = ma.analyze(history)
        never = result[9]["breakthrough_score"]
        appeared = result[0]["breakthrough_score"]
        self.assertGreater(never, 0,
                           "从未出现的号突破分不该是0——它才是最该预警的")
        self.assertGreater(never, appeared,
                           "从未出现的号突破分应高于有历史间隔的号")


if __name__ == "__main__":
    unittest.main()
