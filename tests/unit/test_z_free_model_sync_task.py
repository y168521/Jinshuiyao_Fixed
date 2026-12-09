# -*- coding: utf-8 -*-
"""免费模型每日同步：官方价格页优先 + 收费模型绝不入池（JS-20261209-13）。"""
import io
import os

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _src(rel):
    return io.open(os.path.join(ROOT, rel), encoding="utf-8").read()


def test_daily_sync_task_registered():
    src = _src(os.path.join("core", "infra", "automation_mirror.py"))
    assert '"mirror_free_model_sync"' in src
    assert '"daily@04:10"' in src
    assert '"--auto"' in src


def test_auto_mode_has_safety_gate():
    src = _src(os.path.join("tools", "sync_free_models.py"))
    assert "--auto" in src
    assert "本次没有平台取到可信新数据" in src, "取不到免费标记必须放弃写入"
    assert "少于 2 个" in src, "可用模型过少必须放弃写入"


def test_pricing_paid_has_highest_priority():
    import tools.sync_free_models as s
    s._PRICING_FREE = {"free/model"}
    s._PRICING_PAID = {"paid/model"}
    s._OFFICIAL_PRICES = {"free/model": {"sub_type": "chat", "input": 0, "output": None},
                          "paid/model": {"sub_type": "chat", "input": 0, "output": None}}
    assert s._in_free_hint("free/model") is True
    assert s._in_free_hint("paid/model") is False, "价格页明确收费必须压过广场页 input=0"


def test_non_chat_models_filtered():
    from tools.sync_free_models import _is_llm
    assert not _is_llm("BAAI/bge-m3")
    assert not _is_llm("FunAudioLLM/SenseVoiceSmall")
    assert not _is_llm("Kwai-Kolors/Kolors")
    assert _is_llm("Qwen/Qwen3-8B")


# ── 百炼（每月免费额度）同步 ──────────────────────────────────────────

def test_dashscope_no_key_keeps_old_pool():
    """没有百炼密钥时不能把已有百炼池清空。"""
    import tools.sync_free_models as s
    old = {"qwen-plus": {"id": "qwen-plus", "enabled": True}}
    models, fresh = s._sync_dashscope("", old)
    assert fresh is False
    assert models == [old["qwen-plus"]]


def test_dashscope_all_transient_keeps_old_pool(monkeypatch):
    """探活全是网络抖动 → 保留旧条目，不能误删。"""
    import core.ai.adaptive_models as am
    import tools.sync_free_models as s
    monkeypatch.setattr(am, "list_llm_models", lambda key: ["qwen-plus"])
    monkeypatch.setattr(am, "filter_free_candidates",
                        lambda live, limit=30: ["qwen-plus"])
    monkeypatch.setattr(am, "free_candidate_score", lambda mid: 90)
    monkeypatch.setattr(s, "_probe_dashscope", lambda mid, key: "transient")
    old = {"qwen-plus": {"id": "qwen-plus", "enabled": True}}
    models, fresh = s._sync_dashscope("k", old)
    assert fresh is False
    assert models == [old["qwen-plus"]]


def test_dashscope_ok_writes_quota_note(monkeypatch):
    """探活通过 → 写入池，note 标明「每月免费额度（限额）」。"""
    import core.ai.adaptive_models as am
    import tools.sync_free_models as s
    monkeypatch.setattr(am, "list_llm_models", lambda key: ["qwen-plus"])
    monkeypatch.setattr(am, "filter_free_candidates",
                        lambda live, limit=30: ["qwen-plus"])
    monkeypatch.setattr(am, "free_candidate_score", lambda mid: 90)
    monkeypatch.setattr(s, "_probe_dashscope", lambda mid, key: "ok")
    models, fresh = s._sync_dashscope("k", {})
    assert fresh is True
    assert models[0]["id"] == "qwen-plus"
    assert "每月免费额度" in models[0]["note"]


def test_dashscope_probe_403_is_excluded(monkeypatch):
    """403＝额度用尽/无权限，明确剔除。"""
    import io
    import urllib.error
    import tools.sync_free_models as s

    def fake_urlopen(req, timeout=0):
        raise urllib.error.HTTPError("u", 403, "Forbidden", {},
                                     io.BytesIO(b"Free quota exhausted"))

    monkeypatch.setattr(s.urllib.request, "urlopen", fake_urlopen)
    assert s._probe_dashscope("qwen-plus", "k") == "excluded"


def test_dashscope_probe_network_error_is_transient(monkeypatch):
    """超时/网络异常不是模型没了，只能算暂时，保留旧条目。"""
    import tools.sync_free_models as s

    def fake_urlopen(req, timeout=0):
        raise OSError("timed out")

    monkeypatch.setattr(s.urllib.request, "urlopen", fake_urlopen)
    assert s._probe_dashscope("qwen-plus", "k") == "transient"


def test_dashscope_probe_uses_max_tokens_at_least_10(monkeypatch):
    """探活请求的 max_tokens 不能是 1。

    JS-20261209-13 实测：百炼部分模型要求 max_tokens ∈ [10, 16384]，
    传 1 直接报 400 InvalidParameter，会被误判成“不支持对话”剔除，
    把一个本该进池的免费模型白白扔掉。
    """
    import json as _json
    import tools.sync_free_models as s

    seen = {}

    class _Resp:
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False
        def read(self):
            return b"{}"

    def fake_urlopen(req, timeout=0):
        seen["body"] = _json.loads(req.data.decode("utf-8"))
        return _Resp()

    monkeypatch.setattr(s.urllib.request, "urlopen", fake_urlopen)
    assert s._probe_dashscope("qwen-plus", "k") == "ok"
    assert seen["body"]["max_tokens"] >= 10, seen["body"]


