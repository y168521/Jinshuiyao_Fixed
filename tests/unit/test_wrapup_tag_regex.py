# -*- coding: utf-8 -*-
"""JS-20261215-22：经验标签解析必须认任意位置的 [标签]，不能只认行尾。

实测事故：`... [方法]（JS-20261215-10）` 这类写法标签在编号后缀前面，
旧正则 `(\\s*\\[.+\\])?\\s*$` 只认行尾 → 8 条今天新写的经验被误判"无标签"。
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from tools.wrapup.checks_quality import _heading_tags  # noqa: E402


def test_inline_tag_before_suffix_is_counted():
    line = "2026-12-15 交易口播提炼：诚实的口播比吹牛的更值钱 [方法]（JS-20261215-10）"
    assert _heading_tags(line) == ["方法"]


def test_tail_tags_and_multiple():
    assert _heading_tags("2026-12-15 xxx [后端][数据]") == ["后端", "数据"]


def test_untagged_heading():
    assert _heading_tags("2026-12-15 xxx（JS-20261215-01）") == []
