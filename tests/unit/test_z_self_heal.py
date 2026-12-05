"""JS-20261205-22：自主修复引擎——能发现、能安全修、修完验证、红线不动。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))

from tools import self_heal as sh  # noqa: E402


def test_detect_returns_three_buckets():
    safe, ask, never = sh.detect_issues()
    assert isinstance(safe, list)
    assert isinstance(ask, list)
    assert isinstance(never, list)
    # 红线区必须始终存在（提醒用户哪些绝不自动修）
    assert never, "红线区不能为空"


def test_redline_always_reported():
    _, _, never = sh.detect_issues()
    joined = " ".join(i.get("detail", "") + i.get("fix", "") for i in never)
    for word in ("算法", "删数据"):
        assert word in joined, "红线区应包含「%s」" % word


def test_detect_does_not_burn_fix_without_flag():
    """不带 --fix 时 heal 不执行修复（防误修）。"""
    safe, _, _ = sh.detect_issues()
    res = sh.heal(safe, do_fix=False)
    assert all(not r["fixed"] for r in res), "未加 --fix 却执行了修复"


def test_resolve_python_returns_existing():
    py = sh._resolve_python()
    assert py, "解释器探测为空"
    # 要么是有效文件，要么是当前解释器
    assert os.path.isfile(py) or py == sys.executable


def test_main_report_mode_runs():
    """报告模式能正常返回 0（不修）。
    用 argparse 默认参数模拟：临时替换 sys.argv 为只带脚本名。
    """
    old = sys.argv
    sys.argv = ["self_heal.py"]
    try:
        rc = sh.main()
        assert rc == 0
    finally:
        sys.argv = old


def test_optional_assets_not_flagged_as_problem():
    """可选资产（Skill备用区/蒸馏区）缺失不算问题，与 health_watch 口径一致。"""
    safe, _, _ = sh.detect_issues()
    names = " ".join(i.get("detail", "") for i in safe)
    assert "Skill备用区" not in names, "误把可选资产当问题"
    assert "Skill蒸馏区" not in names, "误把可选资产当问题"


def test_verify_after_runs():
    ok, msg = sh.verify_after()
    assert isinstance(ok, bool)
    assert msg
