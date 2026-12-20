# -*- coding: utf-8 -*-
"""票型投入产出表（JS-20261220-01）：纯统计口径 + 坏样本 + GUI 可见性。

钉死口径：
  · 只统计已复盘 reviewed=True；not_applicable 不进分母，单独计数
  · 成本优先用记录 cost，缺失才按票面算（estimte_ticket_cost 单一真源），
    算不出标 cost_unknown、不编 0
  · 中奖以官方 prize_status 为准，缺字段才退回旧 judge_status
  · 近10/50期按该彩种最近 N 个期号窗口筛，不是按该票型最后 N 条
  · 随机基线只给有理论依据的票型，其余显示「—」（不编数）
"""
import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from engines.prediction_service import (  # noqa: E402
    build_ticket_type_ledger, estimate_ticket_cost, normalize_ticket_type,
    ticket_random_baseline,
)
from tests.unit._tk_safe import tk_root_or_skip  # noqa: E402

MAIN = os.path.join(ROOT, "gui", "main_window.py")


def _rec(lot, typ, period, status="lose", **kw):
    d = {"lot": lot, "type": typ, "period": period, "reviewed": True,
         "prize_status": status, "nums": "0,1,2,3,4", "cost": 2.0,
         "prize_amount": 0}
    d.update(kw)
    return d


def _row(rows, lot, typ):
    for r in rows:
        if r["lot"] == lot and r["type"] == typ:
            return r
    raise AssertionError("ledger 缺少行: %s·%s" % (lot, typ))


def test_windows_use_lot_latest_periods_not_last_n_tickets():
    preds = []
    for i in range(1, 13):
        per = 2026000 + i
        status = "win" if i == 12 else "lose"
        preds.append(_rec("福彩3D", "组六复式(5码)", per, status,
                          cost=20.0, prize_amount=173 if i == 12 else 0))
    # B 只在最老一期出现一次：按彩种最近10期窗口筛 → near10 无样本
    preds.append(_rec("福彩3D", "组六复式(6码)", 2026001, "lose", cost=40.0))
    # 未复盘记录不得进账本
    preds.append(_rec("福彩3D", "组六复式(5码)", 2026012, "win",
                      reviewed=False, cost=20.0, prize_amount=999))

    led = build_ticket_type_ledger(preds)
    a = _row(led, "福彩3D", "组六复式(5码)")
    assert a["baseline"] == pytest.approx(0.06)
    st = a["all"]
    assert (st["n"], st["wins"], st["periods"]) == (12, 1, 12)
    assert st["rate"] == pytest.approx(1 / 12)
    assert st["cost"] == pytest.approx(240.0)
    assert st["prize"] == pytest.approx(173.0)
    assert st["net"] == pytest.approx(-67.0)
    assert st["roi"] == pytest.approx(173 / 240)
    assert st["breakeven"] == pytest.approx(20 / 173)
    r10 = a["recent10"]
    assert (r10["n"], r10["wins"], r10["periods"]) == (10, 1, 10)
    assert r10["cost"] == pytest.approx(200.0)
    assert r10["net"] == pytest.approx(-27.0)
    assert a["recent50"]["n"] == 12

    b = _row(led, "福彩3D", "组六复式(6码)")
    assert b["baseline"] == pytest.approx(0.12)
    assert b["all"]["n"] == 1
    assert b["recent10"]["n"] == 0, "近10期必须按彩种最新期号窗口，而不是该票型最近1条"
    assert b["recent10"]["rate"] is None
    assert b["recent50"]["n"] == 1


