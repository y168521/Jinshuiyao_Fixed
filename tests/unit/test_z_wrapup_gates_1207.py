# -*- coding: utf-8 -*-
"""JS-20261207-01：收工门禁自身的"喂坏样本必须红"回归测试。

背景：这套检查器长期没有单测，改坏了也没人发现——本轮实测发现 4 条永远红、
8 条永远绿/假绿。这里锁住三个最容易再犯的点：
  1. 核心文件地图必须递归扫子包（core 拆包后只扫顶层 = 永远绿）；
  2. 总索引"表格覆盖"必须命中主汇总表表头（随便一张表提一句 = 假绿）；
  3. 明细块要能识别本项目真实格式「- 编号：JS-...」（只认 ### 标题 = 恒红）。
另加一条关键文件完整性：哈希不符必须红，不能静默 continue。
"""
import os
import sys
from unittest.mock import patch

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from tools.wrapup import (  # noqa: E402
    base, checks_infra, checks_quality, checks_security, checks_workflow)


def _last_result():
    return base._results[-1]


def test_file_map_scan_is_recursive():
    """必须扫到子包文件（拆包后 core/ 顶层只剩 __init__.py）。"""
    found = checks_infra._scan_map_files()
    assert "core/infra/scheduler.py" in found, "核心文件地图没递归，core 子包永远查不到"
    assert "core/ai/ai_agent.py" in found


def test_file_map_reports_new_unregistered_file():
    """喂一个基线里没有、AGENTS 也没登记的文件，必须红。"""
    probe = os.path.join(ROOT, "core", "ai", "zz_gate_probe_1207.py")
    with open(probe, "w", encoding="utf-8") as f:
        f.write("# probe\n")
    try:
        base._results.clear()
        checks_infra.check_file_map()
        name, passed, detail = _last_result()
        assert passed is False, "新增未登记文件必须红"
        assert "zz_gate_probe_1207.py" in detail
    finally:
        os.remove(probe)
    base._results.clear()
    checks_infra.check_file_map()
    assert _last_result()[1] is True


def test_js_in_table_requires_main_summary_header():
    """主汇总表行才算覆盖；其它表里提一句编号不算。"""
    text = (
        "| 编号 | 日期 | 主题 | 经手AI | 关键改动 | 验证 | 关联 | 成熟度 |\n"
        "| --- | --- | --- | --- | --- | --- | --- | --- |\n"
        "| JS-20261207-99 | 12-07 | x | opencode | y | z | w | verified |\n"
        "\n"
        "| 名称 | 值 |\n"
        "| --- | --- |\n"
        "| JS-20261207-98 | 随便提一句 |\n"
    )
    assert checks_workflow._is_js_in_table(text, "JS-20261207-99") is True
    assert checks_workflow._is_js_in_table(text, "JS-20261207-98") is False


def test_extract_block_supports_bullet_number_format():
    """本项目总索引用「- 编号：JS-...」，必须能抽出整块（否则字段检查恒红）。"""
    text = (
        "- 编号：JS-20261207-97\n"
        "- 改动文件：a.py\n"
        "- 验证：通过\n"
        "- 被否决方案：无\n"
        "- 人工介入触发：无\n"
        "- 成熟度：verified\n"
        "- 编号：JS-20261207-96\n"
        "- 改动文件：b.py\n"
    )
    block = checks_workflow._extract_js_entry_block(text, "JS-20261207-97")
    assert "a.py" in block and "成熟度" in block
    assert "b.py" not in block, "块边界识别错误，会把下一条也吞进来"


def test_mindmap_ids_ignore_model_names(tmp_path):
    """GLM-4-32B-0414 / GLM-Z1-9B 是模型名，不是脑图编号，不能报黄。

    旧正则 `M-([^\\s/|]+)-(\\d+)` 会把模型名切成 `M-4-32B-0414`、`M-Z1-9`
    当编号校验，白名单被迫塞 "4"/"4-9B" 来凑绿（且对不上，等于假绿）。
    """
    trace = tmp_path / "trace.md"
    trace.write_text(
        "| JS-1 | 用了 GLM-4-32B-0414 和 GLM-Z1-9B 两个模型 |\n"
        "| JS-2 | M-架构-001 对应节点存在 |\n"
        "| JS-3 | 叙述句：M-编号检查把模型名（GLM-4-32B-0414）当编号，已修 |\n",
        encoding="utf-8")
    with patch.object(checks_quality, "TRACE_FILE", str(trace)):
        base._results.clear()
        checks_quality.check_mindmap_ids("2026-12-07")
    _, passed, detail = _last_result()
    assert passed is True
    assert "所有M-编号格式正确" in detail, "模型名被误当成 M-编号报黄"


def test_mindmap_ids_still_flag_real_bad_domain(tmp_path):
    """真乱写领域必须报黄（防止把正则改太松导致漏检）。"""
    trace = tmp_path / "trace.md"
    trace.write_text("| JS-1 | M-瞎写-001 |\n", encoding="utf-8")
    with patch.object(checks_quality, "TRACE_FILE", str(trace)):
        base._results.clear()
        checks_quality.check_mindmap_ids("2026-12-07")
    _, passed, detail = _last_result()
    assert "待确认" in detail, "真正的乱写领域必须报黄"


