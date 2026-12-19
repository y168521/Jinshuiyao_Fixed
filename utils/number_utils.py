# -*- coding: utf-8 -*-
"""金水谣系统 - 号码处理工具函数"""
import re
import random
import datetime
from config import LOTTERY_RULES, EXCLUDED_LOTS

# 胆拖解析（JS-20261006-03）：本模块按逗号切分号码串，解析不了胆拖写法
# （会切出 "[前区胆:23" 这类片段），需先走 utils.dantuo。
try:
    from utils.dantuo import is_dantuo, parse_dantuo, best_hits
except Exception:  # pragma: no cover —— 解析模块缺失时降级为「无胆拖支持」
    def is_dantuo(_s):
        return False
    def parse_dantuo(_s):
        return None
    def best_hits(*_a, **_k):
        return (0, 0)


def get_red_count(rule):
    red = rule.get("red")
    if not red:
        return 0
    if isinstance(red, tuple) and len(red) == 3 and isinstance(red[0], int):
        return red[2]
    if isinstance(red, tuple) and len(red) == 2 and isinstance(red[0], tuple):
        return red[0][2]
    return 0


def get_blue_count(rule):
    blue = rule.get("blue")
    if blue and isinstance(blue, tuple) and len(blue) == 3:
        return blue[2]
    if rule.get("special") or rule.get("digit"):
        return 1
    return 0


def clean_nums(s):
    return re.sub(r'\s+', '', str(s))


def parse_reds(s):
    s = clean_nums(s)
    # 只取红球部分（+ 之前）。修复：原实现 split(",") 后 "33+03" 整段被
    # isdigit() 过滤，导致最后一个红球和蓝球全部丢失（命中统计/学习数据残缺）。
    s = s.split("+")[0]
    if ',' in s:
        return [int(x) for x in s.split(",") if x.strip().isdigit()]
    nums = []
    i = 0
    while i < len(s):
        if s[i].isdigit():
            if i + 1 < len(s) and s[i + 1].isdigit():
                nums.append(int(s[i:i + 2]))
                i += 2
            else:
                nums.append(int(s[i]))
                i += 1
        else:
            i += 1
    return nums


def qxc_groups(nums_str):
    """把七星彩票面拆成「6 个前区位 + 后区」的候选集合。

    七星彩是位置型彩票，一注 = 6 个位置各 1 个数字 + 后区 1 个（0-14）。
    复式写法为每位给多个候选，用 `/` 分隔，例如
    `02/05,03/05,04,08,06/09,02+00`（第 1、2、5 位各 2 个候选）。

    返回 (positions, back)：
      positions —— list[set[int]]，每个位置一个候选集合（单式集合里只有 1 个号）
      back      —— set[int]，后区候选（无后区则为空集合）

    为什么要单独解析：以前直接 `re.findall(r'\\d+')` 把整串拍平，
    `02/05` 会变成两个"位置"，导致后面所有位置整体错位（复式被当成单式、
    还截掉尾部位置）。复式必须保留位置结构，否则命中数、奖级全部算错。
    """
    raw = str(nums_str or "").strip()
    if not raw:
        return [], set()
    front_str, sep, back_str = raw.partition("+")
    groups = [p for p in re.split(r"[,，]", front_str) if p.strip()]
    positions = [sorted({int(x) for x in re.findall(r"\d+", p)}) for p in groups]
    if sep:
        back_raw = [int(x) for x in re.findall(r"\d+", back_str)]
    elif len(positions) == 7:
        # 兼容历史/开奖的「7 个逗号分隔数字」写法（如 "1,2,3,4,5,6,07"）：
        # 最后一位就是后区。官方开奖页与早期预测都这么存，不能当成第 7 个前区号。
        back_raw = positions.pop()
    elif len(positions) > 7:
        # 无 + 却超过 7 段（防御）：前 6 段当前区，其余并进后区候选
        back_raw = [n for g in positions[6:] for n in g]
        positions = positions[:6]
    else:
        back_raw = []
    positions = [{n for n in g if 0 <= n <= 9} for g in positions]
    back = {n for n in back_raw if 0 <= n <= 14}
    return positions, back


