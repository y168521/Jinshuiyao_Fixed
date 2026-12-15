# -*- coding: utf-8 -*-
"""JS-20261215-16：今日提交的每个 JS 编号必须四处齐全（先红后绿）。

背景（2026-12-15 留痕复盘查出）：
  - 总索引汇总表：12-15 全天只有 07/08/09 三行，01/03/04/05/10~15/16-01/17-01 共 14 个编号缺行；
  - JS-20261215-02 做了事三件套全无；
  - JS-20261215-06 是悬空号（只有 git 提交信息里有）；
  - 经验箱缺 JS-20261215-13 条目；
  而旧门禁只查"今天有没有任意一条登记"——以上一个都没拦住。

本文件钉住新闸 `check_js_matrix`：四处（交接中心 bullet / 总索引汇总行 /
总索引明细段 / 经验箱）缺一即 FAIL，简写 `12/13` 不算 13 有记录。
"""
import importlib.util
import os

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
P = os.path.join(ROOT, "tools", "check_trail_compliance.py")


def _load():
    spec = importlib.util.spec_from_file_location("check_trail_compliance_ut", P)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ctc = _load()


def _mk(tmp_path, center="", idx="", exp=""):
    (tmp_path / "AI协作交接中心.md").write_text(center, encoding="utf-8")
    (tmp_path / "工作留痕总索引.md").write_text(idx, encoding="utf-8")
    logd = tmp_path / "金水谣数据" / "log"
    logd.mkdir(parents=True, exist_ok=True)
    (logd / "经验收集箱.md").write_text(exp, encoding="utf-8")
    return str(tmp_path)


def test_extract_slash_shorthand():
    """`JS-20261215-12/13` 必须展开成两个完整编号，否则 13 会被悄悄漏检。"""
    assert ctc.extract_js_ids("JS-20261215-12/13") == {
        "JS-20261215-12", "JS-20261215-13"}


def test_all_four_slots_pass(tmp_path):
    base = _mk(
        tmp_path,
        center="- **JS-20261215-99（测试）**：...\n",
        idx=("| JS-20261215-99 | 2026-12-15 | t | opencode | f | v | verified |\n"
             "\n## JS-20261215-99 测试\n- x\n"),
        exp="- 关联：JS-20261215-99。\n",
    )
    ok, msg, missing = ctc.check_js_matrix(ids=["JS-20261215-99"], base_dir=base)
    assert ok and not missing, msg


def test_missing_summary_row_is_caught(tmp_path):
    """坏样本：只有明细段没有汇总表行 —— 正是 12-15 里 10~15 等 8 个编号的原样。"""
    base = _mk(
        tmp_path,
        center="- **JS-20261215-98（测试）**\n",
        idx="## JS-20261215-98 测试\n",
        exp="JS-20261215-98\n",
    )
    ok, msg, missing = ctc.check_js_matrix(ids=["JS-20261215-98"], base_dir=base)
    assert not ok
    assert missing["JS-20261215-98"] == ["总索引汇总行"], missing


def test_missing_center_bullet_is_caught(tmp_path):
    """坏样本：03/04 等条目只在总索引里出现、交接中心没有 bullet。"""
    base = _mk(
        tmp_path,
        center="（这里没有这个编号的条目）\n",
        idx=("| JS-20261215-97 | t |\n\n## JS-20261215-97 x\n"),
        exp="见 JS-20261215-97。\n",
    )
    ok, msg, missing = ctc.check_js_matrix(ids=["JS-20261215-97"], base_dir=base)
    assert not ok
    assert "交接中心bullet" in missing["JS-20261215-97"]


def test_shorthand_in_exp_box_does_not_count(tmp_path):
    """坏样本：经验箱里只有 `JS-20261215-13` 的简写 `12/13` 不算 13 有记录。

    这正是 12-15 经验箱的真实缺陷：6004 行 `- 关联：JS-20261215-12/13。`
    字符串里并不含完整编号 JS-20261215-13。
    """
    base = _mk(
        tmp_path,
        center="- **JS-20261215-13（空头燃料）**\n",
        idx=("| JS-20261215-13 | t |\n\n## JS-20261215-13 空头燃料\n"),
        exp="- 关联：JS-20261215-12/13。\n",
    )
    ok, msg, missing = ctc.check_js_matrix(ids=["JS-20261215-13"], base_dir=base)
    assert not ok
    assert missing["JS-20261215-13"] == ["经验箱"], missing


def test_all_missing_reports_all_four(tmp_path):
    """坏样本：这个编号三件套全无（即 JS-20261215-06 原样）→ 四处全报缺。"""
    base = _mk(tmp_path, center="", idx="", exp="")
    ok, msg, missing = ctc.check_js_matrix(ids=["JS-20261215-06"], base_dir=base)
    assert not ok
    assert missing["JS-20261215-06"] == [
        "交接中心bullet", "总索引汇总行", "总索引明细段", "经验箱"]


def test_duplicate_bullet_flags_collision(tmp_path):
    """JS-20261215-22：同一编号出现 2 条交接中心 bullet = 两个会话撞号，必须报出来。"""
    base = _mk(
        tmp_path,
        center="- **JS-20261215-99（甲会话）**\n- **JS-20261215-99（乙会话）**\n",
        idx="| JS-20261215-99 | t |\n\n## JS-20261215-99 x\n",
        exp="JS-20261215-99\n",
    )
    ok, msg, missing = ctc.check_js_matrix(ids=["JS-20261215-99"], base_dir=base)
    assert not ok
    assert any("重复" in x and "撞号" in x for x in missing["JS-20261215-99"]), missing
