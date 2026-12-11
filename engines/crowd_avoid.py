# -*- coding: utf-8 -*-
"""
多彩种通用的「单独组一注」+ 撞号风险检查（JS-20261127-01）。

【铁律 —— 写在这里，不靠记忆】
  1. 不提高中奖率：任何一注的中奖概率由玩法规则定死（双色球 1/1772万）。
     本模块绝不声称"更可能中"，只做"万一中了少跟人分"的优化。
  2. 不一刀切避生日号：真实数据双色球 66.4% 的开奖全落在 1-31，
     全避开等于放弃 2/3 机会。只避"极端形态"：
       · 极端和值（真实数据只占 9%）
       · 3 连及以上（真实数据 8.4%）
       · 号码全挤在 1-12（生日"月份区"，别人最扎堆）
     这些形态开奖少见、选的人却多，避开才划算。
  3. 号码区间一律读 config.LOTTERY_RULES（单一真源），不在这里写死。
  4. 快乐8 选十：号码多、撞号概念弱，只做轻度检查，不强行套用 3D 规则。
  5. 【JS-20261130-11】「大跳空顺眼处理」不是概率优化，不许被后人当成规律学：
     用户看到 02,20,22 觉得 2→20 太怪，怀疑 BUG。tools/verify_crowd_gap.py
     用真实开奖实算：历史出现率 ≈ 纯随机模拟 → 开奖本就随机，不是 BUG，
     也不代表这种号更不会中（更不暗示更会中）。
     这里只把最扎眼的约 10% 形态温和重抽，纯为观感；绝不升风险等级、
     绝不写进「少分奖」成绩、绝不说它更可能或更不可能中。
     诚实记一笔取舍：大跳空号大众反而极少选，从「少分奖」看并不吃亏，
     躲开它对撞号率影响可忽略；这么做只为让用户看着顺眼、不疑心程序坏了。

【为什么不用现有 FormatGen】
  FormatGen 是用户用惯的预测流程，侵入它就可能改变已有产出。
  本模块独立，只做"单独组一注"这一件事，谁都能单独调用。
"""
import random
import re
import math

from config import LOTTERY_RULES

# 真实开奖统计（见 tools/verify_avoid_crowd.py，889/887 期实算）
SUM_BAND = {
    "双色球": (67, 136),
    "大乐透": (51, 125),
    "七乐彩": (60, 130),
    "福彩3D": (6, 24),
    "排列三": (6, 24),
    "七星彩": (14, 42),
    "快乐8": (300, 440),   # 选十：10 号均值约 40.5，和值约 405
}
# JS-20261211-03：逐号“大众热度”实测系数（官方一等奖注数反推，不是拍脑袋）。
# 方法：ln((一等奖注数+0.5)/销售额) 对号码形态做 OLS，控制销售额。
# 样本：双色球 895 期 / 大乐透 1103 期 / 七乐彩 895 期；分半复核方向一致。
#   · 双色球：1-12 号系数 +0.179(t=3.69)，高段(29-33) 系数 -0.141(t=-3.05)
#   · 大乐透：1-12 号系数 +0.130(t=2.61)，高段(31-35) 系数 -0.168(t=-3.34，两半都显著)
#   · 七乐彩：1-12 号系数 +0.102(t=2.18)，高段不显著（按 0 处理）
# 系数为正 = 这类号码更受欢迎（中奖后分奖更多）；实现时按 -0.5×系数 做温和反向偏好，
# 只影响“少分奖”，不影响中奖概率。
POPULARITY_TILT = {
    "双色球": {"low_max": 12, "high_min": 29, "low_beta": 0.179, "high_beta": -0.141},
    "大乐透": {"low_max": 12, "high_min": 31, "low_beta": 0.130, "high_beta": -0.168},
    "七乐彩": {"low_max": 12, "high_min": 26, "low_beta": 0.102, "high_beta": 0.0},
}
TILT_STRENGTH = 0.5  # 只取实测效应的一半，宁可少优化，不把噪声当规律

CROWD_NOTE = "提示：本组号不提高中奖率，只尽量避开大众扎堆的形态，减少万一中奖后的分奖人数。"
# JS-20261211-03：只有「浮动奖」彩种才存在分奖人数问题；固定奖彩种
# （3D/排列三/七星彩/快乐8）撞不撞号都不影响奖金，不能拿"少分奖"当卖点。
PARI_MUTUEL_LOTS = {"双色球", "大乐透", "七乐彩"}

