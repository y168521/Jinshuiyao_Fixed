# -*- coding: utf-8 -*-
"""JS-20261215-22：ops.py --close 收口自动生成物（白名单）。

事故：用户问"7 个未提交文件谁遗留的"——ops --close 的 round 生成 pattern_library/agenda/
file_knowledge_index，加自动同步的 知识网关索引.md、调度器的 strategy_ledger/attribution，
都不在提交里躺着。现由 _commit_generated_artifacts 按白名单 add+commit。
"""
import importlib.util
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "tools"))
_spec = importlib.util.spec_from_file_location("ops_ut", os.path.join(ROOT, "tools", "ops.py"))
ops = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ops)


def test_generated_artifacts_are_whitelisted():
    for rel in ("knowledge/pattern_library.json", "tools/agenda.md", "知识网关索引.md",
                "金水谣数据/strategy_ledger.json",
                "金水谣数据/attribution/crowd_cost_大乐透.json",
                "金水谣数据/attribution/attribution_20261215_090705.json",
                "金水谣数据/log/file_knowledge_index.json"):
        assert ops._is_generated_artifact(rel) is True, rel


def test_source_files_are_not_whitelisted():
    for rel in ("tools/check_trail_compliance.py", "core/infra/scheduler.py",
                "AI协作交接中心.md", "tests/unit/test_ops_generated_artifacts.py"):
        assert ops._is_generated_artifact(rel) is False, rel