def qxc_position_hits(pred_str, actual_str):
    """七星彩按位命中数（支持复式）= (前区命中位数, 后区是否命中)。

    复式按「最优一注」口径：开奖号落在某位候选集合里，这一位就算命中。
    这正是官方复式投注里最佳那一注的命中数，且不会高估（其它组合只会更差）。
    """
    pred_pos, pred_back = qxc_groups(pred_str)
    act_pos, act_back = qxc_groups(actual_str)
    front = 0
    for i, act in enumerate(act_pos[:6]):
        if i < len(pred_pos) and act and act <= pred_pos[i]:
            front += 1
    back = 1 if (act_back and pred_back and act_back <= pred_back) else 0
    return front, back


def _digits3_for_match(s):
    """3D/排列三命中计数专用解析：支持无逗号三位串（'347'）和补零三位（'03,04,07'）。

    只接受「恰好 3 位 0-9」的写法；胆拖/复式池等其它写法返回 None，
    调用方退回原 parse_reds 多重集口径。
    """
    raw = str(s or "").strip().split("+")[0]
    parts = [p.strip() for p in raw.split(",") if p.strip()]
    if len(parts) == 1 and len(parts[0]) == 3 and parts[0].isdigit():
        return [int(ch) for ch in parts[0]]
    if len(parts) == 3 and all(p.isdigit() and 0 <= int(p) <= 9 for p in parts):
        return [int(p) for p in parts]
    return None


def count_match(lot, pred_str, actual_str):
    """命中计数单一真源 —— 返回 (match_count, is_hit)。

    ⚠️ 全系统任何「预测 vs 开奖」的命中统计都必须调本函数，禁止各自写一份
    （历史教训：domains/lottery/domain.py 用 set 去重、gui/main_window.py 用多重集、
    backtesting/engine.py 又是第三套，三处口径打架导致复盘数据不可信，
    见 JS-20260917-02）。

    口径定义（按彩种）：
      - 福彩3D / 排列三：match_count = 多重集匹配数（Counter 取 min）。
        **不能用 set 去重**——组三/豹子号（如 06,06,02）含重复数字，
        去重后命中数被少算，实测 3D 有 30.2%、排列三 32.3% 的开奖受影响。
        is_hit = match_count >= 3（3 码全中 = 组选）。
      - 七星彩：match_count = **按位匹配数**（同一位对上才算）。
        该彩种 7 位数字在 0–9 空间取号，若沿用「任意 1 码命中」的集合口径，
        随机瞎猜也必中（实测历史命中率恒 100%，纯属指标失效）。
        is_hit = match_count >= 2（随机基线约 12.4%，Binomial(7,0.1)）。
      - 快乐8：集合交集数（每期开出 20 个不重复号，无重复故集合=多重集）。
        is_hit = match_count >= 5。
      - 双色球 / 大乐透 / 七乐彩等：前区（红球）集合交集数。
        is_hit = match_count > 0（任中 1 码；注意该口径随机基线高达 56–88%，
        对外展示时须同时给出随机基线，否则会夸大效果）。

    Args:
        lot: 彩种名
        pred_str: 预测号码串，如 "03,06,14,16,25,27+11"
        actual_str: 开奖号码串，如 "01,02,03,04,05,06+07"

    Returns:
        (match_count: int, is_hit: bool)
    """
    from collections import Counter

    def _front(s):
        return parse_reds(s.split("+")[0] if "+" in s else s)

    lot = lot or ""
    try:
        # 胆拖：按逗号切分会切出 "[前区胆:23" 这类片段，命中数严重失真
        # （实测 28 条大乐透胆拖：0.250 vs 正确 0.929）。走胆拖专用解析，
        # 取「最优一注」的前区命中数；解析不出则返回 0 且不判命中。
        # 仅「有前后区结构」的彩种才走胆拖分支（JS-20261007-02）：
        # 福彩3D/排列三按位比对、七星彩按位、快乐8集合交集，它们没有 k 个主号的
        # 「胆+拖」语义，若被这里拦截会用 k=5 兜底算出错误命中数（回归风险）。
        if is_dantuo(pred_str) and lot in ("双色球", "大乐透", "七乐彩"):
            st = parse_dantuo(pred_str)
            if st is None:
                return 0, False
            k = {"双色球": 6, "大乐透": 5, "七乐彩": 7}.get(lot, 5)
            af = str(actual_str or "").split("+")
            afs = set(parse_reds(af[0] if af else ""))
            hf = best_hits(st, afs, set(), k, 0)[0]
            return hf, hf > 0
        if lot in ("福彩3D", "排列三"):
            # JS-20261219-01：直选预测常存成无逗号的三位串（如 "347"），
            # 旧写法走 parse_reds 会把 "347" 拆成 34 和 7 → 命中数算成 1 而不是 3。
            # 先按三位玩法归一（补零等价、逐位/多重集口径与判奖 _digits3 一致），
            # 解析不了（如胆拖串）再退回原 parse_reds 多重集口径，保持既有行为。
            pd3 = _digits3_for_match(pred_str)
            ad3 = _digits3_for_match(actual_str)
            if pd3 is not None and ad3 is not None:
                pc = Counter(pd3)
                ac = Counter(ad3)
                n = sum(min(pc[k], ac.get(k, 0)) for k in pc)
                return n, n >= 3
            pc = Counter(_front(pred_str))
            ac = Counter(_front(actual_str))
            n = sum(min(pc[k], ac.get(k, 0)) for k in pc)
            return n, n >= 3
        if lot == "七星彩":
            if is_dantuo(pred_str):
                # 位置型胆拖票面只存「4 个胆码数字 + 2 位多选」，胆码没带位置，
                # 无法映射回具体第几位 ⇒ 这里保持历史拍平比对口径，不擅自改
                # （改了会让 9 条历史记录的 hits 静默变化）。奖级侧一律
                # 判 not_applicable，两者口径各司其职。
                pd_, ad = _front(pred_str), _front(actual_str)
                n = sum(1 for a, b in zip(pd_, ad) if a == b)
                return n, n >= 2
            # JS-20261208-05：改走位置解析，复式（a/b）不再整体错位。
            front, _back = qxc_position_hits(pred_str, actual_str)
            return front, front >= 2
        if lot == "快乐8":
            n = len(set(_front(pred_str)) & set(_front(actual_str)))
            return n, n >= 5
        n = len(set(_front(pred_str)) & set(_front(actual_str)))
        return n, n > 0
    except Exception:
        return 0, False


