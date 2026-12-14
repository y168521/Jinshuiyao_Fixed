# -*- coding: utf-8 -*-
"""JS-20261215-05 裸码000001是平安银行(sz)，不是上证指数（先红后绿）。

真实现象：domain.py:52 默认股票池用裸码 ("000001","平安银行")，
但 fetcher._normalize_symbol 把裸码 000001 强制转 sh000001（上证指数）——
选股时取回指数K线却挂在"平安银行"名下打分，该股全流程失真。

修复原则：指数入口 DEFAULT_INDEXES 全都带 sh/sz 前缀，本来就不靠裸码识别；
所以删掉"裸码=指数"特例，让裸码按通用规则走（0开头→sz000001=平安银行）。
"""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.abspath(os.path.join(_HERE, "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from domains.stock.fetcher import StockFetcher  # noqa: E402


class TestSymbolNormalize(unittest.TestCase):

    def setUp(self):
        self.f = StockFetcher()

    def test_bare_000001_is_pingan_bank_not_index(self):
        """裸码000001必须归一为 sz000001（平安银行），不是上证指数。"""
        self.assertEqual(self.f._normalize_symbol("000001"), "sz000001")

    def test_explicit_index_still_works(self):
        """带前缀的指数入口不受影响（前端/DEFAULT_INDEXES 都这么传）。"""
        self.assertEqual(self.f._normalize_symbol("sh000001"), "sh000001")
        self.assertEqual(self.f._normalize_symbol("sh000300"), "sh000300")
        self.assertEqual(self.f._normalize_symbol("sz399001"), "sz399001")

    def test_bare_000300_is_hushen300_index(self):
        """裸码000300是沪深300指数(sh)，不能被通用规则误判成深市。"""
        self.assertEqual(self.f._normalize_symbol("000300"), "sh000300")

    def test_other_bare_codes_follow_prefix_rule(self):
        """其它裸码仍按 6=沪/0,3=深/8,4=北 的规则。"""
        self.assertEqual(self.f._normalize_symbol("600900"), "sh600900")
        self.assertEqual(self.f._normalize_symbol("300750"), "sz300750")


if __name__ == "__main__":
    unittest.main()
