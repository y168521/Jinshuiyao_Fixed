# -*- coding: utf-8 -*-
"""JS-20261207-11 大脑日报"自动加注"标签须过显著性闸门（先红后绿）。

问题：日报原逻辑 ratio>=1.4 就标"良好/自动加注"，30 期小样本的正常
波动（实测排列三直选 0.53 vs 期望 0.30）就能触发，属"把噪声当规律"。
本项目整天讲的正是这把尺子——它必须插回自己的日报里。

修复：用单样本 t 检验（样本均值 vs 理论期望）+ 多重比较校正。
样本不足或统计不显著 → 只标"样本不足·仅供参考"/"波动范围·仅供参考"，
绝不写"良好/自动加注"误导。

只判标签文字，不改选号、不动钱、不改阈值真源。
"""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.abspath(os.path.join(_HERE, "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from engines import brain_daily


class TestDailyVerdictSignificance(unittest.TestCase):

    def test_small_sample_high_ratio_not_good(self):
        """小样本(30期)即便 ratio 很高也不能标良好/自动加注。"""
        # 排列三直选真实案例：n=30, avg=0.53, exp=0.30 -> ratio=1.77
        st = {"n": 30, "avg": 0.53, "exp": 0.30, "ratio": 0.53 / 0.30}
        eff, verdict = brain_daily.verdict_for_play(st, "直选", num_tests=20)
        self.assertNotIn("良好", eff)
        self.assertNotIn("加注", verdict)
        self.assertIn("仅供参考", verdict)

    def test_very_small_sample_explicit_insufficient(self):
        """样本远不足(5期)必须明确标'样本不足'。"""
        st = {"n": 5, "avg": 2.0, "exp": 0.30, "ratio": 2.0 / 0.30}
        eff, verdict = brain_daily.verdict_for_play(st, "单注", num_tests=20)
        self.assertIn("样本不足", verdict)

    def test_large_real_effect_can_be_good(self):
        """大样本 + 真实显著效应应允许标良好（闸门不能一律打死）。"""
        # 构造 260 期、均值明显高于期望、个体方差可控的样本
        vals = [1.0] * 130 + [0.9] * 130  # avg≈0.95
        st = {"n": len(vals), "avg": sum(vals) / len(vals), "exp": 0.30,
              "ratio": (sum(vals) / len(vals)) / 0.30, "_values": vals}
        eff, verdict = brain_daily.verdict_for_play(st, "测试玩法", num_tests=1)
        self.assertIn("良好", eff)
        self.assertIn("加注", verdict)

    def test_bad_play_flagged_for_review(self):
        """ratio 明显偏低的玩法必须点名提示，但不得宣称"已停用"（生成侧不删玩法）。"""
        st = {"n": 30, "avg": 0.2, "exp": 0.9, "ratio": 0.2 / 0.9,
              "_values": [0] * 24 + [1] * 6}
        eff, verdict = brain_daily.verdict_for_play(st, "单注", num_tests=20)
        self.assertIn("人工复核", verdict)
        self.assertNotIn("停用", verdict)

    def test_no_ratio_still_data_insufficient(self):
        """无期望值(None)仍保持'数据不足'，不新增崩溃。"""
        st = {"n": 30, "avg": 0.5, "exp": None, "ratio": None}
        eff, verdict = brain_daily.verdict_for_play(st, "胆拖", num_tests=20)
        self.assertEqual(verdict, "数据不足")


if __name__ == "__main__":
    unittest.main()
