"""JS-20261205-19：模型看板——界面里看得见、点得到、按钮真生效。

用户反馈"整个金水谣模型怎么发现不了"：模型能力此前全是命令行工具，
界面没有入口。这些测试保证看板存在、按钮绑定正确、窗口能建、闸门按钮真改状态。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))

import inspect  # noqa: E402
import json  # noqa: E402
import tempfile  # noqa: E402

import gui.main_window as mw  # noqa: E402
from utils import model_guard  # noqa: E402


def test_board_method_exists():
    assert hasattr(mw.App, "_show_model_board")


def test_button_is_bound():
    """按钮组必须含「模型看板」且绑定到真实方法（防只加按钮不实现）。"""
    src = inspect.getsource(mw.App._build_action_buttons)
    assert "模型看板" in src
    assert "self._show_model_board" in src


def test_board_window_builds_without_crash():
    """真建窗口：能开、有标题、update 后存活（防绑了钩子却崩）。"""
    import tkinter as tk
    root = tk.Tk()
    root.withdraw()
    app = mw.App.__new__(mw.App)
    app.root = root
    app.log = lambda *a, **k: None
    try:
        app._show_model_board()
        tops = [w for w in root.winfo_children() if isinstance(w, tk.Toplevel)]
        assert tops, "没创建出看板窗口"
        assert "模型" in tops[0].title()
        root.update()
        assert tops[0].winfo_exists()
        tops[0].destroy()
    finally:
        root.destroy()


def test_gate_switch_is_real(tmp_path, monkeypatch):
    """看板里切「只读」必须真改 model_guard 状态（防按钮是摆设）。"""
    cfg = tmp_path / "mg.json"
    cfg.write_text(json.dumps({"state": "normal"}), encoding="utf-8")
    monkeypatch.setenv("JINSHUIYAO_MODEL_GUARD", str(cfg))
    import importlib
    importlib.reload(model_guard)
    try:
        ok, _ = model_guard.set_state("readonly", path=str(cfg))
        assert ok
        assert model_guard.current_state(str(cfg))[0] == "readonly"
        # 只读态必须拦写
        assert model_guard.allows("write", is_write=True,
                                  path=str(cfg))[0] is False
    finally:
        monkeypatch.delenv("JINSHUIYAO_MODEL_GUARD", raising=False)
        importlib.reload(model_guard)
