# -*- coding: utf-8 -*-
"""合并单注（可选第 4 注）回归（JS-20261211-04）。

铁律：不提高中奖率；只保证①共识号优先②绝不与已有注重复③合法。
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from engines.merge_ticket import merge_single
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
