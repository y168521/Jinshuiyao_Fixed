# -*- coding: utf-8 -*-
"""官方字段补录：奖池 / 销售额 / 奖级明细（JS-20261127-02 建立，JS-20261211-01 升级为全历史）

【这个工具只做一件事】
  把官方开奖公告里的「奖池 / 销售额 / 奖级明细」补进本地 lot_data。
  **不改期号、不改号码、不改开奖时间**；本地已经有值的一律不覆盖（只补空白）。
  写盘前会自己再比对一遍「期号/号码/时间」，只要有一处变了就拒绝写盘。

【为什么以前补不全】
  旧版只抓「最新 3 期」、只认福彩 CWL，体彩三个玩法直接跳过。
  2026-12-11 实测发现体彩官方也有全历史接口（带销售额/奖池/奖级明细），
  于是升级为「全历史 + 七个彩种 + 两个官方源」。

【两个官方源（2026-12-11 实测可用）】
  中国福彩 CWL        ：双色球 ssq / 七乐彩 qlc / 福彩3D 3d / 快乐8 kl8
  中国体彩 sporttery  ：大乐透 85 / 七星彩 04 / 排列三 35
  注意：体彩接口不带 Referer 会回 567，必须带官方静态站 Referer（JS-20261209-02）。

【哪个彩种补哪些字段 —— 不是漏写，是有意收窄】
  双色球 / 七乐彩 / 大乐透：奖池 + 销售额 + 奖级明细
      本地奖级明细就是「type 1..N + typenum + typemoney」的简单结构，与官方口径一致。
  快乐8：只补奖池 + 销售额
      本地奖级明细是自编码玩法键（x10z10 / x9z8 …，39 档），跟官方接口顺序不是一个口径，
      强行按序号映射等于编造，所以不碰。
  福彩3D：只补销售额
      本地奖级明细是 7 档空占位；官方 3D 是「单选/组选3/组选6」，语义与「一~六等奖」不同，
      硬塞进去会让奖级判定错位，所以不碰。
  七星彩 / 排列三：只补奖池 + 销售额
      本地从来没有奖级明细字段，不新增结构，避免影响依赖「type 1..6」的旧逻辑。

【用法】
    python tools/backfill_pool.py                 # 全部 7 彩种，只报告（不动文件）
    python tools/backfill_pool.py 双色球 大乐透    # 只查指定彩种
    python tools/backfill_pool.py --apply         # 真写（自动备份 + 写盘前自检）
    python tools/backfill_pool.py --apply --max-pages 60

【报告】金水谣数据/log/lottery_backfill_report.json（每次覆盖，含每彩种补了多少、号码有没有对不上）
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "金水谣数据", "lot_data")
REPORT = os.path.join(ROOT, "金水谣数据", "log", "lottery_backfill_report.json")

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

# 彩种 → 数据源 / 接口代号 / 允许补的字段（字段收窄理由见模块 docstring）
LOTS = {
    "双色球": {"src": "cwl", "code": "ssq", "fields": ("奖池", "销售额", "奖级明细")},
    "七乐彩": {"src": "cwl", "code": "qlc", "fields": ("奖池", "销售额", "奖级明细")},
    "福彩3D": {"src": "cwl", "code": "3d", "fields": ("销售额",)},
    "快乐8": {"src": "cwl", "code": "kl8", "fields": ("奖池", "销售额")},
    "大乐透": {"src": "spt", "code": "85", "fields": ("奖池", "销售额", "奖级明细")},
    "七星彩": {"src": "spt", "code": "04", "fields": ("奖池", "销售额")},
    "排列三": {"src": "spt", "code": "35", "fields": ("奖池", "销售额")},
}


# --------------------------------------------------------------------------
# 归一化
# --------------------------------------------------------------------------
def normalize_money(v):
    """'1,234,567.00' / '---' / 1234.0 → 纯数字字符串；无值/零/占位符 → ''。"""
    s = str(v if v is not None else "").strip()
    s = s.replace(",", "").replace("¥", "").replace("￥", "").replace(" ", "")
    if s in ("", "-", "--", "---", "—", "null", "None"):
        return ""
    try:
        f = float(s)
    except (TypeError, ValueError):
        return ""
    if f <= 0:
        return ""
    if abs(f - round(f)) < 1e-6:
        return "%d" % int(round(f))
    return "%.2f" % f


def _nums_ints(v):
    """'01,02,06,18,34+08,11' / '1 4 4' → [1,2,6,18,34,8,11]。"""
    s = str(v or "").replace("+", ",").replace(" ", ",")
    out = []
    for token in s.split(","):
        token = token.strip()
        if token.isdigit():
            out.append(int(token))
    return out


def _cwl_period(row):
    code = str(row.get("code") or "").strip()
    return int(code) if code.isdigit() else 0


def _spt_period(row):
    num = str(row.get("lotteryDrawNum") or "").strip()
    if not num.isdigit():
        return 0
    return int("20" + num) if len(num) == 5 else int(num)


def _cwl_grades(rows):
    """CWL prizegrades → [{type, typenum, typemoney}]，原样保留空档（双色球第 7 档本就是空占位）。"""
    out = []
    for i, g in enumerate(rows or []):
        raw_type = g.get("type")
        try:
            gtype = int(raw_type)
        except (TypeError, ValueError):
            gtype = i + 1
        out.append({"type": gtype,
                    "typenum": str(g.get("typenum") or "").strip(),
                    "typemoney": normalize_money(g.get("typemoney"))})
    return out


def _spt_grades(rows):
    """sporttery prizeLevelList → [{type, name, typenum, typemoney}]，按官方给出的顺序编号。"""
    out = []
    for i, g in enumerate(rows or []):
        out.append({"type": i + 1,
                    "name": str(g.get("prizeLevel") or "").strip(),
                    "typenum": str(g.get("stakeCount") or "").strip(),
                    "typemoney": normalize_money(g.get("stakeAmountFormat")
                                                 or g.get("stakeAmount"))})
    return out


def norm_cwl_row(row):
    return {
        "period": _cwl_period(row),
        "nums": _nums_ints(row.get("red")) + _nums_ints(row.get("blue")),
        "销售额": normalize_money(row.get("sales")),
        "奖池": normalize_money(row.get("poolmoney")),
        "奖级明细": _cwl_grades(row.get("prizegrades")),
        "开奖日": str(row.get("date") or "")[:10],
    }


def norm_spt_row(row):
    return {
        "period": _spt_period(row),
        "nums": _nums_ints(row.get("lotteryDrawResult")),
        "销售额": normalize_money(row.get("totalSaleAmount")),
        "奖池": normalize_money(row.get("poolBalance")),
        "奖级明细": _spt_grades(row.get("prizeLevelList")),
        "开奖日": str(row.get("lotteryDrawTime") or "")[:10],
    }


# --------------------------------------------------------------------------
# 抓取
# --------------------------------------------------------------------------
def _get_json(url, headers, retries=3, timeout=25):
    h = {"User-Agent": UA, "Accept": "application/json, text/plain, */*",
         "Accept-Language": "zh-CN,zh;q=0.9"}
    h.update(headers or {})
    last = None
    for _ in range(max(1, retries)):
        try:
            req = urllib.request.Request(url, headers=h)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8", "ignore"))
        except Exception as e:  # 网络抖动/被封都算，重试
            last = e
            time.sleep(1.2)
    return None


def fetch_official(lot, stop_period, max_pages=80, sleep=0.35):
    """翻页拉官方历史，直到覆盖到本地最早一期（stop_period）为止。"""
    spec = LOTS[lot]
    rows = []
    page = 1
    while page <= max_pages:
        if spec["src"] == "cwl":
            url = ("https://www.cwl.gov.cn/cwl_admin/front/cwlkj/search/kjxx/findDrawNotice"
                   "?name=%s&pageNo=%d&pageSize=100&systemType=PC" % (spec["code"], page))
            data = _get_json(url, {"Referer": "https://www.cwl.gov.cn/"})
            raw = (data or {}).get("result") or []
            norm = norm_cwl_row
        else:
            url = ("https://webapi.sporttery.cn/gateway/lottery/getHistoryPageListV1.qry"
                   "?gameNo=%s&provinceId=0&pageSize=100&isVerify=1&pageNo=%d"
                   % (spec["code"], page))
            data = _get_json(url, {"Referer": "https://static.sporttery.cn/",
                                   "Origin": "https://static.sporttery.cn"})
            raw = ((data or {}).get("value") or {}).get("list") or []
            norm = norm_spt_row
        if not raw:
            break
        batch = []
        for item in raw:
            try:
                row = norm(item)
            except Exception:
                continue
            if row["period"] > 0:
                batch.append(row)
        if not batch:
            break
        rows.extend(batch)
        if min(r["period"] for r in batch) <= stop_period:
            break
        page += 1
        time.sleep(sleep)
    return rows


# --------------------------------------------------------------------------
# 计划 / 写盘（纯函数，便于单测）
# --------------------------------------------------------------------------
def _is_empty(v):
    if v is None:
        return True
    if isinstance(v, str):
        return v.strip() == ""
    if isinstance(v, (list, dict, tuple)):
        return len(v) == 0
    return False


def _grades_has_value(grades):
    """奖级明细只有在含真实注数或奖金时才算「有值」，纯空占位不补。"""
    if not isinstance(grades, list):
        return False
    for g in grades:
        if not isinstance(g, dict):
            continue
        if str(g.get("typenum") or "").strip() or str(g.get("typemoney") or "").strip():
            return True
    return False


def _acceptable(field, value):
    if _is_empty(value):
        return False
    if field == "奖级明细":
        return _grades_has_value(value)
    return True


def plan_fills(local_rows, official_rows, fields):
    """算出每期该补什么。返回 (fills, stats)。只补空白，不覆盖已有值。"""
    official = {}
    for row in official_rows:
        official.setdefault(int(row["period"]), row)

    fills = {}
    stats = {"本地期数": len(local_rows), "官方期数": len(official_rows),
             "可补期数": 0, "字段次数": 0, "号码不一致": [], "官方缺本期数": 0,
             "官方有本地无": 0}
    local_periods = set()
    field_count = {}
    for item in local_rows:
        period = int(item["period"])
        local_periods.add(period)
        off = official.get(period)
        if off is None:
            stats["官方缺本期数"] += 1
            continue
        local_nums = _nums_ints(item.get("nums"))
        if local_nums and off["nums"] and local_nums != off["nums"]:
            stats["号码不一致"].append(period)
        patch = {}
        for field in fields:
            if _is_empty(item.get(field)) and _acceptable(field, off.get(field)):
                patch[field] = off[field]
        if patch:
            fills[period] = patch
            stats["可补期数"] += 1
            stats["字段次数"] += len(patch)
            for field in patch:
                field_count[field] = field_count.get(field, 0) + 1
    stats["官方有本地无"] = len([p for p in official if p not in local_periods])
    stats["分字段"] = field_count
    return fills, stats


def apply_fills(lot, local_rows, fills, data_dir=None, dry_run=True, stamp=None):
    """把补丁写回文件。写盘前自检期号/号码/时间没被改动，否则拒绝。"""
    if not fills:
        return {"写入期数": 0}
    path = os.path.join(data_dir or DATA, lot + ".json")
    before = [(int(r["period"]), str(r.get("nums") or ""), str(r.get("time") or ""))
              for r in local_rows]
    for item in local_rows:
        patch = fills.get(int(item["period"]))
        if patch:
            item.update(patch)
    after = [(int(r["period"]), str(r.get("nums") or ""), str(r.get("time") or ""))
             for r in local_rows]
    if before != after:
        raise AssertionError("写盘前自检失败：期号/号码/时间被改动（%s），已拒绝写盘" % lot)
    if dry_run:
        return {"写入期数": 0, "预计写入": len(fills), "状态": "试运行未写盘"}

    stamp = stamp or time.strftime("%Y%m%d_%H%M%S")
    bak = "%s.bak.%s" % (path, stamp)
    shutil.copy2(path, bak)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(local_rows, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)
    return {"写入期数": len(fills), "备份": os.path.basename(bak)}


def load_local(lot, data_dir=None):
    path = os.path.join(data_dir or DATA, lot + ".json")
    with open(path, encoding="utf-8") as f:
        rows = json.load(f)
    rows = [r for r in rows if isinstance(r, dict) and str(r.get("period") or "").isdigit()]
    return rows


# --------------------------------------------------------------------------
# 主流程
# --------------------------------------------------------------------------
def run(lots=None, apply=False, max_pages=80):
    lots = list(lots or LOTS.keys())
    report = {}
    for lot in lots:
        if lot not in LOTS:
            report[lot] = {"错误": "不认识的彩种"}
            continue
        try:
            local = load_local(lot)
        except FileNotFoundError:
            report[lot] = {"错误": "本地没有该彩种数据文件"}
            continue
        stop = min(int(r["period"]) for r in local)
        official = fetch_official(lot, stop, max_pages=max_pages)
        if not official:
            report[lot] = {"错误": "官方接口没返回数据（网络问题或接口变更），未改动本地文件"}
            continue
        fills, stats = plan_fills(local, official, LOTS[lot]["fields"])
        written = apply_fills(lot, local, fills, dry_run=not apply)
        stats.update(written)
        stats["数据源"] = "%s:%s" % (LOTS[lot]["src"], LOTS[lot]["code"])
        report[lot] = stats
    return report


def format_report(report):
    lines = []
    lines.append("%-6s %8s %8s %10s %10s %s"
                 % ("彩种", "本地期", "可补期", "号码不一致", "官方缺期", "分字段"))
    for lot, st in report.items():
        if "错误" in st:
            lines.append("%-6s %s" % (lot, st["错误"]))
            continue
        detail = " ".join("%s%d" % (k, v) for k, v in sorted(st.get("分字段", {}).items()))
        lines.append("%-6s %8d %8d %10d %10d %s"
                     % (lot, st["本地期数"], st["可补期数"], len(st["号码不一致"]),
                        st["官方缺本期数"], detail or "-"))
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description="官方奖池/销售额/奖级明细 全历史补录")
    parser.add_argument("lots", nargs="*", help="彩种名，留空=全部 7 个")
    parser.add_argument("--apply", action="store_true", help="真写盘（默认只报告）")
    parser.add_argument("--dry", action="store_true", help="显式试运行（默认行为）")
    parser.add_argument("--max-pages", type=int, default=80, help="每个彩种最多翻多少页（每页100期）")
    args = parser.parse_args(argv)

    report = run(args.lots or None, apply=args.apply and not args.dry,
                 max_pages=args.max_pages)
    print(format_report(report))
    try:
        os.makedirs(os.path.dirname(REPORT), exist_ok=True)
        with open(REPORT, "w", encoding="utf-8") as f:
            json.dump({"generated": time.strftime("%Y-%m-%d %H:%M:%S"),
                       "applied": bool(args.apply and not args.dry),
                       "detail": report}, f, ensure_ascii=False, indent=2)
        print("\n报告已写入：%s" % REPORT)
    except Exception as e:
        print("\n报告写入失败（不影响数据）：%s" % e)
    if not args.apply:
        print("提示：以上为试运行，本地文件未改动；确认后加 --apply 真写。")
    return report


if __name__ == "__main__":
    main()
