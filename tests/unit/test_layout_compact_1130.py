# -*- coding: utf-8 -*-
"""布局紧凑化 + 真正自适应回归（JS-20261130-14）。

用户反馈（两张截图 + 三句追问）：
  ①「空间利用调整还是不行」——底部开奖速览号码列被拉伸到横跨整个右侧、
    表格被纵向拉满后 6 行下方一大片空白；
  ②「表格间隔的空隙不用留那么大，调整到合适间距，不行换行就换行」——
    主表格 13 列全部 stretch，窗口一最大化窄列被平均撑宽，字只占一小截；
  ③「不能做成自适应吗？不懂就集思广益」「多动脑子、看相关话题、开源代码」。

外部依据（不看教程结论就动手，按开源实现那一层对齐）：
  * pandastable.adjustColumnWidths()：按列宽权重分配、设 maxcellwidth/minwidth；
  * tksheet：可展开行高列宽、单元格内换行（本轮不引入重依赖，仅借鉴思路）；
  * Tkinter <Configure> 动态列宽：绑父容器、读 event.width/winfo_width()、
    按权重重算 column(width=...)、设 minwidth，创建后手动初始化一次；
  * Label 动态折行：wraplength 随父容器宽度更新，首次给兜底值，
    幂等判断避免事件递归（绑父容器而不是标签自身）。

钉死两类判据：
  A. 数值判据——allocate_pred_column_widths() 是纯函数，可无头量化验证
     放大/缩小/极窄/还原时列宽怎么变，而不是「看着差不多」；
  B. 接线判据——自适应钩子、幂等/防递归、真实数据列、动态折行都在。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))

MAIN_WINDOW = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))), "gui", "main_window.py")

from gui.main_window import (  # noqa: E402
    PRED_TABLE_COLUMNS, STRETCH_COLS, PRED_COL_MIN, PRED_COL_WEIGHT,
    allocate_pred_column_widths,
)


def _src():
    return open(MAIN_WINDOW, encoding="utf-8").read()


# ---------------------------------------------------------------- A. 数值判据
def test_narrow_columns_are_not_stretched():
    """窄列固定贴内容，只有长内容列 stretch——不再每列都撑出大空隙。"""
    src = _src()
    assert "STRETCH_COLS" in src, "必须显式声明哪些列允许拉伸"
    ids = [c[0] for c in PRED_TABLE_COLUMNS]
    narrow = {"period", "lot", "type", "confidence", "hits", "coverage",
              "status", "crowd"}
    block = src.split("STRETCH_COLS =", 1)[1].split("}", 1)[0]
    for c in narrow:
        assert ('"%s"' % c) not in block, "窄列 %s 不该被拉伸" % c
        assert c in ids
    for c in ("nums", "matched", "date"):
        assert ('"%s"' % c) in block, "长内容列 %s 应该吃剩余宽度" % c
    assert "stretch=(col_id in STRETCH_COLS)" in src


def test_number_column_has_highest_priority():
    """快乐8 的 20 个号要装得下：号码列保底最宽、权重最高。"""
    assert PRED_COL_WEIGHT["nums"] == max(PRED_COL_WEIGHT.values())
    assert PRED_COL_MIN["nums"] == max(PRED_COL_MIN.values())


def test_narrow_columns_never_grow_no_matter_window_size():
    """窗口放大到 2400，窄列也一动不动——列间空隙的根治点。"""
    narrow = {cid: w for cid, _, w in PRED_TABLE_COLUMNS if cid not in STRETCH_COLS}
    for avail in (900, 1400, 1900, 2400):
        w = allocate_pred_column_widths(avail)
        for cid, base in narrow.items():
            assert w[cid] == base, "窄列 %s 在宽度 %d 下被撑宽" % (cid, avail)


def test_wide_window_uses_leftover_without_blowing_up_one_column():
    """宽窗口：长列把剩余宽度用起来（不留右侧空白），但不把某列撑成超大。

    JS-20261207-01：1400 已落进「内容保底优先、允许横向滚动条」分支
    （窄列 620 + 长列内容保底 786 = 1406），这是 gui/main_window.py 的设计，
    不是 bug。从 1450 起才进入「填满剩余宽度」区间。
    """
    assert sum(allocate_pred_column_widths(1400).values()) == 1406, "1400 应走内容保底分支"
    for avail in (1450, 1900, 2400):
        w = allocate_pred_column_widths(avail)
        total = sum(w.values())
        assert total <= avail, "宽窗口下列宽总和超出可用宽度 %d" % avail
        assert total >= avail - 60, "宽窗口下还剩一大截没用上（留白）"
        assert max(w.values()) < 800, "不许把某一列单独撑成 839px 那种巨列"
        assert w["nums"] == max(w[c] for c in STRETCH_COLS), "号码列优先最宽"


def test_window_shrink_never_truncates_long_numbers():
    """窗口缩小/极窄：宁可出横向滚动条，号码列也不压到看不全。"""
    for avail in (1100, 900, 600, 400):
        w = allocate_pred_column_widths(avail)
        assert w["nums"] >= PRED_COL_MIN["nums"], "号码列被压到看不全"
        for cid in STRETCH_COLS:
            assert w[cid] >= PRED_COL_MIN.get(cid, 70), "%s 被压穿保底" % cid


def test_allocation_is_deterministic_and_monotonic():
    """同一宽度结果稳定（幂等前提）；窗口变宽时长列只增不减、窄列恒定。"""
    a = allocate_pred_column_widths(1400)
    assert a == allocate_pred_column_widths(1400), "同宽度必须同结果，否则会抖动"
    b = allocate_pred_column_widths(1900)
    for cid in STRETCH_COLS:
        assert b[cid] >= a[cid], "%s 随窗口变宽反而变窄" % cid
    for cid, _, base in PRED_TABLE_COLUMNS:
        if cid not in STRETCH_COLS:
            assert a[cid] == b[cid] == base


# ---------------------------------------------------------------- B. 接线判据
def test_auto_resize_is_wired_to_configure_and_idempotent():
    """自适应不是写死列宽：绑窗口变化 + 首次初始化 + 幂等防递归。"""
    src = _src()
    assert "def _auto_resize_pred_columns" in src, "动态重算方法必须真的存在"
    assert "tree_box.bind('<Configure>', self._auto_resize_pred_columns)" in src
    assert "self.root.after(80, self._auto_resize_pred_columns)" in src, "首次布局后算一次"
    assert "allocate_pred_column_widths(avail)" in src, "列宽由纯函数算，不拍脑袋写死"
    assert "_pred_col_widths" in src and "_resizing_pred_cols" in src, "幂等/防递归"
    assert "winfo_width()" in src, "读真实可用宽度"


def test_rowheight_is_compact():
    """行距压紧到合适值，消除行间多余空隙。"""
    src = _src()
    assert "rowheight" in src and "configure('Treeview', rowheight=" in src


def test_draw_overview_has_four_columns_and_fits_six_rows():
    """速览表：4 列真实数据 + 高度按容器自适应填满（JS-20261201-03）。

    旧断言钉死 height=6 / expand=False（每彩种只显示最新1期），用户截图反馈
    "系统日志旁边空缺很多"——表格下方空一大片。新设计：表格 expand=True 填满，
    每彩种显示最近 N 期（N 由 draw_rows_for_height 按容器高度算），空白变真实数据。
    """
    src = _src()
    assert '("draw_date", "开奖日期"' in src, "补一列真实开奖日期"
    assert "pack(fill=tk.BOTH, expand=True)" in src, "表格填满右侧高度，不留空白"
    assert "draw_rows_for_height" in src, "每彩种期数按容器高度算，纯函数可测"
    assert 'latest.get("time"' in src, "日期必须来自真实开奖数据，不编"
    block = src[src.index("def _refresh_draw_overview"):src.index("def _update_draw_info")]
    assert "nums, draw_date" in block, "4 列必须填 4 个值，别再只给 3 个留空列"
    assert "_draw_per_lot" in block, "按高度算出的期数必须真用在填充上"


def test_draw_overview_fills_right_side_with_real_info():
    """表格下方空白变成真实信息行（今日开奖彩种/避撞注数/联动提示）。"""
    src = _src()
    assert "get_today_lots()" in src
    assert "load_tickets" in src, "避撞注数来自真实留存，不是摆设数字"
    assert "双击" in src and "筛" in src


def test_draw_info_wraplength_follows_container():
    """信息行折行宽度随窗口变化，不是 760 写死；幂等防事件递归。"""
    src = _src()
    assert "def _auto_wrap_draw_info" in src
    # JS-20261201-03：Configure 改绑统一回调，里面既算折行宽度也算表格行数
    assert "host.bind('<Configure>', self._on_draw_host_configure)" in src
    assert "self._auto_wrap_draw_info(event)" in src, "统一回调内仍要更新折行"
    assert "configure(wraplength=wrap)" in src, "折行宽度动态更新"
    assert "_draw_info_wrap" in src, "幂等判断，防 Configure 递归"
    assert "def _update_draw_info" in src


def test_log_listbox_eats_remaining_height():
    """左侧日志吃剩余高度，不再在底部留白。"""
    src = _src()
    assert "self.lb.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)" in src


def test_top_rows_use_horizontal_space():
    """JS-20261201-06：顶部两行的横向空白必须被利用，不许只挤一侧。"""
    src = _src()
    # 按钮行的概览容器必须 expand 吃满剩余宽度（原来只贴右边缘）
    assert "self._overview_host.pack(side=tk.RIGHT, fill=tk.BOTH, expand=True)" in src
    # 概览卡在 strip 内均匀铺开（expand=True + fill=Y）
    assert "card.pack(side=tk.LEFT, padx=6, ipadx=10, expand=True, fill=tk.Y)" in src
    # 筛选栏右侧必须有结果统计，填掉左边控件之外的空白
    assert "_pred_result_label" in src
    assert "self._pred_result_label.pack(side=tk.RIGHT" in src
    block = src[src.index("rows, total, pages, empty_reason, error"):src.index("for idx, p in enumerate(rows):")]
    assert "_pred_result_label" in block and "total" in block, "统计必须用真实查询总数，不能写死"
