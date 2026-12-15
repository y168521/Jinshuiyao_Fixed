# -*- coding: utf-8 -*-
"""JS-20261215-13 实时版的显示/有效性判定（纯函数，不碰Tk）。

原来这个测试实例化 StockAnalysisWindow，而 test_stock_gui.py 全局 mock
了 tkinter——测试间状态串了，合跑出 "main thread is not in main loop"。
显示逻辑本就不该和 Tk 绑定，抽成纯函数后单独测。
"""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.abspath(os.path.join(_HERE, "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from domains.stock.engines.tech_engine import (  # noqa: E402
    format_zone_label, should_apply_snapshot,
)


class TestLiveDisplay(unittest.TestCase):

    ZONES = [{"low": 10.0, "high": 10.5, "volume_share": 0.4},
             {"low": 9.5, "high": 10.0, "volume_share": 0.25}]

    def test_format_realtime(self):
        text = format_zone_label(self.ZONES, "实时")
        self.assertTrue(text.startswith("实时·"))
        self.assertIn("10.00~10.50(40%)", text)

    def test_format_offline(self):
        self.assertTrue(format_zone_label(self.ZONES, "离线").startswith("离线·"))

    def test_format_empty(self):
        self.assertEqual(format_zone_label([], "实时"), "--")

    def test_stale_snapshot_discarded(self):
        """用户已切换标的时，过期快照不得应用。"""
        self.assertFalse(should_apply_snapshot("sh000000", "sh000001"))
        self.assertTrue(should_apply_snapshot("sh000001", "sh000001"))
        self.assertFalse(should_apply_snapshot("sh000001", None))


if __name__ == "__main__":
    unittest.main()
