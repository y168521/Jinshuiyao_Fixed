# -*- coding: utf-8 -*-
"""金水谣 · 免费模型自动同步工具 (sync_free_models.py)

核心理念（用户约定）：不需要高级推理的任务（自动任务/审查/闲聊）优先免费模型，
实在不行才退而求其次用付费。硅基流动免费模型多，应自动精准匹配质量高的。

功能：
  1. 硅基流动：抓官方价格页(https://siliconflow.cn/pricing) 每行“免费/¥”标记，
     明确收费的最高优先级排除（防再把 GLM-5.3-Flash 这类收费模型误当免费）；
     再对免费候选 LLM 逐个发极轻探活请求（max_tokens=5）。
  2. 百炼（阿里云 DashScope）：/compatible-mode/v1/models 拉实时清单，
     按 adaptive_models 的免费候选规则筛选，逐个探活（max_tokens=10，
     低于 10 会被百炼判 400 参数错误）；403=额度用尽/无权限即剔除，
     429/超时/5xx=这次抖了、保留旧条目。
     百炼是“每月免费额度（限额）”，不是永久免费，note 标 🟡 区分。
  3. 内置质量评分表（按模型家族/参数量/实测审查能力），自动排序写入
     config/free_models.json；保留人工 enabled/priority 覆盖。
  4. 免费模型每日 04:10 由 automation_mirror 以 --auto 触发；--auto 带安全闸：
     两个平台都没取到可信新数据 / 可用模型 <2 个 → 放弃写入，绝不把池清空。
  5. 探活结果写入 金水谣数据/free_model_status.json（健康闭环复用）。

用法：
  E:\\Python314\\python.exe tools/sync_free_models.py            # 全量同步（建议每月/换模型时手动跑）
  E:\\Python314\\python.exe tools/sync_free_models.py --dry-run  # 只打印候选不写文件
  E:\\Python314\\python.exe tools/sync_free_models.py --keep     # 保留现有配置中的手动条目(默认覆盖)
  E:\\Python314\\python.exe tools/sync_free_models.py --auto     # 无人值守每日同步（带安全闸）
  E:\\Python314\\python.exe tools/sync_free_models.py --include-all  # 全量纳入所有探活成功的模型(不推荐, 会把付费当免费)

安全：探活只发 5~10 token 的极小请求，不产生实质费用；只写 config/ 与 金水谣数据/ 非敏感区。
免费判定依据（2026-12-09 校准）：
  - 硅基主：官方价格页明写「免费」/「¥」标记 —— 官网模型广场的 outputPrice 已不可靠（常缺失），
    只作辅助，不再作为「inputPrice==0 且 outputPrice==0」的判定依据
  - 硅基备：官方页抓取失败时回退 _FREE_VERIFIED_IDS（实测+账单对账过的精确 ID 集合）
  - 百炼：按 adaptive_models 的免费候选规则（qwen3- / qwen3. 前缀族）实时发现 + 逐个探活，
    记 provider.quota=monthly_free，与硅基「真免费」区分
  - 禁：家族前缀/名称特征推断（曾被 GLM-4-32B 冒充免费烧掉 ¥0.72）
"""

import os
import re
import sys
import json
import time
import urllib.request

# 确保项目根目录在路径中（本工具按 python tools/sync_free_models.py 手动运行）
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from utils.safe_json import safe_write_json

_BASE = _PROJECT_ROOT
_CONFIG = os.path.join(_BASE, "config", "free_models.json")
_STATUS = os.path.join(_BASE, "金水谣数据", "free_model_status.json")
_SECRET_DIR = os.path.join(os.path.expanduser("~"), ".jinshuiyao-secrets")

