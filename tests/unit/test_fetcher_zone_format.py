# -*- coding: utf-8 -*-
"""号码分区（'+'）格式回归测试（JS-20261208-01）

真实缺陷（2026-12-08 实测）：
  七乐彩 lot_data 894 期**全部缺特别号**。解析器 `_parse_500_qlc` 明明取到了
  「+特别号」，但落盘前的 `Fetcher._normalize_valid_nums` 只返回前 7 个号，
  每次 `_save` 都把特别号抹掉 → 二等(6+特别)/四等/六等永远判不到，回测系统性
  低估奖级，且没有任何报错。
  七星彩同位置更危险：'4,1,2,4,6,2+6' 被压成 '04,01,02,04,06,02,06'，
  特别号变成第 7 个主区号，遗漏/位置统计整体学错；特别号 10~14 还会被
  500 解析器截成一位（12→1），那是「错号」，比「缺号」更难发现。

本文件钉死三件事：
  1. 七乐彩 / 七星彩的 '+' 分区必须原样保留；
  2. 越界号码必须拒收（不能悄悄写进历史）；
  3. 500.com 七星彩页面里两位特别号（10~14）必须完整解析，销售额不能被当成号码。
"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

from fetchers.fetcher import Fetcher  # noqa: E402


class TestNormalizeZoneFormat(unittest.TestCase):
    def setUp(self):
        self.f = Fetcher()

    def test_qlc_keeps_special_code(self):
        out = self.f._normalize_valid_nums("七乐彩", "02,06,07,11,19,20,26+16")
        self.assertEqual(out, "02,06,07,11,19,20,26+16")

    def test_qlc_without_special_still_ok(self):
        """历史数据没有特别号时不能凭空编一个，只保留 7 个基本号。"""
        out = self.f._normalize_valid_nums("七乐彩", "02,06,07,11,19,20,26")
        self.assertEqual(out, "02,06,07,11,19,20,26")
        self.assertNotIn("+", out)

    def test_qlc_special_must_not_duplicate_main(self):
        """特别号与基本号重复 = 脏数据：宁可缺特别号，也不能写成重号。"""
        out = self.f._normalize_valid_nums("七乐彩", "02,06,07,11,19,20,26+02")
        self.assertEqual(out, "02,06,07,11,19,20,26")
        self.assertNotIn("+", out)

    def test_qlc_out_of_range_rejected(self):
        # 基本号越界 → 整条拒收（主区都不对，不能落库）
        self.assertIsNone(self.f._normalize_valid_nums(
            "七乐彩", "02,06,07,11,19,20,31+16"))
        self.assertIsNone(self.f._normalize_valid_nums(
            "七乐彩", "00,06,07,11,19,20,26+16"))
        # 特别号越界 → 只丢特别号，保留真实主区（丢整期会造成数据缺口）
        out = self.f._normalize_valid_nums("七乐彩", "02,06,07,11,19,20,26+31")
        self.assertEqual(out, "02,06,07,11,19,20,26")

    def test_qxc_keeps_zone_and_two_digit_special(self):
        """特别号 10~14 是合法号，不能被截成 1~4。"""
        self.assertEqual(self.f._normalize_valid_nums("七星彩", "1,7,5,3,3,4+12"),
                         "1,7,5,3,3,4+12")
        self.assertEqual(self.f._normalize_valid_nums("七星彩", "3,0,6,2,0,1+1"),
                         "3,0,6,2,0,1+1")

    def test_qxc_space_separated_input(self):
        self.assertEqual(self.f._normalize_valid_nums("七星彩", "1 7 5 3 3 4 12"),
                         "1,7,5,3,3,4+12")

    def test_qxc_out_of_range_rejected(self):
        self.assertIsNone(self.f._normalize_valid_nums(
            "七星彩", "1,7,5,3,3,10+12"))   # 主区只能 0-9
        self.assertIsNone(self.f._normalize_valid_nums(
            "七星彩", "1,7,5,3,3,4+15"))    # 特别号只能 0-14

    def test_no_zone_lots_unchanged(self):
        """没有副区的彩种不能被这套逻辑影响（双色球仍保留 +蓝球）。"""
        self.assertEqual(self.f._normalize_valid_nums("双色球", "01,02,03,04,05,06+07"),
                         "01,02,03,04,05,06+07")


class TestParse500Qxc(unittest.TestCase):
    """500.com 七星彩：号码 td 是「6 个主区 + 1 个特别号」，特别号可两位。"""

    @staticmethod
    def _row(period, cell_text, sales="13184950", date="2026-12-06"):
        return ('<tr><td class="t_tr1">%s</td>'
                '<td class="cfont2">%s<span class="cBlue"> </span></td>'
                '<td>13</td><td class="t_tr1">%s</td>'
                '<td class="t_tr1">%s</td></tr>' % (period, cell_text, sales, date))

    def test_two_digit_special_kept(self):
        f = Fetcher()
        html = "<table>%s</table>" % self._row("26137", "1 7 5 3 3 4 12")
        rows = f._parse_500_qxc(html, "七星彩")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["nums"], "1,7,5,3,3,4+12")

    def test_sales_amount_not_treated_as_numbers(self):
        """旧实现会把 8 位销售额当号码拆成假号（1,3,1,8,4,9+5）。"""
        f = Fetcher()
        html = ("<table><tr><td class='t_tr1'>26140</td>"
                "<td class='t_tr1'>13184950</td><td>2026-12-06</td></tr></table>")
        self.assertEqual(f._parse_500_qxc(html, "七星彩"), [])


class TestSaveDoesNotDowngradeZone(unittest.TestCase):
    """`_save` 整表合并时，缺副区的源不许把已回填的特别号抹掉（JS-20261208-08）。

    实测事故：七乐彩 894 期特别号被官方回填后，每小时 data_refresh 用一个
    只给 7 个基本号的源重存整表，把特别号逐期抹掉（缺号是自己造的）。
    """

    def setUp(self):
        import tempfile
        import fetchers.fetcher as F
        self.F = F
        self.td = tempfile.mkdtemp()
        self.old = F.DATA_SAVE
        F.DATA_SAVE = self.td

    def tearDown(self):
        import shutil
        self.F.DATA_SAVE = self.old
        shutil.rmtree(self.td, ignore_errors=True)

    def test_existing_special_survives_zoneless_new(self):
        import json
        import os
        path = os.path.join(self.td, "七乐彩.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump([{"period": 2026141, "lottery": "七乐彩",
                        "nums": "02,06,07,11,19,20,26+16",
                        "time": "2026-12-07"}], f, ensure_ascii=False)
        Fetcher()._save("七乐彩", [{"period": 2026141,
                                   "nums": "02,06,07,11,19,20,26",
                                   "time": "2026-12-07"}])
        rows = json.load(open(path, encoding="utf-8"))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["nums"], "02,06,07,11,19,20,26+16",
                         "缺副区的源不得把特别号抹掉")

    def test_new_special_still_wins(self):
        """新源带来更新的特别号时，以新值为准（只防降级，不防更新）。"""
        import json
        import os
        path = os.path.join(self.td, "七乐彩.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump([{"period": 2026141, "lottery": "七乐彩",
                        "nums": "02,06,07,11,19,20,26+16",
                        "time": "2026-12-07"}], f, ensure_ascii=False)
        Fetcher()._save("七乐彩", [{"period": 2026141,
                                   "nums": "02,06,07,11,19,20,26+21",
                                   "time": "2026-12-07"}])
        rows = json.load(open(path, encoding="utf-8"))
        self.assertEqual(rows[0]["nums"], "02,06,07,11,19,20,26+21")


if __name__ == "__main__":
    unittest.main()
