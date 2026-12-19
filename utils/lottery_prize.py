# -*- coding: utf-8 -*-
"""官方中奖规则判定（单一真源）—— JS-20260924-34

背景：系统此前的「命中」只是**号码重合了几个**（`utils.number_utils.count_match`），
与官方中奖规则**双向错位**（实测取证 2026-09-24）：

| 情形（双色球）        | 系统判定 | 官方结果        |
|-----------------------|----------|-----------------|
| 中 1 红球、没中蓝球   | 命中     | **无奖**        |
| 中 2 红球、没中蓝球   | 命中     | **无奖**        |
| 0 红球、只中蓝球      | 未中     | **六等奖 5 元** |

用户选择「并存」方案：保留现有 `hits`（号码重合数，用于学习与既有统计），
**另外**按官方奖级判定并落 `prize_tier` 字段，两边都展示、互不顶替。

规则真源：`config/lottery_prize_rules.json`
  - 人工核对录入，**非自动抓取**（自动抓官方站点一旦页面改版就会静默抓错规则，
    比不更新更危险；且项目有商业化意向，接数据源前须过授权评估）。
  - 带 `updated_at` 与 `stale_days`：超过 **180 天**未核对 → 门禁告警提醒人工复核。
    本模块**只提醒，绝不自动改数字**（诚实铁律：取不到写「暂缺」，不编造）。

用法：
    from utils.lottery_prize import judge_prize
    r = judge_prize("双色球", "01,02,03,04,05,06+07", "01,11,12,13,14,15+16")
    # -> {"tier": None, "is_win": False, "status": "lose", "prize": None}

status 取值：
  - "win"             中奖，tier 为奖级名
  - "lose"            有规则、判定为未中奖
  - "no_rule"         该彩种没有规则 / 规则文件读不到（**不作任何猜测**）
  - "not_applicable"  玩法不适用官方奖级（如 3D 组六复式、快乐8 复式非 10 码）
"""
from __future__ import annotations

import io
import json
import os
import re
from datetime import datetime

# 规则文件：官方奖级的唯一真源（前端奖金计算器与后端复盘共用同一份）
RULES_FILE = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "config", "lottery_prize_rules.json")

# 规则新鲜度告警阈值（天）：规则文件自身也带 stale_days，读不到时用此兜底。
# 依据：彩票玩法规则变更属低频事件（近年主要为快乐8 玩法调整），
# 半年复核一次足以覆盖，且不至于让告警变成天天响的噪音。
PRIZE_RULES_STALE_DAYS = 180

_RULES_CACHE = {"mtime": None, "data": None}

STATUS_WIN = "win"
STATUS_LOSE = "lose"
STATUS_NO_RULE = "no_rule"
STATUS_NOT_APPLICABLE = "not_applicable"

# 胆拖解析（JS-20261006-03）：judge_prize / count_match 都按逗号切分号码串，
# 解析不了胆拖写法，需先走本模块。非胆拖输入返回 None → 回退原逻辑。
try:
    from utils.dantuo import is_dantuo, parse_dantuo, best_hits
except Exception:  # pragma: no cover —— 解析模块缺失时降级为「无胆拖支持」
    def is_dantuo(_s):
        return False
    def parse_dantuo(_s):
        return None
    def best_hits(*_a, **_k):
        return (0, 0)


