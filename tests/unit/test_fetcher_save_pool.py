# -*- coding: utf-8 -*-
"""抓取器 _save 字段保留测试（JS-20261127-06）

背景事故：2026-11-27 08:38 用 backfill_pool.py 补录了官方奖池字段，
08:54 日常抓取走了降级源（只有期号/号码），_save 整条替换记录，
把 奖池/销售额/派奖/奖级明细 全部抹掉。889 期数据奖池字段归零。

铁律：
  1. 降级源（新记录没有奖池类字段）不许抹掉本地已有值；
  2. 官方源（新记录带了奖池类字段）要用新值，不许被旧值顶住；
  3. 号码保护逻辑不变（旧号码有效、新号码无效时仍拒收）。
全程临时目录，不碰真实数据文件。
"""
import json
import os
import sys
import tempfile
import unittest

_test_dir = os.path.dirname(os.path.abspath(__file__))
_project_root = os.path.dirname(os.path.dirname(_test_dir))
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

LOT = "双色球"
PERIOD = 2026135
POOL_FIELDS = ("奖池", "销售额", "派奖", "奖级明细")
OLD = {"奖池": "1,234,567,890", "销售额": "345,678,901",
       "派奖": "5,000,000", "奖级明细": [{"name": "一等奖", "typemoney": "7,651,378"}]}


def _row(period, nums="01,05,12,16,23,31+14", **extra):
    row = {"period": period, "lottery": LOT, "nums": nums, "time": "2026-11-26 21:15"}
    row.update(extra)
    return row


class TestSavePreservesPoolFields(unittest.TestCase):
    """降级源不许抹奖池字段；官方源要能更新。"""

    def setUp(self):
        from fetchers import fetcher as F
        self.F = F
        self._old_save = F.DATA_SAVE
        self.td = tempfile.mkdtemp(prefix="js_pool_test_")
        F.DATA_SAVE = self.td

    def tearDown(self):
        self.F.DATA_SAVE = self._old_save
        import shutil
        shutil.rmtree(self.td, ignore_errors=True)

    def _seed(self, row):
        with open(os.path.join(self.td, LOT + ".json"), "w", encoding="utf-8") as f:
            json.dump([row], f, ensure_ascii=False, indent=1)

    def _saved_row(self):
        with open(os.path.join(self.td, LOT + ".json"), encoding="utf-8") as f:
            rows = json.load(f)
        return [r for r in rows if int(r["period"]) == PERIOD][0]

    def test_degraded_source_keeps_pool_fields(self):
        """降级源 4 字段重写，奖池类字段必须原样保留。"""
        self._seed(_row(PERIOD, **OLD))
        self.F.Fetcher()._save(LOT, [_row("2026135")])  # 无奖池字段
        saved = self._saved_row()
        for k, v in OLD.items():
            self.assertEqual(saved.get(k), v, "降级源不许抹掉 %s" % k)

    def test_official_source_updates_pool_fields(self):
        """官方源带来新的奖池字段值，必须采用新值。"""
        self._seed(_row(PERIOD, **OLD))
        fresh = dict(OLD, 奖池="9,999,999,999")
        self.F.Fetcher()._save(LOT, [_row("2026135", **fresh)])
        saved = self._saved_row()
        self.assertEqual(saved.get("奖池"), "9,999,999,999", "官方新值要生效")
        self.assertEqual(saved.get("销售额"), OLD["销售额"], "没带到的字段不丢")

    def test_bad_new_nums_still_rejected(self):
        """号码保护不变：旧号码有效、新号码无效时拒收新记录。"""
        self._seed(_row(PERIOD, **OLD))
        bad = _row("2026135", nums="", **{"奖池": "x"})
        self.F.Fetcher()._save(LOT, [bad])
        saved = self._saved_row()
        self.assertEqual(saved.get("nums"), "01,05,12,16,23,31+14", "旧号码要保住")
        self.assertEqual(saved.get("奖池"), OLD["奖池"])


if __name__ == "__main__":
    unittest.main()
