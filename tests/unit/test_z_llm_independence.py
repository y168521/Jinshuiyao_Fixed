"""JS-20261205-21：大模型依赖自检——核心算法不得硬依赖 AI，AI 增强必须有降级。

概念纠正：金水谣模型=整个项目（七域），彩票只是其中一部分。
本测试保证"脱离大模型不会停摆"这个结论有据可查、可防回退。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))

from tools import verify_llm_independence as vl  # noqa: E402


def test_core_algorithm_has_no_ai_dependency():
    """核心算法区不得 import ai_service（否则断了大模型会停摆）。"""
    ok, errs = vl.check_core_independence()
    assert ok, "核心算法硬依赖大模型: %s" % errs


def test_all_ai_enhancements_have_fallback():
    """AI 增强区必须有降级痕迹（模板/规则/except）。"""
    ok, errs = vl.check_enhancements_have_fallback()
    assert ok, "AI 增强缺降级: %s" % errs


def test_seven_domains_classified():
    """七域必须都能分类（用了AI/没用AI），不能漏。"""
    rows = vl.check_domain_ai_usage()
    assert len(rows) == 7, "七域应全部列出，实际 %d" % len(rows)
    names = {r[0] for r in rows}
    assert names == {"彩票", "股票", "基金", "足球", "音乐", "创作", "拼多多视频"}


def test_main_returns_pass():
    assert vl.main() == 0, "自检应通过（无硬依赖）"


def test_ast_detection_catches_real_dependency(tmp_path):
    """坏样本：伪造一个 import ai_service 的核心文件，检测必须抓到。"""
    p = tmp_path / "fake_core.py"
    p.write_text("from core.ai.ai_service import get_ai_service\n", encoding="utf-8")
    assert vl._imports_ai_service(str(p)) is True


def test_ast_detection_ignores_clean_file(tmp_path):
    """好样本：不含 ai_service 的文件不应误报。"""
    p = tmp_path / "clean.py"
    p.write_text("import os\nprint('hi')\n", encoding="utf-8")
    assert vl._imports_ai_service(str(p)) is False