# ── 质量评分表（0-100）：按模型家族 + 参数量 + 已知审查/推理能力 ──
# 实测校准（2026-08-04）：GLM-4-32B-0414 检出4条含注入P0 > GLM-4.5-Air 3条 > R1-8B 4条偏保守
# > GLM-4-9B-0414 3条 > Qwen2.5-7B 弱
_QUALITY_TABLE = [
    # (前缀匹配, 质量分)
    # JS-20261205-25：Flash/轻量变体必须排在家族旗舰之前，否则 prefix 匹配会把
    # GLM-5.3-Flash 误判成 GLM-5 旗舰的 96 分，重任务选到轻量模型导致质量下降。
    ("zai-org/GLM-5.3-Flash", 78),
    ("zai-org/GLM-5", 96),
    ("THUDM/GLM-4-32B", 95),
    ("zai-org/GLM-4.5-Air", 92),
    ("zai-org/GLM-5", 96),
    ("THUDM/GLM-Z1-32B", 94),
    ("deepseek-ai/DeepSeek-R1-0528", 80),
    ("deepseek-ai/DeepSeek-V3", 90),
    ("deepseek-ai/DeepSeek-V4", 93),
    ("Qwen/Qwen3.5-30B", 88),
    ("Qwen/Qwen3.5-32B", 88),
    ("Qwen/Qwen3.5-27B", 85),
    ("Qwen/Qwen3.5-14B", 82),
    ("Qwen/Qwen3.5-9B", 78),
    ("Qwen/Qwen3.5-4B", 70),
    ("Qwen/Qwen2.5-7B", 60),
    ("Qwen/Qwen2.5-72B", 89),
    ("THUDM/GLM-4-9B", 75),
    ("THUDM/GLM-Z1-9B", 76),
    ("tencent/Hunyuan-A13B", 77),
    ("tencent/Hunyuan-MT-7B", 55),
    ("moonshotai/Kimi-K2.7", 91),
    ("stepfun-ai/Step-3.5-Flash", 79),
    ("inclusionAI/Ling-flash-2.0", 72),
    ("inclusionAI/Ling-mini-2.0", 62),
]

_JSON_MODE_SUPPORT = {
    "THUDM/GLM-4-32B-0414": True,
    "THUDM/GLM-4-9B-0414": True,
    "zai-org/GLM-4.5-Air": False,   # 实测 400
    "Qwen/Qwen2.5-7B-Instruct": True,
}

# ── 兜底白名单（官方价格页抓取失败时用）──
# 2026-08-05 暴力实测 + 账单核对: 这 4 个模型调用计费项为 free-text-model.online(单价=0), 真免费。
# 官方价格表验证一致(入=出=0)。若官方页抓取可用, 以价格表为准自动扩展。
_FREE_VERIFIED_IDS = {
    "deepseek-ai/DeepSeek-R1-0528-Qwen3-8B",
    "THUDM/GLM-Z1-9B-0414",
    "THUDM/GLM-4-9B-0414",
    "Qwen/Qwen2.5-7B-Instruct",
}

# 非 LLM 模型（图像/视频/语音/嵌入/重排）直接跳过
_NON_LLM_HINTS = ("Image", "VL-", "Embedding", "Reranker", "ASR", "T2V", "I2V",
                  "OCR", "Whisper", "Text2Audio", "TTS", "SD-", "FLUX",
                  "bge", "SenseVoice", "Kolors", "GSR", "CosyVoice", "MOSS-Image")

# 官方模型广场页（内嵌实时价格 RSC 流）
_MODEL_HUB_URL = "https://siliconflow.cn/models"
# 官方价格页（明确标注“免费”/“¥”，是免费判定的最终权威源）
_PRICING_URL = "https://siliconflow.cn/pricing"


def _fetch_pricing_free_ids():
    """从官方价格页提取“明确标注免费”的模型 ID 集合。

    为什么不用模型广场页：2026-12-09 实测广场页 outputPrice 普遍缺失，
    会把收费模型（如 GLM-5.3-Flash ¥0.8/¥2.8）误判成“输入 0 元=免费”。
    价格页每行直接写“免费”或“¥”，以它为准最稳。
    """
    try:
        req = urllib.request.Request(_PRICING_URL, headers={"User-Agent": "Mozilla/5.0"})
        html = urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "replace")
    except Exception as e:
        print(f"[sync_free_models] 抓取官方价格页失败: {e}，回退广场页/白名单")
        return set()
    free, paid = set(), set()
    for m in re.finditer(r'title="([^"]+)"', html):
        mid = m.group(1)
        if "/" not in mid:
            continue
        nxt = html.find('title="', m.end())
        seg = html[m.start(): nxt if nxt > 0 else m.start() + 3000]
        if "¥" in seg:
            paid.add(mid)          # 明确收费：最高优先级，哪怕广场页写 input=0
        elif "免费" in seg:
            free.add(mid)
    return free, paid


