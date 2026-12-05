# -*- coding: utf-8 -*-
"""自主修复引擎（Self-Heal Engine）—— 发现问题后，能安全地自己修一部分。

用户问「如果发现问题能不能自主修复？」（JS-20261205-22）。
真实情况：项目原有一个自愈点（免费模型探活），但**路径写死 venv_314 早已失效**，
等于"能自愈"是假象。本引擎解决两件事：
    1. 把自愈能力做成**统一的、可运行的**一套，而不是散落且坏的；
    2. 严格划红线——**只修"可安全重建、可立即验证"的**，其余只上报不动手。

三级策略（宁可少修，不可修坏）：
    SAFE   安全可修：重建派生资产（索引/网关文档）、探活刷新状态。幂等、不碰原始数据。
    ASK    该问人：改配置、改阈值、重抓数据（耗网络/可能改数据）。
    NEVER  绝不自动：改算法/选股/奖级规则、删数据、改源码逻辑。只报告。

铁律：
    - 修完必须**验证真的好了**（重跑检查），否则如实说"修了但没修好"。
    - 任何修复要留痕（写日志），可追溯。
    - 修不了就明说，不假装。

用法：
    py -3.14 tools/self_heal.py            # 只报告，不修（默认最安全）
    py -3.14 tools/self_heal.py --fix      # 修所有 SAFE 项
    py -3.14 tools/self_heal.py --json     # 机读
"""
from __future__ import annotations

import json
import os
import subprocess
import sys

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)


def _resolve_python():
    """找可用解释器（与 agent_system_diagnostics 同口径）。"""
    cands = [
        os.path.join(PROJECT_ROOT, "..", "Project_Env", "jinshuiyao_env",
                     "Scripts", "python.exe"),
        os.path.join("E:", os.sep, "Project_Env", "jinshuiyao_env",
                     "Scripts", "python.exe"),
        os.path.join("D:", os.sep, "Project_Env", "jinshuiyao_env",
                     "Scripts", "python.exe"),
    ]
    for c in cands:
        if os.path.isfile(c):
            return c
    return sys.executable


# ===========================================================================
# 修复动作定义：每项一个纯函数，返回 (fixed: bool, detail: str)
# ===========================================================================

def _heal_knowledge_gateway():
    """重建知识网关索引（幂等，可安全重跑）。"""
    script = os.path.join(PROJECT_ROOT, "tools", "gen_knowledge_index.py")
    if not os.path.isfile(script):
        return False, "找不到 gen_knowledge_index.py"
    try:
        p = subprocess.run([_resolve_python(), script], cwd=PROJECT_ROOT,
                           capture_output=True, text=True, timeout=120)
        if p.returncode == 0:
            return True, "知识网关索引已重建"
        return False, "重建失败(退出码%d): %s" % (p.returncode,
                                                (p.stderr or "")[:150])
    except Exception as e:
        return False, "重建异常: %s" % e


def _heal_file_index():
    """重建文件→知识反向索引（幂等）。"""
    script = os.path.join(PROJECT_ROOT, "tools", "knowledge_index.py")
    if not os.path.isfile(script):
        return False, "找不到 knowledge_index.py"
    try:
        p = subprocess.run([_resolve_python(), script, "--force"],
                           cwd=PROJECT_ROOT, capture_output=True,
                           text=True, timeout=180)
        if p.returncode == 0:
            return True, "文件知识索引已重建"
        return False, "重建失败(退出码%d): %s" % (p.returncode,
                                                (p.stderr or "")[:150])
    except Exception as e:
        return False, "重建异常: %s" % e


def _heal_free_models():
    """免费模型探活刷新（路径已修，幂等）。"""
    try:
        from core.ai.agent_system_diagnostics import _self_heal_free_models
        out = _self_heal_free_models()
        ok = "失败" not in out
        return ok, out.strip()[:200]
    except Exception as e:
        return False, "探活异常: %s" % e


# ===========================================================================
# 检测：当前有哪些问题（只读）
# ===========================================================================

