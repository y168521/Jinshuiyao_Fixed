"""JS-20261205-05：角色登记闸门——登记路径真实、职责边界写全。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))

from tools import check_agent_roles as car  # noqa: E402


def test_real_role_table_is_clean():
    assert car.check() == []


def test_gate_rejects_missing_source(tmp_path):
    """闸门不能是摆设：登记一个不存在的源码路径必须报红。"""
    d = tmp_path / "Jinshuiyao_Fixed" / "agents"
    d.mkdir(parents=True)
    (d / "ROLES.md").write_text(
        "## 一、业务审查角色\n\n| 角色 | 真源码 | 职责 | 明确不做 |\n"
        "| A | `utils/not_exist.py` | 做事 | 不越界 |\n", encoding="utf-8")
    errs = car.check(str(tmp_path))
    assert errs and any("不存在" in e for e in errs), errs


def test_gate_rejects_missing_boundary(tmp_path):
    """闸门不能是摆设：角色没写"不做"边界必须报红。"""
    d = tmp_path / "Jinshuiyao_Fixed" / "agents"
    d.mkdir(parents=True)
    (d / "ROLES.md").write_text(
        "## 一、业务审查角色\n\n| 角色 | 真源码 | 职责 | 明确不做 |\n"
        "| A | 无 | 做事 | |\n", encoding="utf-8")
    errs = car.check(str(tmp_path))
    assert errs and any("边界不全" in e for e in errs), errs
