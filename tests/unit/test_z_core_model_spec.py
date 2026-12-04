"""核心模型需求说明书闸门：结构完整、验收编号连续、防跑偏红线还在。"""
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


def test_real_spec_is_clean():
    assert cms.check() == []


def test_gate_rejects_missing_multihost_section(tmp_path):
    """闸门不能是摆设：删掉多宿主章节必须报红。"""
    good = open(os.path.join(cms.ROOT, SPEC_REL), encoding="utf-8").read()
    bad = good.replace("面向未来：不止金水谣一个宿主", "【坏样本】章节被删")
    errs = cms.check(_seed(tmp_path, bad))
    assert errs and any("面向未来" in e for e in errs), errs


def test_gate_rejects_deleted_reserved_interface(tmp_path):
    """闸门不能是摆设：删掉'预留接口'小节必须报红。"""
    good = open(os.path.join(cms.ROOT, SPEC_REL), encoding="utf-8").read()
    bad = good.replace("### 预留接口：给还没出现的项目留好位置", "### 【坏样本】预留被删")
    errs = cms.check(_seed(tmp_path, bad))
    assert errs and any("预留接口" in e for e in errs), errs


def test_gate_rejects_deleted_whole_project_section(tmp_path):
    """闸门不能是摆设：删掉'围绕整个项目'章节必须报红（防片面复发）。"""
    good = open(os.path.join(cms.ROOT, SPEC_REL), encoding="utf-8").read()
    bad = good.replace("## 四·五、围绕整个项目：", "## 四·五、【坏样本】被删：")
    errs = cms.check(_seed(tmp_path, bad))
    assert errs and any("围绕整个项目" in e for e in errs), errs


def test_gate_rejects_short_drama_as_center(tmp_path):
    """闸门不能是摆设：把'不是围绕短剧'红线删掉必须报红。"""
    good = open(os.path.join(cms.ROOT, SPEC_REL), encoding="utf-8").read()
    bad = good.replace("不是围绕短剧", "是围绕短剧")
    errs = cms.check(_seed(tmp_path, bad))
    assert errs and any("短剧不是中心" in e for e in errs), errs


def test_gate_rejects_deleted_governance_section(tmp_path):
    """闸门不能是摆设：删掉'运行约束与治理'章节必须报红。"""
    good = open(os.path.join(cms.ROOT, SPEC_REL), encoding="utf-8").read()
    bad = good.replace("## 十·五、运行约束与治理", "## 十·五、【坏样本】被删")
    errs = cms.check(_seed(tmp_path, bad))
    assert errs and any("运行约束与治理" in e for e in errs), errs


def test_gate_rejects_kernel_not_pure(tmp_path):
    """闸门不能是摆设：删掉'内核纯净'红线必须报红。"""
    good = open(os.path.join(cms.ROOT, SPEC_REL), encoding="utf-8").read()
    bad = good.replace("不含任何具体业务内容", "含具体业务内容也可以")
    errs = cms.check(_seed(tmp_path, bad))
    assert errs and any("内核纯净" in e for e in errs), errs


def test_gate_rejects_broken_acceptance_numbering(tmp_path):
    """闸门不能是摆设：验收项 V14 断档必须报红。"""
    good = open(os.path.join(cms.ROOT, SPEC_REL), encoding="utf-8").read()
    bad = good.replace("| V14 |", "| VX |")
    errs = cms.check(_seed(tmp_path, bad))
    assert errs and any("V 编号不连续" in e for e in errs), errs


def test_gate_rejects_deleted_redline(tmp_path):
    """闸门不能是摆设：删掉'不预测开奖号'红线必须报红。"""
    good = open(os.path.join(cms.ROOT, SPEC_REL), encoding="utf-8").read()
    bad = good.replace("开奖", "结果")
    errs = cms.check(_seed(tmp_path, bad))
    assert errs and any("红线" in e for e in errs), errs