def fmt_period(lot, period):
    try:
        p = int(period)
    except (ValueError, TypeError):
        return str(period)
    return str(p).zfill(LOTTERY_RULES.get(lot, {}).get("period_len", 7))


def fix_period_5to7(period_int):
    """5位期号转7位：YY>=50补19(19XX)，YY<50补20(20XX)"""
    ps = str(period_int)
    if len(ps) == 5:
        yy = int(ps[:2])
        prefix = "19" if yy >= 50 else "20"
        return int(prefix + ps)
    return period_int


def fix_period_short_to7(period_int):
    """3-4位短期号补全为7位"""
    ps = str(period_int)
    cur_year = datetime.datetime.now().strftime("%Y")
    if len(ps) == 3:
        return int(cur_year + ps)
    elif len(ps) == 4:
        yy = int(ps[:2])
        prefix = "19" if yy >= 50 else "20"
        return int(prefix + ps)
    return period_int


def is_valid_period(lot, period):
    """验证期号是否在合理范围内"""
    try:
        p = int(period)
    except (ValueError, TypeError):
        return False
    ps = str(p)
    if len(ps) != 7:
        return False
    year = int(ps[:4])
    seq = int(ps[4:])
    cur_year = datetime.datetime.now().year
    if year < 2015 or year > cur_year:
        return False
    if lot in ["福彩3D", "排列三"]:
        max_seq = 400
    elif lot == "快乐8":
        max_seq = 400
    elif lot in ["双色球", "大乐透", "七乐彩", "七星彩"]:
        max_seq = 200
    else:
        max_seq = 400
    if seq < 1 or seq > max_seq:
        return False
    return True


def rpick(arr, n, p=None):
    if not arr:
        return []
    if n > len(arr):
        n = len(arr)
    if p:
        p = [max(0, x) for x in p]
        if sum(p) == 0:
            p = None
    return random.sample(list(arr), n) if not p else random.choices(list(arr), weights=p, k=n)


def calc_ac(nums):
    n = len(nums)
    if n < 2:
        return 0
    diffs = set()
    for i in range(n):
        for j in range(i + 1, n):
            diffs.add(abs(nums[i] - nums[j]))
    return len(diffs) - (n - 1)


def get_today_lots():
    wd = datetime.datetime.today().weekday()
    today = []
    for lot, rule in LOTTERY_RULES.items():
        if lot in EXCLUDED_LOTS:
            continue
        draw = rule.get("draw_days")
        if draw == "daily" or (isinstance(draw, list) and wd in draw):
            today.append(lot)
    return today


