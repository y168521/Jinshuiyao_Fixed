# -*- coding: utf-8 -*-
"""免费模型池「实时跟进最新」逻辑测试。

覆盖两处真实缺陷的修复：

D1（路由层缓存失效）：core/ai/model_router.py 的 _free_cfgs() 原缓存永不随
config/free_models.json 变化失效——每日 sync 重写配置后，路由要重启才认新模型。
修复：按 free_models.json 的 mtime 失效缓存。

D2（百炼免费发现）：core/ai/adaptive_models.py 原写死陈旧/杜撰白名单，且全量探测
兜底会无差别探测百炼全部模型（含付费，有烧钱风险）。修复：实时 /models 列表 ∩
免费允许清单（质量排序），官方上新 qwen3-* 免费模型自动纳入，绝不误探付费模型。
"""
import os
import sys

# 项目根目录进路径（与既有单测保持一致）
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from unittest import mock


# ───────────────────────────── D1：路由层缓存失效 ─────────────────────────────

def test_free_cfgs_cache_invalidates_on_mtime_change():
    import core.ai.model_router as mr

    # 旧实现缺陷：_free_cfgs_cache 只在 is None 时加载，配置被 sync 重写后
    # 即使 mtime 变化也永远返回旧池子（需重启进程）。新实现按 mtime 失效。
    state = {"mtime": 100, "pool": ["model-A"]}
    with mock.patch.object(mr, "_free_config_mtime", side_effect=lambda: state["mtime"]), \
         mock.patch("core.ai.free_model_pool.get_free_provider_cfgs",
                    side_effect=lambda: list(state["pool"])):
        assert mr._free_cfgs() == ["model-A"]      # 首次加载
        assert mr._free_cfgs() == ["model-A"]      # mtime 不变 → 命中缓存
        state["pool"] = ["model-B"]                 # 配置内容被重写，但 mtime 还没变
        assert mr._free_cfgs() == ["model-A"]      # mtime 未变 → 仍返回缓存（证明靠 mtime 判失效）
        state["mtime"] = 200                        # sync 重写配置，mtime 变化
        assert mr._free_cfgs() == ["model-B"]      # 同进程即时认新池子（无需重启）


# ───────────────────────────── D2：百炼免费发现 ─────────────────────────────

def test_is_free_candidate_allowlist():
    from core.ai import adaptive_models as am

    # 真免费文本模型（白名单 + qwen3- 前缀）
    for mid in ("qwen-plus", "qwen-turbo", "qwen-max", "qwen-long",
                "qwen-flash", "qwen3-32b", "qwen3-max", "qwen3.7-plus"):
        assert am._is_free_candidate(mid), "应为免费候选: %s" % mid

    # 付费 / 多模态 / 三方 / 不在清单 → 一律排除（避免误探付费烧钱）
    for mid in ("deepseek-r1", "qwen2.5-72b-instruct", "kimi/kimi-k3",
                "qwen-vl-plus", "qwen3-vl-plus", "qwen3-omni-flash-realtime",
                "qwen3.5-omni-plus-realtime-2026-03-15", "qwen-asr", ""):
        assert not am._is_free_candidate(mid), "不应为免费候选: %s" % mid


def test_dashscope_free_score_ordering():
    from core.ai import adaptive_models as am

    assert am._dashscope_free_score("qwen-max") > am._dashscope_free_score("qwen-plus")
    assert am._dashscope_free_score("qwen-plus") > am._dashscope_free_score("qwen3-32b")
    assert am._dashscope_free_score("qwen3-32b") > am._dashscope_free_score("qwen-turbo")


def test_build_free_candidates_intersects_and_sorts():
    from core.ai import adaptive_models as am

    # 模拟实时 /models 列表（含付费/多模态/三方噪音）
    fake_live = [
        "deepseek-r1",                # 付费 → 排除
        "qwen-vl-plus",               # 多模态 → 排除
        "qwen3-32b",                  # 免费
        "qwen-turbo",                 # 免费
        "qwen-max",                   # 免费
        "qwen2.5-72b-instruct",       # 不在允许清单 → 排除
        "moonshot-v1-8k",             # 不在允许清单 → 排除
    ]
    with mock.patch.object(am, "list_llm_models", return_value=fake_live):
        cands = am.build_free_candidates("fake-key", preferred=None)

    # 质量降序：qwen-max(95) > qwen3-32b(82) > qwen-turbo(75)
    assert cands == ["qwen-max", "qwen3-32b", "qwen-turbo"]
    # 证明付费/多模态被剔除，不会进入探测候选
    assert "deepseek-r1" not in cands
    assert "qwen-vl-plus" not in cands


def test_build_free_candidates_excludes_preferred():
    from core.ai import adaptive_models as am

    fake_live = ["qwen-max", "qwen-turbo", "qwen3-32b"]
    with mock.patch.object(am, "list_llm_models", return_value=fake_live):
        cands = am.build_free_candidates("k", preferred="qwen-max")
    assert cands == ["qwen3-32b", "qwen-turbo"]


def test_find_working_model_prefers_live_free_sorted():
    from core.ai import adaptive_models as am

    am.clear_cache("dashscope")
    fake_live = ["qwen-turbo", "qwen-max", "qwen3-32b"]
    with mock.patch.object(am, "list_llm_models", return_value=fake_live), \
         mock.patch.object(am, "probe_model", side_effect=lambda k, m: m == "qwen-max"), \
         mock.patch.object(am, "remember_model"):
        found = am.find_working_model("dashscope", "key", preferred="qwen-old-fail")
    # preferred 失败 → 实时免费候选按质量排序，第一个可用的是 qwen-max
    assert found == "qwen-max"
    am.clear_cache("dashscope")


def test_find_working_model_never_probes_paid():
    from core.ai import adaptive_models as am

    am.clear_cache("dashscope")
    fake_live = ["deepseek-r1", "qwen-max", "qwen-vl-plus"]
    probed = []

    def fake_probe(k, m):
        probed.append(m)
        return m == "qwen-max"

    with mock.patch.object(am, "list_llm_models", return_value=fake_live), \
         mock.patch.object(am, "probe_model", side_effect=fake_probe), \
         mock.patch.object(am, "remember_model"):
        found = am.find_working_model("dashscope", "key", preferred="x")
    assert found == "qwen-max"
    # 关键：绝不可探测付费/多模态模型（旧实现的全量兜底会误探付费烧钱）
    assert "deepseek-r1" not in probed
    assert "qwen-vl-plus" not in probed
    am.clear_cache("dashscope")
