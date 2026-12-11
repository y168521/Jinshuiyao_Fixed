# -*- coding: utf-8 -*-
"""官方字段补录工具测试（JS-20261211-01）

覆盖四类必守行为：
  1. 只补空白，绝不覆盖本地已有值（旧数据是权威，后补的不能反过来盖它）；
  2. 绝不改动期号/号码/时间——写完自检发现被动就拒绝写盘；
  3. 字段收窄是有意为之（快乐8 玩法自编码、3D 奖级语义不同、七星彩/排列三无该字段），
     不许后人「好心」扩大成全部字段；
  4. 官方奖级全是空占位时不补（补了等于把「不知道」写成「0」）。
全程临时目录，不碰真实数据文件，不联网。
"""
import json
import os
import shutil
import sys
import tempfile
import unittest

_test_dir = os.path.dirname(os.path.abspath(__file__))
_project_root = os.path.dirname(os.path.dirname(_test_dir))
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

from tools import backfill_pool as bp  # noqa: E402


class TestFieldScope(unittest.TestCase):
    """字段收窄必须留在代码里，不能只写在注释里。"""

    def test_all_seven_lotteries_covered(self):
        self.assertEqual(len(bp.LOTS), 7)
        for lot in ("双色球", "七乐彩", "福彩3D", "快乐8", "大乐透", "七星彩", "排列三"):
            self.assertIn(lot, bp.LOTS)
            self.assertTrue(bp.LOTS[lot]["fields"])

    def test_prize_grades_only_where_format_matches(self):
        """奖级明细只给结构一致的三个彩种。"""
        for lot in ("双色球", "七乐彩", "大乐透"):
            self.assertIn("奖级明细", bp.LOTS[lot]["fields"])
        self.assertNotIn("奖级明细", bp.LOTS["快乐8"]["fields"])   # x10z10 自编码
        self.assertNotIn("奖级明细", bp.LOTS["福彩3D"]["fields"])   # 单选/组选≠一~六等奖
        self.assertNotIn("奖级明细", bp.LOTS["七星彩"]["fields"])   # 本地无该字段
        self.assertNotIn("奖级明细", bp.LOTS["排列三"]["fields"])

    def test_sales_covered_everywhere(self):
        for lot, spec in bp.LOTS.items():
            self.assertIn("销售额", spec["fields"], "%s 应补销售额" % lot)


class TestNormalize(unittest.TestCase):
    def test_money(self):
        self.assertEqual(bp.normalize_money("303,738,364"), "303738364")
        self.assertEqual(bp.normalize_money("725,658,374.60"), "725658374.60")
        self.assertEqual(bp.normalize_money("10000000"), "10000000")
        self.assertEqual(bp.normalize_money("---"), "")
        self.assertEqual(bp.normalize_money("0"), "")
        self.assertEqual(bp.normalize_money(None), "")
        self.assertEqual(bp.normalize_money(""), "")

    def test_nums_ints(self):
        self.assertEqual(bp._nums_ints("01,02,06+08,11"), [1, 2, 6, 8, 11])
        self.assertEqual(bp._nums_ints("1 4 4"), [1, 4, 4])
        self.assertEqual(bp._nums_ints(""), [])

    def test_period(self):
        self.assertEqual(bp._spt_period({"lotteryDrawNum": "26141"}), 2026141)
        self.assertEqual(bp._spt_period({"lotteryDrawNum": "2026141"}), 2026141)
        self.assertEqual(bp._spt_period({"lotteryDrawNum": "abc"}), 0)
        self.assertEqual(bp._cwl_period({"code": "2026142"}), 2026142)


class TestRowAdapters(unittest.TestCase):
    def test_cwl_row_ssq(self):
        row = {"code": "2026142", "red": "01,03,05,15,21,22", "blue": "08",
               "sales": "400318746", "poolmoney": "1236129561", "date": "2026-12-10(四)",
               "prizegrades": [{"type": 1, "typenum": "4", "typemoney": "9162729"},
                               {"type": 7, "typenum": "", "typemoney": ""}]}
        out = bp.norm_cwl_row(row)
        self.assertEqual(out["period"], 2026142)
        self.assertEqual(out["nums"], [1, 3, 5, 15, 21, 22, 8])
        self.assertEqual(out["销售额"], "400318746")
        self.assertEqual(out["奖池"], "1236129561")
        # 空占位必须原样保留，不能吞掉
        self.assertEqual(len(out["奖级明细"]), 2)
        self.assertEqual(out["奖级明细"][1], {"type": 7, "typenum": "", "typemoney": ""})

    def test_spt_row_keeps_order_and_name(self):
        row = {"lotteryDrawNum": "26141", "lotteryDrawResult": "01 02 06 18 34 08 11",
               "totalSaleAmount": "303,738,364", "poolBalance": "725,658,374.60",
               "prizeLevelList": [{"prizeLevel": "一等奖", "stakeCount": "1",
                                   "stakeAmountFormat": "10000000"},
                                  {"prizeLevel": "一等奖(追加)", "stakeCount": "0",
                                   "stakeAmountFormat": "-1"}]}
        out = bp.norm_spt_row(row)
        self.assertEqual(out["period"], 2026141)
        self.assertEqual(out["nums"], [1, 2, 6, 18, 34, 8, 11])
        self.assertEqual(out["销售额"], "303738364")
        self.assertEqual(out["奖池"], "725658374.60")
        self.assertEqual([g["type"] for g in out["奖级明细"]], [1, 2])
        self.assertEqual(out["奖级明细"][0]["name"], "一等奖")
        self.assertEqual(out["奖级明细"][1]["typemoney"], "")  # -1 视为无值


