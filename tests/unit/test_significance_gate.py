# -*- coding: utf-8 -*-
"""显著性闸门单测（JS-20261130-07 / 扩充 JS-20261130-16）——防AI学假规律。"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))
from utils.significance_gate import (  # noqa: E402
    wilson_interval, two_proportion_z, bonferroni_threshold,
    evaluate, filter_reliable, split_by_period, oos_verify)


def test_wilson_interval_sane():
    lo, hi = wilson_interval(15, 100)
    assert 0.08 < lo < 0.15 < hi < 0.25
    assert wilson_interval(0, 0) == (0.0, 0.0)


def test_z_sign_and_magnitude():
    z = two_proportion_z(15, 100, 5, 100)
    assert z > 1.9, "15% vs 5% 应有明显正向 z"
    assert two_proportion_z(5, 100, 15, 100) == -z
    assert two_proportion_z(1, 0, 5, 100) is None


def test_bonferroni_threshold_grows_with_tests():
    t1 = bonferroni_threshold(1)
    t25 = bonferroni_threshold(25)
    assert t1 < t25
    assert 1.9 < t1 < 2.0
    assert 3.0 < t25 < 3.2


def test_real_false_positive_rejected():
    """真实案例：双色球上期连号 5.2%(10/192) vs 无连 15%(9/60)。
    单看 z=2.51 显著，但25次检验校正后阈值3.09 → 必须拒绝。"""
    single = evaluate(9, 60, 10, 192, num_tests=1)
    assert single["verdict"] == "significant", "单次检验确实显著"
    corrected = evaluate(9, 60, 10, 192, num_tests=25)
    assert corrected["verdict"] == "not_significant", "多重校正后必须判假规律"
    assert abs(corrected["z"] - 2.51) < 0.15


def test_real_reliable_rule_passes():
    """真实可靠：单注16.2%(283/1750) vs 胆拖9.8%(33/338)，z=3.01>2.81。"""
    r = evaluate(283, 1750, 33, 338, num_tests=2)
    assert r["verdict"] == "significant", r
    assert 2.9 < r["z"] < 3.1


def test_small_sample_rejected():
    r = evaluate(3, 10, 1, 10, num_tests=1)
    assert r["verdict"] == "insufficient"
    assert "样本不足" in r["reason"]


def test_filter_reliable_separates():
    cands = [
        {"label": "可靠", "hit_a": 283, "n_a": 1750, "hit_b": 33, "n_b": 338},
        {"label": "假规律", "hit_a": 9, "n_a": 60, "hit_b": 10, "n_b": 192},
        {"label": "小样本", "hit_a": 2, "n_a": 5, "hit_b": 1, "n_b": 5},
    ]
    # 传实际搜索数25 → 阈值3.09，连z=3.01的"可靠"也过不了：宁可全拒也不放假规律
    good, bad = filter_reliable(cands, num_tests=25)
    assert len(good) == 0
    assert len(bad) == 3
    # 传搜索数2 → 阈值2.24，两条都显著（统计上正确：z=2.51/3.01都>2.24）
    good2, bad2 = filter_reliable(cands[:2], num_tests=2)
    assert len(good2) == 2
    # 关键对比：搜索数25 → 阈值3.09，两条全被拒（含z=3.01的"可靠"）
    # 这正是闸门的价值：搜索越多越严，宁可全拒也不误报
    good25, bad25 = filter_reliable(cands, num_tests=25)
    assert len(good25) == 0 and len(bad25) == 3


# ── JS-20261130-16：独立样本外核验（先红后绿）──────────────────────────────


def test_split_by_period_ordered_lossless_deterministic():
    rows = [{"period": p, "v": p} for p in
            (2026100, 2026003, 2026050, 2026001, 2026099, 2026030)]
    a, b = split_by_period(rows, ratio=0.7)
    a2, b2 = split_by_period(list(reversed(rows)), ratio=0.7)
    assert [r["period"] for r in a] == sorted(r["period"] for r in a)
    assert a == a2 and b == b2, "切分必须与输入顺序无关"
    assert len(a) + len(b) == len(rows), "不许丢记录"
    assert {r["period"] for r in a + b} == {r["period"] for r in rows}, "不许重复"
    assert len(a) == 4 and len(b) == 2


def test_split_by_period_handles_tuples_and_empty():
    a, b = split_by_period([(3, "c"), (1, "a"), (2, "b")], ratio=2 / 3)
    assert [x[0] for x in a] == [1, 2] and [x[0] for x in b] == [3]
    assert split_by_period([], ratio=0.7) == ([], [])


def test_oos_verify_reproduced_when_direction_holds():
    v = oos_verify(0.10, 12, 100, 5, 100)
    assert v["verdict"] == "reproduced"
    assert v["oos_diff"] > 0


def test_oos_verify_flipped_is_rejected():
    """先红后绿：只看发现段会放行，样本外方向一翻必须拦下。"""
    v = oos_verify(0.10, 5, 100, 12, 100)
    assert v["verdict"] == "flipped"
    assert v["oos_diff"] < 0


def test_oos_verify_zero_diff_not_reproduced():
    v = oos_verify(0.10, 10, 100, 10, 100)
    assert v["verdict"] == "flipped", "优势消失不许算复现"


def test_oos_verify_negative_direction_holds():
    v = oos_verify(-0.08, 4, 100, 11, 100)
    assert v["verdict"] == "reproduced", "负向规律同样按方向判定"


def test_oos_verify_insufficient_on_small_or_missing_sample():
    assert oos_verify(0.10, 3, 10, 1, 10)["verdict"] == "insufficient"
    assert oos_verify(None, 12, 100, 5, 100)["verdict"] == "insufficient"
    assert oos_verify(0.10, 0, 0, 0, 0)["verdict"] == "insufficient"


def test_bonferroni_deliberately_stays_conservative():
    """JS-20261130-16 决策：故意不换更宽松的 Holm/BH。
    开奖随机、当前 0 条通过，放宽只会放进假规律；把决策钉成测试防止以后误改。"""
    assert bonferroni_threshold(48) > 3.2
    assert bonferroni_threshold(1) < bonferroni_threshold(48)


def test_scanner_really_wires_oos_verification():
    """防止「写了函数却没接线」——项目反复踩过的坑（P1 同类）。"""
    root = os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))))
    src = open(os.path.join(root, "tools", "scan_reliable_patterns.py"),
               encoding="utf-8").read()
    assert "split_by_period(" in src, "切分函数没接上"
    assert "oos_verify(" in src, "样本外核验没接上（写了没用等于没写）"
    assert "时间切分样本外核验" in src
    assert "样本外未复现" in src
