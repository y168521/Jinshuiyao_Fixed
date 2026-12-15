# -*- coding: utf-8 -*-
"""JS-20261215-24：事后复查清单（闭环最后一层）测试。"""
import importlib.util
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "tools"))
_spec = importlib.util.spec_from_file_location("post_check_ut", os.path.join(ROOT, "tools", "post_check.py"))
pc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pc)


def test_add_and_due_pending(tmp_path):
    store = str(tmp_path / "待复查清单.json")
    it = pc.add("情绪日报18:30自动触发是否rc=0", "2026-12-15 19:05",
                how="Get-ScheduledTaskInfo rc + deliverables 当日文件",
                js="JS-20261215-20", path=store, now="2026-12-15 13:30")
    assert it["id"].startswith("PC-20261215-")
    assert it["status"] == "pending"
    assert pc.due_pending(path=store, now="2026-12-15 19:00") == []
    due = pc.due_pending(path=store, now="2026-12-15 19:05")
    assert [x["id"] for x in due] == [it["id"]]


def test_done_removes_from_due(tmp_path):
    store = str(tmp_path / "待复查清单.json")
    it = pc.add("明天基金日报是否正常", "2026-12-16 09:30", path=store, now="2026-12-15 13:30")
    pc.mark_done(it["id"], "rc=0，68s 出报告", path=store, now="2026-12-16 09:40")
    assert pc.due_pending(path=store, now="2026-12-16 10:00") == []
    assert pc.load(path=store)["items"][0]["status"] == "done"


def test_empty_result_rejected(tmp_path):
    store = str(tmp_path / "待复查清单.json")
    it = pc.add("测试项四个字", "2026-12-15 19:05", path=store, now="2026-12-15 13:30")
    try:
        pc.mark_done(it["id"], "", path=store)
        assert False, "空结果必须被拒"
    except ValueError:
        pass


def test_new_id_sequence(tmp_path):
    store = str(tmp_path / "待复查清单.json")
    a = pc.add("第一项测试内容", "2026-12-15 19:05", path=store, now="2026-12-15 13:30")
    b = pc.add("第二项测试内容", "2026-12-15 20:05", path=store, now="2026-12-15 13:30")
    assert a["id"] != b["id"]
    assert a["id"].endswith("01") and b["id"].endswith("02")


def test_health_watch_registers_post_check():
    import health_watch as hw
    assert "check_post_check_due" in hw.OPS_CHECKS
    assert hw.CHECK_SCOPE.get("check_post_check_due") == "ops"
