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


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
