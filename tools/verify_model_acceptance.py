# -*- coding: utf-8 -*-
"""P6 全量验收：把需求说明书 V1-V14 逐条变成可跑检查。

原则：**能自动验的自动验，验不了的如实标"需人工"**，绝不假装全通过。
只读、不写业务文件、不联网。

用法：
    py -3.14 tools/verify_model_acceptance.py
退出码 0=自动项全过，1=有自动项不过。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

# 验收项：编号、名称、检查函数（返回 (ok, detail) 或 None=需人工）
MANUAL = "manual"


def _v1_import_ok():
    """V1 接入成功：模型内核可导入、可实例化。"""
    try:
        from utils.model_guard import current_state, summary
        st, _ = current_state()
        s = summary()
        return st in ("normal", "readonly", "stopped"), "内核可导入，当前态=%s" % st
    except Exception as e:
        return False, "导入失败: %s" % e


def _v2_consistency():
    """V2 一致性门禁全过。"""
    try:
        from tools.check_consistency import run_all
        ok, report = run_all(None)
        errs = [r for r in report if r.startswith("[ERR]")]
        return ok, "一致性 %d 项，%s" % (
            len(report), "全过" if ok else "失败项: %s" % errs[:3])
    except Exception as e:
        return False, "运行一致性异常: %s" % e


def _v3_kernel_pure():
    """V14 内核纯净：无业务名、仅标准库。"""
    try:
        from tools.verify_multi_host import _check_kernel_pure, _check_kernel_std_only
        ok1, m1 = _check_kernel_pure()
        ok2, m2 = _check_kernel_std_only()
        return (ok1 and ok2), "%s；%s" % (m1, m2)
    except Exception as e:
        return False, "检查异常: %s" % e


def _v4_multi_host():
    """V9 多宿主可接：假想宿主独立运行。"""
    try:
        from tools.verify_multi_host import _simulate_foreign_host
        return _simulate_foreign_host()
    except Exception as e:
        return False, "检查异常: %s" % e


def _v5_guard_blocks():
    """V7 缰绳有效：只读态真拦写入。"""
    try:
        import tempfile
        from utils.model_guard import allows, STATE_READONLY
        d = tempfile.mkdtemp()
        p = os.path.join(d, "mg.json")
        json.dump({"state": STATE_READONLY}, open(p, "w"))
        ok_write = allows("write", is_write=True, path=p)[0]
        ok_read = allows("analyze", path=p)[0]
        ok = (ok_write is False) and (ok_read is True)
        return ok, "只读拦写=%s 放读=%s" % (not ok_write, ok_read)
    except Exception as e:
        return False, "检查异常: %s" % e


def _v6_impact_probe():
    """V5 影响推演：能反向查出受影响链路。"""
    try:
        from tools.impact_probe import probe
        p = probe(["models/lottery_data.py"])
        n = len(p["impacted_chains"])
        return n > 0, "改 lottery_data 波及 %d 条链" % n
    except Exception as e:
        return False, "检查异常: %s" % e


def _v7_business_map():
    """V10 全项目覆盖：业务地图含七域。"""
    try:
        idx = os.path.join(PROJECT_ROOT, "知识网关索引.md")
        t = open(idx, encoding="utf-8").read()
        need = ["彩票", "股票", "基金", "足球", "音乐", "创作", "拼多多视频"]
        miss = [x for x in need if x not in t]
        return not miss, ("七域齐全" if not miss else "缺: %s" % miss)
    except Exception as e:
        return False, "检查异常: %s" % e


def _v8_seven_domains_load():
    """V2 全项目无回归：七域都能从统一入口加载。"""
    try:
        from core.ai.ai_agent import JinshuiyaoAgent
        a = JinshuiyaoAgent()
        names = ["lottery", "stock", "fund", "football", "music", "creator", "pdd_video"]
        got = [n for n in names if a._get_domain(n) is not None]
        return len(got) == 7, "七域加载 %d/7" % len(got)
    except Exception as e:
        return False, "检查异常: %s" % e


CHECKS = [
    ("V1", "接入成功(内核可用)", _v1_import_ok),
    ("V2", "一致性门禁全过", _v2_consistency),
    ("V2b", "七域无回归", _v8_seven_domains_load),
    ("V5", "影响推演可反向查", _v6_impact_probe),
    ("V7", "缰绳真的拦得住写", _v5_guard_blocks),
    ("V9", "多宿主可独立运行", _v4_multi_host),
    ("V10", "全项目覆盖(七域)", _v7_business_map),
    ("V14", "内核纯净", _v3_kernel_pure),
]

# 需人工确认的项（不假装自动通过）
MANUAL_ITEMS = [
    ("V3", "零残留", "剥离后无悬空引用——需在真实剥离演练时人工核"),
    ("V4", "边界拦截", "越界调用被拦——机制在(check_write_local_only)，实物演练需人工"),
    ("V6", "学习闭环", "喂样本→归纳→判断→回填——闭环需实盘积累后人工核"),
    ("V8", "文档自洽", "AI 只读文档能否接入——需换 AI 实测"),
    ("V11", "成本受控", "超预算被拦——机制在(llm_budget)，实测需人工"),
    ("V12", "并发安全", "两 AI 同写后者被挡——机制在(session_coordinator)，实测需人工"),
    ("V13", "可信度达标", "规律过显著性闸门——机制在(significance_gate)，需真实样本人工核"),
]


def main():
    print("=" * 66)
    print("  金水谣模型 · P6 全量验收（自动项）")
    print("=" * 66)
    all_ok = True
    for vid, name, fn in CHECKS:
        try:
            ok, detail = fn()
        except Exception as e:
            ok, detail = False, "异常: %s" % e
        print("  [%s] %-4s %-22s %s" % ("OK" if ok else "ERR", vid, name, detail))
        all_ok = all_ok and ok

    print("\n  —— 需人工确认的项（机制已在，实物演练待做）——")
    for vid, name, why in MANUAL_ITEMS:
        print("  [人工] %-4s %-10s %s" % (vid, name, why))

    total = len(CHECKS)
    passed = sum(1 for _, _, fn in CHECKS if _safe_ok(fn))
    print("\n" + "=" * 66)
    print("  自动项: %d/%d 通过；人工项: %d 条待演练" % (passed, total, len(MANUAL_ITEMS)))
    print("  结论:", "[PASS] 自动项全过" if all_ok else "[FAIL] 有自动项未过")
    return 0 if all_ok else 1


def _safe_ok(fn):
    try:
        return fn()[0]
    except Exception:
        return False


if __name__ == "__main__":
    sys.exit(main())
