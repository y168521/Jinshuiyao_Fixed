"""JS-20261203-05：UI 布局闸门必须「喂坏代码报错、喂好代码放行」。

沿用 JS-20261130-15 的教训：把外部调研到的布局结论只写进记忆/文档，
不会自动拦住下一次犯错；能静态判定的必须做成提交前闸门，且闸门本身
要能被测试证明有效（否则闸门自己就是摆设）。
"""
import os
import re
import sys

import pytest

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from tools.check_ui_layout_rules import check_src, run  # noqa: E402


def _src():
    with open(os.path.join(_ROOT, "gui", "main_window.py"), encoding="utf-8") as f:
        return f.read()


def test_real_source_is_clean():
    """当前真实源码必须放行（否则闸门天天拦提交，会被绕过）。"""
    assert check_src(_src()) == []
    assert run() == []


@pytest.mark.parametrize("mutate,expect", [
    # 窄列写回 60px → 「组六复式」被切半字
    (lambda s: s.replace('("type", "类型", 120)', '("type", "类型", 60)'),
     "窄列 type"),
    # 去掉列宽自适应钩子 → 窗口放大缩小不再重算
    (lambda s: s.replace(
        "tree_box.bind('<Configure>', self._auto_resize_pred_columns)", ""),
     "<Configure>"),
    # 去掉首次初始化 → winfo_width 初始为 1，列宽永远不对
    (lambda s: s.replace(
        "self.root.after(80, self._auto_resize_pred_columns)", ""),
     "首次布局"),
    # 明细列数不再动态算 / 重排
    (lambda s: s.replace("def crowd_detail_cols", "def _unused_crowd_detail_cols"),
     "crowd_detail_cols"),
    (lambda s: s.replace(
        "self._crowd_detail.bind('<Configure>', self._relayout_crowd_detail)", ""),
     "重排"),
    # 写死 3 列回来 → 2048 窗口右侧又空 700 多 px
    (lambda s: s + "\n# regression: row=idx // 3, column=idx % 3\n",
     "写死 3 列"),
    # 号码列不封顶 / 封顶过大 → 839px 巨列
    # JS-20261207-01：原变异写死 "NUMS_CAP = 460"，产品把上限调到 780 后变异
    # 变成空操作，测试报的是"变异没生效"而不是闸门失效。改成按模式替换，
    # 只绑定"必须存在 NUMS_CAP 且 < 800"这条规则，不绑定具体数值。
    (lambda s: re.sub(r"NUMS_CAP\s*=\s*\d+", "", s, count=1), "NUMS_CAP"),
    (lambda s: re.sub(r"NUMS_CAP\s*=\s*\d+", "NUMS_CAP = 900", s, count=1), "800"),
    # 表格区不再作为分隔条上栏 → 放大表格失效/底部被挤
    (lambda s: s.replace(
        "self._main_paned.add(table_frame, weight=3)",
        "self._main_paned.add(table_frame, weight=0)"),
     "表格区"),
    # 底部权重被压成 0 → 底部被挤没
    (lambda s: s.replace(
        "self._main_paned.add(self._bottom_frame, weight=2)",
        "self._main_paned.add(self._bottom_frame, weight=0)"),
     "底部区"),
    # 空白区不接真实留档 / 不说明开奖日 → 用户以为七星彩漏了
    (lambda s: s.replace("build_other_lot_archive_rows", "_unused_archive"),
     "真实留档"),
    (lambda s: s.replace("今日只列开奖彩种", "今日避撞单注"),
     "只列今日开奖彩种"),
    # 大脑状态从窗口消失 → 用户以为智能大脑没用过
    (lambda s: s.replace("build_brain_status_text", "_unused_brain_text"),
     "智能大脑"),
    # 高频操作被删 → 违反 NN/g 渐进披露初始层
    (lambda s: s.replace('"避撞单注", self.gen_crowd_ticket', ""),
     "高频操作"),
])
def test_bad_source_is_rejected(mutate, expect):
    """每一种退化都要被闸门抓住，且变异确实生效了。"""
    src = _src()
    bad = mutate(src)
    assert bad != src, "变异没生效，测试是假的"
    errs = check_src(bad)
    assert errs, "坏代码被放行了：%s" % expect
    assert any(expect in e for e in errs), (
        "没抓到预期规则 %r，实际错误：%s" % (expect, errs))


def test_gate_never_silently_passes_on_broken_syntax():
    """源码语法坏掉也要如实报错，不许静默放行。"""
    errs = check_src("def broken(:\n    pass")
    assert errs
    assert any("AST 解析失败" in e for e in errs), (
        "语法坏掉必须如实报错；实际：%s" % errs)
