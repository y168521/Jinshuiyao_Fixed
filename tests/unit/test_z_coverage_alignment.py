# -*- coding: utf-8 -*-
"""覆盖率与中号口径一致性回归（JS-20261201-04）。

用户截图发现：同一行"覆盖率33%但中号是-"、"覆盖率0%却显示03"，
两列口径不一致。根因：coverage 读历史存的集合交集值，中号按位现算。
本测试钉死：覆盖度列必须与中号同源同口径。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))

from gui.main_window import coverage_display, matched_text  # noqa: E402


def _p(lot, nums, actual, reviewed=True, coverage=None):
    return {"lot": lot, "nums": nums, "actual": actual,
            "reviewed": reviewed, "coverage": coverage}


def test_digit_lot_set_hit_but_no_position_hit_coverage_zero():
    """福彩3D 预测00,02,02 开奖02,07,05：集合沾02但按位一个没中 → 覆盖0%、中号-。"""
    p = _p("福彩3D", "00,02,02", "02,07,05", coverage=0.333)
    assert matched_text(p) == "-"
    assert coverage_display(p) == 0.0, "旧数据 coverage=0.333 是误导，必须按位重算"


def test_digit_lot_position_hit_coverage_matches_matched():
    """按位中1个 → 覆盖1/3、中号列有那个号，两列一致。

    JS-20261210-02：「测试假设可证明错误」——本用例原断言 `02 07 05`，
    建立在「3D 每位补零」的旧显示口径上。3D/排列三 每位就是 0-9 一个数字，
    补零会读成 6 个号（用户明确要求去补零），故期望改为 `2 7 5`；
    比对逻辑（按位、覆盖率）一字未动。
    """
    p = _p("福彩3D", "02,07,05", "02,07,05", coverage=0.999)
    assert matched_text(p) == "2 7 5"
    assert abs(coverage_display(p) - 1.0) < 1e-6


def test_non_digit_lot_uses_intersection_same_as_matched():
    """双色球：前区交集+后区交集 / 开奖号总数，与中号同源。"""
    p = _p("双色球", "01,02,03,04,05,06+07", "01,09,03,04,11,12+13")
    assert matched_text(p) == "01 03 04"
    # 开奖 6+1=7 个号，中3个 → 3/7
    assert abs(coverage_display(p) - 3.0 / 7) < 1e-6


def test_unreviewed_or_no_actual_returns_none():
    assert coverage_display(_p("福彩3D", "001", "", reviewed=False)) is None
    assert coverage_display(_p("福彩3D", "001", "")) is None


def test_wired_into_main_table_render():
    """必须真接到主表格渲染，写了函数没接线等于没做。"""
    src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__)))), "gui", "main_window.py"), encoding="utf-8").read()
    assert "coverage_display(p)" in src, "覆盖度列必须调用 coverage_display，不能读历史 coverage"


def test_auto_refresh_wired_and_no_regenerate():
    """JS-20261201-03：定时自动刷新必须真接线，且避撞面板只读库不重新生成。"""
    root = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__)))), "gui", "main_window.py")
    src = open(root, encoding="utf-8").read()
    assert "def _auto_refresh_all" in src, "自动刷新方法必须存在"
    assert "self.root.after(60000, self._auto_refresh_all)" in src, "必须真启动循环，写了不调用等于没做"
    assert "_data_fingerprint" in src, "指纹判据：数据没变不重绘"
    assert "def _refresh_crowd_from_store" in src, "避撞面板从库读"
    # 关键铁律：自动刷新路径里绝不能调 gen_single/重新生成号码
    block = src[src.index("def _auto_refresh_all"):src.index("def _auto_fill_today_crowd")]
    assert "gen_single" not in block, "自动刷新不许重新生成避撞号，否则污染库"
    assert "build_today_crowd_rows" not in block, "同上：只读库，不重新组号"


def test_overview_no_nameerror_and_degrades_per_card():
    """概览卡：必须有 T=ModernTheme（否则 NameError 全变省略号），异常逐卡降级。"""
    root = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__)))), "gui", "main_window.py")
    src = open(root, encoding="utf-8").read()
    block = src[src.index("def _refresh_overview"):src.index("# JS-20261201-03 定时自动刷新")]
    assert "T = ModernTheme" in block, "漏了这行会 NameError，四张卡全变'…'（用户截图实证）"
    assert "逐卡降级" in block or "logger.warning" in block, "异常不许静默全打省略号"