def format_display(lot, nums_str):
    if not nums_str:
        return ""
    # 拒绝 None 值（CWL API 返回 null 时 Python 会变成 None 或 "None" 字符串）
    sn = str(nums_str).strip().lower()
    if not sn or sn == "+":
        return ""
    if "none" in sn or "null" in sn:
        return ""
    parts = re.findall(r'\d+', str(nums_str))
    if not parts:
        return ""
    if lot == "双色球":
        reds = [f"{int(x):02d}" for x in parts[:6]]
        blues = [f"{int(x):02d}" for x in parts[6:7]]
        return ",".join(reds) + ("+" + ",".join(blues) if blues else "")
    elif lot == "大乐透":
        reds = [f"{int(x):02d}" for x in parts[:5]]
        blues = [f"{int(x):02d}" for x in parts[5:7]]
        return ",".join(reds) + ("+" + ",".join(blues) if blues else "")
    elif lot in ["福彩3D", "排列三"]:
        # JS-20261210-02：球号是 0-9 一个数字，补零会读成两个数（00,02,07 → 0,2,7）。
        # 复式（5 个号）必须全列，不能截断。
        return ",".join(str(int(x)) for x in parts)
    elif lot == "七乐彩":
        return ",".join(f"{int(x):02d}" for x in parts[:7])
    elif lot == "七星彩":
        return ",".join(f"{int(x):02d}" for x in parts[:7])
    elif lot == "快乐8":
        return ",".join(f"{int(x):02d}" for x in parts[:20])  # 【修复】快乐8开奖20个号码
    return nums_str


