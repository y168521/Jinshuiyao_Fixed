# -*- coding: utf-8 -*-
"""JS-20261207-14 七星彩500.com解析：号码带空格，不许把销售额当成号码（先红后绿）。

真实现象：500.com 的七星彩开奖号 td 是 `3 0 6 2 0 1 1`（每位之间带空格），
旧解析器 `_parse_500_qxc` 用 `<td>(\\d{7,8})</td>` 找纯数字串，匹配不到带空格的
号码，结果匹配到后面的销售额 `13184950`，拆成了 `1,3,1,8,4,9+5`——错号会污染
复盘和大脑学习，比抓取滞后更危险。

官方公告（江苏体彩网/新快报/华西都市报三方一致）：26140 期 = 306201+1。
"""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.abspath(os.path.join(_HERE, "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from fetchers.fetcher import Fetcher


# 500.com 真实行结构（2026-12-06 抓取原样）：号码带空格 + 销售额8位纯数字
REAL_ROW = (
    '<tr class="t_tr1">'
    '<td class="t_tr1">26140</td>'
    '<td class="cfont2">3 0 6 2 0 1 1<span class="cBlue"> </span></td>'
    '<td>13</td>'
    '<td class="t_tr1">13184950</td>'
    '<td class="t_tr1">2026-12-06</td>'
    '</tr>'
)


class TestQxc500Parse(unittest.TestCase):

    def setUp(self):
        self.f = Fetcher()

    def test_space_separated_numbers_not_sales(self):
        """号码带空格时必须解析成真号，绝不能拿销售额13184950当号码。"""
        rows = self.f._parse_500_qxc("<table>" + REAL_ROW + "</table>", "七星彩")
        self.assertEqual(len(rows), 1, f"应解析出1条，实际{rows}")
        r = rows[0]
        self.assertEqual(str(r["period"]), "2026140")
        self.assertEqual(r["nums"], "3,0,6,2,0,1+1",
                         "把销售额13184950当号码是错的")
        self.assertEqual(r["time"], "2026-12-06")

    def test_compact_numbers_still_work(self):
        """旧格式（无空格拼接如3062011）仍要兼容，不能改坏。"""
        row = REAL_ROW.replace("3 0 6 2 0 1 1", "3062011")
        rows = self.f._parse_500_qxc("<table>" + row + "</table>", "七星彩")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["nums"], "3,0,6,2,0,1+1")

    def test_sales_only_row_skipped(self):
        """只有销售额没有号码的行应跳过，不能造出假开奖号。"""
        row = REAL_ROW.replace("3 0 6 2 0 1 1", "")
        rows = self.f._parse_500_qxc("<table>" + row + "</table>", "七星彩")
        self.assertEqual(rows, [], "没有号码时不应从销售额造号码")


if __name__ == "__main__":
    unittest.main()