# JS-20261130-11：各彩种「最大相邻跳空」的历史 90 分位，达到即重抽。
# 来源 tools/verify_crowd_gap.py 实算：双色球 890 期=15、大乐透 888 期=18、
# 七乐彩 890 期=13。只列选号型；数字型(3D/排列三/七星彩)按位取数、
# 快乐8 号码多且撞号概念弱，都不套用（见铁律第 4/5 条）。
# 数据更新后该脚本会断言提醒重算，不许拍脑袋改数。
GAP_LIMIT = {
    "双色球": 15,
    "大乐透": 18,
    "七乐彩": 13,
}


def _lot_rule(lot):
    rule = LOTTERY_RULES.get(lot)
    if not rule:
        raise ValueError("不认识的彩种：%s" % lot)
    return rule


def parse_nums(nums_str, lot=None):
    """把 '01,02,03+04' 拆成 (前区list, 后区list)。

    JS-20261128-05：数字型彩种(福彩3D/排列三/七星彩)前区是"按位连写"
    ——'347' 是三个位置数字 3/4/7，不是一个整数 347。必须按位拆，
    否则和值算成 347、风险判断全错。调用方传 lot 即可按位解析。
    """
    s = str(nums_str or "")
    parts = s.split("+")
    head = parts[0]
    digit_lots = ("福彩3D", "排列三", "七星彩")
    # 按位连写：显式数字彩种，或没传 lot 时"纯数字连写且长度≥3"(3D/七星彩特征)
    looks_digits = bool(re.fullmatch(r"\d{3,7}", head))
    if (lot in digit_lots or (lot is None and looks_digits)) and "," not in head:
        front = [int(ch) for ch in head if ch.isdigit()]
    else:
        front = [int(x) for x in re.findall(r"\d+", head)]
    back = [int(x) for x in re.findall(r"\d+", parts[1])] if len(parts) > 1 else []
    return front, back


def max_consecutive(nums):
    """最长连续段长度（有序去重后算）。"""
    s = sorted(set(nums))
    if not s:
        return 0
    best = cur = 1
    for a, b in zip(s, s[1:]):
        cur = cur + 1 if b == a + 1 else 1
        best = max(best, cur)
    return best


def max_gap(nums):
    """最大相邻间隔（有序去重后算）：号码中间空了多大一段。

    JS-20261130-11：用户看到「2 直接跳到 20」觉得怪，这里如实量化，
    不判断好坏——历史与纯随机对照见 tools/verify_crowd_gap.py。
    """
    s = sorted(set(nums))
    if len(s) < 2:
        return 0
    return max(b - a for a, b in zip(s, s[1:]))


def max_arithmetic_run(nums):
    """最长等差号段长度（如 05,10,15,20 是 4 个）。

    JS-20261211-03：外部 4 亿注研究把「投注单直线/规律号」列为大众常选形态；
    等差号不会降低中奖率（任何合法组合等概率），但中奖后更容易跟人分。
    这里只做识别，是否避开由调用方决定。
    """
    s = sorted(set(nums))
    n = len(s)
    if n < 3:
        return n
    best = 2
    for i in range(n):
        for j in range(i + 1, n):
            d = s[j] - s[i]
            if d <= 0:
                continue
            cur, nxt = 2, s[j] + d
            while nxt in s:
                cur += 1
                nxt += d
            best = max(best, cur)
    return best