def load_rules(force: bool = False):
    """读取官方奖级规则（按 mtime 缓存，改文件即生效，无需重启）

    Returns:
        dict|None: 规则字典；文件缺失或解析失败返回 None（调用方须按「暂缺」处理）
    """
    try:
        mt = os.path.getmtime(RULES_FILE)
    except OSError:
        _RULES_CACHE["mtime"] = None
        _RULES_CACHE["data"] = None
        return None
    if not force and _RULES_CACHE["data"] is not None and _RULES_CACHE["mtime"] == mt:
        return _RULES_CACHE["data"]
    try:
        with io.open(RULES_FILE, encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return None
    _RULES_CACHE["mtime"] = mt
    _RULES_CACHE["data"] = data
    return data


def rules_staleness(rules=None):
    """规则新鲜度：用于门禁告警「规则已 X 天未核对」

    Returns:
        dict: {"updated_at": str|None, "days": int|None, "stale_days": int,
               "is_stale": bool, "missing": bool}
    """
    rules = rules if rules is not None else load_rules()
    stale_days = PRIZE_RULES_STALE_DAYS
    if isinstance(rules, dict):
        try:
            stale_days = int(rules.get("stale_days") or PRIZE_RULES_STALE_DAYS)
        except (TypeError, ValueError):
            pass
    if not isinstance(rules, dict):
        return {"updated_at": None, "days": None, "stale_days": stale_days,
                "is_stale": True, "missing": True}
    updated_at = rules.get("updated_at")
    days = None
    if updated_at:
        try:
            d = datetime.strptime(str(updated_at)[:10], "%Y-%m-%d")
            days = (datetime.now() - d).days
        except ValueError:
            days = None
    # 读不出日期时按「已过期」处理 —— 不能因为缺字段就假装新鲜（静默失败才是敌人）
    is_stale = True if days is None else days >= stale_days
    return {"updated_at": updated_at, "days": days, "stale_days": stale_days,
            "is_stale": is_stale, "missing": False}


def _split(s):
    return [p.strip() for p in str(s or "").split(",") if p.strip()]


def _digits3(s):
    """把 3D/排三 的号码串归一化成 3 个整数；不是 3 位玩法返回 None。

    JS-20261209-01：统一按整数归一化。原来直接返回字符串，`01,02,03` 与
    `1,2,3` 会被当成两组不同号码 → 明明中了却判「没中」。生产数据目前是
    补零写法，这属于口径漂移的隐患，不是现网脏数。
    """
    parts = _split(s)
    if len(parts) == 1 and len(parts[0]) == 3 and parts[0].isdigit():
        parts = list(parts[0])
    if len(parts) != 3:
        return None
    out = []
    for x in parts:
        if not str(x).isdigit():
            return None
        v = int(x)
        if not 0 <= v <= 9:
            return None
        out.append(v)
    return out


def _is_group6_pool(pred_type, pred_str):
    """3D/排三 号码串是否是「组选六复式」码池（可判）。

    两种来源：
    1. 新记录显式标注 `组六复式` / `组六复式(5码)`。
    2. 老记录只有 `复式`：产品本身（`gui/ticket_utils.detect_3d_type`）就把
       「复式 + ≥4 个互异数字」解释为组六复式(N码)，这里沿用同一口径，
       不是另起一套猜测。直选复式是分位写法（含 `/`），一律判不了。
    """
    t = str(pred_type or "").strip()
    if "组六复式" in t:
        return True
    if t != "复式":
        return False
    s = str(pred_str or "")
    if "/" in s or "+" in s:
        return False
    nums = [x for x in _split(s) if x]
    if len(nums) < 4 or len(nums) > 10 or len(set(nums)) != len(nums):
        return False
    if not all(x.isdigit() and 0 <= int(x) <= 9 for x in nums):
        return False
    return True


def _longest_run(seq):
    best = cur = 0
    for v in seq:
        if v:
            cur += 1
            best = max(best, cur)
        else:
            cur = 0
    return best


def judge_prize(lot, pred_str, actual_str, rules=None, pred_type=None):
    """按官方规则判定中奖

    Args:
        lot: 彩种名
        pred_str: 预测号码串，如 "01,02,03,04,05,06+07"
        actual_str: 开奖号码串，如 "02,05,16,19,26,32+14"
        rules: 规则字典（默认自动加载，便于测试注入）

    Returns:
        dict: {"tier": str|None, "is_win": bool, "status": str, "prize": ...}
    """
    def _ret(tier, status, prize=None):
        return {"tier": tier, "is_win": status == STATUS_WIN,
                "status": status, "prize": prize}

    rules = rules if rules is not None else load_rules()
    if not isinstance(rules, dict):
        return _ret(None, STATUS_NO_RULE)
    spec = (rules.get("rules") or {}).get(lot or "")
    if not spec:
        return _ret(None, STATUS_NO_RULE)

    mode = spec.get("judge")
    try:
        if mode == "red_blue":
            # JS-20261203-21：七乐彩有特别号（7 个基本号 + 1 个特别号），与双色球式
            # "前区+后区"不同——投注只选 7 个号，特别号看"这 7 个号里有没有它"：
            #   一等 7+0 ｜ 二等 6+特别 ｜ 三等 6 ｜ 四等 5+特别 ｜ 五等 5 ｜ 六等 4+特别 ｜ 七等 4
            # 原实现忽略特别号，导致二等/四等/六等永远判不到、全部按低档记（低估奖级）。
            if lot == "七乐彩" and "+" in str(actual_str or ""):
                af = str(actual_str).split("+")
                base = {int(x) for x in _split(af[0]) if x.isdigit()}
                sp = [int(x) for x in _split(af[1]) if x.isdigit()] if len(af) > 1 else []
                if is_dantuo(pred_str):
                    # 胆拖必须展开算命中数，不能按逗号切（'[胆:06,30]拖:08,…' 会被切碎）
                    st = parse_dantuo(pred_str)
                    if st is None:
                        return _ret(None, STATUS_NOT_APPLICABLE)
                    f, _ = best_hits(st, base, set(), 7, 0)
                    pool = {int(x) for x in re.findall(r'\d+', str(pred_str))}
                    sh = 1 if (sp and sp[0] in pool) else 0
                else:
                    pf = {int(x) for x in _split(str(pred_str or "").split("+")[0]) if x.isdigit()}
                    f = len(pf & base)
                    sh = 1 if (sp and sp[0] in pf) else 0
                if f >= 7:
                    return _ret("一等奖", STATUS_WIN, _prize_of(spec, "一等奖"))
                if f == 6 and sh:
                    return _ret("二等奖", STATUS_WIN, _prize_of(spec, "二等奖"))
                if f == 6:
                    return _ret("三等奖", STATUS_WIN, _prize_of(spec, "三等奖"))
                if f == 5 and sh:
                    return _ret("四等奖", STATUS_WIN, _prize_of(spec, "四等奖"))
                if f == 5:
                    return _ret("五等奖", STATUS_WIN, _prize_of(spec, "五等奖"))
                if f == 4 and sh:
                    return _ret("六等奖", STATUS_WIN, _prize_of(spec, "六等奖"))
                if f == 4:
                    return _ret("七等奖", STATUS_WIN, _prize_of(spec, "七等奖"))
                return _ret(None, STATUS_LOSE)
            # 胆拖：[前区胆:23,27 拖:..] [后区胆:12 拖:..] —— 不能用逗号切分，
            # 否则切出 "[前区胆:23" 这类片段（JS-20261006-03）。
            # 判据放宽到「含『胆』字」：解析不出就判不适用，绝不回退成普通单注
            # 以免「算不出来」伪装成「确实没中」。
            af = str(actual_str or "").split("+")
            if is_dantuo(pred_str):
                st = parse_dantuo(pred_str)
                if st is None:
                    return _ret(None, STATUS_NOT_APPLICABLE)
                from utils.number_utils import parse_reds
                pick = spec.get("pick") or {}
                k = int(pick.get("front") or 5)
                kb = int(pick.get("back") or 0)
                afs = set(parse_reds(af[0] if af else ""))
                abs_ = set(parse_reds(af[1])) if len(af) > 1 else set()
                front, back = best_hits(st, afs, abs_, k, kb)
            else:
                pf = str(pred_str or "").split("+")
                front = len(set(_split(pf[0])) & set(_split(af[0])))
                back = len(set(_split(pf[1])) & set(_split(af[1]))) if len(pf) > 1 and len(af) > 1 else 0
            for t in spec.get("tiers", []):
                for cond in t.get("match", []):
                    if len(cond) < 2:
                        continue
                    if front >= cond[0] and back >= cond[1]:
                        return _ret(t.get("tier"), STATUS_WIN, t.get("prize"))
            return _ret(None, STATUS_LOSE)

        if mode == "three_digit":
            a = _digits3(actual_str)
            if not a:
                return _ret(None, STATUS_NOT_APPLICABLE)
            p = _digits3(pred_str)
            _ptype = str(pred_type or "").strip()
            # JS-20261219-01：按投注方式严格判奖。
            #   直选/直选推荐/豹子/缺失或未知类型 → 只有逐位全中才是「直选」；
            #     顺序不同一律未中（旧逻辑不看类型，把 841 对 148 误判成组六 ¥173）。
            #   组三/组六/单注（老数据是组选防守票）→ 只看无序多重集且形态匹配，
            #     即使顺序相同也只中「组六/组三」而非直选。
            #   组六复式/老复式码池 → 沿用 _is_group6_pool 口径。
            is_pool_type = ("组六复式" in _ptype) or (_ptype == "复式")
            if is_pool_type:
                if p is not None:
                    # 只有 3 个号的「组六复式/复式」区分不出单注/组三复式，判不了，绝不猜
                    return _ret(None, STATUS_NOT_APPLICABLE)
                if _is_group6_pool(_ptype, pred_str):
                    nums = {int(x) for x in _split(pred_str) if str(x).isdigit()}
                    if len(set(a)) == 3 and set(a) <= nums:
                        return _ret("组六", STATUS_WIN, _prize_of(spec, "组六"))
                    return _ret(None, STATUS_LOSE)
                return _ret(None, STATUS_NOT_APPLICABLE)
            if p is None:
                # 胆拖/分位复式等非 3 位单注写法：套不上官方三位奖级 → 不猜
                return _ret(None, STATUS_NOT_APPLICABLE)
            from collections import Counter
            shape_a = len(set(a))
            if _ptype in ("组三", "组六", "单注", "合并单注", "补位单注"):
                if not (p == a or Counter(p) == Counter(a)):
                    return _ret(None, STATUS_LOSE)
                shape_p = len(set(p))
                if _ptype == "组三":
                    if shape_a == 2 and shape_p == 2:
                        return _ret("组三", STATUS_WIN, _prize_of(spec, "组三"))
                    return _ret(None, STATUS_LOSE)
                if _ptype == "组六":
                    if shape_a == 3 and shape_p == 3:
                        return _ret("组六", STATUS_WIN, _prize_of(spec, "组六"))
                    return _ret(None, STATUS_LOSE)
                # 老「单注」/合并单注/补位单注：按开奖形态给组选奖（组三/组六），
                # 豹子形态不属于组选，按未中处理。
                if shape_a == 2 and shape_p == 2:
                    return _ret("组三", STATUS_WIN, _prize_of(spec, "组三"))
                if shape_a == 3 and shape_p == 3:
                    return _ret("组六", STATUS_WIN, _prize_of(spec, "组六"))
                return _ret(None, STATUS_LOSE)
            # 直选/直选推荐/豹子/缺失或未知类型：位置精确匹配才中直选
            if p == a:
                return _ret("直选", STATUS_WIN, _prize_of(spec, "直选"))
            return _ret(None, STATUS_LOSE)

        if mode == "positional_consecutive":
            p, a = _split(pred_str), _split(actual_str)
            if len(p) != len(a) or not p:
                return _ret(None, STATUS_NOT_APPLICABLE)
            run = _longest_run([x == y for x, y in zip(p, a)])
            for t in spec.get("tiers", []):
                if run >= int(t.get("n", 0)):
                    return _ret(t.get("tier"), STATUS_WIN, t.get("prize"))
            return _ret(None, STATUS_LOSE)

        if mode == "qxc_official":
            # JS-20261203-11：官方现行规则（前 6 位各 0-9 + 后区 0-14，按"任意位"不按连续）：
            #   一等 6+后 ｜ 二等 6 ｜ 三等 5+后 ｜ 四等 5 或 4+后
            #   五等 4 或 3+后 ｜ 六等 3 或 2+后 或 1+后 或 仅后
            # 旧实现按"最长连续段"判，与官方不符：中 3 位但不连续会漏判、
            # 中 2 位反而误判成中奖（双向错误）。奖金仍取规则表，判定顺序与官方一致。
            # JS-20261208-05：改走位置解析，复式（用 / 分隔的每位多候选）
            # 也能判。旧实现先把票面拍平成 7 个数字再逐位比，复式会被拆成
            # 「假 7 位」→ len != 7 → 直接判「判不了」，复式长期不参与奖级复盘。
            from utils.number_utils import qxc_groups, qxc_position_hits
            ppos, _pb = qxc_groups(pred_str)
            apos, _ab = qxc_groups(actual_str)
            if len(apos) != 6 or len(ppos) < 6:
                return _ret(None, STATUS_NOT_APPLICABLE)
            f, b = qxc_position_hits(pred_str, actual_str)
            if f == 6 and b:
                return _ret("一等奖", STATUS_WIN, _prize_of(spec, "一等奖"))
            if f == 6:
                return _ret("二等奖", STATUS_WIN, _prize_of(spec, "二等奖"))
            if f == 5 and b:
                return _ret("三等奖", STATUS_WIN, _prize_of(spec, "三等奖"))
            if f == 5 or (f == 4 and b):
                return _ret("四等奖", STATUS_WIN, _prize_of(spec, "四等奖"))
            if f == 4 or (f == 3 and b):
                return _ret("五等奖", STATUS_WIN, _prize_of(spec, "五等奖"))
            if f >= 3 or b:
                return _ret("六等奖", STATUS_WIN, _prize_of(spec, "六等奖"))
            return _ret(None, STATUS_LOSE)

        if mode == "keno10":
            # JS-20261203-22：复式也要能判。选十复式 = 从 N 个号里选 10 个的所有组合，
            # 中奖档位由"最佳那一注"决定（best = min(命中数, 10)）；金额应按各注累加，
            # 这里只判档位、不累加金额（会低估奖金，但"中没中、中几档"是准的）。
            # 胆拖（胆码必选 + 拖码里挑）不是简单组合，展开复杂 → 仍标判不了，不猜。
            if is_dantuo(pred_str):
                return _ret(None, STATUS_NOT_APPLICABLE)
            pick = int(spec.get("pick", 10))
            p = [int(x) for x in _split(pred_str) if x.isdigit()]
            a = [int(x) for x in _split(actual_str) if x.isdigit()]
            if len(p) < pick:
                return _ret(None, STATUS_NOT_APPLICABLE)
            hit = len(set(p) & set(a))
            best = hit if len(p) == pick else min(hit, pick)
            for t in spec.get("tiers", []):
                n = int(t.get("n", 0))
                ok = (best == n) if t.get("exact") else (best >= n)
                if ok:
                    return _ret(t.get("tier"), STATUS_WIN, t.get("prize"))
            return _ret(None, STATUS_LOSE)
    except Exception:
        return _ret(None, STATUS_NO_RULE)

    return _ret(None, STATUS_NO_RULE)


def _prize_of(spec, tier_name):
    for t in spec.get("tiers", []):
        if t.get("tier") == tier_name:
            return t.get("prize")
    return None


# ============================================================================
# 奖池参考 / 到手奖金（JS-20261127-02）
# 铁律：不提高中奖率，只在"万一中了"时给奖金参考。拿不到真实数据就写 None，
#       绝不用 min 下限冒充真实到手金额（那是假数）。
# ============================================================================
def payout_reference(lot, tier_name, poolmoney=None, winner_count=None, prizegrades=None):
    """给某奖级算奖金参考，返回 {金额, 口径, 说明}。

    - 固定奖：规则里是数字 → 直接返回；若大乐透奖池≥8亿且规则有 prize_high_pool
      → 返回上浮档（这是已存好但生产代码从没用的一块资产）。
    - 浮动奖（一/二等奖）：优先级
        ① 官方奖级明细 prizegrades 里的 typemoney（真实单注奖金）→ 直接用真值；
        ② 没有明细 → 金额=None、口径="未知"，不编数字。
      ⚠️ 绝不用"奖池余额÷中奖注数"估算：奖池是累积余额、不是当期奖金池，
         实测会高估约20倍（11.6亿÷7注=1.66亿 vs 官方765万）——那是假数据。
    """
    spec = (load_rules() or {}).get("rules", {}).get(lot, {})
    tier = None
    for t in spec.get("tiers", []):
        if t.get("tier") == tier_name:
            tier = t
            break
    if tier is None:
        return {"金额": None, "口径": "未知", "说明": "规则里没有这个奖级"}

    prize = tier.get("prize")
    # 固定奖：数字
    if isinstance(prize, (int, float)):
        high = tier.get("prize_high_pool")
        if high and lot == "大乐透" and poolmoney and float(poolmoney) >= 800000000:
            return {"金额": high, "口径": "固定奖-奖池≥8亿上浮",
                    "说明": "奖池 %s 元，已按官方上浮档" % poolmoney}
        return {"金额": prize, "口径": "固定奖-官方规则",
                "说明": "固定奖金，与奖池无关"}

    # 浮动奖：优先用官方奖级明细里的真实单注奖金（type: 1=一等奖,2=二等奖...）
    grade_order = ["一等奖", "二等奖", "三等奖", "四等奖", "五等奖", "六等奖", "七等奖"]
    if prizegrades:
        try:
            idx = grade_order.index(tier_name) + 1
            for g in prizegrades:
                if str(g.get("type")) == str(idx):
                    money = g.get("typemoney")
                    if money not in (None, ""):
                        return {"金额": float(money), "口径": "官方开奖公告-真实单注奖金",
                                "说明": "该期官方公布的单注奖金；实际到手还受税费影响"}
        except (ValueError, TypeError):
            pass
    # 没有官方明细就明确说未知——绝不拿奖池余额去除，那是假数据
    return {"金额": None, "口径": "未知",
            "说明": "浮动奖需官方开奖公告的单注奖金，未拿到不编（奖池余额≠当期奖金池）"}


def pool_summary(lot, draw_row):
    """从一条开奖数据行提取奖池参考文案（给GUI/网页显示）。

    draw_row 是 lot_data 里的一条 dict，可能没有奖池字段（旧数据）→ 诚实说没有。
    """
    row = draw_row or {}
    pool = row.get("奖池")
    sales = row.get("销售额")
    pay = row.get("派奖")
    if pool in (None, ""):
        return "奖池数据：未记录（该期抓取时官方字段没存）"
    text = "奖池 %s 元" % pool
    if sales not in (None, ""):
        text += "，销售额 %s 元" % sales
    if pay not in (None, ""):
        text += "，派奖 %s 元" % pay
    return text
