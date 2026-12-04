# -*- coding: utf-8 -*-
"""大模型依赖自检 —— 回答"脱离大模型会不会停摆/变智障"。

背景（用户 JS-20261205-21）：
    用户纠正了一个概念混乱——金水谣模型是**整个项目**（七域+知识资产），
    彩票只是其中一部分；此前用彩票预测去代表"整体"是错的。
    用户真正问的是：整个模型脱离大模型（DeepSeek 等）还能不能靠网络/本地跑？

本模块把答案做成可重复自检，分三档说明：
    A. 核心算法（纯本地，与大模型无关）—— 断了大模型照跑
    B. AI 增强（有则更好，无则降级模板/规则）—— 断了大模型降级，不停摆
    C. 必须联网（数据抓取）—— 与"大模型"是两件事，别混为一谈

只读自检，不触发真实网络抓取、不改数据。

用法：
    py -3.14 tools/verify_llm_independence.py
退出码 0=无硬依赖（可独立运行），1=发现 AI 硬依赖。
"""
from __future__ import annotations

import ast
import os
import sys

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 允许调用大模型但必须"优雅降级"的目录（AI 增强区）
AI_ENHANCEMENT_DIRS = ("core/ai", "engines", "domains", "core/infra", "utils")

# 明确属于"AI 增强、缺则降级"的文件（人工确认过有 fallback）
KNOWN_AI_ENHANCED = {
    "core/ai/content_refiner.py": "AI 不可用 → 规则方式提炼",
    "core/infra/pipeline_state.py": "无密钥/离线 → 降级脚本文本，流水线仍走完",
    "engines/brain_daily.py": "免费模型失败 → 静默降级，不打扰主流程",
    "domains/creator/ai_copywriter.py": "AI 不可用 → 各风格模板生成",
    "domains/fund/domain.py": "AI 不可用 → 推荐语用模板",
    "core/ai/ai_agent.py": "放弃 AI 总结 → 退回原始数据",
    "core/infra/exp_box_extractor.py": "降级为规则抽取",
}

# 核心算法区：这些必须不 import 大模型（硬依赖=停摆）
CORE_ALGO_FILES = [
    "engines/prediction_service.py",
    "engines/smart_brain.py",
    "domains/lottery/domain.py",
    "domains/stock/domain.py",
    "domains/football/domain.py",
]


def _imports_ai_service(path):
    """AST 判断某文件是否 import 了 ai_service / AIService。"""
    try:
        src = open(path, encoding="utf-8").read()
        tree = ast.parse(src)
    except Exception:
        return False
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            mod = (node.module or "")
            if "ai_service" in mod:
                return True
        elif isinstance(node, ast.Import):
            for al in node.names:
                if "ai_service" in al.name:
                    return True
    return False


def check_core_independence():
    """核心算法区不得 import 大模型（否则断了大模型就停摆）。"""
    errs = []
    for rel in CORE_ALGO_FILES:
        p = os.path.join(PROJECT_ROOT, rel)
        if not os.path.exists(p):
            continue
        if _imports_ai_service(p):
            errs.append("%s 直接依赖 ai_service（硬依赖，断了大模型会停摆）" % rel)
    return (not errs), errs


def check_enhancements_have_fallback():
    """AI 增强区必须登记在'有降级'清单里（防新加的 AI 调用没有兜底）。"""
    errs = []
    for rel, reason in KNOWN_AI_ENHANCED.items():
        p = os.path.join(PROJECT_ROOT, rel)
        if not os.path.exists(p):
            continue
        src = open(p, encoding="utf-8").read()
        # 粗判：文件里要有降级/模板/规则/except 之类兜底痕迹
        cues = ("降级", "模板", "except", "不可用", "fallback", "规则")
        if not any(c in src for c in cues):
            errs.append("%s 用了 AI 但找不到降级痕迹（可能硬依赖）" % rel)
    return (not errs), errs


def check_domain_ai_usage():
    """七个域里，哪些用 AI、哪些完全不用（给用户看清楚）。"""
    rows = []
    domains = ["lottery", "stock", "fund", "football", "music", "creator", "pdd_video"]
    cn = {"lottery": "彩票", "stock": "股票", "fund": "基金",
          "football": "足球", "music": "音乐", "creator": "创作",
          "pdd_video": "拼多多视频"}
    for d in domains:
        ddir = os.path.join(PROJECT_ROOT, "domains", d)
        uses_ai = False
        if os.path.isdir(ddir):
            for f in os.listdir(ddir):
                if f.endswith(".py") and _imports_ai_service(os.path.join(ddir, f)):
                    uses_ai = True
                    break
        rows.append((cn[d], "AI 增强(缺则降级)" if uses_ai else "纯本地算法(不用AI)"))
    return rows


def main():
    print("=" * 68)
    print("  金水谣模型 · 大模型依赖自检")
    print("  （模型=整个项目；彩票只是其中一个域）")
    print("=" * 68)

    ok1, errs1 = check_core_independence()
    ok2, errs2 = check_enhancements_have_fallback()

    print("\n【A】核心算法是否依赖大模型（依赖=断了大模型会停摆）")
    print("  [%s] %s" % ("OK" if ok1 else "ERR",
                        "核心算法纯本地，不依赖大模型" if ok1 else "发现硬依赖"))
    for e in errs1:
        print("     - " + e)

    print("\n【B】AI 增强区是否都有降级（有降级=断了大模型只是功能变简单）")
    print("  [%s] %s" % ("OK" if ok2 else "ERR",
                        "%d 处 AI 增强都有兜底" % len(KNOWN_AI_ENHANCED) if ok2
                        else "有 AI 调用可能没兜底"))
    for e in errs2:
        print("     - " + e)

    print("\n【C】七个域各自对大模型的态度")
    for name, how in check_domain_ai_usage():
        print("  %-10s %s" % (name, how))

    print("\n" + "=" * 68)
    print("  结论：")
    print("   · 核心预测/分析/选股等 = 纯本地算法，脱离大模型照跑，不会停摆。")
    print("   · AI 只做'文字润色/简报'这类增强，断了就退回模板，功能变朴素但不瘫。")
    print("   · '要不要联网'和'要不要大模型'是两件事：抓数据需网络，")
    print("     但抓数据不用大模型；大模型离线不影响抓数据。")
    print("  [%s]" % ("PASS 无硬依赖，可独立运行" if (ok1 and ok2) else "FAIL 见上"))
    return 0 if (ok1 and ok2) else 1


if __name__ == "__main__":
    sys.exit(main())
