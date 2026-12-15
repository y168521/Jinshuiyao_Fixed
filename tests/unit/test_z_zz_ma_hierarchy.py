# -*- coding: utf-8 -*-
"""JS-20261216-03 MA层级错位：引擎产出嵌在 indicators["ma"]，消费方只读顶层。"""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.abspath(os.path.join(_HERE, "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from domains.stock.domain import get_ma, StockDomain  # noqa: E402


class TestMAHierarchy(unittest.TestCase):

    def test_read_nested_ma_from_engine(self):
        """引擎路径：MA嵌在 indicators['ma'] 里，必须能读到。"""
        ind = {"ma": {"ma5": 10.5, "ma20": 9.8, "ma60": 9.0}}
        self.assertEqual(get_ma(ind, "ma5"), 10.5)
        self.assertEqual(get_ma(ind, "ma20"), 9.8)

    def test_read_flat_ma_from_fallback(self):
        """降级路径：MA在顶层，也要能读到。"""
        ind = {"ma5": 11.0, "ma20": 10.0}
        self.assertEqual(get_ma(ind, "ma5"), 11.0)

    def test_generate_signals_with_engine_indicators(self):
        """引擎产出的指标喂给信号生成，应能产生多头排列信号。"""
        d = StockDomain()
        result = {
            "indicators": {
                "ma": {"ma5": 10.0, "ma20": 9.0},
                "latest_price": 11.0,
            },
            "trend": {},
        }
        signals = d._generate_signals(result)
        self.assertIn("多头排列", signals,
                      "引擎层级下应识别多头排列，原读顶层恒不生成")


if __name__ == "__main__":
    unittest.main()
