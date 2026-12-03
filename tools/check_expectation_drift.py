"""期望值对账闸门（JS-20261203-16）。

背景：`_PLAY_EXPECTED` 是手写的"随机命中期望"常量，没人对过账。七星彩曾写成
2.97/3.08/3.00，而按位实际期望只有 0.667（高 4~7 倍），导致 ratio 恒 <0.6 →
大脑判"亏损" → 自动停用该彩种全部玩法（用户表现为"七星彩不出号"）。

能静态判定的坑就必须变成闸门（沿用 JS-20261130-15 铁律）：
用真实复盘数据的平均命中反推，与常量比值超过 2 倍或低于 0.5 倍即报错。
"""
import collections
import json
import os

_BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PRED = os.path.join(_BASE, "金水谣数据", "predictions.json")

MIN_SAMPLE = 20          # 样本太少不判（小样本噪声大）
LOW, HIGH = 0.5, 2.0     # 实际均值 / 期望 的合理区间


def check():
    """返回错误列表（空=通过）。供 check_consistency 调用。"""
    errs = []
    try:
        from engines.prediction_service import _PLAY_EXPECTED
    except Exception as e:
        return ["  期望值对账：导入 _PLAY_EXPECTED 失败：%s" % e]
    if not os.path.isfile(PRED):
        return errs
    try:
        data = json.load(open(PRED, encoding="utf-8"))
    except Exception as e:
        return ["  期望值对账：predictions.json 读不了：%s" % e]
    rows = data if isinstance(data, list) else (
        data.get("predictions") or data.get("data") or [])

    agg = collections.defaultdict(lambda: [0, 0])
    for x in rows:
        if not isinstance(x, dict) or not x.get("reviewed"):
            continue
        k = (x.get("lot"), x.get("type"))
        agg[k][0] += 1
        agg[k][1] += x.get("hits", 0) or 0

    for (lot, t), (n, s) in sorted(agg.items()):
        if n < MIN_SAMPLE:
            continue
        exp = _PLAY_EXPECTED.get((lot, t))
        if not exp:
            continue
        avg = s / n
        ratio = avg / exp
        if ratio > HIGH or ratio < LOW:
            errs.append(
                "  %s/%s 实际均值 %.2f vs 期望 %.2f（%.2f 倍）偏离过大："
                "要么常量写错，要么数据口径变了" % (lot, t, avg, exp, ratio))
    return errs
