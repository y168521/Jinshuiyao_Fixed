"""补齐彩种历史开奖数据（JS-20261203-34）。

背景：本地各彩种覆盖期不一致——双色球/大乐透/七乐彩 2021 年起 890+ 条，
而福彩3D/排列三/快乐8 只有 2026 年 321 条、七星彩只有 252 条。原因是
500.com 对这几个彩种只给最近 30~200 期（历史页已改版），旧代码又靠它抓。

本工具改用官方接口补历史：
  · 福彩（3D/双色球/大乐透/七乐彩）→ 中国福彩网 cwl.gov.cn JSON 接口，issueCount 可取 2000 期
  · 体彩（排列三 go=35 / 七星彩 go=04 / 大乐透 go=85）→ sporttery.cn webapi 分页
  · 快乐8：体彩接口确实查不到，但福彩 CWL 的 name=kl8 能取 2000 条
    （JS-20261206-05 实测 2021082~2026325）。旧版误判为"取不到"导致漏回填。

三条铁律：
  1. 期号先归一化再判合法（5 位旧期号 18100 → 2018100），否则会被当成非法丢掉；
  2. 只留 >= 2021-001，与双色球/大乐透对齐，也避开 4 位旧期号（7019）的歧义；
  3. 本地已有的销售额/奖级明细等字段**保留**，官方接口不返回这些，不许抹掉。

用法：
    python tools/backfill_lottery_history.py            # 全部可补的彩种
    python tools/backfill_lottery_history.py 排列三七星彩  # 只补指定
"""
from __future__ import annotations

import json
import os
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

# 福彩：CWL 的 name 参数（3d/ssq/dlt/qlc）
# JS-20261206-05：快乐8 纳入福彩官方回填。
# 旧注释说"体彩接口查不到，保持现状"——但福彩 CWL 的 kl8 接口
# issueCount=2000 实测能取 2000 条（2021082~2026325，含 351 条 2025 年）。
# 之前漏了这个源，导致快乐8 本地只有 324 条、巡检天天报覆盖不齐。
CWL_NAMES = {"福彩3D": "3d", "双色球": "ssq", "大乐透": "dlt",
             "七乐彩": "qlc", "快乐8": "kl8"}
# 体彩：gameNo
SPORT_NOS = {"排列三": "35", "七星彩": "04", "大乐透": "85"}


def fetch_cwl(name, count=2000):
    r = requests.get(CWL, params={"name": name, "issueCount": count, "pageNo": 1,
                                  "pageSize": count, "systemType": "PC"},
                     timeout=30, headers=HDR_CWL)
    rows = []
    for x in (r.json().get("result") or []):
        code = str(x.get("code") or "").strip()
        red = str(x.get("red") or "").strip()
        if not code.isdigit() or not red:
            continue
        rows.append({"period": code,
                     "nums": ",".join(s.strip() for s in red.split(",") if s.strip()),
                     "time": str(x.get("date") or "")[:10]})
    return rows


def fetch_sport(go, pages=40):
    rows = []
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
            rows.append({"period": raw, "nums": " ".join(nums.split()),
                         "time": str(x.get("lotteryDrawTime") or "")[:10]})
    return rows


def _fmt_nums(lot, raw):
    """把接口返回的号码串转成本地格式。"""
    parts = raw.replace(",", " ").split()
    if lot == "七星彩" and len(parts) == 7:      # 6 位 + 特别号
        return ",".join(parts[:6]) + "+" + parts[6]
    if lot in ("福彩3D", "排列三"):               # 逐位玩法：逗号分隔每位
        return ",".join(parts)
    return ",".join(parts)


def merge(lot, rows):
    path = os.path.join(DATA_DIR, lot + ".json")
    if not os.path.isfile(path):
        print("[%s] 本地文件不存在，跳过" % lot)
        return
    old = json.load(open(path, encoding="utf-8"))
    shutil.copy2(path, path + ".bak_backfill_" + time.strftime("%Y%m%d_%H%M%S"))
    by = {x["period"]: x for x in old
          if isinstance(x.get("period"), int) and x.get("nums")}
    added = skipped = 0
    for it in rows:
        per = PeriodNormalizer.normalize(int(it["period"]), lot)  # 先归一化
        if not isinstance(per, int) or per < MIN_PERIOD:
            skipped += 1
            continue
        nums = _fmt_nums(lot, it["nums"])
        if not nums:
            continue
        base = by.get(per)
        if base is None:
            added += 1
            by[per] = {"period": per, "lottery": lot, "nums": nums,
                       "time": it.get("time") or ""}
        else:
            # 只更新号码/日期；本地已有的销售额/奖级明细等字段保留
            base["nums"] = nums
            if it.get("time"):
                base["time"] = it["time"]
    merged = sorted(by.values(), key=lambda x: x["period"])
    json.dump(merged, open(path, "w", encoding="utf-8"), ensure_ascii=False)
    print("[%s] %d → %d 条（新增 %d，丢弃旧期号 %d）| %s → %s" % (
        lot, len(old), len(merged), added, skipped,
        merged[0]["period"], merged[-1]["period"]))


def main():
    want = set(sys.argv[1:]) or (set(CWL_NAMES) | set(SPORT_NOS))
    for lot, name in CWL_NAMES.items():
        if lot in want:
            try:
                merge(lot, fetch_cwl(name))
            except Exception as e:
                print("[%s] 福彩接口失败: %s" % (lot, e))
    for lot, go in SPORT_NOS.items():
        if lot in want:
            try:
                merge(lot, fetch_sport(go))
            except Exception as e:
                print("[%s] 体彩接口失败: %s" % (lot, e))
    print("完成。快乐8 已纳入福彩官方接口回填（JS-20261206-05）。")


if __name__ == "__main__":
    main()