def parse_price_fields(d):
    """兼容官网新旧价格字段，返回 (input_price, output_price)。

    【为什么需要】官网对免费老模型仍用旧字段 price:"0"（无 inputPrice/outputPrice），
    老代码只读新字段 → 读成 (None, None) → 判为收费 → dry-run 报"免费 0 个"，
    实际上官网有 20+ 免费模型。三种字段统一在这里解析：
      - 新体系 inputPrice / outputPrice
      - 旧体系 price（单一价，input=output 同值）
      - 都没有 → (None, None) 保守判收费，不误把收费模型放进免费池
    """
    def fnum(v):
        if v is None or v == "":
            return None
        try:
            return float(v)
        except (ValueError, TypeError):
            return None

    inp = fnum(d.get("inputPrice"))
    out = fnum(d.get("outputPrice"))
    if inp is not None or out is not None:
        return inp, out
    # 新字段都不存在 → 试旧字段 price（单一价，input/output 同值）
    legacy = fnum(d.get("price"))
    if legacy is not None:
        return legacy, legacy
    return None, None


def _fetch_official_prices():
    """抓官方模型广场页, 提取 {model_id: {input, output, json_mode, context_len}}。

    页面为 Next.js RSC: self.__next_f.push([1,"<双重转义JSON字符串>"]);
    模型对象含 modelName/inputPrice/outputPrice/jsonModeSupport/contextLen/subType/type。
    抓取失败返回 {}（调用方回退 _FREE_VERIFIED_IDS）。
    """
    try:
        req = urllib.request.Request(_MODEL_HUB_URL, headers={"User-Agent": "Mozilla/5.0"})
        html = urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "replace")
        out = {}
        for sm in re.finditer(r"<script>self\.__next_f\.push", html):
            seg = html[sm.start():html.find("</script>", sm.start())]
            if "modelId" not in seg:
                continue
            k = seg.find('[1,"')
            if k < 0:
                continue
            i, n = k + 3, len(seg)
            while i < n:
                c = seg[i]
                if c == "\\":
                    i += 2
                    continue
                if c == '"' and seg[i + 1:i + 3] == '])':
                    payload = seg[k + 3:i + 1]
                    try:
                        inner = json.loads(payload)
                    except Exception:
                        break
                    di = inner.find('"data":[')
                    if di < 0:
                        break
                    arr, j, depth, in_str = [], di + len('"data":'), 0, False
                    while j < len(inner):
                        ch = inner[j]
                        if in_str:
                            if ch == "\\":
                                j += 1
                            elif ch == '"':
                                in_str = False
                        elif ch == '"':
                            in_str = True
                        elif ch == "[":
                            depth += 1
                        elif ch == "]":
                            depth -= 1
                            if depth == 0:
                                break
                        j += 1
                    if depth != 0:
                        break
                    try:
                        models = json.loads(inner[di + len('"data":'):j + 1])
                    except Exception:
                        break
                    def fnum(v):
                        try:
                            return float(v)
                        except Exception:
                            return None
                    for d in models:
                        name = d.get("modelName")
                        if not name:
                            continue
                        inp, outp = parse_price_fields(d)  # 兼容新旧价格字段
                        out[name] = {
                            "input": inp,
                            "output": outp,
                            "json_mode": bool(d.get("jsonModeSupport")),
                            "context_len": fnum(d.get("contextLen")),
                            "sub_type": d.get("subType"),
                            "mtype": d.get("type"),
                        }
                    return out
                i += 1
    except Exception as e:
        print(f"[sync_free_models] 抓取官方价格页失败: {e}，回退已验证白名单")
    return {}


