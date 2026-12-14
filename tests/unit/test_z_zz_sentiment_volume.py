# -*- coding: utf-8 -*-
"""JS-20261215-03 情绪因子要真读到量比，不能被字段名错位变成常数50（先红后绿）。

真实现象：tech_engine._calc_volume() 产出 ratio_5 / ratio_20 / signal，
但 stock_screener._score_sentiment() 读的是 vol.get("volume_ratio", 1.0)——
字段名不一致 → 永远取默认1.0 → 情绪因子恒为50分，成交量没参与筛选。
视频强调"量价结合"，而项目里这环节是哑的。

修复：读真实字段 ratio_5（回退 ratio_20），放量/缩量给出不同分数。
"""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.abspath(os.path.join(_HERE, "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from domains.stock.stock_screener import StockScreener  # noqa: E402


class TestSentimentUsesRealVolume(unittest.TestCase):

    def setUp(self):
        self.s = StockScreener()

    def _score(self, ratio5, ratio20=None):
        ind = {"volume": {"ratio_5": ratio5,
                          "ratio_20": ratio20 if ratio20 is not None else ratio5}}
        return self.s._score_sentiment("sh600000", None, ind)

    def test_volume_spike_gets_high_score(self):
        """放量(ratio_5=2.5)必须拿到高分，不能恒为50。"""
        score = self._score(2.5)
        self.assertGreater(score, 50, "放量应该加分，恒50说明字段没读到")

    def test_volume_shrink_gets_low_score(self):
        """缩量(ratio_5=0.3)必须拿到低分。"""
        score = self._score(0.3)
        self.assertLess(score, 50, "缩量应该减分，恒50说明字段没读到")

    def test_normal_volume_is_neutral(self):
        """常量附近(ratio_5=1.0)保持中性50。"""
        self.assertEqual(self._score(1.0), 50)

    def test_missing_volume_falls_back_safely(self):
        """无成交量数据时安全回退，不崩、不伪造。"""
        score = self.s._score_sentiment("sh600000", None, {})
        self.assertEqual(score, 50)

    def test_ratio5_preferred_over_ratio20(self):
        """优先用 ratio_5（近5日），而不是 ratio_20。"""
        ind = {"volume": {"ratio_5": 2.5, "ratio_20": 0.3}}
        self.assertGreater(self.s._score_sentiment("sh600000", None, ind), 50)


if __name__ == "__main__":
    unittest.main()


class TestVolumeChainE2E(unittest.TestCase):
    """端到端：技术引擎算出量比 → 筛选器读到它（防字段名再次错位）。"""

    def test_engine_output_feeds_sentiment(self):
        from domains.stock.engines.tech_engine import TechnicalEngine

        eng = TechnicalEngine()
        screener = StockScreener()
        normal = [1000] * 20

        spike = eng._calc_volume(normal[:-1] + [3000])   # 末日放量3倍
        shrink = eng._calc_volume(normal[:-1] + [300])   # 末日缩量

        s_spike = screener._score_sentiment("sh600000", None, {"volume": spike})
        s_shrink = screener._score_sentiment("sh600000", None, {"volume": shrink})

        self.assertGreater(s_spike, s_shrink,
                           "放量情绪分必须高于缩量——字段名错位时会相等(恒50)")
        print(f"  放量 ratio_5={spike.get('ratio_5')} → 情绪分 {s_spike}")
        print(f"  缩量 ratio_5={shrink.get('ratio_5')} → 情绪分 {s_shrink}")
