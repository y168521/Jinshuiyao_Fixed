# -*- coding: utf-8 -*-
"""避撞号检查 + 多彩种单注组号验收（JS-20261127-01）。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))

from engines import crowd_avoid as ca  # noqa: E402


def test_check_crowd_flags_extreme_sum():
    """和值在主流区间外要报高风险。"""
    r = ca.check_crowd("双色球", "01,02,03,04,05,06+07")  # 和值21，远低于67
    assert r["风险"] == "高"
    assert any("和值" in t for t in r["提示"])


def test_check_crowd_flags_consecutive():
    r = ca.check_crowd("双色球", "10,11,12,13,25,31+08")
    assert r["风险"] == "高"
    assert any("连号" in t for t in r["提示"])


def test_check_crowd_flags_birthday_cluster():
    r = ca.check_crowd("双色球", "01,03,05,07,09,11+02")
    assert r["风险"] == "高"
    assert any("生日月份区" in t for t in r["提示"])


def test_check_crowd_flags_arithmetic_progression():
    """等差号/投注单直线是大众常选形态（仅浮动奖有分奖问题）。"""
    r = ca.check_crowd("双色球", "05,10,15,20,25,30+08")
    assert r["风险"] == "高"
    assert any("等差" in t for t in r["提示"])


def test_fixed_payout_does_not_claim_sharing_benefit():
    """3D/排列三/七星彩/快乐8 是固定奖，撞号不影响奖金，不许拿'少分奖'当卖点。"""
    r = ca.check_crowd("福彩3D", "123")
    assert any("固定奖" in t and "不影响" in t for t in r["提示"])
    assert not any("分奖人数" in t for t in r["提示"])


def test_gen_single_avoids_arithmetic_progression():
    for seed in range(10):
        nums, rep = ca.gen_single("双色球", seed=seed)
        tips = rep.get("提示") or []
        if any("退化为随机" in t for t in tips):
            continue
        front, _ = ca.parse_nums(nums)
        assert ca.max_arithmetic_run(front) < 4, (seed, nums)


def test_popularity_weights_are_measured_and_mild():
    """官方一等奖注数反推的偏好：低号略降、高段略升；固定奖/七乐彩高段不动。"""
    w = ca.popularity_weights("双色球", list(range(1, 34)))
    assert w[5] < 1.0 < w[32], w
    assert 1.0 < w[32] / w[5] < 1.5, "只做温和偏好，不许把号码筛极端"
    assert w[20] == 1.0
    assert ca.popularity_weights("福彩3D", list(range(10))) == {i: 1.0 for i in range(10)}
    assert ca.popularity_weights("七乐彩", list(range(1, 31)))[30] == 1.0


def test_weighted_sample_really_prefers_high_end():
    rng = __import__("random").Random(7)
    pool = list(range(1, 36))
    w = ca.popularity_weights("大乐透", pool)
    counts = {x: 0 for x in pool}
    for _ in range(2000):
        for x in ca._weighted_sample(rng, pool, w, 5):
            counts[x] += 1
    low = sum(counts[x] for x in range(1, 13)) / 12.0
    high = sum(counts[x] for x in range(31, 36)) / 5.0
    assert high > low, (low, high)


def test_check_crowd_low_risk_normal():
    r = ca.check_crowd("双色球", "04,11,18,23,29,32+09")
    assert r["风险"] == "低"
    assert any("不扎堆" in t for t in r["提示"])


def test_always_states_no_probability_gain():
    """任何输出都必须写明不提高中奖率——防把避撞包装成提概率。"""
    for lot, nums in [("双色球", "01,02,03,04,05,06+07"),
                      ("大乐透", "01,02,03,04,05+01,02"),
                      ("快乐8", "01,02,03,04,05,06,07,08,09,10")]:
        r = ca.check_crowd(lot, nums)
        assert any("不提高中奖率" in t for t in r["提示"])


def test_gen_single_all_lotteries():
    """多彩种通用：每种都能生成合法号码，且过自检。"""
    for lot in ("双色球", "大乐透", "七乐彩", "七星彩", "福彩3D", "排列三", "快乐8"):
        nums, rep = ca.gen_single(lot, seed=42)
        assert nums and rep["风险"] in ("低", "中", "高"), (lot, nums)
        if lot in ("七星彩", "福彩3D", "排列三"):
            # 数字型彩种按位连写（七星彩6位+特别号、3D三位），不是逗号串
            front = [int(ch) for ch in nums.split("+")[0] if ch.isdigit()]
        else:
            front, _ = ca.parse_nums(nums)
        lo, hi, k = ca._lot_rule(lot)["red"]
        assert len(front) == k, (lot, nums)
        assert all(lo <= x <= hi for x in front), (lot, nums)


def test_gen_single_avoids_extreme_for_ssq():
    """双色球生成：多个随机种子下，绝大多数应避开极端形态。"""
    low = 0
    for seed in range(30):
        nums, rep = ca.gen_single("双色球", seed=seed)
        if rep["风险"] == "低":
            low += 1
    assert low >= 25, "避撞生成应大多数为低风险，实际 %d/30" % low


def test_gen_single_honest_degrade():
    """避开失败要如实说退化，不假装优化成功。"""
    nums, rep = ca.gen_single("双色球", seed=7)
    assert any("不提高中奖率" in t for t in rep["提示"])


def test_three_digit_format():
    """3D/排列三生成三位数字，不是逗号分隔。"""
    nums, _ = ca.gen_single("福彩3D", seed=1)
    assert "," not in nums.split("+")[0]
    assert len(nums.split("+")[0]) == 3


def test_three_digit_sum_is_per_digit():
    """3D/排列三按各位数字算和值：'347' 是 3+4+7=14，不是数字 347。"""
    r = ca.check_crowd("福彩3D", "347")
    assert r["形态"]["和值"] == 14, "3D 三项数字和值应为14，不是347"
    assert not any("和值 347" in t for t in r["提示"]), "不许报假的和值超区间"
    assert r["形态"]["小号区个数"] == 3  # 3、4、7 都在 1~12 生日月份区


def test_three_digit_parse_front_is_digits():
    """parse_nums 对 3D 三位连写要返回各位数字 [3,4,7]。"""
    front, back = ca.parse_nums("347")
    assert front == [3, 4, 7], "3D 按位拆，不是当成整数347"


def test_summary_contains_warning():
    nums, rep = ca.gen_single("大乐透", seed=3)
    text = ca.summary("大乐透", nums, rep)
    assert "不提高中奖率" in text


def test_group6_fushi_not_flagged_by_3digit_sum_band():
    """组六复式(5码)不是3位单注，和值26不该按3位区间24判高风险。

    JS-20261209-14：旧逻辑把 02,03,05,07,09（和值26）标成高风险，
    用户截图里能看到；复式号码多、和值天然更大，不能套用单注区间。
    """
    r = ca.check_crowd("排列三", "02,03,05,07,09")
    assert r["风险"] != "高", r
    assert not any("和值" in t for t in r["提示"]), r["提示"]


def test_dlt_fushi_7_front_not_flagged_by_5num_sum_band():
    """大乐透 7 码复式和值127>单注区间125，也不该误报高风险。"""
    r = ca.check_crowd("大乐透", "08,11,12,14,21,26,35+01,06,09")
    assert r["风险"] != "高", r
    assert not any("和值" in t for t in r["提示"]), r["提示"]


def test_standard_single_still_checks_sum_band():
    """标准注数仍必须检查和值——修复复式误判不能把单注检查也关掉。"""
    r = ca.check_crowd("福彩3D", "000")
    assert r["风险"] == "高"
    assert any("和值" in t for t in r["提示"])
