# -*- coding: utf-8 -*-
"""足彩历史赛果导入器（人工确认入库，禁止编造）。

为什么需要它（JS-20261213-14）：
    `jinshuiyao/data/matches_real.csv` 是**回测素材**。官方赛果接口
    （webapi.sporttery.cn 开奖页）对本机返回 403，自动补录走不通；而按项目红线
    「赛果必须来自官方可核验来源，缺就写缺，禁止估算或编造」，也不能自己造数据。
    于是缺的不是"抓取代码"，而是一条**安全的人工入库通道**：
      · 只接受人给的可核验 CSV（带来源说明）
      · 逐行做格式 + 内部一致性校验（比分与胜平负必须对得上）
      · 与已有数据去重；同一场比分冲突时**直接中止**，绝不覆盖历史真值
      · 默认 dry-run，写盘前必备份

用法：
    python tools/football_result_import.py --input 我的赛果.csv            # 预演
    python tools/football_result_import.py --input 我的赛果.csv --apply    # 真正写入
    python tools/football_result_import.py --template 赛果模板.csv         # 生成空模板

输入 CSV 列（顺序不限，多余列忽略）：
    match_time, home, away, result, score, source[, league]

退出码：0=成功（含 0 新增）；2=校验失败（有坏行，未写入）；3=运行异常
"""
import argparse
import csv
import os
import re
import shutil
import sys
import time

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CSV_PATH = os.path.join(BASE_DIR, "jinshuiyao", "data", "matches_real.csv")

HEADER = ["match_id", "home", "away", "league", "match_time",
          "result", "score", "collected_at", "source"]
REQUIRED = ["match_time", "home", "away", "result", "score", "source"]
RESULTS = ("主胜", "平", "客胜")
# 明显不可核验的来源标记：出现即拒收（这是防编造的最后一道闸）
FORBIDDEN_SOURCE = ("估算", "推测", "模拟", "测试", "占位", "fake", "mock", "todo", "示例")
_SCORE_RE = re.compile(r"^\s*(\d+)\s*[-:：]\s*(\d+)\s*$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}")


def _day(value):
    """取日期前 10 位（同时校验格式）。"""
    v = (value or "").strip().replace("/", "-")
    if not _DATE_RE.match(v):
        return None
    return v[:10]


def _result_of(home_goals, away_goals):
    if home_goals > away_goals:
        return "主胜"
    if home_goals == away_goals:
        return "平"
    return "客胜"


def validate_row(row, lineno):
    """校验一行；返回 (规范化行, 错误说明)。错误说明为 None 表示通过。"""
    miss = [k for k in REQUIRED if not (row.get(k) or "").strip()]
    if miss:
        return None, "第%d行 缺列: %s" % (lineno, ",".join(miss))
    day = _day(row["match_time"])
    if not day:
        return None, "第%d行 match_time 不是 YYYY-MM-DD: %r" % (lineno, row["match_time"])
    home, away = row["home"].strip(), row["away"].strip()
    if home == away:
        return None, "第%d行 主客队相同: %s" % (lineno, home)
    result = row["result"].strip()
    if result not in RESULTS:
        return None, "第%d行 result 必须是 主胜/平/客胜，实际 %r" % (lineno, result)
    m = _SCORE_RE.match(row["score"])
    if not m:
        return None, "第%d行 score 不是 主-客 比分: %r" % (lineno, row["score"])
    hg, ag = int(m.group(1)), int(m.group(2))
    if _result_of(hg, ag) != result:
        return None, ("第%d行 比分 %d-%d 与 result=%s 矛盾（比分推出来是 %s），"
                      "拒绝入库" % (lineno, hg, ag, result, _result_of(hg, ag)))
    source = row["source"].strip()
    low = source.lower()
    bad = [w for w in FORBIDDEN_SOURCE if w.lower() in low]
    if bad:
        return None, "第%d行 source 含不可核验标记 %s: %r" % (lineno, bad, source)
    return {
        "match_time": day,
        "home": home,
        "away": away,
        "league": (row.get("league") or "").strip(),
        "result": result,
        "score": "%d-%d" % (hg, ag),
        "source": source,
    }, None


def load_existing(path):
    """读已有素材；返回 (行列表, 去重索引)。索引键=(日期,主,客)。"""
    rows, index = [], {}
    if not os.path.isfile(path):
        return rows, index
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            rows.append(r)
            key = (_day(r.get("match_time")), (r.get("home") or "").strip(),
                   (r.get("away") or "").strip())
            index[key] = r
    return rows, index


