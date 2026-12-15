#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""事后复查清单（post-check）—— 闭环最后一层：上线后到底有没有按预期跑？

JS-20261215-24（CR-20261215-07 集思广益：三个模型都指到"闭环最缺事后观察/效果跟踪"）：
- 定时任务/部署/外部依赖类改动，收工时把"稍后要观察什么、截止何时、怎么验"写进清单；
- health_watch 每日体检调用 due_pending()：到点还没复查 → 告警，避免"改完就算完"；
- 复查过用 done --result 记下实测输出（不写"已处理"这种空话）。

数据文件：金水谣数据/log/待复查清单.json
用法：
  python tools/post_check.py add "情绪日报18:30自动触发是否rc=0" --due "2026-12-15 19:05" --how "Get-ScheduledTaskInfo 的 LastTaskResult + deliverables 当日文件" --js JS-20261215-20
  python tools/post_check.py list
  python tools/post_check.py due [--now "2026-12-16 09:30"]
  python tools/post_check.py done PC-20261215-01 --result "rc=0，报告已生成"
"""
import argparse
import json
import os
import sys
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STORE = os.path.join(ROOT, "金水谣数据", "log", "待复查清单.json")
_FMT = "%Y-%m-%d %H:%M"


def _parse_dt(v):
    if isinstance(v, datetime):
        return v
    s = str(v or "").strip().replace("T", " ")
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d %H", "%Y-%m-%d"):
        try:
            return datetime.strptime(s[:len(fmt) + 2] if fmt.endswith("%S") else s[:16], fmt)
        except ValueError:
            continue
    raise ValueError("时间格式应为 YYYY-MM-DD HH:MM（得到 %r）" % (v,))


def now_dt(now=None):
    return datetime.now() if now is None else _parse_dt(now)


def load(path=None):
    p = path or STORE
    if not os.path.isfile(p):
        return {"items": []}
    try:
        with open(p, "r", encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict) and isinstance(d.get("items"), list):
            return d
    except Exception as e:
        import logging
        logging.getLogger(__name__).warning("[post_check] 读取待复查清单失败: %s", e)
    return {"items": []}


def save(d, path=None):
    p = path or STORE
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=2)
    os.replace(tmp, p)


def new_id(d, now=None):
    day = now_dt(now).strftime("%Y%m%d")
    nums = [int(i["id"].split("-")[-1]) for i in d.get("items", [])
            if str(i.get("id", "")).startswith("PC-%s-" % day)
            and str(i.get("id", "")).split("-")[-1].isdigit()]
    return "PC-%s-%02d" % (day, (max(nums) + 1) if nums else 1)


def add(what, due, how="", js="", path=None, now=None):
    what = (what or "").strip()
    if len(what) < 4:
        raise ValueError("what 太短，写清楚要看什么（≥4字）")
    due_s = now_dt(due).strftime(_FMT)
    d = load(path)
    item = {
        "id": new_id(d, now=now), "what": what, "due": due_s, "how": (how or "").strip(),
        "js": (js or "").strip(), "status": "pending",
        "created": now_dt(now).strftime(_FMT), "result": "", "checked_at": "",
    }
    d["items"].append(item)
    save(d, path)
    return item


def mark_done(iid, result, path=None, now=None):
    result = (result or "").strip()
    if len(result) < 2:
        raise ValueError("复查结果必须写实测输出（≥2字），不许空话")
    d = load(path)
    for it in d.get("items", []):
        if it.get("id") == iid:
            it["status"] = "done"
            it["result"] = result
            it["checked_at"] = now_dt(now).strftime(_FMT)
            save(d, path)
            return it
    raise KeyError("找不到待复查项: %s" % iid)


def due_pending(path=None, now=None):
    """到点且还没复查的项（health_watch 等巡检用）。"""
    t = now_dt(now)
    out = []
    for it in load(path).get("items", []):
        if it.get("status") != "pending":
            continue
        try:
            due = _parse_dt(it.get("due"))
        except ValueError:
            continue
        if due <= t:
            out.append(it)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="事后复查清单（闭环最后一层）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("add")
    p.add_argument("what")
    p.add_argument("--due", required=True)
    p.add_argument("--how", default="")
    p.add_argument("--js", default="")
    sub.add_parser("list")
    p2 = sub.add_parser("due")
    p2.add_argument("--now", default=None)
    p3 = sub.add_parser("done")
    p3.add_argument("iid")
    p3.add_argument("--result", required=True)
    a = ap.parse_args(argv)
    try:
        if a.cmd == "add":
            it = add(a.what, a.due, a.how, a.js)
            print("已登记 %s（due %s）：%s" % (it["id"], it["due"], it["what"]))
        elif a.cmd == "list":
            items = load().get("items", [])
            if not items:
                print("（空）")
            for it in items:
                extra = (" => " + it["result"][:40]) if it.get("result") else ""
                print("%s [%s] due=%s js=%s %s%s" % (
                    it["id"], it["status"], it["due"], it.get("js", ""), it["what"][:40], extra))
        elif a.cmd == "due":
            xs = due_pending(now=a.now)
            if not xs:
                print("无到期待复查项")
            for it in xs:
                print("到期未复查 %s | due=%s | %s | 怎么验: %s" % (
                    it["id"], it["due"], it["what"], it.get("how", "")))
        elif a.cmd == "done":
            it = mark_done(a.iid, a.result)
            print("已复查 %s：%s" % (it["id"], it["result"][:80]))
    except Exception as e:
        print("[post_check] FAIL: %s" % e)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
