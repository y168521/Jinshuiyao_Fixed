# -*- coding: utf-8 -*-
"""官方开奖号对账 / 回填工具回归测试（JS-20261208-01）

背景：七乐彩 894 期全缺特别号、七星彩特别号被截成一位，都是「本地数据 vs
官方开奖」长期没有对账入口造成的。本工具是那个入口，必须自己先可信：

  1. 官方两种数据源（福彩 CWL 的 red/blue、体彩 sporttery 的字符串）都要归一成
     「主区 + 副区/特别号」，不能把蓝球/后区/特别号压进主区；
  2. 大乐透是体育彩票，必须在体彩清单里（CWL 没有 dlt 接口）；
  3. 只读模式必须能发现「特别号缺失」；主区对不上时不能把它算成特别号问题；
  4. --apply 只补副区、不动主区不一致的记录。

本测试不联网：官方数据用注入的假数据。
"""
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

from tools import audit_official_draws as aud  # noqa: E402


class TestNormalize(unittest.TestCase):
    def test_qlc_red_blue(self):
        per, main, extra, _t = aud._normalize("七乐彩", {
            "period": "2026141", "red": "02,06,07,11,19,20,26",
            "blue": "12", "time": "2026-12-07"})
        self.assertEqual(per, 2026141)
        self.assertEqual(main, [2, 6, 7, 11, 19, 20, 26])
        self.assertEqual(extra, [12])

    def test_ssq_and_dlt_keep_back_zone(self):
        _p, main, extra, _t = aud._normalize("双色球", {
            "period": "2026140", "red": "01,02,03,04,05,06", "blue": "07"})
        self.assertEqual(main, [1, 2, 3, 4, 5, 6])
        self.assertEqual(extra, [7])
        _p, main, extra, _t = aud._normalize("大乐透", {
            "period": "2026140", "red": "01,02,03,04,05", "blue": "06,07"})
        self.assertEqual(main, [1, 2, 3, 4, 5])
        self.assertEqual(extra, [6, 7])

    def test_qxc_space_and_compact(self):
        cases = [("3 6 5 7 1 4 3", [3, 6, 5, 7, 1, 4], [3]),
                 ("3657143", [3, 6, 5, 7, 1, 4], [3]),
                 ("3 6 5 7 1 4 12", [3, 6, 5, 7, 1, 4], [12]),
                 ("36571412", [3, 6, 5, 7, 1, 4], [12])]
        for raw, want_main, want_extra in cases:
            _p, main, extra, _t = aud._normalize("七星彩", {
                "period": "26067", "nums": raw})
            self.assertEqual(main, want_main, raw)
            self.assertEqual(extra, want_extra, raw)

    def test_dlt_is_sport_not_cwl(self):
        """大乐透走福彩 CWL 会 404，必须在体彩清单里。"""
        self.assertNotIn("大乐透", aud.CWL_NAMES)
        self.assertEqual(aud.SPORT_NOS.get("大乐透"), "85")

    def test_fmt_roundtrip(self):
        self.assertEqual(aud._fmt("七乐彩", [2, 6, 7, 11, 19, 20, 26], [12]),
                         "02,06,07,11,19,20,26+12")
        self.assertEqual(aud._fmt("七星彩", [3, 6, 5, 7, 1, 4], [12]),
                         "3,6,5,7,1,4+12")
        self.assertEqual(aud._fmt("大乐透", [1, 2, 3, 4, 5], [6, 7]),
                         "01,02,03,04,05+06,07")


class TestAuditOnTempData(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        with open(os.path.join(self.tmp, "七乐彩.json"), "w", encoding="utf-8") as f:
            json.dump([
                {"period": 2026140, "lottery": "七乐彩",
                 "nums": "02,04,09,14,17,25,28", "time": "2026-12-04"},
                {"period": 2026141, "lottery": "七乐彩",
                 "nums": "02,06,07,11,19,20,26+12", "time": "2026-12-07"},
            ], f, ensure_ascii=False)

    def tearDown(self):
        for n in os.listdir(self.tmp):
            os.remove(os.path.join(self.tmp, n))
        os.rmdir(self.tmp)

    def _official(self):
        return {
            2026140: {"main": [2, 4, 9, 14, 17, 25, 28], "extra": [8],
                      "time": "2026-12-04"},
            2026141: {"main": [2, 6, 7, 11, 19, 20, 26], "extra": [12],
                      "time": "2026-12-07"},
        }

    def test_detects_missing_special(self):
        with mock.patch.object(aud, "DATA_DIR", self.tmp), \
                mock.patch.object(aud, "official_rows", return_value=self._official()):
            r = aud.audit("七乐彩")
        self.assertEqual(r["extra_missing"], 1)
        self.assertEqual(r["extra_mismatch"], 0)
        self.assertEqual(r["main_mismatch"], 0)

    def test_main_mismatch_not_counted_as_special_problem(self):
        """主区不一致单独计数，不能混进特别号缺失（否则修错方向）。"""
        off = self._official()
        off[2026140]["main"] = [1, 2, 3, 4, 5, 6, 7]
        with mock.patch.object(aud, "DATA_DIR", self.tmp), \
                mock.patch.object(aud, "official_rows", return_value=off):
            r = aud.audit("七乐彩")
        self.assertEqual(r["main_mismatch"], 1)
        self.assertEqual(r["extra_missing"], 0)

    def test_apply_fills_special_and_keeps_main_mismatch(self):
        off = self._official()
        off[2026141]["main"] = [9, 9, 9, 9, 9, 9, 9]   # 主区不一致，禁止动
        with mock.patch.object(aud, "DATA_DIR", self.tmp), \
                mock.patch.object(aud, "official_rows", return_value=off):
            r = aud.audit("七乐彩", apply=True)
        self.assertEqual(r["applied_changed"], 1)
        rows = {x["period"]: x["nums"] for x in
                json.load(io.open(os.path.join(self.tmp, "七乐彩.json"), encoding="utf-8"))}
        self.assertEqual(rows[2026140], "02,04,09,14,17,25,28+08")
        self.assertEqual(rows[2026141], "02,06,07,11,19,20,26+12")

    def test_apply_idempotent(self):
        with mock.patch.object(aud, "DATA_DIR", self.tmp), \
                mock.patch.object(aud, "official_rows", return_value=self._official()):
            aud.audit("七乐彩", apply=True)
            r2 = aud.audit("七乐彩", apply=True)
        self.assertEqual(r2["applied_changed"], 0)


if __name__ == "__main__":
    unittest.main()
