# -*- coding: utf-8 -*-
"""云端模型智能匹配：模型额度耗尽/不可用时自动探测并切换可用模型

背景（W63补52 / JS-20260806-06）：百炼 qwen-plus 免费额度耗尽返回 403，
用户要求"没有额度就自动匹配有额度的模型"，不要手动逐个切换。
百炼有 100+ 模型、每个都有独立免费额度（/models 端点实测可用，236 个模型）。

本模块：
  - list_llm_models(): GET 百炼 /compatible-mode/v1/models，过滤出 LLM
  - probe_model(): 对单个模型发最小 chat 请求（200=可用，403=额度/权限不可用）
  - find_working_model(): 优先探测白名单（用户确认有额度的模型）→ 全量列表，
    并行探测，返回第一个可用模型；结果内存缓存(TTL) + 持久化到 secrets 目录
    （<provider>_model.txt，同步盘外，不污染仓库）
  - remember_model()/current_model(): 读写持久化选择
"""
import json
import os
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

logger = logging.getLogger(__name__)

_SECRETS_DIR = os.path.join(os.path.expanduser("~"), ".jinshuiyao-secrets")

# 候选白名单（按优先级排序；实测过有免费额度的放前面）
DASHSCOPE_CANDIDATES = [
    "qwen3.6-flash",
    "qwen3.7-flash-2026-07-15",
    "qwen3.7-flash",
    "qwen3-32b",
    "qwen-max",
    "qwen-mt-flash",
    "qwen-plus",
    "deepseek-r1-distill-qwen-32b",
    "deepseek-r1-distill-qwen-7b",
    "qwen3-30b-a3b",
    "qwen-turbo",
    "qwen-long",
]

# 非对话模型特征（image/ocr/audio/embedding 等不可用于 chat）
_NON_LLM_HINTS = (
    "image", "-vl", "ocr", "audio", "embedding", "rerank",
    "video", "tts", "asr", "multimodal",
)

# ── 百炼免费候选允许清单（实时 /models ∩ 本清单，防误探付费烧钱）──
# 只列确认有免费额度的文本对话模型；qwen3-* 官方上新会自动纳入（见 _is_free_candidate）。
_DASHSCOPE_FREE_ALLOW = {
    "qwen-plus", "qwen-turbo", "qwen-max", "qwen-long", "qwen-flash",
    "qwen3-32b", "qwen3-max", "qwen3.7-plus",
}
# JS-20261209-13：官网新模型改用「qwen3.8-27b」这种点号命名，旧规则只认
# 「qwen3-」，导致 qwen3.7-flash / qwen3.8-max 等真正有免费额度的模型
# 全被漏掉（实测 2026-12-09 只有点号命名的 4 个可用）。两种分隔符都要认。
_DASHSCOPE_FREE_PREFIX = ("qwen3-", "qwen3.")
# 质量分（用于排序，越高越优先探测）；未列出的给基础分
_DASHSCOPE_FREE_SCORE = {
    "qwen-max": 95, "qwen3-max": 94, "qwen3.7-plus": 92,
    "qwen-plus": 90, "qwen-flash": 88, "qwen3-32b": 82,
    "qwen-turbo": 75, "qwen-long": 70,
}

_DASHSCOPE_MODELS_URL = (
    "https://dashscope.aliyuncs.com/compatible-mode/v1/models")
_DASHSCOPE_CHAT_URL = (
    "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions")

_cache = {}          # provider -> (model, ts)
_cache_lock = threading.Lock()
_CACHE_TTL = 300     # 可用模型缓存 5 分钟
_FAIL_TTL = 60       # 全失败后 60 秒内不再重复探测

_PROBE_TIMEOUT = 8
_MAX_WORKERS = 8
_MAX_FULL_SCAN = 24  # 全量探测上限，避免 100+ 模型全部请求


def _meta_file(provider):
    return os.path.join(_SECRETS_DIR, "%s_model.txt" % provider)


