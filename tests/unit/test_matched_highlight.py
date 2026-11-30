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


def test_win_tag_color_is_theme_semantic():
    """中奖用香槟金（强调语义），不许引入禁用色。"""
    src = open(MAIN_WINDOW, encoding="utf-8").read()
    assert "tag_configure('win', foreground=T.GOLD)" in src
    for banned in ("'#FF0000'", "'red'", "'#00FF00'", "'purple'"):
        assert banned not in src
