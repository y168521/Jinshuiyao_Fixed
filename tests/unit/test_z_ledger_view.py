# -*- coding: utf-8 -*-
"""账本小视图（JS-20261210-18）：生成物必须够小，否则又变成「读不动」。

为什么不切分原文件：`经验收集箱.md` 被知识网关/抽取器/收尾检查等十几处按路径直读，
切了等于同时改十几个读者。所以选择「原文件不动，另生成只读小视图」。
"""
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, BASE)
sys.path.insert(0, os.path.join(BASE, "tools"))

import ledger_view as lv  # noqa: E402


def test_recent_view_is_small():
    out = lv.render_recent(15)
    size = len(out.encode("utf-8"))
    assert size <= 25 * 1024, "小视图 %d 字节，太大就失去意义了" % size
    assert "不要通读" in out
    assert "--js" in out


def test_recent_view_has_entries():
    out = lv.render_recent(5)
    assert "JS-2026" in out


def test_weekly_groups_by_day_and_is_small():
    out = lv.render_weekly(7)
    size = len(out.encode("utf-8"))
    assert size <= 60 * 1024, "周报 %d 字节，应按天聚合而不是全列" % size
    assert "按天看" in out
    assert out.count("JS-") <= 60, "每天最多列 3 条，不应把全部条目倒出来"


def test_clip_truncates():
    long = "x" * 500
    clipped = lv._clip(long, 50)
    assert len(clipped) < 120
    assert "全文" in clipped


def test_no_todos_does_not_crash():
    # 即使速览卡里全是已完成项，也要能正常产出（不许抛异常）
    out = lv.render_recent(3)
    assert "最近" in out
