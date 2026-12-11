# -*- coding: utf-8 -*-
"""今日战报页签：切过去要自动算，算不出来要说话（JS-20261210-14）。

事故：用户点开「今日战报」页签，看到一整片空白，直接问「这功能有什么用」。
原因不是计算错，而是**页签显示时根本没调用渲染**——只有点「刷新」或从菜单
进来才算。空白页签在用户眼里就等于「没用的功能」，比报错更糟。

本测试钉死两条：
  1. 切到「今日战报」页签会自动触发渲染；
  2. 渲染失败时文本框里要写「生成失败：……」，不许留白装作没事。
"""
import os
import sys

import pytest

BASE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, BASE)

from tests.unit._tk_safe import tk_root_or_skip  # noqa: E402


class _Fake:
    """只带 _render_today_report 需要的最小属性，不建整个主窗口。"""

    def __init__(self, text, preds=None):
        self._report_text = text
        self.preds = preds if preds is not None else []


def _mw():
    import gui.main_window as mw
    return mw


def test_render_writes_totals_when_data_present():
    import datetime
    import tkinter as tk
    root = tk_root_or_skip()
    try:
        txt = tk.Text(root)
        txt.configure(state='disabled')
        # JS-20261211-02：日期不能写死。原来写 "2026-12-10 07:00"，过了 12-10
        # 这条测试就必然红（数据被算成"昨天"，出票数变 0），属时间炸弹。
        today = datetime.date.today().isoformat()
        obj = _Fake(txt, preds=[{
            "lot": "福彩3D", "date": today + " 07:00", "reviewed": True,
            "prize_status": "win", "prize_amount": 173, "type": "单注",
            "cost": 2, "prize_tier": "组六", "nums": "0,2,7",
        }])
        # 让「今日」对齐用例数据，避免跨天抖动
        mw = _mw()
        real = mw.build_today_report
        mw.build_today_report = lambda preds: real(preds, today=today)
        try:
            mw.App._render_today_report(obj)
        finally:
            mw.build_today_report = real
        body = txt.get("1.0", "end")
        assert "出票：1 注" in body, body
        assert "中奖 1 注" in body, body
    finally:
        root.destroy()


def test_render_failure_is_visible_not_blank():
    """渲染炸了必须写在页面上——空白 = 用户以为功能坏了。"""
    import tkinter as tk
    root = tk_root_or_skip()
    try:
        txt = tk.Text(root)
        txt.configure(state='disabled')
        obj = _Fake(txt)
        mw = _mw()
        real = mw.build_today_report

        def boom(preds):
            raise RuntimeError("数据库锁住了")

        mw.build_today_report = boom
        try:
            mw.App._render_today_report(obj)   # 不许抛出去
        finally:
            mw.build_today_report = real
        body = txt.get("1.0", "end")
        assert "生成失败" in body, body
        assert "数据库锁住了" in body, body
    finally:
        root.destroy()


def test_tab_change_renders_only_on_report_tab():
    """切到「今日战报」才重算；停在别的页签时不要白算（省时间也别打扰）。"""
    import tkinter as tk
    from tkinter import ttk
    root = tk_root_or_skip()
    try:
        nb = ttk.Notebook(root)
        other = tk.Frame(nb)
        rep = tk.Frame(nb)
        nb.add(other, text="运行日志")
        nb.add(rep, text="今日战报")
        nb.pack()

        calls = []

        class Obj:
            _bottom_nb = nb
            _report_tab = rep

            def _render_today_report(self):
                calls.append(1)

        obj = Obj()
        mw = _mw()

        nb.select(other)
        mw.App._on_bottom_tab_changed(obj)
        assert calls == [], "停在别的页签不该渲染"

        nb.select(rep)
        mw.App._on_bottom_tab_changed(obj)
        assert calls == [1], "切到今日战报必须渲染一次"
    finally:
        root.destroy()


def test_panel_binds_tab_change():
    """回归：面板构建时必须真的把 <<NotebookTabChanged>> 绑上。

    第一次的 bug 就是「只做了面板、没绑事件」——静态看一眼代码很容易看漏，
    所以这里直接读源码断言绑定存在（改回不绑就红）。
    """
    import io
    src = io.open(os.path.join(BASE, "gui", "main_window.py"),
                  encoding="utf-8", errors="replace").read()
    assert "<<NotebookTabChanged>>" in src
    assert "_on_bottom_tab_changed" in src
