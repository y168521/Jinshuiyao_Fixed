# -*- coding: utf-8 -*-
"""金水谣万物引擎 - 主窗口GUI

使用 customtkinter + ttkbootstrap 构建现代化暗色科技风界面。
包含：预测生成、数据抓取、数据导入、热度统计、走势图、足彩入口等功能。

依赖模块：
  config / models.lottery_data / fetchers.fetcher / engines.* / controllers.* / utils.* / importers.*
"""

# ==================== sys.path 设置（根因修复：确保项目根目录在搜索路径中） ====================
import os, sys
_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
_PROJECT_DIR = os.path.dirname(_THIS_DIR)
if _PROJECT_DIR not in sys.path:
    sys.path.insert(0, _PROJECT_DIR)

# ==================== 标准库导入 ====================
import datetime
import logging
import time
import threading
import queue
import tkinter as tk
from tkinter import ttk, messagebox, filedialog, scrolledtext

# ==================== 可选第三方库导入 ====================
try:
    import customtkinter as ctk
    CTk_AVAILABLE = True
except ImportError:
    CTk_AVAILABLE = False
    ctk = None

try:
    import ttkbootstrap as tb
    TB_AVAILABLE = True
except ImportError:
    TB_AVAILABLE = False
    tb = None

try:
    import matplotlib
    matplotlib.use('TkAgg')
    import matplotlib.pyplot as plt
    MATPLOTLIB_AVAILABLE = True
except ImportError:
    MATPLOTLIB_AVAILABLE = False

try:
    import pyperclip
except ImportError:
    pyperclip = None

# ==================== 预测表格列配置（单一事实来源，防止 columns 与 col_cfg 失配） ====================
# 每个元组: (列ID, 列标题, 列宽)。Treeview 的 columns 元组与表头循环均由此派生。
PRED_TABLE_COLUMNS = (
    ("period", "期号", 100),
    ("lot", "彩种", 70),
    # JS-20261203-33：按最长内容定宽，别让"号码"占一大片而"类型"被切。
    # 号码最长 '04,05,18,25,30,32+10'（19 字符）→ 230 够；类型最长
    # '组六复式(6码)'（7 个中文字 ≈ 120px）→ 原来 80 必然截断。
    ("nums", "号码", 230),
    ("type", "类型", 120),
    ("scheme", "方案", 90),
    ("confidence", "SQI", 56),
    ("hits", "命中", 56),
    # JS-20261130-12：命中的具体号码（预测号∩开奖号）。「命中」列只有个数，
    # 具体中哪几个要肉眼比对；挑成一列一眼可见。全中时较长，看不全就双击看详情。
    ("matched", "中号", 150),
    ("coverage", "覆盖度", 68),
    ("status", "状态", 70),
    # JS-20261006-01：此列原名「日期」却显示 date（=生成时间），国庆休市期间
    # 10-01 生成的号要到 10-05 才开奖，两者差 4 天，用户看到「日期不对」。
    # 改为显示真正的开奖日期 draw_date；未开奖显示「待开奖」。
    ("date", "开奖日期", 120),
    # JS-20261127-02：撞号风险(避撞号检查) + 奖金参考(官方奖级判定)。
    # 只展示、不进选号权重——避免把"少分奖"误解成"更可能中"。
    ("crowd", "撞号风险", 80),
    ("prize", "奖金参考", 100),
)

# JS-20261130-14：只让内容长的列吃剩余宽度，窄列固定贴内容。
# 之前 13 列全 stretch，窗口一最大化就把「SQI/命中/类型/覆盖度」这些窄列
# 平均撑宽，字只占一小截、列间空隙很大（用户："调整到合适间距就行了"）。
# 表格控件不支持单元格内换行；长号码绝不截断（JS-20261128-03/05 教训），
# 双击详情窗里 wraplength 自动折行看全；也不把某一列撑到 839px（JS-20261128-09）。
STRETCH_COLS = {"nums", "matched", "date", "scheme", "prize"}

# JS-20261130-14：自适应列宽的「保底宽度」与「分配权重」。
# 号码列要装下快乐8 的 20 个号，权重最高；窄列完全不参与分配（贴内容）。
PRED_COL_MIN = {"nums": 220, "matched": 90, "date": 90,
                "scheme": 70, "prize": 80}
PRED_COL_WEIGHT = {"nums": 5, "matched": 2, "date": 1,
                   "scheme": 1, "prize": 1}

# JS-20261203-04：每列「内容真正需要多宽」（含表头与单元格内边距，像素估算）。
# 旧做法把剩余宽度全按权重分给 5 个长列，最大化窗口里 date/matched 被撑到
# 243px 却只装 '2026-12-01' / '-'，而 type 只有 60px 把「组六复式」切半字
# ——正是用户反复强调的「该压缩的不压缩，有的压缩到没有了」。
# 现在先按内容给足，再按内容比例小幅分配剩余并设软上限；省下的横向空间
# 不再让稀疏列虚胖，而是优先给号码列（快乐8 20 个号确实需要宽）。
PRED_COL_CONTENT = {
    "period": 96, "lot": 66, "nums": 420, "type": 76, "scheme": 84,
    "confidence": 50, "hits": 50, "matched": 96, "coverage": 60,
    "status": 64, "date": 96, "crowd": 76, "prize": 90,
}


def allocate_pred_column_widths(avail):
    """纯函数：按「内容需要」分配列宽（JS-20261203-04，可无头量化测试）。

    旧做法把剩余宽度全按权重分给 5 个长列，最大化窗口里 date/matched 被撑到
    243px 却只装 '2026-12-01' / '-'，而 type 只有 60px 把「组六复式」切半字。
    新规则：
      ① 窄列恒定 = 定义宽（JS-20261130-14 既定，窗口再大也不撑出空隙）；
      ② 长列先按「内容需要」保底（PRED_COL_CONTENT，号码列要装快乐8 20 个号）；
      ③ 剩余按权重分，但号码列封顶 780px（用户否过 839px 巨列），
         超出的转给其它长列——既不让短内容列吃掉太多，也不留右侧空白；
      ④ 窗口太窄装不下时宁可超出可用宽度出横向滚动条，也不压缩长号码
         （JS-20261128-03/05 铁律）；
      ⑤ 同一输入必返回同一结果（幂等），防 <Configure> 抖动。
    """
    cols = list(PRED_TABLE_COLUMNS)
    widths = {cid: w for cid, _, w in cols if cid not in STRETCH_COLS}
    target = max(0, int(avail) - 2 * len(cols) - 18)
    stretch_ids = [cid for cid, _, _ in cols if cid in STRETCH_COLS]
    mins = {cid: max(PRED_COL_MIN.get(cid, 70), PRED_COL_CONTENT.get(cid, 70))
            for cid in stretch_ids}
    if sum(widths.values()) + sum(mins.values()) >= target:
        for cid in stretch_ids:
            widths[cid] = mins[cid]
        return widths        # 窄窗口：横向滚动条兜底，绝不压缩内容
    # JS-20261207-01：剩余宽度**按内容比例**分配，不再按权重（旧做法把
    # matched/date 撑到 292px，实际内容只需 96px，属"该压缩的不压缩"）。
    # 内容比例的含义：谁真正需要宽（号码列）谁拿得多，短内容列只按需微增。
    extra = target - sum(widths.values()) - sum(mins.values())
    content_sum = float(sum(mins[cid] for cid in stretch_ids)) or 1.0
    for cid in stretch_ids:
        widths[cid] = mins[cid] + int(extra * mins[cid] / content_sum)
    # 号码列仍设硬上限 780（用户明确否过 839px 巨列），超出部分按内容比例
    # 转给其它长列，保证整行贴合可用宽度、右侧不留大片空白。
    NUMS_CAP = 780
    if widths["nums"] > NUMS_CAP:
        over = widths["nums"] - NUMS_CAP
        widths["nums"] = NUMS_CAP
        others = [cid for cid in stretch_ids if cid != "nums"]
        osum = float(sum(mins[cid] for cid in others)) or 1.0
        for cid in others:
            widths[cid] += int(over * mins[cid] / osum)
    # 取整误差统一给最后一列（Primer 数据表惯例），避免号码列因余数
    # 超出 780 硬上限（实测 2400 宽会被余数顶到 784）。
    widths["prize"] += target - sum(widths.values())
    return widths


def matched_parts(p):
    """算一注预测命中的具体号码（预测号 ∩ 开奖号），返回 (前区命中, 后区命中)。

    JS-20261130-12：用户要求"把中的号码用颜色标出来"。「命中」列只有重合
    个数，具体中哪几个要肉眼比对。这里用 parse_nums 按彩种解析（数字型
    3D/排列三/七星彩按位拆），只读计算、不改任何数据；
    未复盘 / 没开奖号 / 占位字符串一律返回空，绝不编命中。
    命中列表保持**预测号顺序**（与号码列一致，肉眼好对），不按开奖号重排。
    """
    lot = str(p.get("lot", ""))
    actual = str(p.get("actual", "") or "").strip()
    if not p.get("reviewed") or not actual or actual == "待开奖":
        return [], []
    try:
        from engines.crowd_avoid import parse_nums
        from config import LOTTERY_RULES
        pf, pb = parse_nums(str(p.get("nums", "")), lot)
        af, ab = parse_nums(actual, lot)
    except Exception:
        return [], []
    # JS-20261208-05：七星彩复式（每位多候选，用 / 分隔）按位高亮。
    # 开奖号落在该位候选集合里，才把该位候选标为中号；不能退回下面的
    # 「数字交集」——位置型彩票里"号出现过但位置不对"不算中，集合口径会虚标。
    try:
        if lot == "七星彩" and "/" in str(p.get("nums", "")).split("+")[0]:
            from utils.number_utils import qxc_groups
            ppos, pback = qxc_groups(p.get("nums"))
            apos, aback = qxc_groups(actual)
            front = [x for i, g in enumerate(ppos[:6])
                     if i < len(apos) and apos[i]
                     for x in sorted(g & apos[i])]
            back = sorted(pback & aback) if (pback and aback) else []
            return front, back
    except Exception as e:
        logger.warning("七星彩复式中号高亮失败，退回通用口径: %s", e)
    # JS-20261130-13：数字型彩种(3D/排列三/七星彩)必须**按位对应**才算中——
    # 与官方直选判定同口径。此前用集合交集，把「一个位都没中」的号列成中号
    # （254 vs 056 显示 05、七星彩整串列出），用户看到"未中奖"旁边却一串
    # "中号"，严重误导。位数相等才按位；七星彩开奖 7 位=前6位+特别号，特别号
    # 与预测 + 尾号对齐比对；位数不等（复式）没有"位"的概念，退回数字交集
    # （去重保序，组选角度参考），中不中奖以奖金参考列的官方判定为准。
    if LOTTERY_RULES.get(lot, {}).get("digit") and (
            len(pf) == len(af) or
            (lot == "七星彩" and len(af) == len(pf) + 1)):
        front = [x for i, x in enumerate(pf) if i < len(af) and x == af[i]]
        tail = af[len(pf):] if len(af) > len(pf) else ab
        back = [x for i, x in enumerate(pb) if i < len(tail) and x == tail[i]]
        return front, back
    set_a, set_b = set(af), set(ab)
    return (list(dict.fromkeys(x for x in pf if x in set_a)),
            list(dict.fromkeys(x for x in pb if x in set_b)))


_DIGIT_1LOTS = ("福彩3D", "排列三")


def display_lot_nums(lot, nums):
    """福彩3D/排列三 显示去掉逐位补零（00,02,07 → 0,2,7），其它彩种原样。

    JS-20261210-02：这两个彩种每位就是 0-9 一个数字，补零看着像 6 个号。
    只改显示；存储、判定、统计一律不动（判定走自己的归一，不看这里）。
    """
    if lot not in _DIGIT_1LOTS:
        return str(nums or "")
    out = format_display(lot, nums)
    # 非号码文本（如「（本行主推）」）原样返回，别被格式化清空
    return out or str(nums or "")


def matched_text(p):
    """「中号」列文字：命中的号码紧凑列出；没中/未复盘显示 -。

    JS-20261130-13：只有后区中时直接显示号码（如 "01"），
    不许出现开头的 +（大乐透复式曾显示成 "+01"）。
    """
    front, back = matched_parts(p)
    if not front and not back:
        return "-"
    # JS-20261210-02：3D/排列三 是 0-9 单位数，补零会显示成「00 02」
    fmt = "%d" if p.get("lot") in _DIGIT_1LOTS else "%02d"
    s = " ".join(fmt % x for x in front)
    if back:
        s = (s + "+" if s else "") + " ".join(fmt % x for x in back)
    return s or "-"


def coverage_display(p):
    """「覆盖度」列显示值——JS-20261201-04 与中号列同源同口径。

    此前该列直接读历史存的 `coverage`（复盘时用集合交集算的），而中号列
    JS-20261130-13 起按位算。数字型彩种（3D/排列三/七星彩）两者打架：
    用户截图出现「覆盖率33%但中号是-」「覆盖率0%却显示03」。
    这里改成现算：命中个数 / 开奖号总数，命中口径复用 matched_parts，
    与中号列完全一致。不改历史数据、不影响大脑学习用的 hits。
    """
    actual = str(p.get("actual", "") or "").strip()
    if not p.get("reviewed") or not actual or actual == "待开奖":
        return None  # 未复盘/没开奖号 → 显示"-"，不编 0%
    front, back = matched_parts(p)   # 与中号列同源；没中就是 0%（不信历史假值）
    try:
        from engines.crowd_avoid import parse_nums
        af, ab = parse_nums(actual, str(p.get("lot", "")))
        total = len(af) + len(ab)
    except Exception:
        return None
    if not total:
        return None
    return (len(front) + len(back)) / total


# JS-20261219-01：今日附赠/撞号标记抽到无 GUI 共享模块 utils/today_predict.py，
# 服务端自动补点（GUI 没开时）与 GUI 两条路径共用同一份实现；这里保留同名导出兼容旧引用。
from utils.today_predict import (  # noqa: E402
    _crowd_text, stamp_crowd_on_entry, build_today_crowd_rows,
    build_entries as _build_entries,
)


def filter_crowd_rows(rows, sel):
    """避撞明细「只看某彩种」筛选（纯函数，JS-20261209-16）。

    只改「显示哪些行」，不改号码、不改生成、不落库。
    sel 为空或「全部彩种」→ 原样返回。
    """
    all_rows = list(rows or [])
    sel = str(sel or "").strip()
    if not sel or sel == _ALL_LOTS_LABEL:
        return all_rows
    return [r for r in all_rows if str(r.get("彩种", "")) == sel]


def display_crowd_nums(lot, nums):
    """避撞单注「显示用」号码（JS-20261203-04），不改生成/落库口径。

    七星彩生成与落库是「6 位拼接+特别号」(696225+06)，这是 crowd_avoid
    按位拆数算形态的内部格式；但界面、开奖速览、官方奖级判定都用 7 位
    逗号格式。用户看到 696225+06 认不出是七星彩，还以为「漏了」。
    这里只做显示归一，复用 store.normalize_nums + number_utils.format_display
    （两处现成真源，不造第三套口径）；核对仍走 check_ticket 的归一兜底。
    """
    s = str(nums or "").strip()
    if not s:
        return ""
    from utils.number_utils import format_display
    from utils.crowd_ticket_store import normalize_nums
    return format_display(lot, normalize_nums(lot, s))


def crowd_shape_text(lot, report):
    """把避撞报告的「形态」写成人话（纯函数，JS-20261209-18）。

    弹窗里只说「风险：低」，用户没法对账——为什么低？这里把引擎已经算出的
    和值/连号/跨度如实列出来，不改号、不重新判断、不编数据。
    """
    shape = (report or {}).get("形态") if isinstance(report, dict) else None
    if not isinstance(shape, dict) or not shape:
        return ""
    parts = []
    for key, label in (("和值", "和值"), ("最长连号", "最长连号"),
                       ("首尾跨度", "首尾跨度")):
        val = shape.get(key)
        if val is not None:
            parts.append("%s %s" % (label, val))
    # 数字型彩种（3D/排列三/七星彩）没有「生日月份区」概念，不显示免得误导
    digit = bool((LOTTERY_RULES.get(lot) or {}).get("digit"))
    if not digit and shape.get("小号区个数") is not None:
        parts.append("1-12 区 %s 个" % shape.get("小号区个数"))
    return ("形态：" + " · ".join(parts)) if parts else ""


def clip_nums_text(text, limit=30):
    """号码串按「逗号边界」截断（纯函数，JS-20261210-01）。

    此前对照面板用按字符数的 _clip，把快乐8 截成
    「02,03,04,10,13,15,66,67,7…」——78 被切成 7，看着像写错号。
    这里只在逗号处断开；一个号码都放不下时才退回按字符截。
    只改显示，不动号码、不落库。
    """
    s = str(text or "").strip()
    if len(s) <= limit:
        return s
    cut = s.rfind(",", 0, limit)
    if cut <= 0:
        return s[:max(1, limit - 1)] + "…"
    return s[:cut] + "…"


# 三套方案固定顺序（对照面板每套一列，谁当主推都不许把另一套挤掉）
SCHEME_ORDER = ("默认方案", "参考方案", "智能融合")


def scheme_compare_cells(main_scheme, others):
    """把「主推 + 另外两套」摊平成三列（纯函数，JS-20261210-01）。

    返回顺序固定为 默认方案 / 参考方案 / 智能融合；
    本行主推那一列写「（本行主推）」，另外两列写各自 1 注。
    缺数据如实写「-」，不拿别的方案顶替。
    """
    others = others or {}
    main_scheme = str(main_scheme or "")
    out = []
    for name in SCHEME_ORDER:
        if name == main_scheme:
            out.append("（本行主推）")
        else:
            out.append(str(others.get(name) or "-"))
    return out


def build_brain_status_text(state, gate_stats=None):
    """把智能大脑的真实学习状态写成一句人话（JS-20261203-05，纯函数可测）。

    用户反馈「有的功能智能大脑好像都没用过」——核查发现后台其实一直在用：
    brain_state.json 里累计复盘 981 次、7 个彩种策略权重、今天还在更新，
    预测时传 brain=self.brain、复盘时 learn_from_review。但桌面窗口一个字
    都看不到，用户自然以为没接上。这里只把状态显示出来：

    边界（诚实铁律，绝不越线）：**只显示学习状态，不给选号建议、不改任何
    选号逻辑**——显著性闸门至今 0 条规律通过（JS-20261130-07~10），
    让 AI 提打法建议只会学到噪声。数据全来自 brain_state.json，不编。
    """
    if not isinstance(state, dict):
        return "大脑：暂无学习数据"
    try:
        n = int(state.get("total_reviews") or 0)
    except (TypeError, ValueError):
        n = 0
    weights = state.get("strategy_weights") or {}
    updated = str(state.get("last_updated") or "").strip()
    if not n:
        return "大脑：尚未复盘学习"
    txt = "大脑已学 %d 次复盘 · %d 个彩种" % (n, len(weights))
    # JS-20261205-24：历史遗留的 last_updated 曾被误写成计数（如"5013"），
    # 直接拼接会显示"最近 5013"。只有长得像时间（含 '-' 或 ':'）才展示，
    # 否则不显示——宁可少一行，不给用户看错的东西。
    if updated and ("-" in updated or ":" in updated):
        txt += " · 最近 %s" % updated[:16]
    # JS-20261211-03：把「号码偏差闸门」的结论也显示出来，用户不用再问
    # "学了怎么不改号"。0/7 生效是当前真实结论（样本外没通过），不是故障。
    if gate_stats and gate_stats.get("total"):
        ok = int(gate_stats.get("absorbed") or 0)
        total = int(gate_stats.get("total") or 0)
        txt += " · 偏差闸门 %d/%d 生效" % (ok, total)
    return txt


def next_draw_text(lot, today=None):
    """人话：这个彩种下次什么时候开奖（JS-20261203-04）。

    用户问「七星彩是不是漏了」——按开奖日其实一注没丢，界面却没说原因。
    写清「周五 12-04」比堆技术解释管用；daily 玩法写「每天开奖」。
    """
    import datetime
    from config import LOTTERY_RULES
    rule = (LOTTERY_RULES or {}).get(lot)
    if not rule:
        return ""
    draw = rule.get("draw_days")
    if draw == "daily":
        return "每天开奖"
    if not isinstance(draw, list) or not draw:
        return ""
    d = today or datetime.date.today()
    names = "一二三四五六日"
    for i in range(1, 8):
        nd = d + datetime.timedelta(days=i)
        if nd.weekday() in draw:
            return "周%s %s" % (names[nd.weekday()], nd.strftime("%m-%d"))
    return ""


def build_other_lot_archive_rows(today_rows=None, tickets=None):
    """今日没开奖的彩种，把最近一注「真实留档」列出来（JS-20261203-04）。

    按开奖日核对，七星彩一注都没丢（周二/五/日开奖，周四本就不出），但
    界面只列今日彩种又不说原因，看着就像漏了。这里从独立避撞库里如实取
    其余彩种最近一注：不编数据、不生成新注、不写库；中不中点「历史记录」
    看完整官方奖级核对。附带把避撞明细区右侧那片空白变成真实信息。
    """
    if tickets is None:
        from utils.crowd_ticket_store import load_tickets
        tickets = load_tickets()
    today_lots = {str(r.get("彩种", "")).strip() for r in (today_rows or [])}
    latest = {}
    for t in tickets or []:
        if not isinstance(t, dict):
            continue
        lot = str(t.get("lot", "")).strip()
        if not lot or lot in today_lots:
            continue
        d = str(t.get("date", ""))
        if lot not in latest or d > str(latest[lot].get("date", "")):
            latest[lot] = t
    from config import LOTTERY_RULES
    out = []
    for lot in (LOTTERY_RULES or {}):
        t = latest.get(lot)
        if not t:
            continue
        out.append({
            "彩种": lot,
            "号码": display_crowd_nums(lot, t.get("nums", "")),
            "风险": str(t.get("risk", "-") or "-"),
            "留档日期": str(t.get("date", "")),
            "下次开奖": next_draw_text(lot),
        })
    return out