def normalize_ticket(lot, nums_str, keep_structure=False):
    if not nums_str or str(nums_str).strip() in ("00,00,00", "", "0", "00"):
        return None
    if '[' in nums_str and ']' in nums_str:
        return nums_str
    raw = str(nums_str)
    if '+' in raw:
        parts = raw.split('+', 1)
        red_str = parts[0]
        blue_str = parts[1] if len(parts) > 1 else ""
        red_numbers = [int(x) for x in re.findall(r'\d+', red_str)]
        blue_numbers = [int(x) for x in re.findall(r'\d+', blue_str)] if blue_str else []
    else:
        all_numbers = [int(x) for x in re.findall(r'\d+', raw)]
        if lot == "双色球":
            blue_numbers = [x for x in all_numbers if 1 <= x <= 16]
            red_numbers = [x for x in all_numbers if 1 <= x <= 33]
        elif lot == "大乐透":
            blue_numbers = [x for x in all_numbers if 1 <= x <= 12]
            red_numbers = [x for x in all_numbers if 1 <= x <= 35]
        else:
            red_numbers = all_numbers
            blue_numbers = []

    if lot == "双色球":
        if not keep_structure:
            reds = list(dict.fromkeys([x for x in red_numbers if 1 <= x <= 33]))[:6]
            while len(reds) < 6:
                reds.append(random.randint(1, 33))
            blues = list(dict.fromkeys([x for x in blue_numbers if 1 <= x <= 16]))[:1]
            if not blues:
                blues = [random.randint(1, 16)]
        else:
            reds = list(dict.fromkeys([x for x in red_numbers if 1 <= x <= 33]))[:20]
            blues = list(dict.fromkeys([x for x in blue_numbers if 1 <= x <= 16]))[:2]
        return ",".join(f"{x:02d}" for x in sorted(reds)) + (
            "+" + ",".join(f"{x:02d}" for x in sorted(blues)) if blues else "")
    elif lot == "大乐透":
        if not keep_structure:
            reds = list(dict.fromkeys([x for x in red_numbers if 1 <= x <= 35]))[:5]
            while len(reds) < 5:
                reds.append(random.randint(1, 35))
            blues = list(dict.fromkeys([x for x in blue_numbers if 1 <= x <= 12]))[:2]
            while len(blues) < 2:
                blues.append(random.randint(1, 12))
        else:
            reds = list(dict.fromkeys([x for x in red_numbers if 1 <= x <= 35]))[:20]
            blues = list(dict.fromkeys([x for x in blue_numbers if 1 <= x <= 12]))[:3]
        return ",".join(f"{x:02d}" for x in sorted(reds)) + (
            "+" + ",".join(f"{x:02d}" for x in sorted(blues)) if blues else "")
    elif lot in ["福彩3D", "排列三"]:
        digits = [int(x) for x in red_numbers if 0 <= x <= 9]
        if not keep_structure:
            # 3D/排列三允许组三，不能去重；同时避免退化成000/111等全同号。
            digits = digits[:3]
            while len(digits) < 3:
                digits.append(random.randint(0, 9))
            if len(set(digits)) == 1:
                digits[-1] = random.choice([x for x in range(10) if x != digits[0]])
        else:
            digits = digits[:6]
        return ",".join(f"{x:02d}" for x in digits)
    elif lot == "七乐彩":
        nums = [int(x) for x in red_numbers if 1 <= x <= 30]
        if not keep_structure:
            nums = list(dict.fromkeys(nums))[:7]
            while len(nums) < 7:
                nums.append(random.randint(1, 30))
        else:
            nums = list(dict.fromkeys(nums))
        return ",".join(f"{x:02d}" for x in sorted(nums))
    elif lot == "七星彩":
        # JS-20261208-05：复式必须保留位置结构。
        # 旧实现无论 keep_structure 与否都把整串拍平成数字列表再取前 6 个，
        # 于是 `02/05,03/05,04,08,06/09,02+00`（6 位真复式）被压成
        # `02,05,03,05,04,08+00` —— 既是假单式，又丢掉了第 5、6 位，
        # 票面完全变了（错号比缺号更危险）。
        if keep_structure:
            positions, _back = qxc_groups(red_str)
            pos = [sorted(g) for g in positions[:6]]
            while len(pos) < 6:
                pos.append([random.randint(0, 9)])
            back = [int(x) for x in blue_numbers if 0 <= x <= 14][:1] if blue_numbers else []
            if not back:
                back = [random.randint(0, 14)]
            return (",".join("/".join(f"{x:02d}" for x in g) for g in pos)
                    + "+" + f"{back[0]:02d}")
        front = [int(x) for x in red_numbers if 0 <= x <= 9][:6]
        back = [int(x) for x in blue_numbers if 0 <= x <= 14][:1] if blue_numbers else []
        while len(front) < 6:
            front.append(random.randint(0, 9))
        if not back:
            back = [random.randint(0, 14)]
        return ",".join(f"{x:02d}" for x in front) + "+" + f"{back[0]:02d}"
    elif lot == "快乐8":
        nums = [int(x) for x in red_numbers if 1 <= x <= 80]
        if not keep_structure:
            nums = list(dict.fromkeys(nums))
            if len(nums) < 10:
                while len(nums) < 10:
                    nums.append(random.randint(1, 80))
            elif len(nums) > 20:
                nums = nums[:20]
        else:
            nums = list(dict.fromkeys(nums))[:20]
        return ",".join(f"{x:02d}" for x in sorted(nums))
    return None