def test_na_excluded_from_denominator_and_cost_unknown_not_zero():
    preds = [
        # 全判不了：不进中奖率分母，也不因 nums 残缺被算成成本未知
        _rec("七星彩", "胆拖", 2026001, "not_applicable",
             nums="[胆:坏数据", cost=None),
    ]
    led = build_ticket_type_ledger(preds)
    na_row = _row(led, "七星彩", "胆拖")
    a = na_row["all"]
    assert (a["n"], a["na"], a["wins"]) == (0, 1, 0)
    assert a["rate"] is None and a["net"] is None and a["roi"] is None
    assert a["cost_unknown"] == 0, "判不了的票不混进成本未知/分母"

    # 同一票型：1 条成本未知中奖 + 1 条成本已知未中 + 1 条判不了
    preds2 = [
        _rec("七星彩", "复式", 2026002, "win", cost=None, prize_amount=50,
             nums="01,02,03,04,05,06,07+08"),   # 7 组位置票，成本算不出
        _rec("七星彩", "复式", 2026003, "lose", cost=10.0,
             nums="01,02,03,04,05,06,07+08"),
        _rec("七星彩", "复式", 2026004, "not_applicable", cost=None),
    ]
    row = _row(build_ticket_type_ledger(preds2), "七星彩", "复式")
    st = row["all"]
    assert (st["n"], st["na"], st["wins"], st["cost_unknown"]) == (2, 1, 1, 1)
    assert st["cost_known_n"] == 1
    assert st["cost"] == pytest.approx(10.0)
    assert st["prize"] == pytest.approx(50.0)
    assert st["net"] == pytest.approx(40.0), "成本未知不能按0：净收益只算可核成本并标未知"
    assert st["roi"] == pytest.approx(5.0)
    assert st["breakeven"] == pytest.approx(10.0 / 50.0)
    assert row["baseline"] is None, "七星彩复式没有理论基线，必须留空不编"


def test_field_completeness_counts_only_judged_and_zero_is_valid():
    preds = [
        # 四项齐全；0/0.0 是有效值，不能算缺失
        _rec("福彩3D", "单注", 2026001, "lose",
             confidence=0, crowd_risk=0, coverage=0, hit_type="未中"),
        # 只有 confidence 有值，其余空值算缺
        _rec("福彩3D", "单注", 2026002, "lose",
             confidence=0.8, crowd_risk="", coverage=[], hit_type=None),
        # 判不了：不进字段完整度分母，哪怕字段全空
        _rec("福彩3D", "单注", 2026003, "not_applicable",
             confidence=None, crowd_risk=None, coverage=None, hit_type=None),
    ]
    st = _row(build_ticket_type_ledger(preds), "福彩3D", "单注")["all"]
    assert (st["n"], st["na"], st["field_total"]) == (2, 1, 2)
    assert st["field_complete_n"] == 1
    assert st["field_missing"] == {
        "confidence": 0, "crowd_risk": 1, "coverage": 1, "hit_type": 1}


def test_completeness_row_and_detail_show_field_gaps():
    from gui import main_window as mw

    preds = [
        _rec("福彩3D", "单注", 2026001, "lose",
             confidence=0.8, crowd_risk=0.2, coverage=0.9, hit_type="未中"),
        _rec("福彩3D", "单注", 2026002, "lose", confidence=0.7),
    ]
    row = _row(build_ticket_type_ledger(preds), "福彩3D", "单注")
    cells = mw.format_ticket_ledger_row(row)
    assert cells[10] == "完整 1/2", cells
    detail = mw.format_ticket_ledger_detail(row)
    assert "数据完整度：四项全有 1/2" in detail
    assert "避撞风险缺1/2" in detail
    assert "覆盖度缺1/2" in detail
    assert "命中类型缺1/2" in detail
    assert "关键字段未全的 1 注" in detail


def test_completeness_legacy_row_and_no_sample_never_fake_zero():
    from gui import main_window as mw

    # 旧行没有 field_total：显示「—」，不能按 0 冒充完整
    legacy = {"lot": "福彩3D", "type": "单注", "baseline": None,
              "all": {"n": 1, "na": 0, "wins": 0, "rate": 0.0,
                      "cost": 2.0, "prize": 0.0, "net": -2.0, "roi": 0.0,
                      "breakeven": None, "cost_known_n": 1,
                      "cost_unknown": 0, "periods": 1}}
    cells = mw.format_ticket_ledger_row(legacy)
    assert cells[10] == "—"
    assert "数据完整度：—（旧记录无统计）" in mw.format_ticket_ledger_detail(legacy)

    # 全判不了/无样本：数据完整度显示「—」，明细写明无样本
    no_sample = {"lot": "七星彩", "type": "胆拖", "baseline": None,
                 "all": {"n": 0, "na": 2, "wins": 0, "rate": None,
                         "cost": 0.0, "prize": 0.0, "net": None, "roi": None,
                         "breakeven": None, "cost_known_n": 0,
                         "cost_unknown": 0, "periods": 2,
                         "field_total": 0, "field_complete_n": 0,
                         "field_missing": {}},
                 "recent10": {"n": 0, "na": 0, "periods": 0, "field_total": 0},
                 "recent50": {"n": 0, "na": 0, "periods": 0, "field_total": 0}}
    assert mw.format_ticket_ledger_row(no_sample)[10] == "—"
    assert "数据完整度：无样本" in mw.format_ticket_ledger_detail(no_sample)


