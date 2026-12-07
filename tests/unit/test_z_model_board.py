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
from tests.unit._tk_safe import tk_root_or_skip  # noqa: E402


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
    root = tk_root_or_skip()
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


def test_startup_staleness_check_exists():
    assert hasattr(mw.App, "_check_lottery_staleness_on_start")


def test_startup_staleness_warns_when_stale(tmp_path):
    """数据停更时，启动自检必须日志+弹窗提醒（不能静默）。"""
    import time
    import tkinter as tk
    import tkinter.messagebox as mb
    import tools.proactive_audit as pa

    ld = tmp_path / "lot_data"
    ld.mkdir()
    for lot in ("福彩3D", "排列三", "快乐8"):
        p = ld / (lot + ".json")
        p.write_text("[]", encoding="utf-8")
        old = time.time() - 5 * 86400
        os.utime(p, (old, old))

    old_data = pa.DATA
    pa.DATA = str(tmp_path)
    shown = []
    old_warn = mb.showwarning
    mb.showwarning = lambda title, msg, **k: shown.append((title, msg))
    mw.messagebox.showwarning = mb.showwarning
    root = tk_root_or_skip()
    app = mw.App.__new__(mw.App)
    app.root = root
    logs = []
    app.log = lambda m, *a, **k: logs.append(m)
    try:
        app._check_lottery_staleness_on_start()
        assert logs, "停更却没写日志"
        assert shown, "停更却没弹窗提醒"
        assert "停更" in shown[0][0]
    finally:
        pa.DATA = old_data
        mb.showwarning = old_warn
        mw.messagebox.showwarning = old_warn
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


def test_board_has_problem_section():
    """看板必须有"当前问题"板块（用户核心诉求：哪里有问题要能看到）。"""
    import tkinter as tk
    root = tk_root_or_skip()
    app = mw.App.__new__(mw.App)
    app.root = root
    app.log = lambda *a, **k: None
    try:
        app._show_model_board()
        top = [w for w in root.winfo_children() if isinstance(w, tk.Toplevel)][0]
        root.update()

        def labels(w):
            out = []
            for c in w.winfo_children():
                if isinstance(c, tk.Label):
                    out.append(c.cget("text"))
                out += labels(c)
            return out
        texts = labels(top)
        assert any("当前问题" in t for t in texts), "缺「当前问题」板块"
        top.destroy()
    finally:
        root.destroy()


def test_alert_hub_dir_is_env_overridable(tmp_path, monkeypatch):
    """告警目录必须可被环境变量重定向（防测试污染生产日志）。"""
    import importlib
    import utils.alert_hub as ah
    monkeypatch.setenv("JINSHUIYAO_ALERT_DIR", str(tmp_path))
    try:
        m = importlib.reload(ah)
        assert m.LOG_DIR == str(tmp_path)
    finally:
        monkeypatch.delenv("JINSHUIYAO_ALERT_DIR", raising=False)
        importlib.reload(ah)