class TestPlanFills(unittest.TestCase):
    def _local(self, period, **extra):
        row = {"period": period, "lottery": "双色球", "nums": "01,03,05+08",
               "time": "2026-12-10"}
        row.update(extra)
        return row

    def _official(self, period, nums=None, **extra):
        row = {"period": period, "nums": nums or [1, 3, 5, 8],
               "销售额": "400318746", "奖池": "1236129561",
               "奖级明细": [{"type": 1, "typenum": "4", "typemoney": "9162729"}]}
        row.update(extra)
        return row

    def test_fills_empty_only(self):
        local = [self._local(2026142)]
        fills, stats = bp.plan_fills(local, [self._official(2026142)],
                                     ("奖池", "销售额", "奖级明细"))
        patch = fills[2026142]
        self.assertEqual(patch["销售额"], "400318746")
        self.assertEqual(patch["奖池"], "1236129561")
        self.assertEqual(len(patch["奖级明细"]), 1)
        self.assertEqual(stats["可补期数"], 1)
        self.assertEqual(stats["号码不一致"], [])

    def test_never_overwrites_existing(self):
        local = [self._local(2026142, 销售额="111111", 奖池="222222",
                             奖级明细=[{"type": 1, "typenum": "1", "typemoney": "1"}])]
        fills, stats = bp.plan_fills(local, [self._official(2026142)],
                                     ("奖池", "销售额", "奖级明细"))
        self.assertEqual(fills, {})
        self.assertEqual(stats["可补期数"], 0)

    def test_reports_number_mismatch_but_still_plans_fields(self):
        local = [self._local(2026142)]  # 本地 [1,3,5,8]
        off = self._official(2026142, nums=[9, 9, 9, 9])
        fills, stats = bp.plan_fills(local, [off], ("销售额",))
        self.assertEqual(stats["号码不一致"], [2026142])
        self.assertIn(2026142, fills)            # 号码对不上不阻止补字段
        self.assertNotIn("nums", fills[2026142])  # 但绝不改号码

    def test_counts_official_extra_periods(self):
        local = [self._local(2026142)]
        official = [self._official(2026142), self._official(2026143)]
        _, stats = bp.plan_fills(local, official, ("销售额",))
        self.assertEqual(stats["官方有本地无"], 1)
        self.assertEqual(stats["官方缺本期数"], 0)

    def test_all_empty_grades_not_filled(self):
        local = [self._local(2026142)]
        off = self._official(2026142, 奖级明细=[{"type": 1, "typenum": "", "typemoney": ""}])
        fills, _ = bp.plan_fills(local, [off], ("奖级明细",))
        self.assertEqual(fills, {})


class TestApplyGuards(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.mkdtemp(prefix="js_backfill_test_")
        self.rows = [{"period": 2026142, "lottery": "双色球",
                      "nums": "01,03,05,15,21,22+08", "time": "2026-12-10"}]
        self.path = os.path.join(self.td, "双色球.json")
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(self.rows, f, ensure_ascii=False, indent=2)

    def tearDown(self):
        shutil.rmtree(self.td, ignore_errors=True)

    def _load(self):
        with open(self.path, encoding="utf-8") as f:
            return json.load(f)

    def test_dry_run_does_not_touch_file(self):
        rows = self._load()
        out = bp.apply_fills("双色球", rows, {2026142: {"销售额": "1"}},
                             data_dir=self.td, dry_run=True)
        self.assertEqual(out["写入期数"], 0)
        self.assertEqual(self._load(), self.rows)  # 文件一个字节都没变

    def test_apply_writes_and_backs_up(self):
        rows = self._load()
        bp.apply_fills("双色球", rows, {2026142: {"销售额": "400318746"}},
                       data_dir=self.td, dry_run=False, stamp="T1")
        saved = self._load()
        self.assertEqual(saved[0]["销售额"], "400318746")
        self.assertEqual(saved[0]["nums"], "01,03,05,15,21,22+08")  # 号码没动
        self.assertTrue(os.path.isfile(self.path + ".bak.T1"))

    def test_refuses_when_numbers_would_change(self):
        rows = self._load()
        with self.assertRaises(AssertionError):
            bp.apply_fills("双色球", rows, {2026142: {"nums": "99,99,99,99,99,99+01"}},
                           data_dir=self.td, dry_run=False, stamp="T2")
        self.assertEqual(self._load(), self.rows)  # 拒绝后文件未被改
        self.assertFalse(os.path.isfile(self.path + ".bak.T2"))


if __name__ == "__main__":
    unittest.main()
