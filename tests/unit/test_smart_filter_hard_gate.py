# -*- coding: utf-8 -*-
"""统一筛选硬闸回归（JS-20261225-01）。

用户 2026-12-25 质疑「今日预测出来的号码没有经过严格筛选」：
  1) 复式/胆拖/合并单注/补位单注绕过 `_smart_check`，SmartFilter 判拒的票仍发出；
  2) 非双色球/大乐透直接 return True，七乐彩/快乐8/3D/排列三/七星彩等于没筛；
  3) 3D/排列三补位只凑总注数3，`_generate_single` 25% 出组三，实测3注全组三。

这里钉死：坏样本必被拒、生成出的票必过统一闸、3D/排列三 3注内 1组三+2组六。
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from engines.format_gen import FormatGen
from engines.merge_ticket import coverage_single, merge_single
from models.lottery_data import Data


def _fg(lot):
    return FormatGen(lot, kill=set(), hot={}, history=Data.load(lot), hot_window=20)


def test_today_dlt_dantuo_and_merged_bypass_rejected():
    fg = _fg("大乐透")
    # 今日 08:11 批次 D_+胆拖：展开后 4 单注 SmartFilter 全部不达标
    bad_dantuo = "[前区胆:02,03 拖:05,07,11,19] [后区胆:06 拖:04]"
    assert fg._ticket_passes_filter(bad_dantuo, "胆拖") is False
    # 今日 B_+合并单注：和值偏低 + 25-35 空区，合并分=92>40
    assert fg._smart_check("01,02,06,11,15+04,08") is False
    # 正常但不极端的票仍应通过（防止闸门一刀切）
    assert fg._smart_check("02,07,13,18,26+03,09") is True


def test_today_ssq_dantuo_fushi_bypass_rejected():
    fg = _fg("双色球")
    bad_dantuo = "[胆:13,22]拖:02,04,07,08,10+12"
    assert fg._ticket_passes_filter(bad_dantuo, "胆拖") is False
    bad_fushi = "02,07,10,14,15,16,23+12"
    assert fg._ticket_passes_filter(bad_fushi, "复式") is False
    assert fg._smart_check("03,08,15,21,26,31+07") is True


def test_gen_output_compound_and_dantuo_all_pass_filter():
    for lot in ("双色球", "大乐透"):
        fg = _fg(lot)
        fg.play_plan = [{"type": "复式", "count": 1, "config": {}},
                        {"type": "胆拖", "count": 1, "config": {}},
                        {"type": "单注", "count": 3, "config": {}}]
        res = fg.gen()
        assert res.get("复式"), lot
        assert res.get("胆拖"), lot
        for t in res["复式"]:
            assert fg._ticket_passes_filter(t, "复式"), (lot, t)
        for t in res["胆拖"]:
            assert fg._ticket_passes_filter(t, "胆拖"), (lot, t)
        for t in res["单注"]:
            assert fg._smart_check(t), (lot, t)


def test_service_merge_and_coverage_bad_ticket_not_emitted(monkeypatch):
    """服务层合并/补位单注必须过筛选闸；坏样本即使被返回也不能发出。"""
    import engines.merge_ticket as mt
    from engines.prediction_service import PredictionService
    bad = "01,02,06,11,15+04,08"
    monkeypatch.setattr(mt, "merge_single", lambda *a, **k: bad)
    monkeypatch.setattr(mt, "coverage_single", lambda *a, **k: bad)
    svc = PredictionService(evolve=None, brain=None)
    res = svc.generate("大乐透", play_plan=[{"type": "单注", "count": 3, "config": {}}],
                       merge_single=True, coverage_single=True)
    assert res.get("success") is True
    tickets = res.get("tickets") or {}
    assert not tickets.get("合并单注"), "被拒合并单注仍被发出"
    assert not tickets.get("补位单注"), "被拒补位单注仍被发出"


def test_non_ssq_dlt_shape_rules_now_active():
    qlc = _fg("七乐彩")
    assert qlc._smart_check("03,07,11,17,21,25,29+01") is False   # 7码全奇
    assert qlc._smart_check("02,05,10,11,12,13,25+01") is False   # 4连号
    qxc = _fg("七星彩")
    assert qxc._smart_check("07,05,04,00,04,04+04") is False      # 整票 4 个 04
    assert qxc._smart_check("02,05,08,02,02,02+00") is False      # 主区 4 个 02
    assert qxc._smart_check("09,04,09,07,06,09+04") is True       # 最多 3 个 09，不误杀
    d3 = _fg("福彩3D")
    assert d3._smart_check("00,00,00") is False                    # 豹子号
    assert d3._smart_check("01,02,03") is True


def test_3d_mix_guarantee_replaces_all_zu3():
    from engines.prediction_service import ensure_3d_single_mix

    class FakeFG:
        def __init__(self):
            self.seq = ["05,05,07", "01,03,08", "02,04,09", "03,03,06"]

        def _generate_single(self):
            return self.seq.pop(0) if self.seq else "06,07,08"

    tickets = {"单注": ["01,01,00", "02,01,01", "06,06,03"]}  # 今日 3D A 的坏样本
    ensure_3d_single_mix(tickets, "福彩3D", FakeFG(), max_total=3)
    out = tickets["单注"]

    def form(t):
        d = [int(x) for x in t.split(",")]
        return len(set(d))

    assert len(out) == 3
    assert sum(1 for t in out if form(t) == 2) >= 1
    assert sum(1 for t in out if form(t) == 3) >= 2
    assert len(set(out)) == 3


def test_kl8_sum_threshold_matches_real_distribution():
    """快乐8选十理论均值405/sd≈68.7：正常高和值不被误杀，极端高和值仍被拒。"""
    kl8 = _fg("快乐8")
    normal_high = "21,28,35,39,42,49,56,63,70,77"   # 和值 480
    assert sum(int(x) for x in normal_high.split(",")) == 480
    assert kl8._smart_check(normal_high) is True
    extreme = "71,72,73,74,75,76,77,78,79,80"      # 和值 755，十连号
    assert kl8._smart_check(extreme) is False


def test_merge_single_fallback_finds_passing_candidate():
    """JS-20261225-01 实测坏样本：3 注共识号多个不达标，旧换号只换1个会返回None。"""
    ts = ["03,10,18,24,27,30+02", "05,08,11,14,17,25+04", "03,04,06,09,19,32+16"]
    fg = _fg("双色球")
    got = merge_single("双色球", ts, {}, validator=fg._smart_check)
    assert got and got not in ts and fg._smart_check(got)


def test_service_3d_single_mix_end_to_end():
    from engines.prediction_service import PredictionService
    svc = PredictionService(evolve=None, brain=None)
    plan = [{"type": "单注", "count": 3, "config": {}}]
    for _ in range(3):
        res = svc.generate("福彩3D", play_plan=plan)
        ts = (res.get("tickets") or {}).get("单注", [])
        assert len(ts) == 3
        forms = []
        for t in ts:
            d = [int(x) for x in t.split(",")]
            forms.append(len(set(d)))
        assert forms.count(2) >= 1 and forms.count(3) >= 2, ts


def test_qxc_fushi_and_dantuo_compound_filtered():
    """JS-20261225-02：七星彩复式/胆拖也要展开逐单注过闸，不再整体放行。"""
    qxc = _fg("七星彩")
    bad_fushi = "00,00,01,00/03,01/08,01+00"   # 展开含 00 出现 4 次的单注
    assert qxc._ticket_passes_filter(bad_fushi, "复式") is False
    good_fushi = "01/02,03,04,05,06,07+08"
    assert qxc._ticket_passes_filter(good_fushi, "复式") is True
    bad_dantuo = "[胆:09,02,02,02]拖:02/08,05/08+11"
    assert qxc._ticket_passes_filter(bad_dantuo, "胆拖") is False
    good_dantuo = "[胆:01,02,03,04]拖:05/06,07/08+09"
    assert qxc._ticket_passes_filter(good_dantuo, "胆拖") is True


def test_3d_direct_smart_check_and_hot_freq_direct_gated():
    """JS-20261225-02：3D/排列三直选推荐与 _gen_3d_hot_freq 分支必须过同一道闸。"""
    d3 = _fg("福彩3D")
    assert d3._smart_check("000") is False              # 豹子直选拒
    assert d3._smart_check("00,00,01") is False          # 和值极端尾部拒
    assert d3._smart_check("358") is True               # 普通直选放行
    assert d3._ticket_passes_filter("358", "直选") is True
    assert d3._ticket_passes_filter("000", "直选") is False
    assert d3._smart_check("12") is False               # 残缺输入 fail-closed
    fg = FormatGen("福彩3D", kill=set(), hot={}, history=Data.load("福彩3D"), hot_window=20,
                   play_plan=[{"type": "单注", "count": 3, "config": {}},
                              {"type": "复式", "count": 1, "config": {"digit_count": 5}}],
                   position_aware=True)
    for _ in range(10):
        res = fg._gen_3d_hot_freq()
        for t in res.get("直选推荐", []):
            assert fg._smart_check(t), t
            assert len(set(t)) > 1, t
        for t in res.get("单注", []):
            assert fg._smart_check(t), t
        for t in res.get("复式", []):
            assert fg._ticket_passes_filter(t, "复式"), t


def test_3d_direct_backfills_when_top_candidates_rejected(monkeypatch):
    """JS-20261226-01：直选候选前几条被_smart_check拒后必须继续补位到5条。

    复现 12-26 20:21：旧代码只取 top_n=5，若前3条是豹子/和值极端被拒就只剩2条。
    """
    import engines.reposition_engine as re_mod
    orig = re_mod.RepositionEngine.reposition

    def fake_reposition(self, top_n=5):
        good = orig(self, top_n=20)
        bad = [
            {"nums": (9, 9, 9), "score": 100.0, "reason": "豹子(应拒)"},
            {"nums": (8, 9, 9), "score": 99.0, "reason": "和值26(应拒)"},
            {"nums": (9, 8, 9), "score": 98.0, "reason": "和值26(应拒)"},
        ]
        return bad + good

    monkeypatch.setattr(re_mod.RepositionEngine, "reposition", fake_reposition)
    fg = FormatGen("福彩3D", kill=set(), hot={}, history=Data.load("福彩3D"), hot_window=20,
                   play_plan=[{"type": "单注", "count": 3, "config": {}}],
                   position_aware=True)
    res = fg._gen_3d_hot_freq()
    directs = res.get("直选推荐", [])
    assert len(directs) == 5, directs
    assert all(fg._smart_check(t) for t in directs), directs


def test_3d_single_mix_fallback_when_generator_biased():
    """JS-20261226-01：_generate_single 被偏置到只出重复票时，仍须补齐2注组六。"""
    from engines.prediction_service import ensure_3d_single_mix

    fg = _fg("福彩3D")
    fg._generate_single = lambda: "07,01,07"  # 永远重复已有组三 → 原 _gen("zu6") 30次全失败
    tickets = {"单注": ["07,01,07", "02,03,05"]}
    ensure_3d_single_mix(tickets, "福彩3D", fg, max_total=3)
    out = tickets["单注"]

    def form(t):
        return len({int(x) for x in t.split(",")})

    assert len(out) == 3, out
    assert [form(t) for t in out].count(2) == 1 and [form(t) for t in out].count(3) == 2, out
    assert all(fg._smart_check(t) for t in out), out
    assert len(set(out)) == 3


def test_dlt_fushi_succeeds_after_more_than_30_retries(monkeypatch):
    """JS-20261226-01：大乐透6+2复式前30次全不达标时，第31次合格仍应发出。"""
    fg = FormatGen("大乐透", kill=set(), hot={}, history=Data.load("大乐透"), hot_window=50)
    bad = "01,02,03,04,05,06+01,02"
    good = "02,14,17,26,29,31+01,09"
    assert fg._ticket_passes_filter(bad, "复式") is False
    assert fg._ticket_passes_filter(good, "复式") is True
    calls = {"n": 0}

    def fake_make_fushi(cfg):
        calls["n"] += 1
        return good if calls["n"] > 30 else bad

    monkeypatch.setattr(fg, "_make_fushi", fake_make_fushi)
    fg.play_plan = [{"type": "复式", "count": 1, "cost": 12,
                     "config": {"red_extra": 1, "blue_extra": 0}}]
    res = fg.gen()
    assert res.get("复式") == [good], res.get("复式")
    assert calls["n"] == 31


def test_smart_filter_tail_rule_reachable_only_for_kl8():
    """JS-20261226-01：同尾>4 对双色球/大乐透/七乐彩不可达（死规则），快乐8仍生效。"""
    from filters.smart_filter import SmartFilter

    ssq = SmartFilter(Data.load("双色球"), "双色球")
    assert ssq._tail_capacity == 4
    assert ssq.score_tail([1, 11, 21, 31, 2, 12]) == 0        # 4同尾，默认阈值4不触发
    assert ssq.score_tail([1, 11, 21, 31, 2, 12], max_tail=3) == 15  # 阈值3时仍可达

    dlt = SmartFilter(Data.load("大乐透"), "大乐透")
    assert dlt._tail_capacity == 4
    assert dlt.score_tail([5, 15, 25, 35, 1]) == 0

    qlc = SmartFilter(Data.load("七乐彩"), "七乐彩")
    assert qlc._tail_capacity == 3
    assert qlc.score_tail([1, 11, 21, 2, 3, 4, 5]) == 0

    kl8 = SmartFilter(Data.load("快乐8"), "快乐8")
    assert kl8._tail_capacity == 8
    assert kl8.score_tail([1, 11, 21, 31, 41, 2, 3, 4, 5, 6]) == 15  # 5同尾>4仍扣分
