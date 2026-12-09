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
    """面板必须真接进底部：速览固定宽不再拉伸、对奖台与速览合并为页签。"""
    src = open(os.path.join(ROOT, "gui", "main_window.py"),
               encoding="utf-8").read()
    assert "def _build_prize_query" in src
    assert "self._build_prize_query()" in src, "面板必须真被调用，不做摆设"
    assert "stretch=False" in src, "速览列宽贴合内容，不再号码后面一大片空白"
    # 测试假设可证明错误（JS-20261209-07）：旧断言要求对奖台单独占一栏，
    # 但那会让「开奖速览 + 对奖台」并排重复占宽度、对奖台右侧留大片空白。
    # 现在合并为同一栏两个页签，两块都用满宽度，还省掉一条竖栏。
    assert 'self._right_nb.add(self._prize_tab, text="对奖台")' in src, \
        "对奖台应与开奖速览合并为同一栏页签"
    assert "self._right_nb.select(self._prize_tab)" in src, \
        "点开奖行要自动切到对奖台"
    # 查不到要如实提示，不许静默
    assert "查无此期" in src


def test_draw_and_prize_are_integrated_not_duplicated():
    """JS-20261202-02 整合：左看号选期、右对奖，不许两栏重复同一份数据。

    用户截图指出"这两个功能重复了，为什么不整合"。梳理结论：
      重复=彩种/期号/开奖号码/查开奖按钮（左表已有）
      独有=奖级对照/我的号码对一对（只有右边有）
    整合后右栏必须删掉重复的查询控件，改由点左行自动带入。
    """
    src = open(os.path.join(ROOT, "gui", "main_window.py"),
               encoding="utf-8").read()
    block = src[src.index("def _build_prize_query"):src.index("def _pq_wrap")]
    assert "最近开奖速查" not in block, "7个速查按钮与左表完全重复，必须删"
    assert "查开奖" not in block, "查开奖入口与左表重复，必须删"
    assert "对奖台" in block and "奖级对照" in block, "右栏只留独有的对奖功能"
    assert "查更早期号" in block, "左表只显示最近N期，更早期号入口是补充而非重复"
    assert "点左侧开奖行自动带入" in block, "彩种/期号由左栏带入，不再单独下拉选"
    # 联动必须真接线：单击左表行→对奖台带入
    assert "def _on_draw_select_for_prize" in src
    assert "self.draw_tree.bind('<<TreeviewSelect>>', self._on_draw_select_for_prize)" in src
    # 结果区不许再把开奖号码显示一遍（左表已有）
    # JS-20261207-01：JS-20261203-30 已把奖级搬进表格、结果区清空；
    # 原断言绑死一句文案 "startswith(奖级对照)"，实现一改就假红。改为验意图：
    query = src[src.index("def _pq_query"):src.index("def _pq_judge")]
    assert "_pq_fill_tiers(rules, lot)" in query, "奖级对照必须写入表格（唯一呈现处）"
    assert 'text=""' in query, "结果区必须清空，不再重复显示开奖号码/奖级"


ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
