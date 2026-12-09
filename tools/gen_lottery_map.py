# -*- coding: utf-8 -*-
"""彩票系统地图生成器（JS-20261209-11）。

为什么要有它：用户批评"反复摸底浪费 token"——文档是流水账，不是地图。
这里直接从代码扫描生成 `docs/彩票系统地图.md`，并支持 `--check`：
代码结构一变、地图没重生成，就报红。以后 AI 接手先读地图，不再全仓扫。

用法：
  python tools/gen_lottery_map.py            # 重新生成地图
  python tools/gen_lottery_map.py --check    # 只检查是否与代码同步（门禁用）
"""
from __future__ import annotations

import ast
import io
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAP_PATH = os.path.join(BASE, "docs", "彩票系统地图.md")


def _read(path):
    try:
        return io.open(path, encoding="utf-8", errors="ignore").read()
    except OSError:
        return ""


def _docline(path):
    try:
        tree = ast.parse(_read(path))
        d = ast.get_docstring(tree) or ""
        return d.strip().splitlines()[0][:90]
    except Exception:
        return ""


def _public_api(path, limit=8):
    try:
        tree = ast.parse(_read(path))
    except Exception:
        return ""
    names = [n.name for n in tree.body
             if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
             and not n.name.startswith("_")]
    return ", ".join(names[:limit])


def _scan_engines():
    rows = []
    for f in sorted(os.listdir(os.path.join(BASE, "engines"))):
        if not f.endswith(".py") or f.startswith("_"):
            continue
        if not any(k in f for k in (
                "predict", "brain", "lottery", "strategy", "crowd", "group6",
                "format", "dimension", "evolution", "self_iteration", "reposition")):
            continue
        p = os.path.join("engines", f)
        rows.append((p, _docline(os.path.join(BASE, p)), _public_api(os.path.join(BASE, p))))
    for p in ("domains/lottery/domain.py", "core/dispatch/dispatch_lottery.py",
              "fetchers/fetcher.py", "utils/lottery_prize.py",
              "utils/crowd_ticket_store.py", "utils/review_writeback.py"):
        fp = os.path.join(BASE, p)
        if os.path.isfile(fp):
            rows.append((p, _docline(fp), _public_api(fp)))
    return rows


def _scan_gui():
    src = _read(os.path.join(BASE, "gui", "main_window.py"))
    panels = sorted(set(re.findall(r"def (_build_[a-z_]+)\(", src)))
    actions = sorted(set(re.findall(
        r"def (gen_one|today|review|gen_crowd_ticket|fetch_all|show_hot_stats|"
        r"show_trend_chart|_show_today_report)\(", src)))
    return panels, actions


def _scan_apis():
    src = _read(os.path.join(BASE, "server", "router.py"))
    return sorted(set(re.findall(r"/api/lottery/[a-zA-Z0-9_\-]+", src)))


def _scan_web():
    d = os.path.join(BASE, "frontend", "lottery")
    if not os.path.isdir(d):
        return []
    return sorted(f for f in os.listdir(d) if f.endswith(".html"))


def _scan_tasks():
    src = _read(os.path.join(BASE, "core", "infra", "automation_mirror.py"))
    out = []
    for m in re.finditer(
            r'\{"name": "([^"]+)".*?"script": "([^"]+)".*?"guard": "([^"]+)".*?"desc": "([^"]*)"',
            src):
        name, script, guard, desc = m.groups()
        if any(k in (name + script + desc) for k in ("lottery", "彩票", "回测", "开奖", "预测")):
            out.append((name, script, guard, desc))
    return out


def _scan_tools():
    out = []
    for f in sorted(os.listdir(os.path.join(BASE, "tools"))):
        if not f.endswith(".py"):
            continue
        if not any(k in f for k in ("lottery", "prize", "draw", "audit_official",
                                    "backfill", "attribution", "crowd", "strategy")):
            continue
        p = os.path.join("tools", f)
        out.append((p, _docline(os.path.join(BASE, p))))
    return out


def _scan_data_files():
    d = os.path.join(BASE, "金水谣数据", "lot_data")
    if not os.path.isdir(d):
        return []
    return sorted(f for f in os.listdir(d) if f.endswith(".json"))