def _read_secret(fname):
    p = os.path.join(_SECRET_DIR, fname)
    try:
        if os.path.isfile(p):
            return open(p, "r").read().strip()
    except Exception:
        pass
    return ""


def _quality(mid):
    for prefix, q in _QUALITY_TABLE:
        if mid.startswith(prefix):
            return q
    return 40


def _is_llm(mid):
    low = mid
    return not any(h in low for h in _NON_LLM_HINTS)


# 官方价格表（全局，由 main 填入）；为空时 _in_free_hint 回退已验证白名单
_OFFICIAL_PRICES = {}
# 官方价格页明确标注“免费”的模型 ID（最高优先级判定源）
_PRICING_FREE = set()
# 官方价格页明确标价（¥）的模型：即使广场页写 input=0，也禁止当免费
_PRICING_PAID = set()


def _in_free_hint(mid):
    """免费判定（JS-20261205-25 修订）。

    新判据：sub_type=chat 且 inputPrice==0 即为免费候选（不再强求 output==0）。

    依据（2026-12-05 实测官方价格表）：
      - 44 个收费 chat 模型的 inputPrice 全部 > 0（最低 0.35）；
      - 11 个 inputPrice==0 的模型全部产出 None 的 outputPrice；
      - 已知确认免费的 4 个（Qwen2.5-7B/GLM-4-9B/GLM-Z1-9B/DeepSeek-R1-8B）均符合 input==0。
    官网改版后 outputPrice 普遍缺失，若仍要求 output==0 会导致"永远 0 个免费"。

    安全兜底（仍保留，防误扣费）：
      - 这里只决定"候选"，最终纳入还要过 _probe 探活（真能调通）；
      - 万一某模型 input=0 但 output 收费，探活只发 max_tokens=5，代价极小；
      - 每次同步日志会明确列出"新增了哪些"，可回溯。
    """
    if mid in _PRICING_PAID:
        return False          # 官方价格页明确收费：最高优先级，哪怕广场页 input=0
    if mid in _PRICING_FREE:
        return True           # 官方价格页明确免费
    info = _OFFICIAL_PRICES.get(mid)
    if info is not None:
        if info.get("sub_type") != "chat":
            return False
        # input==0 视为免费；output 若明确 >0 则不纳入（真有输出收费就排除）
        if info.get("input") != 0:
            return False
        out = info.get("output")
        return out is None or out == 0
    return mid in _FREE_VERIFIED_IDS


def _is_price_unknown(mid):
    """价格"未知"判定（JS-20261205-25）。

    背景：SiliconFlow 官网改版后，部分模型的 outputPrice 字段缺失（None），
    而 inputPrice 明确为 0。此前的判定要求 input==0 且 output==0，
    output 缺失即判收费 → 大批可能免费的模型被丢弃，同步永远报"免费 0 个"。

    这里单独识别"输入免费但输出未知"的模型，**只作候选提示，绝不自动纳入**：
    因为 output 未知时无法排除收费，自动加进免费池有烧钱风险（历史上
    GLM-4-32B 曾被误当免费烧掉 ¥0.72）。宁可不加，也要让人先确认。
    """
    info = _OFFICIAL_PRICES.get(mid)
    if not info:
        return False
    if info.get("sub_type") != "chat":
        return False
    return info.get("input") == 0 and info.get("output") is None


def _is_transient_probe_err(err):
    """探活失败是「这次网络/限流抖了」还是「模型确实不能用」。

    JS-20261209-16：硅基免费额度模型常有限流（429）和偶发 5xx，探活一次失败
    不等于不能用；旧实现直接丢条目，等于让免费池悄悄变窄。这里把这类失败
    归为 transient，保留旧条目，下次同步再探。
    """
    s = str(err or "").lower()
    return any(k in s for k in ("429", "500", "502", "503", "504",
                                "timed out", "timeout", "connection",
                                "rate limit", "too many requests",
                                "temporarily"))


