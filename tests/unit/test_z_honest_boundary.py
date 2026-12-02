# -*- coding: utf-8 -*-
"""旋转矩阵/缩水页面的诚实边界回归（JS-20261203-02）。

网上集思广益结论（新浪/福彩网/TrueSight/LottoWise/覆盖设计资料）：
覆盖设计是真数学，但只保证"号池命中时的奖级覆盖"，不提高中奖率/期望；
杀号冷热是赌徒谬误+幸存者偏差。页面必须把边界讲清，不许暗示提高中奖率。
"""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


def test_rotation_matrix_page_states_honest_boundary():
    src = _read("frontend/lottery/rotation-matrix.html")
    assert "先看清楚" in src
    assert "覆盖设计" in src
    assert "不能提高" in src and "中奖概率" in src
    assert "期望收益" in src
    assert "独立随机" in src
    assert "1/17,721,088" in src, "真概率要从真源口径，不含编造"


def test_filter_panel_page_states_honest_boundary():
    src = _read("frontend/lottery/filter-panel.html")
    assert "先看清楚" in src
    assert "不能提高中奖率" in src
    assert "误杀" in src, "过滤的副作用必须说清"
    assert "独立随机" in src
    assert "不可信" in src, "精准杀号/必中公式必须点名不可信"


def test_no_false_claim_in_pages():
    """页面不许出现"提高中奖率"这类承诺（"不能提高"中的否定句除外）。"""
    for rel in ("frontend/lottery/rotation-matrix.html",
                "frontend/lottery/filter-panel.html"):
        src = _read(rel)
        for line in src.splitlines():
            if "提高中奖率" in line:
                assert "不能" in line or "无法" in line or "不会" in line, \
                    "%s 出现无否定的中奖率承诺: %s" % (rel, line.strip())
