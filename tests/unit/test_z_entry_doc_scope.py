"""JS-20261205-26：入口文档口径闸门——金水谣是模型/七域，不是彩票预测系统。

真实事故：文末已升级"金水谣模型"，开头速览卡仍是"彩票预测系统已跑通"，
新 AI 读开头被带偏，把彩票当成整个项目（用户当场纠正两次）。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))
sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "tools"))

import check_recurring_pitfalls as c  # noqa: E402

BAD = """# 金水谣项目 · AI协作交接中心

> 交接本

**一句话现状**：彩票预测系统已跑通；已用 4932 条实测证明"开奖不可预测"。
"""

GOOD = """# 金水谣模型 · AI协作交接中心

> 交接本

**一句话现状**：**金水谣模型 = 整个项目的数字分身**，覆盖七个域（彩票/股票/基金/足球/音乐/创作/拼多多视频）。
"""


def _write(tmp, text, root=True):
    p = os.path.join(str(tmp), "AI协作交接中心.md")
    open(p, "w", encoding="utf-8").write(text)
    return str(tmp)


def test_bad_scope_is_blocked(tmp_path):
    """坏样本：旧口径（彩票预测系统）必须被拦。"""
    base = _write(tmp_path, BAD)
    errs = c.check_entry_doc_scope(base, base)
    assert len(errs) >= 3, "坏样本应报多条，实际 %d: %s" % (len(errs), errs)
    joined = " ".join(errs)
    assert "彩票预测系统" in joined
    assert "金水谣项目" in joined


def test_good_scope_passes(tmp_path):
    """好样本：模型/七域口径必须放行。"""
    base = _write(tmp_path, GOOD)
    errs = c.check_entry_doc_scope(base, base)
    assert errs == [], "好样本被误报: %s" % errs


def test_real_repo_passes():
    """真实仓库当前必须通过（口径已修）。"""
    errs = c.check_entry_doc_scope()
    assert errs == [], "真实仓库口径有问题: %s" % errs


def test_title_must_say_model(tmp_path):
    """标题仍写"金水谣项目"要单独报出。"""
    base = _write(tmp_path, "# 金水谣项目 · 说明\n\n七域 金水谣模型\n")
    errs = c.check_entry_doc_scope(base, base)
    assert any("标题" in e for e in errs), errs