def _is_llm(model_id):
    """过滤非对话模型（image/ocr/audio 等）"""
    mid = (model_id or "").lower()
    if "/" in mid:  # 三方托管（kimi/xxx、glm/xxx 等）先排除，只匹配自有模型
        return False
    return not any(h in mid for h in _NON_LLM_HINTS)


def _is_free_candidate(model_id):
    """是否值得作为"免费候选"去探测（安全闸门：宁可漏，不可误探付费）。

    命中条件：在允许清单内，或 qwen3- / qwen3. 文本前缀；同时必须排除多模态/实时/三方。
    这样即便官网 /models 返回上百个模型，也只有确认免费的才进入探测，绝不误烧钱。
    """
    mid = (model_id or "").strip()
    if not mid:
        return False
    low = mid.lower()
    # 非对话 / 多模态 / 实时语音 / 三方托管 → 一律排除
    if not _is_llm(mid):
        return False
    if any(x in low for x in ("vl", "omni", "realtime", "asr", "tts", "audio",
                              "image", "livetranslate", "s2s", "video", "ocr")):
        return False
    if "/" in mid:
        return False
    if mid in _DASHSCOPE_FREE_ALLOW:
        return True
    return low.startswith(_DASHSCOPE_FREE_PREFIX)


def _dashscope_free_score(model_id):
    """免费候选质量分（越高越优先探测/路由）。精确表优先，其余按命名估。

    JS-20261209-13：点号命名(qwen3.8-max)同样给基础分，并按 max/大参数/flash
    分层，避免强模型被当成 60 分垫底、也避免 Flash 抢旗舰的活。
    """
    if model_id in _DASHSCOPE_FREE_SCORE:
        return _DASHSCOPE_FREE_SCORE[model_id]
    low = (model_id or "").lower()
    if "max" in low:
        return 88
    if any(t in low for t in ("27b", "32b", "a95b", "a17b", "a10b", "2.4t")):
        return 84
    if "flash" in low:
        return 78
    if low.startswith(("qwen3-", "qwen3.")):
        return 80
    return 60


def free_candidate_score(model_id):
    """公开别名：免费候选质量分（同步工具写 quality 用，与探测排序同源）。"""
    return _dashscope_free_score(model_id)


def filter_free_candidates(live_models, preferred=None, limit=_MAX_FULL_SCAN):
    """从已拉取的 /models 列表筛免费候选（纯函数，便于复用与测试）。

    免费规则只有一处 _is_free_candidate：允许清单 + qwen3- / qwen3. 前缀
    （官网既有连字符也有点号命名），排除多模态/三方。
    """
    free = [m for m in live_models if _is_free_candidate(m) and m != preferred]
    free.sort(key=_dashscope_free_score, reverse=True)
    return free[:limit]


def build_free_candidates(api_key, preferred=None, limit=_MAX_FULL_SCAN):
    """实时 /models ∩ 免费允许清单，按质量降序返回候选（不含 preferred）。

    官方上新 qwen3-* 免费模型会自动纳入；付费/多模态/三方一律不进候选，
    从源头杜绝"全量探测误探付费模型烧钱"的历史缺陷。
    """
    return filter_free_candidates(list_llm_models(api_key), preferred, limit)


def list_llm_models(api_key, timeout=12):
    """GET /models 拉取百炼模型列表并过滤出 LLM（失败返回空列表）"""
    try:
        import requests
        r = requests.get(_DASHSCOPE_MODELS_URL,
                         headers={"Authorization": "Bearer %s" % api_key},
                         timeout=timeout)
        if r.status_code != 200:
            return []
        data = r.json().get("data", [])
        return [m.get("id") for m in data if _is_llm(m.get("id"))]
    except Exception:
        return []