def test_all_cost_unknown_never_fabricates_zero_profit():
    preds = [_rec("七星彩", "复式", 2026001, "win", cost=None,
                  prize_amount=50, nums="01,02,03,04,05,06,07+08")]
    st = _row(build_ticket_type_ledger(preds), "七星彩", "复式")["all"]
    assert (st["n"], st["cost_unknown"], st["cost_known_n"]) == (1, 1, 0)
    assert st["cost"] == 0.0
    assert st["net"] is None, "成本全未知时净收益必须是未知，不是奖金-0"
    assert st["roi"] is None and st["breakeven"] is None
    assert st["avg_cost"] is None


def test_cost_prefers_record_and_falls_back_to_estimate():
    preds = [
        # 记录里有 cost：优先用它，不重新估算
        _rec("福彩3D", "组六复式(5码)", 2026001, "lose", cost=99.0,
             nums="0,1,2,3,4"),
        # 记录缺 cost：按票面 5 码 = C(5,3)*2 = 20 元
        _rec("福彩3D", "组六复式(5码)", 2026002, "lose", cost=None,
             nums="0,1,2,3,4"),
        # 非数字/负数成本：不瞎用，退回估算
        _rec("福彩3D", "组六复式(5码)", 2026003, "lose", cost="abc",
             nums="0,1,2,3,4"),
        _rec("福彩3D", "组六复式(5码)", 2026004, "lose", cost=-5,
             nums="0,1,2,3,4"),
    ]
    st = _row(build_ticket_type_ledger(preds), "福彩3D", "组六复式(5码)")["all"]
    assert st["n"] == 4 and st["cost_unknown"] == 0
    assert st["cost"] == pytest.approx(99.0 + 20.0 + 20.0 + 20.0)
    # 与单一真源一致
    assert estimate_ticket_cost({"lot": "福彩3D", "type": "组六复式(5码)",
                                 "nums": "0,1,2,3,4"}) == 20.0


def test_official_prize_status_authority_and_legacy_fallback():
    preds = [
        _rec("福彩3D", "组六", 2026001, "lose", judge_status="win",
             prize_amount=999),                          # 官方 lose 压过旧 win
        _rec("福彩3D", "组六", 2026002, "win", judge_status="lose",
             prize_amount=173),                          # 官方 win 压过旧 lose
        {"lot": "福彩3D", "type": "组六", "period": 2026003,
         "reviewed": True, "judge_status": "win", "cost": 2.0,
         "prize_amount": 5},                            # 缺官方字段→回退旧 judge
        _rec("福彩3D", "组六", 2026004, "lose", prize_amount=0),
    ]
    row = _row(build_ticket_type_ledger(preds), "福彩3D", "组六")
    st = row["all"]
    assert (st["n"], st["wins"]) == (4, 2)
    assert st["rate"] == pytest.approx(0.5)
    assert st["prize"] == pytest.approx(178.0)
    assert st["cost"] == pytest.approx(8.0)
    assert st["net"] == pytest.approx(170.0)
    assert st["roi"] == pytest.approx(22.25)
    assert row["baseline"] == pytest.approx(0.006)


def test_type_normalization_merges_straight_aliases():
    assert normalize_ticket_type("直选推荐") == "直选"
    assert normalize_ticket_type("豹子") == "直选"
    assert normalize_ticket_type("组六复式(5码)") == "组六复式(5码)"
    assert normalize_ticket_type("") == "未知票型"
    preds = [
        _rec("排列三", "直选", 2026001),
        _rec("排列三", "直选推荐", 2026002),
        _rec("排列三", "豹子", 2026003),
    ]
    led = build_ticket_type_ledger(preds)
    row = _row(led, "排列三", "直选")
    assert row["all"]["n"] == 3
    assert row["baseline"] == pytest.approx(0.001)
    assert not any(r["type"] == "直选推荐" for r in led)


