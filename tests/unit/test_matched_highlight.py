# -*- coding: utf-8 -*-
"""「中号标色」回归（JS-20261130-12）。

用户要求："把中的号码用颜色标出来，这样看的就明显清楚"。

Treeview 无法给单元格内部分文字单独上色，所以分三层落：
  1. 主表格新增「中号」列——命中的具体号码直接挑出来（matched_text 纯函数）；
  2. 中官方奖级（prize_tier 非空）的行整行金字（win tag，只动 foreground，
     不与 crowd 系列的 background 抢维度）；
  3. 双击详情窗号码球可视化：命中的球加金圈描边 + 图例说明。

本文件钉死：计算口径、列位置、渲染接线、详情窗对齐，全都要真实可测。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))

from gui.main_window import (  # noqa: E402
    PRED_TABLE_COLUMNS, ModernTheme, matched_parts, matched_text,
)

MAIN_WINDOW = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))), "gui", "main_window.py")

SSQ_HIT = {"lot": "双色球", "nums": "01,05,18,20,27,33+07",
           "actual": "05,13,18,22,27,31+07", "reviewed": True}


def test_matched_parts_front_and_back():
    """前区、后区分开算；返回原始整数便于详情窗比对球。"""
    mf, mb = matched_parts(SSQ_HIT)
    assert mf == [5, 18, 27], "前区命中应按预测号顺序 5/18/27"
    assert mb == [7], "蓝球命中应单独返回"


def test_matched_parts_keeps_pred_order_not_draw_order():
    """按预测号顺序展示（和表格号码列一致，肉眼好对），不按开奖号顺序。"""
    p = {"lot": "双色球", "nums": "33,27,18,05,01,20+07",
         "actual": "05,13,18,22,27,31+07", "reviewed": True}
    mf, _ = matched_parts(p)
    assert mf == [27, 18, 5], "必须跟预测号顺序，不重排"


def test_unreviewed_or_no_actual_returns_empty():
    """没复盘 / 没开奖号 / 占位字符串，一律空，绝不编命中。"""
    for p in ({"lot": "双色球", "nums": "01,02", "reviewed": False,
               "actual": "01,02"},
              {"lot": "双色球", "nums": "01,02", "reviewed": True},
              {"lot": "双色球", "nums": "01,02", "reviewed": True, "actual": ""},
              {"lot": "双色球", "nums": "01,02", "reviewed": True,
               "actual": "待开奖"}):
        assert matched_parts(p) == ([], []), p


def test_3d_matched_digitwise():
    """数字型彩种按位比对：'520' 的位是 5/2/0，不是整数 520。"""
    p = {"lot": "福彩3D", "nums": "520", "actual": "05,02,00", "reviewed": True}
    mf, _ = matched_parts(p)
    assert mf == [5, 2, 0]


def test_digit_lots_match_by_position_not_set():
    """JS-20261130-13：3D/排列三/七星彩必须按位对应才算中（官方直选口径）。

    集合交集口径会把「一个位都没中」的号列成中号（254 vs 056 显示 05、
    七星彩整串都列出来），用户看到"未中奖"旁边却列一串中号，严重误导。
    """
    assert matched_parts({"lot": "福彩3D", "nums": "254",
                          "actual": "05,06,07", "reviewed": True}) == ([], [])
    assert matched_parts({"lot": "福彩3D", "nums": "255",
                          "actual": "05,06,07", "reviewed": True}) == ([], [])
    # 07,00,07 的位是 7/0/7，开奖 9/7/2 —— 位2 是 00≠07，按位一个都没中
    assert matched_parts({"lot": "排列三", "nums": "07,00,07",
                          "actual": "09,07,02", "reviewed": True}) == ([], [])
    # 位2 对上的例子：0,7,7 vs 9,7,2 → 第2位 7==7
    assert matched_parts({"lot": "排列三", "nums": "00,07,07",
                          "actual": "09,07,02", "reviewed": True}) == ([7], [])
    assert matched_parts({"lot": "排列三", "nums": "218",
                          "actual": "09,07,02", "reviewed": True}) == ([], [])
    # 七星彩：开奖 7 位（前6位+特别号），位2/位5 对上 → [3,9]；特别号 04 未中
    mf, mb = matched_parts({"lot": "七星彩", "nums": "08,03,03,03,09,09+04",
                            "actual": "01,03,08,05,09,07,07", "reviewed": True})
    assert mf == [3, 9] and mb == []
    # 一位都没中的七星彩不许再整串列出
    mf2, mb2 = matched_parts({"lot": "七星彩", "nums": "03,07,09,07,03,08+04",
                              "actual": "01,03,08,05,09,07,07", "reviewed": True})
    assert mf2 == [] and mb2 == []


def test_digit_wildcard_falls_back_to_set_dedup():
    """位数不等（复式）没有"位"的概念，退回数字交集，但必须去重保序。"""
    mf, _ = matched_parts({"lot": "福彩3D", "nums": "01,02,04,05,08",
                           "actual": "05,06,07", "reviewed": True})
    assert mf == [5]
    assert matched_parts({"lot": "福彩3D", "nums": "06,01,06",
                          "actual": "05,06,07", "reviewed": True}) == ([], [])


def test_matched_text_single_zone_no_leading_plus():
    """只有后区中时直接显示号码，不许出现开头的 +（大乐透复式曾显示 +01）。"""
    p = {"lot": "大乐透", "nums": "04,05,07,16,17,18,33+01,02",
         "actual": "01,12,24,28,32+01,08", "reviewed": True}
    assert matched_text(p) == "01"
    p2 = {"lot": "双色球", "nums": "01,05,18,20,27,33+07",
          "actual": "05,13,18,22,27,31+07", "reviewed": True}
    assert matched_text(p2) == "05 18 27+07"


def test_matched_text_format():
    assert matched_text(SSQ_HIT) == "05 18 27+07"
    p0 = {"lot": "双色球", "nums": "01,02,03,04,05,06+01",
          "actual": "07,08,09,10,11,12+02", "reviewed": True}
    assert matched_text(p0) == "-", "一个没中就老实显示 -"
    assert matched_text({"lot": "双色球", "nums": "01", "reviewed": False}) == "-"


def test_column_registered_right_after_hits():
    ids = [c[0] for c in PRED_TABLE_COLUMNS]
    assert "matched" in ids, "主表格必须有「中号」列"
    assert ids.index("matched") == ids.index("hits") + 1, "「中号」要紧跟「命中」"
    title = [t for c, t, _ in PRED_TABLE_COLUMNS if c == "matched"][0]
    assert title == "中号"
    width = [w for c, _, w in PRED_TABLE_COLUMNS if c == "matched"][0]
    assert width >= 120, "太窄会把双色球全中时的号码截断"


def test_win_tag_and_matched_wired_into_render():
    """渲染层必须真的接线：win 金字 tag、行内算中号、列值进 insert。"""
    src = open(MAIN_WINDOW, encoding="utf-8").read()
    assert "tag_configure('win'" in src, "必须注册 win 金字标签"
    assert "prize_tier" in src and "'win'" in src, "中奖行要挂 win 标签"
    assert "matched_text(p)" in src, "行渲染要算中号列"
    assert "matched," in src, "insert 的 values 必须包含中号列"


def test_detail_window_balls_get_gold_outline():
    """双击详情窗：命中的球必须金圈描边 + 图例，且信息区标题与列定义对齐。"""
    src = open(MAIN_WINDOW, encoding="utf-8").read()
    assert "matched_parts(" in src
    assert "金圈" in src, "详情窗要有图例说明金圈含义"
    # 信息区 labels 必须从 PRED_TABLE_COLUMNS 派生（顺手修历史错位：手写8个标题对不上12列）
    assert "for _c, _t, _w in PRED_TABLE_COLUMNS" in src or \
        "for _c, _t, _w in PRED_TABLE_COLUMNS]" in src or \
        "[_t for _c, _t, _w in PRED_TABLE_COLUMNS]" in src, \
        "详情窗标题必须从列定义派生，不许手写错位"


def test_qxc_fushi_highlight_is_position_aware():
    """七星彩复式（每位多候选）必须按位标中号，不能退回数字交集（JS-20261208-05）。

    位置型彩票里「号出现过但位置不对」不算中；集合口径会把别的位置的号也标成中号。
    """
    p = {"lot": "七星彩", "nums": "02/05,03/05,04,08,06/09,02+00",
         "actual": "02,03,04,05,06,02+00", "reviewed": True}
    mf, mb = matched_parts(p)
    assert mf == [2, 3, 4, 6, 2], mf
    assert mb == [0], mb


def test_qxc_wrong_position_not_marked():
    p = {"lot": "七星彩", "nums": "09,01,02,03,04,05+00",
         "actual": "01,09,02,03,04,05+00", "reviewed": True}
    mf, _mb = matched_parts(p)
    assert mf == [2, 3, 4, 5], "第 3-6 位才中；前两位是错位，不能算"


def test_win_tag_color_is_theme_semantic():
    """中奖用香槟金（强调语义），不许引入禁用色。"""
    src = open(MAIN_WINDOW, encoding="utf-8").read()
    assert "tag_configure('win', foreground=T.GOLD)" in src
    for banned in ("'#FF0000'", "'red'", "'#00FF00'", "'purple'"):
        assert banned not in src
