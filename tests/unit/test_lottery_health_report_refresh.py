# -*- coding: utf-8 -*-
"""彩票健康报告「日期新、内容旧」回归测试（JS-20261208-01）

真实缺陷（2026-12-08 实测）：
  `金水谣数据/lottery_health_report.json` 的 `generated` 每天都是新的，但
  `lot_data_health` / `freshness_gate` 冻结在 2026-07-27（双色球还写着 838 条 /
  最新 2026-07-26，实际已 893 条 / 2026-12-06）。原因是
  `scripts/backtest_lottery_honest.py::_sync_health_report` 只刷新
  `backtest_latest` 与 `generated`，另两段从来没重建过。

假绿的危害：界面/巡检/AI 读到「日期今天、条数四个月前」的报告，会把陈旧数据
当成现状。本测试喂「旧数据」必须得到 STALE，喂「新数据」必须得到 OK。
"""
import io
import json
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

import config  # noqa: E402
import models.lottery_data as ld  # noqa: E402
from scripts import backtest_lottery_honest as honest  # noqa: E402


def _today():
    return time.strftime("%Y-%m-%d")


class TestRefreshLotDataHealth(unittest.TestCase):
    def setUp(self):
        self.rules = {"测试彩": {"draw_days": [1, 3, 5]}}
        self.rows = [
            {"period": 2026001, "lottery": "测试彩",
             "nums": "01,02,03,04,05,06+07", "time": _today()},
            {"period": 2026002, "lottery": "测试彩",
             "nums": "02,03,04,05,06,07+08", "time": _today()},
        ]
        self.patches = [
            mock.patch.object(config, "LOTTERY_RULES", self.rules),
            mock.patch.object(ld, "LOTTERY_RULES", self.rules),
            mock.patch.object(ld.Data, "load", staticmethod(
                lambda name: list(self.rows) if name == "测试彩" else [])),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()

    def test_counts_and_dates_come_from_real_data(self):
        hp = {}
        honest._refresh_lot_data_health(hp)
        node = hp["lot_data_health"]["测试彩"]
        self.assertEqual(node["count"], 2)
        self.assertEqual(node["last_date"], _today())
        self.assertEqual(node["max_period"], 2026002)
        self.assertEqual(node["number_count_set"], [6])
        self.assertEqual(node["status"], "OK")
        self.assertTrue(hp["freshness_gate"]["all_pass"])

    def test_old_data_must_be_red(self):
        """喂 100 天前的开奖数据：必须 STALE / all_pass=False，不能报绿。"""
        self.rows = [
            {"period": 2025001, "lottery": "测试彩",
             "nums": "01,02,03,04,05,06+07", "time": "2025-01-01"},
        ]
        hp = {}
        honest._refresh_lot_data_health(hp)
        node = hp["lot_data_health"]["测试彩"]
        self.assertEqual(node["status"], "STALE")
        self.assertGreater(node["freshness_days"], 100)
        self.assertFalse(hp["freshness_gate"]["results"]["测试彩"]["is_fresh"])
        self.assertFalse(hp["freshness_gate"]["all_pass"])

    def test_no_data_is_not_green(self):
        self.rows = []
        hp = {}
        honest._refresh_lot_data_health(hp)
        self.assertEqual(hp["lot_data_health"]["测试彩"]["status"], "NO_DATA")
        self.assertFalse(hp["freshness_gate"]["all_pass"])


class TestSyncHealthReportRefreshesAllSections(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.tmp, "金水谣数据"), exist_ok=True)
        self.hp_path = os.path.join(self.tmp, "金水谣数据", "lottery_health_report.json")
        with io.open(self.hp_path, "w", encoding="utf-8") as f:
            json.dump({
                "generated": "2026-07-27",
                "lot_data_health": {"测试彩": {"count": 838,
                                               "last_date": "2026-07-26"}},
                "freshness_gate": {"checked_at": "2026-07-27 05:57",
                                   "results": {}, "all_pass": True},
                "backtest_latest": {},
            }, f, ensure_ascii=False)
        self.rules = {"测试彩": {"draw_days": [1, 3, 5]}}
        rows = [{"period": 2026001, "nums": "01,02,03,04,05,06+07",
                 "time": _today()}]
        self.patches = [
            mock.patch.object(honest, "ROOT", self.tmp),
            mock.patch.object(config, "LOTTERY_RULES", self.rules),
            mock.patch.object(ld, "LOTTERY_RULES", self.rules),
            mock.patch.object(ld.Data, "load", staticmethod(
                lambda name: list(rows) if name == "测试彩" else [])),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        for n in os.listdir(os.path.join(self.tmp, "金水谣数据")):
            os.remove(os.path.join(self.tmp, "金水谣数据", n))
        os.rmdir(os.path.join(self.tmp, "金水谣数据"))
        os.rmdir(self.tmp)

    def test_refresh_replaces_stale_snapshot(self):
        honest._sync_health_report({"测试彩": {
            "total_tests": 10, "hits": 3, "hit_rate": 0.3,
            "random_baseline_rate": 0.2, "gain": 0.1,
            "gain_verdict": "≈随机", "min_hit": 3, "window": 300}},
            "fake_backtest.json")
        hp = json.load(io.open(self.hp_path, encoding="utf-8"))
        node = hp["lot_data_health"]["测试彩"]
        self.assertEqual(node["count"], 1, "健康报告的条数没跟着真实数据刷新")
        self.assertEqual(node["last_date"], _today())
        self.assertEqual(hp["freshness_gate"]["checked_at"][:10], _today())
        self.assertEqual(hp["generated"], _today())
        self.assertEqual(hp["backtest_latest"]["测试彩"]["total_tests"], 10)


if __name__ == "__main__":
    unittest.main()