def test_random_baselines_only_where_grounded():
    assert ticket_random_baseline("福彩3D", "直选") == pytest.approx(0.001)
    assert ticket_random_baseline("排列三", "直选推荐") == pytest.approx(0.001)
    assert ticket_random_baseline("福彩3D", "组三") == pytest.approx(0.003)
    assert ticket_random_baseline("排列三", "组六") == pytest.approx(0.006)
    assert ticket_random_baseline("福彩3D", "单注") == pytest.approx(0.006)
    assert ticket_random_baseline("福彩3D", "组六复式(5码)") == pytest.approx(0.06)
    assert ticket_random_baseline("排列三", "组六复式(6码)") == pytest.approx(0.12)

    from engines.lottery_probability import ProbabilityEngine
    for lot in ("双色球", "大乐透"):
        expected = ProbabilityEngine(lot).win_any_prize_prob()["total"]
        got = ticket_random_baseline(lot, "单注")
        assert got == pytest.approx(expected)
        assert 0 < got < 1

    # 没理论口径的票型必须 None，不硬套 5%/12% 或组六口径
    assert ticket_random_baseline("七星彩", "单注") is None
    assert ticket_random_baseline("七星彩", "组六复式(5码)") is None
    assert ticket_random_baseline("福彩3D", "复式") is None
    assert ticket_random_baseline("快乐8", "单注") is None
    assert ticket_random_baseline("双色球", "复式") is None
    assert ticket_random_baseline("", "单注") is None


def test_empty_bad_input_and_missing_fields_degrade():
    assert build_ticket_type_ledger(None) == []
    assert build_ticket_type_ledger([]) == []
    assert build_ticket_type_ledger([[], "x", {"reviewed": False}]) == []
    # 缺 period 记录仍算全历史，但不计入期数、不进近N期窗口
    preds = [_rec("福彩3D", "单注", None, cost=2.0)]
    st = _row(build_ticket_type_ledger(preds), "福彩3D", "单注")
    assert st["all"]["n"] == 1 and st["all"]["periods"] == 0
    assert st["recent10"]["n"] == 0 and st["recent50"]["n"] == 0
    # 输入不被修改
    before = json.dumps(preds, ensure_ascii=False, sort_keys=True)
    build_ticket_type_ledger(preds)
    assert json.dumps(preds, ensure_ascii=False, sort_keys=True) == before
    # 缺 lot/type 不崩，归到占位
    led = build_ticket_type_ledger([{"reviewed": True, "period": 1,
                                     "cost": 2.0, "prize_status": "lose"}])
    assert led and led[0]["lot"] == "未知彩种" and led[0]["type"] == "未知票型"


def test_output_is_json_serializable_and_sorted():
    preds = [
        _rec("排列三", "组六", 2026001),
        _rec("双色球", "单注", 2026001),
        _rec("双色球", "单注", 2026002),
    ]
    led = build_ticket_type_ledger(preds)
    json.dumps(led, ensure_ascii=False)
    assert [r["lot"] for r in led][0] == "双色球", "按固定彩种顺序排"
    assert [r["lot"] for r in led][-1] == "排列三"


