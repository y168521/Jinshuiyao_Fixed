# -*- coding: utf-8 -*-
"""对奖台：大字判定 + 奖级高亮 + 预测右键入口（JS-20261209-06）。"""
import io
import os

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MAIN = os.path.join(ROOT, "gui", "main_window.py")


def test_verdict_highlight_and_entry_are_wired():
    src = io.open(MAIN, encoding="utf-8").read()
    for token in ("_pq_verdict", "_pq_highlight_tier", "_pq_hit_text",
                  "_pq_from_prediction", "拿去对奖"):
        assert token in src, "缺少对奖台关键接线：%s" % token


def test_hit_text_counts_zones():
    from gui.main_window import App
    txt = App._pq_hit_text("双色球", "01,02,03,04,05,06+07",
                           "01,02,10,11,12,13+07")
    assert "主区命中 2" in txt, txt
    assert "副区命中 1" in txt, txt


def test_qxc_compact_is_split_by_position():
    """七星彩 '347155' 必须按 6 位拆，不能当成一个整数 347155。"""
    from gui.main_window import App
    txt = App._pq_hit_text("七星彩", "347155+07", "03,04,07,02,00,00+07")
    assert "主区命中 3" in txt, txt
