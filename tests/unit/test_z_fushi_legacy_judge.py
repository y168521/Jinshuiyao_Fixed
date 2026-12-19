# -*- coding: utf-8 -*-
"""老「复式」票的奖级判定回归（JS-20261209-01）。

背景（实测）：
- 3D/排列三 在 2026-11 之前生成的复式票，`type` 只写「复式」，没写「组六复式(5码)」。
- `judge_prize` 当时只认带「组六复式」字样的，于是 **119 条本来可判的票**
  （排列三 59 + 福彩3D 60）被标成 `not_applicable`，长期不参与奖级复盘。
- 产品自己在 `gui/ticket_utils.detect_3d_type()` 里就把「复式 + ≥4 个互异数字」
  解释成「组六复式(N码)」，判定沿用同一口径，不是重新猜玩法。

同时收敛一个零填充坑：号码串 `01,02,03` 与 `1,2,3` 原本按字符串比较会判不中，
统一按整数比较后两种写法等价（生产数据是补零的，这里只是防口径漂移）。
"""
import unittest

from utils.lottery_prize import (
    judge_prize, STATUS_WIN, STATUS_LOSE, STATUS_NOT_APPLICABLE,
)


class TestLegacyFushi(unittest.TestCase):
    """无玩法后缀的老「复式」记录必须能判，且判得对。"""

    def test_3d_legacy_fushi_win(self):
        r = judge_prize("福彩3D", "01,02,03,04", "01,02,03", pred_type="复式")
        self.assertEqual(r["status"], STATUS_WIN)
        self.assertEqual(r["tier"], "组六")
        self.assertEqual(r["prize"], 173)

    def test_pl3_legacy_fushi_win(self):
        r = judge_prize("排列三", "00,01,04,08,09", "00,01,09", pred_type="复式")
        self.assertEqual(r["status"], STATUS_WIN)
        self.assertEqual(r["tier"], "组六")

    def test_legacy_fushi_miss(self):
        # 开奖 3 位互异，但有一位数不在码池里 → 确实没中
        r = judge_prize("福彩3D", "01,02,03,04", "01,02,09", pred_type="复式")
        self.assertEqual(r["status"], STATUS_LOSE)

    def test_legacy_fushi_group3_draw_loses(self):
        # 组六复式只覆盖「三位互异」的开奖；组三开奖（有对子）不算中
        r = judge_prize("福彩3D", "01,02,03,04", "01,01,02", pred_type="复式")
        self.assertEqual(r["status"], STATUS_LOSE)

    def test_legacy_fushi_three_codes_not_judged(self):
        # 只给 3 个号，无法区分组六复式与单注写法 → 保持判不了，不猜
        r = judge_prize("福彩3D", "01,02,03", "01,02,03", pred_type="复式")
        self.assertEqual(r["status"], STATUS_NOT_APPLICABLE)

    def test_direct_fushi_with_slash_not_judged(self):
        # 直选复式是分位写法（1/2/3），不是码池 → 判不了，绝不硬套组六
        r = judge_prize("福彩3D", "1/2/3", "01,02,03", pred_type="复式")
        self.assertEqual(r["status"], STATUS_NOT_APPLICABLE)

    def test_unknown_type_not_judged(self):
        # 类型不是复式/组六复式时仍不许猜
        r = judge_prize("福彩3D", "01,02,03,04", "01,02,03", pred_type="单注")
        self.assertEqual(r["status"], STATUS_NOT_APPLICABLE)


class TestPaddedEquivalence(unittest.TestCase):
    """补零/不补零两种写法必须等价（零填充坑）。"""

    def test_group6_fushi_unpadded_actual(self):
        r = judge_prize("福彩3D", "01,02,03,04,05", "1,2,3", pred_type="组六复式(5码)")
        self.assertEqual(r["status"], STATUS_WIN)
        self.assertEqual(r["tier"], "组六")

    def test_single_bet_padding_equivalence(self):
        r = judge_prize("福彩3D", "09,02,05", "5,2,9", pred_type="单注")
        self.assertEqual(r["status"], STATUS_WIN)
        self.assertEqual(r["tier"], "组六")

    def test_direct_hit_padding_equivalence(self):
        r = judge_prize("福彩3D", "01,02,03", "1,2,3", pred_type="直选")
        self.assertEqual(r["status"], STATUS_WIN)
        self.assertEqual(r["tier"], "直选")
        self.assertEqual(r["prize"], 1040)


