"""JS-20261205-24：大脑 last_updated 必须是时间，不是计数；坏值不显示。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))

from gui.main_window import build_brain_status_text  # noqa: E402


def test_bad_legacy_value_not_shown():
    """历史坏值（纯数字计数）不得显示成"最近 5013"。"""
    state = {"total_reviews": 1014, "strategy_weights": {"A": {}},
             "last_updated": "5013"}
    txt = build_brain_status_text(state)
    assert "5013" not in txt, "坏值被当成时间显示了: %s" % txt


def test_real_timestamp_shown():
    """真实时间戳要正常显示。"""
    state = {"total_reviews": 1014, "strategy_weights": {"A": {}},
             "last_updated": "2026-12-05 08:10:00"}
    txt = build_brain_status_text(state)
    assert "2026-12-05" in txt


def test_empty_updated_ok():
    state = {"total_reviews": 5, "strategy_weights": {}, "last_updated": ""}
    txt = build_brain_status_text(state)
    assert "大脑已学 5 次复盘" in txt
    assert "最近" not in txt


def test_no_reviews_message():
    assert "尚未复盘学习" in build_brain_status_text({"total_reviews": 0})


def test_smart_brain_writes_timestamp_not_count():
    """源码层面：learn_from_review 不得再把 last_updated 赋成计数。"""
    src = open(os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
        "engines", "smart_brain.py"), encoding="utf-8").read()
    assert 'self.state["last_updated"] = str(total)' not in src, \
        "仍在把计数当时间"
    assert 'self.state["last_updated"] = str(len(self.history))' not in src, \
        "仍在把计数当时间"
