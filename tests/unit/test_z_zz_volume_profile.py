# -*- coding: utf-8 -*-
"""JS-20261215-11 成交密集区（描述层，先红后绿）。

用现有 OHLCV 把收盘价分桶、累计成交量，标出成交最密的价位区间。
纯描述、输入固定结果固定、可独立复核——绝不宣称"筹码分布/防守必反弹"。
"""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.abspath(os.path.join(_HERE, "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from domains.stock.engines.tech_engine import calc_volume_profile  # noqa: E402


class TestVolumeProfile(unittest.TestCase):

    def test_finds_densest_price_zone(self):
        """多数成交量集中在10元附近，应识别出来。"""
        closes = [10.0] * 40 + [20.0] * 10   # 40天在10元、10天在20元
        volumes = [1000] * 40 + [100] * 10
        zones = calc_volume_profile(closes, volumes, top_n=3)
        self.assertTrue(zones, "应返回密集区")
        # 最密集区应覆盖10元
        top = zones[0]
        self.assertTrue(top["low"] <= 10.0 <= top["high"],
                        "最密集区应覆盖10元价位")
        self.assertGreater(top["volume_share"], 0.5, "10元区应占大部分成交量")

    def test_share_sums_reasonable(self):
        """各区成交量占比应在0~1之间。"""
        closes = [10 + i * 0.1 for i in range(60)]
        volumes = [1000 + i for i in range(60)]
        zones = calc_volume_profile(closes, volumes, top_n=3)
        for z in zones:
            self.assertGreaterEqual(z["volume_share"], 0)
            self.assertLessEqual(z["volume_share"], 1)

    def test_empty_input_safe(self):
        """空数据不崩，返回空列表。"""
        self.assertEqual(calc_volume_profile([], []), [])
        self.assertEqual(calc_volume_profile([1] * 60, []), [])

    def test_deterministic(self):
        """同样输入结果完全一致——可独立复核的关键。"""
        closes = [10 + (i % 5) * 0.2 for i in range(60)]
        volumes = [1000 + (i % 7) * 100 for i in range(60)]
        a = calc_volume_profile(closes, volumes, top_n=3)
        b = calc_volume_profile(closes, volumes, top_n=3)
        self.assertEqual(a, b)


if __name__ == "__main__":
    unittest.main()