def test_file_integrity_red_on_hash_mismatch():
    """关键文件哈希不符必须红（原实现缺文件/缺基线键仍报绿）。"""
    rel = base.CRITICAL_CONFIG_FILES[0]
    fake_baseline = {r: "deadbeef" for r in base.CRITICAL_CONFIG_FILES}
    fake_baseline[rel] = "deadbeef"
    with patch.object(checks_security, "_load_file_hash_baseline",
                      return_value=fake_baseline):
        base._results.clear()
        checks_security.check_file_integrity()
    name, passed, detail = _last_result()
    assert passed is False, "哈希不符却报绿，等于关键文件被改也看不见"
    assert "哈希变化" in detail


# ---------------------------------------------------------------------------
# JS-20261207-06：--skip-tests 不许自称"全绿"，也不许刷新文件哈希基线
# ---------------------------------------------------------------------------
def _all_green_results():
    return [("甲检查", True, "ok"), ("乙检查", True, "ok")]


def test_skip_tests_is_not_reported_as_green():
    """没跑测试却报"全绿，可以收工"= 假绿，必须改成如实提示且不刷基线。"""
    from tools import wrapup_check

    plan = wrapup_check._summary_plan(_all_green_results(), tests_ran=False)
    text = "\n".join(plan["lines"])
    assert plan["rc"] == 0, "跳过测试不该阻断（刚跑过全量的人要能用）"
    assert plan["refresh"] is False, "未跑测试时刷新基线=把未验证改动吸进基线"
    assert "未跑测试" in text, "必须明说本次没跑测试"
    assert "全绿" not in text, "没跑测试还敢说全绿，就是假绿"
    assert "不能据此收工" in text


def test_tests_ran_and_green_refreshes_baseline():
    """真跑过测试且全绿 → 才是真的全绿，允许刷新基线。"""
    from tools import wrapup_check

    plan = wrapup_check._summary_plan(_all_green_results(), tests_ran=True)
    text = "\n".join(plan["lines"])
    assert plan["rc"] == 0
    assert plan["refresh"] is True
    assert "全绿" in text
    assert "未跑测试" not in text


def test_red_still_blocks_even_if_tests_ran():
    """有红灯时永远是红灯，不能因为跑过测试就放行。"""
    from tools import wrapup_check

    results = _all_green_results() + [("丙检查", False, "坏了")]
    plan = wrapup_check._summary_plan(results, tests_ran=True)
    assert plan["rc"] == 1
    assert plan["refresh"] is False
    assert any("丙检查" in l for l in plan["lines"])


def test_summary_counts_checks_not_records():
    """同一项检查的"警告+结论"两条记录只能算一项，否则数字会随跑法漂移。"""
    from tools import wrapup_check

    results = [("同一项", True, "(警告) x"), ("同一项", True, "ok"),
               ("另一项", True, "ok")]
    plan = wrapup_check._summary_plan(results, tests_ran=True)
    text = "\n".join(plan["lines"])
    assert "3/3 条记录通过" in text
    assert "2 项检查" in text, "项数必须按去重后的检查名统计"


# ---------------------------------------------------------------------------
# JS-20261207-06：总索引条目的 `## JS-xxx 标题` 格式必须能被抽到字段
# ---------------------------------------------------------------------------
def test_trace_entry_with_h2_heading_is_recognized(tmp_path):
    """`## JS-xxx 标题` 写的条目字段齐全，不能被判成"缺字段"（纯假红）。"""
    from tools.wrapup import checks_workflow

    trace = tmp_path / "trace.md"
    trace.write_text(
        "## JS-20261207-99 某条目\n"
        "- 改动文件：engines/x.py\n"
        "- 验证：3 项全绿\n"
        "- 被否决方案：另一种写法会让红灯变绿\n"
        "- 人工介入触发：偏差均值 <0.9 时停下查公式\n"
        "- 成熟度：verified\n"
        "- 关联：JS-20261207-06\n",
        encoding="utf-8")
    with patch.object(checks_workflow, "TRACE_FILE", str(trace)):
        base._results.clear()
        checks_workflow.check_trace_field_completeness("2026-12-07")
    _, passed, detail = _last_result()
    assert passed is True, detail


def test_trace_entry_missing_field_is_still_red(tmp_path):
    """字段真缺时必须红（防止把抽块改太松导致漏检）。"""
    from tools.wrapup import checks_workflow

    trace = tmp_path / "trace.md"
    trace.write_text(
        "## JS-20261207-98 缺字段的条目\n"
        "- 改动文件：engines/x.py\n"
        "- 验证：3 项全绿\n",
        encoding="utf-8")
    with patch.object(checks_workflow, "TRACE_FILE", str(trace)):
        base._results.clear()
        checks_workflow.check_trace_field_completeness("2026-12-07")
    _, passed, detail = _last_result()
    assert passed is False, "字段真缺却报绿，等于字段检查形同虚设"
    assert "JS-20261207-98" in detail


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
