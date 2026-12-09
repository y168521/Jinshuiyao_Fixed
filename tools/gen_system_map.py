# -*- coding: utf-8 -*-
"""金水谣「全模型」系统地图生成器（JS-20261209-12）。

为什么：用户批评"反复摸底浪费 token"——彩票已有一张地图，但整个模型（七域 +
内核 + 接口 + 工具）还没有一张从代码生成、不会滞后的总图。本生成器扫描代码，
产出 `docs/金水谣系统地图.md`；`--check` 接入一致性门禁，代码结构一变就报红。

用法：
  python tools/gen_system_map.py            # 重新生成
  python tools/gen_system_map.py --check    # 只检查是否同步（门禁用）
"""
from __future__ import annotations

import ast
import io
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAP_PATH = os.path.join(BASE, "docs", "金水谣系统地图.md")

DOMAINS = ["lottery", "stock", "fund", "football", "music", "creator", "pdd_video"]
LABEL = {
    "lottery": "彩票", "stock": "股票", "fund": "基金", "football": "足彩",
    "music": "音乐", "creator": "创作", "pdd_video": "拼多多视频",
}
DATA_HINT = {
    "lottery": "`金水谣数据/lot_data/`（7 彩种）",
    "stock": "`金水谣数据/stock/`",
    "fund": "`金水谣数据/fund_data/`",
    "football": "`金水谣数据/football_matches.json`",
    "music": "`金水谣数据/music/`",
    "creator": "`金水谣数据/creator_output/`",
    "pdd_video": "`金水谣数据/video_cache/`",
}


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


def _public(path, limit=6):
    try:
        tree = ast.parse(_read(path))
    except Exception:
        return ""
    names = [n.name for n in tree.body
             if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
             and not n.name.startswith("_")]
    return ", ".join(names[:limit])


def _py_files(folder):
    d = os.path.join(BASE, folder)
    if not os.path.isdir(d):
        return []
    return sorted(f for f in os.listdir(d) if f.endswith(".py") and not f.startswith("_"))


def _scan_domains():
    rows = []
    for d in DOMAINS:
        folder = os.path.join("domains", d)
        files = _py_files(folder)
        entry = os.path.join(folder, "domain.py")
        dispatch = os.path.join("core", "dispatch", "dispatch_%s.py" % d)
        web_dir = os.path.join(BASE, "frontend", d)
        web = len([f for f in os.listdir(web_dir) if f.endswith(".html")]) if os.path.isdir(web_dir) else 0
        rows.append({
            "key": d, "label": LABEL[d], "files": len(files),
            "entry": _docline(os.path.join(BASE, entry)) if os.path.isfile(os.path.join(BASE, entry)) else "",
            "has_entry": os.path.isfile(os.path.join(BASE, entry)),
            "dispatch": os.path.isfile(os.path.join(BASE, dispatch)),
            "web": web, "data": DATA_HINT[d],
        })
    return rows


def _scan_core():
    out = []
    for sub in ("ai", "dispatch", "infra"):
        files = _py_files(os.path.join("core", sub))
        out.append((sub, len(files)))
    return out


def _scan_engines():
    out = []
    for f in _py_files("engines"):
        p = os.path.join("engines", f)
        out.append((p, _docline(os.path.join(BASE, p)), _public(os.path.join(BASE, p))))
    return out


def _scan_server():
    handlers = _py_files("server/handlers")
    router = _read(os.path.join(BASE, "server", "router.py"))
    apis = sorted(set(re.findall(r"/api/[a-zA-Z0-9_\-/]+", router)))
    return handlers, apis


def _scan_gui():
    src = _read(os.path.join(BASE, "gui", "main_window.py"))
    panels = sorted(set(re.findall(r"def (_build_[a-z_]+)\(", src)))
    return panels


def _scan_tasks():
    src = _read(os.path.join(BASE, "core", "infra", "automation_mirror.py"))
    out = []
    for m in re.finditer(
            r'\{"name": "([^"]+)".*?"script": "([^"]+)".*?"guard": "([^"]+)".*?"desc": "([^"]*)"',
            src):
        out.append(m.groups())
    return out


def _scan_tools():
    files = _py_files("tools")
    key = [f for f in files if any(k in f for k in (
        "lottery", "prize", "attribution", "strategy", "knowledge", "closeout",
        "gate", "wrapup", "consistency", "gen_lottery", "gen_system", "audit_official"))]
    return len(files), key


def _scan_docs():
    return [f for f in (
        "AGENTS.md", "金水谣_标准唯一真源.md", "AI协作交接中心.md",
        "金水谣_纲.md", "金水谣_契.md", "金水谣_录.md", "工作留痕总索引.md",
        "知识网关索引.md", "docs/彩票系统地图.md", "docs/金水谣系统地图.md",
    ) if os.path.isfile(os.path.join(BASE, f))]


