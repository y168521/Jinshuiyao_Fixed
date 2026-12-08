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

    agg = collections.defaultdict(lambda: [0, 0, 0.0])  # [条数, 命中合计, 期望合计]
    for x in rows:
        if not isinstance(x, dict) or not x.get("reviewed"):
            continue
        lot, t = x.get("lot"), x.get("type")
        exp = _PLAY_EXPECTED.get((lot, t))
        if not exp:
            continue
        # JS-20261208-05：七星彩的期望要按「票面形状」算，不能按标签算。
        # 历史「复式」记录被归一化压平成了 6 位单式（见 number_utils 同名注释），
        # 票面既然是单式，随机命中期望就是 0.67 而不是复式的 1.33。
        # 按标签硬套 1.33 会把「标签与票面不符」误报成「常量写错」。
        if lot == "七星彩":
            front = str(x.get("nums") or "").split("+")[0]
            exp = 1.33 if "/" in front else 0.67
        agg[(lot, t)][0] += 1
        agg[(lot, t)][1] += x.get("hits", 0) or 0
        agg[(lot, t)][2] += exp

    for (lot, t), (n, s, exp_sum) in sorted(agg.items()):
        if n < MIN_SAMPLE:
            continue
        exp = exp_sum / n
        if not exp:
            continue
        avg = s / n
        ratio = avg / exp
        if ratio > HIGH or ratio < LOW:
            errs.append(
                "  %s/%s 实际均值 %.2f vs 期望 %.2f（%.2f 倍）偏离过大："
                "要么常量写错，要么数据口径变了" % (lot, t, avg, exp, ratio))
    return errs
