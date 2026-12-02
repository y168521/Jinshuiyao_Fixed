# -*- coding: utf-8 -*-
"""避撞单注历史记录回归（JS-20261202-01）。

用户问"历史记录在哪里看"——数据一直在独立库里，界面没入口。
本测试钉死：历史列表按期号倒序、核对走官方奖级（基准期之后才认）、
界面真接了历史按钮/摘要/速查按钮，空白被真实数据填掉。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))

from gui.main_window import build_crowd_history_rows  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

TICKETS = [
    {"date": "2026-11-30", "lot": "七乐彩", "nums": "01,11,13,18,20,24,29",
     "base_period": "2026137", "risk": "低", "shape": {"和值": 116}},
    {"date": "2026-12-02", "lot": "福彩3D", "nums": "679",
     "base_period": "2026321", "risk": "低", "shape": {"和值": 22}},
]


def test_history_sorted_date_desc_and_fields_present():
    """历史按日期倒序；日期/彩种/号码/基准期/核对结果/形态都要有。"""
    draws = {
        # 真实开奖号（2026138 七乐彩：03,05,11,12,21,23,29）
        "七乐彩": [{"period": "2026137", "nums": "02,05,06,08,16,19,28"},
                  {"period": "2026138", "nums": "03,05,11,12,21,23,29"}],
        "福彩3D": [{"period": "2026321", "nums": "1,2,3"}],
    }
    rows = build_crowd_history_rows(TICKETS, lambda lot: draws.get(lot, []))
    assert len(rows) == 2
    assert rows[0]["日期"] == "2026-12-02" and rows[1]["日期"] == "2026-11-30"
    assert rows[0]["核对结果"] == "待开奖", "基准期之后无开奖→待开奖，不许编"
    # JS-20261203-06：样本 01,11,13,18,20,24,29 与开奖 03,05,11,12,21,23,29 只中 2 个号；
    # 官方七乐彩最低奖需中 4 个基本号，故必须判未中奖。
    # （旧期望"中/六等奖¥10"是被写低 3 档的规则带出来的假中奖，已随规则修正）
    assert rows[1]["核对结果"] == "未中奖", "中 2 个号按官方七乐彩规则不算中奖"
    assert rows[1]["核对期号"] == "2026138"
    assert "¥10" not in rows[1]["奖金"], "未中奖不该出现奖金金额"
    assert "和值116" in rows[1]["形态"]


def test_history_callable_without_tickets():
    """不传 tickets 时从独立库读，绝不写预测库。"""
    rows = build_crowd_history_rows()
    assert isinstance(rows, list)
    assert all(isinstance(r, dict) for r in rows)


def test_history_wired_into_gui_and_empty_spaces_filled():
    """历史入口/摘要/日志摘要必须真接进 GUI，不是口头承诺。"""
    src = open(os.path.join(ROOT, "gui", "main_window.py"),
               encoding="utf-8").read()
    assert "def _show_crowd_history" in src and "📜 历史记录" in src, \
        "历史记录必须有可见入口"
    assert "def _refresh_crowd_history_summary" in src
    assert "self._refresh_crowd_history_summary()" in src, "摘要必须被调用"
    assert "def _refresh_log_data_summary" in src and "本地开奖库" in src, \
        "日志标题右侧空白必须填真实条数"
    assert "check_ticket(t, load_draws(lot) or [])" in src, \
        "核对必须复用官方判定，不许另写口径"
    assert "predictions.json" not in src.split("def build_crowd_history_rows")[1] \
                                      .split("def _prize_text")[0], \
        "历史列表绝不写预测库"


def test_history_real_win_still_shows_seventh_prize():
    """中 4 个基本号必须能显示七等奖 ¥5（防止修正后把真实中奖也吃掉）。"""
    tickets = [
        {"date": "2026-11-30", "lot": "七乐彩", "nums": "03,05,11,12,01,02,04",
         "base_period": "2026137", "risk": "低", "shape": {"和值": 38}},
    ]
    draws = {
        "七乐彩": [{"period": "2026137", "nums": "02,05,06,08,16,19,28"},
                  {"period": "2026138", "nums": "03,05,11,12,21,23,29"}],
    }
    rows = build_crowd_history_rows(tickets, lambda lot: draws.get(lot, []))
    assert rows[0]["核对结果"].startswith("中"), "中 4 个号必须判中奖"
    assert "七等奖" in rows[0]["核对结果"] or "七等奖" in rows[0]["奖金"]
    assert "¥5" in rows[0]["奖金"]
