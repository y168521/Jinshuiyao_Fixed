"""JS-20261205-25：免费模型池持续更新——判定/质量分/脱敏/看板入口。

背景：SiliconFlow 官网改版后 outputPrice 字段缺失，旧判定要求 input==0 且 output==0
导致"永远免费 0 个"，同步形同失效。用户要求持续跟进官网变化。
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "tools"))
import sync_free_models as sfm  # noqa: E402
from core.ai import free_model_pool as fmp  # noqa: E402
from tests.unit._tk_safe import tk_root_or_skip  # noqa: E402


def test_free_judgement_accepts_missing_output_price(monkeypatch):
    """input==0 且 output 缺失 → 判免费（官网改版后的真实情况）。"""
    monkeypatch.setattr(sfm, "_OFFICIAL_PRICES", {
        "x/Model": {"sub_type": "chat", "input": 0, "output": None},
    })
    assert sfm._in_free_hint("x/Model") is True


def test_free_judgement_rejects_paid(monkeypatch):
    """input>0 → 非免费（收费模型不会被误纳入）。"""
    monkeypatch.setattr(sfm, "_OFFICIAL_PRICES", {
        "x/Paid": {"sub_type": "chat", "input": 1.5, "output": None},
    })
    assert sfm._in_free_hint("x/Paid") is False


def test_free_judgement_rejects_output_charged(monkeypatch):
    """output 明确 >0 → 不纳入（真有输出收费就排除，防烧钱）。"""
    monkeypatch.setattr(sfm, "_OFFICIAL_PRICES", {
        "x/Half": {"sub_type": "chat", "input": 0, "output": 3.0},
    })
    assert sfm._in_free_hint("x/Half") is False


def test_flash_variant_lower_quality():
    """Flash 轻量版质量分必须低于家族旗舰（防重任务误选轻量模型）。"""
    flash = sfm._quality("zai-org/GLM-5.3-Flash")
    flagship = sfm._quality("zai-org/GLM-5.3")
    assert flash < flagship, "Flash(%s) 不应 >= 旗舰(%s)" % (flash, flagship)


def test_price_unknown_detection(monkeypatch):
    """input=0 且 output 未知 → 识别为待确认候选。"""
    monkeypatch.setattr(sfm, "_OFFICIAL_PRICES", {
        "x/Cand": {"sub_type": "chat", "input": 0, "output": None},
    })
    assert sfm._is_price_unknown("x/Cand") is True


def test_api_key_sanitized_in_result():
    """failover 返回的元信息不得含明文密钥（防日志/界面泄露）。

    JS-20261213-13：默认断网时 `used is None` 会直接 return —— 那是"永远绿"的
    空测试。改成显式 skip，报告里能看出"没验证过"。
    """
    text, err, used = fmp.call_ai_failover([], "sys", "hi", allow_paid_fallback=True)
    if used is None:
        pytest.skip("无可用模型/默认断网，本次未验证密钥脱敏")
    assert used.get("api_key") in (None, "***"), \
        "返回元信息泄露了 api_key: %r" % used.get("api_key")


def test_board_has_pool_section():
    """看板必须有「免费模型池」板块（用户要求可随时刷新）。"""
    import tkinter as tk
    import gui.main_window as mw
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
        assert any("免费模型池" in t for t in labels(top)), "缺「免费模型池」板块"
        top.destroy()
    finally:
        root.destroy()