def generate_text():
    engines = _scan_engines()
    panels, actions = _scan_gui()
    apis = _scan_apis()
    web = _scan_web()
    tasks = _scan_tasks()
    tools = _scan_tools()
    data_files = _scan_data_files()

    L = []
    L.append("# 彩票系统地图（由代码自动生成，勿手改）")
    L.append("")
    L.append("> 生成器：`tools/gen_lottery_map.py`。代码结构一变，`check_consistency.py` 的")
    L.append("> 「彩票地图同步」闸门会报红；先跑 `python tools/gen_lottery_map.py` 再提交。")
    L.append("> 用途：**AI 接手先读这张图，只核对要改的模块，不再全仓摸底。**")
    L.append("")
    L.append("---")
    L.append("")
    L.append("## 一、数据层（`金水谣数据/`）")
    L.append("")
    L.append("| 文件 | 说明 |")
    L.append("|---|---|")
    L.append("| `lot_data/*.json` | 7 彩种开奖数据（" + "、".join(
        f.replace(".json", "") for f in data_files) + "） |")
    L.append("| `predictions.json` | 预测 + 复盘 + 奖级 + 单注成本 |")
    L.append("| `crowd_tickets.json` | 避撞单注（独立，不进预测统计） |")
    L.append("| `scheme_compare.json` | 方案对照（独立，重启可读回） |")
    L.append("| `brain_state.json` | 智能大脑偏差/权重 |")
    L.append("| `strategy_ledger.json` | 策略台账（期数/高档奖/退役条件） |")
    L.append("")
    L.append("---")
    L.append("")
    L.append("## 二、引擎与模块")
    L.append("")
    L.append("| 模块 | 职责 | 公开 API |")
    L.append("|---|---|---|")
    for p, d, api in engines:
        L.append("| `%s` | %s | %s |" % (p, d or "-", api or "-"))
    L.append("")
    L.append("---")
    L.append("")
    L.append("## 三、界面面板（`gui/main_window.py`）")
    L.append("")
    for p in panels:
        L.append("- `%s`" % p)
    L.append("")
    L.append("主要动作：" + "、".join("`%s`" % a for a in actions))
    L.append("")
    L.append("---")
    L.append("")
    L.append("## 四、彩票 API（`server/router.py`）")
    L.append("")
    for a in apis:
        L.append("- `%s`" % a)
    L.append("")
    L.append("---")
    L.append("")
    L.append("## 五、网页工具（`frontend/lottery/`）")
    L.append("")
    for w in web:
        L.append("- `%s`" % w)
    L.append("")
    L.append("---")
    L.append("")
    L.append("## 六、定时任务")
    L.append("")
    L.append("| 任务 | 脚本 | 频率 | 作用 |")
    L.append("|---|---|---|---|")
    for name, script, guard, desc in tasks:
        L.append("| `%s` | `%s` | %s | %s |" % (name, script, guard, desc))
    L.append("")
    L.append("---")
    L.append("")
    L.append("## 七、维护工具（`tools/`）")
    L.append("")
    for p, d in tools:
        L.append("- `%s` — %s" % (p, d or "-"))
    L.append("")
    L.append("---")
    L.append("")
    L.append("## 八、统计口径（三套，别再造第四套）")
    L.append("")
    L.append("| 口径 | 位置 | 单位 | 用途 |")
    L.append("|---|---|---|---|")
    L.append("| 期×方案 | `scheme_recent_stats` | 同一期同方案多注算 1 单位 | 界面三套方案战绩 |")
    L.append("| 归因显著性 | `tools/strategy_attribution.py` | 期×方案 + Wilson + Bonferroni | 判断哪组真的更高 |")
    L.append("| 策略台账 | `tools/strategy_ledger.py` | 彩种×方案期数 + 高档奖 | 预注册退役条件 |")
    L.append("| 今日战报 | `build_today_report` | 单注（票） | 成本/奖金/净额 |")
    L.append("")
    L.append("---")
    L.append("")
    L.append("## 九、已知重复与缺口（整合依据）")
    L.append("")
    L.append("**重复，不再新增**：对奖台（GUI）/ `prize-calculator.html`（网页）；"
             "开奖速览（GUI）/ 网页 dashboard；统计三套口径已存在，战报只组合。")
    L.append("")
    L.append("**缺口（按价值排序）**：")
    L.append("1. 方案 A/B：自动选 vs 固定默认，尚无预注册对照；")
    L.append("2. 网页避撞单注：无历史与核对（桌面已有）；")
    L.append("3. 开奖速览：奖池/销售额列未展示；")
    L.append("4. 布局记忆：分隔条位置/收起状态未持久化。")
    L.append("")
    L.append("---")
    L.append("")
    L.append("## 十、改哪里（快速定位）")
    L.append("")
    L.append("| 要改什么 | 去哪个文件 |")
    L.append("|---|---|")
    L.append("| 预测出号逻辑 | `engines/prediction_service.py` + `engines/format_gen.py` |")
    L.append("| 智能大脑学习 | `engines/smart_brain.py` + `core/infra/scheduler.py` |")
    L.append("| 奖级/奖金 | `utils/lottery_prize.py` + `config/lottery_prize_rules.json` |")
    L.append("| 抓取/停更 | `fetchers/fetcher.py` + `core/infra/data_truth_guard.py` |")
    L.append("| 避撞 | `engines/crowd_avoid.py` + `utils/crowd_ticket_store.py` |")
    L.append("| 界面面板 | `gui/main_window.py` |")
    L.append("| 网页工具 | `frontend/lottery/*.html` + `server/handlers/static.py` |")
    L.append("| 彩票 API | `server/router.py` + `server/handlers/prediction.py` |")
    L.append("")
    return "\n".join(L).rstrip() + "\n"


def check_text(text):
    if not text or not text.strip():
        return ["  LOTTERY-MAP: 地图为空"]
    if text.strip() != generate_text().strip():
        return ["  LOTTERY-MAP: 地图与代码不一致 → 运行 "
                "`E:\\Python314\\python.exe tools/gen_lottery_map.py` 更新后再提交"]
    return []


def check():
    if not os.path.isfile(MAP_PATH):
        return ["  LOTTERY-MAP: 地图文件不存在 → 运行 tools/gen_lottery_map.py"]
    return check_text(_read(MAP_PATH))


def main():
    if "--check" in sys.argv:
        errs = check()
        for e in errs:
            print("[ERR]", e)
        return 1 if errs else 0
    io.open(MAP_PATH, "w", encoding="utf-8", newline="\n").write(generate_text())
    print("已生成", MAP_PATH)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
