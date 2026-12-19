# -*- coding: utf-8 -*-
"""gui.main_window.build_hit_stats_text 单测（JS-20261106-01）。

纯函数可测：无需 tkinter 环境即可验证命中率面板文本的生成，
重点是「全部彩种都显示、不再因 [:4] 截断漏掉大乐透等」。
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))

from gui.main_window import build_hit_stats_text, determine_hit_type  # noqa: E402


def test_empty_reviewed_shows_placeholder():
    text = build_hit_stats_text([])
    assert "暂无复盘数据" in text


def test_all_seven_lots_shown_not_truncated():
    """构造覆盖全部 7 个彩种、各含命中/未命中的已复盘记录，验证均无遗漏。"""
    lots = ["福彩3D", "排列三", "快乐8", "双色球", "七乐彩", "大乐透", "七星彩"]
    reviewed = []
    for lot in lots:
        reviewed.append({"lot": lot, "hits": 1})  # 命中
        reviewed.append({"lot": lot, "hits": 0})  # 未命中
    text = build_hit_stats_text(reviewed)
    assert "【玩法】" in text
    # JS-20261130-01：这些记录没有 prize_tier key，不进真实率分母（防旧数据冒充），
    # 但辅助沾边率里必须按彩种全部出现，不许再截断。
    for lot in ("大乐透", "七乐彩", "七星彩", "双色球", "快乐8"):
        assert lot in text, f"{lot} 应出现在面板（辅助沾边率里也要有）"


def test_truncation_regression_ten_lots():
    """回归：即便某彩种复盘数很少，也必须出现（不再被旧 [:4] 截掉）。"""
    reviewed = [{"lot": f"彩种{i}", "hits": 1} for i in range(10)]
    text = build_hit_stats_text(reviewed)
    for i in range(10):
        assert f"彩种{i}" in text, f"彩种{i} 不应被截断（须出现在需补字段列表）"


def test_rate_matches_data():
    """命中率数值应与输入一致（大乐透 2 中 1 未中 = 约 66%）。"""
    reviewed = [
        {"lot": "大乐透", "hits": 1},
        {"lot": "大乐透", "hits": 1},
        {"lot": "大乐透", "hits": 0},
    ]
    text = build_hit_stats_text(reviewed)
    # 大乐透无奖级字段，主口径不硬算；辅助沾边率仍应准确 2/3=67%
    assert "大乐透沾边 67%" in text


def test_direct_rate_scoped_to_direct_type():
    """JS-20261106-02 回归：直选命中率只统计直选类预测，组选类预测不污染分母。

    构造：福彩3D 直选类 2 条（1 中直选 / 1 未中）+ 福彩3D 组选类 2 条（均中组选）
    + 排列三 直选类 1 条（未中）。直选类已评 = 3（2 福彩3D + 1 排列三），中直选 1，
    直选命中率 = 1/3 = 33.3%；若组选类被错误计入分母，则 1/5 = 20%，据此判定排除生效。
    """
    reviewed = [
        {"lot": "福彩3D", "type": "直选", "hit_type": "直选", "hits": 3},
        {"lot": "福彩3D", "type": "直选", "hit_type": "未中", "hits": 0},
        {"lot": "福彩3D", "type": "组六", "hit_type": "组选", "hits": 3},
        {"lot": "福彩3D", "type": "组三", "hit_type": "组选", "hits": 3},
        {"lot": "排列三", "type": "直选", "hit_type": "未中", "hits": 0},
    ]
    text = build_hit_stats_text(reviewed)
    # 新口径按彩种+玩法拆分：福彩3D直选1/2=50%、排列三直选0/1=0%，不再混算1/3
    assert "福彩3D·直选 50.0% (1/2)" in text
    assert "排列三·直选 0.0% (0/1)" in text


def test_direct_rate_empty_when_no_direct_type():
    """没有直选类预测时显示"暂无直选数据"，而非虚 0（JS-20261106-02）。"""
    reviewed = [
        {"lot": "福彩3D", "type": "组六", "hit_type": "组选", "hits": 3},
        {"lot": "双色球", "hits": 1},
    ]
    text = build_hit_stats_text(reviewed)
    assert "·直选" not in text.split("【辅助")[0]


# ==================== determine_hit_type（JS-20261106-03 按预测类型分判） ====================
def test_determine_hit_type_direct_exact_match():
    """直选类 + 位置精确匹配(pn==ac) => 直选。"""
    assert determine_hit_type("福彩3D", "直选", "0,5,4", "0,5,4", 3) == "直选"
    assert determine_hit_type("排列三", "直选推荐", "1,2,3", "1,2,3", 3) == "直选"


def test_determine_hit_type_direct_wrong_order_is_not_group():
    """JS-20261106-03 关键回归：直选类 + 三码全中但顺序错(pn!=ac, hits>=3) => 未中，绝不标组选。"""
    # 这是此前被误标为"组选"的隐患：直选注顺序错即未中。
    assert determine_hit_type("福彩3D", "直选", "0,5,4", "4,5,0", 3) == "未中"
    assert determine_hit_type("排列三", "直选推荐", "1,2,3", "3,2,1", 3) == "未中"


def test_determine_hit_type_direct_no_match():
    """直选类 + 三码未全中 => 未中。"""
    assert determine_hit_type("福彩3D", "直选", "0,5,4", "0,5,9", 2) == "未中"


def test_determine_hit_type_group_hit():
    """组选类（组六/组三/组六复式等）+ 三码多重集全中(hits>=3) => 组选（即便位置错）。"""
    assert determine_hit_type("福彩3D", "组六", "0,5,4", "4,5,0", 3) == "组选"
    assert determine_hit_type("排列三", "组三", "1,2,2", "2,2,1", 3) == "组选"
    # 精确位置匹配对组选类同样是组选命中
    assert determine_hit_type("福彩3D", "组六复式(5码)", "0,5,4", "0,5,4", 3) == "组选"


def test_determine_hit_type_group_miss():
    """组选类 + 三码未全中 => 未中。"""
    assert determine_hit_type("福彩3D", "组六", "0,5,4", "0,5,9", 2) == "未中"


def test_determine_hit_type_padding_and_strict_direct():
    """JS-20261219-01：347 对 03,04,07 位置全中应判直选；841 对 01,04,08 顺序错应未中。"""
    assert determine_hit_type("福彩3D", "直选", "347", "03,04,07", 3) == "直选"
    assert determine_hit_type("排列三", "直选", "841", "01,04,08", 1) == "未中"
    assert determine_hit_type("福彩3D", "直选推荐", "347", "03,04,07", 3) == "直选"
    # 未知/缺失类型保守按直选口径
    assert determine_hit_type("福彩3D", "", "347", "03,04,07", 3) == "直选"
    assert determine_hit_type("福彩3D", "未知玩法", "347", "03,04,07", 3) == "直选"
    assert determine_hit_type("福彩3D", "未知玩法", "841", "01,04,08", 3) == "未中"


def test_determine_hit_type_other_lottery_by_hits():
    """其他彩种（多球种）：任意奖级命中(hits>0)近似组选，否则未中。"""
    assert determine_hit_type("双色球", "复式", "01,02,03", "01,02,09", 2) == "组选"
    assert determine_hit_type("大乐透", "单注", "01,02,03,04,05", "09,08,07,06,05", 1) == "组选"
    assert determine_hit_type("快乐8", "选五", "01,02,03,04,05", "11,12,13,14,15", 0) == "未中"


# ==================== 按玩法真实中奖率（JS-20261123-04） ====================
def test_playtype_stats_splits_group_and_direct():
    """组六/组三按三码全中、直选按位置全中，分别统计，不再混成沾边率。"""
    from gui.main_window import build_playtype_hit_stats
    reviewed = [
        {"lot": "福彩3D", "type": "组六", "hit_type": "组选", "hits": 3},
        {"lot": "福彩3D", "type": "组六", "hit_type": "未中", "hits": 1},
        {"lot": "福彩3D", "type": "直选", "hit_type": "直选", "hits": 3},
        {"lot": "福彩3D", "type": "直选", "hit_type": "未中", "hits": 2},
        {"lot": "双色球", "type": "单注", "hits": 2},  # 非3D不硬算
    ]
    rows = {r[0]: r for r in build_playtype_hit_stats(reviewed)}
    assert rows["福彩3D·组选"][1:4] == (1, 2, 50.0)
    assert rows["福彩3D·直选"][1:4] == (1, 2, 50.0)
    assert "双色球" not in str(list(rows))


def test_playtype_stats_handles_group6_compound():
    """组六复式(5码)也算组选类，不能漏掉。"""
    from gui.main_window import build_playtype_hit_stats
    reviewed = [
        {"lot": "排列三", "type": "组六复式(5码)", "hit_type": "组选", "hits": 3},
        {"lot": "排列三", "type": "组三", "hit_type": "未中", "hits": 2},
    ]
    rows = build_playtype_hit_stats(reviewed)
    assert len(rows) == 1
    assert rows[0][0] == "排列三·组选"
    assert rows[0][3] == 50.0


def test_stats_text_declares_caliber():
    """面板必须声明'沾边率非中奖率'，否则误导用户。"""
    from gui.main_window import build_hit_stats_text
    text = build_hit_stats_text([{"lot": "福彩3D", "hits": 1}])
    assert "沾边率" in text and ("非中奖" in text or "勿当成绩" in text)


def test_playtype_stats_text_empty_when_no_3d():
    from gui.main_window import build_playtype_stats_text
    assert build_playtype_stats_text([{"lot": "双色球", "hits": 1}]) == ""


# ==================== 所有彩种真实中奖率（JS-20261130-01） ====================
def test_prize_tier_counts_as_real_win_for_all_lots():
    """JS-20261130-01：复盘数据已有官方奖级字段(prize_tier)，
    非空=中奖、空=未中，真实率必须覆盖全部彩种，不再说"需补奖级字段"。"""
    from gui.main_window import build_lot_prize_stats
    reviewed = [
        {"lot": "双色球", "prize_tier": "六等奖"},
        {"lot": "双色球", "prize_tier": ""},
        {"lot": "快乐8", "prize_tier": "选十中五"},
        {"lot": "快乐8", "prize_tier": ""},
        {"lot": "快乐8", "prize_tier": ""},
        {"lot": "七星彩", "prize_tier": ""},  # 全未中 → 0.0% 而非"暂无"
    ]
    rows = {r[0]: r for r in build_lot_prize_stats(reviewed)}
    assert rows["双色球·中奖"][1:4] == (1, 2, 50.0)
    assert rows["快乐8·中奖"][1:4] == (1, 3, 33.3)
    assert rows["七星彩·中奖"][1:4] == (0, 1, 0.0)


def test_no_prize_key_is_not_counted_denominator():
    """没有 prize_tier 这个 key 的历史记录不进真实率分母（防旧数据冒充"未中奖"）。"""
    from gui.main_window import build_lot_prize_stats
    rows = build_lot_prize_stats([
        {"lot": "双色球", "prize_tier": "五等奖"},
        {"lot": "双色球", "prize_tier": ""},
        {"lot": "双色球", "hits": 3},  # 无 key，不判
    ])
    assert rows[0][2] == 2, "分母只算有奖级判定的 2 条"


def test_expected_hits_3d_direct_matches_multiset_baseline():
    """JS-20261219-01：三位数字票（单注/直选/直选推荐）随机命中期望同为 0.9，
    原直选 0.3 是旧解析 bug 拟合出来的假基线；同时锁定无逗号三位串命中。"""
    from config.expected_hits import PLAY_EXPECTED
    from utils.number_utils import count_match
    for lot in ("福彩3D", "排列三"):
        for t in ("单注", "直选", "直选推荐"):
            assert PLAY_EXPECTED[(lot, t)] == 0.9
    assert count_match("福彩3D", "347", "03,04,07")[0] == 3
    assert count_match("排列三", "841", "01,04,08")[0] == 3


def test_stats_text_shows_real_rate_not_missing_field():
    """面板主行必须显示各彩种真实中奖率，不再出现"需补奖级字段"。"""
    from gui.main_window import build_hit_stats_text
    text = build_hit_stats_text([
        {"lot": "双色球", "prize_tier": "六等奖"},
        {"lot": "双色球", "prize_tier": ""},
        {"lot": "福彩3D", "type": "组六", "hit_type": "组选", "hits": 3},
    ])
    assert "需补奖级字段" not in text, "奖级字段已存在，不能再骗用户说没数据"
    assert "【彩种】" in text and "双色球 50.0%(1/2)" in text
    assert "【辅助·勿当成绩】" in text, "沾边率仍须标注非成绩"
