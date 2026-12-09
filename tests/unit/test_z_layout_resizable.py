# -*- coding: utf-8 -*-
"""布局可伸缩：分隔条 + 日志区/避撞栏一键收起（JS-20261209-08）。"""
import io
import os

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MAIN = os.path.join(ROOT, "gui", "main_window.py")


def test_main_area_uses_draggable_paned():
    src = io.open(MAIN, encoding="utf-8").read()
    assert "ttk.PanedWindow(self.root, orient=tk.VERTICAL)" in src
    assert "self._main_paned.add(table_frame, weight=3)" in src
    assert "self._main_paned.add(self._bottom_frame, weight=2)" in src
    # 表格要能随分隔条长高，不能还是固定 12 行
    assert "tree_box.grid_rowconfigure(0, weight=1)" in src


def test_collapse_toggles_exist():
    src = io.open(MAIN, encoding="utf-8").read()
    for token in ("_toggle_bottom_panel", "_toggle_crowd_bar",
                  "layout_menu.add_command", "布局 ▾",
                  "self._main_paned.forget(self._bottom_frame)",
                  "bar.grid_remove()"):
        assert token in src, "缺少伸缩/收起接线：%s" % token


def test_pager_max_button_uses_paned_not_fixed_height():
    """分页栏「放大表格」必须走分隔条，不能再写死 26 行/只藏日志。"""
    src = io.open(MAIN, encoding="utf-8").read()
    assert "_table_expand_btn" in src
    assert "⤢ 放大表格" in src
    assert "self.tree.configure(height=26)" not in src, "旧写法会和分隔条打架"
    assert "self._log_frame.pack_forget()" not in src, "不能只藏日志列"