def check_crowd(lot, nums_str):
    """检查一注的撞号风险，返回 {风险, 提示[], 形态{}}。

    只读检查，不改号码、不判中奖、不算中奖率。
    """
    rule = _lot_rule(lot)
    lo, hi = rule["red"][0], rule["red"][1]
    # JS-20261128-05：数字型彩种(3D/排列三/七星彩)按位连写，传 lot 让 parse_nums 按位拆
    front, back = parse_nums(nums_str, lot)
    if not front:
        return {"风险": "无法判断", "提示": ["没读到号码"], "形态": {}}
    total = sum(front)
    band = SUM_BAND.get(lot)
    consec = max_consecutive(front)
    gap = max_gap(front)
    ap = max_arithmetic_run(front)
    span = (max(front) - min(front)) if front else 0
    small_crowd = sum(1 for x in front if lo <= x <= lo + 11)  # 1-12 生日月份区
    pari = lot in PARI_MUTUEL_LOTS

    shape = {"个数": len(front), "和值": total, "最长连号": consec,
             "最大跳空": gap, "最长等差": ap, "首尾跨度": span,
             "小号区个数": small_crowd, "含后区": bool(back)}
    tips, level = [], "低"

    # JS-20261209-14：和值区间只适用于「单注标准注数」（双色球6/大乐透5/
    # 七乐彩7/3D·排列三3/七星彩6/快乐8选十10）。复式、组六复式(5/6码)
    # 号码变多，和值必然超出按单注统计的区间，旧逻辑会把合法复式误判成
    # 「高风险」（如排列三 5 码和值26 > 3位区间24、大乐透 7 码和值127>125）。
    # 这里按实际注数判断，多码票不套用单注和值区间，其余检查照常。
    base_k = int(rule["red"][2])
    multi_pick = len(front) != base_k
    if band and not multi_pick and not (band[0] <= total <= band[1]):
        tips.append("和值 %d 落在常见区间 %d~%d 之外（实开只占约9%%），撞号风险偏高"
                    % (total, band[0], band[1]))
        level = "高"
    if consec >= 3:
        tips.append("含 %d 连号（实开只占约8%%，选的人却多）" % consec)
        # 3 连号已经少见，4 连及以上极少见；不能因为其他项低风险就压成"中"
        if consec >= 4 or level == "高":
            level = "高"
        elif level == "低":
            level = "中"
    if pari and ap >= 4:
        tips.append("含 %d 个等差号（投注单直线，大众常选）" % ap)
        level = "高"
    if rule.get("digit"):
        # 3D/排列三/七星彩：生日概念弱，只看连号和极端和值
        pass
    elif pari and small_crowd >= len(front) - 1 and len(front) >= 4:
        tips.append("号码几乎全挤在 %d~%d（生日月份区），别人最容易撞这一片"
                    % (lo, lo + 11))
        level = "高" if level == "高" else "中"
    if not tips:
        tips.append("形态不扎堆，撞号风险较低")
    if not pari:
        # JS-20261211-03：固定奖彩种不存在"分奖人数"问题，先把话说清楚。
        # 放最后：界面「避撞理由」取第一条提示，前面应留给真正的形态说明。
        tips.append("本彩种是固定奖，撞号不影响奖金")
    # JS-20261130-11：极端大跳空只作如实说明，不升风险等级、不改概率结论。
    # 放最前面，界面「避撞理由」取第一条提示时正好能看到这句人话。
    limit = GAP_LIMIT.get(lot)
    if limit is not None and gap >= limit:
        # 前 24 字要能独立成句——界面「避撞理由」只取 s[:24]，
        # 措辞压紧到「…选的人反而少；」正好一句完整话，不留半截。
        tips.insert(0, "空档大属正常随机，不影响中奖机会，选的人反而少；"
                       "开奖完全随机，任何合法号机会相同，只是看着特别而已")
    tips.append(CROWD_NOTE if pari else
                "提示：本组号不提高中奖率；本彩种为固定奖，撞号不影响奖金。")
    return {"风险": level, "提示": tips, "形态": shape}


def popularity_weights(lot, pool):
    """按实测“大众热度”给号码一个温和反向权重（只对浮动奖彩种）。

    返回 {号码: 权重}；低号（1-12）权重略低，高段权重略高，其余 1.0。
    这是偏好，不是概率：任何合法号码的中奖概率完全相同。
    """
    cfg = POPULARITY_TILT.get(lot)
    if not cfg:
        return {x: 1.0 for x in pool}
    lo_gain = math.exp(-TILT_STRENGTH * cfg["low_beta"])
    hi_gain = math.exp(-TILT_STRENGTH * cfg["high_beta"])
    return {x: (lo_gain if x <= cfg["low_max"]
                else (hi_gain if x >= cfg["high_min"] else 1.0))
            for x in pool}


def _weighted_sample(rng, pool, weights, k):
    """按权重无放回抽 k 个（权重越小越难被抽到）。"""
    items = list(pool)
    w = [max(1e-9, float(weights.get(x, 1.0))) for x in items]
    chosen = []
    for _ in range(min(k, len(items))):
        total = sum(w)
        r = rng.random() * total
        acc = 0.0
        pick = 0
        for i, wi in enumerate(w):
            acc += wi
            if r <= acc:
                pick = i
                break
        chosen.append(items.pop(pick))
        w.pop(pick)
    return chosen