class Test3DByBetType(unittest.TestCase):
    """JS-20261219-01：3D/排列三必须按投注方式判奖（坏样本回归）。"""

    def test_pl3_direct_reordered_is_lose_not_group6(self):
        """现场坏样本：排列三直选 841 对开奖 01,04,08 误判组六 ¥173。"""
        r = judge_prize("排列三", "841", "01,04,08", pred_type="直选")
        self.assertEqual(r["status"], STATUS_LOSE)
        self.assertIsNone(r["tier"])
        self.assertIsNone(r["prize"])

    def test_3d_direct_recommend_reordered_is_lose(self):
        r = judge_prize("福彩3D", "611", "01,06,06", pred_type="直选推荐")
        self.assertEqual(r["status"], STATUS_LOSE)

    def test_direct_exact_position_wins_1040(self):
        r = judge_prize("排列三", "1,4,8", "01,04,08", pred_type="直选")
        self.assertEqual(r["status"], STATUS_WIN)
        self.assertEqual(r["tier"], "直选")
        self.assertEqual(r["prize"], 1040)

    def test_group6_same_order_still_only_group6(self):
        """组选票就算顺序与开奖完全一致，也只中组六 173，不能判直选 1040。"""
        r = judge_prize("福彩3D", "01,05,08", "01,05,08", pred_type="组六")
        self.assertEqual(r["status"], STATUS_WIN)
        self.assertEqual(r["tier"], "组六")
        self.assertEqual(r["prize"], 173)

    def test_group3_reversed_wins_346(self):
        r = judge_prize("福彩3D", "01,08,08", "08,01,08", pred_type="组三")
        self.assertEqual(r["status"], STATUS_WIN)
        self.assertEqual(r["tier"], "组三")
        self.assertEqual(r["prize"], 346)

    def test_group3_ticket_vs_group6_draw_is_lose(self):
        r = judge_prize("福彩3D", "01,02,03", "01,02,03", pred_type="组三")
        self.assertEqual(r["status"], STATUS_LOSE)

    def test_legacy_single_bet_pair_same_order_is_group3_not_direct(self):
        """老「单注」是组选防守票：06,06,02 对 06,06,02 应中组三 346 而非直选 1040。"""
        r = judge_prize("福彩3D", "06,06,02", "06,06,02", pred_type="单注")
        self.assertEqual(r["tier"], "组三")
        self.assertEqual(r["prize"], 346)
        r2 = judge_prize("福彩3D", "06,02,06", "06,06,02", pred_type="单注")
        self.assertEqual(r2["tier"], "组三")

    def test_missing_or_unknown_type_is_strict_direct(self):
        """缺失/未知投注类型：顺序不同绝不送组选奖。"""
        for typ in (None, "", "未知玩法"):
            r = judge_prize("排列三", "841", "01,04,08", pred_type=typ)
            self.assertEqual(r["status"], STATUS_LOSE)
            r2 = judge_prize("排列三", "841", "08,04,01", pred_type=typ)
            self.assertEqual(r2["tier"], "直选")
            r3 = judge_prize("排列三", "148", "01,04,08", pred_type=typ)
            self.assertEqual(r3["tier"], "直选")


class TestStillNotGuessing(unittest.TestCase):
    """不能因为这次放开了「复式」，就把真正判不了的也顺手放宽。"""

    def test_keno_dantuo_still_not_applicable(self):
        r = judge_prize("快乐8", "[胆 08,33,53]拖 03,07,11,18,24,36,38,39,45",
                        "03,07,11,18,24,33,36,38,39,45,53,58,60,63,66,70,71,74,77,80")
        self.assertEqual(r["status"], STATUS_NOT_APPLICABLE)

    def test_qxc_dantuo_still_not_applicable(self):
        r = judge_prize("七星彩", "[胆 09,04,05,09]拖 04/09,07/08+11",
                        "0,6,1,9,2,5+3")
        self.assertEqual(r["status"], STATUS_NOT_APPLICABLE)


if __name__ == "__main__":
    unittest.main()
