# -*- coding: utf-8 -*-
"""合并单注（可选第 4 注）回归（JS-20261211-04）。

铁律：不提高中奖率；只保证①共识号优先②绝不与已有注重复③合法。
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from engines.merge_ticket import coverage_single, merge_single
from engines.prediction_service import PredictionService
from utils.number_utils import validate_prediction


def test_ssq_merge_prefers_consensus_and_is_distinct():
    ts = ["01,02,03,04,05,06+07", "01,02,03,10,11,12+08", "01,02,13,14,15,16+07"]
    got = merge_single("双色球", ts)
    assert got and got not in ts
    assert validate_prediction("双色球", got)
    nums = [int(x) for x in got.split("+")[0].split(",")]
    assert {1, 2} <= set(nums), "共识号 01/02 必须优先"
    assert len(nums) == 6


def test_dlt_merge_keeps_two_back_numbers():
    ts = ["01,02,03,04,05+06,07", "01,02,10,11,12+06,08", "01,03,13,14,15+06,09"]
    got = merge_single("大乐透", ts)
    assert got and got not in ts
    assert validate_prediction("大乐透", got)
    assert len(got.split("+")[1].split(",")) == 2


def test_kl8_and_qlc_merge_valid():
    for lot, ts in (
        ("快乐8", ["01,02,03,04,05,06,07,08,09,10",
                  "01,02,03,11,12,13,14,15,16,17",
                  "01,02,18,19,20,21,22,23,24,25"]),
        ("七乐彩", ["01,02,03,04,05,06,07+08",
                   "01,02,03,10,11,12,13+09",
                   "01,02,14,15,16,17,18+08"]),
    ):
        got = merge_single(lot, ts)
        assert got and got not in ts
        assert validate_prediction(lot, got)


def test_fixed_payout_lots_have_no_merge():
    assert merge_single("福彩3D", ["1,2,3", "1,2,4", "1,3,5"]) is None
    assert merge_single("七星彩", ["3,6,5,7,1,4+3"]) is None


def test_service_merge_is_opt_in():
    svc = PredictionService(evolve=None, brain=None)
    plan = [{"type": "单注", "count": 3, "config": {}}]
    off = svc.generate("双色球", play_plan=plan)
    assert not off.get("tickets", {}).get("合并单注")
    on = svc.generate("双色球", play_plan=plan, merge_single=True)
    merged = on.get("tickets", {}).get("合并单注") or []
    assert len(merged) == 1 and merged[0] not in on["tickets"].get("单注", [])
    assert validate_prediction("双色球", merged[0])


def test_gui_wires_merge_checkbox():
    src = open(os.path.join(ROOT, "gui", "main_window.py"), encoding="utf-8").read()
    assert "self.merge_var = tk.BooleanVar(value=False)" in src
    assert 'text="合并单注(+2元)"' in src
    assert src.count("merge_single=self.merge_var.get()") >= 2


def test_coverage_single_prefers_uncovered_and_spreads():
    """补位单注：优先没被 3 注覆盖的号，且按区间分层，不能全挤一端。"""
    ts = ["01,02,03,04,05,06+07", "01,02,03,10,11,12+08", "01,02,13,14,15,16+07"]
    got = coverage_single("双色球", ts)
    assert got and got not in ts
    assert validate_prediction("双色球", got)
    used = set()
    for t in ts:
        used |= set(int(x) for x in t.split("+")[0].split(","))
    nums = [int(x) for x in got.split("+")[0].split(",")]
    assert len(set(nums) & used) <= 2, "补位应尽量选未覆盖号：%s vs used=%s" % (nums, used)
    assert max(nums) - min(nums) > 15, "分层取号应覆盖大跨度，不能全挤低端"


def test_qlc_coverage_special_stays_in_1_to_30():
    ts = ["01,02,03,04,05,06,07+08",
          "01,02,03,10,11,12,13+09",
          "01,02,14,15,16,17,18+20"]
    got = coverage_single("七乐彩", ts)
    assert got and got not in ts
    back = int(got.split("+")[1])
    assert 1 <= back <= 30
    assert validate_prediction("七乐彩", got)


def test_merge_does_not_duplicate_front_even_if_blue_differs():
    """只比前区：换一个号后落到另一注前区，也属于重复，必须继续换。"""
    ts = ["01,02,03,04,05,06+07",
          "01,02,03,04,05,07+08",
          "01,02,03,04,06,07+09"]
    got = merge_single("双色球", ts)
    assert got is None or [int(x) for x in got.split("+")[0].split(",")] not in (
        [1, 2, 3, 4, 5, 6], [1, 2, 3, 4, 5, 7], [1, 2, 3, 4, 6, 7])


def test_qlc_validate_rejects_overrange_special():
    assert validate_prediction("七乐彩", "01,02,03,04,05,06,07+30")
    assert not validate_prediction("七乐彩", "01,02,03,04,05,06,07+31")
    assert not validate_prediction("七乐彩", "00,02,03,04,05,06,07")


def test_service_coverage_is_opt_in_and_distinct():
    svc = PredictionService(evolve=None, brain=None)
    plan = [{"type": "单注", "count": 3, "config": {}}]
    on = svc.generate("双色球", play_plan=plan, coverage_single=True)
    cov = on.get("tickets", {}).get("补位单注") or []
    assert len(cov) == 1 and cov[0] not in on["tickets"].get("单注", [])
    assert validate_prediction("双色球", cov[0])


def test_gui_wires_coverage_checkbox():
    src = open(os.path.join(ROOT, "gui", "main_window.py"), encoding="utf-8").read()
    assert "self.coverage_var = tk.BooleanVar(value=False)" in src
    assert 'text="补位单注(+2元)"' in src
    assert src.count("coverage_single=self.coverage_var.get()") >= 2