def test_dot_named_qwen3_is_free_candidate():
    """官网新模型是 qwen3.8-27b 这种点号命名，不能再漏。

    JS-20261209-13 实测：只认 qwen3- 连字符时，真正有免费额度的
    qwen3.7-flash / qwen3.8-27b / qwen3.8-max 全被漏掉。
    """
    from core.ai.adaptive_models import _is_free_candidate, free_candidate_score
    assert _is_free_candidate("qwen3.7-flash")
    assert _is_free_candidate("qwen3.8-27b")
    assert _is_free_candidate("qwen3.8-max")
    # 多模态/实时语音仍要排除，不能拿去当文本候选
    assert not _is_free_candidate("qwen3.8-omni-flash")
    assert not _is_free_candidate("qwen3.8-livetranslate-flash")
    # 质量分分层：max >= 大参数 >= flash
    assert (free_candidate_score("qwen3.8-max")
            >= free_candidate_score("qwen3.8-27b")
            >= free_candidate_score("qwen3.8-flash"))


# ── --auto 安全闸的行为验证（不是只看源码里有这几个字）────────────────

def _write_cfg(path, cfg):
    import json
    path.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")


def _read_cfg(path):
    import json
    return json.loads(path.read_text(encoding="utf-8"))


def _old_two_provider_cfg():
    return {
        "providers": {
            "siliconflow": {"models": [{"id": "Qwen/Qwen3-8B", "enabled": True}]},
            "dashscope": {"models": [{"id": "qwen3.8-max", "enabled": True}]},
        },
        "fallback": {"provider": "deepseek"},
    }


def _net_down(monkeypatch, s):
    def boom(req, timeout=0):
        raise OSError("network down")
    monkeypatch.setattr(s.urllib.request, "urlopen", boom)


def test_auto_both_platforms_down_leaves_config_untouched(monkeypatch, tmp_path):
    """两个平台都没拿到可信数据 → 一个字都不许改（防误删整个免费池）。"""
    import tools.sync_free_models as s

    cfg_path = tmp_path / "free_models.json"
    old = _old_two_provider_cfg()
    _write_cfg(cfg_path, old)
    monkeypatch.setattr(s, "_CONFIG", str(cfg_path))
    monkeypatch.setattr(s, "_read_secret", lambda name: "k")
    monkeypatch.setattr(s, "_fetch_official_prices", lambda: {})
    monkeypatch.setattr(s, "_fetch_pricing_free_ids", lambda: (set(), set()))
    monkeypatch.setattr(s, "_sync_dashscope",
                        lambda key, old_models: (list(old_models.values()), False))
    _net_down(monkeypatch, s)
    monkeypatch.setattr(s.sys, "argv", ["sync_free_models.py", "--auto"])

    assert s.main() == 0
    assert _read_cfg(cfg_path) == old, "没有可信数据时必须原封不动"


def test_auto_one_platform_down_keeps_other_old_models(monkeypatch, tmp_path):
    """硅基网络失败、百炼成功 → 硅基旧模型必须保留，不能被顺手删掉。"""
    import tools.sync_free_models as s

    cfg_path = tmp_path / "free_models.json"
    old = _old_two_provider_cfg()
    _write_cfg(cfg_path, old)
    monkeypatch.setattr(s, "_CONFIG", str(cfg_path))
    monkeypatch.setattr(s, "_read_secret", lambda name: "k")
    monkeypatch.setattr(s, "_fetch_official_prices", lambda: {})
    monkeypatch.setattr(s, "_fetch_pricing_free_ids", lambda: (set(), set()))
    ds_new = [{"id": "qwen3.7-flash", "priority": 51, "quality": 78,
               "json_mode": False, "enabled": True, "note": "🟡测试"}]
    monkeypatch.setattr(s, "_sync_dashscope", lambda key, old_models: (ds_new, True))
    _net_down(monkeypatch, s)
    monkeypatch.setattr(s.sys, "argv", ["sync_free_models.py", "--auto"])

    assert s.main() == 0
    after = _read_cfg(cfg_path)
    assert [m["id"] for m in after["providers"]["siliconflow"]["models"]] == ["Qwen/Qwen3-8B"]
    assert [m["id"] for m in after["providers"]["dashscope"]["models"]] == ["qwen3.7-flash"]


def test_auto_refuses_to_write_when_pool_too_small(monkeypatch, tmp_path):
    """只探到 1 个可用模型 → 同样放弃写入（防止把池收敛到只剩 1 个）。"""
    import json
    import tools.sync_free_models as s

    cfg_path = tmp_path / "free_models.json"
    old = _old_two_provider_cfg()
    _write_cfg(cfg_path, old)
    monkeypatch.setattr(s, "_CONFIG", str(cfg_path))
    monkeypatch.setattr(s, "_read_secret", lambda name: "k")
    monkeypatch.setattr(s, "_fetch_official_prices", lambda: {})
    monkeypatch.setattr(s, "_fetch_pricing_free_ids", lambda: (set(), set()))
    monkeypatch.setattr(s, "_sync_dashscope", lambda key, old_models: ([], False))

    class _Resp:
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False
        def read(self):
            return json.dumps({"data": [{"id": "Qwen/Qwen3-8B"}]}).encode("utf-8")

    monkeypatch.setattr(s.urllib.request, "urlopen", lambda req, timeout=0: _Resp())
    monkeypatch.setattr(s, "_probe", lambda *a, **k: (True, ""))
    monkeypatch.setattr(s.sys, "argv", ["sync_free_models.py", "--auto"])

    assert s.main() == 0
    assert _read_cfg(cfg_path) == old, "可用模型 <2 时必须放弃写入"

