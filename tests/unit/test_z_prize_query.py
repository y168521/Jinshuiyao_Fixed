# -*- coding: utf-8 -*-
"""历史开奖·查奖面板回归（JS-20261201-08）。

用户点名"收集的东西不够全面，比如查历史奖等等"。本面板补上这个缺口：
查任意一期开奖 + 官方奖级对照 + 自己的号码对一对。数据只走本地真源
（Data.load + config/lottery_prize_rules.json），查不到就说查不到，绝不编造。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))

from gui.main_window import find_draw_record, format_prize_brief, judge_my_ticket  # noqa: E402


ARR = [
    {"period": "2026136", "nums": "01,02,03,04,05,06+07", "time": "2026-11-27"},
    {"period": "2026137", "nums": "02,07,09,12,18,29+12", "time": "2026-11-30"},
]


def test_find_draw_record_latest_and_by_period():
    """期号留空=最新一期；按期号能查到；查不到返回 None（不编数据）。"""
    assert find_draw_record(ARR, "")["period"] == "2026137"
    assert find_draw_record(ARR, "2026136")["period"] == "2026136"
    assert find_draw_record(ARR, "9999999") is None
    assert find_draw_record([], "") is None


def test_brief_shows_real_draw_and_official_tiers():
    """摘要必须含真实开奖号+开奖日期，奖级对照来自规则真源（浮动/固定分开显示）。"""
    rec = find_draw_record(ARR, "2026137")
    brief = format_prize_brief("双色球", rec)
    assert brief is not None
    assert "第2026137期" in brief and "2026-11-30开奖" in brief
    assert "02,07,09,12,18,29+12" in brief
    assert "一等奖" in brief and "六等奖" in brief
    assert "浮动" in brief and "¥3,000" in brief, "浮动奖与固定奖要区分显示"


def test_brief_honest_when_no_record_or_no_rule():
    """查无此期返回 None；无规则彩种写"暂缺"，绝不编奖级。"""
    assert format_prize_brief("双色球", None) is None
    brief = format_prize_brief("不存在彩种", find_draw_record(ARR, ""))
    assert brief is not None and "暂缺" in brief


def test_judge_my_ticket_reuses_official_judge():
    """对奖复用 judge_prize（官方奖级单一真源），中/未中/无输入三态。"""
    win = judge_my_ticket("双色球", "02,07,09,12,18,29+12",
                          "02,07,09,12,18,29+12")
    assert win["status"] == "win" and "一等奖" in win["msg"]
    lose = judge_my_ticket("双色球", "01,03,05,07,09+11",
                           "02,07,09,12,18,29+12")
    assert lose["status"] == "lose"
    assert judge_my_ticket("双色球", "  ", "02,07,09,12,18,29+12") is None


def test_query_panel_is_wired_into_gui():
    """面板必须真接进底部三栏：速览固定宽不再拉伸、查奖面板吃剩余宽度。"""
    src = open(os.path.join(ROOT, "gui", "main_window.py"),
               encoding="utf-8").read()
    assert "def _build_prize_query" in src
    assert "self._build_prize_query()" in src, "面板必须真被调用，不做摆设"
    assert "stretch=False" in src, "速览列宽贴合内容，不再号码后面一大片空白"
    assert "self._prize_query_host.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)" \
        in src, "查奖面板吃掉速览省下的横向空间"
    # 查不到要如实提示，不许静默
    assert "查无此期" in src


ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
