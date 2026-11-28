# -*- coding: utf-8 -*-
"""奖池字段补录（JS-20261127-02）：从官方API抓最新奖池，合并进本地开奖数据。

为什么单独做：抓取器虽然有CWL主路径已加存奖池字段，但它会按优先级降级
（CWL→新浪→彩宝贝→500），降级源没有奖池字段。本脚本只做一件事：
从官方CWL API 拿最新一期的奖池/销售额/派奖/奖级明细，合并进已有记录。
不改号码、不改期号、不删记录，只补字段；旧记录缺字段保持原样。
"""
import json
import os
import sys
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "金水谣数据", "lot_data")
CWL_ENG = {"双色球": "ssq", "七乐彩": "qlc", "福彩3D": "3d"}
# 注意：大乐透/七星彩/快乐8 是体彩玩法，福彩官网(CWL)没有这些数据，
# 之前把 dlt/qxc/kl8 放这里只会拿到空结果，不是网络问题。


def fetch_latest(lot, timeout=15):
    eng = CWL_ENG.get(lot)
    if not eng:
        return None
    url = ("https://www.cwl.gov.cn/cwl_admin/front/cwlkj/search/"
           "kjxx/findDrawNotice?name=%s&issueCount=3" % eng)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        data = json.load(urllib.request.urlopen(req, timeout=timeout))
        return data.get("result") or []
    except Exception:
        return []


def merge(lot, rows_api, dry_run=False):
    path = os.path.join(DATA, "%s.json" % lot)
    if not os.path.isfile(path):
        return {"error": "本地没有 %s 数据文件" % lot}
    with open(path, encoding="utf-8") as f:
        local = json.load(f)
    latest = {int(r["period"]): r for r in local}
    added = 0
    for item in rows_api:
        try:
            per = int(item["code"])
        except (KeyError, ValueError):
            continue
        if per not in latest:
            continue
        row = latest[per]
        changed = False
        for src, dst in (("poolmoney", "奖池"), ("sales", "销售额"),
                         ("addmoney2", "派奖"), ("prizegrades", "奖级明细")):
            val = item.get(src)
            if val not in (None, "") and row.get(dst) != val:
                row[dst] = val
                changed = True
        if changed:
            added += 1
    if added and not dry_run:
        # 用与项目一致的原子写；先备份
        bak = path + ".bak.0"
        with open(bak, "w", encoding="utf-8") as f:
            json.dump(local, f, ensure_ascii=False, indent=1)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(local, f, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
    return {"彩种": lot, "更新期数": added, "总期数": len(local)}


def main():
    lots = sys.argv[1:] or ["双色球", "大乐透", "七乐彩", "七星彩", "快乐8"]
    dry = "--dry" in lots
    lots = [x for x in lots if x != "--dry"]
    for lot in lots:
        if lot not in CWL_ENG:
            print("%s：体彩玩法，福彩官网没有该数据，本脚本暂不支持（不编数据）" % lot)
            continue
        api = fetch_latest(lot)
        if not api:
            print("%s：官方API没返回数据（可能网络问题），跳过" % lot)
            continue
        print(merge(lot, api, dry_run=dry))


if __name__ == "__main__":
    main()