def test_row_and_detail_formatting_never_show_fake_zero():
    from gui import main_window as mw

    row = {
        "lot": "排列三", "type": "组六复式(5码)", "baseline": 0.06,
        "all": {"n": 123, "na": 0, "wins": 8, "rate": 8 / 123, "cost": 2460.0,
                "prize": 1384.0, "net": -1076.0, "roi": 1384 / 2460,
                "breakeven": 20 / 173, "cost_known_n": 123, "cost_unknown": 0,
                "periods": 115, "field_total": 123, "field_complete_n": 123,
                "field_missing": {"confidence": 0, "crowd_risk": 0,
                                  "coverage": 0, "hit_type": 0}},
        "recent10": {"n": 12, "na": 0, "wins": 2, "rate": 2 / 12,
                     "cost": 240.0, "prize": 346.0, "net": 106.0,
                     "roi": 346 / 240, "breakeven": 10 / 173,
                     "cost_known_n": 12, "cost_unknown": 0, "periods": 10,
                     "field_total": 12, "field_complete_n": 12,
                     "field_missing": {"confidence": 0, "crowd_risk": 0,
                                       "coverage": 0, "hit_type": 0}},
        "recent50": {"n": 0, "na": 3, "wins": 0, "rate": None, "cost": 0.0,
                     "prize": 0.0, "net": None, "roi": None, "breakeven": None,
                     "cost_known_n": 0, "cost_unknown": 0, "periods": 0,
                     "field_total": 0, "field_complete_n": 0,
                     "field_missing": {"confidence": 0, "crowd_risk": 0,
                                       "coverage": 0, "hit_type": 0}},
    }
    cells = mw.format_ticket_ledger_row(row)
    assert len(cells) == 14, cells
    assert cells[2] == "123注/115期"
    assert cells[3] == "6.5% (8/123)"
    assert cells[4] == "6.0%"
    assert cells[5] == "¥2460"
    assert cells[6] == "¥1384"
    assert cells[7] == "-¥1076"
    assert cells[8] == "56.3%"
    assert cells[9] == "11.6%"
    assert cells[10] == "完整 123/123"
    assert cells[11] == "16.7% (2/12)"
    assert cells[12] == "判不了3"
    assert cells[13] == ""

    # 成本未知 + 全判不了：成本/净/回报/保本必须显示「—」，不是 ¥0
    bad = {
        "lot": "七星彩", "type": "胆拖", "baseline": None,
        "all": {"n": 0, "na": 86, "wins": 0, "rate": None, "cost": 0.0,
                "prize": 0.0, "net": None, "roi": None, "breakeven": None,
                "cost_known_n": 0, "cost_unknown": 0, "periods": 41,
                "field_total": 0, "field_complete_n": 0,
                "field_missing": {"confidence": 0, "crowd_risk": 0,
                                  "coverage": 0, "hit_type": 0}},
        "recent10": {"n": 0, "na": 0, "periods": 0, "field_total": 0,
                     "field_complete_n": 0, "field_missing": {}},
        "recent50": {"n": 0, "na": 0, "periods": 0, "field_total": 0,
                     "field_complete_n": 0, "field_missing": {}},
    }
    cells = mw.format_ticket_ledger_row(bad)
    assert cells[3] == "判不了86"
    assert cells[4] == "—"
    assert cells[5] == "—"
    assert cells[6] == "—"
    assert cells[7] == "—"
    assert cells[8] == "—"
    assert cells[9] == "—"
    assert cells[10] == "—"
    assert cells[11] == "无样本"
    assert cells[12] == "无样本"
    assert cells[13] == "判不了86"

    detail = mw.format_ticket_ledger_detail(bad)
    assert "已选：七星彩 · 胆拖" in detail
    assert "判不了 86 注不计入中奖率分母" in detail
    assert "数据完整度：无样本" in detail
    assert "小样本提醒" in detail
    assert "保本线=平均每票成本÷平均中奖奖金" in detail
    idle = mw.format_ticket_ledger_detail(None)
    assert "口径：" in idle and "不代表本系统预测力" in idle


def test_gui_tab_wired_and_methods_exist():
    import io

    src = io.open(MAIN, encoding="utf-8").read()
    assert 'self._bottom_nb.add(self._ledger_tab, text="票型账本")' in src
    assert "self._build_ticket_ledger_panel(self._ledger_tab)" in src
    assert "build_ticket_type_ledger" in src
    assert '("票型账本", self._show_ticket_ledger)' in src
    from gui import main_window as mw
    for name in ("_build_ticket_ledger_panel", "_render_ticket_ledger",
                 "_on_ledger_select", "_show_ticket_ledger"):
        assert hasattr(mw.App, name), "缺少方法 %s" % name
    assert "tree.bind('<<TreeviewSelect>>', self._on_ledger_select)" in src


def test_real_panel_builds_14_columns_and_renders_rows():
    import tkinter as tk
    from gui import main_window as mw

    root = tk_root_or_skip()
    try:
        frame = tk.Frame(root)
        frame.pack(fill=tk.BOTH, expand=True)
        app = mw.App.__new__(mw.App)
        app.preds = [_rec("福彩3D", "组六复式(5码)", 2026001, "win",
                          cost=20.0, prize_amount=173)]
        mw.App._build_ticket_ledger_panel(app, frame)
        tree = app._ledger_tree
        assert len(tree["columns"]) == 14
        iids = tree.get_children()
        assert len(iids) == 1
        vals = tree.item(iids[0], "values")
        assert len(vals) == 14, vals
        assert vals[0] == "福彩3D" and vals[2] == "1注/1期"
        body = app._ledger_detail.get("1.0", "end")
        assert "共 1 行" in body and "口径：" in body
    finally:
        root.destroy()


