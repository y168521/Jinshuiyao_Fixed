# -*- coding: utf-8 -*-
"""JS-20261212-01 界面"数据新鲜度"文案须按彩种开奖日程判断（先红后绿）。

真实现象：12-12 周六早上，界面显示"2天前·建议抓取"吓到用户；但大乐透
周一三六开奖、上次12-09、今晚20:25才开下一期——中间两天本来就不开奖，
数据是新的。根因：gui 层自己写死"2天就标红"，没用项目已有的
suggest_fresh_threshold()（按开奖间隔算的尺子）。

修法：把文案判断抽成纯函数 freshness_text(lot, minutes)，阈值走
suggest_fresh_threshold(lot)，超过用彩种自己的阈值才算陈旧。
"""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.abspath(os.path.join(_HERE, "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from models.lottery_data import freshness_text, suggest_fresh_threshold  # noqa: E402


class TestFreshnessText(unittest.TestCase):

    def test_dlt_two_days_is_normal_not_stale(self):
        """大乐透隔2天(周六早上看周三数据)是正常，不能标'建议抓取'。"""
        # 大乐透 draw_days=[0,2,5] 最大间隔3天 → 阈值3*1440+720=5040
        txt, level = freshness_text("大乐透", 2 * 1440)
        self.assertNotIn("建议抓取", txt)
        self.assertEqual(level, "normal")

    def test_dlt_beyond_threshold_is_stale(self):
        """大乐透超过自己的阈值(>5040分钟=3.5天)才算陈旧。"""
        txt, level = freshness_text("大乐透", 5100)
        self.assertIn("建议抓取", txt)
        self.assertEqual(level, "stale")

    def test_daily_lot_two_days_is_stale(self):
        """每日开奖的彩种(福彩3D)隔2天就是真陈旧，照旧标红。"""
        txt, level = freshness_text("福彩3D", 2 * 1440)
        self.assertIn("建议抓取", txt)
        self.assertEqual(level, "stale")

    def test_fresh_is_just_updated(self):
        """很新就标刚刚更新。"""
        txt, level = freshness_text("大乐透", 30)
        self.assertIn("刚刚更新", txt)
        self.assertEqual(level, "fresh")

    def test_threshold_uses_draw_schedule(self):
        """尺子确实按开奖日程：大乐透(3天间隔)阈值 > 每日彩种(1天间隔)。"""
        self.assertGreater(suggest_fresh_threshold("大乐透"),
                           suggest_fresh_threshold("福彩3D"))


if __name__ == "__main__":
    unittest.main()
