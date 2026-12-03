"""JS-20261203-43：同一期同一方案重新生成，应替换未复盘的旧批次。

背景：生成含随机成分，实测同一期连跑两次号码不同（3D 两次都是 9 注但号码有差异），
所以"按号码去重"拦不住——用户点两次"今日预测"就变两批、记录翻倍，
而两批是同算法同数据的伪重复，会污染统计。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))

from gui.main_window import drop_unreviewed_batch  # noqa: E402


def _p(lot="福彩3D", per=2026324, sch="默认方案", reviewed=False, nums="1,2,3"):
    return {"lot": lot, "period": per, "scheme": sch, "reviewed": reviewed, "nums": nums}


def test_replaces_unreviewed_batch():
    preds = [_p(nums="1,2,3"), _p(nums="4,5,6"), _p(nums="7,8,9")]
    kept, dropped = drop_unreviewed_batch(preds, "福彩3D", 2026324, "默认方案")
    assert dropped == 3
    assert kept == [], "同期同方案的未复盘旧批次应全部替换"


def test_keeps_reviewed_records():
    preds = [_p(reviewed=True, nums="1,2,3"), _p(reviewed=False, nums="4,5,6")]
    kept, dropped = drop_unreviewed_batch(preds, "福彩3D", 2026324, "默认方案")
    assert dropped == 1
    assert len(kept) == 1 and kept[0]["reviewed"] is True, "已复盘的是历史事实，绝不能删"


def test_keeps_other_scheme_and_period():
    preds = [
        _p(sch="参考方案", nums="1,2,3"),      # 别的方案 → 保留（合法对照）
        _p(per=2026325, nums="4,5,6"),         # 别的期 → 保留
        _p(lot="双色球", per=2026140, nums="7,8,9"),  # 别的彩种 → 保留
        _p(nums="0,0,0"),                       # 目标 → 删
    ]
    kept, dropped = drop_unreviewed_batch(preds, "福彩3D", 2026324, "默认方案")
    assert dropped == 1
    assert len(kept) == 3
    schemes = {k["scheme"] for k in kept}
    assert "参考方案" in schemes


def test_period_type_tolerance():
    """期号可能是 int 也可能是 str，比较要能对上。"""
    preds = [_p(per=2026324, nums="1,2,3")]
    kept, dropped = drop_unreviewed_batch(preds, "福彩3D", "2026324", "默认方案")
    assert dropped == 1 and kept == []
