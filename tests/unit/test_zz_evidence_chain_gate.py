# -*- coding: utf-8 -*-
"""JS-20261215-15/17 证据链闸门：先喂坏样本证明会红（不能只是摆设）。

JS-20261215-17 加强：2026-12-15 实测发现旧闸门是"格式闸"——一份 7 行糊弄块
（视角来源=我自己 / 证据行号=a.py:1(不存在) / 验证脚本=没脚本 / 自检记录=已通过。/
真实数据=我编的 / 多口径统计=均值 中位 胜率）直接 rc=0 过关。
本次把每条都升级为**真实核验**，并把集思广益落到有据可查的 CR 台账。
"""
import json
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.abspath(os.path.join(_HERE, "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import tools.check_evidence_chain as cec  # noqa: E402
from tools.check_evidence_chain import (  # noqa: E402
    check_file, is_analysis_doc, parse_fields, extract_block,
)

CR_ID = "CR-20261215-99"
CR_GOOD = {
    "id": CR_ID,
    "topic": "测试议题：一个好样本",
    "status": "closed",
    "js": "JS-20261215-99",
    "views": [
        {"perspective": "数据质量", "model": "m-one",
         "opinion": "观点一：" + "这是一条足够长的独立意见，用来满足有效性校验的最低字数要求。" * 2, "chars": 60, "error": None},
        {"perspective": "反方", "model": "m-two",
         "opinion": "观点二：" + "这是一条来自另一个模型的独立意见，用来满足有效性校验的最低字数要求。" * 2, "chars": 60, "error": None},
    ],
    "verdicts": [
        {"idx": 0, "verdict": "采纳", "evidence": "tools/collective_review.py:1",
         "verify": "pytest -q", "result": "ok"},
        {"idx": 1, "verdict": "证伪", "evidence": "tools/collective_review.py:2",
         "verify": "pytest -q", "result": "实测相反"},
    ],
}

GOOD = """# 某某口播提炼与核查

正文...

<!-- EVIDENCE_CHAIN
视角数: 2
视角来源: 数据质量专家; 策略有效性专家
证据行号: tools/check_evidence_chain.py:1; tools/collective_review.py:1
验证脚本: tests/unit/test_zz_evidence_chain_gate.py
自检记录: 人造样本先自检通过(阳性[60]/阴性[80]均符合预期)
真实数据: 上证8771根真实日K(1990-2026)
多口径统计: 均值+8.2%/中位-1.1%/胜率39~42%,与基线对比
证伪记录: 放量上涨必起爆被真实K线证伪(放量上涨次日胜率39~42%)
审议编号: CR-20261215-99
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
    """用临时集合目录提供一张合规的 CR 记录，隔离真实台账。"""

    def setUp(self):
        self._tmp = tempfile.mkdtemp()
        with open(os.path.join(self._tmp, CR_ID + ".json"), "w", encoding="utf-8") as f:
            json.dump(CR_GOOD, f, ensure_ascii=False)
        self._p = patch.object(cec, "COLLECTIVE_DIR", self._tmp)
        self._p.start()

    def tearDown(self):
        self._p.stop()
        import shutil
        shutil.rmtree(self._tmp, ignore_errors=True)

    def test_good_block_passes(self):
        ok, why = check_text(GOOD)
        self.assertTrue(ok, "完整证据链应通过：%s" % why)

    def test_no_block_fails(self):
        ok, why = check_text("# 提炼\n\n没有任何证据块")
        self.assertFalse(ok)
        self.assertTrue(any("缺少" in w for w in why))

    def test_missing_field_fails(self):
        bad = GOOD.replace("验证脚本: tests/unit/test_zz_evidence_chain_gate.py\n", "")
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
        bad = GOOD.replace("证据行号: tools/check_evidence_chain.py:1; tools/collective_review.py:1",
                           "证据行号: 我看了代码觉得没问题")
        ok, why = check_text(bad)
        self.assertFalse(ok)
        self.assertTrue(any("文件:行号" in w for w in why), why)

    def test_only_mean_fails(self):
        bad = GOOD.replace("多口径统计: 均值+8.2%/中位-1.1%/胜率39~42%,与基线对比",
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

    # ── JS-20261215-17 新增：旧闸门挡不住的"瞎写"必须被拦 ──
    def test_single_view_source_fails(self):
        bad = GOOD.replace("视角来源: 数据质量专家; 策略有效性专家", "视角来源: 我自己")
        ok, why = check_text(bad)
        self.assertFalse(ok)
        self.assertTrue(any("视角来源须 >=2 个不同来源" in w for w in why), why)

    def test_nonexistent_evidence_file_fails(self):
        bad = GOOD.replace("证据行号: tools/check_evidence_chain.py:1; tools/collective_review.py:1",
                           "证据行号: a.py:1")
        ok, why = check_text(bad)
        self.assertFalse(ok)
        self.assertTrue(any("证据文件不存在" in w for w in why), why)

    def test_out_of_range_line_fails(self):
        bad = GOOD.replace("证据行号: tools/check_evidence_chain.py:1; tools/collective_review.py:1",
                           "证据行号: tools/collective_review.py:999999")
        ok, why = check_text(bad)
        self.assertFalse(ok)
        self.assertTrue(any("越界" in w for w in why), why)

    def test_script_must_exist(self):
        bad = GOOD.replace("验证脚本: tests/unit/test_zz_evidence_chain_gate.py",
                           "验证脚本: tools/research/verify_xxx.py")
        ok, why = check_text(bad)
        self.assertFalse(ok)
        self.assertTrue(any("验证脚本必须指向" in w for w in why), why)

    def test_selfcheck_only_pass_fails(self):
        bad = GOOD.replace("自检记录: 人造样本先自检通过(阳性[60]/阴性[80]均符合预期)",
                           "自检记录: 已通过。")
        ok, why = check_text(bad)
        self.assertFalse(ok)
        self.assertTrue(any("反面自检" in w for w in why), why)

    def test_multi_metric_needs_numbers(self):
        bad = GOOD.replace("多口径统计: 均值+8.2%/中位-1.1%/胜率39~42%,与基线对比",
                           "多口径统计: 均值+中位+胜率三者并列,与基线对比")
        ok, why = check_text(bad)
        self.assertFalse(ok)
        self.assertTrue(any("具体数字" in w for w in why), why)

    def test_missing_falsified_record_fails(self):
        bad = GOOD.replace("证伪记录: 放量上涨必起爆被真实K线证伪(放量上涨次日胜率39~42%)\n", "")
        ok, why = check_text(bad)
        self.assertFalse(ok)
        self.assertTrue(any("缺字段：证伪记录" in w for w in why), why)

    def test_fake_review_id_fails(self):
        bad = GOOD.replace("审议编号: CR-20261215-99", "审议编号: CR-20261215-98")
        ok, why = check_text(bad)
        self.assertFalse(ok)
        self.assertTrue(any("审议记录不存在" in w for w in why), why)

    def test_review_with_same_model_twice_fails(self):
        """审议记录里两个视角是同一个模型 → 不算集思广益，闸门必须拦。"""
        bad = json.loads(json.dumps(CR_GOOD))
        bad["views"][1]["model"] = "m-one"
        with open(os.path.join(self._tmp, CR_ID + ".json"), "w", encoding="utf-8") as f:
            json.dump(bad, f, ensure_ascii=False)
        ok, why = check_text(GOOD)
        self.assertFalse(ok)
        self.assertTrue(any("不合规" in w for w in why), why)

    def test_trigger_scope(self):
        """只触发分析类文档；普通代码/数据不误伤。"""
        self.assertTrue(is_analysis_doc("docs/口播提炼与核查.md"))
        self.assertTrue(is_analysis_doc("docs/数据验证.md"))
        self.assertFalse(is_analysis_doc("domains/stock/domain.py"))
        self.assertFalse(is_analysis_doc("金水谣数据/data.json"))

    def test_any_complete_block_passes_even_if_example_first(self):
        """CR-20261215-02 评审指出：两块字段数相同（示例也写满9字段）时旧逻辑按出现顺序
        取第一个 → 真块被忽略。改为任一块完整合规即通过。"""
        example = """<!-- EVIDENCE_CHAIN
视角数: 2
视角来源: 示例甲; 示例乙
证据行号: a.py:1
验证脚本: x.py
自检记录: 失败后通过
真实数据: 示例
多口径统计: 均值1 中位2 胜率3
证伪记录: 示例
审议编号: CR-20261215-98
-->"""
        doc = "# 文档\n\n正文示例：\n" + example + "\n\n真块：\n\n" + GOOD
        ok, why = check_text(doc)
        self.assertTrue(ok, "应识别第二块完整证据块：%s" % why)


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
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, CR_ID + ".json"), "w", encoding="utf-8") as f:
                json.dump(CR_GOOD, f, ensure_ascii=False)
            with patch.object(cec, "COLLECTIVE_DIR", d):
                ok, why = check_text(doc)
        self.assertTrue(ok, "应跳过示例块、取到真证据块：%s" % why)


class TestStagedContentIsAuthoritative(unittest.TestCase):
    """JS-20261215-17：钩子必须校验**暂存区**内容，不能读工作区。

    漏洞（集思广益反馈指出）：旧 check_staged 用 check_file(工作区路径)；
    先暂存一份没证据块的坏文档，再把工作区改成带证据块的好文档（不 add），
    闸门看工作区=好、提交进去的却是暂存区那份坏的。
    """

    def test_staged_bad_worktree_good_still_fails(self):
        bad = "# 提炼\n\n没有证据块\n"
        with patch.object(cec, "staged_new_files", lambda: ["docs/某某提炼.md"]), \
                patch.object(cec, "_staged_text", lambda rel: bad), \
                patch.object(cec, "check_file",
                             side_effect=AssertionError("不应再读工作区文件")):
            ok, why = cec.check_staged()
        self.assertFalse(ok)
        self.assertIn("缺少", why)

    def test_staged_good_passes(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, CR_ID + ".json"), "w", encoding="utf-8") as f:
                json.dump(CR_GOOD, f, ensure_ascii=False)
            with patch.object(cec, "staged_new_files", lambda: ["docs/某某提炼.md"]), \
                    patch.object(cec, "_staged_text", lambda rel: GOOD), \
                    patch.object(cec, "COLLECTIVE_DIR", d):
                ok, why = cec.check_staged()
        self.assertTrue(ok, why)


# ── JS-20261215-23：文档证据行号支持片段式（防行号漂移） ──
def test_evidence_ref_snippet_relocates_after_drift(tmp_path):
    f = tmp_path / "demo.py"
    f.write_text("a\nb\ntarget_line\nc\n", encoding="utf-8")
    # 文件改行后 target 挪到第 4 行；旧行号 3 + 片段仍能按片段定位
    f.write_text("new\na\nb\ntarget_line\nc\n", encoding="utf-8")
    ok, msg = cec.check_evidence_ref("%s:3#target_line" % f)
    assert ok, msg
    assert "漂移" in msg
    ok2, _ = cec.check_evidence_ref("%s:3#no_such_snippet" % f)
    assert ok2 is False


def test_evidence_field_accepts_snippet_tokens(tmp_path):
    base = tmp_path / "repo"
    base.mkdir()
    (base / "demo.py").write_text("a\nb\ntarget_line\nc\n", encoding="utf-8")
    # 用 check_fields 直接验：证据行号字段写 文件:行号#片段（旧写法也兼容）
    txt = """# 测试验证

<!-- EVIDENCE_CHAIN
视角数: 2
视角来源: 数据质量专家; 策略有效性专家
证据行号: demo.py:3#target_line; demo.py:1#a
验证脚本: tools/check_evidence_chain.py
自检记录: 人造样本先自检通过(阳性[60]/阴性[80]均符合预期)
真实数据: 上证8771根真实日K(1990-2026)
多口径统计: 均值+8.2%/中位-1.1%/胜率39~42%,与基线对比
证伪记录: 放量上涨必起爆被真实K线证伪(放量上涨次日胜率39~42%)
审议编号: CR-20261215-99
-->
"""
    with tempfile.TemporaryDirectory() as d:
        with open(os.path.join(d, CR_ID + ".json"), "w", encoding="utf-8") as f:
            json.dump(CR_GOOD, f, ensure_ascii=False)
        import shutil
        (base / "tools").mkdir()
        for fn in ("check_evidence_chain.py", "collective_review.py"):
            shutil.copyfile(os.path.join(_ROOT, "tools", fn), base / "tools" / fn)
        with patch.object(cec, "COLLECTIVE_DIR", d), patch.object(cec, "PROJECT_ROOT", str(base)):
            ok, why = cec._check_text(txt)
    assert ok, why
