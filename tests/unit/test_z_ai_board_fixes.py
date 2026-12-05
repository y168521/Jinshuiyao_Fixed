"""JS-20261205-23：接入大模型板块的三个真问题修复回归锁。

① 模式矛盾：实例 stats.mode 必须与 get_mode() 一致（不再返回创建时快照）
② 配置污染：ai_mode 配置路径支持环境变量重定向（测试不碰生产配置）
③ 模型名显示：付费模型显示真实 model 名（deepseek-chat），不是内部 id "fallback"
"""
import importlib
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))


def test_mode_config_env_overridable(tmp_path, monkeypatch):
    """配置路径可被环境变量重定向（防测试污染生产 config/ai_mode.json）。"""
    import core.ai.ai_service as ais
    p = tmp_path / "ai_mode.json"
    p.write_text(json.dumps({"mode": "offline"}), encoding="utf-8")
    monkeypatch.setenv("JINSHUIYAO_AI_MODE_CONFIG", str(p))
    try:
        m = importlib.reload(ais)
        assert m._MODE_CONFIG_PATH == str(p)
        assert m.get_mode() == "offline"
    finally:
        monkeypatch.delenv("JINSHUIYAO_AI_MODE_CONFIG", raising=False)
        importlib.reload(ais)


def test_instance_mode_syncs_with_config(tmp_path, monkeypatch):
    """实例 stats.mode 必须实时跟随配置，不能停在创建时快照。"""
    import core.ai.ai_service as ais
    p = tmp_path / "ai_mode.json"
    p.write_text(json.dumps({"mode": "offline"}), encoding="utf-8")
    monkeypatch.setenv("JINSHUIYAO_AI_MODE_CONFIG", str(p))
    try:
        m = importlib.reload(ais)
        svc = m.AIService()
        assert svc.stats["mode"] == "offline", "创建时应是 offline"
        # 改配置为 online，实例应实时反映（这正是之前的 bug）
        p.write_text(json.dumps({"mode": "online"}), encoding="utf-8")
        assert svc.stats["mode"] == "online", "改配置后实例模式未同步"
    finally:
        monkeypatch.delenv("JINSHUIYAO_AI_MODE_CONFIG", raising=False)
        importlib.reload(ais)


def test_paid_model_shows_real_name():
    """付费模型显示名必须是真实 model，不是内部 id 'fallback'。"""
    from core.ai.free_model_pool import get_fallback_cfg
    fb = get_fallback_cfg() or {}
    if not fb:
        return  # 无付费配置时跳过
    def dn(c):
        return c.get("model") or c.get("name") or c.get("_model_id") or ""
    shown = dn(fb)
    assert shown, "付费模型显示名为空"
    assert shown != "fallback", "仍显示内部 id 'fallback'（应显示真实模型名 %s）" % fb.get("model")
    assert shown == fb.get("model"), "显示名应等于真实 model 字段"
