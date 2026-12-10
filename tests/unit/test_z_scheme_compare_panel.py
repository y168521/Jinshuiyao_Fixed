# -*- coding: utf-8 -*-
"""方案对照必须看得见：固定在页签里，不能只写日志（JS-20261209-05 补）。"""
import io
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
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


def test_three_scheme_columns_never_drop_one():
    """JS-20261210-01：三套方案各占一列，谁当主推都不许把另一套挤掉。

    用户截图：福彩3D 主推「参考方案」，可「参考方案」列只有「-」，
    已经算出来的「默认方案」整列看不见——等于少看一套方案。
    """
    from gui import main_window as mw

    assert mw.SCHEME_ORDER == ("默认方案", "参考方案", "智能融合")

    cells = mw.scheme_compare_cells("参考方案",
                                    {"默认方案": "02,04,08", "智能融合": "00,04,06"})
    assert cells == ["02,04,08", "（本行主推）", "00,04,06"], cells

    cells = mw.scheme_compare_cells(
        "智能融合", {"默认方案": "01,05,08", "参考方案": "04,07,08"})
    assert cells == ["01,05,08", "04,07,08", "（本行主推）"], cells

    # 主推是默认方案时另外两套照常显示
    cells = mw.scheme_compare_cells(
        "默认方案", {"参考方案": "09,19,22,26,28+08,12",
                     "智能融合": "10,23,28,29,35+01,12"})
    assert cells == ["（本行主推）", "09,19,22,26,28+08,12",
                     "10,23,28,29,35+01,12"], cells

    # 缺数据如实写「-」，不拿别的方案顶替
    assert mw.scheme_compare_cells("默认方案", {}) == ["（本行主推）", "-", "-"]
    assert mw.scheme_compare_cells("默认方案", None) == ["（本行主推）", "-", "-"]


def test_clip_nums_text_never_cuts_a_number():
    """号码串只在逗号处截断——此前把快乐8 的 78 截成「7…」，像写错号。"""
    from gui import main_window as mw

    s = "02,03,04,10,13,15,66,67,77,78"
    assert mw.clip_nums_text(s, 30) == s, "放得下就必须原样显示"
    cut = mw.clip_nums_text(s, 20)
    assert cut.endswith("…"), cut
    assert not cut[:-1].endswith(","), cut
    assert all(p.isdigit() and len(p) == 2 for p in cut[:-1].split(",")), cut
    assert "7…" not in cut


def test_compare_tree_has_three_scheme_columns():
    """列结构必须真有「默认方案」列，渲染必须走纯函数而不是写死活两套。"""
    src = _src(MAIN)
    build = src[src.index("def _build_scheme_compare_panel"):
                src.index("def _update_scheme_compare_panel")]
    assert '("def", "默认方案 1 注"' in build, "必须有默认方案列"
    assert '("ref", "参考方案 1 注"' in build
    assert '("fusion", "智能融合 1 注"' in build

    render = src[src.index("def _render_scheme_compare"):
                 src.index("def _scheme_compare_path")]
    assert "scheme_compare_cells(" in render, "渲染必须摊平三套方案"
    assert "clip_nums_text(" in render, "号码截断必须按逗号边界"

    detail = src[src.index("def _show_scheme_compare_detail"):
                 src.index("def _build_today_report_panel")]
    assert "for name in SCHEME_ORDER" in detail, "双击详情也要把三套列全"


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
