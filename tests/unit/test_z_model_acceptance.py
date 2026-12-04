"""JS-20261205-17：P6 验收脚本——自动项必须全过，人工项必须如实标注。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))

from tools import verify_model_acceptance as va  # noqa: E402


def test_all_auto_checks_pass():
    """8 个自动验收项必须全过。"""
    for vid, name, fn in va.CHECKS:
        ok, detail = fn()
        assert ok, "%s %s 未通过: %s" % (vid, name, detail)


def test_main_returns_zero():
    assert va.main() == 0


def test_manual_items_are_declared_not_hidden():
    """人工项必须显式声明，不能假装自动通过（防自欺）。"""
    assert len(va.MANUAL_ITEMS) >= 5
    for vid, name, why in va.MANUAL_ITEMS:
        assert why, "%s 人工项缺少说明" % vid


def test_auto_and_manual_cover_v1_to_v14():
    """V1-V14 应全部被覆盖（自动或人工），不许漏项。"""
    auto_ids = {vid for vid, _, _ in va.CHECKS}
    manual_ids = {vid for vid, _, _ in va.MANUAL_ITEMS}
    covered = auto_ids | manual_ids
    # V2b 是 V2 的补充，归一化
    norm = {v.rstrip("b") for v in covered}
    for i in range(1, 15):
        assert str(i) in norm or ("V%d" % i) in norm, "V%d 未被任何验收项覆盖" % i