def generate_text():
    domains = _scan_domains()
    core = _scan_core()
    engines = _scan_engines()
    handlers, apis = _scan_server()
    panels = _scan_gui()
    tasks = _scan_tasks()
    n_tools, key_tools = _scan_tools()
    docs = _scan_docs()

    L = []
    L.append("# 金水谣系统地图（由代码自动生成，勿手改）")
    L.append("")
    L.append("> 生成器：`tools/gen_system_map.py`。代码结构一变、地图没重生成，")
    L.append("> `check_consistency.py` 的「系统地图同步」闸门会报红。")
    L.append("> **接手顺序：先读这张图 → 再看对应域的地图/交接中心 → 只核对要改的模块。**")
    L.append("> 彩票细节另有 `docs/彩票系统地图.md`，这里不重复。")
    L.append("")
    L.append("---")
    L.append("")
    L.append("## 一、接手路线（5 步，别全仓翻）")
    L.append("")
    L.append("1. 读本图：知道七域、内核、接口、任务、工具各在哪；")
    L.append("2. 读 `AI协作交接中心.md` 当天/最近条目：知道现在做到哪；")
    L.append("3. 读 `金水谣_标准唯一真源.md`：知道规则/阈值谁说了算；")
    L.append("4. 要改哪个域，读该域的 `domain.py` 与对应 `docs/*地图`；")
    L.append("5. 只跑相关测试 + `tools/gate.py --check`；不要全量重扫。")
    L.append("")
    L.append("---")
    L.append("")
    L.append("## 二、七个域")
    L.append("")
    L.append("| 域 | 入口 | 文件数 | 调度器 | 网页页数 | 数据 |")
    L.append("|---|---|---|---|---|---|")
    for r in domains:
        L.append("| %s | %s | %d | %s | %s | %s |" % (
            r["label"],
            ("`domains/%s/domain.py`" % r["key"]) if r["has_entry"] else "**缺 domain.py**",
            r["files"],
            "有" if r["dispatch"] else "无（走模块/路由）",
            (str(r["web"]) if r["web"] else "—"),
            r["data"],
        ))
    L.append("")
    L.append("---")
    L.append("")
    L.append("## 三、内核（core/）")
    L.append("")
    for sub, n in core:
        L.append("- `core/%s/`：%d 个模块" % (sub, n))
    L.append("")
    L.append("---")
    L.append("")
    L.append("## 四、引擎（engines/）")
    L.append("")
    L.append("| 模块 | 职责 | 公开 API |")
    L.append("|---|---|---|")
    for p, d, api in engines:
        L.append("| `%s` | %s | %s |" % (p, d or "-", api or "-"))
    L.append("")
    L.append("---")
    L.append("")
    L.append("## 五、界面与服务")
    L.append("")
    L.append("- GUI 面板：%d 个（`%s`）" % (len(panels), "`、`".join(panels)))
    L.append("- 服务端 handler：%d 个" % len(handlers))
    L.append("- HTTP 接口：%d 个（`/api/...`）" % len(apis))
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
    L.append("## 七、工具（tools/）")
    L.append("")
    L.append("共 %d 个脚本。关键入口：" % n_tools)
    L.append("")
    for f in key_tools:
        L.append("- `tools/%s`" % f)
    L.append("")
    L.append("---")
    L.append("")
    L.append("## 八、文档权威顺序")
    L.append("")
    for f in docs:
        L.append("- `%s`" % f)
    L.append("")
    L.append("---")
    L.append("")
    L.append("## 九、改哪里（快速定位）")
    L.append("")
    L.append("| 要改什么 | 去哪个文件 |")
    L.append("|---|---|")
    L.append("| 彩票预测/复盘 | `domains/lottery/` + `engines/prediction_service.py`；细节见 `docs/彩票系统地图.md` |")
    L.append("| 股票 | `domains/stock/` + `jinshuiyao/stock_gui.py` |")
    L.append("| 基金 | `domains/fund/` + `scripts/daily_fund_monitor.py` |")
    L.append("| 足彩 | `domains/football/` + `jinshuiyao/football_gui.py` |")
    L.append("| 音乐 | `domains/music/domain.py` |")
    L.append("| 创作 | `domains/creator/` + `domains/creator/creator_gui.py` |")
    L.append("| 拼多多视频 | `domains/pdd_video/`（合规/选品/脚本/清单） |")
    L.append("| AI 智能体/模型路由 | `core/ai/` |")
    L.append("| 调度/安全/知识网关 | `core/infra/` |")
    L.append("| 服务端/API | `server/` |")
    L.append("| 门禁/巡检 | `tools/gate.py`、`tools/check_consistency.py`、`tools/wrapup_check.py` |")
    L.append("")
    L.append("---")
    L.append("")
    L.append("## 十、当前缺口（按价值排序，避免重复讨论）")
    L.append("")
    L.append("1. 彩票网页避撞单注：无历史与核对（桌面已有）；")
    L.append("2. 彩票方案 A/B：自动选 vs 固定默认，尚无预注册对照；")
    L.append("3. 开奖速览：奖池/销售额列未展示；")
    L.append("4. 布局：分隔条位置/收起状态未持久化。")
    L.append("")
    return "\n".join(L).rstrip() + "\n"


def check_text(text):
    if not text or not text.strip():
        return ["  SYSTEM-MAP: 地图为空"]
    if text.strip() != generate_text().strip():
        return ["  SYSTEM-MAP: 地图与代码不一致 → 运行 "
                "`E:\\Python314\\python.exe tools/gen_system_map.py` 更新后再提交"]
    return []


def check():
    if not os.path.isfile(MAP_PATH):
        return ["  SYSTEM-MAP: 地图文件不存在 → 运行 tools/gen_system_map.py"]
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
