# -*- coding: utf-8 -*-
"""日志速览（不用复制日志）—— 一条命令看"最近发生了什么、有没有问题"。

背景：用户反馈"日志太多复制不过来"。日志有 14MB、上万个 jsonl 条目，
人没法整段复制给人看。本工具把关键信息压成一页摘要：
  1. 各日志文件大小与最后更新时间；
  2. 最近的错误/告警（只挑 level=error/warn + 未抑制的告警）；
  3. 定时任务最近一次执行的成功/失败；
  4. 一句话结论。

只读，不改任何日志。

用法：
    py -3.14 tools/log_brief.py            # 最近 24 小时摘要
    py -3.14 tools/log_brief.py --hours 72 # 自定义时间窗
    py -3.14 tools/log_brief.py --errors   # 只看错误/告警
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections import Counter

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.environ.get("JINSHUIYAO_DATA",
                          os.path.join(PROJECT_ROOT, "金水谣数据"))
LOG_DIR = os.path.join(DATA_DIR, "log")


def _human_size(n):
    for unit in ("B", "K", "M", "G"):
        if n < 1024:
            return "%.0f%s" % (n, unit)
        n /= 1024.0
    return "%.1fT" % n


def _rel_time(ts_epoch):
    if not ts_epoch:
        return "未知"
    d = time.time() - ts_epoch
    if d < 3600:
        return "%.0f 分钟前" % (d / 60)
    if d < 86400:
        return "%.1f 小时前" % (d / 3600)
    return "%.1f 天前" % (d / 86400)


def _iter_jsonl(path):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    yield json.loads(line)
                except Exception:
                    continue
    except FileNotFoundError:
        return


def _parse_ts(obj):
    """尽力从一条记录里取时间戳（epoch 秒）。"""
    if isinstance(obj.get("epoch"), (int, float)):
        return float(obj["epoch"])
    for k in ("time", "ts", "timestamp"):
        v = obj.get(k)
        if not v:
            continue
        s = str(v).replace("T", " ")[:19]
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
            try:
                return time.mktime(time.strptime(s, fmt))
            except ValueError:
                continue
    return None


def file_overview():
    rows = []
    if not os.path.isdir(LOG_DIR):
        return rows
    for name in os.listdir(LOG_DIR):
        if not (name.endswith(".log") or name.endswith(".jsonl")):
            continue
        p = os.path.join(LOG_DIR, name)
        try:
            st = os.stat(p)
        except OSError:
            continue
        rows.append((name, st.st_size, st.st_mtime))
    rows.sort(key=lambda r: r[1], reverse=True)
    return rows


def recent_errors(hours):
    """从 alert_hub / operation_log / scheduler_exec 里挑错误与告警。"""
    cutoff = time.time() - hours * 3600
    alerts = []
    # 1) alert_hub.jsonl：未抑制的告警
    for rec in _iter_jsonl(os.path.join(LOG_DIR, "alert_hub.jsonl")):
        ts = _parse_ts(rec)
        if ts and ts >= cutoff and not rec.get("suppressed"):
            alerts.append({
                "source": "告警中心",
                "level": (rec.get("level") or "").upper() or "WARN",
                "check": rec.get("check", ""),
                "message": rec.get("message", ""),
                "fix": rec.get("how_to_fix", ""),
                "ts": ts,
            })
    # 2) operation_log.jsonl：level=error/warn
    for rec in _iter_jsonl(os.path.join(LOG_DIR, "operation_log.jsonl")):
        if (rec.get("level") or "").lower() not in ("error", "warn", "warning"):
            continue
        ts = _parse_ts(rec)
        if ts and ts >= cutoff:
            alerts.append({
                "source": "操作日志",
                "level": (rec.get("level") or "").upper(),
                "check": rec.get("op", ""),
                "message": rec.get("detail", ""),
                "fix": "",
                "ts": ts,
            })
    # 3) scheduler_exec.jsonl：失败的定时任务
    for rec in _iter_jsonl(os.path.join(LOG_DIR, "scheduler_exec.jsonl")):
        if rec.get("success") is False:
            ts = _parse_ts(rec)
            if ts and ts >= cutoff:
                alerts.append({
                    "source": "定时任务",
                    "level": "ERROR",
                    "check": rec.get("name", ""),
                    "message": rec.get("error", "") or "执行失败",
                    "fix": "",
                    "ts": ts,
                })
    alerts.sort(key=lambda a: a["ts"], reverse=True)
    return alerts


def scheduler_summary():
    path = os.path.join(LOG_DIR, "scheduler_lastrun.json")
    try:
        data = json.load(open(path, encoding="utf-8"))
    except Exception:
        return []
    rows = []
    for name, v in data.items():
        if isinstance(v, str):
            rows.append((name, v, ""))
    rows.sort(key=lambda r: r[1], reverse=True)
    return rows[:8]


def main():
    ap = argparse.ArgumentParser(description="日志速览（只读）")
    ap.add_argument("--hours", type=float, default=24, help="时间窗（小时）")
    ap.add_argument("--errors", action="store_true", help="只看错误/告警")
    args = ap.parse_args()

    print("=" * 68)
    print("  日志速览 · 最近 %.0f 小时 · %s" % (args.hours, time.strftime("%Y-%m-%d %H:%M")))
    print("=" * 68)

    if not args.errors:
        print("\n【日志文件】（按大小，Top 8）")
        for name, size, mt in file_overview()[:8]:
            print("  %-32s %8s   %s" % (name, _human_size(size),
                                         _rel_time(mt)))

    errs = recent_errors(args.hours)
    print("\n【错误 / 告警】共 %d 条" % len(errs))
    if errs:
        # 按 check 归类，避免刷屏
        c = Counter((e["level"], e["check"]) for e in errs)
        for (lvl, chk), n in c.most_common(8):
            sample = next(e for e in errs if e["level"] == lvl and e["check"] == chk)
            print("  [%s] %-18s ×%d  %s" % (lvl, chk or "-", n,
                                            (sample["message"] or "")[:44]))
            if sample["fix"]:
                print("        建议: %s" % sample["fix"][:56])
    else:
        print("  (无)")

    if not args.errors and args.hours <= 48:
        print("\n【定时任务最近一次执行】")
        for name, ts, _ in scheduler_summary():
            print("  %-26s %s" % (name, ts.replace("T", " ")[:19]))

    print("\n" + "=" * 68)
    if errs:
        print("  一句话：最近 %.0f 小时有 %d 条错误/告警，看上面最高频的那些。" % (args.hours, len(errs)))
    else:
        print("  一句话：最近 %.0f 小时没有错误/告警，系统平稳。" % args.hours)
    return 0


if __name__ == "__main__":
    sys.exit(main())