def validate_prediction(lot, nums_str):
    """输出前最后一道校验。不合格的号码返回False，不能打印/保存/复盘"""
    if not nums_str or str(nums_str).strip() in ("", "0", "00", "00,00,00"):
        return False
    raw = str(nums_str).strip()
    # 胆拖格式跳过校验
    if '[' in raw and ']' in raw:
        return _validate_dantuo(lot, raw)
    # 复式格式
    if raw.count('+') > 1:
        return False
    parts = raw.split('+') if '+' in raw else [raw]
    all_nums = [int(x) for x in re.findall(r'\d+', raw)]
    if not all_nums:
        return False
    if lot == "双色球":
        if len(parts) != 2:
            return False
        reds = [int(x) for x in re.findall(r'\d+', parts[0])]
        blues = [int(x) for x in re.findall(r'\d+', parts[1])]
        if not (1 <= len(reds) <= 20 and 1 <= len(blues) <= 2):
            return False
        if not all(1 <= n <= 33 for n in reds):
            return False
        if not all(1 <= n <= 16 for n in blues):
            return False
        if len(set(reds)) < len(reds):
            return False
    elif lot == "大乐透":
        if len(parts) != 2:
            return False
        reds = [int(x) for x in re.findall(r'\d+', parts[0])]
        blues = [int(x) for x in re.findall(r'\d+', parts[1])]
        if not (1 <= len(reds) <= 20 and 1 <= len(blues) <= 3):
            return False
        if not all(1 <= n <= 35 for n in reds):
            return False
        if not all(1 <= n <= 12 for n in blues):
            return False
        if len(set(reds)) < len(reds):
            return False
    elif lot in ["福彩3D", "排列三"]:
        if len(parts) != 1:
            return False
        nums = [int(x) for x in re.findall(r'\d+', parts[0])]
        if not (1 <= len(nums) <= 6):
            return False
        if not all(0 <= n <= 9 for n in nums):
            return False
        if len(nums) >= 3 and len(set(nums[:3])) == 1:
            return False
    elif lot == "七乐彩":
        main = [int(x) for x in re.findall(r'\d+', parts[0])] if parts else []
        if not (7 <= len(main) <= 30):
            return False
        if not all(1 <= n <= 30 for n in main):
            return False
        if len(parts) == 2:
            back = [int(x) for x in re.findall(r'\d+', parts[1])]
            if len(back) != 1 or not (1 <= back[0] <= 30):
                return False
    elif lot == "七星彩":
        if len(parts) == 2:
            front = [int(x) for x in re.findall(r'\d+', parts[0])]
            back = [int(x) for x in re.findall(r'\d+', parts[1])]
            if not (len(front) >= 6 and len(back) >= 1):
                return False
            if not all(0 <= n <= 9 for n in front):
                return False
            if not all(0 <= n <= 14 for n in back):
                return False
        else:
            if len(all_nums) < 7:
                return False
            if not all(0 <= n <= 9 for n in all_nums[:7]):
                return False
    elif lot == "快乐8":
        if len(all_nums) < 10:
            return False
        if not all(1 <= n <= 80 for n in all_nums):
            return False
        if len(set(all_nums)) < len(all_nums):
            return False
    return True


def _validate_dantuo(lot, raw):
    """校验胆拖格式"""
    try:
        if lot == "双色球":
            red_min, red_max = 1, 33
            blue_min, blue_max = 1, 16
        elif lot == "大乐透":
            red_min, red_max = 1, 35
            blue_min, blue_max = 1, 12
        elif lot in ["快乐8"]:
            # 快乐8: 1-80, 无蓝球
            red_min, red_max = 1, 80
            return _validate_dantuo_simple(lot, raw, red_min, red_max)
        elif lot in ["福彩3D", "排列三", "七乐彩"]:
            return True  # 其他彩种暂不严格校验胆拖
        else:
            return True
        # 大乐透特殊格式: [前区胆:... 拖:...] [后区胆:... 拖:...]
        if lot == "大乐透" and '前区胆' in raw:
            return _validate_dantuo_dlt(raw, red_min, red_max, blue_min, blue_max)
        # 双色球/通用格式: [胆:...]拖:...+蓝球
        return _validate_dantuo_simple(lot, raw, red_min, red_max, blue_min, blue_max)
    except (ValueError, TypeError, ZeroDivisionError):
        return False


def _validate_dantuo_simple(lot, raw, red_min, red_max, blue_min=None, blue_max=None):
    """通用胆拖校验：处理 [胆:...]拖:... 格式"""
    # 提取方括号内的胆码
    bracket_match = re.search(r'\[([^\]]+)\]', raw)
    if not bracket_match:
        return False
    bracket_content = bracket_match.group(1)
    # 提取胆码
    dan_match = re.search(r'胆:([^\]]*)', bracket_content)
    if not dan_match:
        return False
    dan_nums = [int(x) for x in re.findall(r'\d+', dan_match.group(1))]
    if not dan_nums:
        return False
    # 提取拖码（方括号外的）
    after_bracket = raw[bracket_match.end():]
    tuo_match = re.search(r'拖:([^+\]]+)', after_bracket)
    tuo_nums = []
    if tuo_match:
        tuo_nums = [int(x) for x in re.findall(r'\d+', tuo_match.group(1))]
    # 范围校验
    all_nums = dan_nums + tuo_nums
    if not all(red_min <= n <= red_max for n in all_nums):
        return False
    # 胆拖不重复
    if set(dan_nums) & set(tuo_nums):
        return False
    # 蓝球校验（如果有）
    if blue_min is not None and blue_max is not None:
        after_bracket = raw[bracket_match.end():]
        blue_match = re.search(r'\+([^+]+)$', after_bracket)
        if blue_match:
            blues = [int(x) for x in re.findall(r'\d+', blue_match.group(1))]
            if not all(blue_min <= n <= blue_max for n in blues):
                return False
    return True