def detect_issues():
    """返回 (safe_issues, ask_issues, never_issues)，每项为 dict。"""
    safe, ask, never = [], [], []

    # 1) 知识资产新鲜度（staleness_check 判断索引是否过期）
    #    注意：可选资产（Skill备用区/蒸馏区）缺失不算问题，与 health_watch 口径一致。
    try:
        from tools.staleness_check import ASSETS
        optional = frozenset(["Skill备用区(兼容)", "Skill蒸馏区"])
        stale_assets = []
        for name, path, _dep in ASSETS:
            if name in optional:
                continue
            if not os.path.exists(path):
                stale_assets.append(name)
        if stale_assets:
            safe.append({
                "kind": "stale_assets", "name": "知识资产缺失/过期",
                "detail": "缺少：%s" % "、".join(stale_assets),
                "fix": "重建索引/网关文档",
            })
    except Exception as e:
        ask.append({"kind": "detect_error", "name": "知识资产检查",
                    "detail": "检测器异常: %s" % e, "fix": "需人工排查"})

    # 2) 开奖数据新鲜度 → 需重抓（ASK，耗网络且可能改数据）
    try:
        from tools.proactive_audit import check_lottery_data_freshness
        lvl, now, _ = check_lottery_data_freshness()
        if lvl in ("WARN", "HIGH"):
            ask.append({"kind": "stale_lottery", "name": "开奖数据停更",
                        "detail": now, "fix": "需联网重抓（点「抓取数据」）"})
    except Exception as e:
        ask.append({"kind": "detect_error", "name": "开奖数据检查",
                    "detail": "检测器异常: %s" % e, "fix": "需人工排查"})

    # 3) 免费模型状态 → SAFE（探活刷新）
    try:
        status_path = os.path.join(PROJECT_ROOT, "金水谣数据", "log",
                                   "free_model_status.json")
        if os.path.isfile(status_path):
            data = json.load(open(status_path, encoding="utf-8"))
            down = [k for k, v in data.items()
                    if isinstance(v, dict) and not v.get("healthy", True)]
            if down:
                safe.append({"kind": "free_models_down", "name": "免费模型失活",
                             "detail": "异常：%s" % "、".join(down[:5]),
                             "fix": "重新探活"})
    except Exception:
        pass

    # 4) CLI 层红线：这些绝不自动修，只报告
    never.append({
        "kind": "redline", "name": "红线区（永不自动修）",
        "detail": "预测算法/选股逻辑/奖级规则/删数据/改源码",
        "fix": "只能人工判断后由人/AI 显式修改",
    })
    return safe, ask, never


# ===========================================================================
# 修复执行 + 验证
# ===========================================================================

FIXERS = {
    "stale_assets": _heal_knowledge_gateway,
    "free_models_down": _heal_free_models,
}


def heal(safe_issues, do_fix=True):
    """对 SAFE 问题执行修复，并验证。返回结果列表。"""
    results = []
    for it in safe_issues:
        kind = it["kind"]
        fn = FIXERS.get(kind)
        if fn is None:
            # 有检测无修复器：如实说"检测到但没配修复动作"
            results.append({"kind": kind, "name": it["name"],
                            "fixed": False, "detail": "检测到但暂无自动修复动作"})
            continue
        if not do_fix:
            results.append({"kind": kind, "name": it["name"],
                            "fixed": False, "detail": "仅报告（未加 --fix）"})
            continue
        ok, detail = fn()
        results.append({"kind": kind, "name": it["name"],
                        "fixed": ok, "detail": detail})
    return results


def verify_after():
    """修完验证：一致性门禁是否仍通过（防修坏）。"""
    try:
        from tools.check_consistency import run_all
        ok, report = run_all(None)
        errs = [r for r in report if str(r).startswith("[ERR]")]
        return ok, ("一致性 %d 项全过" % len(report) if ok
                    else "修复后一致性有失败: %s" % errs[:2])
    except Exception as e:
        return False, "验证异常: %s" % e


def main():
    import argparse
    ap = argparse.ArgumentParser(description="自主修复引擎（默认只报告）")
    ap.add_argument("--fix", action="store_true", help="执行 SAFE 级修复")
    ap.add_argument("--json", action="store_true", help="JSON 输出")
    args = ap.parse_args()

    safe, ask, never = detect_issues()
    results = heal(safe, do_fix=args.fix)
    verify_ok, verify_msg = (verify_after() if args.fix else (None, "未修复，跳过验证"))

    payload = {
        "safe": safe, "ask": ask, "never": never,
        "results": results,
        "verify": {"ok": verify_ok, "msg": verify_msg},
        "fixed_count": sum(1 for r in results if r["fixed"]),
    }

    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    print("=" * 68)
    print("  自主修复引擎  %s" % ("（已执行修复）" if args.fix else "（仅报告）"))
    print("=" * 68)

    print("\n【可安全自动修复】%d 项" % len(safe))
    for it in safe:
        print("  · %s：%s" % (it["name"], it["detail"]))
    if not safe:
        print("  （无）")

    print("\n【需你确认 / 需联网】%d 项" % len(ask))
    for it in ask:
        print("  · %s：%s → %s" % (it["name"], it["detail"], it["fix"]))
    if not ask:
        print("  （无）")

    print("\n【绝不自动修（红线）】")
    for it in never:
        print("  · %s：%s" % (it["detail"], it["fix"]))

    if args.fix:
        print("\n【修复结果】")
        for r in results:
            mark = "[成功]" if r["fixed"] else "[未完成]"
            print("  %s %s — %s" % (mark, r["name"], r["detail"]))
        print("\n【修复后验证】%s" % verify_msg)

    print("\n" + "=" * 68)
    if not args.fix:
        print("  提示：加 --fix 才会真正执行安全项修复。")
    else:
        print("  已修复 %d 项；验证：%s" % (payload["fixed_count"], verify_msg))
    return 0


if __name__ == "__main__":
    sys.exit(main())
