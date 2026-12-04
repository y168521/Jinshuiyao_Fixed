"""引擎体检（JS-20261204-01）——小说里"五枚仙纹表面独立、底层相通"的现实版。

背景：用户带来一段小说，讲 300 多个基础单元跨结构耦合、人脑算不过来、
要造"自动推演机器"。剥掉玄幻外壳，落到工程上是两件事：
  1. 模块是否真的独立（还是表面独立、实际一个逻辑算很多遍）
  2. 有没有机器能自动查，不靠人记

核查两个问题：
  A. 界面上的开关，有多少是真的被读取的？（摆设开关=欺骗用户）
  B. 引擎模块之间是否存在"共享同一套逻辑"的耦合？

已知事实（Gui.ENGINE_EFFECTIVE）：14 个开关里 6 个只存值从不读取。
本工具把这件事变成可自动跑的检查，防复发。

用法：python tools/engine_audit.py
"""
from __future__ import annotations

import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

GUI = os.path.join(ROOT, "gui", "main_window.py")
SVC = os.path.join(ROOT, "engines", "prediction_service.py")
ENGINE_DIR = os.path.join(ROOT, "engines")


def _read(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except Exception:
        return ""


def check_dead_switches():
    """界面开关 vs 实际读取的开关——找出"拨了没用"的摆设。"""
    gui_src = _read(GUI)
    svc_src = _read(SVC)
    m = re.search(r"ENGINE_LIST\s*=\s*\[(.*?)\]", gui_src, re.S)
    if not m:
        return {"error": "找不到 ENGINE_LIST"}
    engines = re.findall(r'"([a-z_]+)"', m.group(1))
    if not engines:
        return {"error": "ENGINE_LIST 为空"}

    # 有些开关不走 engine_states，而是通过方案参数或专门的方法调用生效：
    #   vote    → sp["vote"] / vote_value
    #   hot_freq → fg._gen_3d_hot_freq()
    # 检测要认全部路径，否则会误报摆设（JS-20261204-01 修正）。
    alt_paths = {
        "vote": r'sp\[\s*["\']vote["\']\s*\]|vote_value|_gen_.*vote',
        "hot_freq": r'_gen_3d_hot_freq|hot_freq',
    }
    dead = []
    for eng in engines:
        pats = [r'engine_states\.get\(\s*["\']%s["\']' % re.escape(eng),
                r'engine_states\[\s*["\']%s["\']' % re.escape(eng)]
        if eng in alt_paths:
            pats.append(alt_paths[eng])
        used = any(re.search(p, svc_src) for p in pats)
        if not used:
            dead.append(eng)

    return {"total": len(engines), "dead": dead,
            "dead_count": len(dead),
            "verdict": ("HIGH" if len(dead) > 0 else "OK"),
            "note": ("%d/%d 个开关从不参与计算——界面可拨但结果不变"
                     % (len(dead), len(engines))) if dead else "全部开关都参与计算"}


def check_module_coupling():
    """检查引擎模块之间的 import 耦合——找出"谁都依赖谁"。"""
    mods = {}
    for fn in os.listdir(ENGINE_DIR):
        if not fn.endswith(".py") or fn == "__init__.py":
            continue
        path = os.path.join(ENGINE_DIR, fn)
        src = _read(path)
        deps = set(re.findall(r"from\s+engines\.([a-z_]+)\s+import|import\s+engines\.([a-z_]+)", src))
        flat = {a or b for a, b in deps}
        mods[fn[:-3]] = flat

    # 互相引用（A 引 B 且 B 引 A）= 强耦合
    pairs = []
    names = list(mods)
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            if b in mods[a] and a in mods[b]:
                pairs.append((a, b))
    return {"modules": len(mods), "mutual_pairs": pairs,
            "verdict": "WARN" if pairs else "OK",
            "note": ("%d 对模块互相引用，难以独立演化" % len(pairs)) if pairs else "无循环耦合"}


def main():
    print("=" * 66)
    print("引擎体检 JS-20261204-01")
    print("=" * 66)
    sw = check_dead_switches()
    if "error" in sw:
        print("[ERROR]", sw["error"])
    else:
        print("\n[%s] 界面开关" % sw["verdict"])
        print("  共 %d 个，其中 %d 个从不参与计算" % (sw["total"], sw["dead_count"]))
        if sw["dead"]:
            print("  摆设开关：%s" % "、".join(sw["dead"]))
            print("  说明：代码已用 ENGINE_EFFECTIVE 标注真实生效的 8 个，"
                  "但界面仍显示全部 14 个")

    cp = check_module_coupling()
    print("\n[%s] 模块耦合" % cp["verdict"])
    print("  扫了 %d 个引擎模块：%s" % (cp["modules"], cp["note"]))
    if cp["mutual_pairs"]:
        for a, b in cp["mutual_pairs"][:10]:
            print("    %s ↔ %s" % (a, b))

    print("\n" + "-" * 66)
    print("结论：引擎开关层面仍有 %d 个摆设；模块耦合 %d 对。" % (
        sw.get("dead_count", 0), len(cp["mutual_pairs"])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