def _probe(mid, api_key, base_url, json_mode, timeout=20):
    """极轻探活：max_tokens=5 的 pong 请求。返回 (ok, err)"""
    body = {
        "model": mid,
        "messages": [{"role": "user", "content": "pong"}],
        "max_tokens": 5,
        "temperature": 0.1,
    }
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    payload = json.dumps(body).encode("utf-8")
    headers = {"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"}
    try:
        req = urllib.request.Request(base_url, data=payload, headers=headers)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return True, ""
    except Exception as e:
        return False, str(e)[:100]


# ── 百炼（阿里云 DashScope）：每月免费额度（限额），与硅基“真免费”区分 ──
# 每个模型独立计量免费额度，用尽返回 403 Free quota exhausted；额度可能每月重置。
# 所以探活成功只代表“这个模型当前还有额度”，不是永久免费 → note 标 🟡。
_DASHSCOPE_MODELS_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1/models"
_DASHSCOPE_CHAT_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions"


def _probe_dashscope(mid, key, timeout=12):
    """百炼单模型探活：返回 "ok" / "excluded" / "transient"。

    403=免费额度用尽或无权限、400=不支持对话、404=已下线 → excluded（从池里剔除）；
    429/5xx/超时/网络异常 → transient（本次不动、保留旧条目，防网络抖动误删）。

    ⚠️ JS-20261209-13 实测：max_tokens 不能取 1——百炼部分模型要求
    「Range of max_tokens should be [10, 16384]」，取 1 会被判 400 参数错误，
    进而把一个本来有免费额度、能正常对话的模型误当「不支持对话」剔除。
    这里取 10（最小值），既能探通又不浪费额度。
    """
    body = json.dumps({"model": mid,
                       "messages": [{"role": "user", "content": "hi"}],
                       "max_tokens": 10}).encode("utf-8")
    req = urllib.request.Request(
        _DASHSCOPE_CHAT_URL, data=body,
        headers={"Content-Type": "application/json",
                 "Authorization": f"Bearer {key}"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            resp.read()
        return "ok"
    except urllib.error.HTTPError as e:
        if e.code in (400, 403, 404):
            try:
                msg = e.read().decode("utf-8", "replace")[:160]
            except Exception:
                msg = ""
            print(f"  [SKIP] {mid} (HTTP {e.code} {msg})")
            return "excluded"
        return "transient"
    except Exception:
        return "transient"


def _sync_dashscope(key, old_models):
    """同步百炼“每月免费额度”模型池；返回 (models, fresh)。

    fresh=False 表示这次没拿到可信数据（无 key / /models 失败 / 全 transient），
    调用方应原样保留旧配置，绝不能把池打空。
    """
    if not key:
        print("[sync_free_models] 无百炼密钥，跳过百炼，保留现有百炼池")
        return list(old_models.values()), False
    try:
        from core.ai.adaptive_models import (
            list_llm_models, filter_free_candidates, free_candidate_score)
    except Exception as e:
        print(f"[sync_free_models] 加载百炼免费候选规则失败: {e}")
        return list(old_models.values()), False
    live = list_llm_models(key)
    if not live:
        print("[sync_free_models] 百炼 /models 未返回模型（网络/密钥），保留现有百炼池")
        return list(old_models.values()), False
    cands = filter_free_candidates(live, limit=40)
    print(f"[sync_free_models] 百炼：实时 {len(live)} 个 LLM，"
          f"免费额度候选 {len(cands)} 个（逐个探活）")
    kept, transient = [], set()
    ok_count = 0
    for mid in cands:
        st = _probe_dashscope(mid, key)
        if st == "ok":
            print(f"  [OK ] q={free_candidate_score(mid):3d} {mid}")
            kept.append(mid)
            ok_count += 1
        elif st == "transient":
            transient.add(mid)
        time.sleep(0.2)
    # 网络抖动的模型保留旧条目，避免一次抖动把池打空
    for mid in old_models:
        if mid in transient and mid not in kept:
            kept.append(mid)
    if not kept or ok_count == 0:
        print("[sync_free_models] 百炼免费额度候选全部不可用，保留现有百炼池")
        return list(old_models.values()), False
    kept.sort(key=free_candidate_score, reverse=True)
    models = []
    for idx, mid in enumerate(kept, start=1):
        old = old_models.get(mid, {})
        old_note = old.get("note", "")
        models.append({
            "id": mid,
            "priority": old.get("priority", 50 + idx),
            "quality": old.get("quality", free_candidate_score(mid)),
            "json_mode": False,
            "enabled": old.get("enabled", True),
            "note": (old_note if old_note.startswith("🟡") else
                     f"🟡百炼每月免费额度(限额, 用尽403自动剔除; "
                     f"{time.strftime('%Y-%m-%d')}同步)"),
        })
    return models, True


def _load_existing():
    try:
        with open(_CONFIG, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _save(cfg):
    os.makedirs(os.path.dirname(_CONFIG), exist_ok=True)
    safe_write_json(_CONFIG, cfg)


def main():
    dry_run = "--dry-run" in sys.argv
    keep_manual = "--keep" in sys.argv
    auto = "--auto" in sys.argv
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    old_cfg = _load_existing()
    old_providers = old_cfg.get("providers", {})
    old_sf = {m.get("id"): m for m in old_providers.get("siliconflow", {}).get("models", [])}
    old_ds = {m.get("id"): m for m in old_providers.get("dashscope", {}).get("models", [])}

    # ═══ 一、硅基流动：真免费（以官方价格页“免费”标记为准）═══
    sf_models, sf_fresh = list(old_sf.values()), False
    key = _read_secret("siliconflow_key.txt")
    if not key:
        print("[sync_free_models] 无硅基流动密钥，跳过硅基，保留现有硅基池")
    else:
        # 0) 抓官方价格表/价格页（免费判定权威源）
        global _OFFICIAL_PRICES, _PRICING_FREE, _PRICING_PAID
        _OFFICIAL_PRICES = _fetch_official_prices()
        _PRICING_FREE, _PRICING_PAID = _fetch_pricing_free_ids()
        if _PRICING_FREE or _PRICING_PAID:
            print(f"[sync_free_models] 硅基官方价格页：明确免费 {len(_PRICING_FREE)} 个 / "
                  f"明确收费 {len(_PRICING_PAID)} 个（收费优先排除）")
        if _OFFICIAL_PRICES and not _PRICING_FREE:
            free_cnt = sum(1 for v in _OFFICIAL_PRICES.values()
                           if v.get("input") == 0 and v.get("output") == 0
                           and v.get("sub_type") == "chat")
            print(f"[sync_free_models] 官方价格表: {len(_OFFICIAL_PRICES)} 个模型, "
                  f"其中免费对话 {free_cnt} 个 (inputPrice=outputPrice=0)")
            # JS-20261205-25：官网改版后 outputPrice 常缺失，导致 free_cnt 长期为 0。
            if free_cnt == 0 and len(_OFFICIAL_PRICES) > 20:
                unknown = [k for k in _OFFICIAL_PRICES if _is_price_unknown(k)]
                print(f"[sync_free_models] ⚠ 免费对话 0 个，但价格表有 "
                      f"{len(_OFFICIAL_PRICES)} 条——很可能官网价格字段变更"
                      f"（outputPrice 缺失）。判定源需人工复核，本次不新增免费模型。")
                if unknown:
                    print(f"[sync_free_models] 以下 {len(unknown)} 个模型「输入价=0、输出价未知」，"
                          f"是疑似免费候选（未确认，不自动纳入，避免误扣费）：")
                    for mid in sorted(unknown)[:15]:
                        print(f"    · {mid}")
                    print("[sync_free_models] 确认方法：先用极小请求试一次并核账单；"
                          "确认免费后可手动加入 config/free_models.json 的 models。")

        # 1) 拉模型清单
        all_ids = None
        try:
            req = urllib.request.Request(
                "https://api.siliconflow.cn/v1/models",
                headers={"Authorization": f"Bearer {key}"})
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            all_ids = sorted({m.get("id", "") for m in data.get("data", []) if m.get("id")})
        except Exception as e:
            print(f"[sync_free_models] 硅基拉取模型清单失败: {e}，保留现有硅基池")

        if all_ids is not None:
            llm_ids = [i for i in all_ids if _is_llm(i)]
            include_all = "--include-all" in sys.argv
            if not include_all:
                keep = [i for i in llm_ids if _in_free_hint(i)]
                print(f"[sync_free_models] 硅基平台共 {len(all_ids)} 个模型，LLM 候选 "
                      f"{len(llm_ids)} 个，官方价格页优先 + 白名单 {len(keep)} 个"
                      f"（--include-all 可全量，不推荐）")
                llm_ids = keep
            else:
                print(f"[sync_free_models] 硅基平台共 {len(all_ids)} 个模型，LLM 候选 "
                      f"{len(llm_ids)} 个（--include-all 全量）")

            # 2) 逐个探活（只探前 25 个质量最高的，控制耗时）
            llm_ids.sort(key=_quality, reverse=True)
            live = []
            transient_sf = []   # JS-20261209-16：这次抖了的（429/超时/5xx），保留旧条目
            for mid in llm_ids[:25]:
                q = _quality(mid)
                jm = _JSON_MODE_SUPPORT.get(mid, True)
                ok, err = _probe(mid, key, "https://api.siliconflow.cn/v1/chat/completions", jm)
                if not ok and _is_transient_probe_err(err):
                    transient_sf.append((q, mid))
                print(f"  [{'OK ' if ok else 'ERR'}] q={q:3d} {mid}" + ("" if ok else f" ({err})"))
                if ok:
                    live.append((q, mid))
                time.sleep(0.5)

            if not live:
                print("[sync_free_models] 硅基无可用免费模型，保留现有硅基池")
            else:
                live.sort(key=lambda x: -x[0])
                # 3) 生成硅基配置（保留旧条目手动覆盖字段）
                sf_models = []
                for idx, (q, mid) in enumerate(live, start=1):
                    old = old_sf.get(mid, {})
                    pinfo = _OFFICIAL_PRICES.get(mid)
                    if mid in _PRICING_FREE:
                        note = "✅官方价格页明确免费"
                    elif pinfo is not None:
                        note = (f"✅官方免费(价格表入¥{pinfo['input']}/出¥{pinfo['output']}/M, "
                                f"ctx={pinfo['context_len']}, json={pinfo['json_mode']})")
                    else:
                        note = f"✅免费(白名单) 自动发现({time.strftime('%Y-%m-%d')}) quality={q}"
                    sf_models.append({
                        "id": mid,
                        "priority": old.get("priority", idx),
                        "quality": old.get("quality", q),
                        "json_mode": old.get("json_mode", _JSON_MODE_SUPPORT.get(mid, True)),
                        "enabled": old.get("enabled", True),
                        "note": ("✅官方价格页明确免费" if mid in _PRICING_FREE
                                 else old.get("note", note)),
                    })
                if keep_manual:
                    live_ids = {m["id"] for m in sf_models}
                    for mid, m in old_sf.items():
                        if mid not in live_ids and m.get("enabled", False):
                            sf_models.append(m)
                            print(f"  [KEEP] {mid} (手动条目，探活未验证)")
                # 本次探活抖动（429/超时/5xx）的旧条目原样保留，别让一次限流把池变窄
                kept_ids = {m["id"] for m in sf_models}
                for _q, mid in transient_sf:
                    if mid in kept_ids:
                        continue
                    old = old_sf.get(mid)
                    if not old or not old.get("enabled", True):
                        continue
                    sf_models.append(old)
                    print(f"  [KEEP] {mid} (本次探活抖动，保留旧条目)")
                sf_models.sort(key=lambda x: x.get("priority", 99))
                sf_fresh = True

    # ═══ 二、百炼：每月免费额度（限额，用尽返回 403）═══
    ds_key = _read_secret("dashscope_key.txt")
    ds_models, ds_fresh = _sync_dashscope(ds_key, old_ds)

    # ═══ 三、组装配置（某平台本次无新鲜数据 → 原样保留旧条目）═══
    providers = {}
    if sf_models:
        providers["siliconflow"] = {
            "base_url": old_providers.get("siliconflow", {}).get(
                "base_url", "https://api.siliconflow.cn/v1/chat/completions"),
            "api_key_file": "siliconflow_key.txt",
            "json_mode": True,
            "models": sf_models,
        }
    if ds_models:
        providers["dashscope"] = {
            "base_url": _DASHSCOPE_CHAT_URL,
            "api_key_file": "dashscope_key.txt",
            "json_mode": False,
            "quota": "monthly_free",
            "models": ds_models,
        }
    if not providers:
        print("[sync_free_models] 两个平台都没有可用模型，保留现有配置不动")
        return 0

    cfg = {
        "_说明": old_cfg.get("_说明", "免费模型池配置（tools/sync_free_models.py 自动同步）"),
        "providers": providers,
        "fallback": old_cfg.get("fallback", {
            "provider": "deepseek",
            "api_key_file": "deepseek_key.txt",
            "api_key_env": "DEEPSEEK_API_KEY",
            "model_env": "DEEPSEEK_MODEL",
            "default_model": "deepseek-v4-pro",
        }),
        "health_check": old_cfg.get("health_check", {
            "enabled": True, "interval_minutes": 60,
            "timeout_seconds": 15, "probe_prompt": "ping",
        }),
        "notify": old_cfg.get("notify", {
            "on_all_free_down": True, "channel": "log",
            "status_file": "金水谣数据/free_model_status.json",
        }),
    }

    all_models = [m for p in providers.values() for m in p["models"]]

    if dry_run:
        print("\n[dry-run] 将写入：")
        for prov, pdata in providers.items():
            print(f"  [{prov}] {len(pdata['models'])} 个模型"
                  + ("（每月免费额度）" if pdata.get("quota") == "monthly_free" else "（真免费）"))
            for m in pdata["models"]:
                print(f"    p={m['priority']:2d} q={m['quality']:3d} {m['id']}")
        return 0

    if auto:
        # 无人值守安全闸：至少一个平台这次拿到可信新数据 + 池不空
        if not (sf_fresh or ds_fresh):
            print("[auto] 本次没有平台取到可信新数据，放弃写入（防止误删免费池）")
            return 0
        if len(all_models) < 2:
            print("[auto] 可用模型少于 2 个，放弃写入（防止把池清空）")
            return 0
        old_enabled = {mid for mid, m in list(old_sf.items()) + list(old_ds.items())
                       if m.get("enabled", True)}
        new_enabled = {m["id"] for m in all_models if m.get("enabled", True)}
        added = sorted(new_enabled - old_enabled)
        removed = sorted(old_enabled - new_enabled)
        import shutil
        try:
            shutil.copy2(_CONFIG, _CONFIG + ".bak")
        except Exception as e:
            # 备份失败不阻断同步，但必须说出来——静默吞掉会让"可回滚"变成假象。
            print(f"[auto] ⚠ 备份失败（继续写入，无法回滚）: {e}")
        log = os.path.join(_PROJECT_ROOT, "金水谣数据", "free_model_sync.log")
        try:
            with open(log, "a", encoding="utf-8") as f:
                f.write("%s auto: +%s -%s\n"
                        % (time.strftime("%Y-%m-%d %H:%M:%S"), added, removed))
        except Exception as e:
            print(f"[auto] ⚠ 写同步日志失败（配置已更新）: {e}")
        print("[auto] 新增:", added, "｜移除:", removed)

    _save(cfg)
    print(f"\n[sync_free_models] 已更新 {_CONFIG}: {len(all_models)} 个模型"
          f"（硅基 {len(sf_models)} + 百炼 {len(ds_models)}）")
    return 0

if __name__ == "__main__":
    sys.exit(main())
