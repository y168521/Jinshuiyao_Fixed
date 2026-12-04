"""JS-20261205-01：技能地图闸门——喂坏技能必须报红，真实状态必须放行。"""
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))

from tools import check_skill_map as csm  # noqa: E402


def test_real_skill_libraries_are_clean():
    assert csm.check() == []


def test_gate_rejects_unregistered_skill(tmp_path):
    """闸门不能是摆设：新建一个没登记的技能必须报红。"""
    wb = tmp_path / ".workbuddy" / "skills" / "jinshuiyao-brand-new"
    wb.mkdir(parents=True)
    (wb / "SKILL.md").write_text("# new\n", encoding="utf-8")
    oc = tmp_path / "Jinshuiyao_Fixed" / ".opencode" / "skills"
    oc.mkdir(parents=True)
    shutil.copy(os.path.join(csm.ROOT, "技能地图.md"), tmp_path / "技能地图.md")
    errs = csm.check(str(tmp_path))
    assert errs and any("未在技能地图" in e for e in errs), errs


def test_gate_rejects_empty_shell(tmp_path):
    """闸门不能是摆设：没有 SKILL.md 的空壳技能必须报红。"""
    wb = tmp_path / ".workbuddy" / "skills" / "jinshuiyao-empty-shell"
    wb.mkdir(parents=True)
    shutil.copy(os.path.join(csm.ROOT, "技能地图.md"), tmp_path / "技能地图.md")
    errs = csm.check(str(tmp_path))
    assert errs and any("缺 SKILL.md" in e for e in errs), errs
