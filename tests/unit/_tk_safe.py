# -*- coding: utf-8 -*-
"""JS-20261207-04：Tk 建窗安全辅助（环境缺失一律 skip，不算产品红）。

全量跑测试时偶发 `_tkinter.TclError: Can't find a usable init.tcl`——
单跑 `python -c "tk.Tk()"` 正常、cwd 变了也正常，属同一进程内多次建/毁
Tk 的 Tcl 状态问题。按「红项三分法」，环境缺失应 skip 并单列，不能算
产品缺陷，否则门禁又出现"随机红"，重蹈本轮要修的"报警不可信"。

用法：
    from tests.unit._tk_safe import tk_root_or_skip
    root = tk_root_or_skip()   # 建不出 Tk 时自动 pytest.skip
"""
import tkinter as tk

import pytest


def tk_root_or_skip():
    """建一个隐藏的 Tk 根窗口；本机 Tcl 初始化失败时 skip。"""
    try:
        root = tk.Tk()
    except tk.TclError as exc:  # 仅 Tcl 初始化失败算环境缺失
        pytest.skip("本机 Tk 初始化失败（环境缺失）：%s" % exc)
    root.withdraw()
    return root
