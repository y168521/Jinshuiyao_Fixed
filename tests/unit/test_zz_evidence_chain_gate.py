# -*- coding: utf-8 -*-
"""JS-20261215-15 证据链闸门：先喂坏样本证明会红（不能只是摆设）。"""
import os
import sys
import tempfile
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.abspath(os.path.join(_HERE, "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from tools.check_evidence_chain import (  # noqa: E402
    check_file, is_analysis_doc, parse_fields, extract_block,
)

GOOD = """# 某某口播提炼与核查

正文...

<!-- EVIDENCE_CHAIN
视角数: 2
视角来源: 数据质量专家; 策略有效性专家
证据行号: domains/foo.py:12; tools/bar.py:88
验证脚本: tools/research/verify_xxx.py
自检记录: 人造样本先自检通过(阳性[60]/阴性[80]均符合预期)
真实数据: 上证8771根真实日K(1990-2026)
多口径统计: 均值+中位+胜率三者并列,与基线对比
-->
"""


def check_text(text):
    fd, path = tempfile.mkstemp(suffix=".md")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        return check_file(path)
    finally:
        os.remove(path)


class TestEvidenceGate(unittest.TestCase):

    def test_good_block_passes(self):
        ok, why = check_text(GOOD)
        self.assertTrue(ok, "完整证据链应通过：%s" % why)

    def test_no_block_fails(self):
        ok, why = check_text("# 提炼\n\n没有任何证据块")
        self.assertFalse(ok)
        self.assertTrue(any("缺少" in w for w in why))

    def test_missing_field_fails(self):
        bad = GOOD.replace("验证脚本: tools/research/verify_xxx.py\n", "")
        ok, why = check_text(bad)
        self.assertFalse(ok)
        self.assertTrue(any("缺字段：验证脚本" in w for w in why), why)

    def test_placeholder_field_fails(self):
        bad = GOOD.replace("真实数据: 上证8771根真实日K(1990-2026)",
                           "真实数据: 待补")
        ok, why = check_text(bad)
        self.assertFalse(ok)
        self.assertTrue(any("糊弄" in w for w in why), why)

    def test_single_view_fails(self):
        bad = GOOD.replace("视角数: 2", "视角数: 1")
        ok, why = check_text(bad)
        self.assertFalse(ok)
        self.assertTrue(any("视角数必须>=2" in w for w in why), why)

    def test_fake_line_number_fails(self):
        bad = GOOD.replace("证据行号: domains/foo.py:12; tools/bar.py:88",
                           "证据行号: 我看了代码觉得没问题")
        ok, why = check_text(bad)
        self.assertFalse(ok)
        self.assertTrue(any("文件:行号" in w for w in why), why)

    def test_only_mean_fails(self):
        bad = GOOD.replace("多口径统计: 均值+中位+胜率三者并列,与基线对比",
                           "多口径统计: 均值跑赢基线")
        ok, why = check_text(bad)
        self.assertFalse(ok)
        self.assertTrue(any("中位" in w for w in why), why)

    def test_no_selfcheck_fails(self):
        bad = GOOD.replace("自检记录: 人造样本先自检通过(阳性[60]/阴性[80]均符合预期)",
                           "自检记录: 没自检直接跑了")
        ok, why = check_text(bad)
        self.assertFalse(ok)
        self.assertTrue(any("自检" in w for w in why), why)

    def test_trigger_scope(self):
        """只触发分析类文档；普通代码/数据不误伤。"""
        self.assertTrue(is_analysis_doc("docs/口播提炼与核查.md"))
        self.assertTrue(is_analysis_doc("docs/数据验证.md"))
        self.assertFalse(is_analysis_doc("domains/stock/domain.py"))
        self.assertFalse(is_analysis_doc("金水谣数据/data.json"))


if __name__ == "__main__":
    unittest.main()


class TestEvidenceGateMain(unittest.TestCase):
    """main() 输出健壮性：原因形态(list/str)都要能正常打印，不崩。"""

    def test_missing_file_reports_reason_not_crash(self):
        from tools.check_evidence_chain import main
        import io as _io
        import contextlib
        buf = _io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = main(["--file", "/no/such/file_evidence_chain.md"])
        out = buf.getvalue()
        self.assertEqual(rc, 1, "不存在文件必须阻断")
        self.assertIn("读文件失败", out, "报不出原因=静默失败的反面")
        self.assertNotIn("Traceback", out, "不能崩栈")


class TestEvidenceBlockExtraction(unittest.TestCase):
    """正文里的示例块不能抢先匹配真证据块（工具自欺防线）。"""

    def test_example_block_before_real_block(self):
        doc = """# 文档

正文里写个示例：<!-- EVIDENCE_CHAIN ... -->

""" + GOOD
        ok, why = check_text(doc)
        self.assertTrue(ok, "应跳过示例块、取到真证据块：%s" % why)