def _validate_dantuo_dlt(raw, red_min, red_max, blue_min, blue_max):
    """大乐透胆拖校验：处理 [前区胆:... 拖:...] [后区胆:... 拖:...] 格式"""
    # 前区
    front_match = re.search(r'\[前区胆:([^\]]+)\]', raw)
    if not front_match:
        return False
    front_content = front_match.group(1)  # '20,22 拖:01,04,14,15'
    # 前区胆码在"拖:"之前，前区拖码在"拖:"之后
    if '拖:' in front_content:
        dan_part, tuo_part = front_content.split('拖:', 1)
        front_dan = [int(x) for x in re.findall(r'\d+', dan_part)]
        front_tuo = [int(x) for x in re.findall(r'\d+', tuo_part)]
    else:
        front_dan = [int(x) for x in re.findall(r'\d+', front_content)]
        front_tuo = []
    if not front_dan:
        return False
    if not all(red_min <= n <= red_max for n in front_dan + front_tuo):
        return False
    if set(front_dan) & set(front_tuo):
        return False
    # 后区
    back_match = re.search(r'\[后区胆:([^\]]+)\]', raw)
    if not back_match:
        return False
    back_content = back_match.group(1)  # '06 拖:04,08'
    if '拖:' in back_content:
        dan_part, tuo_part = back_content.split('拖:', 1)
        back_dan = [int(x) for x in re.findall(r'\d+', dan_part)]
        back_tuo = [int(x) for x in re.findall(r'\d+', tuo_part)]
    else:
        back_dan = [int(x) for x in re.findall(r'\d+', back_content)]
        back_tuo = []
    if not back_dan:
        return False
    if not all(blue_min <= n <= blue_max for n in back_dan + back_tuo):
        return False
    if set(back_dan) & set(back_tuo):
        return False
    return True


# 奖级判定已统一收敛到 utils.lottery_prize.judge_prize（JS-20261002-15）。
# 原 prize_level() 是一份按彩种硬编码的旧奖级表（大乐透仍写 9 奖级、含九等奖），
# 属 MEMORY 铁律所禁的「第四份口径 / 非唯一判定端点」，且与 2026-01-31 起
# 大乐透 7 奖级新规冲突。此处删除死代码，任何奖级判定都必须走 judge_prize 单一端点。
# 如需「命中详情 → 奖级」，请用 judge_prize(lot, pred_str, actual_str) 反推。


def count_hits(lot, predict_nums, actual_nums):
    """计算预测号码与开奖号码的命中详情"""
    p_parts = str(predict_nums).split('+') if '+' in str(predict_nums) else [str(predict_nums)]
    a_parts = str(actual_nums).split('+') if '+' in str(actual_nums) else [str(actual_nums)]
    p_reds = set(int(x) for x in re.findall(r'\d+', p_parts[0]))
    a_reds = set(int(x) for x in re.findall(r'\d+', a_parts[0]))
    red_hit = len(p_reds & a_reds)
    result = {"red_hit": red_hit, "blue_hit": 0}
    if len(p_parts) > 1 and len(a_parts) > 1:
        p_blues = set(int(x) for x in re.findall(r'\d+', p_parts[1]))
        a_blues = set(int(x) for x in re.findall(r'\d+', a_parts[1]))
        result["blue_hit"] = len(p_blues & a_blues)
    return result


def sanitize_prediction(lot, nums_str, pred_type="单注"):
    """保存预测前统一清洗，拦截000/全同号等无效方案。

    原定义位于已废弃的 jinshuiyao.py，已迁移至此处供所有模块复用。
    """
    if not nums_str:
        return None
    raw = str(nums_str).strip()
    if '[' in raw and ']' in raw:
        return raw
    keep_structure = pred_type == "复式"
    cleaned = normalize_ticket(lot, raw, keep_structure=keep_structure)
    if not cleaned:
        return None
    if lot in ["福彩3D", "排列三"]:
        digits = [int(x) for x in re.findall(r'\d+', cleaned) if 0 <= int(x) <= 9]
        if pred_type == "单注":
            if len(digits) != 3:
                return None
            if len(set(digits)) == 1:
                return None
    if clean_nums(cleaned) in ("000", "000000", "00", "0"):
        return None
    return cleaned
