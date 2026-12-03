"""JS-20261203-54：选号档案——已自动保存的数据要能被用起来，不用手动收藏。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))

from utils.selection_archive import batch_review, shape_compare, dup_hint  # noqa: E402


ROWS = [
    {"lot": "七乐彩", "period": 2026067, "scheme": "默认方案",
     "nums": "01,02,03", "actual": "02,05,15", "hits": 1, "prize_tier": None},
    {"lot": "七乐彩", "period": 2026067, "scheme": "默认方案",
     "nums": "02,05,15", "actual": "02,05,15", "hits": 3, "prize_tier": "六等奖"},
    {"lot": "七乐彩", "period": 2026068, "scheme": "默认方案",
     "nums": "01,02,03", "actual": "06,07,12", "hits": 0, "prize_tier": None},
]


def test_batch_review_sorts_by_hits():
    b = batch_review(ROWS, "七乐彩", 2026067)
    assert len(b) == 2
    assert b[0]["hits"] == 3, "命中多的批次应排前面"
    assert b[0]["tier"] == "六等奖"


def test_batch_review_top_n():
    assert len(batch_review(ROWS, "七乐彩", 2026067, top_n=1)) == 1


def test_shape_compare_uses_both_mine_and_actual():
    r = shape_compare(ROWS, "七乐彩")
    assert r["enough"] is True
    assert r["my_avg_sum"] > 0 and r["actual_avg_sum"] > 0


def test_dup_hint_counts_batches():
    r = dup_hint(ROWS, "七乐彩", 2026067)
    assert r["batches"] == 2
    assert len(r["top"]) == 2


def test_no_data_returns_empty():
    assert batch_review(ROWS, "不存在的彩种", 2026067) == []
    assert dup_hint(ROWS, "七乐彩", 9999999)["batches"] == 0