class _FakeTree:
    def __init__(self):
        self.rows = []
        self._sel = ()

    def winfo_exists(self):
        return True

    def get_children(self):
        return [r[0] for r in self.rows]

    def delete(self, iid):
        self.rows = [r for r in self.rows if r[0] != iid]

    def insert(self, parent, index, iid=None, values=None):
        self.rows.append((iid, tuple(values)))
        return iid

    def selection(self):
        return self._sel

    def selection_set(self, iid):
        self._sel = (iid,)


class _FakeApp:
    def __init__(self, tree, detail, preds):
        self._ledger_tree = tree
        self._ledger_detail = detail
        self.preds = preds
        self._ledger_rows_by_iid = {}


def test_render_ledger_rows_and_selection_detail():
    import tkinter as tk
    from gui import main_window as mw

    root = tk_root_or_skip()
    try:
        detail = tk.Text(root, height=6)
        detail.configure(state='disabled')
        tree = _FakeTree()
        preds = [_rec("福彩3D", "组六复式(5码)", 2026001, "win",
                      cost=20.0, prize_amount=173)]
        obj = _FakeApp(tree, detail, preds)
        mw.App._render_ticket_ledger(obj)
        assert len(tree.rows) == 1
        vals = tree.rows[0][1]
        assert vals[0] == "福彩3D" and vals[1] == "组六复式(5码)"
        assert vals[3] == "100.0% (1/1)", vals
        body = detail.get("1.0", "end")
        assert "共 1 行" in body and "口径：" in body

        tree.selection_set(tree.rows[0][0])
        mw.App._on_ledger_select(obj)
        body = detail.get("1.0", "end")
        assert "已选：福彩3D · 组六复式(5码)" in body, body
        assert "全历史：100.0% (1/1)" in body
        assert "近10期：100.0% (1/1)" in body
        assert "近50期：100.0% (1/1)" in body
    finally:
        root.destroy()


def test_render_failure_is_visible_not_blank():
    import tkinter as tk
    from gui import main_window as mw

    root = tk_root_or_skip()
    try:
        detail = tk.Text(root, height=6)
        detail.configure(state='disabled')
        tree = _FakeTree()
        obj = _FakeApp(tree, detail, [])
        real = mw.build_ticket_type_ledger

        def boom(preds):
            raise RuntimeError("台账读坏了")

        mw.build_ticket_type_ledger = boom
        try:
            mw.App._render_ticket_ledger(obj)
        finally:
            mw.build_ticket_type_ledger = real
        body = detail.get("1.0", "end")
        assert "生成失败" in body and "台账读坏了" in body, body
        assert tree.rows == []
    finally:
        root.destroy()


def test_tab_change_renders_ledger_only_on_ledger_tab():
    import tkinter as tk
    from tkinter import ttk
    from gui import main_window as mw

    root = tk_root_or_skip()
    try:
        nb = ttk.Notebook(root)
        other = tk.Frame(nb)
        rep = tk.Frame(nb)
        ledger = tk.Frame(nb)
        nb.add(other, text="运行日志")
        nb.add(rep, text="今日战报")
        nb.add(ledger, text="票型账本")
        nb.pack()

        calls = []

        class Obj:
            _bottom_nb = nb
            _report_tab = rep
            _ledger_tab = ledger

            def _render_today_report(self):
                calls.append("report")

            def _render_ticket_ledger(self):
                calls.append("ledger")

        obj = Obj()
        nb.select(other)
        mw.App._on_bottom_tab_changed(obj)
        assert calls == []
        nb.select(rep)
        mw.App._on_bottom_tab_changed(obj)
        assert calls == ["report"]
        nb.select(ledger)
        mw.App._on_bottom_tab_changed(obj)
        assert calls == ["report", "ledger"]
    finally:
        root.destroy()
