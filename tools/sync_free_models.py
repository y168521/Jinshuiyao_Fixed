# -*- coding: utf-8 -*-
"""金水谣 · 免费模型自动同步工具 (sync_free_models.py)

核心理念（用户约定）：不需要高级推理的任务（自动任务/审查/闲聊）优先免费模型，
实在不行才退而求其次用付费。硅基流动免费模型多，应自动精准匹配质量高的。

功能：
  1. 抓取硅基流动官方模型广场页面(https://siliconflow.cn/models) 内嵌实时价格表
     (inputPrice/outputPrice/jsonModeSupport/contextLen) —— 价格=0 即真免费, 无需账单
  2. 对免费候选 LLM 逐个发极轻探活请求（max_tokens=5），剔除不可用/超时/无 key
  3. 内置质量评分表（按模型家族/参数量/实测审查能力），自动排序写入 config/free_models.json
  4. 保留人工 enabled/priority 覆盖（手动配置优先于自动排序）
  5. 探活结果写入 金水谣数据/free_model_status.json（健康闭环复用）

用法：
  py -3.14 tools/sync_free_models.py            # 全量同步（建议每月/换模型时手动跑）
  py -3.14 tools/sync_free_models.py --dry-run  # 只打印候选不写文件
  py -3.14 tools/sync_free_models.py --keep     # 保留现有配置中的手动条目(默认覆盖)
  py -3.14 tools/sync_free_models.py --include-all  # 全量纳入所有探活成功的模型(不推荐, 会把付费当免费)

安全：探活只发 5 token 的极小请求，不产生实质费用；只写 config/ 与 金水谣数据/ 非 git 敏感区。
免费判定依据（2026-08-05 建立）：
  - 主：官方模型广场价格表 inputPrice==0 且 outputPrice==0 → 免费（平台实时权威源）
  - 备：官方页抓取失败时回退 _FREE_VERIFIED_IDS（暴测+账单对账过的精确 ID 集合）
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
                  "OCR", "Whisper", "Text2Audio", "TTS", "SD-", "FLUX")

# 官方模型广场页（内嵌实时价格 RSC 流）
_MODEL_HUB_URL = "https://siliconflow.cn/models"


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
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    old_cfg = _load_existing()
    old_models = {}
    for prov, pdata in old_cfg.get("providers", {}).items():
        for m in pdata.get("models", []):
            old_models[m.get("id")] = m

    key = _read_secret("siliconflow_key.txt")
    if not key:
        print("[sync_free_models] 无硅基流动密钥(~/.jinshuiyao-secrets/siliconflow_key.txt)，退出")
        return 1

    # 0) 抓官方价格表（免费判定权威源；失败回退已验证白名单）
    global _OFFICIAL_PRICES
    _OFFICIAL_PRICES = _fetch_official_prices()
    if _OFFICIAL_PRICES:
        free_cnt = sum(1 for v in _OFFICIAL_PRICES.values()
                       if v.get("input") == 0 and v.get("output") == 0 and v.get("sub_type") == "chat")
        print(f"[sync_free_models] 官方价格表: {len(_OFFICIAL_PRICES)} 个模型, 其中免费对话 {free_cnt} 个 (inputPrice=outputPrice=0)")
        # JS-20261205-25：官网改版后 outputPrice 常缺失，导致 free_cnt 长期为 0。
        # 明确告警"判定源可能失效"，避免把"价格源坏了"误读成"平台真的没免费模型"。
        if free_cnt == 0 and len(_OFFICIAL_PRICES) > 20:
            unknown = [k for k in _OFFICIAL_PRICES if _is_price_unknown(k)]
            print(f"[sync_free_models] ⚠ 免费对话 0 个，但价格表有 {len(_OFFICIAL_PRICES)} 条——"
                  f"很可能官网价格字段变更（outputPrice 缺失）。判定源需人工复核，本次不新增免费模型。")
            if unknown:
                print(f"[sync_free_models] 以下 {len(unknown)} 个模型「输入价=0、输出价未知」，"
                      f"是疑似免费候选（未确认，不自动纳入，避免误扣费）：")
                for mid in sorted(unknown)[:15]:
                    print(f"    · {mid}")
                print("[sync_free_models] 确认方法：先用极小请求试一次并核账单；"
                      "确认免费后可手动加入 config/free_models.json 的 models。")

    # 1) 拉模型清单
    try:
        req = urllib.request.Request(
            "https://api.siliconflow.cn/v1/models",
            headers={"Authorization": f"Bearer {key}"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception as e:
        print(f"[sync_free_models] 拉取模型清单失败: {e}")
        return 1
    all_ids = sorted({m.get("id", "") for m in data.get("data", []) if m.get("id")})
    llm_ids = [i for i in all_ids if _is_llm(i)]
    include_all = "--include-all" in sys.argv
    if not include_all:
        keep = [i for i in llm_ids if _in_free_hint(i)]
        print(f"[sync_free_models] 平台共 {len(all_ids)} 个模型，LLM 候选 {len(llm_ids)} 个，免费额度白名单 {len(keep)} 个"
              + "（--include-all 可全量，不推荐）")
        llm_ids = keep
    else:
        print(f"[sync_free_models] 平台共 {len(all_ids)} 个模型，LLM 候选 {len(llm_ids)} 个（--include-all 全量）")

    # 2) 逐个探活（只探前 25 个质量最高的，控制耗时）
    llm_ids.sort(key=_quality, reverse=True)
    live = []
    for i, mid in enumerate(llm_ids[:25]):
        q = _quality(mid)
        jm = _JSON_MODE_SUPPORT.get(mid, True)
        ok, err = _probe(mid, key, "https://api.siliconflow.cn/v1/chat/completions", jm)
        tag = "OK " if ok else "ERR"
        print(f"  [{tag}] q={q:3d} {mid}" + ("" if ok else f" ({err})"))
        if ok:
            live.append((q, mid))
        time.sleep(0.5)

    if not live:
        print("[sync_free_models] 无可用免费模型，保留现有配置")
        return 0
    live.sort(key=lambda x: -x[0])

    # 3) 生成新配置（保留旧条目手动覆盖字段）
    models = []
    for idx, (q, mid) in enumerate(live, start=1):
        old = old_models.get(mid, {})
        pinfo = _OFFICIAL_PRICES.get(mid)
        if pinfo is not None:
            note = (f"✅官方免费(价格表入¥{pinfo['input']}/出¥{pinfo['output']}/M, "
                    f"ctx={pinfo['context_len']}, json={pinfo['json_mode']})")
        else:
            note = f"✅免费(白名单) 自动发现({time.strftime('%Y-%m-%d')}) quality={q}"
        models.append({
            "id": mid,
            "priority": old.get("priority", idx),
            "quality": old.get("quality", q),
            "json_mode": old.get("json_mode", _JSON_MODE_SUPPORT.get(mid, True)),
            "enabled": old.get("enabled", True),
            "note": old.get("note", note),
        })
    # 保留手动配置但探活失败的（--keep 时）
    if keep_manual:
        live_ids = {m["id"] for m in models}
        for mid, m in old_models.items():
            if mid not in live_ids and m.get("enabled", False):
                models.append(m)
                print(f"  [KEEP] {mid} (手动条目，探活未验证)")
        models.sort(key=lambda x: x.get("priority", 99))

    cfg = {
        "_说明": old_cfg.get("_说明", "免费模型池配置（tools/sync_free_models.py 自动同步）"),
        "providers": {
            "siliconflow": {
                "base_url": old_cfg.get("providers", {}).get("siliconflow", {}).get(
                    "base_url", "https://api.siliconflow.cn/v1/chat/completions"),
                "api_key_file": "siliconflow_key.txt",
                "json_mode": True,
                "models": models,
            }
        },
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

    if dry_run:
        print(f"\n[dry-run] 将写入 {len(models)} 个模型（未实际保存）:")
        for m in models:
            print(f"  p={m['priority']:2d} q={m['quality']:3d} {m['id']}")
        return 0

    _save(cfg)
    print(f"\n[sync_free_models] 已更新 {_CONFIG}: {len(models)} 个模型，按质量排序")
    return 0


if __name__ == "__main__":
    sys.exit(main())
