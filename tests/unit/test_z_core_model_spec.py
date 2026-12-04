"""金水谣模型需求说明书闸门 v2.0：结构完整、编号连续、防跑偏红线还在。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))

from tools import check_core_model_spec as cms  # noqa: E402

SPEC_REL = os.path.join("Jinshuiyao_Fixed", "docs", "金水谣核心模型_需求说明书.md")


def _seed(tmp_path, text):
    d = tmp_path / "Jinshuiyao_Fixed" / "docs"
    d.mkdir(parents=True)
    (d / "金水谣核心模型_需求说明书.md").write_text(text, encoding="utf-8")
    return str(tmp_path)


def _good_text():
    return open(os.path.join(cms.ROOT, SPEC_REL), encoding="utf-8").read()


def test_real_spec_is_clean():
    assert cms.check() == []


def test_gate_rejects_deleted_whole_project_section(tmp_path):
    """删掉'模型覆盖什么'（七域平等）章节必须报红。"""
    bad = _good_text().replace("## 四、模型覆盖什么", "## 四、【坏样本】被删")
    errs = cms.check(_seed(tmp_path, bad))
    assert errs and any("模型覆盖什么" in e for e in errs), errs


def test_gate_rejects_short_drama_becoming_feature(tmp_path):
    """把'短剧只是思路不做进需求'红线删掉必须报红。"""
    bad = _good_text().replace("本需求不含任何", "本需求包含")
    errs = cms.check(_seed(tmp_path, bad))
    assert errs and any("短剧只是思路" in e for e in errs), errs


def test_gate_rejects_kernel_not_pure(tmp_path):
    """把'内核纯净'红线删掉必须报红。"""
    bad = _good_text().replace("不含任何具体业务内容", "含具体业务内容也可以")
    errs = cms.check(_seed(tmp_path, bad))
    assert errs and any("内核纯净" in e for e in errs), errs


def test_gate_rejects_deleted_governance_section(tmp_path):
    """删掉'运行约束与治理'章节必须报红。"""
    bad = _good_text().replace("## 九、运行约束与治理", "## 九、【坏样本】被删")
    errs = cms.check(_seed(tmp_path, bad))
    assert errs and any("运行约束与治理" in e for e in errs), errs


def test_gate_rejects_broken_acceptance_numbering(tmp_path):
    """验收项 V14 断档必须报红。"""
    bad = _good_text().replace("| V14 |", "| VX |")
    errs = cms.check(_seed(tmp_path, bad))
    assert errs and any("V 编号不连续" in e for e in errs), errs


def test_gate_rejects_broken_phase_numbering(tmp_path):
    """落地阶段 P6 断档必须报红。"""
    bad = _good_text().replace("| P6 |", "| PX |")
    errs = cms.check(_seed(tmp_path, bad))
    assert errs and any("P 编号不连续" in e for e in errs), errs
