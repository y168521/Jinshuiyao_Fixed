"""JS-20261205-04：决策卡字段闸门——旧卡祖父条款、新卡必须有反事实+置信度。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))

from tools import check_decision_fields as cdf  # noqa: E402


def test_real_cards_pass():
    assert cdf.check() == []


def test_old_cards_grandfathered(tmp_path):
    """旧卡缺字段不追究（祖父条款）。"""
    p = tmp_path / "ai_decisions.md"
    p.write_text("### 2026-12-01 旧卡\n- 做了什么：随便写\n", encoding="utf-8")
    assert cdf.check(str(p)) == []


def test_new_card_without_counterfactual_is_blocked(tmp_path):
    """闸门不能是摆设：新卡缺反事实必须报红。"""
    p = tmp_path / "ai_decisions.md"
    p.write_text("### 2026-12-05 新卡\n- 做了什么：改了东西\n- 置信度：高\n",
                 encoding="utf-8")
    errs = cdf.check(str(p))
    assert errs and any("反事实" in e for e in errs), errs


def test_new_card_with_aliases_passes(tmp_path):
    """允许别名：'被否决'+'把握' 也算合规，避免字面对抗。"""
    p = tmp_path / "ai_decisions.md"
    p.write_text("### 2026-12-05 新卡\n- 被否决方案：A\n- 把握：高，因为实测\n",
                 encoding="utf-8")
    assert cdf.check(str(p)) == []
