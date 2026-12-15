# -*- coding: utf-8 -*-
"""JS-20261216-02 基金规模字段名统一（先红后绿）。

fetcher 真实路径写 "基金规模"，下游 analyzer/domain 读 "基金规模(亿元)"——
字段名对不上，真实数据规模评分恒默认。统一到 "基金规模(亿元)"。
"""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.abspath(os.path.join(_HERE, "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import io as _io


class TestScaleField(unittest.TestCase):

    def test_fetcher_info_uses_canonical_key(self):
        """fetcher 产出的基金信息必须用下游认的 '基金规模(亿元)' 键。"""
        src = _io.open(os.path.join(_ROOT, "domains", "fund", "fetcher.py"),
                       encoding="utf-8").read()
        self.assertIn('"基金规模(亿元)"', src,
                      "真实路径应产出下游认的规范键名")
        # 不应再留下游读不到的旧键（字符串字面量）
        self.assertNotIn('"基金规模":', src,
                         "旧的不一致键名应清除")


if __name__ == "__main__":
    unittest.main()
