# -*- coding: utf-8 -*-
"""概率真源与预算诚实提示回归（JS-20261203-01）。

发现旧硬编码表 3 处错数（排列三/七乐彩/快乐8），改为从 config.LOTTERY_RULES
单一口径算。预算输入框接真源显示"能买几注/头奖仍不中多少"（视频3.4数学）。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))

from utils.jackpot_probability import all_lots_text, format_prob, jackpot_total  # noqa: E402
from gui.main_window import budget_reality_text  # noqa: E402
from engines.lottery_probability import ProbabilityEngine  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def test_red_blue_lots_match_existing_engine():
    """红蓝玩法必须与既有 ProbabilityEngine 一致（不造第二套口径）。"""
    for lot in ("双色球", "大乐透"):
        assert 1.0 / jackpot_total(lot) == ProbabilityEngine(lot).jackpot_prob()


def test_wrong_hardcoded_values_are_fixed():
    """旧表 3 处错数必须修正：排列三1/1000、七乐彩C(30,7)、快乐8 C(80,10)。"""
    assert jackpot_total("排列三") == 1000
    assert jackpot_total("七乐彩") == 2035800
    assert jackpot_total("快乐8") == 1646492110120
    assert jackpot_total("双色球") == 17721088
    assert jackpot_total("大乐透") == 21425712
    text = all_lots_text()
    assert "1/1,000" in text and "1/2,035,800" in text
    assert "选号方式不改概率" in text and "不预测下一期" in text


def test_unknown_lot_never_fabricates():
    """未知彩种返回 None / 暂缺文案，绝不编概率。"""
    assert jackpot_total("不存在的彩种") is None
    assert format_prob("不存在的彩种").find("暂缺") >= 0


def test_budget_reality_matches_video_math():
    """预算提示与视频核算一致：1000元(500注)大乐透仍不中 99.9977%。"""
    txt = budget_reality_text(1000, "大乐透")
    assert "≈500注" in txt and "99.9977%" in txt, txt
    assert "≈74注" in budget_reality_text(149, "双色球")
    assert budget_reality_text(0, "双色球") is None


def test_prob_button_and_budget_wired_into_gui():
    """概率按钮与预算提示必须真接进 GUI，不留写死字符串。"""
    src = open(os.path.join(ROOT, "gui", "main_window.py"),
               encoding="utf-8").read()
    prob = src[src.index("def show_prob"):src.index("# --------", src.index("def show_prob"))]
    assert "format_prob" in prob and "all_lots_text" in prob
    assert "LOTTERY_PROBS" not in prob, "不许再读写死的错误概率表"
    assert "self._budget_prob_label" in src and "budget_reality_text" in src
    assert "self._refresh_budget_reality" in src
    assert "lot_var.trace_add" in src, "换彩种时概率提示要跟着变"