def crowd_detail_cols(avail_width, min_cell=700, max_cols=4):
    """避撞明细按可用宽度算「排几列」（JS-20261203-04，纯函数可无头测）。

    JS-20261203-31：min_cell 从 420 提到 700。原来 2008px 宽会排出 4 列、
    每格只有 500px，而每注实际内容（彩种 + 完整号码 + 风险 + 避撞理由）要 500px 以上，
    结果 4 个彩种横向挤成一行（用户截图指出）。700px 一格 → 2008 宽排 2 列（2×2），
    号码和理由都放得下，也不至于空一大片。
    """
    avail = int(avail_width or 0)
    if avail <= 0:
        return 2                       # 控件还没映射时的兜底
    return max(1, min(max_cols, avail // max(1, min_cell)))


def drop_unreviewed_batch(preds, lot, period, scheme):
    """同一期同一方案重新生成时，丢掉未复盘的旧批次（JS-20261203-43）。

    为什么需要：生成含随机成分，实测同一期连跑两次号码不同（3D 两次都是 9 注
    但号码有差异），所以"按号码去重"拦不住——用户点两次"今日预测"就变两批、
    记录翻倍，而两批是同算法同数据的伪重复，会污染统计。

    规则：只删「同一彩种 + 同一期号 + 同一方案 + 未复盘」的记录。
      · 已复盘的绝不删（那是历史事实，删了统计就错）；
      · 其它方案的不删（那是合法对照数据）。
    返回 (保留列表, 删掉的条数)。
    """
    lot_s, per_s, sch_s = str(lot or ""), str(period or ""), str(scheme or "")
    kept, dropped = [], 0
    for p in preds:
        same = (str(p.get("lot") or "") == lot_s
                and str(p.get("period") or "") == per_s
                and str(p.get("scheme") or "") == sch_s
                and not p.get("reviewed"))
        if same:
            dropped += 1
        else:
            kept.append(p)
    return kept, dropped


def draw_rows_for_height(host_h, row_h=20, header_h=52, lot_count=6, max_per_lot=6):
    """JS-20261201-03：开奖速览按容器高度算"每彩种显示几期"。
    底部右侧之前写死 6 行（每彩种最新 1 期），下方空一大片（用户截图反馈）。
    这里按可用高度动态算行数：把空白变成"每个彩种最近 N 期"的真实开奖历史，
    既不浪费空间也不编数据。纯函数、确定性、可单测。
    """
    avail = max(0, int(host_h) - header_h)
    total = max(lot_count, avail // max(1, row_h))
    per_lot = max(1, total // max(1, lot_count))
    return min(max_per_lot, per_lot)


# ---- JS-20261201-08 历史开奖·查奖（用户点名缺口："查历史奖等等"）-----------
def find_draw_record(arr, period=""):
    """从开奖数据里找一期：期号留空=最新一期；找不到返回 None（不编数据）。

    纯函数：arr 是 models.lottery_data.Data.load(lot) 的结果列表，
    元素含 period/nums/time 字段。
    """
    if not arr:
        return None
    key = str(period or "").strip()
    if not key:
        return arr[-1]
    for rec in arr:
        if str(rec.get("period", "")) == key:
            return rec
    return None


def format_prize_brief(lot, rec, rules=None):
    """某期开奖 + 官方奖级对照的文字摘要（查历史奖的结果行）。

    - rec 为 None → 返回"查无此期"（绝不编造开奖号）。
    - 奖级来自 config/lottery_prize_rules.json（人工核对真源），
      浮动奖显示"浮动(至少¥xxx)"，固定奖显示"¥xxx"。
    - 该彩种无规则 → 只显示开奖号，奖级写"暂缺"（诚实铁律）。
    """
    if rec is None:
        return None
    nums = str(rec.get("nums", "") or "—")
    date = str(rec.get("time", "") or "").strip() or "—"
    lines = ["第%s期（%s开奖）：%s" % (fmt_period(lot, rec.get("period", "")),
                                     date, nums)]
    try:
        from utils.lottery_prize import load_rules
        if rules is None:
            rules = load_rules()
        tiers = ((rules or {}).get("rules", {}).get(lot, {}) or {}).get("tiers", [])
    except Exception:
        tiers = []
    if not tiers:
        lines.append("奖级对照：暂缺（规则真源里没有该彩种）")
        return "\n".join(lines)
    parts = []
    for t in tiers:
        prize = t.get("prize")
        if prize == "浮动":
            minv = t.get("min")
            amt = "浮动(至少¥%s)" % format(int(minv), ",") if minv else "浮动"
        else:
            amt = "¥%s" % format(int(prize), ",")
        parts.append("%s %s=%s" % (t.get("tier", ""), t.get("cond", ""), amt))
    lines.append("奖级对照（中=条件）：" + " ｜ ".join(parts))
    return "\n".join(lines)


def judge_my_ticket(lot, my_nums, actual_nums, rules=None, ticket_type=None):
    """拿自己的号码对某一期开奖，按官方奖级判定（复用 judge_prize，不重造）。"""
    if not str(my_nums or "").strip():
        return None
    try:
        from utils.lottery_prize import judge_prize
        r = judge_prize(lot, str(my_nums).strip(), str(actual_nums or "").strip(),
                        rules=rules, pred_type=ticket_type)
    except Exception as e:
        return {"status": "error", "msg": str(e)[:80]}
    if r.get("status") == "win":
        prize = r.get("prize")
        if isinstance(prize, int):
            amt = "¥%s" % format(prize, ",")
        elif prize == "浮动":
            amt = "浮动（金额以官方为准）"
        else:
            amt = "待核"
        return {"status": "win", "msg": "中奖：%s（%s）" % (r.get("tier"), amt)}
    if r.get("status") == "lose":
        return {"status": "lose", "msg": "未中奖（按官方奖级判定）"}
    return {"status": r.get("status", "no_rule"),
            "msg": {"no_rule": "该彩种暂无官方奖级规则，无法判定",
                    "not_applicable": "该玩法不适用官方奖级判定"}.get(
                        r.get("status"), "无法判定")}


def build_crowd_history_rows(tickets=None, load_draws=None):
    """历史避撞单注列表（JS-20261202-01）：每注按日期倒序 + 核对结果。

    用户问"历史记录哪里看"——数据其实一直在独立库里（每天生成都留档），
    但界面只显示今天。这里把历史整理成可显示的行：
      日期 / 彩种 / 号码 / 基准期 / 核对结果 / 核对期号 / 风险 / 形态
    核对统一走 check_ticket（基准期之后才认、官方奖级、不编金额）。
    纯函数、可无头单测；load_draws 可注入，方便测试不碰真实数据。
    """
    if tickets is None:
        try:
            from utils.crowd_ticket_store import load_tickets
            tickets = load_tickets()
        except Exception as e:
            logger.warning("[避撞历史] 读库失败: %s", e)
            return []
    if load_draws is None:
        from models.lottery_data import Data
        load_draws = lambda lot: Data.load(lot) or []
    try:
        from utils.crowd_ticket_store import check_ticket
    except Exception as e:
        logger.warning("[避撞历史] 核对模块缺失: %s", e)
        return []

    out = []
    for t in (tickets or []):
        if not isinstance(t, dict):
            continue
        lot = str(t.get("lot", ""))
        nums = str(t.get("nums", ""))
        try:
            r = check_ticket(t, load_draws(lot) or [])
        except Exception as e:
            logger.warning("[避撞历史] 单注核对失败(如实标无法判定): %s", e)
            r = {"status": "无法判定", "period": "", "prize": None}
        shape = t.get("shape") or {}
        shape_text = " ".join("%s%s" % (k, v) for k, v in shape.items()
                              if k in ("和值", "最大跳空", "最长连号"))
        out.append({
            "日期": str(t.get("date", "")),
            "彩种": lot,
            # JS-20261203-04：七星彩显示成 7 位逗号官方格式，别再显示 696225+06
            "号码": display_crowd_nums(lot, nums),
            "基准期": str(t.get("base_period", "")),
            "核对结果": r.get("status", "待开奖"),
            "核对期号": str(r.get("period", "") or ""),
            "奖金": str(r.get("prize") or ""),
            "风险": str(t.get("risk", "")),
            "形态": shape_text,
        })
    out.sort(key=lambda x: (x["日期"], x["彩种"]), reverse=True)
    return out


def filter_crowd_history_rows(rows, lot="", status=""):
    """避撞历史筛选（纯函数，JS-20261209-19）。

    只决定「显示哪些行」：不改核对结果、不改排序、不落库。
    lot 为空或「全部彩种」→ 不按彩种筛；status 为空或「全部」→ 不按结果筛。
    「已开奖未中」= 已核对且不是中奖（含未中奖/不适用/无法判定）。
    """
    out = list(rows or [])
    lot = str(lot or "").strip()
    status = str(status or "").strip()
    if lot and lot != _ALL_LOTS_LABEL:
        out = [r for r in out if str(r.get("彩种", "")) == lot]
    if status and status != "全部":
        if status == "中奖":
            out = [r for r in out
                   if str(r.get("核对结果", "")).startswith("中")]
        elif status == "待开奖":
            out = [r for r in out if str(r.get("核对结果", "")) == "待开奖"]
        elif status == "已开奖未中":
            out = [r for r in out
                   if str(r.get("核对结果", "")) != "待开奖"
                   and not str(r.get("核对结果", "")).startswith("中")]
    return out


def budget_reality_text(budget, lot="双色球", price=2):
    """预算→注数→头奖仍不中的概率（JS-20261203-01，视频3.4数学事实）。

    纯函数可单测；概率取全彩种真源，查不到返回 None（不编数字）。
    """
    from utils.jackpot_probability import jackpot_total
    total = jackpot_total(lot)
    if not total or budget < price:
        return None
    tickets = int(budget) // int(price)
    not_win = (1.0 - 1.0 / total) ** tickets
    return "≈%d注 · 头奖仍不中 %.4f%%" % (tickets, not_win * 100)


def _prize_text(p):
    """给一行预测算奖金参考文字。拿不到真实数据就说"待复盘"，不编。"""
    tier = p.get("prize_tier")
    if not tier:
        return "-" if not p.get("reviewed") else "未中奖"
    try:
        from utils.lottery_prize import payout_reference
        ref = payout_reference(p.get("lot", ""), tier,
                               prizegrades=p.get("奖级明细"))
        amt = ref.get("金额")
        return ("¥%s" % amt) if amt is not None else "浮动待核"
    except Exception:
        return "-"

logger = logging.getLogger(__name__)


def _fmt_draw_date(pred):
    """预测记录「开奖日期」列的显示值（JS-20261006-01）。

    此前该列取 `date` 字段——那是**生成时间**，不是开奖日期。平时两者只差
    一天，看不出问题；但国庆休市期间 10-01 生成的号要到 10-05 才开奖，
    差了 4 天，用户据此认为「开奖日期出现错误」。

    改为：已开奖显示真实 `draw_date`；未开奖显示「待开奖」，若正逢休市则
    一并说明原因与预计恢复日，避免用户以为系统坏了。
    """
    d = pred.get("draw_date")
    if d:
        return str(d)
    if pred.get("reviewed"):
        return "-"
    try:
        from utils.market_calendar import current_holiday
        holiday = current_holiday()
        if holiday is not None:
            return "待开奖（%s，预计%s恢复）" % (
                holiday.get("name", "休市"),
                holiday.get("resume_date") or "待公告")
    except Exception as e:
        # 日历不可用只降级为「待开奖」，但必须留痕：否则休市提示悄悄消失、
        # 界面又退回「日期不对」的老毛病，而日志上什么都没有（JS-20261012-06）。
        logger.warning("[休市提示] 读取休市日历失败(降级显示待开奖): %s", e)
    return "待开奖"

# ==================== 项目模块导入 ====================
from config import (VERSION, LOT_ALL, LOT_ALIAS, LOTTERY_RULES, ENGINE_NAMES,
                    DATA_SAVE, PRED_CACHE, ENGINE_SET, SCHEME_CACHE, REFERENCE_CACHE,
                    LOG_DIR, ERR_LOG_DIR, DEFAULT_MAX_BUDGET, MAX_BUDGET_LIMIT,
                    DEFAULT_HOT_WINDOW, TICKET_PRICE)
from models.lottery_data import Data
from utils.engine_switch_spec import engine_switch_spec, is_locked_switch
from fetchers.fetcher import Fetcher
from engines.killer import Killer
from engines.evolve import Evolve
from controllers.scheme_manager import SchemeManager
from engines.prediction_service import (
    PredictionService, scheme_recent_stats, build_today_report, estimate_ticket_cost,
    build_ticket_type_ledger, _LEDGER_COMPLETENESS_FIELDS,
)
from engines.format_gen import FormatGen
from utils.safe_json import safe_load_json, safe_write_json
from utils.locks import json_lock, preds_lock
from utils import auto_today as _auto_today
from utils.number_utils import clean_nums, parse_reds, fmt_period, format_display, get_today_lots
from importers.lottery_data_importer import LotteryDataImporter

# Phase1 拆出模块导入
from gui.ticket_utils import detect_3d_type as _detect_3d_type, is_valid_period as _is_valid_period_ext, validate_ticket as _validate_ticket_ext
from utils.list_query import is_prize_not_applicable
from gui.play_plans import PLAY_PLANS as _PLAY_PLANS, DEFAULT_PLAY_PLAN as _DEFAULT_PLAY_PLAN, make_play_plan as _make_play_plan_ext, LOTTERY_PROBS as _LOTTERY_PROBS
from gui.data_store import (load_preds_data as _load_preds_data, save_preds_data as _save_preds_data,
                             load_settings_data as _load_settings_data, save_settings_data as _save_settings_data)

# JS-20261209-14：彩种筛选选项统一来源。
# 旧实现用 LOTTERY_PROBS.keys()（只有 6 个彩种，漏七星彩），用户在下拉里
# 找不到对应彩种。现在固定彩种全列，数据里出现过的再追加，绝不漏。
_ALL_LOTS_LABEL = "全部彩种"


def known_lots(preds=None):
    """彩种下拉选项：固定彩种在前，预测数据里出现过的按需追加（纯函数可测）。"""
    out = []
    def _add(lot):
        lot = str(lot or "").strip()
        if lot and lot not in out:
            out.append(lot)
    for lot in (LOT_ALL or []):
        _add(lot)
    for p in (preds or []):
        if isinstance(p, dict):
            _add(p.get("lot") or p.get("彩种"))
    return out



# ==================== 金水谣 · 七色暗色体系主题配置 ====================
class ModernTheme:
    """金水谣七色暗色体系 — 与 workbench.html / theme.css / Ardot 画布完全对齐

    核心四色（占 ~96%）：
      深海墨蓝 #0B1A2F  ·  深蓝灰 #162840  ·  暖银白 #E8ECF1  ·  香槟金 #C9A96E
    功能三辅色（占 ~4%）：
      冰水蓝 #5BC0DE   ·  墨绿金 #2D8B7E   ·  赤铜 #C8755A
    绝对禁用：红 / 橙 / 黄 / 棕 / 绿(非墨绿金) / 紫 / 粉 / 灰紫
    """

    # ── 核心四色 ──
    DEEP = '#0B1A2F'            # 深海墨蓝 · 主背景（画布）
    CARD_BG = '#162840'         # 深蓝灰 · 卡片/区块/侧栏
    INK = '#E8ECF1'             # 暖银白 · 主文字
    GOLD = '#C9A96E'            # 香槟金 · 强调/按钮/边框

    # ── 功能三辅色 ──
    ICE = '#5BC0DE'             # 冰水蓝 · 数据/链接/交互
    JADE = '#2D8B7E'            # 墨绿金 · 成功/盈利/正向
    COPPER = '#C8755A'          # 赤铜 · 警示/亏损/开发中

    # ── 层次衍生（半透明变体 → tkinter实色近似，底色#0B1A2F）──
    INK_DIM = '#858e9a'         # 银白暗（次要文字）
    INK_MID = '#a6adb7'         # 银白中
    INK_FAINT = '#5f6a79'       # 银白极淡
    GOLD_SOFT = '#222b37'       # 金色淡底
    GOLD_BORDER = '#2d343a'     # 金色淡边框
    GOLD_GLOW = '#33393f'       # 金色光晕
    GOLD_LIGHT = '#d9bd8a'      # 主按钮 hover：同色系略亮（JS-20261127-03）
    ICE_SOFT = '#152e44'        # 冰蓝淡底
    JADE_SOFT = '#0f2838'       # 墨绿金淡底
    COPPER_SOFT = '#222534'     # 赤铜淡底
    # ── 散色收编（JS-20261127-08：值与原字面量完全一致，仅纳入主题统一管理）──
    WARM_BG = '#e8e4d9'         # 浅色主题暖灰底（非冷灰）
    MOSS = '#3d5a4a'            # 头部苔绿分隔线
    SEL_DEEP = '#1a3a4a'        # 列表选中底
    ICE_BRIGHT = '#3a9fc4'      # 组六复式亮冰蓝
    SLATE = '#556680'           # 走势图低频灰蓝

    # ── 背景色（兼容旧引用名）──
    BG_DEEP = DEEP              # 主背景
    BG_CARD = CARD_BG           # 卡片/区块
    BG_HOVER = '#1e3048'        # 悬停态（比 CARD_BG 稍亮）
    BG_INPUT = '#0f2035'        # 输入框（实色近似）
    BG_ACTIVE = '#1a3350'       # 激活态（带金调）

    # ── 文字色（兼容旧引用名）──
    TEXT_PRIMARY = INK          # 主文字
    TEXT_SECONDARY = INK_DIM    # 次要文字
    TEXT_MUTED = INK_FAINT      # 弱化文字

    # ── 功能色（七色映射，兼容旧引用名）──
    COLOR_PRIMARY = ICE         # 主操作色 → 冰蓝（数据/交互语义）
    COLOR_PRIMARY_DARK = '#4ABBD8'  # 主操作深色 → 冰蓝亮
    COLOR_SECONDARY = GOLD      # 次要强调 → 香槟金
    COLOR_ACCENT = JADE         # 强调色 → 墨绿金（成功正向）
    COLOR_PURPLE = ICE          # 紫色禁用 → 映射冰蓝
    COLOR_RED = COPPER          # 红色禁用 → 映射赤铜（警示）
    COLOR_PINK = COPPER_SOFT    # 粉色禁用 → 映射赤铜淡
    COLOR_AMBER = GOLD          # 琥珀/橙 → 映射香槟金
    SUCCESS = JADE              # 成功 → 墨绿金
    WARN = '#907e5b'            # 警告 → 金色调
    ERR = COPPER                # 错误 → 赤铜

    # ── 边框 ──
    BORDER = GOLD_BORDER        # 统一边框 → 金色淡边框

    # ── 字体与圆角 ──
    FONT_FAMILY = 'Microsoft YaHei'
    CORNER_RADIUS = 8
    CORNER_RADIUS_SMALL = 6
    CORNER_RADIUS_LARGE = 12


# ==================== 命中率统计（纯函数，GUI 与测试共用） ====================
def determine_hit_type(lot, ptype, pn, ac, hits):
    """复盘命中类型判定（直选/组选/未中），委托单一真源。

    JS-20261219-01：逻辑迁至 utils/review_writeback.determine_hit_type，
    GUI 与调度器自动复盘共用；这里保留同名函数兼容既有调用与测试。
    """
    from utils.review_writeback import determine_hit_type as _impl
    return _impl(lot, ptype, pn, ac, hits)


def build_lot_prize_stats(reviewed):
    """JS-20261130-01：按官方奖级(prize_tier)给每个彩种算真实中奖率。

    数据实况：复盘记录 100% 带 prize_tier 这个 key，非空=中了某个官方奖级
    （六等奖/选十中五/组六…），空字符串=未中奖。这才是官方口径的"中奖"，
    比 hits>0（沾边）严格得多。历史旧记录若连 key 都没有，不进分母——
    没判定就是没判定，不能拿它冒充"未中奖"把真实率稀释。

    返回 [(标签, 中奖数, 判定总数, 百分比)]。3D/排列三另有更细的
    build_playtype_hit_stats（直选/组选分列），这里按彩种汇总避免重复。
    """
    buckets = {}
    na = {}
    for p in reviewed or []:
        if not isinstance(p, dict) or "prize_tier" not in p:
            continue
        lot = str(p.get("lot", "")).strip()
        if not lot:
            continue
        # JS-20261203-12：判不了（复式/胆拖套不上官方规则）≠ 没中，绝不进分母，
        # 否则真实中奖率被稀释。JS-20261219-03：改用官方 prize_status 口径
        # （缺字段才退回旧 judge_status），不再让旧字段把已判 win/lose 的挡掉。
        if is_prize_not_applicable(p):
            na[lot] = na.get(lot, 0) + 1
            continue
        b = buckets.setdefault(lot, [0, 0])
        b[1] += 1
        if p.get("prize_tier"):
            b[0] += 1
    out = []
    for lot, (hit, total) in sorted(buckets.items()):
        rate = round(hit / total * 100, 1) if total else None
        label = f"{lot}·中奖"
        if na.get(lot):
            label += f"（{na[lot]}条判不了未计入）"
        out.append((label, hit, total, rate))
    return out


def build_hit_stats_text(reviewed):
    """由已复盘预测列表生成命中率统计文本（顶部面板用）。

    JS-20261106-01 修复：此前按彩种命中率只显示「复盘数量前 4」(sorted(...)[:4])，
    导致大乐透 / 七乐彩 / 七星彩 等有数据却被悄悄截断、用户在面板上看不到。
    改为显示**全部彩种**，不再截断。

    口径与彩票看板统一：组选命中率 / 直选命中率 / 平均覆盖度 / 各彩种组选命中率。
    抽成纯函数是为了让截断逻辑可单测（无需 tkinter 环境）。

    JS-20261106-02 口径修正：直选命中率分母限定为「直选类」预测（type ∈ 直选/直选推荐），
    排除组选类预测（其永远不可能中直选）；无直选类预测时显示"暂无直选数据"而非虚 0。
    """
    if not reviewed:
        return '命中率统计：暂无复盘数据（预测后点"复盘"按钮）'
    # JS-20261123-05：用户要求"按中奖率算才真实"。主口径改为真实中奖率：
    # 只有 福彩3D/排列三 存了 hit_type（组选/直选），能按官方中奖定义算真实中奖率；
    # 其他彩种历史数据只有 hits（中几个号），无红蓝/奖级字段，无法判定是否中奖，
    # 一律标"需补奖级字段"，绝不拿"中≥1号"冒充中奖率（诚实铁律）。
    real_rows = build_playtype_hit_stats(reviewed)
    if real_rows:
        main_parts = [f"{label} {rate:.1f}% ({hit}/{tot})" if rate is not None
                      else f"{label} 暂无数据"
                      for label, hit, tot, rate in real_rows]
        head = "【玩法】" + "  ".join(main_parts)
        # 随机基线参考（官方规则）：直选 1/1000=0.1%、组选六单注 6/1000=0.6%。
        # 只给对照数字不下"有/无预测力"结论——项目结论见 docs/复盘标准_4级.md。
        head += " ｜随机基线 直选0.1%/组选六0.6%"
    else:
        head = "【玩法】暂无可判定数据"
    # JS-20261130-01：复盘数据 100% 带 prize_tier 奖级字段——非空=中官方奖级、
    # 空=未中。原来"其他彩种需补奖级字段"是 11-23 时的旧判断，当时字段还没写全，
    # 现在数据齐了却还这么显示，等于明明有数据骗用户说没有。改为全部彩种真实率。
    prize_rows = build_lot_prize_stats(reviewed)
    if prize_rows:
        prize_parts = [f"{label.replace('·中奖','')} {rate:.1f}%({hit}/{tot})"
                       if rate is not None else f"{label} 暂无数据"
                       for label, hit, tot, rate in prize_rows]
        head += "\n【彩种】" + "  ".join(prize_parts) + "（官方奖级；不可横向比）"
    # 辅助口径：中≥1号沾边率，明确标注非中奖率，只作趋势观察不作成绩
    total = len(reviewed)
    # 组选命中率（任意 1+ 码中 / 任意奖级命中）—— 与看板"组选"口径一致
    group_hit = sum(1 for p in reviewed if p.get("hits", 0) > 0)
    group_rate = group_hit / total * 100 if total else 0
    # 直选命中率（位置精确命中）—— 字面口径：只统计「直选类」预测（type ∈ 直选/直选推荐），
    # 因为只有真下直选注的才算直选命中；组选类预测永远不可能中直选，混入分母只会稀释虚低。
    # JS-20261106-02 口径修正：此前分母含全部 福彩3D/排列三（含组选类），导致直选命中率被稀释、
    # 且"直选未被计入"的误解；现限定为直选类预测。历史无 hit_type 的直选类预测不计入分母（防虚高/虚低）。
    direct_total = 0
    direct_hit = 0
    for p in reviewed:
        lot = p.get("lot", "")
        if lot not in ("福彩3D", "排列三"):
            continue
        if p.get("type") not in ("直选", "直选推荐", "豹子"):
            continue  # 只有直选类预测才计入直选命中率分母
        ht = p.get("hit_type")
        if ht is None:
            continue  # 历史数据无明细，不计入直选分母避免虚高/虚低
        direct_total += 1
        if ht == "直选":
            direct_hit += 1
    # 按彩种分组（组选级）
    lot_stats = {}
    for p in reviewed:
        lot = p.get("lot", "?")
        if lot not in lot_stats:
            lot_stats[lot] = {"total": 0, "hit": 0}
        lot_stats[lot]["total"] += 1
        if p.get("hits", 0) > 0:
            lot_stats[lot]["hit"] += 1
    # 平均复式覆盖度（命中号码数 / 开奖号码总数）—— JS-20260724-03
    cov_vals = [p.get("coverage") for p in reviewed if p.get("coverage") is not None]
    avg_cov = sum(cov_vals) / len(cov_vals) if cov_vals else None
    # 辅助口径：中≥1号沾边率（只作趋势观察，绝不当中奖率/成绩）
    aux = [f"沾边率(中≥1号，非中奖) {group_rate:.1f}%"]
    if avg_cov is not None:
        aux.append(f"平均覆盖度 {avg_cov * 100:.1f}%")
    for lot, s in sorted(lot_stats.items(), key=lambda x: -x[1]["total"]):
        lot_rate = s["hit"] / s["total"] * 100 if s["total"] else 0
        aux.append(f"{lot}沾边 {lot_rate:.0f}%")
    return head + "\n【辅助·勿当成绩】" + "  |  ".join(aux)


def build_playtype_hit_stats(reviewed):
    """按玩法拆出『真实中奖率』（纯函数，GUI 与测试共用）。

    JS-20261123-04：用户反馈"命中率不准、组6变低"。查证发现原面板把
    "中≥1号"的沾边率当命中率显示，各彩种号码数不同、数字不可比，
    尤其福彩3D/排列三的组六——真实中奖要"三码全中顺序不限"，
    却被算成"中1个号就命中"，反而显得比双色球/快乐8低。

    本函数给出按玩法的真实口径：
      · 3D/排列三 直选类  → 位置全中(hit_type=='直选')
      · 3D/排列三 组选类(组六/组三/组六复式) → 三码全中(hit_type=='组选')
      · 其他彩种 → 无统一中奖定义，返回 None，不硬算（诚实：不编口径）
    返回 [(玩法标签, 命中数, 总数, 百分比或None)]。
    """
    buckets = {}

    def key_of(p):
        lot, typ = p.get("lot", ""), str(p.get("type", ""))
        if lot not in ("福彩3D", "排列三"):
            return None
        if typ in ("直选", "直选推荐", "豹子"):
            return (lot, "直选")
        # JS-20261219-03：补「单注」（老组选防守票，官方按组选奖判），并纳入
        # 合并/补位单注；判不了（not_applicable）在下方循环排除，不混进分母。
        if typ in ("组六", "组三", "组六复式", "组六复式(5码)", "复式",
                   "单注", "合并单注", "补位单注") \
                or "组六" in typ or "组三" in typ:
            return (lot, "组选")
        return None

    for p in reviewed or []:
        if not isinstance(p, dict) or is_prize_not_applicable(p):
            continue
        k = key_of(p)
        if k is None:
            continue
        b = buckets.setdefault(k, [0, 0])
        b[1] += 1
        if p.get("hit_type") == k[1]:
            b[0] += 1
    out = []
    for (lot, play), (hit, total) in sorted(buckets.items()):
        rate = round(hit / total * 100, 1) if total else None
        out.append((f"{lot}·{play}", hit, total, rate))
    return out


def build_playtype_stats_text(reviewed):
    """把按玩法中奖率翻成人话，供面板第二行显示。"""
    rows = build_playtype_hit_stats(reviewed)
    if not rows:
        return ""
    parts = []
    for label, hit, total, rate in rows:
        parts.append(f"{label} 真实中奖率 {rate:.1f}% ({hit}/{total})" if rate is not None
                     else f"{label} 暂无数据")
    return "  |  ".join(parts)


# ==================== 票型账本展示格式（JS-20261220-01） ====================
_LEDGER_IDLE_TEXT = (
    "口径：只统计已复盘记录；中奖/判不了按官方 prize_status（缺字段才退回旧字段）；"
    "not_applicable 与 win/lose 分开、不进分母；成本优先用记录 cost，缺失按票面算，"
    "算不出标「成本未知」不编 0；数据完整度只看置信度/避撞风险/覆盖度/命中类型四项，"
    "空值算缺、0 不算缺。\n"
    "说明：随机基线是公平随机模型下的理论/历史水平，不代表本系统预测力；"
    "彩票是负期望，中奖率不等于赚钱；点选一行看全历史/近10期/近50期明细。"
)


def _ledger_money(val, signed=False):
    """金额显示：未知(None)显示「—」，不显示 0。"""
    if val is None:
        return "—"
    try:
        v = float(val)
    except (TypeError, ValueError):
        return "—"
    if signed:
        if v > 0:
            return "+¥%.0f" % v
        if v < 0:
            return "-¥%.0f" % abs(v)
        return "¥0"
    return "¥%.0f" % v


def _ledger_pct(val):
    """比例（0~1）→ 百分比文本；None → 「—」。"""
    if val is None:
        return "—"
    try:
        v = float(val)
    except (TypeError, ValueError):
        return "—"
    return "%.1f%%" % (v * 100.0)


def _ledger_rate_cell(st, empty="无样本"):
    """中奖率单元格：有样本「8.9% (10/112)」，全是判不了显示「判不了N」。"""
    st = st or {}
    n = int(st.get("n") or 0)
    if n <= 0:
        na = int(st.get("na") or 0)
        return ("判不了%d" % na) if na else empty
    return "%s (%d/%d)" % (_ledger_pct(st.get("rate")),
                           int(st.get("wins") or 0), n)


def _ledger_completeness_cell(st):
    """数据完整度单元格：四项关键字段全有的记录数/可判记录数。

    旧行/无样本没有 field_total 时显示「—」，不拿 0 冒充「完整」。
    """
    st = st or {}
    if "field_total" not in st:
        return "—"
    total = int(st.get("field_total") or 0)
    if total <= 0:
        return "—"
    return "完整 %d/%d" % (int(st.get("field_complete_n") or 0), total)


def _ledger_completeness_line(st):
    """明细区一行：逐字段缺口数量 + 四项全有记录数。"""
    st = st or {}
    if "field_total" not in st:
        return "数据完整度：—（旧记录无统计）"
    total = int(st.get("field_total") or 0)
    if total <= 0:
        return "数据完整度：无样本（判不了记录不计入）"
    complete = int(st.get("field_complete_n") or 0)
    missing = st.get("field_missing") or {}
    gaps = []
    for name, label in _LEDGER_COMPLETENESS_FIELDS:
        cnt = int(missing.get(name) or 0)
        if cnt:
            gaps.append("%s缺%d/%d" % (label, cnt, total))
    if gaps:
        return "数据完整度：四项全有 %d/%d；%s" % (
            complete, total, "、".join(gaps))
    return "数据完整度：四项全有 %d/%d（无缺口）" % (complete, total)


def format_ticket_ledger_row(row):
    """票型账本一行 → Treeview values（顺序与列定义一致）。"""
    a = row.get("all") or {}
    n = int(a.get("n") or 0)
    na = int(a.get("na") or 0)
    cunk = int(a.get("cost_unknown") or 0)
    known_n = int(a.get("cost_known_n") or 0)
    notes = []
    if na:
        notes.append("判不了%d" % na)
    if cunk:
        notes.append("成本未知%d" % cunk)
    return (
        str(row.get("lot") or ""),
        str(row.get("type") or ""),
        "%d注/%d期" % (n, int(a.get("periods") or 0)),
        _ledger_rate_cell(a, empty="—"),
        _ledger_pct(row.get("baseline")),
        _ledger_money(a.get("cost")) if known_n else "—",
        _ledger_money(a.get("prize")) if n else "—",
        _ledger_money(a.get("net"), signed=True),
        _ledger_pct(a.get("roi")),
        _ledger_pct(a.get("breakeven")),
        _ledger_completeness_cell(a),
        _ledger_rate_cell(row.get("recent10")),
        _ledger_rate_cell(row.get("recent50")),
        "；".join(notes),
    )


def _ledger_window_line(label, st):
    st = st or {}
    n = int(st.get("n") or 0)
    na = int(st.get("na") or 0)
    if not n and not na:
        return "%s：无样本" % label
    if not n:
        return "%s：判不了 %d 注（不进分母）" % (label, na)
    parts = [
        "%s：%s" % (label, _ledger_rate_cell(st)),
        "可核成本 %s" % (_ledger_money(st.get("cost"))
                         if int(st.get("cost_known_n") or 0) else "成本未知"),
        "奖金 %s" % _ledger_money(st.get("prize")),
        "净 %s" % _ledger_money(st.get("net"), signed=True),
        "回报率 %s" % _ledger_pct(st.get("roi")),
        "保本线 %s" % _ledger_pct(st.get("breakeven")),
        "覆盖 %d 期" % int(st.get("periods") or 0),
    ]
    if na:
        parts.append("另有判不了 %d 注" % na)
    if int(st.get("cost_unknown") or 0):
        parts.append("成本未知 %d 注未计入" % int(st["cost_unknown"]))
    return " ｜ ".join(parts)


def format_ticket_ledger_detail(row):
    """选中票型的口径明细；row=None 显示固定口径说明。"""
    if not row:
        return _LEDGER_IDLE_TEXT
    a = row.get("all") or {}
    lines = [
        "已选：%s · %s ｜ 随机基线 %s（理论/历史口径，不代表预测力）" % (
            row.get("lot") or "—", row.get("type") or "—",
            _ledger_pct(row.get("baseline"))),
        _ledger_window_line("全历史", a),
        _ledger_completeness_line(a),
        _ledger_window_line("近10期", row.get("recent10") or {}),
        _ledger_completeness_line(row.get("recent10") or {}),
        _ledger_window_line("近50期", row.get("recent50") or {}),
        _ledger_completeness_line(row.get("recent50") or {}),
    ]
    na = int(a.get("na") or 0)
    cunk = int(a.get("cost_unknown") or 0)
    n = int(a.get("n") or 0)
    complete = int(a.get("field_complete_n") or 0)
    if na or cunk or (n and complete < n):
        tips = []
        if na:
            tips.append("判不了 %d 注不计入中奖率分母" % na)
        if cunk:
            tips.append("成本未知 %d 注未计入成本/净收益/回报率/保本线（净收益可能偏高）"
                        % cunk)
        if n and complete < n:
            tips.append("关键字段未全的 %d 注只影响置信度/避撞/覆盖/命中类型分析，"
                        "不影响中奖率与成本口径" % (n - complete))
        lines.append("注意：" + "；".join(tips))
    if n < 30:
        lines.append("小样本提醒：该票型可判 %d 注，波动大，不能据此说「最近变准」。" % n)
    lines.append("口径：保本线=平均每票成本÷平均中奖奖金（按本样本平均，仅供参考）；"
                 "回报率=奖金÷可核成本；只统计 reviewed=True 已复盘记录。")
    return "\n".join(lines)


# ==================== 主应用窗口 ====================
class App:
    """金水谣万物引擎主应用窗口

    使用 customtkinter + ttkbootstrap 构建现代化暗色科技风界面。
    集成预测生成、数据抓取、数据导入、热度统计、走势图、足彩入口等功能。
    """

    # 引擎列表（顺序固定）
    ENGINE_LIST = [
        "trend", "turning", "missing", "cycle", "antikill", "filter", "risk",
        "morph", "killcheck", "correlation", "cold_tunnel", "hurst", "vote", "hot_freq"
    ]

    # JS-20261203-06：真正被 prediction_service 读取的开关。
    # 其余 6 个（trend/turning/missing/cycle/filter/risk）只存了值、从没被读取，
    # 拨了不影响任何结果——界面上必须标出来，不能让人以为调了参数。
    ENGINE_EFFECTIVE = {
        "antikill", "morph", "killcheck", "correlation",
        "cold_tunnel", "hurst", "vote", "hot_freq",
    }

    # ------------------------------------------------------------------
    # 初始化
    # ------------------------------------------------------------------
    def __init__(self, root=None):
        """初始化主窗口

        Args:
            root: 可选的根窗口。为None时自动创建。
        """
        # ----- 创建根窗口 -----
        if root is None:
            if CTk_AVAILABLE:
                ctk.set_appearance_mode("dark")
                ctk.set_default_color_theme("blue")
                self.root = ctk.CTk()
            else:
                self.root = tk.Tk()
        else:
            self.root = root

        self.root.title("金水谣万物引擎")
        # JS-20261128-07：窗口高度按"填充后"内容请求定——自动填充4行明细后，
        # 各区请求合计约1116px。1080装不下会把日志区压成97px（截图里"空一片"真因）。
        # 本机屏幕1152高，1110放得下（留任务栏）。
        self.root.geometry("1400x1110")
        self.root.minsize(1200, 800)
        self.root.configure(bg=ModernTheme.BG_DEEP)

        # ----- 主题状态 -----
        self.theme_mode = "dark"

        # ----- 初始化业务对象 -----
        self.fetcher = Fetcher()
        self.killer = Killer()
        self.evolve = Evolve()
        self.scheme_mgr = SchemeManager()
        self.schemes = self.scheme_mgr  # 方案管理器（update_hit 用；PredictionService 已不再接收 schemes 参数）

        # 智能大脑 & 进化引擎（复盘学习用）
        try:
            from engines.smart_brain import SmartBrain
            self.brain = SmartBrain()
        except Exception:
            self.brain = None
        try:
            from engines.evolution import EvolutionManager
            self.evolution_mgr = EvolutionManager()
        except Exception:
            self.evolution_mgr = None

        # ----- 预测数据 -----
        self.preds = []
        # JS-20261203-55：reference_pool 已退役，选号档案以 predictions.json 为准
        # JS-20261015-04：预测列表的筛选/分页状态（与 web 端共用同一查询口径）
        self._init_pred_query_state()

        # ----- 线程安全 -----
        self._lock = threading.Lock()
        self.log_queue = queue.Queue()
        # JS-20261216-02：自动补点只对每个（日期, 动作）提示一次，避免每30秒刷日志
        self._auto_today_logged = set()

        # ----- 引擎开关变量 (tc) -----
        self.tc = {}
        for eng in self.ENGINE_LIST:
            self.tc[eng] = tk.BooleanVar(value=True)

        # ----- 引擎状态字典（给 PredictionService 使用） -----
        self.engine_states = {eng: True for eng in self.ENGINE_LIST}

        # ----- BooleanVar 控制变量 -----
        self.cache_lock_var = tk.BooleanVar(value=False)
        self.budget_var = tk.BooleanVar(value=True)
        self.vote_var = tk.BooleanVar(value=False)
        self.merge_var = tk.BooleanVar(value=False)
        self.coverage_var = tk.BooleanVar(value=False)
        self.debug_mode = tk.BooleanVar(value=False)

        # ----- 预算 -----
        self.max_budget = DEFAULT_MAX_BUDGET  # 默认149

        # ----- 热号窗口 -----
        self.hot_window = DEFAULT_HOT_WINDOW

        # ----- 玩法计划（3单+1复+1胆拖） -----
        self.play_plan = self._make_play_plan()

        # ----- 界面变量 -----
        self.lot_var = tk.StringVar(value=LOT_ALL[0] if LOT_ALL else "双色球")
        self.per_var = tk.StringVar()
        self.scheme_var = tk.StringVar(value="自动")
        self.budget_entry_var = tk.StringVar(value=str(self.max_budget))

        # ----- 加载数据 -----
        self.load_settings()
        self.load_preds()

        # ----- 构建 UI -----
        self.build_ui()

        # ----- 启动定时器 -----
        self.poll_log()
        self._update_time()

        # ----- 欢迎日志 -----
        self.log("金水谣万物引擎已启动")
        self.log(f"版本: {VERSION}")

    # ------------------------------------------------------------------
    # 日志系统
    # ------------------------------------------------------------------
    def log(self, msg, level='INFO'):
        """日志输出

        格式: [时间] 级别: 消息
        ERROR级别写入 error_YYYY-MM-DD.log
        消息放入 log_queue 供 poll_log 消费

        Args:
            msg: 日志消息
            level: 日志级别 (INFO/WARNING/ERROR/DEBUG)
        """
        now = datetime.datetime.now()
        timestamp = now.strftime('%H:%M:%S')
        line = f"[{timestamp}] {level}: {msg}"
        self.log_queue.put(line)

        # ERROR 级别写入错误日志文件
        if level == 'ERROR':
            try:
                os.makedirs(ERR_LOG_DIR, exist_ok=True)
                err_file = os.path.join(ERR_LOG_DIR, f"error_{now.strftime('%Y-%m-%d')}.log")
                with open(err_file, 'a', encoding='utf-8') as f:
                    f.write(f"[{now.strftime('%Y-%m-%d %H:%M:%S')}] {level}: {msg}\n")
            except Exception as e:
                # JS-20261207-01：错误日志落盘失败也不能无声，至少进 logging。
                logger.warning("[GUI] 写错误日志失败: %s", e)

    def poll_log(self):
        """每200ms从log_queue取消息更新lb(Listbox)"""
        try:
            while True:
                msg = self.log_queue.get_nowait()
                if hasattr(self, 'lb') and self.lb:
                    self.lb.insert(tk.END, msg)
                    self.lb.see(tk.END)
                    # 限制日志条数，防止内存溢出
                    if self.lb.size() > 1000:
                        self.lb.delete(0, self.lb.size() - 500)
        except queue.Empty:
            pass
        self.root.after(200, self.poll_log)

    # ------------------------------------------------------------------
    # 验证方法
    # ------------------------------------------------------------------
    def _is_valid_period(self, lot, period):
        """检查期号是否有效（薄委托）"""
        return _is_valid_period_ext(lot, period)

    def _validate_ticket(self, lot, nums_str):
        """验证号码格式（薄委托）"""
        return _validate_ticket_ext(lot, nums_str)

    # ------------------------------------------------------------------
    # 按钮状态控制
    # ------------------------------------------------------------------
    def set_btns_state(self, state):
        """批量设置操作按钮状态（线程安全，可从工作线程调用）

        Args:
            state: 'normal' 或 'disabled'
        """
        def _apply():
            btns = getattr(self, '_action_btns', [])
            for btn in btns:
                # 摆设开关永久锁定：批量启停不得把它恢复成可拨（P3）
                if is_locked_switch(btn):
                    continue
                try:
                    btn.configure(state=state)
                except Exception as e:
                    logger.debug("[GUI] 设置按钮状态失败: %s", e)
        try:
            self.root.after(0, _apply)
        except Exception as e:
            logger.debug("[GUI] after 调度按钮状态失败（窗口可能已关闭）: %s", e)

    # ------------------------------------------------------------------
    # 剪贴板操作
    # ------------------------------------------------------------------
    def _safe_copy(self, text):
        """安全复制到剪贴板（大文本防卡 JS-20260804-04）

        优先使用 pyperclip，不可用时回退到 tkinter 剪贴板。
        一次性复制超过 _COPY_CAP 字符时自动截断并提示（避免粘贴端卡死，
        例如把整库 1700+ 行一次 Ctrl+A+C 粘进聊天框导致卡掉）。

        Args:
            text: 要复制的文本
        """
        if not text:
            return
        cap = getattr(self, '_COPY_CAP', 200_000)
        original_len = len(text)
        if original_len > cap:
            text = text[:cap]
            self.log(f"⚠️ 复制内容过大({original_len:,}字符)，已截取前{cap:,}字符防止卡顿")
        try:
            if pyperclip:
                pyperclip.copy(text)
            else:
                self.root.clipboard_clear()
                self.root.clipboard_append(text)
        except Exception:
            try:
                self.root.clipboard_clear()
                self.root.clipboard_append(text)
            except Exception as e:
                logger.warning("[GUI] 剪贴板写入失败: %s", e)

    # ------------------------------------------------------------------
    # 表格行操作
    # ------------------------------------------------------------------
    def _select_all_rows(self):
        """全选表格行"""
        if not hasattr(self, 'tree'):
            return
        children = self.tree.get_children()
        for item in children:
            self.tree.selection_add(item)

    def _copy_selected_rows(self):
        """复制选中行（号码列）"""
        if not hasattr(self, 'tree'):
            return
        selected = self.tree.selection()
        if not selected:
            return
        lines = []
        for item in selected:
            vals = self.tree.item(item, 'values')
            if len(vals) >= 3:
                lines.append(str(vals[2]))  # 号码列（新列序：期号/彩种/号码/...）
        self._safe_copy('\n'.join(lines))
        self.log(f"已复制 {len(lines)} 行号码")

    def _copy_selected_rows_full(self):
        """复制选中行（全部列）"""
        if not hasattr(self, 'tree'):
            return
        selected = self.tree.selection()
        if not selected:
            return
        lines = []
        for item in selected:
            vals = self.tree.item(item, 'values')
            lines.append('\t'.join(str(v) for v in vals))
        self._safe_copy('\n'.join(lines))
        self.log(f"已复制 {len(lines)} 行完整数据")

    def _tree_select_all(self, event=None):
        """Ctrl+A：全选预测表格行"""
        self._select_all_rows()
        return "break"

    # ── 鼠标拖拽连选（Treeview 原生不支持，手动实现 JS-20260804-04）
    # 关键点：按住左键后 tk 会把 Motion/Release 持续派发给按下时的控件，
    # 所以指针拖出控件边缘也不会"断链"；拖出上/下边界时自动滚动列表
    # 并继续延伸选择范围（原生 autoscroll 被 return "break" 拦掉后需自己实现）。
    def _tree_drag_start(self, event):
        """按下左键：记录起始行并单选该行"""
        if not hasattr(self, 'tree'):
            return
        self.tree.focus_set()  # 拖拽 handler 返回 break 会跳过类级焦点绑定，需显式聚焦（JS-20260804-06）
        if getattr(self, '_tree_drag_scroll_job', None) is not None:
            self.root.after_cancel(self._tree_drag_scroll_job)
        self._tree_drag_scroll_job = None
        item = self.tree.identify_row(event.y)
        self._tree_drag_anchor = item or ""
        self._tree_drag_active = bool(item)
        self._tree_drag_last_item = None
        if item:
            if event.state & 0x0004:  # Ctrl：追加
                self.tree.selection_add(item)
            else:
                self.tree.selection_set(item)
        return "break"

    def _tree_drag_step(self, y, state):
        """按指针在控件内的 y 更新选择范围（Motion 与自动滚动共用）"""
        if not getattr(self, '_tree_drag_active', False):
            return
        anchor = self._tree_drag_anchor
        if not anchor:
            return
        children = list(self.tree.get_children())
        if not children or anchor not in children:
            return
        h = self.tree.winfo_height()
        if y < 0:
            item = self.tree.identify_row(0)      # 越顶：第一可视行
        elif y >= h:
            item = self.tree.identify_row(h - 1)  # 越底：最后可视行
        else:
            item = self.tree.identify_row(y)
        if not item or item not in children:
            return
        a, b = children.index(anchor), children.index(item)
        block = children[min(a, b):max(a, b) + 1]
        if state & 0x0004:  # Ctrl：追加到现有选择
            keep = {iid for iid in self.tree.selection()}
            keep.update(block)
            self.tree.selection_set(list(keep))
        else:
            self.tree.selection_set(block)
        self._tree_drag_last_item = item

    def _tree_drag_extend(self, event):
        """拖动：跟随指针连选"""
        if not getattr(self, '_tree_drag_active', False):
            return
        self._tree_drag_step(event.y, event.state)
        return "break"

    def _tree_drag_motion(self, event):
        """拖动：跟随指针 + 拖出边界自动滚动"""
        if not getattr(self, '_tree_drag_active', False):
            return
        self._tree_drag_step(event.y, event.state)
        self._tree_drag_maybe_scroll(event.y, event.state)
        return "break"

    def _tree_drag_maybe_scroll(self, y, state):
        """指针越界时启动自动滚动（40ms 一格，滚动中继续延伸选择）"""
        if not getattr(self, '_tree_drag_active', False):
            return
        h = self.tree.winfo_height()
        if y < 0 or y >= h:
            if self._tree_drag_scroll_job is None:
                self._tree_drag_scroll_dir = -1 if y < 0 else 1
                self._tree_drag_scroll_state = state
                self._tree_drag_scroll_tick()
        elif self._tree_drag_scroll_job is not None:
            self.root.after_cancel(self._tree_drag_scroll_job)
            self._tree_drag_scroll_job = None

    def _tree_drag_scroll_tick(self):
        """自动滚动一格，滚动后按指针位置继续延伸选择"""
        if not getattr(self, '_tree_drag_active', False):
            self._tree_drag_scroll_job = None
            return
        before = self.tree.yview()
        self.tree.yview_scroll(self._tree_drag_scroll_dir * 3, "units")
        if self.tree.yview() == before:  # 已滚到边界
            self._tree_drag_scroll_job = None
            return
        x, y = self.tree.winfo_pointerxy()
        ry = y - self.tree.winfo_rooty()
        h = self.tree.winfo_height()
        if (self._tree_drag_scroll_dir < 0 and ry >= 0) or (self._tree_drag_scroll_dir > 0 and ry < h):
            self._tree_drag_scroll_job = None
            return
        self._tree_drag_step(ry, self._tree_drag_scroll_state)
        self._tree_drag_scroll_job = self.root.after(40, self._tree_drag_scroll_tick)

    def _tree_drag_end(self, event):
        """松开左键：清理拖拽状态"""
        if getattr(self, '_tree_drag_scroll_job', None) is not None:
            self.root.after_cancel(self._tree_drag_scroll_job)
        self._tree_drag_scroll_job = None
        self._tree_drag_active = False
        self._tree_drag_anchor = ""
        return None

    def _tree_copy_full(self, event=None):
        """Ctrl+C：复制选中行完整数据"""
        self._copy_selected_rows_full()
        return "break"

    def _log_select_all(self, event=None):
        """Ctrl+A：全选日志内容"""
        if not hasattr(self, 'lb'):
            return "break"
        size = self.lb.size()
        if size:
            self.lb.selection_set(0, size - 1)
        return "break"

    def _root_ctrl_a(self, event=None):
        """根级 Ctrl+A 兜底：焦点在表格/日志时全选，否则放行（JS-20260804-06）"""
        w = self.root.focus_get()
        if w is self.tree:
            return self._tree_select_all()
        if w is self.lb:
            return self._log_select_all()
        return None

    def _root_ctrl_c(self, event=None):
        """根级 Ctrl+C 兜底：焦点在表格/日志时复制，否则放行（JS-20260804-06）"""
        w = self.root.focus_get()
        if w is self.tree:
            return self._tree_copy_full()
        if w is self.lb:
            return self._log_copy_selected()
        return None

    # ── 鼠标拖拽连选（Listbox 原生不支持，手动实现 JS-20260804-04） ──
    def _log_drag_start(self, event):
        """按下左键：记录起始索引"""
        if not hasattr(self, 'lb'):
            return
        self.lb.focus_set()  # 拖拽 handler 返回 break 会跳过类级焦点绑定，需显式聚焦（JS-20260804-06）
        if getattr(self, '_log_drag_scroll_job', None) is not None:
            self.root.after_cancel(self._log_drag_scroll_job)
        self._log_drag_scroll_job = None
        size = self.lb.size()
        if size == 0:
            return
        idx = max(0, min(self.lb.nearest(event.y), size - 1))
        self._log_drag_anchor = idx
        self._log_drag_active = True
        self._log_drag_prev = [idx]
        if event.state & 0x0004:
            self.lb.selection_set(idx)
        else:
            self.lb.selection_clear(0, size - 1)
            self.lb.selection_set(idx)
        return "break"

    def _log_drag_step(self, y, state):
        """按指针在控件内的 y 更新选择范围（Motion 与自动滚动共用）"""
        if not getattr(self, '_log_drag_active', False) or self._log_drag_anchor is None:
            return
        size = self.lb.size()
        if size == 0:
            return
        h = self.lb.winfo_height()
        if y < 0:
            idx = 0            # 越顶：第一项
        elif y >= h:
            idx = size - 1     # 越底：最后一项
        else:
            idx = max(0, min(self.lb.nearest(y), size - 1))
        lo, hi = min(self._log_drag_anchor, idx), max(self._log_drag_anchor, idx)
        if state & 0x0004:  # Ctrl：保留既有选择再追加
            keep = set(self._log_drag_prev)
            keep.update(range(lo, hi + 1))
            self.lb.selection_clear(0, size - 1)
            for i in sorted(keep):
                if 0 <= i < size:
                    self.lb.selection_set(i)
            self._log_drag_prev = sorted(keep)
        else:
            self.lb.selection_clear(0, size - 1)
            self.lb.selection_set(lo, hi)
            self._log_drag_prev = list(range(lo, hi + 1))

    def _log_drag_extend(self, event):
        """拖动：从起始索引到当前索引连选"""
        if not getattr(self, '_log_drag_active', False):
            return
        self._log_drag_step(event.y, event.state)
        return "break"

    def _log_drag_motion(self, event):
        """拖动：跟随指针 + 拖出边界自动滚动"""
        if not getattr(self, '_log_drag_active', False):
            return
        self._log_drag_step(event.y, event.state)
        self._log_drag_maybe_scroll(event.y, event.state)
        return "break"

    def _log_drag_maybe_scroll(self, y, state):
        """指针越界时启动自动滚动"""
        if not getattr(self, '_log_drag_active', False):
            return
        h = self.lb.winfo_height()
        if y < 0 or y >= h:
            if self._log_drag_scroll_job is None:
                self._log_drag_scroll_dir = -1 if y < 0 else 1
                self._log_drag_scroll_state = state
                self._log_drag_scroll_tick()
        elif self._log_drag_scroll_job is not None:
            self.root.after_cancel(self._log_drag_scroll_job)
            self._log_drag_scroll_job = None

    def _log_drag_scroll_tick(self):
        """自动滚动一格，滚动后按指针位置继续延伸选择"""
        if not getattr(self, '_log_drag_active', False):
            self._log_drag_scroll_job = None
            return
        before = self.lb.yview()
        self.lb.yview_scroll(self._log_drag_scroll_dir * 3, "units")
        if self.lb.yview() == before:  # 已滚到边界
            self._log_drag_scroll_job = None
            return
        x, y = self.lb.winfo_pointerxy()
        ry = y - self.lb.winfo_rooty()
        h = self.lb.winfo_height()
        if (self._log_drag_scroll_dir < 0 and ry >= 0) or (self._log_drag_scroll_dir > 0 and ry < h):
            self._log_drag_scroll_job = None
            return
        self._log_drag_step(ry, self._log_drag_scroll_state)
        self._log_drag_scroll_job = self.root.after(40, self._log_drag_scroll_tick)

    def _log_drag_end(self, event):
        """松开左键：清理拖拽状态"""
        if getattr(self, '_log_drag_scroll_job', None) is not None:
            self.root.after_cancel(self._log_drag_scroll_job)
        self._log_drag_scroll_job = None
        self._log_drag_active = False
        self._log_drag_anchor = None
        self._log_drag_prev = []
        return None

    def _log_copy_selected(self, event=None):
        """Ctrl+C：复制选中日志"""
        self._copy_log_selected()
        return "break"

    # ------------------------------------------------------------------
    # 右键菜单
    # ------------------------------------------------------------------
    def _show_tree_context_menu(self, event):
        """显示表格右键菜单"""
        if not hasattr(self, 'tree'):
            return
        item = self.tree.identify_row(event.y)
        if item:
            self.tree.selection_set(item)
        if not hasattr(self, '_tree_menu'):
            self._tree_menu = tk.Menu(self.root, tearoff=0)
            self._tree_menu.add_command(label="🎯 拿去对奖", command=self._pq_from_prediction)
            self._tree_menu.add_separator()
            self._tree_menu.add_command(label="复制号码", command=self._copy_selected_rows)
            self._tree_menu.add_command(label="复制整行", command=self._copy_selected_rows_full)
            self._tree_menu.add_command(label="全选", command=self._select_all_rows)
        try:
            self._tree_menu.tk_popup(event.x_root, event.y_root)
        finally:
            self._tree_menu.grab_release()

    def _show_log_context_menu(self, event):
        """显示日志右键菜单"""
        if not hasattr(self, 'lb'):
            return
        if not hasattr(self, '_log_menu'):
            self._log_menu = tk.Menu(self.root, tearoff=0)
            self._log_menu.add_command(label="清空日志", command=self.clr_log)
            self._log_menu.add_command(label="全选", command=self._log_select_all)
            self._log_menu.add_command(label="复制选中", command=self._copy_log_selected)
            self._log_menu.add_command(label="复制全部", command=self._copy_log_all)
        try:
            self._log_menu.tk_popup(event.x_root, event.y_root)
        finally:
            self._log_menu.grab_release()

    def _copy_log_selected(self):
        """复制选中的日志内容"""
        if not hasattr(self, 'lb'):
            return
        try:
            selected = self.lb.curselection()
            if selected:
                lines = [self.lb.get(i) for i in selected]
                self._safe_copy('\n'.join(lines))
        except Exception as e:
            logger.debug("[GUI] 复制选中日志失败: %s", e)

    def _copy_log_all(self):
        """复制全部日志内容（右键菜单/兜底用，JS-20260804-06）"""
        if not hasattr(self, 'lb'):
            return
        try:
            size = self.lb.size()
            if size:
                lines = [self.lb.get(i) for i in range(size)]
                self._safe_copy('\n'.join(lines))
        except Exception as e:
            logger.debug("[GUI] 复制全部日志失败: %s", e)

    # ------------------------------------------------------------------
    # 主题切换
    # ------------------------------------------------------------------
    def toggle_theme(self):
        """切换 dark/light 主题"""
        T = ModernTheme   # JS-20261203-10：此前只在分支里用 T 却没定义，切浅色必崩
        if self.theme_mode == "dark":
            self.theme_mode = "light"
            if CTk_AVAILABLE:
                ctk.set_appearance_mode("light")
            self.root.configure(bg=T.WARM_BG)  # 浅色：暖灰调（非冷灰）
            self.log("已切换到浅色主题")
        else:
            self.theme_mode = "dark"
            if CTk_AVAILABLE:
                ctk.set_appearance_mode("dark")
            self.root.configure(bg=ModernTheme.BG_DEEP)
            self.log("已切换到深色主题")

    # ------------------------------------------------------------------
    # 清空日志
    # ------------------------------------------------------------------
    def clr_log(self):
        """清空日志"""
        if hasattr(self, 'lb') and self.lb:
            self.lb.delete(0, tk.END)
        self.log("日志已清空")

    # ------------------------------------------------------------------
    # 显示头奖概率
    # ------------------------------------------------------------------
    def show_prob(self, lot=None):
        """显示头奖概率（JS-20261203-01：接全彩种真源，替换写死的错误表）。

        旧版写死的概率字符串有 3 处错数（排列三/七乐彩/快乐8），
        现在统一从 config.LOTTERY_RULES 算，红蓝玩法与 ProbabilityEngine
        交叉一致；且明说"选号不改概率、历史不推断未来"。
        """
        from utils.jackpot_probability import format_prob, jackpot_total, all_lots_text
        if lot and jackpot_total(lot):
            messagebox.showinfo("头奖概率", format_prob(lot))
        else:
            messagebox.showinfo("各彩种头奖概率", all_lots_text())

    # ------------------------------------------------------------------
    # 预测面板刷新
    # ------------------------------------------------------------------
    # ------------------------------------------------------------------
    # 预测列表：筛选 / 分页（JS-20261015-04，对应评审 S-01 + S-02 + S-07 + S-08）
    #
    # 设计取向：筛选与排序分页**不在 GUI 里另写一套**，一律走 utils.list_query
    # 统一层，与 web 端 `GET /api/lottery/predictions` 是同一套口径，
    # 从根上避免「网页搜得到、桌面搜不到」的分裂。
    # 字段口径复用 server.handlers.prediction 的唯一真源常量，不自带副本。
    # ------------------------------------------------------------------
    def _init_pred_query_state(self):
        """初始化筛选/分页状态。缺控件时也是安全默认值，不抛异常。"""
        self._pred_page = 1
        self._pred_pages = 1
        self._pred_kw_var = None
        self._pred_lot_var = None
        self._pred_status_var = None
        self._pred_size_var = None

    def _ensure_pred_query_vars(self):
        """懒创建控件变量：表格尚未构建时被调用也不会崩。"""
        if self._pred_kw_var is None:
            self._pred_kw_var = tk.StringVar(value="")
            self._pred_lot_var = tk.StringVar(value=_ALL_LOTS_LABEL)
            self._pred_status_var = tk.StringVar(value="")
            self._pred_size_var = tk.StringVar(value="50")
        return self

    def _known_lots(self):
        """当前应列出的彩种（固定 7 彩种 + 数据里出现过的）。"""
        return known_lots(getattr(self, "preds", None))

    def _pred_query_params(self):
        """把筛选控件状态收成统一层认得的入参字典（键名与 HTTP query 一致）。"""
        self._ensure_pred_query_vars()

        def _v(var):
            try:
                return (var.get() or "").strip()
            except Exception:
                return ""

        lot = _v(self._pred_lot_var)
        if lot == _ALL_LOTS_LABEL:      # 「全部彩种」→ 查询层认的空串
            lot = ""
        return {
            "q": _v(self._pred_kw_var),
            "lot": lot,
            "status": _v(self._pred_status_var),
            # JS-20261105-01：列表显示列是「开奖日期」(draw_date)，排序轴须与之
            # 对齐，否则显示列读起来颠倒、跨彩种串在一起。默认按开奖日期降序、
            # 待开奖置顶（draw 排序键在 utils/list_query._draw_sort_key）。
            "sort": "draw",
            "order": "desc",
            "page": self._pred_page,
            "limit": _v(self._pred_size_var) or "50",
        }

    def _query_pred_page(self):
        """走统一查询层取当前页。

        返回 (rows, total, pages, empty_reason, error)。
        **失败不静默降级为空列表** —— 必须回传 error 让 UI 显示错误态。
        """
        try:
            from utils.list_query import parse_query, apply_query
            from server.handlers.prediction import (LOTTERY_SEARCH_FIELDS,
                                                    LOTTERY_NUMBER_FIELDS)
        except Exception as e:
            logger.error("预测列表查询层导入失败: %s", e)
            return [], 0, 1, "", "查询组件加载失败：%s" % e
        try:
            spec = parse_query(self._pred_query_params())
            rows, total, pages = apply_query(self.preds, spec,
                                             LOTTERY_SEARCH_FIELDS,
                                             LOTTERY_NUMBER_FIELDS)
            # 末页记录被删后 page 会越界：paginate 内部夹取，这里同步回状态
            if spec.page > pages:
                spec.page = pages
                rows, total, pages = apply_query(self.preds, spec,
                                                 LOTTERY_SEARCH_FIELDS,
                                                 LOTTERY_NUMBER_FIELDS)
            self._pred_page = spec.page
            self._pred_pages = pages
            reason = "" if rows else ("no_data" if spec.is_empty()
                                      else "no_match")
            return rows, total, pages, reason, ""
        except Exception as e:
            logger.error("预测列表查询失败: %s", e)
            return [], 0, 1, "", "查询失败：%s" % e

    def _build_pred_filter_bar(self, parent):
        """顶部筛选栏：关键词 / 彩种 / 状态 / 每页条数 / 查询 / 清空。"""
        T = ModernTheme
        self._ensure_pred_query_vars()
        bar = tk.Frame(parent, bg=T.BG_DEEP)
        bar.pack(fill=tk.X, pady=(0, 2))

        def _lbl(text):
            tk.Label(bar, text=text, bg=T.BG_DEEP, fg=T.TEXT_MUTED,
                     font=("Microsoft YaHei UI", 9)).pack(side=tk.LEFT,
                                                          padx=(8, 2))

        def _combo(var, values, width):
            cb = ttk.Combobox(bar, textvariable=var, values=values, width=width,
                              state="readonly")
            cb.pack(side=tk.LEFT, padx=2)
            return cb

        def _btn(text, cmd):
            tk.Button(bar, text=text, font=(T.FONT_FAMILY, 9),
                      fg=T.TEXT_SECONDARY, bg=T.BG_HOVER,
                      activebackground=T.BG_ACTIVE, bd=0, padx=10, pady=2,
                      cursor='hand2', command=cmd).pack(side=tk.LEFT, padx=2)

        _lbl("关键词")
        ent = tk.Entry(bar, textvariable=self._pred_kw_var, width=16,
                       bg=T.BG_CARD, fg=T.TEXT_PRIMARY,
                       insertbackground=T.TEXT_PRIMARY, relief=tk.FLAT)
        ent.pack(side=tk.LEFT, padx=2)
        ent.bind("<Return>", lambda _e: self._on_pred_query())

        _lbl("彩种")
        # JS-20261209-14：选项来自统一函数（含七星彩），默认「全部彩种」，
        # 不再是空白框——用户一眼知道这里能选彩种。
        self._pred_lot_combo = _combo(
            self._pred_lot_var, [_ALL_LOTS_LABEL] + self._known_lots(), 10)
        # JS-20261209-16：下拉一选就生效——表头菜单是即时筛选，顶部下拉却要
        # 再点「查询」，同一件事两种脾气，用户会以为下拉没反应。
        self._pred_lot_combo.bind("<<ComboboxSelected>>",
                                  lambda _e: self._on_pred_query())

        _lbl("状态")
        status_combo = _combo(self._pred_status_var,
                              ["", "中奖", "待复盘", "已复盘", "命中", "未中"], 8)
        status_combo.bind("<<ComboboxSelected>>",
                          lambda _e: self._on_pred_query())
        self._pred_status_combo = status_combo

        _lbl("每页")
        size_combo = _combo(self._pred_size_var, ["20", "50", "100", "200"], 5)
        size_combo.bind("<<ComboboxSelected>>",
                        lambda _e: self._on_pred_query())
        self._pred_size_combo = size_combo

        _btn("查询", self._on_pred_query)
        _btn("清空", self._on_pred_reset)
        # JS-20261203-27：一键「只看中奖」。用户反馈在 5100 条里翻中奖记录太耗时；
        # 而状态下拉里的"中奖"默认是空值、框里空白，不点开根本看不出有这一项
        # （用户重启后仍问"哪里有"）。做成显式按钮，一眼可见、一键切换。
        self._pred_only_win_btn = _btn("只看中奖", self._pred_toggle_only_win)

        # JS-20261201-06：筛选控件只占左边一小段，右边一整片空着（2048 宽下
        # 约 1700px）。这里放真实筛选结果统计——共几条/第几页/已复盘多少，
        # 数据来自 refresh_pred_panel 已有的 total/pages，不另算、不编造。
        # 用户一眼看到"筛出多少"，不用去翻页栏数。
        self._pred_result_label = tk.Label(
            bar, text="共 — 条", bg=T.BG_DEEP, fg=T.TEXT_MUTED,
            font=(T.FONT_FAMILY, 9), anchor='e')
        self._pred_result_label.pack(side=tk.RIGHT, padx=(8, 12))

    def _build_pred_pager(self, parent):
        """底部翻页栏：首页 / 上一页 / 页码 / 下一页 / 末页。"""
        T = ModernTheme
        bar = tk.Frame(parent, bg=T.BG_DEEP)
        bar.pack(side=tk.BOTTOM, fill=tk.X, pady=(2, 0))

        def _btn(text, cmd):
            b = tk.Button(bar, text=text, font=(T.FONT_FAMILY, 9),
                          fg=T.TEXT_SECONDARY, bg=T.BG_HOVER,
                          activebackground=T.BG_ACTIVE, bd=0, padx=8,
                          pady=2, cursor='hand2', command=cmd)
            b.pack(side=tk.LEFT, padx=2)
            return b

        _btn("首页", self._pred_first_page)
        _btn("上一页", self._pred_prev_page)

        self._pred_page_label = tk.Label(
            bar, text="-", bg=T.BG_DEEP, fg=T.TEXT_MUTED,
            font=("Microsoft YaHei UI", 9), width=34, anchor="w")
        self._pred_page_label.pack(side=tk.LEFT, padx=6)

        _btn("下一页", self._pred_next_page)
        _btn("末页", self._pred_last_page)
        # JS-20261203-28：表格放大。窗口客户区（1082）已被 12 行表格 + 底部三栏占满，
        # 再强行加行会把日志压坏；只能"收起底部换高度"。用户看 204 条中奖记录时
        # 12 行一页要滚三次，点一下就能一次看 26 行。
        self._table_expand_btn = _btn("⤢ 放大表格", self._toggle_table_expand)

    # ---- 筛选 / 翻页动作：条件变化才回第 1 页，翻页不改条件 ----
    def _on_pred_query(self):
        self._pred_page = 1
        self.refresh_pred_panel()

    def _pred_toggle_only_win(self):
        """一键只看中奖（再点一次取消）。JS-20261203-27。"""
        self._ensure_pred_query_vars()
        on = (self._pred_status_var.get() or "").strip() == "中奖"
        self._pred_status_var.set("" if on else "中奖")
        self._pred_page = 1
        self.refresh_pred_panel()

    def _toggle_table_expand(self):
        """一键放大表格（整块底部让位 + 避撞栏收起），再点恢复。

        JS-20261209-08：旧实现写死 tree.height=26 且只 pack_forget 日志列，
        在「可拖拽分隔条」布局下会打架（日志藏了、开奖/对奖还占着，表格高度也不受控）。
        现在统一走 PanedWindow：放大=移走底部整栏 + 收起避撞栏；恢复=按原状态放回。
        """
        big = not getattr(self, "_table_big", False)
        try:
            if big:
                self._table_big_prev = {
                    "bottom": str(self._bottom_frame) in tuple(self._main_paned.panes()),
                    "crowd": bool(getattr(self, "_crowd_bar", None)
                                  and self._crowd_bar.winfo_ismapped()),
                }
                if self._table_big_prev["bottom"]:
                    self._main_paned.forget(self._bottom_frame)
                if self._table_big_prev["crowd"]:
                    self._crowd_bar.grid_remove()
                self._table_big = True
                b = getattr(self, "_table_expand_btn", None)
                if b is not None:
                    b.configure(text="⤡ 恢复表格")
                self.log("已放大表格（底部与避撞栏收起）；再点「恢复表格」回来")
            else:
                prev = getattr(self, "_table_big_prev", {}) or {}
                if prev.get("bottom") and \
                        str(self._bottom_frame) not in tuple(self._main_paned.panes()):
                    self._main_paned.add(self._bottom_frame, weight=2)
                if prev.get("crowd") and getattr(self, "_crowd_bar", None) is not None:
                    self._crowd_bar.grid()
                self._table_big = False
                b = getattr(self, "_table_expand_btn", None)
                if b is not None:
                    b.configure(text="⤢ 放大表格")
                self.log("表格已恢复（底部与避撞栏按原状态放回）")
        except Exception as e:
            logger.warning("[放大表格] 切换失败(不影响使用): %s", e)

    def _update_only_win_btn(self):
        """按钮文字随筛选状态变化，用户能看出"现在是不是只看中奖"。"""
        b = getattr(self, "_pred_only_win_btn", None)
        if b is None:
            return
        try:
            on = (self._pred_status_var.get() or "").strip() == "中奖"
            b.configure(text="★ 只看中奖（点击取消）" if on else "只看中奖")
        except Exception as e:
            logger.debug("[GUI] 更新只看中奖按钮失败: %s", e)

    def _on_pred_reset(self):
        self._ensure_pred_query_vars()
        self._pred_kw_var.set("")
        # JS-20261209-14：「清空」要把彩种恢复成「全部彩种」，不能塞空串——
        # 只读下拉里空串不在选项内，会显示成空白框，用户以为筛选坏了。
        self._pred_lot_var.set(_ALL_LOTS_LABEL)
        self._pred_status_var.set("")
        self._pred_size_var.set("50")
        self._pred_page = 1
        self.refresh_pred_panel()

    def _pred_first_page(self):
        self._pred_page = 1
        self.refresh_pred_panel()

    def _pred_prev_page(self):
        self._pred_page = max(1, self._pred_page - 1)
        self.refresh_pred_panel()

    def _pred_next_page(self):
        self._pred_page = self._pred_page + 1
        self.refresh_pred_panel()

    def _pred_last_page(self):
        self._pred_page = 10 ** 6  # 由 paginate 内部夹取到末页
        self.refresh_pred_panel()

    def _update_pred_pager_label(self, total, pages, empty_reason, error):
        """空态三分支（S-08）：加载失败 / 筛选无结果 / 真的没有数据。

        三者处置完全不同，绝不能统一显示「暂无数据」。
        """
        if not hasattr(self, '_pred_page_label'):
            return
        if error:
            text = "加载失败：%s" % error
        elif empty_reason == "no_match":
            text = "全量 %d 条中没有符合当前条件的记录（可点「清空」放宽）" % len(self.preds)
        elif empty_reason == "no_data":
            text = "还没有预测记录，先去生成一期"
        else:
            text = "第 %d/%d 页 · 共 %d 条" % (self._pred_page, pages, total)
        self._pred_page_label.config(text=text)

    def refresh_pred_panel(self):
        """刷新预测面板：经统一查询层筛选/排序/分页后，**只渲染当前页**。

        JS-20261015-04：此前是 `for p in self.preds` 一次性全量 insert Treeview，
        3636 条时卡顿，且随数据增长持续恶化。现每页只插 page_size 条。
        `self.preds` **仍保持全量语义**（复盘统计、导出依赖它），不被分页改写。
        """
        if not hasattr(self, 'tree'):
            return
        # JS-20261209-14：彩种选项随数据更新（新彩种自动出现，七星彩始终在）
        # JS-20261209-16：避撞栏「只看」也要跟着更新，并让表头显示当前筛选，
        # 否则表格被筛过也看不出来（顶部下拉可能已滚出视野）。
        vals = [_ALL_LOTS_LABEL] + self._known_lots()
        for name in ("_pred_lot_combo", "_crowd_lot_combo"):
            combo = getattr(self, name, None)
            if combo is None:
                continue
            try:
                if list(combo.cget("values")) != vals:
                    combo.configure(values=vals)
            except Exception as e:
                logger.debug("[彩种筛选] 更新 %s 选项失败: %s", name, e)
        self._update_lot_heading()
        T = ModernTheme
        # JS-20261127-03 按 data-dense 实践：交替行靠背景深浅（走主题常量），
        # 不用彩色字铺满整行——整行彩色字在密集表格里是噪音，眼睛抓不住重点。
        self.tree.tag_configure('odd', background=T.DEEP)      # 奇数行：深海墨蓝
        self.tree.tag_configure('even', background=T.BG_CARD)  # 偶数行：深蓝灰
        # 状态/风险不再改整行前景色，改为在单元格文字里用符号+文字表达（见下方 _crowd_text）
        # 只保留一个"高亮行"标签给选中/异常，避免多 tag 抢 foreground 造成乱色。
        self.tree.tag_configure('crowd_high', background=T.COPPER_SOFT)  # 高风险行：赤铜淡底
        self.tree.tag_configure('crowd_mid', background=T.GOLD_SOFT)     # 中风险行：金色淡底
        # JS-20261130-12：中官方奖级（prize_tier 非空）的行整行金字。
        # 只动 foreground，与 crowd 系列的 background 各占一个维度，可叠加不抢色。
        self.tree.tag_configure('win', foreground=T.GOLD)
        # 清空表格
        for item in self.tree.get_children():
            self.tree.delete(item)
        # 填充数据（列顺序：期号/彩种/号码/类型/方案/SQI/命中/覆盖度/状态/日期）
        # 走统一查询层：筛选 → 排序 → 分页，只拿当前页
        rows, total, pages, empty_reason, error = self._query_pred_page()
        # JS-20261201-06：筛选结果统计填进筛选栏右侧空白（原来一整段浪费）
        res_lbl = getattr(self, "_pred_result_label", None)
        if res_lbl is not None:
            res_lbl.configure(text=("共 %d 条 · 第 %d/%d 页%s"
                                    % (total, self._pred_page, max(1, pages),
                                       " · 查询失败" if error else "")))

        for idx, p in enumerate(rows):
            period = str(p.get("period", ""))
            lot = str(p.get("lot", ""))
            nums = display_lot_nums(lot, p.get("nums", ""))
            ptype = str(p.get("type", ""))
            scheme = str(p.get("scheme", ""))
            sqi = str(p.get("confidence", "-"))
            hits = p.get("hits", "")
            hits_str = str(hits) if hits != "" else "-"
            matched = matched_text(p)  # JS-20261130-12：命中的具体号码
            # JS-20261201-04：覆盖度与中号同源（现算按位/交集），不再读历史
            # coverage 集合交集值——否则「33%但中号-」自相矛盾。
            coverage = coverage_display(p)
            cov_str = f"{coverage*100:.0f}%" if coverage is not None else "-"
            reviewed = p.get("reviewed", False)
            # 状态纯文字，不铺整行彩色——密集表格里颜色要留给真正的高风险行
            status = "已复盘" if reviewed else "待复盘"
            # JS-20261006-01：显示真实开奖日期（而非生成时间）
            date = _fmt_draw_date(p)
            row_tag = 'odd' if idx % 2 == 0 else 'even'
            crowd = _crowd_text(p)
            prize = _prize_text(p)
            tags = [row_tag]
            # JS-20261130-12：中官方奖级的行整行金字，一眼扫到中奖记录
            if p.get("prize_tier"):
                tags.append('win')
            # 高风险行用赤铜淡底提示；中风险金色淡底；低风险不额外着色（保持干净）
            if crowd == "高":
                tags.append('crowd_high')
            elif crowd == "中":
                tags.append('crowd_mid')
            self.tree.insert("", tk.END,
                             values=(period, lot, nums, ptype, scheme, sqi,
                                     hits_str, matched, cov_str, status, date,
                                     crowd, prize),
                             tags=tuple(tags))
        # JS-20261128-06：表格交给 grid weight 拉伸填满，不再写死行数上限——
        # 50条数据本来就把空间填得满，锁11行反而在下方露出空档。
        # 更新命中率统计
        self._update_hit_stats()
        self._update_pred_pager_label(total, pages, empty_reason, error)
        # JS-20261203-26：翻页/查询后把表格滚回第一行。用户反馈"点下一页不会自己
        # 跳到首行，还要手动往上滚"——清空重填后 Treeview 的滚动位置会残留。
        try:
            kids = self.tree.get_children()
            if kids:
                self.tree.see(kids[0])
            self.tree.yview_moveto(0)
        except Exception as e:
            logger.debug("[GUI] 表格回滚首行失败: %s", e)
        self._update_only_win_btn()

    def _update_hit_stats(self):
        """计算并显示命中率统计（统计逻辑见 build_hit_stats_text，纯函数可测）。"""
        if not hasattr(self, '_stats_label'):
            return
        reviewed = [p for p in self.preds if p.get("reviewed")]
        # JS-20261123-05：真实中奖率已在主统计首行，第二行不再重复，留空。
        self._stats_label.config(text=build_hit_stats_text(reviewed))

    # ------------------------------------------------------------------
    # JS-20261203-55：参考池管理已退役（只写不读的 67 条旧数据）。
    # 选号档案改用 predictions.json——自动生成、带开奖号与命中数。
    # ------------------------------------------------------------------
    # 引擎设置管理
    # ------------------------------------------------------------------
    def load_settings(self):
        """加载引擎设置（从ENGINE_SET文件，数据读取用薄委托，tk变量同步留在GUI层）"""
        try:
            settings = _load_settings_data(self.ENGINE_LIST)
            if isinstance(settings, dict):
                for eng in self.ENGINE_LIST:
                    if eng in settings:
                        val = bool(settings[eng])
                        self.tc[eng].set(val)
                        self.engine_states[eng] = val
                if "max_budget" in settings:
                    self.max_budget = int(settings["max_budget"])
                    self.budget_entry_var.set(str(self.max_budget))
                if "hot_window" in settings:
                    self.hot_window = int(settings["hot_window"])
                if "vote" in settings:
                    self.vote_var.set(bool(settings["vote"]))
                if "debug_mode" in settings:
                    self.debug_mode.set(bool(settings["debug_mode"]))
        except Exception as e:
            self.log(f"加载设置失败: {e}", "WARNING")

    def save_settings(self):
        """保存引擎设置（到ENGINE_SET文件，数据写入用薄委托，tk变量读取留在GUI层）"""
        try:
            engine_states = {}
            for eng in self.ENGINE_LIST:
                val = self.tc[eng].get()
                engine_states[eng] = val
                self.engine_states[eng] = val
            _save_settings_data(engine_states, self.ENGINE_LIST, self.max_budget,
                                self.hot_window, self.vote_var.get(), self.debug_mode.get())
            self.log("引擎设置已保存")
        except Exception as e:
            self.log(f"保存设置失败: {e}", "ERROR")

    # ------------------------------------------------------------------
    # 预测数据加载/保存
    # ------------------------------------------------------------------
    def load_preds(self):
        """从PRED_CACHE加载预测（薄委托）"""
        self.preds = _load_preds_data()

    def save_preds(self):
        """保存预测到PRED_CACHE（薄委托）"""
        _save_preds_data(self.preds)

    # ------------------------------------------------------------------
    # UI构建
    # ------------------------------------------------------------------
    def build_ui(self):
        """构建完整UI界面（子方法调度）

        布局结构：
          顶部: logo + 标题 + 状态 + 时间
          控制栏: 彩种选择 + 期号 + 方案 + 引擎开关 + 预算 + 主题按钮
          操作按钮区: 生成预测、抓取数据、导入数据、热度统计、走势图、足彩、保存、清空日志
          预测表格Treeview
          底部日志区 + 公告栏
        """
        self._action_btns = []
        self._scheme_compare_data = {}
        self._build_styles()
        self._build_header()
        self._build_control_bar()
        self._build_engine_switches()
        self._build_action_buttons()
        # JS-20261130-04：顶部三行右侧空白 → 今日概览卡（真实数据，不摆设）
        self._build_overview_panel()
        # JS-20261209-08：主表格与底部改成可拖拽分隔条（用户要"放大看表格"）。
        # 默认表格权重 3、底部 2；拖动分隔条即可把表格拉大，也可用按钮整块收起。
        self._main_paned = ttk.PanedWindow(self.root, orient=tk.VERTICAL)
        self._main_paned.pack(fill=tk.BOTH, expand=True, padx=8, pady=(0, 4))
        self._build_table()
        self._build_log_area()
        # 启动后自动加载公告栏最新开奖（不依赖手动抓取）
        self.root.after(300, self._refresh_notice_from_data)
        # JS-20261128-01：今日附赠避撞号"打开就有"，不再等用户先点一次今日预测。
        # 纯本地组号、不联网、不写 predictions.json；慢一拍做，不拖慢窗口出现。
        self.root.after(300, self._refresh_period_hint)   # JS-20261203-11：期号自动填
        self.root.after(500, self._auto_fill_today_crowd)
        # JS-20261202-01：历史摘要打开就有（历史库里真实核对结果）
        self.root.after(700, self._refresh_crowd_history_summary)
        self.root.after(750, self._refresh_log_data_summary)
        self.root.after(800, self._refresh_budget_reality)
        # JS-20261203-05：大脑学习状态打开就有（真实复盘次数，不摆设）
        self.root.after(850, self._refresh_brain_status)
        # JS-20261205-19：启动即检查开奖数据是否停更——此前数据停更 24h 无人知，
        # 用户只能靠自己发现"怎么没自动复盘"。这里开机自检，停更就在日志+弹窗提示。
        self.root.after(1200, self._check_lottery_staleness_on_start)
        # JS-20261201-03：定时自动刷新。首次延迟 60 秒跑（错开上面几件启动事），
        # 之后每 60 秒检查数据指纹，变了才重绘主表格/开奖速览/避撞面板。
        self._last_data_fingerprint = self._data_fingerprint()
        self.root.after(60000, self._auto_refresh_all)
        # JS-20261216-02：每晚 19:30 仍未见今日预测 → 自动补点（规则在 utils/auto_today.py）
        self.root.after(5000, self._auto_today_tick)

    def _check_lottery_staleness_on_start(self):
        """启动自检：开奖数据是否停更（JS-20261205-19）。

        现实教训：福彩3D/七乐彩/七星彩/快乐8 曾停更 24h+，系统零告警，
        用户看到"复盘不动"却不知是数据没到。这里开机查一次：
          - 停更 ≥3 个彩种 → 弹窗提醒（HIGH）；
          - 停更 1-2 个 → 只写日志，不打扰；
          - 全新鲜 → 静默。
        只读，不自动抓取（抓取由调度器负责，此处只报事实）。
        """
        try:
            if _PROJECT_DIR not in sys.path:
                sys.path.insert(0, _PROJECT_DIR)
            from tools.proactive_audit import check_lottery_data_freshness
            lvl, now, _act = check_lottery_data_freshness()
            if lvl in ("WARN", "HIGH"):
                self.log("[启动自检] 开奖数据提醒：%s" % now)
            if lvl == "HIGH":
                messagebox.showwarning(
                    "开奖数据可能停更",
                    "%s\n\n这会导致复盘跳过、预测用旧数据。\n"
                    "可先点「抓取数据」补充，或点「模型看板」看详情。" % now)
        except Exception as e:
            # 自检失败不打扰用户，但必须留痕（不静默）
            self.log("[启动自检] 数据新鲜度检查失败：%s" % e)

    def _build_overview_panel(self):
        """顶部按钮区右侧的「今日概览」——JS-20261130-04 治空白。

        用户截图圈红：控制栏/按钮区右半屏空着。这里放 4 张真实数据卡：
        今日开奖彩种 / 最新开奖期 / 数据新鲜度 / 复盘进度，全部来自本地真源，
        不编数字、不做假状态。每秒轻量刷新（只改文字不重建控件）。
        """
        T = ModernTheme
        host = getattr(self, "_overview_host", None)
        if host is None:
            return
        self._overview_labels = {}
        # JS-20261201-06：卡片分布在整个 host 宽度（host 已 expand 填满按钮行
        # 剩余空间），用 grid 均匀分布，不再挤在最左/最右留一大段空。
        strip = tk.Frame(host, bg=T.BG_DEEP)
        strip.pack(fill=tk.BOTH, expand=True)
        cards = [
            ("今日开奖", "overview_lots"),
            ("最新期号", "overview_period"),
            ("数据新鲜度", "overview_fresh"),
            ("复盘进度", "overview_review"),
            # JS-20261203-53：规则红利（奖池上浮/派奖门槛）——官方文档里的
            # "信息差"，点卡片看今日各彩种的详细红利。
            ("规则红利", "overview_bonus"),
        ]
        for title, key in cards:
            card = tk.Frame(strip, bg=T.BG_CARD, padx=8, pady=2)
            card.pack(side=tk.LEFT, padx=6, ipadx=10, expand=True, fill=tk.Y)
            tk.Label(card, text=title, font=(T.FONT_FAMILY, 8),
                     fg=T.TEXT_MUTED, bg=T.BG_CARD).pack(anchor='w')
            lbl = tk.Label(card, text="…", font=(T.FONT_FAMILY, 10, 'bold'),
                           fg=T.GOLD, bg=T.BG_CARD, anchor='w', cursor='hand2')
            lbl.pack(anchor='w')
            # JS-20261130-05（1+1≥2）：卡片不是摆设——点卡即执行对应动作
            if key == "overview_fresh":
                lbl.bind('<Button-1>', lambda e: self.fetch_all())
            elif key == "overview_review":
                lbl.bind('<Button-1>', lambda e: self.review())
            elif key == "overview_lots":
                lbl.bind('<Button-1>', lambda e: self.today())
            elif key == "overview_bonus":
                lbl.bind('<Button-1>', lambda e: self._show_bonus_popup())
            self._overview_labels[key] = lbl
        tk.Button(strip, text="刷新", font=(T.FONT_FAMILY, 8),
                  fg=T.TEXT_MUTED, bg=T.BG_HOVER, bd=0, padx=6, cursor='hand2',
                  command=self._refresh_overview).pack(side=tk.RIGHT, padx=6)
        self._refresh_overview()

    def _refresh_overview(self):
        """刷新概览卡（真实数据；异常时逐卡降级，不编造、不连累其它卡）。"""
        labels = getattr(self, "_overview_labels", None)
        if not labels or not all(w.winfo_exists() for w in labels.values()):
            return
        # JS-20261201-03：本函数此前漏了 T=ModernTheme，走到数据新鲜度分支
        # 用 T.COPPER/T.GOLD 时必抛 NameError → except 把四张卡全打成"…"，
        # 用户看到"卡片没用"。补上后正常显示真实值；except 也改为逐卡降级+留痕。
        T = ModernTheme
        try:
            from models.lottery_data import Data
            lots = get_today_lots()
            labels["overview_lots"].config(text="%d 个彩种" % len(lots))
            # 最新期号：取今日开奖彩种里最新一期的期号
            latest = ""
            for lot in lots:
                arr = Data.load(lot) or []
                if arr:
                    latest = fmt_period(lot, arr[-1].get("period", ""))
                    break
            labels["overview_period"].config(text=latest or "暂无")
            # 数据新鲜度：最旧的一个今日彩种距现在多少分钟
            fresh = []  # [(彩种名, 分钟数)] —— 成对记录，避免索引错位取错彩种
            for lot in lots:
                m = Data.freshness_minutes(lot)
                if m is not None:
                    fresh.append((lot, m))
            if fresh:
                worst_lot, worst = max(fresh, key=lambda x: x[1])
                # JS-20261212-01：界面不再自己写死"2天就标红"，改用与后台出号
                # 同一把尺子——freshness_text() 按各彩种开奖日程(suggest_fresh_threshold)
                # 判断。大乐透周一三六开奖、隔2天正常，不会再误报"建议抓取"。
                from models.lottery_data import freshness_text
                txt, level = freshness_text(worst_lot, worst)
                _fresh_color = {"stale": T.COPPER, "normal": T.TEXT_SECONDARY,
                                "fresh": T.JADE, "none": T.TEXT_MUTED}.get(level, T.TEXT_SECONDARY)
                labels["overview_fresh"].config(text=txt, fg=_fresh_color)
            else:
                labels["overview_fresh"].config(text="暂无", fg=T.TEXT_MUTED)
            # 复盘进度
            reviewed = sum(1 for p in self.preds if isinstance(p, dict) and p.get("reviewed"))
            labels["overview_review"].config(text="%d 条已复盘" % reviewed)
            # 规则红利：扫今日开奖彩种，有几个触发上浮/派奖就显示几个。
            # JS-20261203-53：这是官方文档里的信息差，查到就显式告诉用户，
            # 不再让用户自己去翻公告（用户批评过"信息片面"）。
            from gui.rule_bonus import scan_bonuses
            bonuses = scan_bonuses(Data.load, lots)
            hits = [b for b in bonuses if b["has_high"]]
            blabel = labels.get("overview_bonus")
            if blabel is not None:
                if hits:
                    blabel.config(text="%d 项待领" % len(hits), fg=T.JADE)
                else:
                    blabel.config(text="暂无红利", fg=T.TEXT_MUTED)
                self._bonus_cache = bonuses
        except Exception as e:
            # 逐卡降级：只把拿不到数据的卡显示"—"，已成功刷新的卡保留真值。
            # 绝不静默——留 WARNING，否则用户又会看到"全是省略号却没人知道为什么"。
            logger.warning("[概览卡] 刷新失败(逐卡降级): %s", e)
            for key, lbl in labels.items():
                if lbl.cget("text") in ("", "…"):
                    lbl.config(text="—")
        self.root.after(60000, self._refresh_overview)

    # JS-20261201-03 定时自动刷新：窗口开着一整天，数据更新后界面要跟着变，
    # 不能只在启动时读一次（用户截图 08:33 看到的还是 07:07 启动时的数据）。
    AUTO_REFRESH_MS = 60000  # 每 60 秒检查一次；指纹没变就不重绘，避免无谓闪烁

    def _data_fingerprint(self):
        """数据指纹：预测库 + 避撞库 + 今日开奖数据文件的 mtime/size。

        只读文件元信息，不读内容——开销极小；任一变化说明有新数据落盘。
        """
        sig = []
        for p in (PRED_CACHE,):
            try:
                st = os.stat(p)
                sig.append((p, int(st.st_mtime), st.st_size))
            except Exception:
                sig.append((p, -1, -1))
        try:
            from utils.crowd_ticket_store import STORE as _crowd_store
            st = os.stat(_crowd_store)
            sig.append((_crowd_store, int(st.st_mtime), st.st_size))
        except Exception as e:
            logger.debug("[GUI] 撞号库指纹不可用（不影响主刷新）: %s", e)
        try:
            from models.lottery_data import Data
            from datetime import datetime as _dt
            today = _dt.now().strftime("%Y-%m-%d")
            for lot in (get_today_lots() or []):
                arr = Data.load(lot) or []
                if arr:
                    last = arr[-1]
                    sig.append((lot, str(last.get("period", "")),
                                str(last.get("time", ""))))
        except Exception as e:
            logger.warning("[数据指纹] 开奖数据读取失败(降级不计入指纹): %s", e)
        return tuple(sig)

    def _auto_refresh_all(self):
        """定时重读数据并刷新主表格/开奖速览/避撞面板/公告。

        只在数据指纹变化时重绘；避撞面板从独立库读今天已生成的记录，
        **绝不重新生成号码**（重生成会污染避撞库、改变基准期）。
        刷新走当前筛选/排序/分页参数，保留用户正在看的页，不打断操作。
        """
        try:
            fp = self._data_fingerprint()
            if getattr(self, "_last_data_fingerprint", None) == fp:
                return  # 数据没变，什么都不做
            self._last_data_fingerprint = fp
            preds = _load_preds_data()
            changed = (len(preds) != len(getattr(self, "preds", []))) or (preds != getattr(self, "preds", []))
            self.preds = preds
            if changed:
                self.refresh_pred_panel()
            if hasattr(self, "draw_tree"):
                self._refresh_draw_overview()
            self._refresh_crowd_from_store()
            if hasattr(self, "_crowd_detail"):
                self._refresh_notice_from_data()
            self._refresh_crowd_history_summary()  # JS-20261202-01：历史摘要跟随数据变
            self._refresh_brain_status()           # JS-20261203-05：大脑学习状态跟随复盘变
            self._refresh_log_data_summary()
            if changed:
                self.log("数据已自动更新（%d条预测），界面已刷新"
                         % len(preds))
        except Exception as e:
            # 自动刷新失败只留痕，绝不拖垮窗口；下一轮 fingerprint 仍会重试
            logger.warning("[自动刷新] 失败(下一轮重试): %s", e)
        finally:
            try:
                self.root.after(self.AUTO_REFRESH_MS, self._auto_refresh_all)
            except Exception as e:
                # 窗口已关闭时 after 自然停止，属预期路径，记 debug 以便排查
                logger.debug("[GUI] 自动刷新重排失败（窗口可能已关闭）: %s", e)

    def _refresh_crowd_from_store(self):
        """从避撞独立库读今天的记录，转成面板 rows 格式渲染（不重新生成）。"""
        try:
            from utils.crowd_ticket_store import load_tickets
            from datetime import datetime as _dt
            today = _dt.now().strftime("%Y-%m-%d")
            rows = []
            for t in (load_tickets() or []):
                if str(t.get("date", "")) != today:
                    continue
                rows.append({
                    "彩种": t.get("lot", ""),
                    "号码": t.get("nums", ""),
                    "风险": t.get("risk", "-"),
                    "报告": {"提示": []},  # 库里只存 shape，理由从风险兜底
                })
            self._render_crowd_bar(rows)
        except Exception as e:
            logger.warning("[避撞面板] 自动刷新失败(降级保留旧内容): %s", e)

    def _auto_fill_today_crowd(self):
        """窗口打开后自动填今日附赠避撞单注（用户不用先点任何按钮）。

        JS-20261130-02：生成时把号码 + 当时最新开奖期存进独立避撞单注库，
        日后开奖才能核对"中不中"；绝不写 predictions.json（铁律）。
        """
        try:
            from datetime import datetime as _dt
            from models.lottery_data import Data
            from utils.crowd_ticket_store import add_tickets
            lots = get_today_lots()
            rows = build_today_crowd_rows(lots)
            # 基准期 = 生成时本地已有的最新开奖期，只认比它更新的期开奖
            base = {}
            for lot in lots:
                arr = Data.load(lot) or []
                if arr:
                    base[lot] = arr[-1].get("period", "")
            add_tickets(rows, base, _dt.now().strftime("%Y-%m-%d"))
            self._render_crowd_bar(rows)
            self.log("今日附赠避撞单注已生成（%s，可核对中不中，不提高中奖率）"
                     % _dt.now().strftime("%H:%M"))
        except Exception as e:
            # 自动填充失败不能拖垮窗口，如实记日志
            self.log("今日附赠避撞单注自动填充失败：%s" % str(e)[:120], "WARNING")

    # ------------------------------------------------------------------
    # UI子方法（全部留在类内，零风险结构优化）
    # ------------------------------------------------------------------
    def _build_styles(self):
        """ttk 样式配置（JS-20261127-03 按开源 data-dense 实践重做）

        原则（来自 simple-table-design-system / data-dense-design）：
          · 标签用无衬线、数字用等宽——号码/期号纵向必须对齐；
          · 行高 32、正文 11px，比原来 26/10 更透气，长时间看不累；
          · 层次靠 1px 边框和背景深浅，不靠一堆彩色；
          · 选中态统一冰水蓝半透明，不刺眼。
        """
        T = ModernTheme
        style = ttk.Style()
        try:
            style.theme_use('clam')
        except Exception as e:
            logger.warning("[样式] clam主题不可用(用默认主题): %s", e)
        # 数字/号码用等宽字体（找不到 Consolas 时退回系统默认，仍是等宽优先）
        mono = ("Consolas", "Courier New", "monospace")
        ui = (T.FONT_FAMILY, 11)
        style.configure("Treeview",
                        background=T.BG_CARD,
                        foreground=T.TEXT_PRIMARY,
                        fieldbackground=T.BG_CARD,
                        borderwidth=0,
                        rowheight=32,
                        font=(T.FONT_FAMILY, 11))
        style.configure("Treeview.Heading",
                        background=T.BG_ACTIVE,
                        foreground=T.GOLD,
                        font=(T.FONT_FAMILY, 11, 'bold'))
        style.map("Treeview",
                  background=[('selected', T.ICE_SOFT)],
                  foreground=[('selected', T.INK)])
        style.configure("TCombobox",
                        fieldbackground=T.BG_INPUT,
                        background=T.BG_INPUT,
                        foreground=T.TEXT_PRIMARY,
                        font=(T.FONT_FAMILY, 10))
        # 号码列专用等宽样式（tag 字体），供 refresh_pred_panel 里给号码/期号打标
        self._mono_font = (mono[0], 11)
        self._ui_font = ui

    def _build_header(self):
        """顶部标题栏"""
        T = ModernTheme
        header = tk.Frame(self.root, bg=T.BG_CARD, height=60)
        header.pack(fill=tk.X, padx=8, pady=(8, 4))
        header.pack_propagate(False)

        logo_label = tk.Label(header, text="TS", font=(T.FONT_FAMILY, 20, 'bold'),
                              fg=T.GOLD, bg=T.BG_CARD, width=3)
        logo_label.pack(side=tk.LEFT, padx=(16, 8))

        sep = tk.Frame(header, bg=T.MOSS, width=2, height=36)
        sep.pack(side=tk.LEFT, padx=4, pady=12)

        title_frame = tk.Frame(header, bg=T.BG_CARD)
        title_frame.pack(side=tk.LEFT, padx=8)
        tk.Label(title_frame, text="金水谣万物引擎", font=(T.FONT_FAMILY, 16, 'bold'),
                 fg=T.TEXT_PRIMARY, bg=T.BG_CARD).pack(anchor='w')
        tk.Label(title_frame, text=VERSION[:40] + "..." if len(VERSION) > 40 else VERSION,
                 font=(T.FONT_FAMILY, 8), fg=T.TEXT_MUTED, bg=T.BG_CARD).pack(anchor='w')

        right_frame = tk.Frame(header, bg=T.BG_CARD)
        right_frame.pack(side=tk.RIGHT, padx=16)

        self.status_label = tk.Label(right_frame, text="● 运行中", font=(T.FONT_FAMILY, 10),
                                     fg=T.JADE, bg=T.BG_CARD)
        self.status_label.pack(side=tk.LEFT, padx=8)

        self.time_label = tk.Label(right_frame, text="", font=(T.FONT_FAMILY, 11),
                                   fg=T.GOLD, bg=T.BG_CARD)
        self.time_label.pack(side=tk.RIGHT, padx=8)

        theme_btn = tk.Button(right_frame, text="主题", font=(T.FONT_FAMILY, 9),
                              fg=T.TEXT_PRIMARY, bg=T.BG_HOVER, activebackground=T.BG_ACTIVE,
                              bd=0, padx=12, pady=4, cursor='hand2',
                              command=self.toggle_theme)
        theme_btn.pack(side=tk.RIGHT, padx=4)
        self._action_btns.append(theme_btn)

    def _build_control_bar(self):
        """控制栏：彩种+期号+方案+预算+概率+投票+调试"""
        T = ModernTheme
        ctrl_frame = tk.Frame(self.root, bg=T.BG_DEEP)
        ctrl_frame.pack(fill=tk.X, padx=8, pady=4)

        row1 = tk.Frame(ctrl_frame, bg=T.BG_DEEP)
        row1.pack(fill=tk.X, pady=2)

        tk.Label(row1, text="彩种:", font=(T.FONT_FAMILY, 10),
                 fg=T.TEXT_SECONDARY, bg=T.BG_DEEP).pack(side=tk.LEFT, padx=(4, 2))
        lot_combo = ttk.Combobox(row1, textvariable=self.lot_var, values=LOT_ALL,
                                 width=10, state='readonly', font=(T.FONT_FAMILY, 10))
        lot_combo.pack(side=tk.LEFT, padx=2)
        # JS-20261203-01：换彩种→预算旁的概率提示跟着换（真源，不写死）
        # JS-20261203-11：换彩种→期号框自动填"下期期号"，用户一眼看到在预测哪期
        self.lot_var.trace_add('write', lambda *_: (self._refresh_budget_reality(),
                                                    self._refresh_period_hint()))
        self._action_btns.append(lot_combo)

        tk.Label(row1, text="期号:", font=(T.FONT_FAMILY, 10),
                 fg=T.TEXT_SECONDARY, bg=T.BG_DEEP).pack(side=tk.LEFT, padx=(12, 2))
        per_entry = tk.Entry(row1, textvariable=self.per_var, width=12,
                             font=(T.FONT_FAMILY, 10), bg=T.BG_INPUT, fg=T.TEXT_PRIMARY,
                             insertbackground=T.TEXT_PRIMARY, bd=0, relief='flat')
        per_entry.pack(side=tk.LEFT, padx=2)
        self._action_btns.append(per_entry)

        tk.Label(row1, text="方案:", font=(T.FONT_FAMILY, 10),
                 fg=T.TEXT_SECONDARY, bg=T.BG_DEEP).pack(side=tk.LEFT, padx=(12, 2))
        # JS-20261203-08：用户「现在没有智能融合的按钮了」——方案从输入框改回三个按钮，
        # 点一下即切换、当前方案高亮；scheme_var 仍是唯一真源（今日预测读它）。
        self._scheme_btns = {}
        for _text, _name in (("自动", "自动"), ("默认", "默认方案"),
                             ("融合", "智能融合"), ("参考", "参考方案")):
            _b = tk.Button(row1, text=_text, font=(T.FONT_FAMILY, 9), bd=0,
                           padx=8, pady=2, cursor='hand2',
                           command=lambda n=_name: self.scheme_var.set(n))
            _b.pack(side=tk.LEFT, padx=1)
            self._scheme_btns[_name] = _b
            self._action_btns.append(_b)
        # JS-20261203-07：用户「好像没有详细标注」——三套方案过去只是三个名字，
        # 界面上也没写差别。现在把每套的真实参数直接写在旁边，随输入实时更新。
        self._scheme_hint = tk.Label(
            row1, text="", font=(T.FONT_FAMILY, 8),
            fg=T.TEXT_MUTED, bg=T.BG_DEEP, anchor='w')
        self._scheme_hint.pack(side=tk.LEFT, padx=(2, 6))
        self.scheme_var.trace_add('write', lambda *a: self._update_scheme_hint())
        self._update_scheme_hint()

        tk.Label(row1, text="预算:", font=(T.FONT_FAMILY, 10),
                 fg=T.TEXT_SECONDARY, bg=T.BG_DEEP).pack(side=tk.LEFT, padx=(12, 2))
        budget_entry = tk.Entry(row1, textvariable=self.budget_entry_var, width=6,
                                font=(T.FONT_FAMILY, 10), bg=T.BG_INPUT, fg=T.TEXT_PRIMARY,
                                insertbackground=T.TEXT_PRIMARY, bd=0, relief='flat',
                                justify='center')
        budget_entry.pack(side=tk.LEFT, padx=2)
        budget_entry.bind('<Return>', lambda e: self._update_budget(self.budget_entry_var.get()))
        budget_entry.bind('<FocusOut>', lambda e: self._update_budget(self.budget_entry_var.get()))
        self._action_btns.append(budget_entry)

        tk.Label(row1, text=f"元 (上限{MAX_BUDGET_LIMIT})", font=(T.FONT_FAMILY, 9),
                 fg=T.TEXT_MUTED, bg=T.BG_DEEP).pack(side=tk.LEFT, padx=(2, 8))
        # JS-20261203-01：预算不再是干巴巴的限额——填完立刻显示能买多少注、
        # 头奖仍不中的概率（复用概率真源，不改选号逻辑）。视频3.4的数学事实。
        self._budget_prob_label = tk.Label(
            row1, text="", font=(T.FONT_FAMILY, 8),
            fg=T.TEXT_MUTED, bg=T.BG_DEEP, anchor='w')
        self._budget_prob_label.pack(side=tk.LEFT, padx=(2, 8))

        prob_btn = tk.Button(row1, text="概率", font=(T.FONT_FAMILY, 9),
                             fg=T.TEXT_PRIMARY, bg=T.BG_HOVER, activebackground=T.BG_ACTIVE,
                             bd=0, padx=10, pady=3, cursor='hand2',
                             command=self.show_prob)
        prob_btn.pack(side=tk.LEFT, padx=4)
        self._action_btns.append(prob_btn)

        vote_cb = tk.Checkbutton(row1, text="多引擎投票", font=(T.FONT_FAMILY, 9),
                                 variable=self.vote_var, bg=T.BG_DEEP,
                                 fg=T.TEXT_SECONDARY, selectcolor=T.BG_INPUT,
                                 activebackground=T.BG_DEEP, activeforeground=T.TEXT_PRIMARY,
                                 bd=0)
        vote_cb.pack(side=tk.LEFT, padx=8)
        self._action_btns.append(vote_cb)

        merge_cb = tk.Checkbutton(row1, text="合并单注(+2元)", font=(T.FONT_FAMILY, 9),
                                  variable=self.merge_var, bg=T.BG_DEEP,
                                  fg=T.TEXT_SECONDARY, selectcolor=T.BG_INPUT,
                                  activebackground=T.BG_DEEP, activeforeground=T.TEXT_PRIMARY,
                                  bd=0)
        merge_cb.pack(side=tk.LEFT, padx=8)
        self._action_btns.append(merge_cb)

        coverage_cb = tk.Checkbutton(row1, text="补位单注(+2元)", font=(T.FONT_FAMILY, 9),
                                     variable=self.coverage_var, bg=T.BG_DEEP,
                                     fg=T.TEXT_SECONDARY, selectcolor=T.BG_INPUT,
                                     activebackground=T.BG_DEEP, activeforeground=T.TEXT_PRIMARY,
                                     bd=0)
        coverage_cb.pack(side=tk.LEFT, padx=8)
        self._action_btns.append(coverage_cb)

        debug_cb = tk.Checkbutton(row1, text="调试", font=(T.FONT_FAMILY, 9),
                                  variable=self.debug_mode, bg=T.BG_DEEP,
                                  fg=T.TEXT_SECONDARY, selectcolor=T.BG_INPUT,
                                  activebackground=T.BG_DEEP, activeforeground=T.TEXT_PRIMARY,
                                  bd=0)
        debug_cb.pack(side=tk.LEFT, padx=4)
        self._action_btns.append(debug_cb)

    def _build_engine_switches(self):
        """引擎开关区——JS-20261130-06 抽屉化（Nielsen 渐进式披露）。

        14 个引擎开关属低频高级设置，普通用户用默认全开即可。按权威做法：
        高频操作永远可见、低频折叠一层、抽屉标题要能猜出内容+当前状态
        （「引擎开关 14/14 开启 ▼」）。默认收起，点标题展开/收起。
        """
        T = ModernTheme
        eng_frame = tk.Frame(self.root, bg=T.BG_CARD)
        eng_frame.pack(fill=tk.X, padx=8, pady=4)

        # JS-20261201-07：标题行改左右两栏——左边引擎开关、右边在线工具箱。
        # 原引擎标题 fill=X 但实际文字只占约250px，2048 宽下右边1700px全空
        # （用户反复指出的空间浪费）。工具箱标题放右侧空区，25个现成网页工具
        # 终于在桌面有个入口；两个抽屉互斥展开，绝不嵌套第二层。
        head_row = tk.Frame(eng_frame, bg=T.BG_CARD)
        head_row.pack(fill=tk.X)

        self._engine_drawer_open = False
        self._engine_head = tk.Label(
            head_row, text="", font=(T.FONT_FAMILY, 9, 'bold'),
            fg=T.COLOR_PRIMARY, bg=T.BG_CARD, cursor='hand2', anchor='w')
        self._engine_head.pack(side=tk.LEFT, padx=(8, 16), pady=4)
        self._engine_head.bind('<Button-1>', lambda e: self._toggle_engine_drawer())

        # 右侧：在线工具箱入口（网页现成25个工具，桌面此前一个都没接）
        from utils import web_tools as _wt
        self._webtools_drawer_open = False
        self._webtools_head = tk.Label(
            head_row, text="", font=(T.FONT_FAMILY, 9, 'bold'),
            fg=T.GOLD, bg=T.BG_CARD, cursor='hand2', anchor='w')
        self._webtools_head.pack(side=tk.RIGHT, padx=(16, 8), pady=4)
        self._webtools_head.bind('<Button-1>', lambda e: self._toggle_webtools_drawer())
        self._update_webtools_head()

        self._engine_inner = tk.Frame(eng_frame, bg=T.BG_CARD)
        for i, eng in enumerate(self.ENGINE_LIST):
            row = i // 7
            col = i % 7
            # JS-20261204-06 P3：摆设开关文字标明 + 置灰锁定，不能只靠一句提示
            spec = engine_switch_spec(eng, self.ENGINE_EFFECTIVE,
                                      ENGINE_NAMES.get(eng, eng))
            cb = tk.Checkbutton(self._engine_inner, text=spec["name"],
                                font=(T.FONT_FAMILY, 9),
                                variable=self.tc[eng], bg=T.BG_CARD,
                                fg=T.TEXT_SECONDARY, selectcolor=T.BG_INPUT,
                                activebackground=T.BG_CARD,
                                activeforeground=T.TEXT_PRIMARY, bd=0,
                                state=tk.DISABLED if spec["state"] == "disabled" else tk.NORMAL)
            cb._js_engine_locked = spec["locked"]
            cb.grid(row=row, column=col, sticky='w', padx=6, pady=2)
            self._action_btns.append(cb)
        self._update_engine_head()
        # 默认收起（低频高级设置不占首屏）
        self._engine_inner.pack_forget()

    def _update_engine_head(self):
        """抽屉标题显示开启数量 + 展开/收起状态（用户一眼知道里面是什么）。"""
        on = sum(1 for eng in self.ENGINE_LIST if self.tc.get(eng)
                 and self.tc[eng].get())
        arrow = "▼ 收起" if getattr(self, "_engine_drawer_open", False) else "▶ 展开"
        inactive = len([e for e in self.ENGINE_LIST if e not in self.ENGINE_EFFECTIVE])
        self._engine_head.config(
            text="引擎开关 %d/%d 开启   %s（%d 个未生效·已锁定不可拨）"
                 % (on, len(self.ENGINE_LIST), arrow, inactive))

    def _toggle_engine_drawer(self):
        """一层抽屉：点标题展开/收起，绝不嵌套第二层；与工具箱互斥。"""
        opening = not getattr(self, "_engine_drawer_open", False)
        if opening and getattr(self, "_webtools_drawer_open", False):
            self._toggle_webtools_drawer()   # 收起另一个，避免两个面板叠加
        self._engine_drawer_open = opening
        if opening:
            self._engine_inner.pack(fill=tk.X, padx=4, pady=4)
        else:
            self._engine_inner.pack_forget()
        self._update_engine_head()

    # ---- JS-20261201-07 在线工具箱抽屉（复用网页现成25个工具，不重造）----
    # JS-20261201-08 分类整改：抽屉只放彩票系统自己的工具；系统/AI/知识/运维
    # 不是彩票业务，只留一个控制台入口，不再混在彩票工具里逐个铺开。
    def _update_webtools_head(self):
        from utils import web_tools as _wt
        arrow = "▼ 收起" if getattr(self, "_webtools_drawer_open", False) else "▶ 展开"
        n_lot = sum(len(g) for _, g in _wt.DESKTOP_LOTTERY_GROUPS)
        self._webtools_head.config(
            text="🎯 彩票工具箱 %d 个   %s（点开一键进入网页工具）"
                 % (n_lot, arrow))

    def _toggle_webtools_drawer(self):
        opening = not getattr(self, "_webtools_drawer_open", False)
        if opening and getattr(self, "_engine_drawer_open", False):
            self._toggle_engine_drawer()   # 互斥：先收引擎抽屉
        self._webtools_drawer_open = opening
        if opening:
            if not hasattr(self, "_webtools_inner"):
                self._build_webtools_inner(self._webtools_head.master.master)
            self._webtools_inner.pack(fill=tk.X, padx=4, pady=4)
        else:
            if hasattr(self, "_webtools_inner"):
                self._webtools_inner.pack_forget()
        self._update_webtools_head()

    def _build_webtools_inner(self, parent):
        """按彩票业务域分组铺开工具按钮（每组≤9，7±2法则），点一下开浏览器。

        JS-20261201-08：非彩票工具（组件库/系统工具箱/大脑日报/AI 用量等）
        不在这里铺开——它们不属于彩票业务，收进底部一个"系统·AI 控制台"
        总入口，对应的东西在对的地方。
        """
        from utils import web_tools as _wt
        T = ModernTheme
        inner = tk.Frame(parent, bg=T.BG_CARD)
        self._webtools_inner = inner
        for gname, tools in _wt.DESKTOP_LOTTERY_GROUPS:
            grp = tk.LabelFrame(inner, text=gname, bg=T.BG_CARD,
                                fg=T.GOLD, font=(T.FONT_FAMILY, 9),
                                padx=6, pady=4)
            grp.pack(fill=tk.X, pady=(2, 4))
            for i, (name, route) in enumerate(tools):
                b = tk.Button(
                    grp, text=name, font=(T.FONT_FAMILY, 9),
                    fg=T.TEXT_PRIMARY, bg=T.BG_HOVER,
                    activebackground=T.BG_ACTIVE, bd=0, padx=8, pady=3,
                    cursor='hand2',
                    command=lambda r=route, n=name: self._open_web_tool(r, n))
                b.grid(row=i // 6, column=i % 6, sticky='w', padx=3, pady=2)
        # 非彩票工具：一个控制台总入口，不逐个铺开（对应的东西在对的地方）
        console_row = tk.Frame(inner, bg=T.BG_CARD)
        console_row.pack(fill=tk.X, pady=(2, 4))
        tk.Button(
            console_row, text="🛠 系统·AI·运维控制台（%d 个非彩票工具）"
                              % len(_wt.NON_LOTTERY_TOOLS),
            font=(T.FONT_FAMILY, 9), fg=T.GOLD, bg=T.BG_HOVER,
            activebackground=T.BG_ACTIVE, bd=0, padx=8, pady=3, cursor='hand2',
            command=lambda: self._open_web_tool(_wt.CONSOLE_ROUTE,
                                                "系统·AI·运维控制台")
        ).pack(side=tk.LEFT, padx=3)
        tk.Label(console_row, text="组件库/系统工具/大脑日报/AI 用量等不在彩票窗口铺开，都在控制台里",
                 bg=T.BG_CARD, fg=T.INK_FAINT,
                 font=(T.FONT_FAMILY, 8)).pack(side=tk.LEFT, padx=8)

    def _open_web_tool(self, route, name):
        """用浏览器打开本机工具的页面，失败如实记日志，绝不静默。"""
        import webbrowser
        from utils.web_tools import tool_url
        url = tool_url(route)
        try:
            webbrowser.open(url)
            self.log("已打开在线工具：%s（%s）" % (name, url))
        except Exception as e:
            self.log("打开工具失败：%s %s" % (name, e), "WARNING")

    def _build_action_buttons(self):
        """操作按钮区 + 右侧今日概览（JS-20261130-04 填掉顶部空白）"""
        T = ModernTheme
        btn_row = tk.Frame(self.root, bg=T.BG_DEEP)
        btn_row.pack(fill=tk.X, padx=8, pady=4)
        btn_frame = tk.Frame(btn_row, bg=T.BG_DEEP)
        btn_frame.pack(side=tk.LEFT, fill=tk.Y)

        # JS-20261127-03：按"克制用色"重做——主要操作金色实心、次要操作统一描边弱色。
        # 原11个按钮5种颜色花花绿绿，层次反而没了；现在只分两级，靠分组分隔。
        primary = ("生成预测", self.gen_one), ("今日预测", self.today), \
                  ("避撞单注", self.gen_crowd_ticket), ("复盘", self.review)
        secondary = [("抓取数据", self.fetch_all), ("导入数据", self.import_lottery_data),
                     ("热度统计", self.show_hot_stats), ("走势图", self.show_trend_chart),
                     ("足彩", self._launch_football), ("模型看板", self._show_model_board),
                     ("保存", lambda: (self.save_settings(), self.save_preds())),
                     ("今日战报", self._show_today_report),
                     ("票型账本", self._show_ticket_ledger),
                     ("清空日志", self.clr_log)]
        for text, cmd in primary:
            self._mk_button(btn_frame, text, cmd, primary=True)
        # 分组分隔线（1px，靠边框分层而非颜色）
        tk.Frame(btn_frame, bg=T.GOLD_BORDER, width=1).pack(
            side=tk.LEFT, fill=tk.Y, padx=10, pady=4)
        for text, cmd in secondary:
            self._mk_button(btn_frame, text, cmd, primary=False)
        # JS-20261209-08：布局收成一个入口——不额外占两个按钮宽度，
        # 里面是"收起/恢复底部"与"收起/恢复避撞栏"，给表格让高度。
        layout_mb = tk.Menubutton(
            btn_frame, text="布局 ▾", font=(T.FONT_FAMILY, 10),
            fg=T.INK_MID, bg=T.BG_ACTIVE, activebackground=T.BG_HOVER,
            activeforeground=T.TEXT_PRIMARY, bd=0, padx=10, pady=5,
            cursor='hand2', relief='flat')
        layout_menu = tk.Menu(layout_mb, tearoff=0)
        layout_menu.add_command(label="收起 / 恢复底部（日志·开奖·对奖）",
                                command=self._toggle_bottom_panel)
        layout_menu.add_command(label="收起 / 恢复避撞栏",
                                command=self._toggle_crowd_bar)
        layout_mb["menu"] = layout_menu
        layout_mb.pack(side=tk.LEFT, padx=3)
        self._action_btns.append(layout_mb)
        # 右侧概览容器（_build_overview_panel 往里填，占掉按钮右边的大片空白）
        # JS-20261201-06：expand=True 让它吃满按钮行剩余宽度，卡片在内部均匀
        # 铺开——此前只 pack(side=RIGHT) 贴在最右，中间一大段空白（2048 宽下
        # 约 1000px）没人用，用户截图反复指出。现在空白由卡片分布填满。
        self._overview_host = tk.Frame(btn_row, bg=T.BG_DEEP)
        self._overview_host.pack(side=tk.RIGHT, fill=tk.BOTH, expand=True)

    def _mk_button(self, parent, text, cmd, primary=False, register=True):
        """统一的按钮工厂：主操作金色实心，次要操作深蓝灰描边。

        register=False 用于弹窗按钮——不进主窗口的批量禁用列表，
        否则弹窗关闭后主窗口会操作已销毁控件。
        """
        T = ModernTheme
        if primary:
            bg, fg, active = T.GOLD, T.DEEP, T.GOLD_LIGHT
        else:
            bg, fg, active = T.BG_ACTIVE, T.INK_MID, T.BG_HOVER
        btn = tk.Button(parent, text=text,
                        font=(T.FONT_FAMILY, 10, 'bold' if primary else 'normal'),
                        fg=fg, bg=bg, activebackground=active,
                        relief='flat', bd=0, padx=12, pady=5, cursor='hand2',
                        command=cmd)
        btn.pack(side=tk.LEFT, padx=3)
        if register:
            self._action_btns.append(btn)
        return btn

    def _toggle_bottom_panel(self):
        """一键收起/恢复底部（日志/开奖速览/对奖台），把高度让给主表格。"""
        try:
            target = str(self._bottom_frame)
            if target in tuple(self._main_paned.panes()):
                self._main_paned.forget(self._bottom_frame)
                self.log("已收起底部面板（表格放大）；点「日志区」恢复")
            else:
                self._main_paned.add(self._bottom_frame, weight=2)
                # 手动恢复底部时，同步"放大表格"按钮状态，避免两个开关打架
                self._table_big = False
                b = getattr(self, "_table_expand_btn", None)
                if b is not None:
                    b.configure(text="⤢ 放大表格")
                self.log("底部面板已恢复")
        except Exception as e:
            logger.warning("[布局] 收起/恢复底部失败: %s", e)

    def _toggle_crowd_bar(self):
        """收起/恢复主表下方的避撞面板，给表格多让出约 6 行高度。"""
        bar = getattr(self, "_crowd_bar", None)
        if bar is None:
            return
        try:
            if bar.winfo_ismapped():
                bar.grid_remove()
                self.log("已收起避撞面板（表格放大）；点「避撞栏」恢复")
            else:
                bar.grid()
                self.log("避撞面板已恢复")
        except Exception as e:
            logger.warning("[布局] 收起/恢复避撞面板失败: %s", e)

    def _build_table(self):
        """预测结果表格Treeview"""
        T = ModernTheme
        table_frame = tk.Frame(self._main_paned, bg=T.BG_DEEP)
        self._table_frame = table_frame
        # JS-20261209-08：交给 PanedWindow 管理（可拖拽分隔），不再固定高度。
        # 表格列仍由 allocate_pred_column_widths 自适应，不受影响。
        self._main_paned.add(table_frame, weight=3)

        self._stats_label = tk.Label(
            table_frame, text="命中率统计：暂无复盘数据",
            bg=T.BG_DEEP, fg=T.TEXT_MUTED, font=("Microsoft YaHei UI", 8),
            anchor="w", padx=4, justify=tk.LEFT
        )
        self._stats_label.pack(fill=tk.X, pady=(0, 2))
        # JS-20261130-02：统计文字升到两行（按玩法 + 按彩种），字号9→8 压回高度——
        # 最大化1082下不让日志被挤成3行；两行信息都保留、不丢口径声明。

        # JS-20261015-04：顶部筛选栏（关键词 / 彩种 / 状态 / 每页条数）
        self._build_pred_filter_bar(table_frame)

        columns = tuple(cid for cid, _, _ in PRED_TABLE_COLUMNS)
        # JS-20261127-02：列数加到12列(1160px)后窄屏会截断，用内层容器加横向滚动条；
        # 外层 table_frame 的 pack 布局（统计/筛选/翻页）完全不动。
        tree_box = tk.Frame(table_frame, bg=T.BG_DEEP)
        tree_box.pack(fill=tk.BOTH, expand=True)  # JS-20261209-08：表格随分隔条拉伸

        # JS-20261128-06：默认显示12行——表格贴合内容，12行既填得满又不挤日志区。
        self.tree = ttk.Treeview(tree_box, columns=columns, show='headings', height=12)
        # JS-20261130-14：行高压到 20px，消除行与行之间多余的空隙
        ttk.Style().configure('Treeview', rowheight=20)

        for col_id, col_title, col_width in PRED_TABLE_COLUMNS:
            if col_id == "lot":
                # JS-20261209-14：点「彩种 ▾」表头直接弹彩种菜单，不用再跑到
                # 顶部筛选栏找（用户截图画圈的位置就是这里）。
                self.tree.heading(col_id, text=col_title + " ▾",
                                  command=self._open_lot_filter_menu)
            else:
                self.tree.heading(col_id, text=col_title)
            # JS-20261130-14：窄列贴内容不拉伸，只让长内容列吃剩余宽度，
            # 既不留右侧空白，也不把每一列都撑出大空隙。
            self.tree.column(col_id, width=col_width, anchor=tk.CENTER,
                             minwidth=min(col_width, 70),
                             stretch=(col_id in STRETCH_COLS))
        # JS-20261130-14：绑定父容器（不是控件自身）+ 首次布局后手动调一次，
        # 窗口放大/缩小/最大化还原都会重算列宽（外部做法见 _auto_resize_pred_columns）。
        tree_box.bind('<Configure>', self._auto_resize_pred_columns)
        self.root.after(80, self._auto_resize_pred_columns)

        tree_scroll = ttk.Scrollbar(tree_box, orient=tk.VERTICAL,
                                    command=self.tree.yview)
        x_scroll = ttk.Scrollbar(tree_box, orient=tk.HORIZONTAL,
                                 command=self.tree.xview)
        self.tree.configure(yscrollcommand=tree_scroll.set,
                            xscrollcommand=x_scroll.set)

        # JS-20261015-04：翻页栏先 pack 到底部，tree 再填充剩余空间
        self._build_pred_pager(table_frame)

        # JS-20261128-01：附赠面板挪进表格容器，直接占掉"数据行下方的空行"。
        # 表格不再独自把空间吃满（row0 weight=0），剩余给面板，空白变内容。
        self._crowd_bar = tk.Frame(tree_box, bg=T.BG_CARD)
        bar_top = tk.Frame(self._crowd_bar, bg=T.BG_CARD)
        bar_top.pack(fill=tk.X, padx=12, pady=(6, 0))
        tk.Label(bar_top, text="今日附赠 · 避撞单注", bg=T.BG_CARD, fg=T.GOLD,
                 font=(T.FONT_FAMILY, 10, 'bold')).pack(side=tk.LEFT)
        # JS-20261203-04：用户问「避撞单注是不是漏了七星彩」——按开奖日其实
        # 一注没丢，但界面不说原因就看着像漏。写清各彩种开奖日，一眼自明。
        tk.Label(bar_top,
                 text="今日只列开奖彩种 · 七星彩周二/五/日、大乐透周一/三/六、七乐彩周一/三/五 · 其余见下方留档 · 不提高中奖率",
                 bg=T.BG_CARD, fg=T.INK_FAINT,
                 font=(T.FONT_FAMILY, 9)).pack(side=tk.LEFT, padx=10)
        # JS-20261202-01：标题行右侧空白 → 历史记录入口 + 最近核对摘要。
        # 用户问"历史记录哪里看"——数据一直留档，界面此前没入口。
        self._crowd_history_label = tk.Label(
            bar_top, text="", bg=T.BG_CARD, fg=T.TEXT_MUTED,
            font=(T.FONT_FAMILY, 9), anchor='e')
        self._crowd_history_label.pack(side=tk.RIGHT, padx=(6, 2))
        tk.Button(bar_top, text="📜 历史记录", font=(T.FONT_FAMILY, 9),
                  fg=T.GOLD, bg=T.BG_HOVER, activebackground=T.BG_ACTIVE,
                  bd=0, padx=8, pady=2, cursor='hand2',
                  command=self._show_crowd_history).pack(side=tk.RIGHT, padx=4)
        # JS-20261203-05：用户「智能大脑好像都没用过」——后台一直在学（981次
        # 复盘、7个彩种权重），窗口却一个字看不到。这里显示真实学习状态，
        # 点一下去控制台看大脑日报；只展示，绝不给选号建议。
        self._brain_status_label = tk.Label(
            bar_top, text="大脑：读取中", bg=T.BG_CARD, fg=T.JADE,
            font=(T.FONT_FAMILY, 9), anchor='e', cursor='hand2')
        self._brain_status_label.pack(side=tk.RIGHT, padx=(6, 2))
        self._brain_status_label.bind(
            '<Button-1>', lambda e: self._open_brain_console())
        # JS-20261209-14：避撞单注也支持按彩种查看——7 个彩种都能选到，
        # 「全部彩种」恢复全览；点某一行仍会联动主表格。
        tk.Label(bar_top, text="只看", bg=T.BG_CARD, fg=T.TEXT_MUTED,
                 font=(T.FONT_FAMILY, 9)).pack(side=tk.RIGHT, padx=(10, 2))
        self._crowd_lot_var = tk.StringVar(value=_ALL_LOTS_LABEL)
        self._crowd_lot_combo = ttk.Combobox(
            bar_top, textvariable=self._crowd_lot_var,
            values=[_ALL_LOTS_LABEL] + self._known_lots(),
            width=9, state="readonly")
        self._crowd_lot_combo.pack(side=tk.RIGHT, padx=2)
        self._crowd_lot_combo.bind("<<ComboboxSelected>>",
                                   self._on_crowd_lot_filter)
        # JS-20261128-05：整行宽的明细区——每注一行「彩种 + 完整号码 + 风险 + 避撞理由」。
        # 右侧小表太窄会截断长号码，这里 1300px 宽保证号码一个不缺、理由看得见。
        self._crowd_detail = tk.Frame(self._crowd_bar, bg=T.BG_CARD)
        self._crowd_detail.pack(fill=tk.BOTH, expand=True, padx=12, pady=(4, 6))
        # JS-20261203-04：窗口尺寸变化只重排列数，把右侧空白持续变成内容
        self._crowd_detail.bind('<Configure>', self._relayout_crowd_detail)

        self.tree.grid(row=0, column=0, sticky='nsew')
        tree_scroll.grid(row=0, column=1, sticky='ns')
        x_scroll.grid(row=1, column=0, sticky='ew')

        # JS-20261130-04：删掉右侧重复的避撞表——用户截图指出"表格下面已有明细，
        # 右侧再做一表格多余，号码列150px还把快乐8截断了"。现在主表格独占全宽，
        # 避撞信息统一在下方整行明细（等宽字体、号码完整、含核对中不中）。
        self.crowd_tree = None  # 兼容旧代码 hasattr 判断，不再建控件
        self._crowd_bar.grid(row=2, column=0, columnspan=2, sticky='ew', pady=(6, 0))
        tree_box.grid_rowconfigure(0, weight=1)   # JS-20261209-08：表格吃满可拉伸高度
        tree_box.grid_rowconfigure(2, weight=0)   # 明细区固定高度
        tree_box.grid_columnconfigure(0, weight=1)
        tree_box.grid_columnconfigure(1, weight=0)  # 纵向滚动条固定宽

        self.tree.bind('<Double-1>', self._on_tree_double_click)
        self.tree.bind('<Button-3>', self._show_tree_context_menu)

        # Treeview 不支持原生 Ctrl+A/Ctrl+C，手动绑定（JS-20260803-18）
        self.tree.bind('<Control-a>', self._tree_select_all)
        self.tree.bind('<Control-A>', self._tree_select_all)
        self.tree.bind('<Control-c>', self._tree_copy_full)
        self.tree.bind('<Control-C>', self._tree_copy_full)
        # 鼠标拖拽连选（JS-20260804-04）：按下/拖动/松开
        self.tree.bind('<ButtonPress-1>', self._tree_drag_start)
        self.tree.bind('<B1-Motion>', self._tree_drag_motion)
        self.tree.bind('<ButtonRelease-1>', self._tree_drag_end)

        self.refresh_pred_panel()

    def _auto_resize_pred_columns(self, event=None):
        """窗口放大/缩小/最大化/还原时，按当前可用宽度重算主表格列宽。

        钩子绑在父容器 tree_box（不是表格控件自身），避免 Configure 事件递归；
        after(80, ...) 负责首次布局后手动算一次。宽度或算出的列宽没变化就直接
        返回（幂等），免得窗口拖动时反复改列宽抖动。列宽怎么分全交给纯函数
        allocate_pred_column_widths，方便无头量化验证。
        """
        t = getattr(self, "tree", None)
        if t is None or not t.winfo_exists():
            return
        if getattr(self, "_resizing_pred_cols", False):
            return
        try:
            box = t.master
            box_w = (event.width if event is not None
                     and getattr(event, "width", 0) > 1
                     else box.winfo_width())
        except Exception:
            box_w = 0
        avail = t.winfo_width()
        if avail <= 1:
            avail = max(0, box_w - 18)   # 未映射时用父容器宽减滚动条
        if avail <= 1:
            return
        widths = allocate_pred_column_widths(avail)
        if getattr(self, "_pred_col_widths", None) == widths:
            return                       # 幂等：没变化就不动
        self._pred_col_widths = widths
        self._resizing_pred_cols = True
        try:
            for cid, w in widths.items():
                t.column(cid, width=w)
        finally:
            self._resizing_pred_cols = False

    def _build_log_area(self):
        """底部：日志 | 各彩种最新开奖 | 历史开奖·查奖（JS-20261201-08）"""
        T = ModernTheme
        self._bottom_frame = tk.Frame(self._main_paned, bg=T.BG_DEEP)
        # JS-20261209-08：底部交给 PanedWindow（可拖拽分隔 / 可整块收起），默认权重 2。
        # 用户要"放大看表格"：拖分隔条或点「日志区」按钮即可把底部让给表格。
        self._main_paned.add(self._bottom_frame, weight=2)

        # JS-20261201-08：删除「开奖公告」栏——它显示的"各彩最新开奖汇总"
        # 与右侧「各彩种最新开奖」表格完全重复（用户明确指出多余）。
        # 原 notice_* 方法保留为兼容空操作，公告功能由开奖速览承担。
        self.notice_visible = False

        # 日志区
        self._log_frame = tk.Frame(self._bottom_frame, bg=T.BG_CARD)
        self._log_frame.pack(fill=tk.BOTH, expand=True)

        log_header = tk.Frame(self._log_frame, bg=T.BG_CARD)
        log_header.pack(fill=tk.X, padx=8, pady=(4, 0))
        tk.Label(log_header, text="系统日志", font=(T.FONT_FAMILY, 9, 'bold'),
                 fg=T.GOLD, bg=T.BG_CARD).pack(side=tk.LEFT)
        # JS-20261202-01：日志标题右侧空白 → 数据健康摘要（真实条数/新鲜度），
        # 与顶部概览卡不同维度：这里按彩种列出条数，点一下抓数据。
        self._log_data_label = tk.Label(
            log_header, text="", bg=T.BG_CARD, fg=T.TEXT_MUTED,
            font=(T.FONT_FAMILY, 8), anchor='e', cursor='hand2')
        self._log_data_label.pack(side=tk.RIGHT, padx=6)
        self._log_data_label.bind('<Button-1>', lambda e: self.fetch_all())

        # JS-20261130-04：底部改成左右两栏——左侧日志固定4行（用户"用一般就行"），
        # 右侧「最新开奖速览」吃掉原来的大块空白（真实数据，不是摆设）。
        # JS-20261201-08：底部改三栏——日志(固定560) | 开奖速览(固定宽、
        # 列宽贴合内容不再右侧大片空白) | 历史开奖·查奖(吃剩余宽度)。
        # JS-20261209-05：底部改成「两个页签」——运行日志/开奖速览/查奖 + 方案对照。
        # 用户「对照只写日志，日志一关就没了」：给它固定页签，随时能切回来看。
        self._bottom_nb = ttk.Notebook(self._log_frame)
        self._bottom_nb.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)

        bottom_row = tk.Frame(self._bottom_nb, bg=T.BG_CARD)
        self._bottom_nb.add(bottom_row, text="运行日志 · 开奖速览 · 查奖")
        self._scheme_tab = tk.Frame(self._bottom_nb, bg=T.BG_CARD)
        self._bottom_nb.add(self._scheme_tab, text="方案对照")
        self._build_scheme_compare_panel(self._scheme_tab)
        # JS-20261209-10：今日战报——把"票数/中奖/成本/奖金/净额/方案"汇总到一页
        self._report_tab = tk.Frame(self._bottom_nb, bg=T.BG_CARD)
        self._bottom_nb.add(self._report_tab, text="今日战报")
        self._build_today_report_panel(self._report_tab)
        # JS-20261220-01：票型账本——按彩种×票型算投入产出（只读统计，不改出号/成本）
        self._ledger_tab = tk.Frame(self._bottom_nb, bg=T.BG_CARD)
        self._bottom_nb.add(self._ledger_tab, text="票型账本")
        self._build_ticket_ledger_panel(self._ledger_tab)

        log_inner = tk.Frame(bottom_row, bg=T.BG_CARD, width=560)
        log_inner.pack(side=tk.LEFT, fill=tk.Y, padx=(0, 6))
        log_inner.pack_propagate(False)  # 固定日志宽560，速览表拿剩余——长日志不被截

        self.lb = tk.Listbox(log_inner, font=(T.FONT_FAMILY, 9),
                             bg=T.BG_INPUT, fg=T.TEXT_PRIMARY,
                             selectbackground=T.SEL_DEEP,
                             selectforeground=T.TEXT_PRIMARY,
                             bd=0, height=4, activestyle='none')
        # JS-20261130-04：日志固定4行（能看清、可滚动即可），不再 expand 占满底部。
        log_scroll = ttk.Scrollbar(log_inner, orient=tk.VERTICAL,
                                   command=self.lb.yview)
        self.lb.configure(yscrollcommand=log_scroll.set)
        # JS-20261130-14：日志吃剩余高度，底部不再留白（用户"日志一般就行"）
        self.lb.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        log_scroll.pack(side=tk.RIGHT, fill=tk.Y)
        # JS-20261209-07：整合空间——「开奖速览」和「对奖台」原来并排占两栏，
        # 对奖台右侧大片空白、开奖表又固定 600px。现在合成同一栏两个页签：
        # 省掉一条竖栏，两块都用满宽度；点开奖行会自动切到「对奖台」。
        self._right_nb = ttk.Notebook(bottom_row)
        self._right_nb.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self._draw_overview_host = tk.Frame(self._right_nb, bg=T.BG_CARD)
        self._right_nb.add(self._draw_overview_host, text="开奖速览")
        self._build_draw_overview()
        self._prize_tab = tk.Frame(self._right_nb, bg=T.BG_CARD)
        self._right_nb.add(self._prize_tab, text="对奖台")
        self._prize_query_host = self._prize_tab
        self._build_prize_query()
        self.lb.bind('<Button-3>', self._show_log_context_menu)
        # Listbox 不支持原生 Ctrl+A/Ctrl+C，手动绑定（JS-20260803-18）
        self.lb.bind('<Control-a>', self._log_select_all)
        self.lb.bind('<Control-A>', self._log_select_all)
        self.lb.bind('<Control-c>', self._log_copy_selected)
        self.lb.bind('<Control-C>', self._log_copy_selected)
        # 根级兜底：焦点在表格/日志即可全选复制（JS-20260804-06）
        self.root.bind('<Control-a>', self._root_ctrl_a, add='+')
        self.root.bind('<Control-A>', self._root_ctrl_a, add='+')
        self.root.bind('<Control-c>', self._root_ctrl_c, add='+')
        self.root.bind('<Control-C>', self._root_ctrl_c, add='+')
        # 鼠标拖拽连选（JS-20260804-04）：按下/拖动/松开
        self._log_drag_anchor = None
        self._log_drag_prev = []
        self._log_drag_active = False
        self._log_drag_scroll_job = None
        self.lb.bind('<ButtonPress-1>', self._log_drag_start)
        self.lb.bind('<B1-Motion>', self._log_drag_motion)
        self.lb.bind('<ButtonRelease-1>', self._log_drag_end)

    def _build_scheme_compare_panel(self, parent):
        """方案对照页签：主推 + 另外两套各 1 注（只展示，不参与统计）。"""
        T = ModernTheme
        head = tk.Frame(parent, bg=T.BG_CARD)
        head.pack(fill=tk.X, padx=10, pady=(6, 2))
        tk.Label(head, text="方案对照", font=(T.FONT_FAMILY, 10, 'bold'),
                 fg=T.GOLD, bg=T.BG_CARD).pack(side=tk.LEFT)
        self._scheme_compare_label = tk.Label(
            head,
            text="点「今日预测」后显示：三套方案各一列，本行主推那列标「本行主推」"
                 "（双击某行看完整号码）",
            bg=T.BG_CARD, fg=T.TEXT_MUTED, font=(T.FONT_FAMILY, 9))
        self._scheme_compare_label.pack(side=tk.LEFT, padx=10)

        box = tk.Frame(parent, bg=T.BG_CARD)
        box.pack(fill=tk.BOTH, expand=True, padx=10, pady=(0, 8))
        # JS-20261210-01：三套方案各占一列。此前列固定成「参考方案/智能融合」，
        # 一旦主推选的是两者之一，对应列就只剩「-」，另一套「默认方案」明明算
        # 出来了却没地方放（用户截图：福彩3D 主推参考方案，默认方案整列消失）。
        cols = ("lot", "scheme", "main", "def", "ref", "fusion")
        self._scheme_compare_tree = ttk.Treeview(
            box, columns=cols, show='headings', height=6)
        for cid, title, w, stretch in (
                ("lot", "彩种", 78, False),
                ("scheme", "主推方案", 96, False),
                ("main", "主推号码（首注 / 注数）", 300, True),
                ("def", "默认方案 1 注", 210, True),
                ("ref", "参考方案 1 注", 210, True),
                ("fusion", "智能融合 1 注", 210, True)):
            self._scheme_compare_tree.heading(cid, text=title)
            self._scheme_compare_tree.column(
                cid, width=w, minwidth=70,
                anchor=tk.W if cid not in ("lot", "scheme") else tk.CENTER,
                stretch=stretch)
        self._scheme_compare_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        sb = ttk.Scrollbar(box, orient=tk.VERTICAL,
                           command=self._scheme_compare_tree.yview)
        self._scheme_compare_tree.configure(yscrollcommand=sb.set)
        sb.pack(side=tk.RIGHT, fill=tk.Y)
        # 单元格放不下时不要在右侧硬截断：双击看完整内容
        self._scheme_compare_tree.bind('<Double-1>', self._show_scheme_compare_detail)
        # JS-20261209-09：对照结果要能跨重启——启动时从独立文件读回上次结果，
        # 只展示、不进预测统计；没有文件就保持空表。
        self._load_scheme_compare()

    @staticmethod
    def _clip(text, limit):
        s = str(text or "")
        return s if len(s) <= limit else s[:max(1, limit - 1)] + "…"

    def _update_scheme_compare_panel(self, lot, scheme, main_nums, rows, error=None):
        """记录并刷新对照页签；rows 为空也记录，让用户知道「这次没出对照」。"""
        if not hasattr(self, "_scheme_compare_data"):
            self._scheme_compare_data = {}
        self._scheme_compare_data[lot] = {
            "scheme": scheme,
            "main_nums": list(main_nums or []),
            "others": {r["scheme"]: r["nums"] for r in (rows or [])},
            "error": error,
        }
        self._render_scheme_compare()
        # JS-20261209-09：写入独立文件（不是 predictions.json），重启后还能看
        self._scheme_compare_saved_at = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
        self._save_scheme_compare()

    def _render_scheme_compare(self):
        tree = getattr(self, "_scheme_compare_tree", None)
        if tree is None or not tree.winfo_exists():
            return
        for iid in tree.get_children():
            tree.delete(iid)
        order = ["双色球", "大乐透", "福彩3D", "排列三", "七乐彩", "七星彩", "快乐8"]
        data = getattr(self, "_scheme_compare_data", {}) or {}
        lots = [l for l in order if l in data] + [l for l in data if l not in order]
        for lot in lots:
            d = data[lot]
            main_scheme = str(d.get("scheme") or "-")
            if d.get("error"):
                main_txt = main_scheme
                cells = ["生成失败"] * 3
            else:
                nums = d.get("main_nums") or []
                if nums:
                    main_txt = "%s%s" % (
                        display_lot_nums(lot, nums[0]),
                        (" 等%d注" % len(nums)) if len(nums) > 1 else "")
                else:
                    main_txt = "-"
                cells = [display_lot_nums(lot, c)
                         for c in scheme_compare_cells(main_scheme, d.get("others"))]
            tree.insert("", "end", values=(
                " %s " % lot, main_scheme,
                self._clip(main_txt, 40),
                clip_nums_text(cells[0], 30),
                clip_nums_text(cells[1], 30),
                clip_nums_text(cells[2], 30)))
        try:
            ts = getattr(self, "_scheme_compare_saved_at", "")
            prefix = ("上次结果：%s" % ts) if ts else "最近一次今日预测"
            self._scheme_compare_label.config(
                text="%s · 三套方案各一列（本行主推那列标「本行主推」），主推为首注、"
                     "括号内为本批注数；双击行看完整号码（不落库、不参与统计）"
                     % prefix)
        except Exception as e:
            logger.debug("[方案对照] 标题更新失败(不影响表格): %s", e)

    def _scheme_compare_path(self):
        """方案对照的独立存档路径（与 predictions.json 物理隔离）。"""
        return os.path.join(os.path.dirname(PRED_CACHE), "scheme_compare.json")

    def _load_scheme_compare(self):
        """启动时读回上次对照结果；没有/损坏就保持空表，不编数据。"""
        try:
            p = self._scheme_compare_path()
            if not os.path.isfile(p):
                return
            from utils.safe_json import safe_load_json
            obj = safe_load_json(p, default={}) or {}
            rows = obj.get("rows") if isinstance(obj, dict) else None
            if isinstance(rows, dict) and rows:
                self._scheme_compare_data = rows
                self._scheme_compare_saved_at = str(obj.get("saved_at", "") or "")
                self._render_scheme_compare()
        except Exception as e:
            logger.warning("[方案对照] 读取历史失败(保持空表): %s", e)

    def _save_scheme_compare(self):
        """把当前对照写入独立文件；失败只留痕，不影响界面。"""
        try:
            from utils.safe_json import safe_write_json
            safe_write_json(self._scheme_compare_path(), {
                "saved_at": getattr(self, "_scheme_compare_saved_at", ""),
                "rows": getattr(self, "_scheme_compare_data", {}) or {},
            })
        except Exception as e:
            logger.warning("[方案对照] 保存失败(不影响显示): %s", e)

    def _show_scheme_compare_detail(self, event=None):
        tree = getattr(self, "_scheme_compare_tree", None)
        if tree is None:
            return
        sel = tree.selection()
        if not sel:
            return
        lot = str(tree.item(sel[0], "values")[0]).strip()
        d = (getattr(self, "_scheme_compare_data", {}) or {}).get(lot) or {}
        main_scheme = str(d.get("scheme") or "-")
        nums = d.get("main_nums") or []
        lines = ["主推方案：%s（本批 %d 注）" % (main_scheme, len(nums)), "",
                 "主推本批号码："]
        lines += ["  " + display_lot_nums(lot, n) for n in nums] if nums else ["  -"]
        # JS-20261210-01：另外两套也列全，谁当主推都不丢
        others = d.get("others") or {}
        for name in SCHEME_ORDER:
            if name == main_scheme:
                continue
            lines += ["", "%s：%s" % (name, display_lot_nums(lot, others.get(name) or "-"))]
        if d.get("error"):
            lines += ["", "生成失败：%s" % d["error"]]
        messagebox.showinfo("方案对照 · %s" % lot, "\n".join(lines))

    def _build_today_report_panel(self, parent):
        """今日战报页签：票数/中奖/成本/奖金/净额 + 近30天方案，一页说清。"""
        T = ModernTheme
        head = tk.Frame(parent, bg=T.BG_CARD)
        head.pack(fill=tk.X, padx=10, pady=(6, 2))
        tk.Label(head, text="今日战报", font=(T.FONT_FAMILY, 10, 'bold'),
                 fg=T.GOLD, bg=T.BG_CARD).pack(side=tk.LEFT)
        tk.Button(head, text="刷新", font=(T.FONT_FAMILY, 9),
                  fg=T.TEXT_SECONDARY, bg=T.BG_HOVER, bd=0, padx=10, pady=2,
                  cursor='hand2', command=self._render_today_report).pack(side=tk.RIGHT)
        box = tk.Frame(parent, bg=T.BG_CARD)
        box.pack(fill=tk.BOTH, expand=True, padx=10, pady=(0, 8))
        self._report_text = tk.Text(
            box, font=("Consolas", 9), bg=T.BG_INPUT, fg=T.TEXT_PRIMARY,
            bd=0, wrap='word', padx=10, pady=8, insertbackground=T.TEXT_PRIMARY)
        sb = ttk.Scrollbar(box, orient=tk.VERTICAL, command=self._report_text.yview)
        self._report_text.configure(yscrollcommand=sb.set)
        self._report_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        sb.pack(side=tk.RIGHT, fill=tk.Y)
        self._report_text.configure(state='disabled')
        # JS-20261210-14：不绑定这一下，页签第一次点开就是**空白**（只有点「刷新」
        # 或从菜单进才会渲染）。用户的第一个反应就是「今日战报空空如也、有什么用」。
        self._bottom_nb.bind("<<NotebookTabChanged>>",
                             self._on_bottom_tab_changed, add="+")

    def _on_bottom_tab_changed(self, _event=None):
        """切到底部页签时，切到「今日战报」/「票型账本」就自动重算一次。"""
        try:
            nb = getattr(self, "_bottom_nb", None)
            if nb is None:
                return
            sel = nb.select()
            if not sel:
                return
            report_tab = getattr(self, "_report_tab", None)
            if report_tab is not None and nb.index(sel) == nb.index(report_tab):
                self._render_today_report()
                return
            ledger_tab = getattr(self, "_ledger_tab", None)
            if ledger_tab is not None and nb.index(sel) == nb.index(ledger_tab):
                self._render_ticket_ledger()
        except Exception as e:
            logger.warning("[底部页签] 页签切换刷新失败: %s", e)

    def _render_today_report(self):
        """重算并渲染今日战报；失败只留痕，不弹错。"""
        txt = getattr(self, "_report_text", None)
        if txt is None or not txt.winfo_exists():
            return
        try:
            rep = build_today_report(self.preds)
            lines = [
                "日期：%s" % rep["date"],
                "出票：%d 注（已复盘 %d / 待开奖 %d）｜中奖 %d 注" % (
                    rep["tickets"], rep["reviewed"], rep["pending"], rep["wins"]),
                "可核成本：¥%.2f ｜ 奖金：¥%.2f ｜ 净：%+.2f" % (
                    rep["cost"], rep["prize"], rep["net"]),
            ]
            if rep["cost_unknown"]:
                lines.append(
                    "另有 %d 注票型成本未记录（复式/胆拖等），净额只算成本可核的部分。"
                    % rep["cost_unknown"])
            lines.append("")
            lines.append("分彩种：")
            for lot, d in sorted(rep["by_lot"].items(), key=lambda kv: -kv[1]["n"]):
                cost = ("¥%.0f" % d["cost"]) if d["cost"] else "—"
                pending = (" 待开奖%d注" % d["pending"]) if d.get("pending") else ""
                extra = ("（%d 注成本未记录）" % d["unknown"]) if d["unknown"] else ""
                lines.append("  %-6s %3d 注%s 中 %d 注 成本 %s 奖金 ¥%.0f%s" % (
                    lot, d["n"], pending, d["wins"], cost, d["prize"], extra))
            if not rep["by_lot"]:
                lines.append("  今日暂无已复盘票据")
            lines.append("")
            lines.append("中奖明细：")
            if rep["win_rows"]:
                for w in rep["win_rows"]:
                    lines.append("  %-6s %-10s %s → %s ¥%s" % (
                        w["lot"], w["type"], w["nums"], w["tier"], w["prize"]))
            else:
                lines.append("  今日暂无中奖记录")
            lines.append("")
            lines.append("近30天方案（期×方案，含小奖）：")
            for s, d in rep["schemes"].items():
                if d["units"]:
                    lines.append("  %-6s %4d 期 命中 %.1f%% 高档 %.1f%%" % (
                        s, d["units"], d["rate"] * 100, d["high_rate"] * 100))
            lines.append("")
            lines.append("说明：中奖≠赚钱。彩票是负期望，净额为负是常态；"
                         "净额只统计成本可核的票型。")
            txt.configure(state='normal')
            txt.delete('1.0', tk.END)
            txt.insert('1.0', "\n".join(lines))
            txt.configure(state='disabled')
        except Exception as e:
            logger.warning("[今日战报] 渲染失败(不影响使用): %s", e)
            # 不许留白装作没事：空白页签就是用户眼里的"这功能没用"。
            try:
                txt.configure(state='normal')
                txt.delete('1.0', tk.END)
                txt.insert('1.0', "生成失败：%s\n\n原因已写入运行日志；点右上角「刷新」可重试。"
                           % e)
                txt.configure(state='disabled')
            except Exception as e2:
                logger.warning("[今日战报] 错误提示也写不进: %s", e2)

    def _show_today_report(self):
        """按钮入口：切到今日战报页签并刷新。"""
        try:
            self._render_today_report()
            self._bottom_nb.select(self._report_tab)
        except Exception as e:
            logger.warning("[今日战报] 打开失败: %s", e)

    def _build_ticket_ledger_panel(self, parent):
        """票型账本页签：按彩种×票型展示投入产出，只读，不改出号/成本（JS-20261220-01）。"""
        T = ModernTheme
        head = tk.Frame(parent, bg=T.BG_CARD)
        head.pack(fill=tk.X, padx=10, pady=(6, 2))
        tk.Label(head, text="票型账本", font=(T.FONT_FAMILY, 10, 'bold'),
                 fg=T.GOLD, bg=T.BG_CARD).pack(side=tk.LEFT)
        tk.Label(head, text="仅已复盘 · 官方中奖/判不了口径 · 成本未知不编0 · 数据完整度看字段缺口",
                 bg=T.BG_CARD, fg=T.TEXT_MUTED,
                 font=(T.FONT_FAMILY, 9)).pack(side=tk.LEFT, padx=10)
        tk.Button(head, text="刷新", font=(T.FONT_FAMILY, 9),
                  fg=T.TEXT_SECONDARY, bg=T.BG_HOVER, bd=0, padx=10, pady=2,
                  cursor='hand2',
                  command=self._render_ticket_ledger).pack(side=tk.RIGHT)

        # 明细/口径区放底部，先 pack 占位，避免表格把说明区挤没
        detail_box = tk.Frame(parent, bg=T.BG_CARD)
        detail_box.pack(side=tk.BOTTOM, fill=tk.X, padx=10, pady=(0, 8))
        self._ledger_detail = tk.Text(
            detail_box, height=5, font=(T.FONT_FAMILY, 9), bg=T.BG_INPUT,
            fg=T.TEXT_PRIMARY, bd=0, wrap='word', padx=10, pady=6,
            insertbackground=T.TEXT_PRIMARY)
        dsb = ttk.Scrollbar(detail_box, orient=tk.VERTICAL,
                            command=self._ledger_detail.yview)
        self._ledger_detail.configure(yscrollcommand=dsb.set)
        self._ledger_detail.pack(side=tk.LEFT, fill=tk.X, expand=True)
        dsb.pack(side=tk.RIGHT, fill=tk.Y)
        self._ledger_detail.configure(state='disabled')

        box = tk.Frame(parent, bg=T.BG_CARD)
        box.pack(fill=tk.BOTH, expand=True, padx=10, pady=(0, 6))
        cols = ("lot", "type", "sample", "rate", "baseline", "cost", "prize",
                "net", "roi", "breakeven", "complete", "recent10", "recent50",
                "note")
        tree = ttk.Treeview(box, columns=cols, show='headings', height=6)
        for cid, title, w, stretch, anchor in (
                ("lot", "彩种", 68, False, tk.CENTER),
                ("type", "票型", 126, False, tk.W),
                ("sample", "已判注数/期数", 104, False, tk.CENTER),
                ("rate", "中奖率 (中/判)", 112, False, tk.CENTER),
                ("baseline", "随机基线", 74, False, tk.CENTER),
                ("cost", "可核成本", 84, False, tk.E),
                ("prize", "奖金", 76, False, tk.E),
                ("net", "净收益", 84, False, tk.E),
                ("roi", "回报率", 72, False, tk.E),
                ("breakeven", "保本线", 72, False, tk.E),
                ("complete", "数据完整度", 92, False, tk.CENTER),
                ("recent10", "近10期", 116, False, tk.CENTER),
                ("recent50", "近50期", 116, False, tk.CENTER),
                ("note", "备注", 140, True, tk.W)):
            tree.heading(cid, text=title)
            tree.column(cid, width=w, minwidth=56, anchor=anchor, stretch=stretch)
        self._ledger_tree = tree
        xsb = ttk.Scrollbar(box, orient=tk.HORIZONTAL, command=tree.xview)
        tree.configure(xscrollcommand=xsb.set)
        ysb = ttk.Scrollbar(box, orient=tk.VERTICAL, command=tree.yview)
        tree.configure(yscrollcommand=ysb.set)
        ysb.pack(side=tk.RIGHT, fill=tk.Y)
        xsb.pack(side=tk.BOTTOM, fill=tk.X)
        tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        tree.bind('<<TreeviewSelect>>', self._on_ledger_select)
        self._ledger_rows_by_iid = {}
        self._render_ticket_ledger()

    def _render_ticket_ledger(self):
        """重算并渲染票型账本；失败只留痕并在明细区写明原因，不留白。"""
        tree = getattr(self, "_ledger_tree", None)
        detail = getattr(self, "_ledger_detail", None)
        if tree is None or not tree.winfo_exists():
            return
        try:
            rows = build_ticket_type_ledger(getattr(self, "preds", None) or [])
            for iid in tree.get_children():
                tree.delete(iid)
            by_iid = {}
            for idx, row in enumerate(rows):
                iid = "ledger-%d" % idx
                by_iid[iid] = row
                tree.insert("", tk.END, iid=iid,
                            values=format_ticket_ledger_row(row))
            self._ledger_rows_by_iid = by_iid
            if detail is not None and detail.winfo_exists():
                if rows:
                    text = ("共 %d 行（彩种×票型），按可判注数排序；"
                            "点选一行看全历史/近10期/近50期明细。\n" % len(rows))
                else:
                    text = "暂无已复盘记录可统计（只统计 reviewed=True）。\n"
                text += _LEDGER_IDLE_TEXT
                detail.configure(state='normal')
                detail.delete('1.0', tk.END)
                detail.insert('1.0', text)
                detail.configure(state='disabled')
        except Exception as e:
            logger.warning("[票型账本] 渲染失败(不影响使用): %s", e)
            try:
                for iid in tree.get_children():
                    tree.delete(iid)
                self._ledger_rows_by_iid = {}
                if detail is not None and detail.winfo_exists():
                    detail.configure(state='normal')
                    detail.delete('1.0', tk.END)
                    detail.insert('1.0', "生成失败：%s\n\n原因已写入运行日志；"
                                          "点右上角「刷新」可重试。" % e)
                    detail.configure(state='disabled')
            except Exception as e2:
                logger.warning("[票型账本] 错误提示也写不进: %s", e2)

    def _on_ledger_select(self, _event=None):
        """点选票型行 → 底部明细区显示全历史/近10期/近50期拆解与口径提醒。"""
        tree = getattr(self, "_ledger_tree", None)
        detail = getattr(self, "_ledger_detail", None)
        if tree is None or detail is None or not detail.winfo_exists():
            return
        try:
            sel = tree.selection()
            rows = getattr(self, "_ledger_rows_by_iid", {}) or {}
            row = rows.get(sel[0]) if sel else None
            text = format_ticket_ledger_detail(row)
            detail.configure(state='normal')
            detail.delete('1.0', tk.END)
            detail.insert('1.0', text)
            detail.configure(state='disabled')
        except Exception as e:
            logger.debug("[票型账本] 选中明细更新失败: %s", e)

    def _show_ticket_ledger(self):
        """按钮入口：切到票型账本页签并刷新。"""
        try:
            self._render_ticket_ledger()
            self._bottom_nb.select(self._ledger_tab)
        except Exception as e:
            logger.warning("[票型账本] 打开失败: %s", e)

    def _build_draw_overview(self):
        """底部右侧「最新开奖速览」——真实数据表格，占掉日志旁空白。"""
        T = ModernTheme
        host = getattr(self, "_draw_overview_host", None)
        if host is None:
            return
        tk.Label(host, text="📋 各彩种最新开奖（双击行可筛主表格）",
                 font=(T.FONT_FAMILY, 9, 'bold'),
                 fg=T.GOLD, bg=T.BG_CARD).pack(anchor='w', pady=(2, 3))
        # JS-20261201-03：表格填满右侧容器高度（原来写死6行、下方空一大片，
        # 用户截图明确反馈"系统日志旁边空缺很多"）。填的是每彩种最近 N 期真实
        # 开奖，N 由容器高度算，空白变成有用的历史数据。
        # JS-20261201-08：列宽全部贴合内容不再拉伸——号码列 stretch 后右边
        # 一大片空白（用户最新截图红圈），省下的宽度给「历史开奖·查奖」面板。
        cols = ("lot", "period", "nums", "draw_date", "next_draw")
        self.draw_tree = ttk.Treeview(host, columns=cols, show='headings', height=6)
        for cid, title, width, stretch in (
                ("lot", "彩种", 58, False), ("period", "期号", 84, False),
                ("nums", "开奖号码", 300, True),
                ("draw_date", "开奖日期", 88, False),
                ("next_draw", "下期开奖", 120, True)):
            self.draw_tree.heading(cid, text=title)
            self.draw_tree.column(cid, width=width, anchor=tk.W,
                                  minwidth=50, stretch=stretch)
        self.draw_tree.tag_configure('mono', font=("Consolas", 9))
        self.draw_tree.pack(fill=tk.BOTH, expand=True)  # JS-20261201-03：填满高度，不留空白
        # JS-20261130-14：表格下方那片空白改成真实信息行（wraplength 自动换行），
        # 并写明双击联动——不是摆设，点一下就能筛主表格做开奖号↔预测号对照。
        self._draw_info = tk.Label(
            host, text="", font=(T.FONT_FAMILY, 9), fg=T.TEXT_SECONDARY,
            bg=T.BG_CARD, anchor='w', justify=tk.LEFT, wraplength=760)
        self._draw_info.pack(fill=tk.X, padx=6, pady=(5, 2))
        # JS-20261130-14：初始 wraplength 只是首次布局前的兜底；真正的值随右侧
        # 容器宽度动态算（绑父容器而非标签自身，避免改 wraplength 触发事件递归）。
        host.bind('<Configure>', self._on_draw_host_configure)
        # JS-20261130-05：1+1≥2——点开奖速览某彩种，主表格立刻筛出该彩种预测，
        # 开奖号与预测号对照看（不是各显示各的孤立面板）。
        self.draw_tree.bind('<Double-1>', self._on_draw_cross_filter)
        # JS-20261202-02 整合：单击左栏开奖行→对奖台自动带入该彩种+期号
        self.draw_tree.bind('<<TreeviewSelect>>', self._on_draw_select_for_prize)
        self._refresh_draw_overview()

    def _on_draw_select_for_prize(self, event=None):
        """左栏选中一期 → 右栏对奖台带入彩种/期号并显示该期奖级对照。

        与双击筛主表格并存：单击=看这期奖级，双击=筛主表格对照预测，
        两件事互不冲突（1+1≥2：左选期、右对奖、主表对照）。
        """
        try:
            t = getattr(self, "draw_tree", None)
            if t is None or not t.winfo_exists():
                return
            sel = t.selection()
            if not sel:
                return
            vals = t.item(sel[0], "values")
            if not vals or len(vals) < 2:
                return
            lot = str(vals[0])
            period = str(vals[1]).strip()
            # 期号显示可能带"第X期"格式，取纯数字部分给查找函数
            import re
            m = re.search(r'\d+', period)
            if not m:
                return
            self._pq_lot_var.set(lot)
            self._pq_period_var.set(m.group(0))
            self._pq_query()
            # JS-20261209-07：两块合并成页签后，选开奖行自动切到「对奖台」，
            # 不用用户再点一下页签（保留了原来"左选期→右对奖"的顺手感）。
            try:
                self._right_nb.select(self._prize_tab)
            except Exception as e:
                logger.debug("[对奖台] 自动切页签失败: %s", e)
        except Exception as e:
            logger.warning("[对奖台] 左栏联动失败(不影响原功能): %s", e)

    def _on_draw_cross_filter(self, event):
        """点开奖速览→联动主表格筛选该彩种，实现『开奖↔预测』对照。"""
        row = self.draw_tree.identify_row(event.y)
        if not row:
            return
        vals = self.draw_tree.item(row, "values")
        if vals:
            self._filter_table_by_lot(str(vals[0]), "开奖速览")

    def _update_lot_heading(self):
        """表头直接显示当前筛选彩种（「全部彩种」时只显示「彩种」）。

        JS-20261209-16：表头写死「彩种 ▾」，筛过之后看不出表格只剩一个彩种，
        用户会以为数据丢了。这里只改表头文字，不改列宽/数据/筛选逻辑。
        """
        try:
            tree = getattr(self, "tree", None)
            var = getattr(self, "_pred_lot_var", None)
            if tree is None or var is None:
                return
            sel = str(var.get() or "").strip()
            text = ("彩种" if (not sel or sel == _ALL_LOTS_LABEL) else sel) + " ▾"
            tree.heading("lot", text=text)
        except Exception as e:
            logger.debug("[彩种筛选] 更新表头失败(保持原样): %s", e)

    def _open_lot_filter_menu(self):
        """点表格「彩种 ▾」表头 → 直接选彩种筛选（画圈处就地筛选）。

        菜单对象挂在 self 上保活：局部变量一返回就被回收，Windows 下菜单会
        闪一下就没了（用户只会以为点了没反应）。
        """
        try:
            old = getattr(self, "_lot_filter_menu", None)
            if old is not None:
                try:
                    old.destroy()
                except Exception as e:
                    logger.debug("[彩种筛选] 旧菜单销毁失败(忽略): %s", e)
            menu = tk.Menu(self.root, tearoff=0)
            self._lot_filter_menu = menu
            cur = (self._pred_lot_var.get() or _ALL_LOTS_LABEL) \
                if self._pred_lot_var is not None else _ALL_LOTS_LABEL
            menu.add_command(label=("✓ " if cur == _ALL_LOTS_LABEL else "    ") + _ALL_LOTS_LABEL,
                             command=lambda: self._filter_table_by_lot(""))
            menu.add_separator()
            for lot in self._known_lots():
                menu.add_command(label=("✓ " if cur == lot else "    ") + lot,
                                 command=lambda l=lot: self._filter_table_by_lot(l))
            menu.tk_popup(self.tree.winfo_pointerx(), self.tree.winfo_pointery())
        except Exception as e:
            self.log("彩种筛选菜单打开失败：%s" % str(e)[:80], "WARNING")
        finally:
            try:
                menu = getattr(self, "_lot_filter_menu", None)
                if menu is not None:
                    menu.grab_release()
            except Exception as e:
                logger.debug("[彩种筛选] 菜单释放 grab 失败(忽略): %s", e)

    def _filter_table_by_lot(self, lot, source="避撞明细"):
        """统一的联动筛选（开奖速览/避撞明细共用）——1+1≥2 的核心接线。"""
        try:
            self._ensure_pred_query_vars()
            self._pred_lot_var.set(lot or _ALL_LOTS_LABEL)   # 复用现有彩种筛选变量
            self._pred_page = 1
            self._on_pred_query()
            self.log("%s联动：主表格已筛选「%s」，可与号码对照查看"
                     % (source, lot or _ALL_LOTS_LABEL))
        except Exception as e:
            self.log("联动筛选失败：%s" % str(e)[:80], "WARNING")

    def _refresh_draw_overview(self):
        """刷新开奖速览（本地真源，失败留空不编数据）。"""
        t = getattr(self, "draw_tree", None)
        if t is None or not t.winfo_exists():
            return
        try:
            from models.lottery_data import Data
            for it in t.get_children():
                t.delete(it)
            # JS-20261201-03：每彩种显示最近 N 期真实开奖（N 由容器高度算），
            # 按日期倒序（最新在上）；双击任一行仍按彩种联动主表格。
            per = max(1, int(getattr(self, "_draw_per_lot", 1)))
            for lot in (LOT_ALL or ["双色球", "大乐透", "福彩3D", "排列三", "七乐彩", "快乐8"]):
                arr = Data.load(lot) or []
                if not arr:
                    continue
                next_txt = next_draw_text(lot) or "-"
                for latest in list(reversed(arr[-per:])):
                    nums = str(latest.get("nums", ""))[:60]
                    # 第4列填真实开奖日期（数据里的 time 字段），不编、不拿生成时间冒充。
                    draw_date = str(latest.get("time", "") or "").strip() or "—"
                    t.insert("", tk.END,
                             values=(lot, fmt_period(lot, latest.get("period", "")),
                                     nums, draw_date, next_txt),
                             tags=('mono',))
        except Exception as e:
            # JS-20261201：11-28 新增 UI 带进来的静默吞异常，降级显示但留痕
            logger.warning("[开奖速览] 刷新失败(降级继续): %s", e)
        self._update_draw_info()

    def _update_draw_info(self):
        """速览下方那行空白改成真实信息：今日开奖彩种 / 今日避撞注数 / 联动提示。"""
        lbl = getattr(self, "_draw_info", None)
        if lbl is None or not lbl.winfo_exists():
            return
        try:
            today = datetime.date.today().isoformat()
            lots = get_today_lots() or []
            try:
                from utils.crowd_ticket_store import load_tickets
                cnt = sum(1 for x in (load_tickets() or [])
                          if str(x.get("date", "")) == today)
            except Exception:
                cnt = 0
            txt = ("今日开奖：%s ｜ 今日避撞单注：%d 注（独立留存，可与预测作对照）\n"
                   "双击行 → 主表格筛出该彩种；单击行 → 对奖台带入该期；「下期开奖」列写清哪天再开"
                   % ("、".join(lots) if lots else "今日无开奖（休市）", cnt))
        except Exception:
            txt = "双击上方任一行可筛主表格；号码太长请双击预测行看详情（自动折行看全）"
        lbl.configure(text=txt)
        self._auto_wrap_draw_info()

    def _on_draw_host_configure(self, event=None):
        """右侧容器尺寸变化：折行 + 按高度重算每彩种期数（幂等防递归）。"""
        self._auto_wrap_draw_info(event)
        host = getattr(self, "_draw_overview_host", None)
        if host is None or not host.winfo_exists():
            return
        h = (event.height if event is not None
             and getattr(event, "height", 0) > 1 else host.winfo_height())
        if h <= 1:
            return
        try:
            from models.lottery_data import Data
            n_lots = len(get_today_lots() or [])
            per = draw_rows_for_height(h, lot_count=max(1, n_lots))
        except Exception:
            per = 1
        if getattr(self, "_draw_per_lot", None) != per:
            self._draw_per_lot = per
            self._refresh_draw_overview()   # 期数变了才重填，避免 Configure 递归

    def _auto_wrap_draw_info(self, event=None):
        """信息行折行宽度跟随右侧容器，窗口怎么变都不撑出空白、不切半截字。"""
        lbl = getattr(self, "_draw_info", None)
        if lbl is None or not lbl.winfo_exists():
            return
        try:
            w = (event.width if event is not None
                 and getattr(event, "width", 0) > 1
                 else lbl.master.winfo_width())
        except Exception:
            w = 0
        if w <= 1:
            return
        wrap = max(160, int(w) - 24)   # 扣掉左右内边距
        if getattr(self, "_draw_info_wrap", None) == wrap:
            return                     # 幂等：宽度没变不重设，防 Configure 递归
        self._draw_info_wrap = wrap
        lbl.configure(wraplength=wrap)

    # ---- JS-20261202-02 对奖台（与左侧开奖速览整合：左看号选期，右对奖）----
    def _build_prize_query(self):
        """「对奖台」——只做左侧开奖表没有的事：官方奖级对照 + 号码核对。

        JS-20261202-02 整合（用户指出两处功能重复）：
          · 删除左侧已有的重复查询控件（彩种下拉/查询按钮/7 个彩种快捷按钮）——左栏表格已是同一份数据的查看入口，再做就是重复。
          · 当前彩种+期号改由**点左侧任一行自动带入**（1+1≥2 联动）；
            左侧只显示最近 N 期，如需更早期号，保留一个期号输入框兜底。
          · 保留"我的号码对一对"——这是左侧完全没有的功能。
        """
        T = ModernTheme
        host = getattr(self, "_prize_query_host", None)
        if host is None:
            return
        tk.Label(host, text="🎯 对奖台 · 奖级对照（点左侧开奖行自动带入）",
                 font=(T.FONT_FAMILY, 9, 'bold'),
                 fg=T.GOLD, bg=T.BG_CARD).pack(anchor='w', pady=(2, 3))

        # 当前期上下文：由左侧选中行带入；不重复显示开奖号码（左侧表里有）
        self._pq_context = tk.Label(
            host, text="点左侧任一行 → 自动显示该期奖级对照",
            font=(T.FONT_FAMILY, 9, 'bold'), fg=T.ICE, bg=T.BG_CARD,
            anchor='w')
        self._pq_context.pack(fill=tk.X, padx=6)

        # JS-20261209-06：对奖结果必须一眼可见——单独一行大字，不要只藏在表格下面
        self._pq_verdict = tk.Label(
            host, text="输入你的号码后点「对一对」", font=(T.FONT_FAMILY, 11, 'bold'),
            fg=T.TEXT_MUTED, bg=T.BG_CARD, anchor='w')
        self._pq_verdict.pack(fill=tk.X, padx=6, pady=(2, 0))

        # 唯一保留的查询控件：左侧只显示最近 N 期，这里可输入更早的期号
        row1 = tk.Frame(host, bg=T.BG_CARD)
        row1.pack(fill=tk.X, padx=6, pady=(4, 0))
        tk.Label(row1, text="查更早期号", font=(T.FONT_FAMILY, 8),
                 fg=T.TEXT_MUTED, bg=T.BG_CARD).pack(side=tk.LEFT)
        self._pq_period_var = tk.StringVar()
        tk.Entry(row1, textvariable=self._pq_period_var, width=10,
                 font=(T.FONT_FAMILY, 9), bg=T.BG_INPUT, fg=T.TEXT_PRIMARY,
                 insertbackground=T.TEXT_PRIMARY, bd=0,
                 relief='flat').pack(side=tk.LEFT, padx=2)
        tk.Button(row1, text="定位", font=(T.FONT_FAMILY, 8),
                  fg=T.TEXT_PRIMARY, bg=T.BG_HOVER, activebackground=T.BG_ACTIVE,
                  bd=0, padx=6, pady=2, cursor='hand2',
                  command=self._pq_query).pack(side=tk.LEFT, padx=4)
        tk.Label(row1, text="（留空=当前彩种最新一期）",
                 font=(T.FONT_FAMILY, 8), fg=T.INK_FAINT,
                 bg=T.BG_CARD).pack(side=tk.LEFT)

        row2 = tk.Frame(host, bg=T.BG_CARD)
        row2.pack(fill=tk.X, padx=6, pady=(4, 0))
        tk.Label(row2, text="我的号码", font=(T.FONT_FAMILY, 9),
                 fg=T.TEXT_SECONDARY, bg=T.BG_CARD).pack(side=tk.LEFT)
        self._pq_my_var = tk.StringVar()
        tk.Entry(row2, textvariable=self._pq_my_var, width=24,
                 font=(T.FONT_FAMILY, 9), bg=T.BG_INPUT, fg=T.TEXT_PRIMARY,
                 insertbackground=T.TEXT_PRIMARY, bd=0,
                 relief='flat').pack(side=tk.LEFT, padx=2)
        tk.Button(row2, text="对一对", font=(T.FONT_FAMILY, 9),
                  fg=T.GOLD, bg=T.BG_HOVER, activebackground=T.BG_ACTIVE,
                  bd=0, padx=8, pady=2, cursor='hand2',
                  command=self._pq_judge).pack(side=tk.LEFT, padx=6)
        tk.Label(row2, text="如 01,05,12,18,25,33+08", font=(T.FONT_FAMILY, 8),
                 fg=T.INK_FAINT, bg=T.BG_CARD).pack(side=tk.LEFT, padx=4)

        self._pq_lot_var = tk.StringVar(value=LOT_ALL[0] if LOT_ALL else "双色球")
        # JS-20261203-30：奖级表改成真正的表格（列宽 stretch 撑满）。
        # 上一版只是把"｜"连接改成逐行 Label 文本，文字仍靠左，右侧照样大片空白——
        # Label 天生撑不满宽度，必须用表格。对奖结果仍用下面那行 Label。
        self._pq_tree = ttk.Treeview(
            host, columns=("tier", "cond", "prize"), show="headings", height=6)
        for _cid, _title, _w in (("tier", "奖级", 110),
                                 ("cond", "中奖条件", 240),
                                 ("prize", "奖金", 190)):
            self._pq_tree.heading(_cid, text=_title)
            self._pq_tree.column(_cid, width=_w, anchor=tk.CENTER, stretch=True)
        self._pq_tree.pack(fill=tk.BOTH, expand=True, padx=6, pady=(6, 2))
        self._pq_result = tk.Label(
            host, text="", font=(T.FONT_FAMILY, 9), fg=T.TEXT_SECONDARY,
            bg=T.BG_CARD, anchor='w', justify=tk.LEFT)
        self._pq_result.pack(fill=tk.X, padx=6, pady=(2, 2))
        host.bind('<Configure>', self._pq_wrap)
        # 打开就有：默认显示双色球最新一期的奖级对照（不是重复号码表）
        self.root.after(500, self._pq_query)

    def _pq_wrap(self, event=None):
        """结果文字折行宽度随面板宽度（幂等，防 Configure 递归）。"""
        lbl = getattr(self, "_pq_result", None)
        if lbl is None or not lbl.winfo_exists():
            return
        try:
            w = (event.width if event is not None
                 and getattr(event, "width", 0) > 1
                 else lbl.master.winfo_width())
        except Exception:
            w = 0
        if w <= 1:
            return
        wrap = max(200, int(w) - 24)
        if getattr(self, "_pq_wrap_len", None) == wrap:
            return
        self._pq_wrap_len = wrap
        lbl.configure(wraplength=wrap)

    def _pq_load(self):
        """读当前彩种数据与规则（真源；失败如实返回异常）。彩种由左侧带入。"""
        from models.lottery_data import Data
        from utils.lottery_prize import load_rules
        lot = self._pq_lot_var.get().strip()
        arr = Data.load(lot) or []
        return lot, arr, load_rules()

    def _pq_set_context(self, lot, rec):
        """更新当前期上下文（彩种/期号/日期，不重复显示开奖号码）。"""
        lbl = getattr(self, "_pq_context", None)
        if lbl is None or not lbl.winfo_exists():
            return
        if rec is None:
            lbl.config(text="未选中期号 · 点左侧任一开奖行")
            return
        nums = str(rec.get("nums", "") or "").strip()
        txt = "当前：%s 第%s期（%s开奖）" % (
            lot, fmt_period(lot, rec.get("period", "")),
            str(rec.get("time", "") or "—").strip())
        if nums:
            txt += " ｜ 开奖：%s" % nums
        lbl.config(text=txt)

    @staticmethod
    def _prize_tier_lines(rules, lot):
        """官方奖级表逐档一行渲染。JS-20261203-29。

        原来整张表用 "｜" 挤成一行文字，对奖台右侧留下大片空白、7 个档位也很难读。
        这里按规则真源逐档输出（load_rules() 是 {"schema":…, "rules":{彩种:…}} 的包装
        结构，必须先解包取该彩种），一档一行，既填满空间又不用编数据。
        """
        spec = rules if isinstance(rules, dict) else {}
        if isinstance(spec.get("rules"), dict):
            spec = spec["rules"].get(lot) or {}
        out = []
        for t in (spec.get("tiers") or []):
            tier = str(t.get("tier") or "").strip()
            cond = str(t.get("cond") or "").strip()
            pv = t.get("prize")
            if isinstance(pv, (int, float)):
                ptxt = f"¥{int(pv):,}"
            elif pv == "浮动":
                mn = t.get("min")
                ptxt = f"浮动（保底 ¥{int(mn):,}）" if isinstance(mn, (int, float)) else "浮动"
            else:
                ptxt = str(pv or "浮动")
            out.append(f"{tier} ｜ {cond} ｜ {ptxt}")
        return out

    def _pq_fill_tiers(self, rules, lot):
        """把奖级表填进表格（JS-20261203-30）。空规则时清空表格，不留旧数据。"""
        t = getattr(self, "_pq_tree", None)
        if t is None or not t.winfo_exists():
            return
        try:
            for i in t.get_children():
                t.delete(i)
            for line in self._prize_tier_lines(rules, lot):
                parts = [p.strip() for p in line.split("｜")]
                while len(parts) < 3:
                    parts.append("")
                t.insert("", tk.END, values=tuple(parts[:3]))
        except Exception as e:
            logger.warning("[对奖台] 奖级表填充失败: %s", e)

    def _pq_query(self):
        """显示当前期奖级对照（开奖号码在左侧表里，这里不重复显示）。"""
        try:
            lot, arr, rules = self._pq_load()
            rec = find_draw_record(arr, self._pq_period_var.get())
            self._pq_set_context(lot, rec)
            if rec is None:
                self._pq_result.config(
                    text="查无此期（期号写法见左侧开奖表，如 2026137）",
                    fg=ModernTheme.COPPER)
                if getattr(self, "_pq_verdict", None) is not None:
                    self._pq_verdict.config(text="查无此期", fg=ModernTheme.COPPER)
                self._pq_fill_tiers({}, lot)
                return
            # JS-20261203-30：奖级进表格（撑满宽度），下面只留对奖结果
            self._pq_fill_tiers(rules, lot)
            self._pq_result.config(text="", fg=ModernTheme.TEXT_SECONDARY)
            if getattr(self, "_pq_verdict", None) is not None:
                self._pq_verdict.config(text="输入你的号码后点「对一对」",
                                        fg=ModernTheme.TEXT_MUTED)
            self._pq_highlight_tier(None)
        except Exception as e:
            self._pq_result.config(text="查询失败：%s" % str(e)[:120],
                                   fg=ModernTheme.COPPER)
            logger.warning("[对奖台] 查询失败: %s", e)

    def _pq_judge(self, pred_type=None):
        """拿"我的号码"对最近查询的那期开奖，按官方奖级判定。

        JS-20261209-06：结果不再只写一行小字——大字判定 + 命中明细 + 奖级行高亮，
        让用户不用在 6 行规则表里自己找"我中了哪档"。
        JS-20261219-01：从预测表带入的号码保留原投注类型（直选/组选），
        手动输入的未知类型按直选严格口径判，不再把顺序错误判成组六。
        """
        try:
            lot, arr, rules = self._pq_load()
            rec = find_draw_record(arr, self._pq_period_var.get())
            if rec is None:
                self._pq_verdict.config(text="请先查到一期开奖，再对奖",
                                        fg=ModernTheme.COPPER)
                return
            my = self._pq_my_var.get().strip()
            if not my:
                self._pq_verdict.config(text="请先输入你的号码", fg=ModernTheme.COPPER)
                self._pq_result.config(text="")
                return
            if pred_type is None and getattr(self, "_pq_last_my", None) == my:
                pred_type = getattr(self, "_pq_last_type", None)
            from utils.lottery_prize import judge_prize
            r = judge_prize(lot, my, rec.get("nums", ""), rules=rules,
                            pred_type=pred_type)
            self._pq_set_context(lot, rec)
            self._pq_fill_tiers(rules, lot)
            status = r.get("status")
            tier = r.get("tier")
            if status == "win":
                prize = r.get("prize")
                if isinstance(prize, (int, float)):
                    amt = "¥%s" % format(int(prize), ",")
                elif prize == "浮动":
                    amt = "浮动（金额以官方为准）"
                else:
                    amt = "待核"
                self._pq_verdict.config(
                    text="✅ 命中 %s · %s" % (tier or "奖级", amt),
                    fg=ModernTheme.JADE)
            elif status == "lose":
                self._pq_verdict.config(text="❌ 未中奖（按官方奖级判定）",
                                        fg=ModernTheme.COPPER)
            elif status == "not_applicable":
                self._pq_verdict.config(text="该玩法判不了（不猜）",
                                        fg=ModernTheme.TEXT_MUTED)
            elif status == "no_rule":
                self._pq_verdict.config(text="该彩种暂无官方奖级规则",
                                        fg=ModernTheme.TEXT_MUTED)
            else:
                self._pq_verdict.config(text="无法判定", fg=ModernTheme.TEXT_MUTED)
            self._pq_result.config(text=self._pq_hit_text(lot, my, rec.get("nums", "")),
                                   fg=ModernTheme.TEXT_SECONDARY)
            self._pq_highlight_tier(tier if status == "win" else None)
        except Exception as e:
            self._pq_result.config(text="对奖失败：%s" % str(e)[:120],
                                   fg=ModernTheme.COPPER)
            logger.warning("[查奖] 对奖失败: %s", e)

    @staticmethod
    def _pq_hit_text(lot, my, actual):
        """命中明细（主区/副区各中几个），只描述，不改判定。"""
        try:
            from engines.crowd_avoid import parse_nums
            mf, mb = parse_nums(my, lot)
            af, ab = parse_nums(actual, lot)
            if not mf or not af:
                return ""
            txt = "你的号：主区命中 %d 个" % len(set(mf) & set(af))
            if mb and ab:
                txt += " · 副区命中 %d 个" % len(set(mb) & set(ab))
            return txt
        except Exception:
            return ""

    def _pq_highlight_tier(self, tier):
        """把命中的奖级行高亮并滚到可见处；未中奖则清掉所有高亮。"""
        tree = getattr(self, "_pq_tree", None)
        if tree is None or not tree.winfo_exists():
            return
        try:
            tree.tag_configure("hit", background=ModernTheme.BG_ACTIVE,
                               foreground=ModernTheme.GOLD)
            for iid in tree.get_children():
                tree.item(iid, tags=())
            if not tier:
                return
            for iid in tree.get_children():
                vals = tree.item(iid, "values")
                if vals and str(vals[0]).strip() == str(tier).strip():
                    tree.item(iid, tags=("hit",))
                    tree.see(iid)
                    break
        except Exception as e:
            logger.warning("[对奖台] 奖级高亮失败: %s", e)

    def _pq_from_prediction(self):
        """右键主表预测 → 直接送进对奖台（彩种/期号/号码一次带齐）。"""
        try:
            sel = self.tree.selection()
            if not sel:
                return
            vals = self.tree.item(sel[0], "values")
            if not vals or len(vals) < 3:
                return
            period, lot, nums = str(vals[0]), str(vals[1]), str(vals[2])
            self._pq_lot_var.set(lot)
            self._pq_period_var.set(period)
            self._pq_my_var.set(nums)
            # JS-20261219-01：带上该预测的投注类型（直选用直选口径、组选类用组选口径）
            _ptype = ""
            try:
                for _p in reversed(self.preds):
                    if (str(_p.get("lot") or "") == lot
                            and str(_p.get("period") or "") == period
                            and str(_p.get("nums") or "") == nums):
                        _ptype = str(_p.get("type") or "")
                        break
            except Exception as e:
                logger.debug("[对奖台] 查预测类型失败(按未知类型判): %s", e)
            self._pq_last_my = nums
            self._pq_last_type = _ptype
            # 对奖台在第一页签：如果用户正停在「方案对照」，先切回来
            try:
                self._bottom_nb.select(self._bottom_nb.tabs()[0])
            except Exception as e:
                logger.debug("[对奖台] 切回第一页签失败: %s", e)
            self._pq_query()
            self._pq_judge(_ptype or None)
            self.log("🎯 已把 %s 第%s期「%s」送去对奖台" % (lot, period, nums))
        except Exception as e:
            logger.warning("[对奖台] 从预测带入失败: %s", e)

    # ------------------------------------------------------------------
    # 双击查看详情
    # ------------------------------------------------------------------
    def _on_tree_double_click(self, event):
        """双击查看详情（含号码球可视化）"""
        item = self.tree.identify_row(event.y)
        if not item:
            return
        vals = self.tree.item(item, 'values')
        if not vals:
            return

        top = tk.Toplevel(self.root)
        top.title("预测详情")
        # JS-20261130-12：信息区对齐全部列后高度变长，写死 420 会截断底部；
        # 只保底宽度，高度跟随内容（与避撞弹窗同一做法）。
        top.minsize(560, 0)
        top.resizable(False, False)
        top.configure(bg=ModernTheme.BG_DEEP)
        top.transient(self.root)
        top.grab_set()

        T = ModernTheme
        lot = str(vals[1])
        nums_str = str(vals[2])
        ptype = str(vals[3])

        # ===== 号码球可视化区域 =====
        ball_frame = tk.Frame(top, bg=T.BG_DEEP)
        ball_frame.pack(fill=tk.X, padx=16, pady=(16, 8))

        tk.Label(ball_frame, text=f"{lot} · {ptype}", font=(T.FONT_FAMILY, 12, 'bold'),
                 fg=T.TEXT_PRIMARY, bg=T.BG_DEEP).pack(anchor='w')

        canvas = tk.Canvas(ball_frame, bg=T.BG_CARD, height=70, highlightthickness=0)
        canvas.pack(fill=tk.X, pady=8)

        # 解析号码并确定颜色
        balls = []  # [(number_str, color)]
        parts = nums_str.split("+")
        front_str = parts[0]
        back_str = parts[1] if len(parts) > 1 else ""

        # 提取前区数字
        import re
        front_nums = re.findall(r'\d+', front_str)
        back_nums = re.findall(r'\d+', back_str) if back_str else []

        # JS-20261130-12：命中的号码球用金圈标出（用户要求"把中的号码用颜色
        # 标出来"）。按 期号+彩种+号码 找到预测库原始记录算交集；
        # 找不到就退化为不上圈（不编命中）。
        hit_front, hit_back = set(), set()
        try:
            pred_row = next((q for q in self.preds
                             if str(q.get("period", "")) == str(vals[0])
                             and str(q.get("lot", "")) == lot
                             and str(q.get("nums", "")) == nums_str), None)
            if pred_row:
                _mf, _mb = matched_parts(pred_row)
                hit_front, hit_back = set(_mf), set(_mb)
        except Exception:
            hit_front, hit_back = set(), set()

        if lot in ("双色球",):
            for n in front_nums:
                balls.append((n, T.COPPER))   # 前区红球 → 赤铜（暖红替代）
            for n in back_nums:
                balls.append((n, T.ICE))      # 后区蓝球 → 冰水蓝
        elif lot in ("大乐透",):
            for n in front_nums:
                balls.append((n, T.COPPER))   # 前区 → 赤铜
            for n in back_nums:
                balls.append((n, T.ICE))      # 后区 → 冰水蓝
        elif lot in ("福彩3D", "排列三"):
            # 七色映射：组六→墨绿金, 组三→香槟金, 豹子→赤铜, 直选→冰蓝, 组六复式→冰蓝淡
            color_map = {"组六": T.JADE, "组三": T.GOLD, "豹子": T.COPPER,
                         "直选": T.ICE, "组六复式": T.ICE_BRIGHT}
            c = color_map.get(ptype, T.JADE)
            for n in front_nums:
                balls.append((n, c))
        elif lot == "七星彩":
            for n in front_nums:
                balls.append((n, T.ICE))       # 前区 → 冰水蓝
            for n in back_nums:
                balls.append((n, T.GOLD))      # 特别号 → 香槟金
        else:
            # 默认：前区墨绿金，后区冰蓝
            for n in front_nums:
                balls.append((n, T.JADE))
            for n in back_nums:
                balls.append((n, T.ICE))

        # 绘制号码球（命中的球加金圈描边）
        x_start = 15
        ball_r = 16
        gap = 6
        for i, (num, color) in enumerate(balls[:15]):  # 最多画15个球
            cx = x_start + i * (ball_r * 2 + gap) + ball_r
            cy = 35
            n_int = int(num) if str(num).isdigit() else None
            is_hit = (n_int in hit_front) if i < len(front_nums) \
                else (n_int in hit_back)
            canvas.create_oval(cx - ball_r, cy - ball_r, cx + ball_r, cy + ball_r,
                               fill=color, outline=(T.GOLD if is_hit else ''),
                               width=3 if is_hit else 0)
            canvas.create_text(cx, cy, text=num, fill='white',
                               font=(T.FONT_FAMILY, 10, 'bold'))
        # JS-20261130-12：图例——金圈只在有命中时出现，不占常驻空间
        if hit_front or hit_back:
            tk.Label(ball_frame, text="金圈 = 该号码与开奖号相同（中的号码）",
                     font=(T.FONT_FAMILY, 9), fg=T.GOLD,
                     bg=T.BG_DEEP).pack(anchor='w', pady=(0, 4))

        # ===== 信息区 =====
        info_frame = tk.Frame(top, bg=T.BG_DEEP)
        info_frame.pack(fill=tk.X, padx=16, pady=4)
        # JS-20261130-12：标题从列定义派生（单一真源）。原来手写 8 个标题
        # 与表格 12 列错位（SQI 被标成「命中」、命中数被标成「状态」），
        # 且后 4 列（撞号风险/奖金参考等）全部漏掉——按列定义对齐后自动补全。
        labels = [_t for _c, _t, _w in PRED_TABLE_COLUMNS]
        for i, (label, val) in enumerate(zip(labels, vals)):
            tk.Label(info_frame, text=f"{label}:", font=(T.FONT_FAMILY, 10, 'bold'),
                     fg=T.GOLD, bg=T.BG_DEEP).grid(
                row=i, column=0, sticky='w', padx=4, pady=3)
            tk.Label(info_frame, text=str(val), font=(T.FONT_FAMILY, 10),
                     fg=T.TEXT_PRIMARY, bg=T.BG_DEEP, wraplength=350, justify=tk.LEFT).grid(
                row=i, column=1, sticky='w', padx=8, pady=3)

        # 复制按钮（金色系）
        tk.Button(top, text="复制号码", font=(T.FONT_FAMILY, 10),
                  fg=T.DEEP, bg=T.GOLD, bd=0, padx=20, pady=6,
                  cursor='hand2',
                  command=lambda: self._safe_copy(nums_str)).pack(pady=10)

    # ------------------------------------------------------------------
    # 公告栏（JS-20261201-08：公告栏 UI 已删——与「各彩种最新开奖」完全重复。
    # 方法保留为兼容空操作，外部调用不会崩）
    # ------------------------------------------------------------------
    def toggle_notice(self):
        """公告栏已删除：无操作（兼容保留）"""

    def _find_log_frame(self):
        """查找日志区域frame（兼容方法）"""
        return getattr(self, '_log_frame', None)

    def clear_notice_text(self):
        """公告栏已删除：无操作（兼容保留）"""

    def update_notice(self, text):
        """公告栏已删除：无操作（兼容保留；公告内容由开奖速览承担）"""

    def _refresh_notice_from_data(self):
        """刷新开奖速览与顶部概览卡（原公告栏内容与速览重复，已并入速览）"""
        try:
            self._refresh_draw_overview()  # 各彩种最新开奖（原公告内容的真源）
            self._refresh_overview()       # 顶部概览卡同步刷新
        except Exception as e:
            self.log(f"开奖速览刷新失败: {e}", "WARNING")

    # ------------------------------------------------------------------
    # 导入彩票数据
    # ------------------------------------------------------------------
    def import_lottery_data(self):
        """弹出导入窗口，用LotteryDataImporter.parse_and_save"""
        top = tk.Toplevel(self.root)
        top.title("导入开奖数据")
        top.geometry("600x450")
        top.configure(bg=ModernTheme.BG_DEEP)
        top.transient(self.root)
        top.grab_set()

        T = ModernTheme
        tk.Label(top, text="粘贴开奖数据文本（支持多种格式）", font=(T.FONT_FAMILY, 11, 'bold'),
                 fg=T.COLOR_PRIMARY, bg=T.BG_DEEP).pack(pady=8)

        text_area = scrolledtext.ScrolledText(top, font=(T.FONT_FAMILY, 10),
                                              bg=T.BG_INPUT, fg=T.TEXT_PRIMARY,
                                              insertbackground=T.TEXT_PRIMARY,
                                              bd=0, wrap=tk.WORD)
        text_area.pack(fill=tk.BOTH, expand=True, padx=12, pady=4)
        # Text 原生不支持 Ctrl+A，手动补全选绑定（JS-20260804-06）
        text_area.bind('<Control-a>', lambda e: (
            text_area.tag_add('sel', '1.0', 'end-1c'), 'break'))
        text_area.bind('<Control-A>', lambda e: (
            text_area.tag_add('sel', '1.0', 'end-1c'), 'break'))

        result_label = tk.Label(top, text="", font=(T.FONT_FAMILY, 9),
                                fg=T.TEXT_SECONDARY, bg=T.BG_DEEP)
        result_label.pack(pady=4)

        def do_import():
            text = text_area.get("1.0", tk.END).strip()
            if not text:
                result_label.config(text="请先粘贴数据", fg=T.COLOR_RED)
                return
            try:
                imported, errors = LotteryDataImporter.parse_and_save(text)
                if imported > 0:
                    result_label.config(
                        text=f"成功导入 {imported} 条记录" +
                             (f"，{len(errors)} 条失败" if errors else ""),
                        fg=T.SUCCESS)
                    self.log(f"数据导入完成: 成功{imported}条, 失败{len(errors)}条")
                    Data.invalidate_cache()
                else:
                    result_label.config(text="未识别到有效数据", fg=T.COLOR_RED)
                    self.log("数据导入失败: 未识别到有效数据", "WARNING")
            except Exception as e:
                result_label.config(text=f"导入异常: {e}", fg=T.COLOR_RED)
                self.log(f"数据导入异常: {e}", "ERROR")

        tk.Button(top, text="解析并保存", font=(T.FONT_FAMILY, 10, 'bold'),
                  fg=T.TEXT_PRIMARY, bg=T.COLOR_PRIMARY, bd=0, padx=24, pady=8,
                  cursor='hand2', command=do_import).pack(pady=8)

    # ------------------------------------------------------------------
    # 热度统计
    # ------------------------------------------------------------------
    def show_hot_stats(self, lot=None):
        """显示近30期热度统计

        Args:
            lot: 指定彩种。为None时使用当前选择。
        """
        if lot is None:
            lot = self.lot_var.get()
        if not lot:
            messagebox.showwarning("提示", "请选择彩种")
            return

        arr = Data.load(lot)
        if not arr or len(arr) < 5:
            messagebox.showwarning("提示", f"{lot} 数据不足，无法统计")
            return

        # 取近30期
        recent = arr[-30:]
        from collections import Counter

        # 统计号码频率
        freq = Counter()
        rule = LOTTERY_RULES.get(lot, {})
        red_rule = rule.get("red", (0, 99))
        if isinstance(red_rule[0], tuple):
            rmin, rmax = 0, max(r[1] for r in red_rule)
        else:
            rmin, rmax = red_rule[0], red_rule[1]

        for d in recent:
            nums_str = str(d.get("nums", ""))
            reds_str = nums_str.split("+")[0] if "+" in nums_str else nums_str
            nums = [n for n in parse_reds(reds_str) if rmin <= n <= rmax]
            freq.update(nums)

        # 蓝球统计（如有）
        blue_freq = Counter()
        blue_rule = rule.get("blue")
        if blue_rule:
            bmin, bmax, _ = blue_rule
            for d in recent:
                nums_str = str(d.get("nums", ""))
                if "+" in nums_str:
                    blues = [n for n in parse_reds(nums_str.split("+")[1]) if bmin <= n <= bmax]
                    blue_freq.update(blues)

        # 创建统计窗口
        top = tk.Toplevel(self.root)
        top.title(f"{lot} 热度统计 (近{len(recent)}期)")
        top.geometry("550x500")
        top.configure(bg=ModernTheme.BG_DEEP)
        top.transient(self.root)

        T = ModernTheme
        tk.Label(top, text=f"{lot} 近{len(recent)}期热度统计", font=(T.FONT_FAMILY, 13, 'bold'),
                 fg=T.COLOR_PRIMARY, bg=T.BG_DEEP).pack(pady=8)

        # 热号 Top 10
        hot_nums = freq.most_common(10)
        hot_str = "  ".join(f"{n:02d}({c}次)" for n, c in hot_nums) if hot_nums else "无"
        tk.Label(top, text=f"热号 Top10:\n{hot_str}", font=(T.FONT_FAMILY, 10),
                 fg=T.COLOR_RED, bg=T.BG_DEEP, justify=tk.LEFT, anchor='w').pack(
            fill=tk.X, padx=20, pady=4)

        # 冷号 Bottom 10
        all_possible = list(range(rmin, rmax + 1))
        cold_nums = sorted(all_possible, key=lambda x: freq.get(x, 0))[:10]
        cold_str = "  ".join(f"{n:02d}({freq.get(n, 0)}次)" for n in cold_nums)
        tk.Label(top, text=f"冷号 Top10:\n{cold_str}", font=(T.FONT_FAMILY, 10),
                 fg=T.COLOR_PRIMARY, bg=T.BG_DEEP, justify=tk.LEFT, anchor='w').pack(
            fill=tk.X, padx=20, pady=4)

        # 蓝球统计
        if blue_freq:
            blue_hot = blue_freq.most_common(5)
            blue_str = "  ".join(f"{n:02d}({c}次)" for n, c in blue_hot)
            tk.Label(top, text=f"蓝球热号 Top5:\n{blue_str}", font=(T.FONT_FAMILY, 10),
                     fg=T.COLOR_SECONDARY, bg=T.BG_DEEP, justify=tk.LEFT, anchor='w').pack(
                fill=tk.X, padx=20, pady=4)

        # 近5期开奖
        tk.Label(top, text="近5期开奖:", font=(T.FONT_FAMILY, 10, 'bold'),
                 fg=T.TEXT_SECONDARY, bg=T.BG_DEEP, anchor='w').pack(
            fill=tk.X, padx=20, pady=(8, 2))
        for d in recent[-5:]:
            per = fmt_period(lot, d["period"])
            nums = format_display(lot, d.get("nums", ""))
            tk.Label(top, text=f"  第{per}期: {nums}", font=(T.FONT_FAMILY, 9),
                     fg=T.TEXT_PRIMARY, bg=T.BG_DEEP, anchor='w').pack(
                fill=tk.X, padx=20)

        self.log(f"已显示 {lot} 近{len(recent)}期热度统计")

    # ------------------------------------------------------------------
    # 预算更新
    # ------------------------------------------------------------------
    def _update_budget(self, value):
        """更新预算

        Args:
            value: 预算值字符串
        """
        try:
            budget = int(value)
            if budget < 2:
                budget = 2
                messagebox.showwarning("提示", "预算不能低于2元")
            if budget > MAX_BUDGET_LIMIT:
                budget = MAX_BUDGET_LIMIT
                messagebox.showwarning("提示", f"预算不能超过{MAX_BUDGET_LIMIT}元")
            self.max_budget = budget
            self.budget_entry_var.set(str(budget))
            self.log(f"预算已更新: {budget}元")
            # JS-20261203-01：立刻显示这笔钱意味着多少注/头奖多 unlikely
            self._refresh_budget_reality(budget)
        except (ValueError, TypeError):
            self.budget_entry_var.set(str(self.max_budget))
            self.log("预算输入无效，已恢复默认值", "WARNING")

    def _refresh_budget_reality(self, budget=None):
        """预算旁的诚实提示：能买几注、头奖仍不中多少（真源，不吓唬不诱导）。"""
        lbl = getattr(self, "_budget_prob_label", None)
        if lbl is None or not lbl.winfo_exists():
            return
        try:
            lot = (self.lot_var.get() if hasattr(self, "lot_var") else "双色球")
            txt = budget_reality_text(budget if budget is not None else self.max_budget,
                                      lot=lot)
            lbl.config(text=txt or "")
        except Exception as e:
            logger.warning("[预算提示] 刷新失败: %s", e)

    # ------------------------------------------------------------------
    # 走势图
    # ------------------------------------------------------------------
    def show_trend_chart(self, lot=None):
        """显示走势图（matplotlib）

        Args:
            lot: 指定彩种。为None时使用当前选择。
        """
        if lot is None:
            lot = self.lot_var.get()
        if not lot:
            messagebox.showwarning("提示", "请选择彩种")
            return

        if not MATPLOTLIB_AVAILABLE:
            messagebox.showwarning("提示", "matplotlib 未安装，无法绘制走势图")
            self.log("matplotlib 不可用，走势图功能不可用", "WARNING")
            return

        arr = Data.load(lot)
        if not arr or len(arr) < 5:
            messagebox.showwarning("提示", f"{lot} 数据不足，无法绘制走势图")
            return

        # 取近50期
        recent = arr[-50:]
        rule = LOTTERY_RULES.get(lot, {})
        red_rule = rule.get("red", (0, 99))
        if isinstance(red_rule[0], tuple):
            rmin, rmax = 0, max(r[1] for r in red_rule)
        else:
            rmin, rmax = red_rule[0], red_rule[1]

        # 计算每期和值
        sums = []
        periods = []
        freq = {}
        for d in recent:
            nums_str = str(d.get("nums", ""))
            reds_str = nums_str.split("+")[0] if "+" in nums_str else nums_str
            nums = [n for n in parse_reds(reds_str) if rmin <= n <= rmax]
            sums.append(sum(nums))
            periods.append(d["period"])
            for n in nums:
                freq[n] = freq.get(n, 0) + 1

        # 创建图表（七色暗色体系）
        fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(10, 7))
        fig.patch.set_facecolor(ModernTheme.DEEP)  # 深海墨蓝底
        fig.suptitle(f"{lot} 走势分析 (近{len(recent)}期)", fontsize=14,
                     fontweight='bold', color=ModernTheme.INK)

        # 子图1: 和值走势
        ax1.set_facecolor(ModernTheme.DEEP)
        ax1.plot(range(len(sums)), sums, color=ModernTheme.ICE,   # 冰水蓝主线
                 linewidth=1.5, marker='o', markersize=3, label='和值')
        # 均线
        if len(sums) >= 5:
            ma5 = []
            for i in range(len(sums)):
                start = max(0, i - 4)
                ma5.append(sum(sums[start:i + 1]) / (i - start + 1))
            ax1.plot(range(len(sums)), ma5, color=ModernTheme.GOLD,  # 香槟金均线
                     linewidth=1.5, linestyle='--', label='MA5')
        ax1.set_title("和值走势", fontsize=11, color=ModernTheme.INK)
        ax1.set_xlabel("期数", color=ModernTheme.INK)
        ax1.set_ylabel("和值", color=ModernTheme.INK)
        ax1.tick_params(colors=ModernTheme.INK)
        ax1.legend(loc='upper right', facecolor=ModernTheme.CARD_BG,
                   edgecolor=ModernTheme.GOLD, labelcolor=ModernTheme.INK)
        ax1.grid(True, alpha=0.15, color=ModernTheme.GOLD)

        # 子图2: 号码频率
        ax2.set_facecolor(ModernTheme.DEEP)
        sorted_freq = sorted(freq.items())
        nums_list = [f"{n:02d}" for n, _ in sorted_freq]
        counts_list = [c for _, c in sorted_freq]
        # 七色映射：高频→赤铜, 中频→冰蓝, 低频→灰蓝
        colors = [ModernTheme.COPPER if c >= max(counts_list) * 0.7
                  else ModernTheme.ICE if c >= max(counts_list) * 0.4
                  else ModernTheme.SLATE for c in counts_list]
        ax2.bar(nums_list, counts_list, color=colors, edgecolor='none')
        ax2.set_title("号码出现频率", fontsize=11, color=ModernTheme.INK)
        ax2.set_xlabel("号码", color=ModernTheme.INK)
        ax2.set_ylabel("出现次数", color=ModernTheme.INK)
        ax2.tick_params(axis='x', rotation=45, labelsize=7, colors=ModernTheme.INK)
        ax2.tick_params(axis='y', colors=ModernTheme.INK)
        ax2.grid(True, alpha=0.15, axis='y', color=ModernTheme.GOLD)

        plt.tight_layout()

        # 显示图表
        top = tk.Toplevel(self.root)
        top.title(f"{lot} 走势图")
        top.geometry("800x600")
        top.transient(self.root)

        from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
        canvas = FigureCanvasTkAgg(fig, master=top)
        canvas.draw()
        canvas.get_tk_widget().pack(fill=tk.BOTH, expand=True)

        self.log(f"已显示 {lot} 走势图")

    # ------------------------------------------------------------------
    # 启动足彩独立窗口
    # ------------------------------------------------------------------
    def _launch_football(self):
        """启动足彩独立窗口"""
        try:
            top = tk.Toplevel(self.root)
            top.title("金水谣足彩预测系统")
            top.geometry("1280x800")
            top.configure(bg=ModernTheme.BG_DEEP)

            from jinshuiyao.football_gui import FootballApp
            FootballApp(top)
            self.log("足彩窗口已启动")
        except ImportError:
            messagebox.showerror("错误", "足彩模块未安装")
            self.log("足彩模块导入失败", "ERROR")
        except Exception as e:
            messagebox.showerror("错误", f"启动足彩失败: {e}")
            self.log(f"启动足彩失败: {e}", "ERROR")

    # ------------------------------------------------------------------
    # 异步抓取数据
    # ------------------------------------------------------------------
    def fetch_all(self):
        """异步抓取所有彩种数据"""
        self.log("开始抓取数据...")
        self.set_btns_state('disabled')
        threading.Thread(target=self._fetch_job, daemon=True).start()

    def _fetch_job(self):
        """抓取数据工作线程"""
        lots = LOT_ALL if LOT_ALL else ["双色球", "大乐透", "福彩3D", "排列三", "七乐彩", "快乐8"]
        success_count = 0
        fail_count = 0
        for lot in lots:
            try:
                self.log(f"正在抓取 {lot}...")
                ok, data = self.fetcher.fetch(lot)
                if ok:
                    count = len(data) if data else 0
                    self.log(f"✅ {lot} 抓取成功，共 {count} 条记录")
                    success_count += 1
                    if self.fetcher.last_error:
                        self.log(f"   {self.fetcher.last_error}", "WARNING")
                else:
                    self.log(f"❌ {lot} 抓取失败", "WARNING")
                    fail_count += 1
            except Exception as e:
                self.log(f"❌ {lot} 抓取异常: {e}", "ERROR")
                fail_count += 1

        # 刷新缓存
        Data.invalidate_cache()
        self.log(f"数据抓取完成: 成功 {success_count} 个彩种, 失败 {fail_count} 个")

        # 更新公告栏：抓取成功后刷新各彩种最新开奖汇总
        if success_count > 0:
            self.root.after(0, self._refresh_notice_from_data)

        self.set_btns_state('normal')

    # ------------------------------------------------------------------
    # 生成预测
    # ------------------------------------------------------------------
    def gen_one(self):
        """生成预测

        使用 PredictionService 生成预测，结果添加到 preds 和 tree。
        """
        lot = self.lot_var.get()
        if not lot:
            messagebox.showwarning("提示", "请选择彩种")
            return

        # 更新引擎状态
        for eng in self.ENGINE_LIST:
            self.engine_states[eng] = self.tc[eng].get()

        # 更新预算
        try:
            self.max_budget = int(self.budget_entry_var.get())
        except (ValueError, TypeError):
            self.max_budget = DEFAULT_MAX_BUDGET

        # 方案名（选「自动」时按大脑权重逐彩种匹配）
        scheme = self._resolve_scheme(lot)

        # 期号
        per_value = self.per_var.get().strip() or None

        self.log(f"开始生成 {lot} 预测 (方案: {scheme})...")
        self.set_btns_state('disabled')

        def _do_gen():
            try:
                svc = PredictionService(
                    killer=self.killer,
                    evolve=self.evolve,
                    # JS-20261002-20：此前漏传 brain，导致 self.brain=None，
                    # _apply_brain_adjustments 因守卫整段跳过 → 大脑学到的
                    # digit_bias 从未影响出号，"点今日预测还是旧数据"。
                    brain=self.brain,
                    engine_states=self.engine_states,
                    hot_window=self.hot_window,
                    on_log=self.log
                )
                result = svc.generate(
                    lot,
                    play_plan=self.play_plan,
                    scheme=scheme,
                    hot_window=None,
                    per_value=per_value,
                    vote_value=self.vote_var.get(),
                    merge_single=self.merge_var.get(),
                    coverage_single=self.coverage_var.get()
                )

                if result["success"]:
                    now_str = datetime.datetime.now().strftime('%Y-%m-%d %H:%M')
                    per = result.get("period", "")
                    # SQI 信号质量指数档位（诚实：仅反映信号清晰度，非中奖概率）
                    sqi = result.get("confidence", {}) or {}
                    sqi_level = sqi.get("level", "unknown")
                    sqi_score = sqi.get("score")
                    _SQI_LABEL = {"strong": "强", "medium": "中", "weak": "弱", "unknown": "-"}
                    sqi_display = _SQI_LABEL.get(sqi_level, "-") if sqi_score is None \
                        else f"{_SQI_LABEL.get(sqi_level, '-')}{sqi_score}"
                    # 按玩法类型分别记录，界面可区分单注/复式/胆拖
                    # JS-20261219-01：与自动补点/服务端共用 build_entries（含 3D 类型细化、
                    # 撞号/成本标记、5 元组去重）
                    new_entries, _dup = _build_entries(
                        result, scheme, existing=self.preds, now_str=now_str)
                    with self._lock:
                        self.preds.extend(new_entries)
                    total_count = len(new_entries)

                    self.save_preds()
                    self.refresh_pred_panel()
                    self.log(f"{lot} 预测生成完成，共 {total_count} 注 | SQI={sqi_display}")
                    rf = result.get("ref_features")
                    if rf and rf.get("supported"):
                        sm = rf.get("summary", {})
                        self.log(f"📊 {lot} 多维参考: 和值均{sm.get('和值均值')} 跨度均{sm.get('跨度均值')} 覆盖{rf.get('feature_coverage')}%", "DEBUG")
                    # 诚实声明：SQI 仅反映信号清晰度，非中奖概率
                    self.log("SQI说明：信号质量指数仅反映模型信号清晰度与数据质量，非中奖概率。彩票本质近随机。")

                    # JS-20261203-55：旧"参考池"已退役——只写不读、67条6月垃圾数据，
                    # 真正的选号档案在 predictions.json（带开奖号+命中数、自动对照）。
                    # 不再往参考池写任何数据；这里保留注释说明，避免以后有人接回死链。
                else:
                    err = result.get("error", "未知错误")
                    self.log(f"⚠️ {lot} 预测生成失败: {err}", "WARNING")
                    if err in ("无数据",):
                        self.log("请先抓取数据或导入数据", "INFO")

            except Exception as e:
                self.log(f"生成预测异常: {e}", "ERROR")
                import traceback
                self.log(traceback.format_exc(), "ERROR")
            finally:
                self.set_btns_state('normal')

        # 在线程中执行，避免阻塞UI
        threading.Thread(target=_do_gen, daemon=True).start()

    # ------------------------------------------------------------------
    # 玩法计划生成
    # ------------------------------------------------------------------
    def _make_play_plan(self, lot=None):
        """生成玩法计划（3单+1复+1胆拖）（薄委托）"""
        return _make_play_plan_ext(lot)

    # ------------------------------------------------------------------
    # 今日预测
    # ------------------------------------------------------------------
    def today(self):
        """预测今日开奖的所有彩种"""
        if self._lock.locked():
            self.log("已有任务在运行，请稍后再试", "WARNING")
            return
        self._start_today()

    def _start_today(self, only_lots=None, auto_date=None):
        """启动今日预测线程——手点与自动补点共用同一条链路（JS-20261216-02）。"""
        per_value = self.per_var.get().strip()
        vote_value = self.vote_var.get()
        threading.Thread(
            target=self._today_job,
            args=(per_value, None, vote_value, only_lots, auto_date),
            daemon=True,
        ).start()

    def _auto_today_tick(self, now=None):
        """JS-20261216-02：19:30~21:00 检查今日预测；缺则自动补点（只补缺彩种）。

        判定/状态全在 utils/auto_today.py（纯函数可单测）；这里只负责按判定
        调 _start_today（等价于用户手点「今日预测」，同一 _today_job 链路）。
        """
        try:
            now = now or datetime.datetime.now()
            today = now.strftime("%Y-%m-%d")
            decision = _auto_today.decide(
                now, get_today_lots(), _load_preds_data,
                pid_alive_fn=_auto_today.pid_alive)
            action = decision.get("action")
            key = (today, action)
            if action == "trigger":
                if self._lock.locked():
                    if key not in self._auto_today_logged:
                        self._auto_today_logged.add(key)
                        self.log("⏰ 今日预测待自动补点，但当前有任务在运行，稍后重试", "WARNING")
                else:
                    claim = _auto_today.claim_run(
                        decision["date"], decision["missing"],
                        attempt=decision.get("attempt", 1), now=now)
                    if claim:
                        self._auto_today_logged.discard(key)
                        self.log("⏰ 已到 %s 仍未见今日预测（缺：%s），自动帮您点「今日预测」"
                                 % (now.strftime("%H:%M"), "、".join(decision["missing"])))
                        try:
                            self._start_today(only_lots=decision["missing"],
                                              auto_date=decision["date"])
                        except Exception as se:
                            _auto_today.finish_run(decision["date"], status="failed",
                                                   note="start_failed: %s" % str(se)[:100])
                            self.log("⏰ 自动补点启动失败：%s" % se, "ERROR")
            elif action == "covered" and key not in self._auto_today_logged:
                self._auto_today_logged.add(key)
                self.log("⏰ 已到 %s：今日预测已齐全，无需自动补点" % now.strftime("%H:%M"))
            elif action == "give_up" and key not in self._auto_today_logged:
                self._auto_today_logged.add(key)
                self.log("⏰ 今日预测自动补点已失败 %d 次，停止重试，请手动点「今日预测」"
                         % _auto_today.MAX_ATTEMPTS, "WARNING")
        except Exception as e:
            logger.warning("[自动今日预测] 检查异常（30秒后重试）: %s", e)
        finally:
            try:
                self.root.after(30000, self._auto_today_tick)
            except Exception as e:
                logger.debug("[自动今日预测] 重排下一次检查失败（窗口可能已关闭）: %s", e)

    def _crowd_check_text(self, lot, nums):
        """从独立避撞单注库取该注的开奖核对结果（中不中）。
        不写预测库、不进命中率统计——只把已存的注拿官方奖级规则判一次给界面看。
        """
        try:
            from utils.crowd_ticket_store import load_tickets, check_ticket
            from models.lottery_data import Data
            tickets = [t for t in load_tickets()
                       if isinstance(t, dict) and t.get("lot") == lot
                       and t.get("nums") == nums]
            if not tickets:
                return "待开奖"
            draws = Data.load(lot) or []
            r = check_ticket(tickets[-1], draws)
            status = r.get("status", "待开奖")
            prize = r.get("prize")
            if r.get("tier") and prize:
                return "%s %s" % (status, prize)
            return status
        except Exception:
            return "待开奖"

    def _on_crowd_lot_filter(self, _e=None):
        """避撞单注按彩种筛选：只重渲染明细，不重新生成、不写库。

        保留上一次渲染的「是否带历史留档」开关——筛选不该改变内容形态
        （弹窗里只出今日注时，筛选后也不能突然冒出留档行）。
        """
        try:
            self._render_crowd_bar(
                getattr(self, "_crowd_rows_all", []),
                include_archive=getattr(self, "_crowd_include_archive", True))
        except Exception as e:
            logger.warning("[避撞明细] 按彩种筛选失败(保留原内容): %s", e)

    def _render_crowd_bar(self, rows, include_archive=True):
        """今日避撞单注统一写进底部整行明细（JS-20261130-04）。

        右侧重复的避撞表已删——用户指出"表格下方已有明细，右侧再做一表多余，
        且号码列太窄把快乐8截断"。现在彩种+完整号码+风险+理由+核对全在这一行，
        等宽字体保证20个号的快乐8也一个不缺；不写预测库（铁律）。
        """
        T = ModernTheme
        all_rows = list(rows or [])
        self._crowd_rows_all = all_rows
        self._crowd_include_archive = bool(include_archive)
        sel = ""
        try:
            sel = (self._crowd_lot_var.get() or "").strip()
        except Exception as e:
            logger.debug("[避撞明细] 读取彩种筛选失败(按全部显示): %s", e)
            sel = ""
        rows = filter_crowd_rows(all_rows, sel)
        check_texts = []
        for r in rows:
            lot = str(r.get("彩种", ""))
            nums = str(r.get("号码", "")) or "生成失败"
            check_texts.append(self._crowd_check_text(lot, nums) if nums != "生成失败"
                               else "未生成")
        try:
            if hasattr(self, "_crowd_detail"):
                for w in self._crowd_detail.winfo_children():
                    w.destroy()
                # JS-20261203-04：今日注 + 其余彩种「最近留档」合并铺满 3 列。
                # 右侧原本空一大片（用户反复说「该压缩的不压缩」），现在放真实
                # 留档；留档行颜色淡一档并标日期/下次开奖，不冒充今日新注。
                # 弹窗只出「当前选中彩种」一注时，别把今日面板替换成留档清单
                archive = (build_other_lot_archive_rows(rows)
                           if include_archive else [])
                if sel and sel != _ALL_LOTS_LABEL:
                    archive = [a for a in archive
                               if str(a.get("彩种", "")) == sel]
                if not rows and not archive:
                    tk.Label(self._crowd_detail,
                             text=("「%s」暂无避撞注" % sel
                                   if sel and sel != _ALL_LOTS_LABEL
                                   else "今日无开奖彩种，暂无避撞单注"),
                             bg=T.BG_CARD, fg=T.INK_FAINT,
                             font=(T.FONT_FAMILY, 9)).pack(anchor='w')
                render_items = [(r, False) for r in rows]
                render_items.extend((a, True) for a in archive)
                ncol = crowd_detail_cols(max(self._crowd_detail.winfo_width(),
                                             self._crowd_bar.winfo_width()))
                self._crowd_detail_cols = ncol
                for idx, (r, is_archive) in enumerate(render_items):
                    lot = str(r.get("彩种", ""))
                    nums = str(r.get("号码", "")) or "生成失败"
                    risk = str(r.get("风险", "-"))
                    line = tk.Frame(self._crowd_detail, bg=T.BG_CARD, cursor='hand2')
                    line.grid(row=idx // ncol, column=idx % ncol, sticky='w',
                              padx=(0, 16), pady=1)
                    # 1+1≥2：点避撞注→主表格筛该彩种，避撞号与预测号对照
                    line.bind('<Button-1>',
                              lambda e, l=lot: self._filter_table_by_lot(l))
                    risk_color = {"高": T.COPPER, "中": T.GOLD,
                                  "低": T.JADE}.get(risk, T.INK_DIM)
                    fg_lot = T.TEXT_MUTED if is_archive else T.GOLD
                    fg_num = T.TEXT_MUTED if is_archive else T.ICE
                    # 号码统一按官方格式显示（七星彩 7 位逗号），不截长号
                    shown = (display_crowd_nums(lot, nums)
                             if nums != "生成失败" else nums)
                    tk.Label(line, text=lot, bg=T.BG_CARD, fg=fg_lot,
                             font=(T.FONT_FAMILY, 10, 'bold'), width=8,
                             anchor='w').pack(side=tk.LEFT)
                    tk.Label(line, text=shown, bg=T.BG_CARD, fg=fg_num,
                             font=("Consolas", 10), anchor='w').pack(side=tk.LEFT)
                    if is_archive:
                        tk.Label(line, text=" 留档%s · 下次%s" % (
                            r.get("留档日期", ""), r.get("下次开奖", "")),
                            bg=T.BG_CARD, fg=T.INK_DIM,
                            font=(T.FONT_FAMILY, 8), anchor='w').pack(side=tk.LEFT)
                    else:
                        rep = r.get("报告", {}) or {}
                        reason = self._crowd_reason(rep, risk)
                        tk.Label(line, text=" " + risk, bg=T.BG_CARD, fg=risk_color,
                                 font=(T.FONT_FAMILY, 9), anchor='w').pack(side=tk.LEFT)
                        tk.Label(line, text=" · " + reason[:12], bg=T.BG_CARD,
                                 fg=T.INK_DIM, font=(T.FONT_FAMILY, 8),
                                 anchor='w').pack(side=tk.LEFT)
                        check_text = (check_texts[idx]
                                      if idx < len(check_texts) else "待开奖")
                        if check_text != "待开奖":
                            tk.Label(line, text=" ｜" + check_text, bg=T.BG_CARD,
                                     fg=T.JADE if check_text.startswith("中") else T.TEXT_MUTED,
                                     font=(T.FONT_FAMILY, 8), anchor='w').pack(side=tk.LEFT)
                for c in range(8):
                    self._crowd_detail.columnconfigure(
                        c, weight=1 if c < ncol else 0)
        except Exception as e:
            # JS-20261201：11-28 新增 UI 带进来的静默吞异常，降级显示但留痕
            logger.warning("[避撞明细] 渲染失败(降级继续): %s", e)

    def _relayout_crowd_detail(self, event=None):
        """窗口拉宽/缩窄时只重排避撞明细的列数（JS-20261203-04）。

        不重建控件、不重读库；列数没变就直接返回（幂等），避免 <Configure>
        自己触发自己。旧的列权重一并清掉，否则缩窄后残留空列又留一片白。
        """
        detail = getattr(self, "_crowd_detail", None)
        if detail is None or not detail.winfo_exists():
            return
        try:
            width = (event.width if event is not None
                     and getattr(event, "width", 0) > 1
                     else detail.winfo_width())
            ncol = crowd_detail_cols(width)
            if ncol == getattr(self, "_crowd_detail_cols", None):
                return
            self._crowd_detail_cols = ncol
            lines = [w for w in detail.winfo_children()
                     if isinstance(w, tk.Frame)]
            for i, line in enumerate(lines):
                line.grid(row=i // ncol, column=i % ncol, sticky='w',
                          padx=(0, 16), pady=1)
            for c in range(8):
                detail.columnconfigure(c, weight=1 if c < ncol else 0)
        except Exception as e:
            logger.warning("[避撞明细] 重排列数失败(保留原布局): %s", e)

    def _resolve_scheme(self, lot):
        """把界面选择解析成真正要用的方案（JS-20261203-13）。

        用户问「会不会自己匹配默认还是智能融合」——此前不会，必须手选。
        现在「自动」：按大脑给该彩种的方案权重取最高；但只有明显高于均匀
        （>2 个百分点）才采用，否则回退默认方案——避免拿噪声当依据瞎切。
        """
        name = (self.scheme_var.get() or "").strip()
        if name and name != "自动":
            return name
        try:
            brain = getattr(self, "brain", None)
            w = brain.get_strategy_weights(lot) if brain is not None else {}
            if w:
                best, score = max(w.items(), key=lambda kv: kv[1])
                uniform = 1.0 / len(w)
                # JS-20261203-19：并列判断要用"显示精度"（日志里保留两位小数）。
                # 原来用 1e-9，实际 0.3499 vs 0.3501 只差 0.0002 就判"不并列"，
                # 用户看到"参考=0.35 默认=0.35 却选了参考"，像在乱跳。
                # 并列最高时直接取默认方案，不再看阈值。
                top = [k for k, v in w.items() if abs(v - score) < 0.01]
                if len(top) > 1:
                    best = "默认方案" if "默认方案" in top else sorted(top)[0]
                    self.log("🧠 %s 自动选方案：%s（%s 并列最高，按约定取默认）"
                             % (lot, best, "/".join(sorted(top))))
                    return best
                if score > uniform + 0.02:
                    self.log("🧠 %s 自动选方案：%s（权重 %.2f > 均匀 %.2f）"
                             % (lot, best, score, uniform))
                    return best
                self.log("🧠 %s 自动选方案：默认方案（三套差异不明显 %.2f/%.2f/%.2f）"
                         % (lot, w.get("默认方案", 0), w.get("智能融合", 0),
                            w.get("参考方案", 0)))
        except Exception as e:
            print("[自动方案] 解析失败，回退默认方案: %s" % e)
        return "默认方案"

    def _refresh_period_hint(self):
        """期号框自动填「下期期号」（JS-20261203-11）。

        用户截图反馈：期号框空着，看不出在预测哪一期。这里按当前彩种
        最新开奖期 +1 填入；用户手动改过的值不覆盖。
        """
        try:
            lot = str(self.lot_var.get() or "").strip()
            if not lot or not hasattr(self, "per_var"):
                return
            auto = str(Data.latest(lot) + 1)
            cur = str(self.per_var.get() or "").strip()
            if not cur or cur == getattr(self, "_auto_period", ""):
                self.per_var.set(auto)
                self._auto_period = auto
        except Exception as e:
            print("[期号提示] 自动填期号失败(不影响使用): %s" % e)

    def _update_scheme_hint(self):
        """把当前方案的真实差别写在界面上（JS-20261203-07）。

        三套方案中奖概率完全相同，只是热号窗口与投票不同；写清差别，
        避免用户以为换个名字就能更准。
        """
        lbl = getattr(self, "_scheme_hint", None)
        if lbl is None:
            return
        # JS-20261203-10：这个坑踩过第二次（_refresh_overview 同款）——方法里用 T.xxx
        # 必须先 T = ModernTheme，否则 NameError、启动即崩。已加闸门自动拦。
        T = ModernTheme
        name = (self.scheme_var.get() or "").strip() or "默认方案"
        hints = {
            "自动": "按大脑权重自动选（数据不足回退默认）",
            "默认方案": "热号看近 50 期、不投票：均衡",
            "智能融合": "热号看近 30 期 + 多引擎投票：更贴近期",
            "参考方案": "热号看近 100 期：更稳、偏保守",
        }
        lbl.config(text=hints.get(name, "自定义名 → 按默认方案执行"))
        # 当前方案高亮（JS-20261203-08：按钮组，一眼看出选了哪套）
        for n, b in getattr(self, "_scheme_btns", {}).items():
            on = (n == name)
            b.config(bg=T.BG_ACTIVE if on else T.BG_HOVER,
                     fg=T.TEXT_PRIMARY if on else T.TEXT_SECONDARY,
                     activebackground=T.BG_ACTIVE)

    def _open_brain_console(self):
        """点大脑状态 → 控制台看大脑日报/AI 用量（单一真源取路由）。"""
        from utils.web_tools import CONSOLE_ROUTE
        self._open_web_tool(CONSOLE_ROUTE, "系统·AI·运维控制台")

    def _refresh_brain_status(self):
        """把脑状态刷成真实数字（只读 self.brain.state，不编、不改选号）。"""
        lbl = getattr(self, "_brain_status_label", None)
        if lbl is None or not lbl.winfo_exists():
            return
        try:
            brain = getattr(self, "brain", None)
            state = getattr(brain, "state", None) if brain is not None else None
            gate_stats = None
            try:
                if brain is not None and hasattr(brain, "gate_summary"):
                    gate_stats = brain.gate_summary(LOT_ALL or None)
            except Exception as e:
                logger.debug("[大脑状态] 闸门汇总失败(只影响显示): %s", e)
            lbl.config(text=build_brain_status_text(state, gate_stats))
        except Exception as e:
            logger.warning("[大脑状态] 刷新失败(保留旧值): %s", e)

    # ---- JS-20261202-01 日志标题行数据摘要（真实条数，点一下抓数据）------
    def _refresh_log_data_summary(self):
        lbl = getattr(self, "_log_data_label", None)
        if lbl is None or not lbl.winfo_exists():
            return
        try:
            from models.lottery_data import Data
            parts = []
            for lot in (LOT_ALL or [])[:7]:
                n = len(Data.load(lot) or [])
                parts.append("%s%d" % (lot[:2], n))
            lbl.config(text="本地开奖库：" + " ｜ ".join(parts) + " · 点击抓取")
        except Exception as e:
            logger.warning("[日志数据摘要] 刷新失败: %s", e)

    # ---- JS-20261202-01 避撞单注历史记录（用户问"历史记录哪里看"）--------
    def _refresh_crowd_history_summary(self):
        """避撞栏右侧摘要：历史总注数 + 已核对中了多少（真实数据，不摆设）。"""
        lbl = getattr(self, "_crowd_history_label", None)
        if lbl is None or not lbl.winfo_exists():
            return
        try:
            rows = build_crowd_history_rows()
            done = [r for r in rows if r["核对结果"] != "待开奖"]
            wins = [r for r in rows if r["核对结果"].startswith("中")]
            days = len(set(r["日期"] for r in rows))
            txt = "历史 %d 天 %d 注 · 已核对 %d 注 · 中 %d 注" % (
                days, len(rows), len(done), len(wins))
            if wins:
                w = wins[0]
                txt += "（最近：%s %s %s）" % (w["日期"], w["彩种"], w["核对结果"])
            lbl.config(text=txt, fg=ModernTheme.JADE if wins else ModernTheme.TEXT_MUTED)
        except Exception as e:
            logger.warning("[避撞历史] 摘要刷新失败: %s", e)

    def _show_crowd_history(self):
        """弹出历史记录窗：全部避撞单注 + 核对结果，双击行联动主表格。"""
        T = ModernTheme
        top = tk.Toplevel(self.root)
        top.title("避撞单注 · 历史记录（含开奖核对）")
        top.configure(bg=T.BG_DEEP)
        top.minsize(1240, 0)   # 高度贴合内容，不强制拉伸留一大块空白
        top.transient(self.root)
        top.grab_set()
        # JS-20261209-19：中奖金额早就算出来了，列里必须有；注数一多要能按彩种/结果筛
        cols = ("日期", "彩种", "号码", "基准期", "核对结果", "核对期号",
                "奖金", "风险", "形态")
        tk.Label(top, text="每注按生成时最新开奖期作基准，只认之后开出的期核对；中奖按官方奖级，不编金额",
                 bg=T.BG_DEEP, fg=T.TEXT_MUTED,
                 font=(T.FONT_FAMILY, 9)).pack(fill=tk.X, padx=10, pady=(8, 4))
        bar = tk.Frame(top, bg=T.BG_DEEP)
        bar.pack(fill=tk.X, padx=10, pady=(0, 4))
        tk.Label(bar, text="只看彩种", bg=T.BG_DEEP, fg=T.TEXT_MUTED,
                 font=(T.FONT_FAMILY, 9)).pack(side=tk.LEFT, padx=(0, 2))
        hist_lot_var = tk.StringVar(value=_ALL_LOTS_LABEL)
        hist_lot_combo = ttk.Combobox(bar, textvariable=hist_lot_var,
                                      state="readonly", width=10)
        hist_lot_combo.pack(side=tk.LEFT, padx=(0, 10))
        tk.Label(bar, text="结果", bg=T.BG_DEEP, fg=T.TEXT_MUTED,
                 font=(T.FONT_FAMILY, 9)).pack(side=tk.LEFT, padx=(0, 2))
        hist_res_var = tk.StringVar(value="全部")
        hist_res_combo = ttk.Combobox(bar, textvariable=hist_res_var,
                                      state="readonly", width=9,
                                      values=["全部", "中奖", "待开奖", "已开奖未中"])
        hist_res_combo.pack(side=tk.LEFT)
        frame = tk.Frame(top, bg=T.BG_DEEP)
        frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=4)
        tree = ttk.Treeview(frame, columns=cols, show='headings', height=12)
        widths = (("日期", 90), ("彩种", 64), ("号码", 460), ("基准期", 80),
                  ("核对结果", 92), ("核对期号", 80), ("奖金", 90),
                  ("风险", 46), ("形态", 200))
        for cid, w in widths:
            tree.heading(cid, text=cid)
            tree.column(cid, width=w, anchor=tk.W, minwidth=40, stretch=False)
        tree.tag_configure('mono', font=("Consolas", 9))
        tree.tag_configure('win', foreground=T.JADE)
        sb = ttk.Scrollbar(frame, orient=tk.VERTICAL, command=tree.yview)
        xsb = ttk.Scrollbar(frame, orient=tk.HORIZONTAL, command=tree.xview)
        tree.configure(yscrollcommand=sb.set, xscrollcommand=xsb.set)
        tree.grid(row=0, column=0, sticky='nsew')
        sb.grid(row=0, column=1, sticky='ns')
        xsb.grid(row=1, column=0, sticky='ew')
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)

        count_lbl = tk.Label(top, text="", bg=T.BG_DEEP, fg=T.TEXT_MUTED,
                             font=(T.FONT_FAMILY, 9))
        count_lbl.pack(anchor='w', padx=10, pady=(2, 8))
        all_rows = []

        def _fill():
            nonlocal all_rows
            if not all_rows:
                all_rows = build_crowd_history_rows()
                lots = sorted({str(r.get("彩种", "")) for r in all_rows
                               if str(r.get("彩种", ""))})
                hist_lot_combo.configure(values=[_ALL_LOTS_LABEL] + lots)
            rows = filter_crowd_history_rows(all_rows, hist_lot_var.get(),
                                            hist_res_var.get())
            for it in tree.get_children():
                tree.delete(it)
            for r in rows:
                tags = ('mono',) if r["核对结果"] == "待开奖" else \
                       ('mono', 'win') if r["核对结果"].startswith("中") else ('mono',)
                tree.insert("", tk.END, values=tuple(r[c] for c in cols), tags=tags)
            wins = sum(1 for r in rows if r["核对结果"].startswith("中"))
            pending = sum(1 for r in rows if r["核对结果"] == "待开奖")
            count_lbl.config(
                text="显示 %d/%d 注（中奖 %d · 待开奖 %d · 已开奖未中 %d）" % (
                    len(rows), len(all_rows), wins, pending,
                    len(rows) - wins - pending))

        hist_lot_combo.bind("<<ComboboxSelected>>", lambda _e: _fill())
        hist_res_combo.bind("<<ComboboxSelected>>", lambda _e: _fill())

        def _on_row(event):
            item = tree.identify_row(event.y)
            if not item:
                return
            vals = tree.item(item, "values")
            if vals and len(vals) > 1:
                self._filter_table_by_lot(str(vals[1]), "避撞历史")

        tree.bind('<Double-1>', _on_row)
        _fill()
        self.log("已打开避撞单注历史记录（含核对结果）")

    @staticmethod
    def _crowd_reason(rep, risk):
        """从避撞报告里提炼一句"这注为什么避撞"，不编造。"""
        tips = rep.get("提示", []) if isinstance(rep, dict) else []
        for t in tips:
            s = str(t)
            if "不提高中奖率" in s or "分奖人数" in s:
                continue  # 通用免责声明不算理由
            return s[:24]
        return "形态不扎堆" if risk == "低" else ("见风险提示" if tips else "-")

    def _show_bonus_popup(self):
        """规则红利详情（JS-20261203-53）：把官方公告里的上浮/派奖说清楚。

        只报规则和当前奖池事实，不承诺中奖——用户要的是"信息差"，
        不是又一个"稳赚"的说法。
        """
        bonuses = getattr(self, "_bonus_cache", None)
        if bonuses is None:
            try:
                from gui.rule_bonus import scan_bonuses
                from models.lottery_data import Data
                bonuses = scan_bonuses(Data.load, get_today_lots())
            except Exception as e:
                messagebox.showinfo("规则红利", "暂时读不到奖池数据：%s" % e)
                return
        if not bonuses:
            messagebox.showinfo("规则红利", "今日开奖彩种暂无奖池数据。")
            return
        lines = ["规则红利（来自官方公告，非预测）", ""]
        for b in bonuses:
            lines.append("【%s】期%s  奖池 %.2f 亿" % (
                b["lot"], b["period"] or "-", b["pool"] / 1e8))
            for txt, level in b["tags"]:
                lines.append("  %s %s" % ("●" if level == "high" else "○", txt))
            lines.append("")
        lines.append("说明：上浮/派奖改变的是奖金分配，不改变中奖概率。")
        lines.append("双色球派奖需单票≥20元（10注×2元），一注2元不参与。")
        messagebox.showinfo("规则红利", "\n".join(lines))

    def _show_model_board(self):
        """金水谣模型看板（JS-20261205-19）。

        用户反馈"整个金水谣模型怎么发现不了"——因为此前模型能力全是命令行工具，
        界面里看不到。这个看板把模型的状态、七域、体检结论、闸门开关集中呈现，
        让用户"看得见、点得到"。

        只读展示 + 一个可操作的"叫停/恢复"开关（改变 model_guard 状态）。
        所有数据实时读，不编造；某块读不到就显示原因，不连累其它块。
        """
        T = ModernTheme
        dlg = tk.Toplevel(self.root)
        dlg.title("金水谣模型 · 看板")
        dlg.configure(bg=T.BG_DEEP)
        dlg.geometry("780x980")
        dlg.transient(self.root)

        # ---- 标题 ----
        head = tk.Frame(dlg, bg=T.BG_DEEP)
        head.pack(fill=tk.X, padx=16, pady=(14, 6))
        tk.Label(head, text="金水谣模型 · 看板", font=(T.FONT_FAMILY, 14, 'bold'),
                 fg=T.GOLD, bg=T.BG_DEEP).pack(side=tk.LEFT)
        tk.Label(head, text="整个项目的数字分身", font=(T.FONT_FAMILY, 9),
                 fg=T.TEXT_MUTED, bg=T.BG_DEEP).pack(side=tk.LEFT, padx=10)

        body = tk.Frame(dlg, bg=T.BG_DEEP)
        body.pack(fill=tk.BOTH, expand=True, padx=16, pady=6)

        def _section(title):
            tk.Label(body, text=title, font=(T.FONT_FAMILY, 10, 'bold'),
                     fg=T.TEXT_PRIMARY, bg=T.BG_DEEP, anchor='w').pack(
                fill=tk.X, pady=(10, 2))

        # ---- 1. 运行闸门（可操作）----
        _section("① 运行闸门（掌控权）")
        gate_box = tk.Frame(body, bg=T.BG_CARD, padx=12, pady=8)
        gate_box.pack(fill=tk.X)
        gate_lbl = tk.Label(gate_box, text="读取中…", font=(T.FONT_FAMILY, 10),
                            fg=T.TEXT_PRIMARY, bg=T.BG_CARD, anchor='w',
                            justify='left')
        gate_lbl.pack(fill=tk.X)

        def _refresh_gate():
            try:
                from utils.model_guard import summary
                s = summary()
                color = {"normal": T.GOLD, "readonly": "#C98A4B",
                         "stopped": "#B5544E"}.get(s["state"], T.TEXT_PRIMARY)
                gate_lbl.config(
                    text="当前：%s —— %s\n备注：%s" % (
                        s["state"], s["meaning"], s["note"] or "(无)"),
                    fg=color)
            except Exception as e:
                gate_lbl.config(text="闸门状态读取失败：%s" % e, fg=T.TEXT_MUTED)

        btn_row = tk.Frame(gate_box, bg=T.BG_CARD)
        btn_row.pack(fill=tk.X, pady=(6, 0))

        def _set_gate(state, tip):
            try:
                from utils.model_guard import set_state
                ok, msg = set_state(state, note="从模型看板切换")
                if ok:
                    self.log("模型闸门 → %s（%s）" % (state, tip))
                else:
                    messagebox.showwarning("模型闸门", msg)
                _refresh_gate()
            except Exception as e:
                messagebox.showerror("模型闸门", "切换失败：%s" % e)

        for text, st, tip in (("正常", "normal", "该跑的跑"),
                              ("只读", "readonly", "只许看/分析，禁止写"),
                              ("叫停", "stopped", "一切自动动作停止")):
            tk.Button(btn_row, text=text, font=(T.FONT_FAMILY, 9),
                      fg=T.TEXT_SECONDARY, bg=T.BG_HOVER, bd=0, padx=12, pady=3,
                      cursor='hand2',
                      command=lambda s=st, t=tip: _set_gate(s, t)).pack(
                side=tk.LEFT, padx=(0, 8))
        tk.Label(btn_row, text="（默认「正常」；「只读」拒绝写数据；「叫停」全停）",
                 font=(T.FONT_FAMILY, 8), fg=T.TEXT_MUTED, bg=T.BG_CARD).pack(
            side=tk.LEFT, padx=6)

        # ---- 2. 七个业务域 ----
        _section("② 覆盖范围（七域，域域平等）")
        dom_box = tk.Frame(body, bg=T.BG_CARD, padx=12, pady=8)
        dom_box.pack(fill=tk.X)
        dom_lbl = tk.Label(dom_box, text="读取中…", font=(T.FONT_FAMILY, 9),
                           fg=T.TEXT_PRIMARY, bg=T.BG_CARD, anchor='w',
                           justify='left')
        dom_lbl.pack(fill=tk.X)

        def _refresh_domains():
            try:
                from core.ai.ai_agent import JinshuiyaoAgent
                names = [("彩票", "lottery"), ("股票", "stock"), ("基金", "fund"),
                         ("足球", "football"), ("音乐", "music"), ("创作", "creator"),
                         ("拼多多视频", "pdd_video")]
                a = JinshuiyaoAgent()
                got, miss = [], []
                for cn, key in names:
                    (got if a._get_domain(key) is not None else miss).append(cn)
                txt = "已接入 %d/7：%s" % (len(got), "、".join(got))
                if miss:
                    txt += "\n未接入：%s" % "、".join(miss)
                dom_lbl.config(text=txt,
                               fg=T.TEXT_PRIMARY if not miss else "#C98A4B")
            except Exception as e:
                dom_lbl.config(text="域状态读取失败：%s" % e, fg=T.TEXT_MUTED)

        # ---- 3. 数据新鲜度 + 体检 ----
        _section("③ 健康体检（数据是否新鲜、系统是否一致）")
        health_box = tk.Frame(body, bg=T.BG_CARD, padx=12, pady=8)
        health_box.pack(fill=tk.X)
        health_lbl = tk.Label(health_box, text="体检中…", font=(T.FONT_FAMILY, 9),
                              fg=T.TEXT_PRIMARY, bg=T.BG_CARD, anchor='w',
                              justify='left', wraplength=640)
        health_lbl.pack(fill=tk.X)

        def _refresh_health():
            parts = []
            try:
                if _PROJECT_DIR not in sys.path:
                    sys.path.insert(0, _PROJECT_DIR)
                from tools.proactive_audit import check_lottery_data_freshness
                lvl, now, _ = check_lottery_data_freshness()
                mark = {"OK": "正常", "WARN": "注意", "HIGH": "异常"}.get(lvl, lvl)
                parts.append("开奖数据：%s（%s）" % (mark, now))
            except Exception as e:
                parts.append("开奖数据：读取失败(%s)" % e)
            try:
                from pathlib import Path
                from tools.check_consistency import run_all
                ok, report = run_all(None)
                parts.append("系统一致性：%s（%d 项）" % (
                    "全过" if ok else "有失败项", len(report)))
            except Exception as e:
                parts.append("系统一致性：读取失败(%s)" % e)
            health_lbl.config(text="\n".join(parts))

        # ---- 4. 模型能做什么 ----
        _section("④ 模型能做什么（9 项能力）")
        cap_box = tk.Frame(body, bg=T.BG_CARD, padx=12, pady=8)
        cap_box.pack(fill=tk.X)
        tk.Label(cap_box,
                 text="学习 · 理解 · 推演(改一处波及谁) · 分析 · 解析 · 积累 · 归纳 · 判断 · 反馈",
                 font=(T.FONT_FAMILY, 9), fg=T.TEXT_PRIMARY, bg=T.BG_CARD,
                 anchor='w', justify='left', wraplength=640).pack(fill=tk.X)

        # ---- 5. 当前问题清单（JS-20261205-20）----
        _section("⑤ 当前问题（最近告警，按类型合并）")
        prob_box = tk.Frame(body, bg=T.BG_CARD, padx=12, pady=8)
        prob_box.pack(fill=tk.BOTH, expand=True)
        prob_lbl = tk.Label(prob_box, text="读取中…", font=(T.FONT_FAMILY, 9),
                            fg=T.TEXT_PRIMARY, bg=T.BG_CARD, anchor='nw',
                            justify='left', wraplength=650)
        prob_lbl.pack(fill=tk.BOTH, expand=True)

        def _refresh_problems():
            """读最近告警，过滤测试噪音，按 check 合并计数。

            用户之前问"怎么没预警"——真相是告警有 363 条但都在文件里、
            弹窗又是一闪而过的系统气泡。这里把真问题摆到眼前。
            噪音过滤：check/message 为占位符（x/y/test）的测试数据不算。
            """
            try:
                from utils.alert_hub import recent
                recs = recent(limit=300)
            except Exception as e:
                prob_lbl.config(text="读取告警失败：%s" % e, fg=T.TEXT_MUTED)
                return
            noise_kw = ("x", "y", "test", "测试")
            clean = []
            for r in recs:
                chk = (r.get("check") or "").strip()
                msg = (r.get("message") or "").strip()
                if chk.lower() in noise_kw or msg.lower() in noise_kw:
                    continue
                if chk.startswith("测试"):
                    continue
                clean.append(r)
            if not clean:
                prob_lbl.config(text="最近没有需要处理的告警。",
                                fg=T.TEXT_MUTED)
                return
            # 按 check 合并
            from collections import Counter
            cnt = Counter((r.get("check") or "?") for r in clean)
            lines = ["共 %d 条告警，涉及 %d 类（已过滤测试噪音）：" % (
                len(clean), len(cnt)), ""]
            for chk, n in cnt.most_common(6):
                sample = next(r for r in clean if (r.get("check") or "?") == chk)
                lvl = sample.get("level", "")
                lines.append("· [%s] %s  ×%d" % (lvl, chk, n))
                lines.append("    %s" % (str(sample.get("message"))[:60]))
                fix = sample.get("how_to_fix")
                if fix:
                    lines.append("    处理：%s" % str(fix)[:56])
            prob_lbl.config(text="\n".join(lines), fg=T.TEXT_PRIMARY)

        # ---- 6. 大模型依赖（JS-20261205-21）----
        _section("⑥ 大模型依赖（脱离 DeepSeek 会怎样）")
        llm_box = tk.Frame(body, bg=T.BG_CARD, padx=12, pady=8)
        llm_box.pack(fill=tk.X)
        llm_lbl = tk.Label(llm_box, text="读取中…", font=(T.FONT_FAMILY, 9),
                           fg=T.TEXT_PRIMARY, bg=T.BG_CARD, anchor='w',
                           justify='left', wraplength=650)
        llm_lbl.pack(fill=tk.X)

        def _refresh_llm():
            """说明大模型依赖：核心算法不用AI、AI只做增强、联网与大模型是两件事。"""
            try:
                if _PROJECT_DIR not in sys.path:
                    sys.path.insert(0, _PROJECT_DIR)
                from core.ai.ai_service import get_mode
                mode = get_mode()
            except Exception:
                mode = "未知"
            mode_cn = {"online": "在线（有大模型）", "offline": "离线（无大模型）"}.get(
                mode, mode)
            llm_lbl.config(
                text=("当前：%s\n"
                      "· 核心（预测/分析/选股）= 纯本地算法，不用大模型 → 不会停摆\n"
                      "· AI 只做简报/文案润色 → 断了退回模板，功能变朴素但不瘫\n"
                      "· 联网抓数据 ≠ 用大模型：抓数据要网络，但不需大模型"
                      % mode_cn),
                fg=T.TEXT_PRIMARY)

        # ---- 7. 自主修复（JS-20261205-22）----
        _section("⑦ 自主修复（能修什么、修了什么）")
        heal_box = tk.Frame(body, bg=T.BG_CARD, padx=12, pady=8)
        heal_box.pack(fill=tk.X)
        heal_lbl = tk.Label(heal_box, text="检测中…", font=(T.FONT_FAMILY, 9),
                            fg=T.TEXT_PRIMARY, bg=T.BG_CARD, anchor='w',
                            justify='left', wraplength=650)
        heal_lbl.pack(fill=tk.X)

        def _refresh_heal():
            """显示可自愈项与红线区（只检测，不自动修）。"""
            try:
                if _PROJECT_DIR not in sys.path:
                    sys.path.insert(0, _PROJECT_DIR)
                from tools.self_heal import detect_issues
                safe, ask, never = detect_issues()
            except Exception as e:
                heal_lbl.config(text="自愈检测失败：%s" % e, fg=T.TEXT_MUTED)
                return
            lines = []
            if safe:
                lines.append("可自动修：%d 项（%s）" % (
                    len(safe), "；".join(i["name"] for i in safe)))
            else:
                lines.append("可自动修：当前无需修复")
            if ask:
                lines.append("需你确认/联网：%d 项（%s）" % (
                    len(ask), "；".join(i["name"] for i in ask)))
            lines.append("红线（永不自动修）：算法/选号/奖级规则/删数据")
            heal_lbl.config(text="\n".join(lines),
                            fg=T.TEXT_PRIMARY if not safe else T.GOLD)

        # ---- 8. 免费模型池（JS-20261205-25）----
        # 用户诉求：免费模型官网每月每天都在变，要持续跟进。
        # 系统每天自动同步 + 每2小时探活；这里再给一个"立即同步"，不用等明天。
        _section("⑧ 免费模型池（官网常变，可随时刷新）")
        pool_box = tk.Frame(body, bg=T.BG_CARD, padx=12, pady=8)
        pool_box.pack(fill=tk.X)
        pool_lbl = tk.Label(pool_box, text="读取中…", font=(T.FONT_FAMILY, 9),
                            fg=T.TEXT_PRIMARY, bg=T.BG_CARD, anchor='w',
                            justify='left', wraplength=650)
        pool_lbl.pack(fill=tk.X)

        def _refresh_pool():
            try:
                if _PROJECT_DIR not in sys.path:
                    sys.path.insert(0, _PROJECT_DIR)
                from core.ai.free_model_pool import get_free_provider_cfgs
                cfgs = get_free_provider_cfgs() or []
                names = [(c.get("model") or c.get("_model_id") or "?") for c in cfgs]
                txt = "当前 %d 个免费模型（免费优先，重任务才转付费）" % len(cfgs)
                if names:
                    txt += "\n" + "、".join(n.split("/")[-1] for n in names[:6])
                    if len(names) > 6:
                        txt += " 等"
                pool_lbl.config(text=txt, fg=T.TEXT_PRIMARY)
            except Exception as e:
                pool_lbl.config(text="免费池读取失败：%s" % e, fg=T.TEXT_MUTED)

        def _sync_pool_now():
            """后台同步免费模型（联网+探活，约1-2分钟），不卡界面。"""
            pool_lbl.config(text="正在同步（联网探活，约1-2分钟）…", fg=T.GOLD)

            def _worker():
                from utils.subproc import run as _run_hidden
                try:
                    script = os.path.join(_PROJECT_DIR, "tools", "sync_free_models.py")
                    # JS-20261215-09：桌面程序用 pythonw 启动时本身没控制台，
                    # 子进程不带 CREATE_NO_WINDOW 会弹黑窗。
                    p = _run_hidden([sys.executable, script], cwd=_PROJECT_DIR,
                                    capture_output=True, text=True, timeout=300)
                    tail = (p.stdout or p.stderr or "").strip().splitlines()
                    msg = " | ".join(tail[-2:]) if tail else "(无输出)"
                    self.root.after(0, lambda: (
                        pool_lbl.config(text="同步完成：%s" % msg[:150], fg=T.TEXT_PRIMARY),
                        _refresh_pool()))
                except Exception as e:
                    self.root.after(0, lambda: pool_lbl.config(
                        text="同步失败：%s" % e, fg="#C98A4B"))

            import threading
            threading.Thread(target=_worker, daemon=True).start()

        tk.Button(pool_box, text="立即同步免费模型", font=(T.FONT_FAMILY, 9),
                  fg=T.TEXT_SECONDARY, bg=T.BG_HOVER, bd=0, padx=12, pady=3,
                  cursor='hand2', command=_sync_pool_now).pack(anchor='w', pady=(6, 0))

        # ---- 底部按钮 ----
        foot = tk.Frame(dlg, bg=T.BG_DEEP)
        foot.pack(fill=tk.X, padx=16, pady=(6, 12))

        def _refresh_all():
            _refresh_gate()
            _refresh_domains()
            _refresh_health()
            _refresh_problems()
            _refresh_llm()
            _refresh_heal()
            _refresh_pool()

        tk.Button(foot, text="刷新", font=(T.FONT_FAMILY, 9),
                  fg=T.TEXT_SECONDARY, bg=T.BG_HOVER, bd=0, padx=16, pady=4,
                  cursor='hand2', command=_refresh_all).pack(side=tk.LEFT)
        tk.Button(foot, text="关闭", font=(T.FONT_FAMILY, 9),
                  fg=T.TEXT_SECONDARY, bg=T.BG_HOVER, bd=0, padx=16, pady=4,
                  cursor='hand2', command=dlg.destroy).pack(side=tk.RIGHT)

        # 首次加载（体检稍慢，放 after 避免卡住弹窗）
        _refresh_gate()
        _refresh_domains()
        _refresh_problems()
        _refresh_llm()
        _refresh_heal()
        _refresh_pool()
        dlg.after(50, _refresh_health)

    def _show_crowd_popup(self, lot, nums, rep, title=None):
        """共用的避撞单注弹窗（JS-20261128-02）：按钮和今日预测都用它。

        铁律：只显示组号结果——不写 predictions.json、不声称提高中奖率。
        """
        try:
            # JS-20261127-03：弹窗重做成分区卡片（号码大字突出 + 风险徽标 + 提示分条），
            # 并把当前算出的风险直接写进去，避免旧进程显示旧值造成误解。
            dlg = tk.Toplevel(self.root)
            dlg.title(title or ("避撞单注 · " + lot))
            dlg.transient(self.root)
            dlg.grab_set()
            dlg.configure(bg=ModernTheme.DEEP)
            # JS-20261127-09：高度跟着内容走，不再写死 560x360（内容少时下半截全空）；
            # 只保底宽度，Toplevel 按实际控件高度自适应。
            dlg.minsize(520, 0)
            dlg.resizable(False, False)

            head = tk.Frame(dlg, bg=ModernTheme.BG_CARD)
            head.pack(fill=tk.X, padx=16, pady=(16, 8))
            tk.Label(head, text="避撞单注 · " + lot,
                     bg=ModernTheme.BG_CARD, fg=ModernTheme.GOLD,
                     font=(ModernTheme.FONT_FAMILY, 12, 'bold')).pack(
                         anchor='w', padx=14, pady=8)

            body = tk.Frame(dlg, bg=ModernTheme.BG_CARD)
            body.pack(fill=tk.BOTH, expand=True, padx=16, pady=4)
            # JS-20261203-04：七星彩弹窗也显示 7 位逗号官方格式，复制出去能直接对奖
            shown = display_crowd_nums(lot, nums)
            tk.Label(body, text=shown, bg=ModernTheme.BG_CARD,
                     fg=ModernTheme.ICE, font=("Consolas", 18, 'bold')).pack(
                         anchor='w', padx=14, pady=(10, 4))
            lv = rep.get("风险", "-")
            lv_color = {"高": ModernTheme.COPPER, "中": ModernTheme.GOLD,
                        "低": ModernTheme.JADE}.get(lv, ModernTheme.INK_DIM)
            tk.Label(body, text="撞号风险：" + lv, bg=ModernTheme.BG_CARD,
                     fg=lv_color, font=(ModernTheme.FONT_FAMILY, 12, 'bold')).pack(
                         anchor='w', padx=14, pady=4)
            # JS-20261209-18：把「形态」如实列出来，用户才能对账为什么是低风险
            shape_line = crowd_shape_text(lot, rep)
            if shape_line:
                tk.Label(body, text=shape_line, bg=ModernTheme.BG_CARD,
                         fg=ModernTheme.INK_DIM,
                         font=(ModernTheme.FONT_FAMILY, 9),
                         wraplength=500, justify=tk.LEFT).pack(
                             anchor='w', padx=14, pady=(0, 4))
            for t in rep.get("提示", []):
                tk.Label(body, text="· " + str(t), bg=ModernTheme.BG_CARD,
                         fg=ModernTheme.INK_MID, font=(ModernTheme.FONT_FAMILY, 10),
                         wraplength=500, justify=tk.LEFT).pack(
                             anchor='w', padx=22, pady=2)
            # 奖池参考单独一行（如果有该期数据）——1px 分隔，不堆在提示里
            pool_line = ""
            try:
                from utils.lottery_prize import pool_summary
                hist = self.data.get_history(lot) if hasattr(self, "data") else []
                if hist:
                    pool_line = pool_summary(lot, hist[-1])
            except Exception as e:
                # JS-20261201：奖池摘要失败不该中断详情窗，但必须留痕
                logger.warning("[奖池摘要] 生成失败(降级隐藏): %s", e)
            if pool_line:
                tk.Frame(body, bg=ModernTheme.GOLD_BORDER, height=1).pack(
                    fill=tk.X, padx=14, pady=6)
                tk.Label(body, text=pool_line, bg=ModernTheme.BG_CARD,
                         fg=ModernTheme.INK_DIM, font=(ModernTheme.FONT_FAMILY, 9),
                         wraplength=500, justify=tk.LEFT).pack(anchor='w', padx=14, pady=2)

            foot = tk.Frame(dlg, bg=ModernTheme.DEEP)
            foot.pack(fill=tk.X, padx=16, pady=(4, 14))
            self._mk_button(foot, "复制号码", lambda: self._copy_text(shown),
                            primary=True, register=False)
            # JS-20261209-18：看完号直接回主表筛该彩种，不用再回顶部手选
            self._mk_button(foot, "看主表该彩种",
                            lambda: self._crowd_goto_table(dlg, lot),
                            primary=False, register=False)
            self._mk_button(foot, "关闭", dlg.destroy, primary=False, register=False)
            # 主界面那块面板也同步显示，两处不脱节（弹窗场景不追加留档清单）
            # JS-20261209-16：弹窗是给这个彩种生成的，若「只看」停在别的彩种，
            # 面板会把这注筛掉、看起来像没生成。这里把筛选同步到该彩种。
            try:
                if getattr(self, "_crowd_lot_var", None) is not None:
                    self._crowd_lot_var.set(lot)
            except Exception as e:
                logger.debug("[避撞明细] 同步彩种筛选失败(按全部显示): %s", e)
            self._render_crowd_bar([{"彩种": lot, "号码": nums,
                                     "风险": rep.get("风险", "-")}],
                                   include_archive=False)
            self.log("已生成避撞单注：%s（%s，不提高中奖率）" % (shown, rep.get("风险", "")), "INFO")
        except Exception as e:
            self.log("避撞单注失败：%s" % str(e)[:200], "ERROR")

    def _crowd_goto_table(self, dlg, lot):
        """避撞弹窗 → 主表一键定位（JS-20261209-18）。

        先关弹窗再联动：弹窗是 grab_set 模态，留着会挡住主表操作。
        关闭失败不阻断联动，但要留痕（不静默吞）。
        """
        try:
            dlg.destroy()
        except Exception as e:
            logger.debug("[避撞明细] 关闭弹窗失败(继续联动): %s", e)
        self._filter_table_by_lot(lot, source="避撞弹窗")

    def gen_crowd_ticket(self):
        """避撞单注按钮：按当前选中的彩种组一注，弹窗显示。"""
        lot = str(self.lot_var.get() or "").strip()
        if not lot:
            self.log("请先在上方选一个彩种，再点「避撞单注」", "WARNING")
            return
        try:
            from engines.crowd_avoid import gen_single
            nums, rep = gen_single(lot)
            self._show_crowd_popup(lot, nums, rep)
        except Exception as e:
            self.log("避撞单注失败：%s" % str(e)[:200], "ERROR")

    def _copy_text(self, text):
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(text)
            self.log("已复制到剪贴板", "INFO")
        except Exception as e:
            # JS-20261201：剪贴板不可用只降级，但失败要留痕
            logger.warning("[复制文本] 剪贴板不可用(降级继续): %s", e)

    # 各彩种默认玩法方案（从 gui/play_plans 导入）
    _PLAY_PLANS = _PLAY_PLANS

    def _today_job(self, per_value, play_value, vote_value, only_lots=None, auto_date=None):
        """今日预测工作线程：预测当天所有开奖彩种（3单注+1复式+1胆拖）

        JS-20261216-02：only_lots/auto_date 供自动补点使用（只补缺失彩种并回报状态）。
        """
        if not self._lock.acquire(blocking=False):
            self.log("已有任务在运行，请稍后再试", "WARNING")
            if auto_date:
                _auto_today.finish_run(auto_date, status="failed",
                                       note="busy: 已有任务在运行")
            return
        auto_done = False
        try:
            self.set_btns_state('disabled')
            if only_lots is not None:
                today_lots = list(only_lots)
                self.log("⏰ 自动补点彩种(%d个)：%s" % (len(today_lots), "、".join(today_lots)))
            else:
                today_lots = get_today_lots()
            if not today_lots:
                self.log("今日无开奖彩种", "INFO")
                if auto_date:
                    _auto_today.finish_run(auto_date, status="skipped", note="今日无开奖彩种")
                    auto_done = True
                return
            self.log(f"今日开奖彩种({len(today_lots)}个)：{'、'.join(today_lots)}")
            # JS-20261203-13：方案逐彩种解析——选「自动」时按大脑权重匹配，
            # 选具体方案时全部用它。此前不传 scheme 会一律走默认方案。
            picked = (self.scheme_var.get() or "自动").strip()
            if picked == "自动":
                self.log("方案：自动匹配（逐彩种按大脑权重选，数据不足回退默认）")
            else:
                self.log("方案：%s（三套方案中奖概率相同，只是风格不同）" % picked)
            # JS-20261203-17：期号框若是我自动填的（等于 _auto_period），绝不能全彩种共用——
            # 各彩种期号规则不同（3D/排列三/快乐8 按日累计、双色球按周），共用会把
            # 双色球的 2026139 套到 3D 上 → "已开奖，跳过"，三个彩种白跑。
            _pv = (per_value or "").strip()
            if _pv and _pv == getattr(self, "_auto_period", ""):
                per_value = None      # 自动填的值 → 逐彩种各算各的下期
            success_count = 0
            skip_count = 0
            fail_count = 0
            for lot in today_lots:
                plan = self._PLAY_PLANS.get(lot, _DEFAULT_PLAY_PLAN)
                try:
                    sch = self._resolve_scheme(lot)
                    result = self._generate_for_lot(lot, plan, scheme=sch,
                                                    per_value=per_value, vote_value=vote_value)
                    if result == "success":
                        success_count += 1
                        # JS-20261209-05（方案 B）：主推一套 + 另外两套各 1 注对照，
                        # 对照注只写日志、不落库，避免污染方案统计和大脑学习。
                        _lg = getattr(self, "_last_gen", {}) or {}
                        self._log_scheme_compare(lot, sch, per_value,
                                                 main_nums=_lg.get("nums") or [])
                    elif result == "skip":
                        skip_count += 1
                    else:
                        fail_count += 1
                except Exception as e:
                    fail_count += 1
                    self.log(f"{lot} 预测异常: {e}", "ERROR")
                time.sleep(0.1)
            self.log(f"今日预测完成：成功{success_count}个，跳过{skip_count}个，失败{fail_count}个")
            if auto_date:
                status = "done" if fail_count == 0 else "partial"
                _auto_today.finish_run(auto_date, status=status,
                                       success=success_count, skip=skip_count,
                                       fail=fail_count)
                auto_done = True
            try:
                st = scheme_recent_stats(self.preds, days=30)
                parts = ["%s %.1f%%(%d期/高档%.1f%%)"
                         % (s, st[s]["rate"] * 100, st[s]["units"],
                            st[s].get("high_rate", 0.0) * 100)
                         for s in PredictionService.SCHEMES if st[s]["units"]]
                if parts:
                    self.log("📊 近30天方案命中（期×方案，含小奖，仅对照）：" + " / ".join(parts))
            except Exception as e:
                logger.warning("[方案战绩] 统计失败（不影响预测）：%s", e)
            # JS-20261209-05：出完对照自动切到「方案对照」页签，用户不用翻日志找。
            try:
                if getattr(self, "_scheme_compare_data", None):
                    self._bottom_nb.select(self._scheme_tab)
            except Exception as e:
                logger.debug("[方案对照] 自动切页签失败: %s", e)
            # JS-20261127-09：1+1>2——今日预测顺带把"每个今日彩种各一注避撞号"
            # 一起做出来。工作线程不碰界面，交给主线程渲染；不写 predictions.json。
            crowd_rows = build_today_crowd_rows(today_lots)
            try:
                # JS-20261128-03：号码直接进右侧表格，不再弹窗打扰
                self.root.after(0, lambda r=crowd_rows: self._render_crowd_bar(r))
            except Exception:
                self.log("避撞单注表格刷新失败（不影响预测结果）", "WARNING")
            self.log("今日附赠避撞单注：%d 个彩种各一注（不提高中奖率）" % len(crowd_rows))
        except Exception as e:
            self.log(f"今日预测异常: {e}", "ERROR")
            import traceback
            self.log(traceback.format_exc(), "ERROR")
            if auto_date and not auto_done:
                _auto_today.finish_run(auto_date, status="failed", note=str(e)[:120])
        finally:
            self.set_btns_state('normal')
            self._lock.release()

    @staticmethod
    def _detect_3d_type(nums, base_type):
        """检测3D/排列三号码的具体玩法类型（薄委托）"""
        return _detect_3d_type(nums, base_type)

    def _pred_entry_exists(self, entry):
        """同一彩种/期号/号码/方案/类型是否已存在（JS-20261203-39）。

        实测 predictions.json 有 160 组完全重复（最多 3 次），判奖结果一致 →
        同一次中奖被统计多次，中奖率虚高。生成时也按这 5 个字段去重。
        注意不要把"不同方案"误判为重复——那是合法的对照数据。
        """
        def _key(p):
            return (str(p.get("lot") or ""), str(p.get("period") or ""),
                    str(p.get("nums") or ""), str(p.get("scheme") or ""),
                    str(p.get("type") or ""))
        want = _key(entry)
        return any(_key(p) == want for p in self.preds)

    def _log_scheme_compare(self, lot, scheme, per_value=None, main_nums=None):
        """方案 B：主推方案之外，另两套各出 1 注单注做对照（不落库）。

        铁律：对照注**不写 predictions.json、不进命中率统计、不喂大脑**，
        只让用户在同一屏看见三套方案的选号差异；失败不影响主推结果。
        """
        main_nums = main_nums or []
        try:
            svc = PredictionService(
                killer=self.killer,
                evolve=self.evolve,
                brain=self.brain,
                engine_states=self.engine_states,
                hot_window=self.hot_window,
                on_log=None,
            )
            rows = svc.generate_comparison(lot, scheme, per_value=per_value)
            if rows:
                text = " ｜ ".join("%s %s" % (r["scheme"], r["nums"]) for r in rows)
                self.log("🔎 %s 对照（各1注，不建议全买）：%s" % (lot, text))
            self._update_scheme_compare_panel(lot, scheme, main_nums, rows)
        except Exception as e:
            logger.warning("[方案对照] %s 生成失败（不影响主推）：%s", lot, e)
            self._update_scheme_compare_panel(lot, scheme, main_nums, [],
                                              error=str(e)[:80])

    def _generate_for_lot(self, lot, play_plan, scheme="默认方案", per_value=None, vote_value=False):
        """为指定彩种生成预测（同步，供today调用）

        Returns:
            str: "success" / "skip" / "fail"
        """
        from config import EXCLUDED_LOTS
        if lot in EXCLUDED_LOTS:
            return "skip"
        try:
            if per_value:
                per = int(per_value)
            else:
                per = Data.latest(lot) + 1
        except Exception:
            per = Data.latest(lot) + 1
        if Data.has_period(lot, per):
            self.log(f"{lot} 第{fmt_period(lot, per)}期已开奖，跳过", "WARNING")
            return "skip"
        self.log(f"开始生成 {lot} 预测...")
        try:
            svc = PredictionService(
                killer=self.killer,
                evolve=self.evolve,
                # JS-20261002-20：此前漏传 brain → self.brain=None →
                # _apply_brain_adjustments 守卫整段跳过，大脑学到的
                # digit_bias 从未影响出号，用户表现为「点今日预测还是旧数据」。
                brain=self.brain,
                engine_states=self.engine_states,
                hot_window=self.hot_window,
                on_log=self.log
            )
            # hot_window=None：让方案自己决定窗口（JS-20261203-08，此前传死 50 会覆盖方案）
            result = svc.generate(lot, play_plan=play_plan, scheme=scheme, hot_window=None,
                                  per_value=per_value, vote_value=vote_value,
                                  merge_single=self.merge_var.get(),
                                  coverage_single=self.coverage_var.get())
            if result["success"]:
                now_str = datetime.datetime.now().strftime('%Y-%m-%d %H:%M')
                per = result.get("period", "")
                added_nums = []
                # SQI 信号质量指数档位
                sqi = result.get("confidence", {})
                sqi_level = sqi.get("level", "unknown")
                sqi_score = sqi.get("score")
                _SQI_LABEL = {"strong": "强", "medium": "中", "weak": "弱", "unknown": "-"}
                sqi_label = _SQI_LABEL.get(sqi_level, "-")
                sqi_display = f"{sqi_label}" if sqi_score is None else f"{sqi_label}{sqi_score}"
                # 按玩法类型分别记录，界面可区分单注/复式/胆拖
                dup_skipped = 0
                # JS-20261203-44：用户明确要「一期多注」——同一期点几次就保留几批，
                # 这是真实投注行为（每批都要花钱），记录必须如实留下，否则算不清
                # 成本和返奖。注意与「误点重复」区分：
                #   · 完全相同（同号同方案同类型）→ 仍由 _pred_entry_exists 跳过；
                #   · 不同号码的多批 → 全部保留（统计时按期聚合，不会重复计数）。
                _batch_no = 1 + sum(
                    1 for p in self.preds
                    if str(p.get("lot") or "") == lot
                    and str(p.get("period") or "") == str(per)
                    and str(p.get("scheme") or "") == scheme)
                if _batch_no > 1:
                    # JS-20261203-54：选号档案——不用手动保存，档案本来就在
                    # predictions.json 里（每批都带开奖号和命中数）。这里把"已存
                    # 几批 + 上批命中几注"直接说出来，让一期多注的价值看得见。
                    self.log("%s 第%s期已有多批记录，本批为第 %d 批（按期统计时不重复计数）"
                             % (lot, fmt_period(lot, per), _batch_no))
                    try:
                        from utils.selection_archive import batch_review
                        prior = batch_review(self.preds, lot, per, top_n=1)
                        if prior and prior[0]["hits"] > 0:
                            self.log("📒 选号档案：本期已存 %d 批，命中最好的一批中 %d 注%s"
                                     % (_batch_no - 1, prior[0]["hits"],
                                        ("（%s）" % prior[0]["tier"]) if prior[0]["tier"] else ""))
                        else:
                            self.log("📒 选号档案：本期已存 %d 批（开奖后自动对照，无需手动保存）"
                                     % (_batch_no - 1))
                    except Exception as e:
                        logger.warning("[选号档案] 批次对照失败（不影响选号）: %s", e)
                # JS-20261219-01：统一走共享 build_entries（细化类型 + 撞号/成本 + 去重）
                new_entries, dup_skipped = _build_entries(
                    result, scheme, existing=self.preds, now_str=now_str)
                for stamped in new_entries:
                    self.preds.append(stamped)
                    added_nums.append(str(stamped.get("nums") or stamped.get("nums") or ""))
                total_count = len(new_entries)
                self.save_preds()
                self.root.after(0, self.refresh_pred_panel)
                self.log(f"{lot} 预测完成，共 {total_count} 注 | SQI={sqi_display}"
                         + (f" | 跳过重复 {dup_skipped} 注" if dup_skipped else ""))
                rf = result.get("ref_features")
                if rf and rf.get("supported"):
                    sm = rf.get("summary", {})
                    self.log(f"📊 {lot} 多维参考: 和值均{sm.get('和值均值')} 跨度均{sm.get('跨度均值')} 覆盖{rf.get('feature_coverage')}%", "DEBUG")
                # 供「方案对照」面板使用：只记录本批主推的号码，不额外落库
                self._last_gen = {"lot": lot, "period": str(per), "scheme": scheme,
                                  "nums": added_nums}
                return "success"
            else:
                self.log(f"{lot} 预测失败: {result.get('error', '未知错误')}", "WARNING")
                return "fail"
        except Exception as e:
            self.log(f"{lot} 生成异常: {e}", "ERROR")
            return "fail"

    # ------------------------------------------------------------------
    # 复盘
    # ------------------------------------------------------------------
    def review(self):
        """复盘所有未复盘预测"""
        if self._lock.locked():
            self.log("已有任务在运行，请稍后再试", "WARNING")
            return
        threading.Thread(target=self._review_job, daemon=True).start()

    def _review_job(self):
        """复盘工作线程"""
        if not self._lock.acquire(blocking=False):
            self.log("已有任务在运行，请稍后再试", "WARNING")
            return
        try:
            self.set_btns_state('disabled')
            if not self.preds:
                self.log("暂无预测记录", "INFO")
                return
            unrev = [p for p in self.preds if not p.get("reviewed")]
            total = len(unrev)
            if total == 0:
                self.log("所有预测均已复盘", "INFO")
                return
            self.log(f"开始复盘 {total} 条记录...")
            # JS-20260924-32：复盘回写统一走单一真源（含 actual 开奖号）
            from utils.review_writeback import stamp_review
            processed = 0
            hit_list = []
            skip_count = 0
            future_count = 0
            from collections import defaultdict
            lot_stats = defaultdict(lambda: {"0": 0, "1": 0, "2": 0, "3+": 0, "total": 0})
            latest_periods = {}
            for p in unrev:
                lt = p.get("lot", "")
                if lt and lt not in latest_periods:
                    try:
                        arr = Data.load(lt)
                        if arr:
                            latest_periods[lt] = max(int(d.get("period", 0)) for d in arr)
                    except Exception as e:
                        logger.warning("[复盘] 彩种%s最新期读取失败(降级): %s", lt, e)
            for p in unrev:
                processed += 1
                if processed % 5 == 0:
                    self.log(f"复盘进度：{processed}/{total}")
                lot = p.get("lot", "")
                per = p.get("period", 0)
                try:
                    per_int = int(per)
                except Exception:
                    per_int = 0
                if per_int > latest_periods.get(lot, 0):
                    future_count += 1
                    continue
                if not Data.has_period(lot, per):
                    skip_count += 1
                    continue
                act, dt = Data.result(lot, per)
                if not act:
                    skip_count += 1
                    continue
                pn = clean_nums(p["nums"])
                ac = clean_nums(act)
                # 命中计数统一走单一真源（JS-20260917-02）：
                # 3D/排列三 用多重集（组三/豹子号不去重）、七星彩用按位匹配
                # （原走 else 分支按集合算，7 位数字随机也必中 → 命中率恒 100%）。
                from utils.number_utils import count_match
                hits, _ = count_match(lot, pn, ac)
                # 命中类型判定（直选/组选/未中）—— JS-20260724-02 口径统一 + JS-20261106-03 按预测类型分判
                # （直选类三码全中但顺序错 = 未中，绝不标组选；逻辑抽成纯函数 determine_hit_type 以便单测）
                hit_type = determine_hit_type(lot, p.get("type", ""), pn, ac, hits)
                # 复式覆盖度 = 命中号码数 / 主区开奖号码数 —— JS-20260724-03 / JS-20261211-04
                # 只按前区算，与 count_match 的 hits 同口径（蓝球/后区由 prize_tier 单独判）。
                act_num_count = len(parse_reds(ac.split("+")[0]))
                # JS-20260924-32：回写统一走单一真源。此前此处手写 5 个字段却漏了
                # actual（开奖号），与 core/infra/scheduler.py 是同一个遗漏。
                stamp_review(p, actual=act, draw_date=(dt if dt else ""),
                             hits=hits, hit_type=hit_type,
                             coverage=(round(hits / act_num_count, 3) if act_num_count else 0))
                hit_list.append(hits)
                self.schemes.update_hit(p.get("scheme", ""), hits)
                if hits == 0:
                    lot_stats[lot]["0"] += 1
                elif hits == 1:
                    lot_stats[lot]["1"] += 1
                elif hits == 2:
                    lot_stats[lot]["2"] += 1
                else:
                    lot_stats[lot]["3+"] += 1
                lot_stats[lot]["total"] += 1
                self.log(f"【{lot}】期{fmt_period(lot, per)} 命中 {hits} 个")
                time.sleep(0.01)
            valid_count = len(hit_list)
            self.log("=" * 40)
            self.log(f"复盘汇总：有效 {valid_count} 条 / 跳过 {skip_count} 条 / 未开奖 {future_count} 条")
            if valid_count > 0:
                total_hits = sum(hit_list)
                avg_hits = total_hits / valid_count
                hit_rate = len([h for h in hit_list if h > 0]) / valid_count * 100
                self.log(f"总命中 {total_hits} 个 / 平均 {avg_hits:.2f} 个 / 命中率 {hit_rate:.1f}%")
                self.log("口径说明：组选=任意1+码中; 直选=位置精确匹配; 覆盖度=命中号码/开奖号码总数; 与看板口径一致")
                for lot, stats in lot_stats.items():
                    if stats["total"] == 0:
                        continue
                    self.log(f"  {lot}: 0码{stats['0']}期 / 1码{stats['1']}期 / 2码{stats['2']}期 / 3+码{stats['3+']}期")
            self.log("=" * 40)
            self.save_preds()
            self.root.after(0, self.refresh_pred_panel)
            # 智能大脑学习
            if self.brain is not None:
                try:
                    from engines.smart_brain import main_zone_digits
                    reviewed_lots = set(p.get("lot", "") for p in unrev if p.get("reviewed"))
                    for lot_name in reviewed_lots:
                        lot_preds = [p for p in unrev if p.get("lot") == lot_name and p.get("reviewed")]
                        if not lot_preds:
                            continue
                        latest_per = max(p.get("period", 0) for p in lot_preds)
                        if Data.has_period(lot_name, latest_per):
                            act_data, _ = Data.result(lot_name, latest_per)
                            if act_data:
                                # JS-20261208-11：只学主区（副区小号不得算主区命中）
                                act_nums = main_zone_digits(lot_name, act_data)
                                self.brain.learn_from_review(lot_name, lot_preds, act_nums)
                    self.log("智能大脑学习更新完成")
                    # 策略卡提炼: 复盘统计 → 引擎挂钩知识卡（幂等, 失败降级不影响复盘）
                    try:
                        from engines.strategy_cards import refresh_strategy_cards
                        refresh_strategy_cards(on_log=self.log)
                    except Exception as e:
                        self.log(f"策略卡提炼失败(降级跳过): {e}", "DEBUG")
                except Exception as e:
                    self.log(f"智能大脑学习失败: {e}", "WARNING")
        except Exception as e:
            self.log(f"复盘异常: {e}", "ERROR")
            import traceback
            self.log(traceback.format_exc(), "ERROR")
        finally:
            self.set_btns_state('normal')
            self._lock.release()

    # ------------------------------------------------------------------
    # 时间更新
    # ------------------------------------------------------------------
    def _update_time(self):
        """每秒更新顶部时间显示"""
        if hasattr(self, 'time_label') and self.time_label:
            now = datetime.datetime.now()
            self.time_label.config(text=now.strftime('%Y-%m-%d %H:%M:%S'))
        self.root.after(1000, self._update_time)

    # ------------------------------------------------------------------
    # mainloop 代理
    # ------------------------------------------------------------------
    def mainloop(self):
        """启动主事件循环"""
        self.root.mainloop()


# ==================== 入口 ====================
if __name__ == '__main__':
    # JS-20261201-05：单实例保护——重复双击不再开出第二个窗口（日志写两遍、
    # "改了没变化"看错窗口的真正元凶）。逃生舱 JINSHUIYAO_ALLOW_MULTI=1。
    try:
        from utils.single_instance import acquire as _acquire_instance
        _ok, _why = _acquire_instance()
    except Exception:
        _ok, _why = True, "单实例模块不可用，放行"
    if not _ok:
        # JS-20261203-10：用户点门户「启动窗口（桌面程序）」没反应——真因是新进程被
        # 单实例挡下，而提示窗在 pythonw 下常弹不出来（无控制台、或被后台会话吞掉）。
        # 正确做法不是弹提示，而是把已经在跑的那个窗口直接拉到前台。
        try:
            from utils.single_instance import read_lock_pid, activate_window
            _pid = read_lock_pid()
            if _pid and activate_window(_pid):
                sys.exit(0)          # 窗口已前置，静默退出，用户感知就是"点开了"
        except Exception as e:
            print("[单实例] 前置已有窗口失败: %s" % e)
        try:
            tk.Tk().withdraw()  # 隐藏根窗口，只弹提示
            messagebox.showinfo("金水谣助手", "助手已经在运行了，不要重复打开。\n%s\n\n如果确实需要开第二个，请先关闭已有的窗口。" % _why)
        except Exception as e:
            print("[单实例] 提示窗显示失败(不影响退出): %s" % e)
        sys.exit(0)
    # JS-20261203-32：记录本次启动时的源码修改时间。启动器（server/utils.py）
    # 靠它判断"正在跑的窗口是不是旧代码"——否则用户改完代码点启动，永远只能
    # 看到旧窗口（日志里反复"已有实例，已把窗口放到前台"，用户以为程序打不开）。
    try:
        import json as _json
        import time as _time
        _root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        _src = os.path.join(_root, "gui", "main_window.py")
        _boot = os.path.join(_root, "金水谣数据", "log", "gui_boot.json")
        os.makedirs(os.path.dirname(_boot), exist_ok=True)
        with open(_boot, "w", encoding="utf-8") as _f:
            _json.dump({"pid": os.getpid(),
                        "src_mtime": os.path.getmtime(_src),
                        "started": _time.strftime("%Y-%m-%d %H:%M:%S")},
                       _f, ensure_ascii=False)
    except Exception as e:
        # 启动信息只用于"旧代码检测"，写失败不该拦住启动，但必须可查
        print("[GUI] 写 gui_boot.json 失败: %s" % e)
    app = App()
    app.mainloop()