def _gen_positional(rng, lot, rule, band, avoid_crowd):
    """七星彩按位生成：6 位 0-9 可重复 + 1 位特别号。

    JS-20261203-04：以前随机一注直接返回、绕过避撞筛选（200 个 seed 里 33 个报高风险）；
    现在同样最多试 200 次（和值落常见区间、连号不超过 2），避不开就退化并如实说明。
    """
    lo, hi, k = rule["red"]
    flo, fhi, _fk = rule["special_code"]
    degraded = False
    front = tail = None
    for _ in range(200 if avoid_crowd else 1):
        front = [rng.randint(lo, hi) for _ in range(k)]
        tail = rng.randint(flo, fhi)
        if avoid_crowd and band:
            if not (band[0] <= sum(front) <= band[1]):
                continue
            if max_consecutive(front) >= 3:
                continue
        break
    else:
        degraded = True
        front = [rng.randint(lo, hi) for _ in range(k)]
        tail = rng.randint(flo, fhi)
    nums = "".join(str(x) for x in front) + "+" + "%02d" % tail
    report = check_crowd(lot, nums)
    if degraded:
        report["提示"].insert(0, "200 次没避开全部极端形态，已退化为随机一注（没骗你说优化成功）")
        report["风险"] = "高"
    return nums, report


def gen_single(lot, avoid_crowd=True, seed=None):
    """按玩法规则单独组一注，返回 (号码串, 检查报告)。

    avoid_crowd=True 时，避开极端和值、3连号、全挤生日月份区，
    以及最扎眼的大空档（JS-20261130-11，纯观感偏好、不提高中奖率）；
    最多试 200 次，避不开就退化为随机一注并如实说明（不假装优化成功）。
    """
    rule = _lot_rule(lot)
    rng = random.Random(seed)
    lo, hi, k = rule["red"]
    digit = bool(rule.get("digit"))
    positional = bool(rule.get("special_code")) and lot == "七星彩"
    pool = list(range(lo, hi + 1))
    weights = popularity_weights(lot, pool)
    band = SUM_BAND.get(lot)
    # 七星彩是"6位数字+1位特别号"，每一位独立 0-9（可重复），
    # 不是从 0-9 里不重复抽 6 个。按位生成逻辑抽到 _gen_positional，避免本函数过长。
    if positional:
        return _gen_positional(rng, lot, rule, band, avoid_crowd)

    tries, degraded = 0, False
    for _ in range(200 if avoid_crowd else 1):
        tries += 1
        front = sorted(_weighted_sample(rng, pool, weights, k))
        if avoid_crowd and band:
            total = sum(front)
            if not (band[0] <= total <= band[1]):
                continue
            if max_consecutive(front) >= 3:
                continue
            if not digit and len(front) >= 4:
                small = sum(1 for x in front if lo <= x <= lo + 11)
                if small >= len(front) - 1:
                    continue
            # JS-20261130-11：躲开历史 90 分位以上的大空档，纯观感偏好。
            # GAP_LIMIT 只含选号型，数字型/快乐8 自动跳过，不误伤。
            limit = GAP_LIMIT.get(lot)
            if limit is not None and max_gap(front) >= limit:
                continue
            # JS-20261211-03：等差号/投注单直线是大众常选形态（仅浮动奖彩种
            # 存在分奖问题），能避开就避开，不降中奖率。
            if lot in PARI_MUTUEL_LOTS and max_arithmetic_run(front) >= 4:
                continue
        break
    else:
        degraded = True
        front = sorted(_weighted_sample(rng, pool, weights, k))

    nums = ",".join("%02d" % x for x in front) if not digit \
        else "".join(str(x) for x in front)

    if rule.get("blue") and rule["blue"][2] > 0:
        blo, bhi, bk = rule["blue"]
        backs = sorted(rng.sample(range(blo, bhi + 1), bk))
        nums += "+" + ",".join("%02d" % x for x in backs)

    report = check_crowd(lot, nums)
    if degraded:
        report["提示"].insert(0, "200 次没避开全部极端形态，已退化为随机一注（没骗你说优化成功）")
        report["风险"] = "高"
    return nums, report


def summary(lot, nums, report):
    """人话汇总，给命令行/网页用。"""
    return ("%s 单注：%s\n撞号风险：%s\n%s"
            % (lot, nums, report["风险"], "\n".join("  · " + t for t in report["提示"])))
