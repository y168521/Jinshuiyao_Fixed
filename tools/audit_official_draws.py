# -*- coding: utf-8 -*-
"""官方开奖号对账 / 回填（数据真实性专项）。

背景（2026-12-08）：
  1. 七乐彩 lot_data 894 条全部缺「特别号」——官方是 7 个基本号 + 1 个
     特别号，缺了它，二等(6+特别)/四等/六等永远判不到，回测系统性低估奖级。
     根因不在抓取解析，而在保存前的 `_normalize_valid_nums` 把特别号删掉。
  2. 七星彩 lot_data 有 311 条特别号 ≥10，而 500.com 解析器只认 7 位单字符，
     遇到 10~14 会截成 1~4（例：特别号 12 被存成 1）。一旦 500 兜底生效，
     就会把错号写进历史，且「错号比缺号更危险」。
  3. 本工具用官方接口（福彩 CWL / 体彩 sporttery）逐期对账：
        - 主区号码是否一致；
        - 副区/特别号是否缺失或不一致。
     默认只读；`--apply` 才写，且先备份、只改号码不改奖池/销售额等字段。

用法：
    python tools/audit_official_draws.py                 # 只读对账
    python tools/audit_official_draws.py 七乐彩          # 只查指定彩种
    python tools/audit_official_draws.py --apply        # 回填副区/特别号
    python tools/audit_official_draws.py --apply --add-missing  # 顺带补本地缺失期
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import time

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from filters.period_normalizer import PeriodNormalizer  # noqa: E402

DATA_DIR = os.path.join(ROOT, "金水谣数据", "lot_data")
MIN_PERIOD = 2021001
CWL = "https://www.cwl.gov.cn/cwl_admin/front/cwlkj/search/kjxx/findDrawNotice"
SPORT = "https://webapi.sporttery.cn/gateway/lottery/getHistoryPageListV1.qry"
HDR_CWL = {"User-Agent": "Mozilla/5.0", "Referer": "https://www.cwl.gov.cn/"}
HDR_SPORT = {"User-Agent": "Mozilla/5.0", "Referer": "https://static.sporttery.cn/"}

CWL_NAMES = {"福彩3D": "3d", "双色球": "ssq",
             "七乐彩": "qlc", "快乐8": "kl8"}
SPORT_NOS = {"排列三": "35", "七星彩": "04", "大乐透": "85"}


def _tokens(s):
    return [x for x in re.split(r"[,\s]+", str(s or "").strip()) if x]


def _to_ints(v):
    """接受列表或 '01,02' 字符串，统一成 int 列表（工具内部两种写法都出现过）。"""
    if isinstance(v, (list, tuple)):
        return [int(x) for x in v]
    return [int(x) for x in _tokens(v)]


def _fetch_cwl(name, count=2000):
    r = requests.get(CWL, params={"name": name, "issueCount": count, "pageNo": 1,
                                  "pageSize": count, "systemType": "PC"},
                     timeout=30, headers=HDR_CWL)
    r.raise_for_status()
    out = []
    for x in (r.json().get("result") or []):
        code = str(x.get("code") or "").strip()
        red = _tokens(x.get("red"))
        blue = _tokens(x.get("blue"))
        if not code.isdigit() or not red:
            continue
        out.append({"period": code, "red": red, "blue": blue,
                    "time": str(x.get("date") or "")[:10]})
    return out


def _fetch_sport(go, pages=40):
    out = []
    for page in range(1, pages + 1):
        j = requests.get(SPORT, params={"gameNo": go, "provinceId": 0, "pageSize": 100,
                                        "isVerify": 1, "pageNo": page},
                         timeout=20, headers=HDR_SPORT).json()
        lst = (j.get("value") or {}).get("list") or []
        if not lst:
            break
        for x in lst:
            raw = str(x.get("lotteryDrawNum") or "").strip()
            nums = str(x.get("lotteryDrawResult") or "").strip()
            if not raw.isdigit() or not nums:
                continue
            out.append({"period": raw, "nums": nums,
                        "time": str(x.get("lotteryDrawTime") or "")[:10]})
    return out


def _normalize(lot, item):
    """把官方一行归一成 (period:int, main:list[int], extra:list[int]|None, time)。"""
    per = PeriodNormalizer.normalize(int(item["period"]), lot)
    if not isinstance(per, int) or per < MIN_PERIOD:
        return None
    try:
        if "red" in item:
            red = _to_ints(item["red"])
            blue = _to_ints(item.get("blue") or [])
            if lot == "双色球":
                return per, red[:6], blue[:1], item.get("time")
            if lot == "大乐透":
                return per, red[:5], blue[:2], item.get("time")
            if lot == "七乐彩":
                return per, red[:7], (blue[:1] or None), item.get("time")
            if lot in ("福彩3D", "排列三"):
                return per, red[:3], None, item.get("time")
            return per, red, None, item.get("time")
        # sporttery：字符串，可能空格分隔，也可能连写
        parts = _tokens(item.get("nums"))
        if lot == "七星彩":
            if len(parts) == 1:
                s = parts[0]
                if len(s) == 7:
                    return per, [int(c) for c in s[:6]], [int(s[6])], item.get("time")
                if len(s) == 8:
                    return per, [int(c) for c in s[:6]], [int(s[6:])], item.get("time")
                return None
            if len(parts) in (7, 8):
                main = [int(x) for x in parts[:6]]
                sp = int("".join(parts[6:]))
                return per, main, [sp], item.get("time")
            return None
        if lot == "大乐透" and len(parts) >= 7:
            return per, [int(x) for x in parts[:5]], [int(x) for x in parts[5:7]], item.get("time")
        if lot in ("福彩3D", "排列三"):
            return per, [int(x) for x in parts[:3]], None, item.get("time")
        return per, [int(x) for x in parts], None, item.get("time")
    except (TypeError, ValueError):
        return None


def official_rows(lot):
    if lot in CWL_NAMES:
        raw = _fetch_cwl(CWL_NAMES[lot])
    elif lot in SPORT_NOS:
        raw = _fetch_sport(SPORT_NOS[lot])
    else:
        return {}
    out = {}
    for item in raw:
        norm = _normalize(lot, item)
        if norm:
            per, main, extra, t = norm
            out[per] = {"main": main, "extra": extra, "time": t}
    return out


def _local_parse(nums):
    s = str(nums or "")
    if "+" in s:
        a, b = s.split("+", 1)
        return [int(x) for x in _tokens(a)], [int(x) for x in _tokens(b)]
    return [int(x) for x in _tokens(s)], None


def _fmt(lot, main, extra, keep_style=None):
    """按本地既有风格生成 nums。"""
    if lot == "七星彩":
        return ",".join(str(x) for x in main) + "+" + str(extra[0])
    if lot == "七乐彩":
        base = ",".join("%02d" % x for x in main)
        return base + ("+%02d" % extra[0] if extra else "")
    if lot in ("双色球",):
        return ",".join("%02d" % x for x in main) + "+" + ",".join("%02d" % x for x in extra)
    if lot in ("大乐透",):
        return ",".join("%02d" % x for x in main) + "+" + ",".join("%02d" % x for x in extra)
    if lot in ("福彩3D", "排列三"):
        return ",".join("%02d" % x for x in main)
    return ",".join("%02d" % x for x in main)


def audit(lot, apply=False, add_missing=False):
    path = os.path.join(DATA_DIR, lot + ".json")
    if not os.path.isfile(path):
        return {"lot": lot, "error": "本地文件不存在"}
    local = json.load(open(path, encoding="utf-8"))
    by = {int(x["period"]): x for x in local if str(x.get("period", "")).isdigit()}
    official = official_rows(lot)
    if not official:
        return {"lot": lot, "error": "官方接口无数据"}
    overlap = sorted(set(by) & set(official))
    main_bad = []
    extra_missing = []
    extra_bad = []
    for per in overlap:
        lm, le = _local_parse(by[per].get("nums"))
        om, oe = official[per]["main"], official[per]["extra"]
        if lm != om:
            main_bad.append((per, by[per].get("nums"), om, oe))
            continue
        if oe:
            if not le:
                extra_missing.append(per)
            elif le != oe:
                extra_bad.append((per, by[per].get("nums"), om, oe))
    missing = sorted(set(official) - set(by))
    result = {
        "lot": lot, "local": len(by), "official": len(official),
        "overlap": len(overlap), "main_mismatch": len(main_bad),
        "extra_missing": len(extra_missing), "extra_mismatch": len(extra_bad),
        "official_newer": len(missing),
        "samples_main_bad": main_bad[:5],
        "samples_extra_bad": extra_bad[:5],
        "samples_extra_missing": extra_missing[:5],
    }
    if not apply:
        return result

    changed = 0
    backup = path + ".bak_truth_" + time.strftime("%Y%m%d_%H%M%S")
    if extra_missing or extra_bad or (add_missing and missing):
        shutil.copy2(path, backup)
    for per in overlap:
        rec = by[per]
        lm, le = _local_parse(rec.get("nums"))
        om, oe = official[per]["main"], official[per]["extra"]
        if lm != om:
            continue  # 主区不一致不动，交给人工核查
        new_nums = None
        if oe:
            if not le:
                new_nums = _fmt(lot, om, oe)
            elif le != oe:
                new_nums = _fmt(lot, om, oe)
        if new_nums and new_nums != rec.get("nums"):
            rec["nums"] = new_nums
            if official[per].get("time"):
                rec["time"] = official[per]["time"]
            changed += 1
    added = 0
    if add_missing:
        for per in missing:
            o = official[per]
            nums = _fmt(lot, o["main"], o["extra"])
            by[per] = {"period": per, "lottery": lot, "nums": nums,
                       "time": o.get("time") or ""}
            added += 1
        changed += added
    if changed:
        merged = sorted(by.values(), key=lambda x: int(x["period"]))
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            json.dump(merged, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    result.update({"applied_changed": changed, "applied_added": added,
                   "backup": backup if (extra_missing or extra_bad or (add_missing and missing)) else None})
    return result


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("lots", nargs="*", help="彩种，默认全部")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--add-missing", action="store_true")
    args = ap.parse_args()
    lots = args.lots or list(dict.fromkeys(list(CWL_NAMES) + list(SPORT_NOS)))
    for lot in lots:
        try:
            r = audit(lot, apply=args.apply, add_missing=args.add_missing)
        except Exception as e:
            print("[%s] 失败: %s: %s" % (lot, type(e).__name__, e))
            continue
        if r.get("error"):
            print("[%s] %s" % (lot, r["error"]))
            continue
        print("[%s] 本地%d 官方%d 重叠%d | 主区不一致%d 特别号缺失%d 特别号不一致%d 官方多%d" % (
            lot, r["local"], r["official"], r["overlap"], r["main_mismatch"],
            r["extra_missing"], r["extra_mismatch"], r["official_newer"]))
        if r["samples_main_bad"]:
            print("   主区不一致样例:", r["samples_main_bad"])
        if r["samples_extra_bad"]:
            print("   特别号不一致样例:", r["samples_extra_bad"])
        if r["samples_extra_missing"]:
            print("   特别号缺失样例:", r["samples_extra_missing"])
        if args.apply:
            print("   已改 %d 条，新增 %d 条，备份 %s" % (
                r.get("applied_changed", 0), r.get("applied_added", 0), r.get("backup")))


if __name__ == "__main__":
    main()
