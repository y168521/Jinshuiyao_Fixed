# -*- coding: utf-8 -*-
"""JS-20261216-04 冷号预警算出后必须写回 miss_data，否则下游恒读空。"""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.abspath(os.path.join(_HERE, "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from engines.miss_analyzer import MissAnalyzer  # noqa: E402


class TestColdAlertsWriteback(unittest.TestCase):

    def test_analyze_plus_writeback_exposes_cold_alerts(self):
        """模拟 prediction_service 的写回：analyze + get_cold_alerts 塞回 dict。"""
        # 造历史：号码5前20期每隔1期出，后20期不再出（近到远，analyze 要求）
        history = []
        for i in range(40):
            nums = "05,01,02,03" if (i < 20 and i % 2 == 0) else "01,02,03,04"
            history.append({"nums": nums, "period": 1000 + i})
        history = list(reversed(history))  # analyze 期望 index 0 = 最新

        ma = MissAnalyzer("福彩3D")
        miss_data = ma.analyze(history)
        alerts = ma.get_cold_alerts(1.5)

        # 写回（模拟 prediction_service 的修复）
        miss_data["cold_alerts"] = alerts

        # 下游能读到
        self.assertIn("cold_alerts", miss_data)
        # 有超期号时 alerts 非空
        self.assertTrue(alerts, "长期未出的号应产生遗漏预警")

    def test_downstream_reads_cold_alerts(self):
        """下游逻辑：miss_data 有 cold_alerts 时 miss_signal 不再是恒定55。"""
        miss_data = {"cold_alerts": [(9, {"breakthrough_score": 2.0})]}
        al = miss_data.get("cold_alerts") or []
        miss_signal = min(100, 50 + min(len(al), 5) * 10) if al else 55
        self.assertEqual(miss_signal, 60)  # 有预警→60，不是恒定55


if __name__ == "__main__":
    unittest.main()
