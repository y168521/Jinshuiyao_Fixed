"""JS-20261205-15：模型运行闸门——三态正确、fail-safe、真能拦住写入。

铁律：测试绝不碰真实 config/model_guard.json，也不写真实业务文件。
"""
import importlib
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))

from utils import model_guard as g  # noqa: E402


def _cfg(tmp_path, state):
    p = tmp_path / "mg.json"
    p.write_text(json.dumps({"state": state, "note": "test"}), encoding="utf-8")
    return str(p)


def test_default_real_config_is_normal():
    """真实配置应是 normal（不打扰现有业务）。"""
    st, _ = g.current_state()
    assert st == g.STATE_NORMAL


def test_normal_allows_read_and_write(tmp_path):
    p = _cfg(tmp_path, g.STATE_NORMAL)
    assert g.allows("analyze", path=p)[0] is True
    assert g.allows("write", is_write=True, path=p)[0] is True


def test_readonly_blocks_write_allows_read(tmp_path):
    p = _cfg(tmp_path, g.STATE_READONLY)
    assert g.allows("analyze", path=p)[0] is True, "只读态应允许读"
    ok, why = g.allows("write", is_write=True, path=p)
    assert ok is False and "只读" in why


def test_stopped_blocks_everything(tmp_path):
    p = _cfg(tmp_path, g.STATE_STOPPED)
    assert g.allows("analyze", path=p)[0] is False
    assert g.allows("write", is_write=True, path=p)[0] is False


def test_high_risk_needs_approval(tmp_path):
    p = _cfg(tmp_path, g.STATE_NORMAL)
    assert g.allows("delete", is_write=True, path=p)[0] is False, "高风险默认应拒"
    assert g.allows("delete", is_write=True, approve=True, path=p)[0] is True


def test_missing_config_failsafe_to_readonly(tmp_path):
    """配置缺失必须 fail-safe 到只读，绝不放行写。"""
    ok, why = g.allows("write", is_write=True,
                       path=str(tmp_path / "不存在.json"))
    assert ok is False and "只读" in why


def test_corrupt_config_failsafe(tmp_path):
    p = tmp_path / "bad.json"
    p.write_text("{这不是合法json", encoding="utf-8")
    ok, why = g.allows("write", is_write=True, path=str(p))
    assert ok is False and "只读" in why


def test_set_state_rejects_invalid(tmp_path):
    p = str(tmp_path / "mg.json")
    ok, _ = g.set_state("乱写", path=p)
    assert ok is False


def test_set_state_roundtrip(tmp_path):
    p = str(tmp_path / "mg.json")
    ok, _ = g.set_state(g.STATE_STOPPED, path=p)
    assert ok is True
    assert g.current_state(p)[0] == g.STATE_STOPPED


def test_write_entry_really_blocked_in_readonly(tmp_path, monkeypatch):
    """关键：只读态下 append_with_lease 必须被闸门拦下（不是摆设）。

    用环境变量指向临时配置，绝不改真实 config。
    """
    p = _cfg(tmp_path, g.STATE_READONLY)
    monkeypatch.setenv("JINSHUIYAO_MODEL_GUARD", p)
    # safe_append 在导入时读环境变量，需要重新加载 model_guard 模块
    import tools.safe_append as sa
    importlib.reload(g)
    try:
        ok, msg = sa.append_with_lease(
            str(tmp_path / "fake.md"), "x\n", coordinator=object(), do_pull=False)
        assert ok is False, "只读态竟然写入成功"
        assert "模型闸门拒绝" in msg
    finally:
        monkeypatch.delenv("JINSHUIYAO_MODEL_GUARD", raising=False)


def test_write_entry_allows_in_normal(tmp_path, monkeypatch):
    """normal 态下闸门应放行（写入交给后续租约/落盘逻辑）。"""
    p = _cfg(tmp_path, g.STATE_NORMAL)
    monkeypatch.setenv("JINSHUIYAO_MODEL_GUARD", p)
    import tools.safe_append as sa
    importlib.reload(g)
    try:
        # coordinator=object() 会让租约 acquire 失败，但错误不应是"模型闸门"
        ok, msg = sa.append_with_lease(
            str(tmp_path / "fake2.md"), "x\n", coordinator=object(), do_pull=False)
        assert "模型闸门拒绝" not in msg, "normal 态不该被闸门拦"
    finally:
        monkeypatch.delenv("JINSHUIYAO_MODEL_GUARD", raising=False)
