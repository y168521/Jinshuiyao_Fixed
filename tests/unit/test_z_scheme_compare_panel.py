# -*- coding: utf-8 -*-
"""方案对照必须看得见：固定在页签里，不能只写日志（JS-20261209-05 补）。"""
import io
import os

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MAIN = os.path.join(ROOT, "gui", "main_window.py")
SVC = os.path.join(ROOT, "engines", "prediction_service.py")


def _src(path):
    return io.open(path, encoding="utf-8").read()


def test_compare_has_its_own_tab_not_log_only():
    src = _src(MAIN)
    assert "ttk.Notebook(self._log_frame)" in src, "底部必须是页签结构"
    assert 'self._bottom_nb.add(self._scheme_tab, text="方案对照")' in src, \
        "方案对照必须有独立页签，日志关了也还在"
    assert "def _build_scheme_compare_panel" in src
    assert "self._scheme_compare_tree" in src


def test_today_predict_updates_panel_and_switches_to_it():
    src = _src(MAIN)
    assert "self._update_scheme_compare_panel(" in src
    assert "self._bottom_nb.select(self._scheme_tab)" in src, \
        "今日预测完成后应自动切到对照页签，用户不用翻日志"
    assert "main_nums=_lg.get(\"nums\") or []" in src, \
        "面板必须能拿到主推本批号码，不能只显示方案名"


def test_compare_rows_never_persist_to_predictions():
    """对照只读生成：服务层 generate_comparison 不许写 predictions / 不碰 preds。"""
    svc = _src(SVC)
    start = svc.index("def generate_comparison")
    end = svc.index("def log(self", start)
    body = svc[start:end]
    assert "save_preds" not in body
    assert "predictions.json" not in body
    assert "self.preds" not in body
    assert "scheme=other" in body, "必须真的按另外两套方案生成"


def test_compare_persists_to_its_own_file():
    """重启后对照不能空白：独立存档，且不能写进 predictions.json。"""
    src = _src(MAIN)
    assert "def _load_scheme_compare" in src
    assert "def _save_scheme_compare" in src
    assert 'scheme_compare.json' in src
    start = src.index("def _save_scheme_compare")
    end = src.index("def ", start + 10)
    body = src[start:end]
    assert "predictions.json" not in body


def test_draw_overview_shows_all_lots_and_next_draw():
    src = _src(MAIN)
    assert '"next_draw"' in src and '"下期开奖"' in src
    assert "for lot in (LOT_ALL or [\"双色球\"" in src
    assert "(LOT_ALL or [\"双色球\", \"大乐透\", \"福彩3D\", \"排列三\", \"七乐彩\", \"快乐8\"])[:6]" not in src
    start = src.index("def _refresh_draw_overview")
    end = src.index("def _update_draw_info", start)
    body = src[start:end]
    assert "next_draw_text(lot)" in body
    assert "nums, draw_date, next_txt" in body
