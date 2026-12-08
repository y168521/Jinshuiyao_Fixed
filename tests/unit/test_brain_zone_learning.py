# -*- coding: utf-8 -*-
"""智能大脑「只学主区」回归（JS-20261208-11）。

事故：自动复盘（定时任务 / 桌面复盘）把整期开奖号 parse_reds 后喂给大脑，
蓝球/后区/特别号和主区共用数字范围，于是小号被当成"主区命中"。
实测 brain_state：双色球 1~16 命中比 1.592、17~33 只有 0.921，偏差被顶到
1.15 上限，再乘到热号权重上直接影响出号。

这里把口径钉死：学习只吃主区；副区混进来必须被截断。
"""
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from engines.smart_brain import (                      # noqa: E402
    SmartBrain, main_zone_digits, _main_zone_list, _split_zone_digits,
)


class TestMainZoneDigits(unittest.TestCase):
    def test_ssq_drops_blue_ball(self):
        self.assertEqual(main_zone_digits("双色球", "01,02,03,04,05,06+07"),
                         [1, 2, 3, 4, 5, 6])

    def test_dlt_drops_back_zone(self):
        self.assertEqual(main_zone_digits("大乐透", "01,02,03,04,05+06,07"),
                         [1, 2, 3, 4, 5])

    def test_qxc_drops_back_zone(self):
        # 七星彩主区 6 位，后区 1 位
        self.assertEqual(main_zone_digits("七星彩", "3,6,5,7,1,4+3"),
                         [3, 6, 5, 7, 1, 4])

    def test_daily_lots_keep_all_digits(self):
        self.assertEqual(main_zone_digits("福彩3D", "02,05,08"), [2, 5, 8])

    def test_same_as_split_zone(self):
        """两条实现不许漂移：分区彩种必须是同一份口径。"""
        for lot, raw in (("双色球", "02,06,07,11,19,20+26"),
                         ("大乐透", "03,09,12,20,22+02,07"),
                         ("七乐彩", "02,06,07,11,19,20,26+16")):
            self.assertEqual(main_zone_digits(lot, raw), _split_zone_digits(raw, lot))


class TestMainZoneListTruncation(unittest.TestCase):
    def test_truncates_extra_zone(self):
        self.assertEqual(_main_zone_list("双色球", [1, 2, 3, 4, 5, 6, 7]), [1, 2, 3, 4, 5, 6])
        self.assertEqual(_main_zone_list("大乐透", [1, 2, 3, 4, 5, 6, 7]), [1, 2, 3, 4, 5])

    def test_keeps_non_zone_lots(self):
        self.assertEqual(_main_zone_list("七星彩", [3, 6, 5, 7, 1, 4]), [3, 6, 5, 7, 1, 4])

    def test_none_safe(self):
        self.assertEqual(_main_zone_list("双色球", None), [])


class TestLearnOnlyMainZone(unittest.TestCase):
    """端到端：蓝球命中不得把红球号码的偏差抬高。"""

    def setUp(self):
        self.td = tempfile.mkdtemp()
        self.brain = SmartBrain(data_dir=self.td)

    def tearDown(self):
        shutil.rmtree(self.td, ignore_errors=True)

    def _bias(self, lot, digit):
        return float(self.brain.state["digit_bias"][lot][str(digit)])

    def test_blue_ball_hit_does_not_boost_red_ball(self):
        preds = [{"lot": "双色球", "nums": "01,02,03,04,05,06+01", "hits": 0}]
        # 主区全不中；蓝球 01 中
        self.brain.learn_from_review("双色球", preds, [11, 12, 13, 14, 15, 16, 1])
        self.assertLess(self._bias("双色球", 1), 1.0,
                        "蓝球 01 命中不得把红球 01 的偏差抬到 >1")

    def test_red_ball_hit_still_boosts(self):
        preds = [{"lot": "双色球", "nums": "01,02,03,04,05,06+09", "hits": 1}]
        self.brain.learn_from_review("双色球", preds, [1, 12, 13, 14, 15, 16, 9])
        self.assertGreater(self._bias("双色球", 1), 1.0,
                           "主区真命中必须仍然涨偏差（别把修复做成一刀切）")


if __name__ == "__main__":
    unittest.main()
