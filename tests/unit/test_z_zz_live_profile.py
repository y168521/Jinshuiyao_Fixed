# -*- coding: utf-8 -*-
"""JS-20261215-13 密集区实时版：把当日快照并入历史K线再算（先红后绿）。

诚实边界：
- quote=None（源失败）→ 保持原密集区，不伪造、不更新时间戳；
- 快照只是当日近似，不是逐笔筹码分布；
- 同价不误标"实时"。
"""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.abspath(os.path.join(_HERE, "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from domains.stock.engines.tech_engine import (  # noqa: E402
    calc_volume_profile, profile_with_snapshot,
)


class TestLiveProfile(unittest.TestCase):

    def test_snapshot_changes_profile(self):
        """注入一个大成交量的当日快照，密集区应向快照价偏移。"""
        closes = [10.0] * 30 + [12.0] * 30
        volumes = [1000] * 60
        base = calc_volume_profile(closes, volumes, top_n=3)
        quote = {"price": 15.0, "volume": 50000, "is_realtime": True}
        live = profile_with_snapshot(closes, volumes, quote, top_n=3)
        # 快照价15应成为最密区
        top = live[0]
        self.assertTrue(top["low"] <= 15.0 <= top["high"],
                        "大成交量快照价应进入最密区")
        self.assertNotEqual(base[0]["low"], top["low"], "合并后应与原密集区不同")

    def test_none_quote_keeps_original(self):
        """源失败(None)时保持原密集区——不伪造、不冒充实时。"""
        closes = [10.0] * 30 + [12.0] * 30
        volumes = [1000] * 60
        base = calc_volume_profile(closes, volumes, top_n=3)
        live = profile_with_snapshot(closes, volumes, None, top_n=3)
        self.assertEqual(base, live)

    def test_does_not_mutate_inputs(self):
        """不能改动原始K线数组（深拷贝合并）。"""
        closes = [10.0] * 60
        volumes = [1000] * 60
        closes_before, vols_before = list(closes), list(volumes)
        profile_with_snapshot(closes, volumes,
                              {"price": 11.0, "volume": 5000}, top_n=3)
        self.assertEqual(closes, closes_before)
        self.assertEqual(volumes, vols_before)

    def test_result_carries_is_realtime_flag(self):
        """结果要带 is_realtime 标记，供界面如实显示来源。"""
        closes, volumes = [10.0] * 60, [1000] * 60
        live = profile_with_snapshot(closes, volumes,
                                     {"price": 10.0, "volume": 1000,
                                      "is_realtime": True}, top_n=3)
        self.assertTrue(hasattr(live, "__len__"))
        # 标记在返回元组的第二项
        zones, is_rt = profile_with_snapshot(
            closes, volumes, {"price": 10.0, "volume": 1000,
                              "is_realtime": True},
            top_n=3, with_flag=True)
        self.assertTrue(is_rt)


if __name__ == "__main__":
    unittest.main()