def probe_model(api_key, model, timeout=_PROBE_TIMEOUT):
    """对单个模型发最小 chat 请求：200=可用，其余=不可用/额度耗尽"""
    try:
        import requests
        r = requests.post(
            _DASHSCOPE_CHAT_URL,
            headers={"Authorization": "Bearer %s" % api_key},
            json={"model": model,
                  "messages": [{"role": "user", "content": "hi"}],
                  "max_tokens": 1},
            timeout=timeout)
        return r.status_code == 200
    except Exception:
        return False


def _probe_batch(api_key, models):
    """并行探测一批模型，按输入顺序返回第一个可用的"""
    if not models:
        return ""
    with ThreadPoolExecutor(max_workers=_MAX_WORKERS) as ex:
        futures = {ex.submit(probe_model, api_key, m): m for m in models}
        results = {}
        for fut in as_completed(futures):
            results[futures[fut]] = fut.result()
    for m in models:
        if results.get(m):
            return m
    return ""


def find_working_model(provider, api_key, preferred=None):
    """探测并返回可用模型（""=全部不可用）

    顺序：内存缓存 → preferred 单测 → 白名单并行 → 全量列表并行。
    找到后写入持久化 + 缓存；全失败缓存 60 秒防频繁探测。
    """
    now = time.time()
    with _cache_lock:
        hit = _cache.get(provider)
        if hit and now - hit[1] < _CACHE_TTL:
            return hit[0]
        if hit and hit[0] == "" and now - hit[1] < _FAIL_TTL:
            return ""

    # preferred（当前配置模型）先单测
    if preferred and probe_model(api_key, preferred):
        remember_model(provider, preferred)
        return preferred

    # 白名单并行（白名单本身也是确认有免费额度的模型）
    candidates = [m for m in DASHSCOPE_CANDIDATES if m != preferred]
    found = _probe_batch(api_key, candidates)
    if not found:
        # 白名单全失败 → 实时免费候选（实时列表 ∩ 免费允许清单，按质量排序）。
        # 【关键安全】绝不退回"全量列表探测"——那会把付费/多模态模型也探测一遍，
        # 探测虽是小请求，但历史上曾因此误触发计费。只探确认免费的候选。
        probed = {m for m in candidates if m in DASHSCOPE_CANDIDATES}
        rest = [m for m in build_free_candidates(api_key, preferred=preferred)
                if m not in probed and m != preferred]
        found = _probe_batch(api_key, rest)

    with _cache_lock:
        _cache[provider] = (found, now)
    if found:
        remember_model(provider, found)
    return found


def remember_model(provider, model):
    """持久化当前可用模型选择（secrets 目录，同步盘外）"""
    if not model:
        return
    try:
        os.makedirs(_SECRETS_DIR, exist_ok=True)
        with open(_meta_file(provider), "w", encoding="utf-8") as f:
            f.write(model)
    except Exception as _e:
        logger.debug("remember_model failed: %s", _e)


def current_model(provider, default=""):
    """读取持久化的模型选择（无则返回 default）"""
    try:
        p = _meta_file(provider)
        if os.path.isfile(p):
            with open(p, "r", encoding="utf-8") as f:
                m = f.read().strip()
            if m:
                return m
    except Exception as _e:
        logger.debug("current_model read failed: %s", _e)
    return default


def clear_cache(provider=None):
    """清缓存（测试/调试用）"""
    with _cache_lock:
        if provider:
            _cache.pop(provider, None)
        else:
            _cache.clear()


if __name__ == "__main__":
    # 独立自测：不依赖真实密钥时只验证过滤逻辑
    assert _is_llm("qwen3.6-flash")
    assert not _is_llm("qwen-image-3.0")
    assert not _is_llm("qwen-vl-plus")
    assert not _is_llm("kimi/kimi-k3")
    assert _is_llm("deepseek-r1-distill-qwen-32b")
    assert not _is_llm("qwen3-embedding")
    print("[adaptive_models._self_test] 过滤逻辑通过")
