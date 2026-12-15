# -*- coding: utf-8 -*-
"""JS-20261216-01 基金最大回撤：解包错位 + 符号反转（先红后绿）。

根因链（实测）：
- _calc_max_drawdown_detail 返回 (max_dd, ratio, peak_idx, trough_idx, recovery_idx)
- _calc_max_drawdown 用 `_, max_dd, _, _, period` 解包 → 真回撤被丢，取到 ratio
  （被 peak_idx 稀释的小数），period 取到 recovery（常为 None）
- 真实净值 100→120→86（回撤28.33%）：calculate_risk 报 9.44%、calculate_drawdown 报 28.33%，
  同一指标两个口径差三倍
- 且 max_dd 是正数(28.33)，下游两处评分函数却按负数设计：
  evaluate 的 100+max_dd*3.33 恒 clamp 到100；composite 的 max_dd>=-15 恒真 → 风险分恒满分
"""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.abspath(os.path.join(_HERE, "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from domains.fund.analyzer import FundAnalyzer  # noqa: E402

# 净值: 涨到120后跌到86 = 回撤 28.33%，且峰值在第3个索引
NAVS = [100, 105, 110, 120, 115, 108, 100, 92, 86, 90, 95, 100]


class TestFundDrawdown(unittest.TestCase):

    def setUp(self):
        self.a = FundAnalyzer()

    def test_calc_max_drawdown_returns_true_value(self):
        """_calc_max_drawdown 必须返回真回撤0.2833，而不是被稀释的ratio。"""
        max_dd, period = self.a._calc_max_drawdown(NAVS)
        self.assertAlmostEqual(max_dd, 0.2833, places=3,
                               msg="解包错位会取到ratio(0.09)而非真回撤(0.28)")
        self.assertIsNotNone(period, "期数不应为None")

    def test_risk_and_drawdown_agree(self):
        """风险模块与回撤模块的'最大回撤'必须一致（同一口径）。"""
        risk_dd = self.a.calculate_risk(NAVS).get("最大回撤")
        draw_dd = self.a.calculate_drawdown(NAVS).get("最大回撤")
        self.assertIsNotNone(risk_dd)
        self.assertEqual(risk_dd, draw_dd,
                         "同一指标两口径必须一致，错位时会是9.44 vs 28.33")

    def test_risk_score_not_always_full(self):
        """大回撤28%的风险分不该恒为满分100（符号反转会恒满）。"""
        analysis = {"risk": {"最大回撤": 28.33, "波动率(年化)": 15.0}}
        result = self.a.composite_score(analysis)
        risk_score = result.get("风险得分", 100)
        self.assertLess(risk_score, 100,
                        "28%回撤的风险分不该是满分——正数按负数判断会恒满")


if __name__ == "__main__":
    unittest.main()
