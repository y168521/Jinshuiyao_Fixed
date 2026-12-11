# -*- coding: utf-8 -*-
"""避撞单注「大跳空」形态回归（JS-20261130-11）。

用户反馈：一注 02,20,22... 觉得 2 直接跳到 20 太怪，怀疑是 BUG。
数据核验（tools/verify_crowd_gap.py）：这种大跳空历史约 1%，但纯随机模拟
比例几乎一样 → 开奖本来随机，不是 BUG，也不代表这种号更不会中。

本测试钉死四件事：
  1. 形态如实算出来（最大跳空 / 首尾跨度），别藏着；
  2. 出现极端大跳空时，说明必须诚实：正常随机、不影响中奖机会、不升风险；
  3. 生成时把最扎眼的那约 10% 形态温和重抽，但不许让号码变雷同；
  4. 普通注的提示文字一个字都不许改（不触碰用户已用惯的界面）。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))

from engines import crowd_avoid as ca  # noqa: E402

# JS-20261211-03：原样例 02,20,22,24,26,30 里 20/22/24/26 本身是 4 连等差，
# 现在等差号会独立判高风险（大众常选），会掩盖"只由大跳空判定"的测试意图。
# 换成同样最大跳空 18、首尾跨度 28，但不含 4 连等差的形态。
EXTREME = "02,20,22,25,28,30+09"   # 首跳空 18，正是用户看到的那类
NORMAL = "04,11,18,23,29,32+09"    # 普通注，历史常见形态


def test_shape_reports_gap_and_span():
    """形态必须如实报出空档，不能装作没看见。"""
    r = ca.check_crowd("双色球", EXTREME)
    assert r["形态"]["最大跳空"] == 18, "2→20 的最大跳空应如实报 18"
    assert r["形态"]["首尾跨度"] == 28


def test_extreme_gap_note_is_honest_and_does_not_raise_risk():
    """大跳空只是观感，不许暗中抬高撞号风险、不许包装成概率结论。"""
    r = ca.check_crowd("双色球", EXTREME)
    txt = "".join(r["提示"])
    assert "正常随机" in txt and "不影响中奖机会" in txt
    assert r["风险"] == "低", "不许因为看着特别就标高风险（那会误导）"
    assert any("不提高中奖率" in t for t in r["提示"]), "免责声明必须保留"
    for bad in ("更可能中", "中奖率提高", "更不会中", "不建议选", "更容易中"):
        assert bad not in txt, "不许把观感包装成概率结论：%s" % bad


def test_normal_ticket_text_unchanged():
    """普通注提示逐字不变——不触碰用户已用惯的界面文案。"""
    r = ca.check_crowd("双色球", NORMAL)
    assert r["提示"] == ["形态不扎堆，撞号风险较低", ca.CROWD_NOTE]


def test_gap_limit_is_data_driven_not_guess():
    """阈值必须来自历史分位，且只对选号型生效，不误伤数字型/快乐8。"""
    limit = getattr(ca, "GAP_LIMIT", None)
    assert limit, "必须有一张来自历史 90 分位的容忍上限表"
    assert set(limit) == {"双色球", "大乐透", "七乐彩"}, \
        "只对选号型生效；3D/排列三/七星彩/快乐8 不套用"
    assert limit == {"双色球": 15, "大乐透": 18, "七乐彩": 13}


def _maxgap_of(nums, lot):
    front, _ = ca.parse_nums(nums, lot)
    return ca.max_gap(sorted(front))


def test_gen_single_avoids_most_extreme_gaps():
    """改之前大乐透约 10% 会撞上极端空档，改后应基本看不到。"""
    for lot in ("双色球", "大乐透", "七乐彩"):
        limit = ca.GAP_LIMIT[lot]
        bad = 0
        for seed in range(600):
            nums, _ = ca.gen_single(lot, seed=90000 + seed)
            if _maxgap_of(nums, lot) >= limit:
                bad += 1
        assert bad <= 3, "%s 仍有 %d/600 注极端空档，顺眼处理没生效" % (lot, bad)


def test_gen_single_still_varied():
    """顺眼处理不许把号码筛成千篇一律（用户之前担心过雷同）。"""
    seen = set()
    for seed in range(400):
        nums, _ = ca.gen_single("大乐透", seed=70000 + seed)
        seen.add(nums)
    assert len(seen) >= 390, "号码多样性被明显压缩：仅 %d/400 种" % len(seen)


def test_digit_and_kl8_not_touched():
    """数字型与快乐8 沿用原逻辑，不套用大跳空约束。"""
    for lot in ("福彩3D", "排列三", "七星彩", "快乐8"):
        assert lot not in ca.GAP_LIMIT
        nums, rep = ca.gen_single(lot, seed=11)
        assert nums and rep["风险"] in ("低", "中", "高")


def test_crowd_ticket_store_keeps_shape_for_future_learning(monkeypatch, tmp_path):
    """避撞单注入库时顺带留形态，给将来「预测组 vs 避撞组」对照学习当地基。

    这里曾出过静默失败（返回成功、文件却没写），所以必须回读磁盘复核。
    """
    from utils import crowd_ticket_store as store
    monkeypatch.setattr(store, "STORE", str(tmp_path / "crowd_tickets.json"))
    nums, rep = ca.gen_single("双色球", seed=2026)
    rows = [{"彩种": "双色球", "号码": nums,
             "风险": rep["风险"], "报告": rep}]
    added = store.add_tickets(rows, {"双色球": "2026136"}, "2026-11-30")
    assert added and "shape" in added[0]
    assert "最大跳空" in added[0]["shape"] and "首尾跨度" in added[0]["shape"]
    on_disk = store.load_tickets()
    assert len(on_disk) == 1 and on_disk[0]["shape"] == added[0]["shape"], \
        "形态必须真落盘，不能只留在内存里"
