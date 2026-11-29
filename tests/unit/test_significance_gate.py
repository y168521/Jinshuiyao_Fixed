# -*- coding: utf-8 -*-
"""显著性闸门单测（JS-20261130-07）——防AI学假规律。"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))
from utils.significance_gate import (  # noqa: E402
    wilson_interval, two_proportion_z, bonferroni_threshold,
    evaluate, filter_reliable)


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