def read_input(path):
    """读待导入 CSV，返回 (原始行, 错误列表)。"""
    if not os.path.isfile(path):
        return [], ["输入文件不存在: %s" % path]
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        missing = [c for c in REQUIRED if c not in (reader.fieldnames or [])]
        if missing:
            return [], ["输入缺少列: %s（需要 %s）" % (",".join(missing), ",".join(REQUIRED))]
        return list(reader), []


def plan_import(raw_rows, index, next_id):
    """比对已有数据，产出 (待新增, 跳过条数, 冲突列表)。"""
    to_add, skipped, conflicts, seen = [], 0, [], set(index)
    for i, raw in enumerate(raw_rows, start=2):  # 第 1 行是表头
        row, err = validate_row(raw, i)
        if err:
            conflicts.append(err)
            continue
        key = (row["match_time"], row["home"], row["away"])
        if key in seen:
            old = index.get(key)
            if old and (old.get("score") or "").strip() == row["score"]:
                skipped += 1          # 幂等：同一场同一比分重复导入
            else:
                shown = "%s:%s" % (old.get("score"), old.get("result")) if old else "本文件内重复"
                conflicts.append("%s %s vs %s 已有 %s，新给 %s:%s —— 拒绝覆盖历史真值"
                                 % (key[0], key[1], key[2], shown, row["score"], row["result"]))
            continue
        row["match_id"] = "REAL_%04d" % next_id
        next_id += 1
        seen.add(key)
        to_add.append(row)
    return to_add, skipped, conflicts


def _next_id(rows):
    n = 0
    for r in rows:
        m = re.match(r"REAL_(\d+)$", (r.get("match_id") or "").strip())
        if m:
            n = max(n, int(m.group(1)))
    return n + 1


def write_rows(path, rows, new_rows):
    """备份后原子追加，编码与表头格式与现有文件保持一致。"""
    if os.path.isfile(path):
        stamp = time.strftime("%Y%m%d_%H%M%S")
        shutil.copy2(path, path + ".bak_" + stamp)
        print("  · 已备份: %s.bak_%s" % (path, stamp))
    tmp = path + ".tmp"
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(tmp, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=HEADER, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow(r)
        for r in new_rows:
            w.writerow(r)
    os.replace(tmp, path)


def write_template(path):
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(REQUIRED + ["league"])
        w.writerow(["2026-12-07", "主队名", "客队名", "主胜", "2-1",
                    "来源URL或站点名 + 抓取日期", "联赛名"])
    print("模板已生成: %s（每行来源必须写清 URL/站点，否则会被拒收）" % path)


def main(argv=None):
    ap = argparse.ArgumentParser(description="足彩历史赛果导入（人工确认，禁止编造）")
    ap.add_argument("--input", help="待导入 CSV")
    ap.add_argument("--apply", action="store_true", help="真正写入（默认只预演）")
    ap.add_argument("--template", help="生成空模板并退出")
    ap.add_argument("--csv", default=CSV_PATH, help="目标素材路径（默认 matches_real.csv）")
    args = ap.parse_args(argv)

    if args.template:
        write_template(args.template)
        return 0
    if not args.input:
        ap.print_help()
        return 2

    raw_rows, errs = read_input(args.input)
    if errs:
        for e in errs:
            print("  [FAIL]", e)
        return 2
    rows, index = load_existing(args.csv)
    to_add, skipped, conflicts = plan_import(raw_rows, index, _next_id(rows))
    today = time.strftime("%Y-%m-%d")
    for r in to_add:
        r.setdefault("collected_at", today)
        r["collected_at"] = today
        r.setdefault("league", "")

    print("输入 %d 行 | 新增可入库 %d | 重复跳过 %d | 问题 %d"
          % (len(raw_rows), len(to_add), skipped, len(conflicts)))
    for c in conflicts[:20]:
        print("  [FAIL]", c)
    if len(conflicts) > 20:
        print("  …其余 %d 条同类问题省略" % (len(conflicts) - 20))

    if conflicts:
        print("结论: 有 %d 个问题未解决，**未写入任何数据**（修好再导）" % len(conflicts))
        return 2
    if not to_add:
        print("结论: 没有新数据可加（素材已是最新）")
        return 0
    if not args.apply:
        for r in to_add[:5]:
            print("  预览:", r)
        print("结论: 预演通过（%d 条待写入）。确认无误后加 --apply" % len(to_add))
        return 0
    write_rows(args.csv, rows, to_add)
    print("结论: 已写入 %d 条，回测素材最新日期 = %s"
          % (len(to_add), max(r["match_time"] for r in to_add)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
