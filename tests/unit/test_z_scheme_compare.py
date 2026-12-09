# -*- coding: utf-8 -*-
"""方案对照（方案 B）回归：对照注不落库、不污染统计（JS-20261209-05）。"""
import unittest
from datetime import datetime, timedelta

from engines.prediction_service import (
    PredictionService, other_schemes, scheme_recent_stats,
)


class TestOtherSchemes(unittest.TestCase):
    def test_returns_the_other_two(self):
        for cur in PredictionService.SCHEMES:
            others = other_schemes(cur)
            self.assertEqual(len(others), 2)
            self.assertNotIn(cur, others)
            self.assertEqual(set(others) | {cur}, set(PredictionService.SCHEMES))

    def test_unknown_scheme_returns_all(self):
        self.assertEqual(len(other_schemes("不存在的方案")), 3)


class _FakeSvc(PredictionService):
    def __init__(self, responses):
        super().__init__()
        self.responses = responses
        self.calls = []

    def generate(self, lot, play_plan=None, scheme="默认方案", hot_window=None,
                 per_value=None, play_value=None, vote_value=None, preds_snapshot=None):
        self.calls.append((scheme, play_plan))
        r = self.responses.get(scheme)
        if isinstance(r, Exception):
            raise r
        return r


class TestGenerateComparison(unittest.TestCase):
    def test_returns_one_ticket_per_other_scheme(self):
        svc = _FakeSvc({
            "参考方案": {"success": True, "tickets": {"单注": ["01,02,03"]}},
            "智能融合": {"success": True, "tickets": {"单注": ["04,05,06"]}},
        })
        rows = svc.generate_comparison("双色球", "默认方案", per_value=2026150)
        self.assertEqual([r["scheme"] for r in rows], ["参考方案", "智能融合"])
        self.assertEqual(rows[0]["nums"], "01,02,03")
        # 对照只出 1 注单注，不能偷偷出一整套
        for _sch, plan in svc.calls:
            self.assertEqual(plan, [{"type": "单注", "count": 1, "cost": 2, "config": {}}])

    def test_failure_is_isolated(self):
        svc = _FakeSvc({
            "参考方案": RuntimeError("boom"),
            "智能融合": {"success": True, "all_nums": ["07,08,09"]},
        })
        rows = svc.generate_comparison("福彩3D", "默认方案")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["scheme"], "智能融合")
        self.assertEqual(rows[0]["nums"], "07,08,09")

    def test_unsuccessful_scheme_is_skipped(self):
        svc = _FakeSvc({
            "参考方案": {"success": False, "error": "已开奖"},
            "智能融合": {"success": True, "tickets": {"单注": ["01"]}},
        })
        rows = svc.generate_comparison("快乐8", "默认方案")
        self.assertEqual(len(rows), 1)


class TestSchemeRecentStats(unittest.TestCase):
    def _rec(self, sch, lot, period, win, day=None, tier=None):
        rec = {"scheme": sch, "lot": lot, "period": period,
               "reviewed": True, "prize_status": "win" if win else "lose",
               "draw_date": day or datetime.now().strftime("%Y-%m-%d")}
        if tier:
            rec["prize_tier"] = tier
        return rec

    def test_period_unit_not_ticket_unit(self):
        """同一期同一方案多注，只要一注中就算 1 个命中单位，不能被多买刷高。"""
        rows = [
            self._rec("默认方案", "福彩3D", 1, True),
            self._rec("默认方案", "福彩3D", 1, False),
            self._rec("默认方案", "福彩3D", 1, False),
            self._rec("默认方案", "福彩3D", 2, False),
            self._rec("参考方案", "福彩3D", 1, False),
        ]
        st = scheme_recent_stats(rows, days=30)
        self.assertEqual(st["默认方案"]["units"], 2)
        self.assertEqual(st["默认方案"]["wins"], 1)
        self.assertAlmostEqual(st["默认方案"]["rate"], 0.5)
        self.assertEqual(st["参考方案"]["units"], 1)
        self.assertEqual(st["智能融合"]["units"], 0)

    def test_high_tier_is_tracked_separately(self):
        """命中率会被 5 元小奖撑高，必须同时给出高档奖率。"""
        rows = [
            self._rec("默认方案", "双色球", 1, True, tier="六等奖"),
            self._rec("默认方案", "双色球", 2, True, tier="一等奖"),
        ]
        st = scheme_recent_stats(rows, days=30)
        self.assertEqual(st["默认方案"]["wins"], 2)
        self.assertEqual(st["默认方案"]["high"], 1)
        self.assertAlmostEqual(st["默认方案"]["high_rate"], 0.5)

    def test_unreviewed_and_old_are_ignored(self):
        old = (datetime.now() - timedelta(days=90)).strftime("%Y-%m-%d")
        rows = [
            {"scheme": "默认方案", "lot": "福彩3D", "period": 1,
             "reviewed": False, "prize_status": "win"},
            self._rec("默认方案", "福彩3D", 2, True, day=old),
            self._rec("参考方案", "福彩3D", 3, True),
        ]
        st = scheme_recent_stats(rows, days=30)
        self.assertEqual(st["默认方案"]["units"], 0)
        self.assertEqual(st["参考方案"]["units"], 1)


if __name__ == "__main__":
    unittest.main()
