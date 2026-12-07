# -*- coding: utf-8 -*-
"""GUI 美化验收（JS-20261127-03）：按开源 data-dense 实践的约束，防退化。"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

from gui import main_window as mw  # noqa: E402
from tests.unit._tk_safe import tk_root_or_skip  # noqa: E402


def test_row_height_is_readable():
    """行高必须 ≥30（原26太挤，data-dense 实践建议28~32）。"""
    src = open(os.path.join(ROOT, "gui", "main_window.py"), encoding="utf-8").read()
    m = re.search(r"rowheight\s*=\s*(\d+)", src)
    assert m and int(m.group(1)) >= 30, "行高太挤"


def test_two_tier_buttons_only():
    """按钮只分主/次两级，不能回到一堆不同颜色。"""
    src = open(os.path.join(ROOT, "gui", "main_window.py"), encoding="utf-8").read()
    block = src[src.index("def _build_action_buttons"):src.index("def _build_table")]
    # 主色只允许金/深底，次要只允许主题常量，不能出现 hex 硬编码
    hexes = re.findall(r"#[0-9a-fA-F]{6}", block)
    assert not hexes, "按钮区不应有硬编码色：%s" % hexes


def test_theme_constants_exist():
    """工厂用到的主题常量必须在 ModernTheme 里定义，否则运行时崩。"""
    for name in ("GOLD", "DEEP", "GOLD_LIGHT", "BG_ACTIVE", "INK_MID",
                 "BG_HOVER", "GOLD_BORDER", "COPPER_SOFT", "GOLD_SOFT",
                 "ICE_SOFT", "INK", "BG_CARD"):
        assert hasattr(mw.ModernTheme, name), "缺主题常量 %s" % name


def test_table_has_horizontal_scroll():
    """12列后必须有横向滚动条，否则窄屏截断。"""
    src = open(os.path.join(ROOT, "gui", "main_window.py"), encoding="utf-8").read()
    assert "orient=tk.HORIZONTAL" in src and "xscrollcommand" in src


def test_status_filter_text_unchanged():
    """显示文字改动不能破坏筛选——筛选值仍是纯"已复盘/待复盘"。"""
    from utils.list_query import FIELD_GETTERS
    assert FIELD_GETTERS["status"]({"reviewed": True}) == "已复盘"
    assert FIELD_GETTERS["status"]({"reviewed": False}) == "待复盘"


def test_button_factory_runs():
    """无头构建样式+按钮工厂，确保不是纸面正确。"""
    import tkinter as tk
    root = tk_root_or_skip()
    root.geometry("1x1")
    try:
        app = mw.App.__new__(mw.App)
        app.root = root
        app._action_btns = []
        app._build_styles()
        bar = tk.Frame(root)
        bar.pack()
        app._mk_button(bar, "主", lambda: None, primary=True)
        app._mk_button(bar, "次", lambda: None, primary=False)
        root.update()
        assert len(app._action_btns) == 2
    finally:
        root.destroy()



def test_dialog_shows_current_risk():
    """弹窗必须显示当前算出的风险，而不是旧进程缓存值。"""
    from engines.crowd_avoid import gen_single, check_crowd
    nums, rep = gen_single("双色球", seed=11)
    # 弹窗里的风险来自 rep，与当前 check_crowd 复算一致
    assert rep["风险"] == check_crowd("双色球", nums)["风险"]
    assert rep["风险"] in ("高", "中", "低")
