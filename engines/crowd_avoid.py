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

【为什么不用现有 FormatGen】
  FormatGen 是用户用惯的预测流程，侵入它就可能改变已有产出。
  本模块独立，只做"单独组一注"这一件事，谁都能单独调用。
"""
import random
import re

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
CROWD_NOTE = "提示：本组号不提高中奖率，只尽量避开大众扎堆的形态，减少万一中奖后的分奖人数。"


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
    small_crowd = sum(1 for x in front if lo <= x <= lo + 11)  # 1-12 生日月份区

    shape = {"个数": len(front), "和值": total, "最长连号": consec,
             "小号区个数": small_crowd, "含后区": bool(back)}
    tips, level = [], "低"

    if band and not (band[0] <= total <= band[1]):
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
    if rule.get("digit"):
        # 3D/排列三/七星彩：生日概念弱，只看连号和极端和值
        pass
    elif small_crowd >= len(front) - 1 and len(front) >= 4:
        tips.append("号码几乎全挤在 %d~%d（生日月份区），别人最容易撞这一片"
                    % (lo, lo + 11))
        level = "高" if level == "高" else "中"
    if not tips:
        tips.append("形态不扎堆，撞号风险较低")
    tips.append(CROWD_NOTE)
    return {"风险": level, "提示": tips, "形态": shape}


def gen_single(lot, avoid_crowd=True, seed=None):
    """按玩法规则单独组一注，返回 (号码串, 检查报告)。

    avoid_crowd=True 时，避开极端和值、3连号、全挤生日月份区；
    最多试 200 次，避不开就退化为随机一注并如实说明（不假装优化成功）。
    """
    rule = _lot_rule(lot)
    rng = random.Random(seed)
    lo, hi, k = rule["red"]
    digit = bool(rule.get("digit"))
    positional = bool(rule.get("special_code")) and lot == "七星彩"
    pool = list(range(lo, hi + 1))
    band = SUM_BAND.get(lot)
    tries, degraded = 0, False

    # 七星彩是"6位数字+1位特别号"，每一位独立 0-9（可重复），
    # 不是从 0-9 里不重复抽 6 个。这里单独按位生成，避免拼成 '013489' 被当成 1 个数。
    if positional:
        front = [rng.randint(lo, hi) for _ in range(k)]
        nums = "".join(str(x) for x in front)
        flo, fhi, _fk = rule["special_code"]
        nums += "+" + "%02d" % rng.randint(flo, fhi)
        return nums, check_crowd(lot, nums)

    for _ in range(200 if avoid_crowd else 1):
        tries += 1
        front = sorted(rng.sample(pool, k))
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
        break
    else:
        degraded = True
        front = sorted(rng.sample(pool, k))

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
