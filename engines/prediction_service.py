# -*- coding: utf-8 -*-
"""预测服务 - 核心预测逻辑的服务化封装

从 jinshuiyao.py App.gen_one 提取的核心预测逻辑。
无GUI依赖，可被 LotteryDomain.generate()、回测引擎、测试等独立调用。

设计原则：
  1. 所有引擎通过构造函数注入，不持有任何GUI引用
  2. 日志通过回调函数传出（可选）
  3. 返回结果字典而非直接保存，让调用方决定如何持久化
  4. 与 App.gen_one 保持100%逻辑一致性
"""
import itertools
import logging
import json
import math
import traceback
from config import LOTTERY_RULES, EXCLUDED_LOTS
from models.lottery_data import Data, suggest_fresh_threshold
from utils.number_utils import parse_reds, fmt_period, sanitize_prediction
from utils.ticket_validator import is_valid_period
from utils.list_query import is_prize_not_applicable

logger = logging.getLogger(__name__)

# JS-20261204-06 P2：常量移到 config/expected_hits.py（单一真源），
# 这里保留旧名字 _PLAY_EXPECTED 重导出，兼容 check_expectation_drift / 既有测试。
from config.expected_hits import PLAY_EXPECTED as _PLAY_EXPECTED


def cold_boost_weight(weight, cold_factor):
    """知识库「冷号增强」的权重换算（单一真源，禁止 int() 截断）。

    JS-20261211-03：旧实现 `max(1, int(w * (1 + (cf-1)*1.5)))` 会把 0.02 这类
    归一化权重截成 0，再 max(1, 0) 抬成 1 —— 等于把"冷号增强"变成"该号垄断"。
    这里只做浮点乘法，量纲与热号权重一致。
    """
    try:
        return float(weight) * (1.0 + (float(cold_factor) - 1.0) * 1.5)
    except (TypeError, ValueError):
        return float(weight or 0.0)


def get_probability_baseline(lot):
    """取彩种的理论概率基线（公平随机模型）。

    把 `engines/lottery_probability.py` 的闭式解接进决策链路，随预测结果一起
    返回，供看板/报告展示「随机基线」。

    **诚实约束（不可逾越）**：
        这是彩票本身的随机结构，是"瞎猜也能达到的水平"，
        与"本系统预测得好不好"完全无关。它只能用于：
          - 说明彩票的真实难度（如头奖 1/21425712）
          - 作为对照基线，看实际命中是否偏离随机（通常是没偏离）
        严禁把基线与 SQI/置信度混为一谈，严禁渲染成"中奖率提升"。

    Args:
        lot: 彩种名

    Returns:
        dict: {"ok": True, ...baseline...} 或 {"ok": False, "reason": str}
              任何异常一律降级为 ok=False，绝不抛错打断预测生成。
    """
    try:
        from engines.lottery_probability import ProbabilityEngine
        summary = ProbabilityEngine(lot).probability_summary()
        return {
            "ok": True,
            "lot": lot,
            "sample_space_total": summary["sample_space"]["total"],
            "jackpot_prob": summary["jackpot_prob"],
            "expected_front_hits": summary["expected_front_hits"],
            "at_least_one_front_prob": summary["at_least_one_front_prob"],
            "win_any_prize_prob": summary["win_any_prize_prob"],
            "honest_note": summary.get("honest_note", ""),
        }
    except Exception as e:
        logger.debug("[%s] 概率基线不可用(降级): %s", lot, e)
        return {"ok": False, "lot": lot, "reason": str(e)}


def other_schemes(scheme):
    """返回除当前方案外的另外两套（顺序固定，界面显示才稳定）。"""
    cur = str(scheme or "").strip()
    return tuple(s for s in PredictionService.SCHEMES if s != cur)


def estimate_ticket_cost(rec):
    """单注成本估算：优先按票面号码走单一真源，算不出才返回 None（不编数）。"""
    t = str(rec.get("type") or "")
    if "组六复式(5" in t:
        return 20.0
    if "组六复式(6" in t:
        return 40.0
    if t in ("组六", "组三", "直选", "单注"):
        return 2.0
    # JS-20261214-04：复式/胆拖的成本本来就能从号码算准（utils/ticket_cost 是单一真源），
    # 旧实现一律返回 None，导致「今日战报」把复式/胆拖记成"成本未知"——12-12 少算 140 元，
    # 净额因此偏高估。现在先交给单一真源，真算不出（号码残缺/彩种未登记）才标未知。
    try:
        from utils.ticket_cost import ticket_cost
        c = ticket_cost(rec.get("lot"), rec.get("nums"), pred_type=t)
        if c is not None:
            return float(c)
    except Exception as e:
        # 不静默吞：成本算不出来是「未知」，不是 0，也不该让整个战报崩掉，
        # 但要留下可追的日志（代码体检会把裸 pass 判为静默吞异常）。
        logger.debug("成本估算失败(lot=%s,type=%s): %s", rec.get("lot"), t, e)
    return None


# ==================== 票型投入产出表（JS-20261220-01） ====================
# 只做统计展示，不改出号算法、不改成本口径。口径全部来自单一真源：
#   · 成本：记录 cost 优先，缺失才用 estimate_ticket_cost（底层 utils/ticket_cost.py）
#   · 中奖/判不了：官方 prize_status 权威（缺字段才退回 judge_status；判不了走
#     utils.list_query.is_prize_not_applicable 同一优先级）
#   · 仅统计 reviewed=True 的已复盘记录；not_applicable 不进分母，单独计数
#   · 成本算不出计 cost_unknown，不按 0 元混算

_TICKET_TYPE_ALIASES = {
    "直选推荐": "直选",
    "豹子": "直选",
}

_LOT_DISPLAY_ORDER = ("双色球", "大乐透", "福彩3D", "排列三",
                      "七乐彩", "七星彩", "快乐8")

# 3D/排列三单票理论随机中奖率（公平随机模型，不是预测力）：
#   直选 1/1000、组三 3/1000、组六单注 6/1000、
#   组六复式5码 C(5,3)*6/1000=6%、6码 C(6,3)*6/1000=12%。
# 其余票型（含复式混合码数、胆拖等）不在此表，统一返回 None 显示「—」，
# 宁可不显示也不编一个对不上的基线。
_TICKET_BASELINES = {}
for _lot in ("福彩3D", "排列三"):
    _TICKET_BASELINES.update({
        (_lot, "直选"): 0.001,
        (_lot, "组三"): 0.003,
        (_lot, "组六"): 0.006,
        (_lot, "单注"): 0.006,
        (_lot, "组六复式(5码)"): 0.06,
        (_lot, "组六复式(6码)"): 0.12,
    })


def normalize_ticket_type(typ):
    """票型归一：直选推荐/豹子并入直选，其余保留原名（空值给占位）。"""
    t = str(typ or "").strip()
    if not t:
        return "未知票型"
    return _TICKET_TYPE_ALIASES.get(t, t)


def ticket_random_baseline(lot, typ):
    """按（彩种, 归一票型）返回单票理论随机中奖率（0~1）；无登记返回 None。

    · 3D/排列三各玩法：见 _TICKET_BASELINES
    · 双色球/大乐透单注：复用 engines.lottery_probability.ProbabilityEngine
      的 win_any_prize_prob()（读取 config/lottery_prize_rules.json 单一真源）
    · 其余票型无现成理论口径 → None（界面显示「—」，不编数）
    """
    lot_s = str(lot or "").strip()
    typ_s = normalize_ticket_type(typ)
    if (lot_s, typ_s) in _TICKET_BASELINES:
        return _TICKET_BASELINES[(lot_s, typ_s)]
    if lot_s in ("双色球", "大乐透") and typ_s == "单注":
        try:
            from engines.lottery_probability import ProbabilityEngine
            res = ProbabilityEngine(lot_s).win_any_prize_prob()
            if res.get("ok"):
                total = float(res.get("total") or 0.0)
                if 0.0 < total < 1.0:
                    return total
        except Exception as e:
            logger.debug("[票型账本] 理论基线读取失败(lot=%s): %s", lot_s, e)
    return None


def _ledger_cost(rec):
    """单条记录成本：记录 cost 优先，缺失/非法才走 estimate_ticket_cost；算不出 None。"""
    raw = rec.get("cost")
    if raw is not None and not isinstance(raw, bool):
        try:
            val = float(raw)
            if math.isfinite(val) and val >= 0:
                return val
        except (TypeError, ValueError):
            logger.debug("[票型账本] cost 字段非数字，改走成本估算: %r", raw)
    return estimate_ticket_cost(rec)


def _ledger_is_win(rec):
    """官方中奖口径：prize_status 有值以它为准，缺字段才退回旧 judge_status/奖级。"""
    ps = str(rec.get("prize_status") or "").strip().lower()
    if ps:
        return ps == "win"
    if str(rec.get("prize_tier") or "").strip():
        return True
    return str(rec.get("judge_status") or "").strip().lower() == "win"


def _period_text(rec):
    per = rec.get("period")
    if per is None:
        return ""
    return str(per).strip()


def _period_sort_key(per):
    s = str(per).strip()
    try:
        return (0, int(s), s)
    except (TypeError, ValueError):
        return (1, 0, s)


# 数据完整度只看这 4 个复盘/分析字段；0/False 是有效值，空串/空容器/None 才算缺。
_LEDGER_COMPLETENESS_FIELDS = (
    ("confidence", "置信度"),
    ("crowd_risk", "避撞风险"),
    ("coverage", "覆盖度"),
    ("hit_type", "命中类型"),
)


def _ledger_field_blank(val):
    """字段是否为空：None/空白字符串/空容器算缺；0、0.0、False 是有效值。"""
    if val is None:
        return True
    if isinstance(val, str):
        return not val.strip()
    if isinstance(val, (list, tuple, dict, set)):
        return len(val) == 0
    return False


def _ledger_missing_fields(rec):
    """返回该记录缺失的关键字段名集合（只用于可判记录，NA 由调用方排除）。"""
    return {name for name, _label in _LEDGER_COMPLETENESS_FIELDS
            if _ledger_field_blank(rec.get(name))}


def _summarize_ledger_records(records):
    """汇总一组已复盘记录。返回中奖率/成本/奖金/净收益/回报率/保本线等。

    额外统计关键字段完整度（confidence/crowd_risk/coverage/hit_type）：
    只数可判记录，not_applicable 不进分母；0/False 不算缺，空值才算缺。
    """
    n = na = wins = cost_unknown = 0
    cost_known_n = 0
    cost = 0.0
    prize = 0.0
    periods = set()
    field_missing = {name: 0 for name, _label in _LEDGER_COMPLETENESS_FIELDS}
    field_complete_n = 0
    for rec in records or []:
        per = _period_text(rec)
        if per:
            periods.add(per)
        if is_prize_not_applicable(rec):
            na += 1
            continue
        n += 1
        missing = _ledger_missing_fields(rec)
        if missing:
            for name in missing:
                field_missing[name] += 1
        else:
            field_complete_n += 1
        if _ledger_is_win(rec):
            wins += 1
            try:
                amt = float(rec.get("prize_amount") or 0)
                if math.isfinite(amt) and amt > 0:
                    prize += amt
            except (TypeError, ValueError):
                logger.debug("[票型账本] 中奖记录奖金非数字，按0计: %r",
                             rec.get("prize_amount"))
        c = _ledger_cost(rec)
        if c is None:
            cost_unknown += 1
        else:
            cost += c
            cost_known_n += 1

    rate = (wins / n) if n else None
    # 回报率=奖金÷可核成本；无成本或成本全未知 → None（不除零、不拿奖金当利润）
    roi = (prize / cost) if (cost > 0 and cost_known_n) else None
    net = round(prize - cost, 2) if cost_known_n else None
    avg_cost = (cost / cost_known_n) if cost_known_n else None
    avg_prize = (prize / wins) if wins else None
    # 保本线：按本样本平均中奖奖金估算，需要中奖率达到多少才回本
    breakeven = (avg_cost / avg_prize
                 if (avg_cost is not None and avg_cost > 0
                     and avg_prize is not None and avg_prize > 0)
                 else None)
    return {
        "n": n,
        "na": na,
        "wins": wins,
        "rate": rate,
        "baseline": None,  # 由 build_ticket_type_ledger 按（彩种, 票型）填充
        "cost": round(cost, 2),
        "prize": round(prize, 2),
        "net": net,
        "roi": roi,
        "breakeven": breakeven,
        "avg_cost": round(avg_cost, 2) if avg_cost is not None else None,
        "avg_prize": round(avg_prize, 2) if avg_prize is not None else None,
        "cost_known_n": cost_known_n,
        "cost_unknown": cost_unknown,
        "periods": len(periods),
        "field_missing": field_missing,
        "field_total": n,
        "field_complete_n": field_complete_n,
    }


def build_ticket_type_ledger(preds):
    """票型投入产出表（纯计算、只读、不写盘）。

    输入 predictions 全量列表；只取 reviewed=True 的已复盘记录，按
    （彩种, 归一票型）聚合。每条返回：
        lot / type / baseline / all / recent10 / recent50
    其中 all/recent10/recent50 结构见 _summarize_ledger_records；
    recent10/50 按「该彩种最近 N 个不同期号」筛记录后再汇总（按期窗口，
    不是按该票型最后 N 条记录，避免样本偏差）。

    诚实约束：中奖率≠盈利，净/回报率只算成本可核部分；成本未知与 not_applicable
    分别计数、不编 0、不混入中奖率分母；小样本只做描述，不能证明「变准」。
    """
    reviewed = [p for p in (preds or [])
                if isinstance(p, dict) and p.get("reviewed")]
    if not reviewed:
        return []

    lot_periods = {}
    buckets = {}
    for rec in reviewed:
        lot = str(rec.get("lot") or "").strip() or "未知彩种"
        typ = normalize_ticket_type(rec.get("type"))
        per = _period_text(rec)
        if per:
            lot_periods.setdefault(lot, set()).add(per)
        buckets.setdefault((lot, typ), []).append(rec)

    recent_sets = {}
    for lot, per_set in lot_periods.items():
        ordered = sorted(per_set, key=_period_sort_key)
        recent_sets[lot] = {
            10: set(ordered[-10:]),
            50: set(ordered[-50:]),
        }

    out = []
    for (lot, typ), records in buckets.items():
        baseline = ticket_random_baseline(lot, typ)
        row = {
            "lot": lot,
            "type": typ,
            "baseline": baseline,
            "all": _summarize_ledger_records(records),
        }
        row["all"]["baseline"] = baseline
        for window in (10, 50):
            allow = (recent_sets.get(lot) or {}).get(window) or set()
            sub = [r for r in records if _period_text(r) in allow]
            st = _summarize_ledger_records(sub)
            st["baseline"] = baseline
            row["recent%d" % window] = st
        out.append(row)

    order = {lot: i for i, lot in enumerate(_LOT_DISPLAY_ORDER)}
    out.sort(key=lambda r: (order.get(r["lot"], len(order)), r["lot"],
                            -r["all"]["n"], r["type"]))
    return out


def build_today_report(preds, today=None):
    """今日战报：票数/中奖/成本/奖金/净额 + 近30天方案（纯计算，可无头测试）。"""
    import datetime as _dt
    day = today or _dt.date.today().isoformat()
    rows = [p for p in (preds or [])
            if isinstance(p, dict)
            and str(p.get("draw_date") or p.get("date") or "")[:10] == day]
    reviewed = [p for p in rows if p.get("reviewed")]
    wins = [p for p in reviewed if p.get("prize_status") == "win"]
    cost_known = 0.0
    cost_unknown = 0
    prize = 0.0
    by_lot = {}
    for p in rows:
        lot = str(p.get("lot") or "")
        d = by_lot.setdefault(lot, {"n": 0, "pending": 0, "wins": 0,
                                    "cost": 0.0, "unknown": 0, "prize": 0.0})
        d["n"] += 1
        if not p.get("reviewed"):
            d["pending"] += 1
            continue
        c = p.get("cost")
        if c is None:
            c = estimate_ticket_cost(p)
        if c is None:
            cost_unknown += 1
            d["unknown"] += 1
        else:
            cost_known += float(c)
            d["cost"] += float(c)
        if p.get("prize_status") == "win":
            d["wins"] += 1
            try:
                amt = float(p.get("prize_amount") or 0)
            except Exception:
                amt = 0.0
            prize += amt
            d["prize"] += amt
    win_rows = [{"lot": str(p.get("lot") or ""), "type": str(p.get("type") or ""),
                 "nums": str(p.get("nums") or ""),
                 "tier": str(p.get("prize_tier") or ""),
                 "prize": p.get("prize_amount")}
                for p in wins]
    return {
        "date": day,
        "tickets": len(rows),
        "reviewed": len(reviewed),
        "pending": len(rows) - len(reviewed),
        "wins": len(wins),
        "cost": round(cost_known, 2),
        "cost_unknown": cost_unknown,
        "prize": round(prize, 2),
        "net": round(prize - cost_known, 2),
        "by_lot": by_lot,
        "schemes": scheme_recent_stats(preds, days=30),
        "win_rows": win_rows,
    }


def scheme_recent_stats(preds, days=30):
    """按「期×方案」统计最近 N 天三套方案表现（含小奖，仅作对照）。

    单位说明：同一期同一方案可能出多注，只要有一注中奖就算该期该方案命中，
    不会被「一期多买」虚增样本。返回 {方案: {"units","wins","rate"}}。
    """
    from datetime import datetime, timedelta
    try:
        cutoff = (datetime.now() - timedelta(days=int(days))).strftime("%Y-%m-%d")
    except Exception:
        cutoff = ""
    units = {}
    try:
        from utils.bet_evidence import is_high_tier
    except Exception:  # pragma: no cover - 缺失时降级为不算高档
        def is_high_tier(_tier):
            return False
    for r in (preds or []):
        if not isinstance(r, dict) or not r.get("reviewed"):
            continue
        sch = str(r.get("scheme") or "")
        if sch not in PredictionService.SCHEMES:
            continue
        day = str(r.get("draw_date") or r.get("date") or "")[:10]
        if cutoff and day and day < cutoff:
            continue
        key = (sch, str(r.get("lot") or ""), str(r.get("period") or ""))
        slot = units.get(key) or {"win": False, "high": False}
        if r.get("prize_status") == "win":
            slot["win"] = True
            if is_high_tier(r.get("prize_tier")):
                slot["high"] = True
        units[key] = slot
    out = {s: {"units": 0, "wins": 0, "high": 0, "rate": 0.0, "high_rate": 0.0}
           for s in PredictionService.SCHEMES}
    for (sch, _lot, _per), slot in units.items():
        out[sch]["units"] += 1
        if slot["win"]:
            out[sch]["wins"] += 1
        if slot["high"]:
            out[sch]["high"] += 1
    for d in out.values():
        d["rate"] = (d["wins"] / d["units"]) if d["units"] else 0.0
        d["high_rate"] = (d["high"] / d["units"]) if d["units"] else 0.0
    return out


def ensure_3d_single_mix(tickets, lot, fg, max_total=3):
    """3D/排列三单注补位（JS-20261225-01）：计划3注内保证 1注组三 + 2注组六。

    旧代码只补总数到3注，而 fg._generate_single() 有25%概率出组三，
    实测出现3注全是组三（没有一注组六）。这里不扩注、不改成本：
    缺组三先补组三，再补组六；名额已满时只替换多余的组三，不动组三防守首注。
    """
    if lot not in ("福彩3D", "排列三") or fg is None:
        return
    lst = tickets.setdefault("单注", [])
    checker = getattr(fg, "_smart_check", None)
    if checker is not None:
        lst[:] = [t for t in lst if checker(t)]

    def _digits3(t):
        return [int(x) for x in str(t).split(",") if x.strip().isdigit()]

    def _is_zu3(t):
        d = _digits3(t)
        return len(d) == 3 and len(set(d)) == 2

    def _is_zu6(t):
        d = _digits3(t)
        return len(d) == 3 and len(set(d)) == 3

    def _gen(prefer):
        for _ in range(30):
            cleaned = sanitize_prediction(lot, fg._generate_single(), "单注")
            if not cleaned or cleaned in lst:
                continue
            if checker is not None and not checker(cleaned):
                continue
            if prefer == "zu3" and _is_zu3(cleaned):
                return cleaned
            if prefer == "zu6" and _is_zu6(cleaned):
                return cleaned
        # JS-20261226-01：_generate_single 受热号/杀号偏置时 30 次可能全是重复票或全组三，
        # 旧逻辑在这里返回 None 后直接 break，20:21 福彩3D 就少补了 1 注组六。
        # 改为确定性枚举兜底（仍逐条 sanitize + _smart_check + 去重），保证 1组三+2组六。
        if prefer == "zu6":
            cand_iter = (f"{a:02d},{b:02d},{c:02d}"
                         for a, b, c in itertools.combinations(range(10), 3))
        else:
            cand_iter = (f"{p:02d},{d:02d},{p:02d}"
                         for p in range(10) for d in range(10) if d != p)
        for cand in cand_iter:
            cleaned = sanitize_prediction(lot, cand, "单注")
            if not cleaned or cleaned in lst:
                continue
            if checker is not None and not checker(cleaned):
                continue
            return cleaned
        return None

    if not any(_is_zu3(t) for t in lst):
        t = _gen("zu3")
        if t:
            if len(lst) < max_total:
                lst.append(t)
            elif lst:
                lst[-1] = t
    # 先补到2注组六；若名额已满，则把“首注之后的组三”换成组六（保留组三防守首注）
    for _ in range(4):
        if sum(1 for t in lst if _is_zu6(t)) >= 2:
            break
        t = _gen("zu6")
        if not t:
            break
        if len(lst) < max_total:
            lst.append(t)
            continue
        zu3_idx = [i for i, x in enumerate(lst) if _is_zu3(x)]
        replace_idx = None
        if len(zu3_idx) > 1:
            replace_idx = zu3_idx[-1]
        else:
            for i, x in enumerate(lst):
                if not _is_zu3(x) and not _is_zu6(x):
                    replace_idx = i
                    break
        if replace_idx is None:
            break
        lst[replace_idx] = t
    # 兜底：仍不足3注才补任意合法单注
    attempts = 0
    while len(lst) < max_total and attempts < 60:
        attempts += 1
        cleaned = sanitize_prediction(lot, fg._generate_single(), "单注")
        if cleaned and cleaned not in lst and (checker is None or checker(cleaned)):
            lst.append(cleaned)


class PredictionService:
    """彩票预测服务

    封装完整的预测流水线：
    杀号 → 热号 → 赫斯特 → 遗漏 → 形态 → 关联 → FormatGen → 输出
    """

    # JS-20261209-05：三套方案的唯一清单（顺序即界面按钮顺序）
    SCHEMES = ("默认方案", "参考方案", "智能融合")

    # JS-20261203-07：三套方案过去只是三个名字——scheme 只出现在参数默认值、
    # docstring 和审计日志里，选号逻辑一行都没读它。所以 993 次复盘"三套方案学不出
    # 差异"不是数据问题，是代码里根本没差异。这里把它做实：
    # 热号窗口不同 + 是否多引擎投票不同，出号风格真的不一样。
    # 注意：三套方案中奖概率完全相同，只是风格/侧重不同，不许当成"更准"来宣传。
    SCHEME_PROFILES = {
        "默认方案": {"hot_window": 50, "vote": False,
                 "desc": "综合评分、均衡，常规跟号"},
        "智能融合": {"hot_window": 30, "vote": True,
                 "desc": "短窗口 + 多引擎投票，对近期变化更敏感"},
        "参考方案": {"hot_window": 100, "vote": False,
                 "desc": "长窗口，贴近长期分布，偏保守"},
    }

    def __init__(self, killer=None, evolve=None, brain=None, corr_matrix=None,
                 engine_states=None, hot_window=50, on_log=None):
        """
        Args:
            killer: Killer 引擎实例
            evolve: EvolutionManager 实例
            brain: SmartBrain 实例（可选）
            corr_matrix: CorrelationMatrix 实例（可选，懒初始化）
            engine_states: dict 引擎开关 {"hurst": True, "morph": True, ...}
            hot_window: 热号计算窗口
            on_log: 日志回调 func(message, level="INFO")
        """
        self.killer = killer
        self.evolve = evolve
        self.brain = brain
        self.corr_matrix = corr_matrix
        self.engine_states = engine_states or {}
        self.hot_window = hot_window
        self._on_log = on_log

        # 延迟导入的引擎引用
        self._preds_cache = []

    def _scheme_params(self, scheme, hot_window=None):
        """JS-20261203-07：把方案名翻成真实选号参数（用户显式传 hot_window 时优先）。"""
        p = dict(self.SCHEME_PROFILES.get(scheme)
                 or self.SCHEME_PROFILES["默认方案"])
        if hot_window is not None:
            p["hot_window"] = hot_window
        return p

    def generate_comparison(self, lot, scheme, per_value=None):
        """为另外两套方案各生成 1 注单注，仅供界面对照。

        铁律（JS-20261209-05）：对照注**不落库、不进命中率统计、不喂大脑**，
        只让用户看见「同一期三套方案各自会选什么」。失败逐套隔离，不影响主推。
        """
        rows = []
        plan = [{"type": "单注", "count": 1, "cost": 2, "config": {}}]
        for other in other_schemes(scheme):
            try:
                res = self.generate(lot, play_plan=plan, scheme=other,
                                    hot_window=None, per_value=per_value)
                if not res.get("success"):
                    continue
                tickets = res.get("tickets") or {}
                cand = tickets.get("单注") or res.get("all_nums") or []
                if cand:
                    rows.append({"scheme": other, "nums": str(cand[0])})
            except Exception as e:
                logger.debug("[%s] 对照方案 %s 生成失败: %s", lot, other, e)
        return rows

    def log(self, msg, level="INFO"):
        """统一日志输出"""
        logger.log(getattr(logging, level.upper(), logging.INFO), msg)
        if self._on_log:
            self._on_log(msg, level)

    def _play_recent_health(self, lot, play_type, window=30):
        """读取复盘数据，统计该彩种+玩法近 N 期平均命中。

        JS-20261203-56：除了命中数，还要看**高档奖**证据——命中数只反映
        "中几个号"，几乎全是五块钱的小奖，不能拿来判断该不该加倍投注。
        """
        try:
            if self.brain is None:
                return None
            with open(self.brain.pred_file, encoding="utf-8") as f:
                rows = json.load(f)
            # JS-20261211-03：必须先滤掉未复盘记录。点「今日预测」会把新票写进
            # predictions.json（reviewed=False, hits=0），旧写法直接取最后 30 条，
            # 等于每点一次就用一串 0 命中把玩法健康度拉低 —— 这就是"点一下就污染数据"。
            rows = [r for r in rows
                    if r.get("lot") == lot and r.get("type") == play_type
                    and r.get("reviewed")]
            rows = rows[-window:]
            if len(rows) < 5:
                return None
            from utils.bet_evidence import is_high_tier
            high = sum(1 for r in rows if is_high_tier(r.get("prize_tier")))
            return {"n": len(rows),
                    "avg": sum(r.get("hits", 0) for r in rows) / len(rows),
                    "high": high}
        except Exception as e:
            # JS-20260921-03：原为静默 return None，玩法健康度失效时无任何痕迹 → 改留 debug
            logger.debug("[%s] 玩法近期健康度读取失败(降级不调权): %s", lot, e)
            return None

    def _signal_gate(self, lot, arr, kind):
        """检验「遗漏」或「关联」信号在样本外还有没有延续性。

        不通过就不许参与加权（分析/展示仍保留）。异常时保守不生效。
        """
        try:
            from engines.smart_brain import (_LOT_PICK_SIZES, _LOT_RANGES,
                                             _expected_hit_rate, main_zone_digits)
            from utils.learning_digest import (verify_correlation_signal,
                                               verify_omission_signal)
            rows = []
            for d in arr or []:
                per = str(d.get("period", "") or "")
                try:
                    ds = main_zone_digits(lot, d.get("nums", ""))
                except Exception:
                    ds = []
                if per and ds:
                    rows.append((per, ds))
            rmin, rmax = _LOT_RANGES.get(lot, (1, 35))
            expected = _expected_hit_rate(
                lot, rmax - rmin + 1, _LOT_PICK_SIZES.get(lot, 3)) or 0.05
            fn = (verify_omission_signal if kind == "omission"
                  else verify_correlation_signal)
            return fn(lot, rows, expected, num_tests=len(_LOT_RANGES))
        except Exception as e:
            logger.debug("[%s] 信号闸门计算失败(%s)，保守不参与加权: %s", lot, kind, e)
            return {"verdict": "error", "reason": "闸门计算异常，保守不生效"}

    def _brain_play_health(self, lot, play_plan):
        """🧠 大脑玩法健康度调整（JS-20261203-56 / JS-20261211-03 修正）。

        原逻辑：命中数 > 随机期望 140% → 自动加注；< 60% → 自动停用；胆拖一律停用。
        **错在哪**（用户日志实证 + 归因数据）：
          · 命中数只反映"中几个号"，19.46% 的命中率里高档奖只有 0.52%；
          · 实测「7 彩种胆拖命中率均低于随机」是假话——七乐彩 z=+0.53、快乐8 z=+0.64
            反而高于随机，只有 3D/排列三显著偏低；无条件删掉胆拖会让用户点的玩法
            静默消失（表现为"出号不全"）。
        新规则：
          · **绝不自动删除任何玩法**；显著偏低只在日志里提示人工复核。
          · 想加注 → 必须有高档奖证据（近30期 ≥1 次）且命中率 >140%，否则不加。
        """
        if not play_plan:
            return play_plan
        changes = []
        new_plan = []
        for p in play_plan:
            t = p.get("type", "")
            exp = _PLAY_EXPECTED.get((lot, t))
            if exp:
                st = self._play_recent_health(lot, t, 30)
                if st:
                    ratio = st["avg"] / exp
                    # JS-20261211-02：停用/加注都必须先排除"小样本噪声"。
                    # 5 期样本的平均命中本身就有 ±2σ 的波动，旧写法 ratio<0.6 就停用，
                    # 等于让运气决定功能开关（实测 3D 单注 5 期平均 0.4 就触发停用，
                    # 而随机期望 0.9、z 只有 −1.2，完全不显著）。
                    _n = max(1, st.get("n", 0))
                    _se = math.sqrt(max(1e-9, exp / _n))
                    _z = (st["avg"] - exp) / _se if _se else 0.0
                    if ratio < 0.6 and _z < -2.0:
                        changes.append(
                            f"{t}命中数显著低于随机期望(近{_n}期{st['avg']:.2f}/期望{exp:.2f}, "
                            f"z={_z:.1f})，建议人工复核；命中号数不等于中奖，本次仍按计划生成")
                    elif ratio < 0.6:
                        changes.append(f"{t}命中率{ratio*100:.0f}%但样本仅{_n}期(z={_z:.1f} 不显著)→不停用")
                    if ratio > 1.4:
                        from utils.bet_evidence import can_double
                        high = st.get("high", 0)
                        ok, reason = can_double(ratio, high)
                        if ok:
                            p2 = dict(p)
                            p2["count"] = p.get("count", 1) * 2
                            new_plan.append(p2)
                            changes.append(
                                f"{t}加注：命中率{ratio*100:.0f}%且近{st['n']}期有{high}次高档奖证据")
                            continue
                        changes.append(
                            f"{t}命中率{ratio*100:.0f}%但{reason}→不加注")
            new_plan.append(p)
        for ch in changes:
            self.log(f"🧠 {lot} 大脑调整: {ch}")
        return new_plan

    def _brain_consensus_order(self, lot, arr, kill, morph_data):
        """🧠 朋友方法(维度共识)注入选号：共识度降序号码表，供漏斗引擎补位优先"""
        try:
            from engines.dimension_consensus import DimensionConsensus
            morph_suggest = (morph_data or {}).get("suggest", "")
            dc = DimensionConsensus(lot).analyze(arr, kill=kill, morph_suggest=morph_suggest)
            con = dc.get("consensus") or []
            if not con:
                return None
            order = [(c["digit"], c["score"]) for c in con]
            # 融合大脑号码偏差学习（digit_adjustments 0.5-1.5，漏斗补位同时吃到两路信号）
            adj = {}
            if self.brain is not None:
                try:
                    adj = self.brain.get_digit_adjustments(lot)
                except Exception as e:
                    # JS-20260921-03：大脑号码偏差失效会让共识选号少一路信号，必须留痕
                    logger.debug("[%s] 大脑号码偏差读取失败(漏斗补位仅用维度共识): %s", lot, e)
            if adj:
                order = [(d, s * adj.get(d, 1.0)) for d, s in order]
            top = ", ".join("%02d(%d)" % (d, s) for d, s in order[:5])
            self.log(f"🧠 {lot} 维度共识注入选号(朋友方法+大脑偏差): {top}")
            return order
        except Exception as e:
            logger.debug("维度共识注入失败: %s", e)
            return None

    def generate(self, lot, play_plan=None, scheme="默认方案",
                 hot_window=None, per_value=None, play_value=None,
                 vote_value=None, preds_snapshot=None, merge_single=False,
                 coverage_single=False):
        """生成预测（服务化版本）

        完整复刻 App.gen_one 的核心逻辑，去除所有GUI依赖。

        Args:
            lot: 彩种名称
            play_plan: 玩法计划列表
            scheme: 方案名
            hot_window: 热号窗口
            per_value: 指定期号
            play_value: 玩法
            vote_value: 投票模式
            preds_snapshot: 预测快照（避免锁）

        Returns:
            dict: {
                "success": bool,
                "lot": str,
                "period": int,
                "tickets": {"单注": [...], "复式": [...], "胆拖": [...], "直选推荐": [...], "位置分析": {...}},
                "all_nums": [str],
                "messages": [str],  # 日志消息列表
                "error": str or None
            }
        """
        if lot in EXCLUDED_LOTS:
            return {"success": False, "lot": lot, "error": "排除彩种", "tickets": {}, "all_nums": [], "messages": []}

        messages = []

        # JS-20261203-07：按方案取真实参数，三套方案不再只是名字
        sp = self._scheme_params(scheme, hot_window)
        messages.append("方案：%s（热号窗口 %d%s）"
                        % (scheme, sp["hot_window"],
                           "、多引擎投票" if sp["vote"] else ""))
        self.log("🧩 %s 方案=%s 热号窗口=%d%s"
                 % (lot, scheme, sp["hot_window"],
                    " 投票=开" if sp["vote"] else ""))

        # 期号
        if per_value:
            try:
                per = int(per_value)
            except Exception:
                per = Data.latest(lot) + 1
        else:
            per = Data.latest(lot) + 1

        if not is_valid_period(lot, per):
            msg = f"⚠️ {lot} 期号{per}无效，跳过生成"
            messages.append(msg)
            self.log(msg, "WARNING")
            return {"success": False, "lot": lot, "period": per, "error": "期号无效", "tickets": {}, "all_nums": [], "messages": messages}

        if Data.has_period(lot, per):
            msg = f"⚠️ {lot} 第{fmt_period(lot, per)}期已开奖，跳过生成"
            messages.append(msg)
            self.log(msg, "WARNING")
            return {"success": False, "lot": lot, "period": per, "error": "已开奖", "tickets": {}, "all_nums": [], "messages": messages}

        arr = Data.load(lot)
        if not arr:
            msg = f"⚠️ {lot} 无历史数据，无法生成预测"
            messages.append(msg)
            self.log(msg, "WARNING")
            return {"success": False, "lot": lot, "period": per, "error": "无数据", "tickets": {}, "all_nums": [], "messages": messages}

        try:
            # 过滤超范围号码
            rule = LOTTERY_RULES.get(lot, {})
            red_rule = rule.get("red", (0, 99))
            if isinstance(red_rule[0], tuple):
                rmin, rmax = 0, max(r[1] for r in red_rule)
            else:
                rmin, rmax = red_rule[0], red_rule[1]
            nums = [n for d in arr for n in parse_reds(d["nums"].split("+")[0]) if rmin <= n <= rmax]

            # 杀号
            kill = None
            if self.killer:
                self.killer.calc(nums, history=arr, lot=lot)
                kill = self.killer.smart_kill(arr, lot, pool=list(range(rmin, rmax + 1)))
                if kill:
                    kill_str = ",".join(f"{k:02d}" for k in sorted(kill)[:8])
                    self.log(f"🔪 {lot} 杀号({len(kill)}个): {kill_str}{'...' if len(kill) > 8 else ''}")

            # 赫斯特指数
            hurst = 0.5
            if self.engine_states.get("hurst", True) and len(arr) >= 50:
                try:
                    from engines.hurst import HurstCalculator
                    seq = [sum(parse_reds(d["nums"].split("+")[0])) for d in arr[-100:]]
                    hurst = HurstCalculator.compute(seq)
                    trend = "趋势延续" if hurst > 0.55 else ("均值回归" if hurst < 0.45 else "随机震荡")
                    self.log(f"📊 {lot} 赫斯特={hurst:.2f}({trend})")
                except Exception as e:
                    # JS-20260921-03：赫斯特失败会静默退回 0.5(随机震荡)，直接影响趋势判断
                    logger.debug("[%s] 赫斯特指数计算失败(降级 hurst=0.5): %s", lot, e)

            # 热号
            hot = {}
            if self.evolve:
                preds = preds_snapshot or []
                hot = self.evolve.train(lot, predictions=preds, hurst=hurst, hot_window=sp["hot_window"])
                # train() 返回 dict{号码: 权重}
                if hot:
                    # JS-20261203-20：热号 Top6 必须排除已杀号——出号时 FormatGen 已经
                    # 排除了杀号（`x not in self.kill`），但这里展示没排，导致日志出现
                    # 「杀号: 01,02,03...07,09」和「热号Top6: 02,10,21,09」自相矛盾，
                    # 用户以为系统把该杀的号又当热门。
                    kill_set = set(kill or ())
                    if isinstance(hot, dict):
                        cand = [k for k in hot if k not in kill_set] or list(hot)
                        top6 = sorted(cand, key=lambda x: hot[x], reverse=True)[:6]
                    else:
                        top6 = [h for h in hot if h not in kill_set][:6] or list(hot)[:6]
                    hot_str = ",".join(f"{h:02d}" for h in top6)
                    self.log(f"🔥 {lot} 热号Top6(已排除杀号): {hot_str}")

            # 玩法
            play = play_value if play_value is not None else ("选10" if lot == "快乐8" else "选10")

            # 形态分析
            recent_stats = {}
            morph_data = None
            if lot in ["福彩3D", "排列三"]:
                forms = [[x for x in parse_reds(d["nums"].split("+")[0]) if 0 <= x <= 9] for d in arr[-20:]]
                recent_stats["3d_forms"] = forms
                if self.engine_states.get("morph", True):
                    try:
                        from engines.morph import MorphPredictor
                        morph_data = MorphPredictor(lot).analyze(arr)
                        if morph_data:
                            suggest = morph_data.get("suggest", "")
                            self.log(f"🧬 {lot} 形态分析: {suggest}" if suggest else f"🧬 {lot} 形态分析完成")
                    except Exception as e:
                        # JS-20260921-03：形态分析失败 → 后续组选/跨度建议全部缺失，须留痕
                        logger.debug("[%s] 形态分析失败(降级无形态数据): %s", lot, e)

            # 智能杀号评分
            smart_killer = None
            if self.engine_states.get("antikill", True):
                try:
                    from engines.validators import SmartKillScorer
                    smart_killer = SmartKillScorer(arr)
                except Exception as e:
                    # JS-20260921-03：杀号评分器构建失败 → 杀号退化为普通规则
                    logger.debug("[%s] 智能杀号评分器构建失败(降级无杀号评分): %s", lot, e)

            # 关联矩阵
            corr = None
            if self.engine_states.get("correlation", True) and lot in ["双色球", "大乐透"]:
                try:
                    if not self.corr_matrix or self.corr_matrix.lot != lot:
                        from engines.correlation import CorrelationMatrix
                        self.corr_matrix = CorrelationMatrix(lot)
                        self.corr_matrix.build(arr)
                        self.corr_matrix.build_transition(arr)
                    corr = self.corr_matrix
                    self.log(f"🔗 {lot} 关联相斥矩阵已加载")
                except Exception as e:
                    # JS-20260921-03：关联矩阵失败 → 相斥过滤失效，号组可能变得更"扎堆"
                    logger.debug("[%s] 关联相斥矩阵构建失败(降级无相斥过滤): %s", lot, e)

            cold_tunnel = self.engine_states.get("cold_tunnel", True)
            if cold_tunnel:
                self.log(f"❄️ {lot} 冷号突破已启用")

            # 遗漏分析
            miss_data = None
            try:
                from engines.miss_analyzer import MissAnalyzer
                miss_analyzer = MissAnalyzer(lot)
                # 注意：MissAnalyzer.analyze 期望 history 按时间从近到远（index 0 = 最新），
                # 而 Data.load 返回的是旧→新，这里需反转，否则 current_miss/breakthrough_score 全部失真
                miss_data = miss_analyzer.analyze(list(reversed(arr)))
                alerts = miss_analyzer.get_cold_alerts(1.5)
                # JS-20261216-04：把算好的预警写回 miss_data，供下游冷号增强与
                # SQI 遗漏信号读取。原来只打日志、没写回，两处下游读
                # miss_data["cold_alerts"] 恒空 → 冷号增强永不触发、miss_signal 恒55。
                if isinstance(miss_data, dict):
                    miss_data["cold_alerts"] = alerts
                if alerts:
                    alert_nums = [f"{n:02d}" for n, _ in alerts[:3]]
                    self.log(f"📈 {lot} 遗漏预警：{','.join(alert_nums)} 即将回补", "DEBUG")
            except Exception as e:
                # JS-20260921-03：遗漏分析失败 → 冷号突破/回补预警全丢，是"预测变差"的高危静默点
                logger.debug("[%s] 遗漏分析失败(降级无遗漏数据): %s", lot, e)

            # ===== 🧠 信号消化闸门：遗漏/关联也必须先证明样本外有效 =====
            # 用户原话：「把该补的都修复好做到极致」。热号和号码偏差已经过闸，
            # 遗漏/关联这两条还在直接改权重；这里用同一套「按期号 70/30 + z 检验」，
            # 不通过就不参与加权（仍保留分析/展示，只是不改号码）。
            omission_gate = self._signal_gate(lot, arr, "omission")
            corr_gate = (self._signal_gate(lot, arr, "corr") if corr
                         else {"verdict": "not_applicable", "reason": "本彩种未启用关联信号"})
            omission_ok = omission_gate.get("verdict") == "absorbed"
            corr_ok = corr_gate.get("verdict") == "absorbed"
            if not omission_ok:
                self.log("🧠 %s 遗漏信号未过样本外检验: %s → 不参与加权"
                         % (lot, omission_gate.get("reason")))
            if corr and not corr_ok:
                self.log("🧠 %s 关联信号未过样本外检验: %s → 不参与加权"
                         % (lot, corr_gate.get("reason")))

            # 多维参考特征（福彩3D/排列三）：遗漏/冷热/振幅/奇偶/大小/区间/和值/跨度
            ref_features = None
            if lot in ["福彩3D", "排列三"]:
                try:
                    from engines.feature_engine import analyze as feat_analyze
                    ref_features = feat_analyze(lot, arr)
                except Exception as e:
                    # JS-20260921-03：多维参考特征失败 → 3D/排三少 8 维特征
                    logger.debug("[%s] 多维参考特征分析失败(降级无参考特征): %s", lot, e)

            # ===== 知识库咨询：让经验卡片影响选号决策 =====
            kb_adjustments = self._consult_knowledge(lot)

            # 投票模式 + 热号窗口：按方案取。勾选框只能"加开"，不能替方案关掉
            # （vote_value 是布尔、永远不是 None，用 or 保证智能融合一定开投票）
            vote = bool(vote_value) or bool(sp["vote"])
            hw = sp["hot_window"]

            # FormatGen 生成
            from engines.format_gen import FormatGen

            # ===== 知识库调整：影响杀号置信度和热号权重 =====
            if kb_adjustments["cards_used"] > 0:
                # kill_factor < 1.0 → 保守（减少杀号），> 1.0 → 激进（保留全部杀号）
                kf = kb_adjustments["kill_factor"]
                if kill and kf < 1.0:
                    # 保守模式：只保留前N个最确定的杀号（kill是set，需转list再截断）
                    original_len = len(kill)
                    keep = max(1, int(original_len * kf))
                    kill = set(sorted(kill)[:keep])
                    self.log(f"📚 知识库建议保守杀号: 保留{keep}/{original_len}个")
                # hot_factor > 1.0 → 热号权重增强
                hf = kb_adjustments["hot_factor"]
                if hot and hf > 1.05:
                    boost_count = min(3, int((hf - 1.0) * 10))
                    if isinstance(hot, dict):
                        # dict模式：提升top-N热号的权重值
                        top_keys = sorted(hot, key=hot.get, reverse=True)[:boost_count]
                        for k in top_keys:
                            hot[k] = hot.get(k, 1) * 1.5
                    else:
                        # list模式：重复top热号增加被选中概率
                        hot = list(hot) + list(hot)[:boost_count]
                    self.log(f"📚 知识库增强热号权重(+{boost_count})")
                # cold_factor > 1.05 → 增强冷号突破权重（联动遗漏预警）
                cf = kb_adjustments["cold_factor"]
                if cf > 1.05 and cold_tunnel and omission_ok and isinstance(hot, dict) and hot:
                    try:
                        alerts = []
                        if isinstance(miss_data, dict):
                            alerts = miss_data.get("cold_alerts") or []
                        if alerts:
                            boosted = 0
                            for num, _ in alerts[:3]:
                                if isinstance(num, int) and num in hot:
                                    # JS-20261211-03：这里原来写
                                    #   max(1, int(hot[num] * (1+...)))
                                    # int(0.02*1.3)=0 再 max(1,0)=1，等于把该号从
                                    # 0.02 直接抬到 1（约 30~50 倍），"冷号增强"变成
                                    # "垄断"。改为浮点乘法，保持原有量纲。
                                    hot[num] = cold_boost_weight(hot[num], cf)
                                    boosted += 1
                            if boosted:
                                alert_nums = [f"{n:02d}" for n, _ in alerts[:3]]
                                self.log(f"📚 知识库增强冷号突破(+{boosted}个: {','.join(alert_nums)})")
                    except Exception as e:
                        # JS-20260921-03：知识库增强失败 → 冷号突破不加权
                        logger.debug("[%s] 知识库冷号增强失败(降级不加权): %s", lot, e)

            # ===== 智能大脑: 置信度 + 策略权重（学习成果反哺预测） =====
            if self.brain is not None:
                try:
                    brain_confidence = self.brain.assess_confidence(lot, hot_weights=hot, final_hot=hot, period=per)
                    conf_pct = brain_confidence * 100
                    # JS-20261203-20：别叫"置信度"——它是趋势/稳定/一致三者的内部打分，
                    # 不是中奖概率。显示成 80.0% 会让人以为"八成能中"，直接违背诚实铁律。
                    self.log(f"🧠 {lot} 策略一致性: {conf_pct:.0f}/100（非中奖概率，只是内部信号自洽程度）")
                    # 低置信度 → 热号权重收敛（保守，防过度追热）
                    # JS-20261211-02：两道修正——
                    # ①旧写法 `int(hot[k]*0.8)` 会把 0.02 这类真实权重截成 0、再
                    #   max(1,0) 抬成 1，等于把热号分布整体抹平成均匀，日志却写
                    #   "收敛至80%"，属名不副实；改为浮点相乘，不截断。
                    # ②这个分数从未与结果对过账（实测 100 条 confidence_history 的
                    #   actual_hits 全是 None），拿未校准的分数改出号就是拿噪声改出号。
                    #   现改为先查校准：没通过校准（样本不足/无区分度）一律不动热号。
                    if brain_confidence < 0.5 and isinstance(hot, dict) and hot:
                        _allowed, _cal = self.brain.confidence_damping_allowed(lot)
                        if _allowed:
                            for k in hot:
                                hot[k] = hot[k] * 0.8
                            self.log(f"🧠 {lot} 低置信度: 热号权重收敛至80% (保守, 校准已通过)")
                        else:
                            self.log(f"🧠 {lot} 置信度{conf_pct:.0f}/100偏低，但校准未通过"
                                     f"（{_cal.get('verdict')}）→ 不改动热号")
                    # 置信度记录落盘（学习成果持久化，重启不丢）
                    try:
                        self.brain._save_state()
                    except Exception as e:
                        # JS-20260921-03：状态落盘失败 → 重启后学习成果丢失（"越用越差"的典型成因）
                        logger.warning("[%s] 大脑状态落盘失败(重启后学习成果可能丢失): %s", lot, e)
                except Exception as e:
                    # JS-20260921-03：大脑置信度失败 → 低置信度收敛/权重反哺全部失效
                    logger.debug("[%s] 大脑置信度评估失败(降级不收敛): %s", lot, e)
                try:
                    brain_weights = self.brain.get_strategy_weights(lot)
                    if brain_weights:
                        w_str = ", ".join(f"{k}={v:.2f}" for k, v in
                                          sorted(brain_weights.items(), key=lambda x: -x[1]))
                        self.log(f"🧠 {lot} 大脑策略权重: {w_str}")
                        budget = self.brain.recommend_budget_split(lot)
                        if budget:
                            b_str = ", ".join(f"{k} {v}元" for k, v in budget.items())
                            self.log(f"🧠 {lot} 预算建议: {b_str}")
                            # JS-20261203-57：反方质检——不碰选号，只质疑大脑的
                            # 预算建议有没有高档奖证据。命中均值只是"中几个号"，
                            # 实测 19.46% 命中率里高档奖仅 0.52%，不能当加钱理由。
                            try:
                                from utils.skeptic_audit import format_challenges
                                for line in format_challenges(lot, budget, self.brain.history):
                                    self.log(line)
                            except Exception as e:
                                # 质检失败不影响生成（反方只说话，不拦路），但要看得到
                                logger.warning("[%s] 反方质检失败(不影响生成): %s", lot, e)
                except Exception as e:
                    # JS-20260921-03：策略权重失败 → 沿用默认权重（策略漂移不被察觉）
                    logger.debug("[%s] 大脑策略权重读取失败(降级默认权重): %s", lot, e)

            # ===== 🧠 大脑玩法健康度自动调整（低于随机基准60%→停用，高于140%→加注） =====
            if play_plan:
                play_plan = self._brain_play_health(lot, play_plan)

            # ===== 🧠 实测追热无益彩种：热号权重均匀化（防追热负贡献） =====
            _uniform_hot = False
            if isinstance(hot, dict) and hot and lot in ("快乐8", "大乐透"):
                # JS-20261211-03：均匀化也要保持量纲。旧写法把每个号设成 1.0，
                # 而 FormatGen 里"没出现在 hot 的号"默认只用 0.01 —— 同一个池子
                # 两套刻度；extra_hot 的均值缩放也会跟着失真。改成 1/号码数，
                # 与 Evolve 输出的归一化权重同量纲（相对概率不变，出号不受影响）。
                hot = {k: 1.0 / len(hot) for k in hot}
                _uniform_hot = True
                self.log(f"🧠 {lot} 实测命中率低于随机基准, 大脑热号权重均匀化(回归随机采样)")

            # ===== 🧠 AI简报注入（第2步·长脑子）：当天AI建议号码加权（每天每彩种≤1次） =====
            ai_extra = {}
            try:
                from engines.brain_daily import ensure_daily_brief
                brief = ensure_daily_brief(lot, arr)
                if brief and brief.get("hot"):
                    for d in brief["hot"]:
                        ai_extra[d] = 0.5
                    self.log(f"🧠 {lot} AI简报注入: hot={brief['hot']}"
                             + (f" 理由:{brief['reason']}" if brief.get("reason") else ""))
            except Exception as e:
                # JS-20260921-03：AI 简报失败 → 当天的"长脑子"信号整体缺失
                logger.debug("[%s] AI 简报注入失败(降级无简报加权): %s", lot, e)

            if lot in ["福彩3D", "排列三"] and play_plan and sum(p['count'] for p in play_plan if p['type'] == '单注') >= 2:
                consensus_order = self._brain_consensus_order(lot, arr, kill, morph_data)
                fg = FormatGen(lot, kill, hot, play=play, recent_stats=recent_stats, morph_data=morph_data,
                               kill_check=self.engine_states.get("killcheck", False), history=arr,
                               smart_kill_scorer=smart_killer, play_plan=play_plan,
                               corr_matrix=(corr if corr_ok else None), cold_tunnel_enabled=cold_tunnel, vote_mode=vote,
                               hot_window=hw, miss_data=(miss_data if omission_ok else None), position_aware=True,
                               consensus_order=consensus_order, extra_hot=ai_extra)
                # 智能大脑修正
                self._apply_brain_adjustments(lot, fg, uniform=_uniform_hot)
                tickets = fg._gen_3d_hot_freq()
                dan_tuo = None
                for _p in play_plan:
                    if _p.get('type') == '胆拖':
                        # JS-20261225-02：3D/排列三胆拖分支直发也必须过筛选闸；不达标重摇不发出
                        for _ in range(20):
                            cand = fg._make_dantuo(_p.get('config', {}))
                            if cand and fg._ticket_passes_filter(cand, "胆拖"):
                                dan_tuo = cand
                                break
                        break
                if dan_tuo:
                    tickets["胆拖"] = [dan_tuo]
                # 智能补位（JS-20261225-01）：3注计划内保证 1注组三 + 2注组六。
                ensure_3d_single_mix(tickets, lot, fg, max_total=3)
            else:
                fg = FormatGen(lot, kill, hot, play=play, recent_stats=recent_stats, morph_data=morph_data,
                               kill_check=self.engine_states.get("killcheck", False), history=arr,
                               smart_kill_scorer=smart_killer, play_plan=play_plan,
                               corr_matrix=(corr if corr_ok else None), cold_tunnel_enabled=cold_tunnel, vote_mode=vote,
                               hot_window=hw, miss_data=(miss_data if omission_ok else None), extra_hot=ai_extra)
                self._apply_brain_adjustments(lot, fg, uniform=_uniform_hot)
                tickets = fg.gen()
                if lot in ("福彩3D", "排列三"):
                    ensure_3d_single_mix(tickets, lot, fg, max_total=3)

            # JS-20261211-04：可选的「合并单注」（第 4 注，+2 元）。
            # 只做共识号合并，不提高中奖率；默认关闭，由界面复选框决定。
            if merge_single and tickets.get("单注"):
                try:
                    from engines.merge_ticket import merge_single as _merge
                    merged = _merge(lot, tickets["单注"], hot, validator=fg._smart_check)
                    if merged and fg._ticket_passes_filter(merged, "单注"):
                        tickets.setdefault("合并单注", []).append(merged)
                        self.log("🧩 %s 额外合并单注（+1 注/2 元，不提高中奖率）: %s"
                                 % (lot, merged))
                    elif merged:
                        self.log("🧩 %s 合并单注被筛选拒绝（形态不达标，不发出）: %s"
                                 % (lot, merged))
                    else:
                        self.log("🧩 %s 该彩种无合并单注（固定奖/按位玩法不适用）" % lot)
                except Exception as e:
                    logger.debug("[%s] 合并单注失败(降级不加): %s", lot, e)

            # JS-20261211-06：可选的「补位单注」（另一种第 4 注，+2 元）：
            # 优先选 3 注没覆盖的号、按区间分层各取一个，把并集补大。
            if coverage_single and tickets.get("单注"):
                try:
                    from engines.merge_ticket import coverage_single as _cov
                    cov = _cov(lot, tickets["单注"], hot, validator=fg._smart_check)
                    if cov and fg._ticket_passes_filter(cov, "单注"):
                        tickets.setdefault("补位单注", []).append(cov)
                        self.log("🧩 %s 额外补位单注（+1 注/2 元，不提高中奖率）: %s"
                                 % (lot, cov))
                    elif cov:
                        self.log("🧩 %s 补位单注被筛选拒绝（形态不达标，不发出）: %s"
                                 % (lot, cov))
                    else:
                        self.log("🧩 %s 该彩种无补位单注（固定奖/按位玩法不适用）" % lot)
                except Exception as e:
                    logger.debug("[%s] 补位单注失败(降级不加): %s", lot, e)

            # ===== 维度共识分析（吸收朋友三路系统/位置热码覆盖率/逐号码共识度） =====
            dim_consensus = None
            six_ref = None
            if lot in ["福彩3D", "排列三"] and tickets:
                try:
                    from engines.dimension_consensus import DimensionConsensus
                    five = None
                    for t in tickets.get("复式", []):
                        digits = [int(x) for x in str(t).replace(" ", "").split(",") if x.strip().isdigit()]
                        if len(digits) >= 3:
                            # 仅作维度共识参考用：口径统一后复式应为 5 码，
                            # >5 时截断（此处不参与出票，不影响正式结果）。
                            five = digits[:5]
                            break
                    if five is None and isinstance(hot, dict) and hot:
                        five = sorted(hot, key=hot.get, reverse=True)[:5]
                    morph_suggest = (morph_data or {}).get("suggest", "")
                    dim_consensus = DimensionConsensus(lot).analyze(
                        arr, five=five, kill=kill, morph_suggest=morph_suggest)
                    if dim_consensus.get("summary"):
                        self.log(f"🧮 {lot} 维度共识: {dim_consensus['summary']}")
                    # 六码参考池：实际五码 + 共识度最高的第6码（纯数据参考，不生成40元票）
                    if five:
                        pool_set = set(five)
                        rest = [c["digit"] for c in (dim_consensus.get("consensus") or [])
                                if c["digit"] not in pool_set]
                        if rest:
                            add_digit = rest[0]
                            six_ref = {
                                "pool": sorted(pool_set | {add_digit}),
                                "add_digit": add_digit,
                                "note": "六码参考池：若资金允许加码，优先加共识度第6名的%d；若开奖在六码不在五码=五码池选质问题" % add_digit,
                            }
                            self.log(f"🧮 {lot} 六码参考池: {','.join('%02d' % x for x in six_ref['pool'])}"
                                     f" (+第6码{add_digit:02d}, 非推荐投40元, 仅数据参考)")
                except Exception as e:
                    logger.debug("维度共识分析失败(降级跳过): %s", e)
                    dim_consensus = None

            # 输出
            self.log(f"===== {lot} 期{fmt_period(lot, per)} =====")
            all_nums = []
            for t in tickets.get("单注", []):
                cleaned = sanitize_prediction(lot, t, "单注")
                if cleaned and cleaned not in all_nums:
                    self.log(f"单注: {cleaned}")
                    all_nums.append(cleaned)
            for t in tickets.get("合并单注", []):
                cleaned = sanitize_prediction(lot, t, "单注")
                if cleaned and cleaned not in all_nums:
                    self.log(f"合并单注: {cleaned}")
                    all_nums.append(cleaned)
            for t in tickets.get("补位单注", []):
                cleaned = sanitize_prediction(lot, t, "单注")
                if cleaned and cleaned not in all_nums:
                    self.log(f"补位单注: {cleaned}")
                    all_nums.append(cleaned)
            for t in tickets.get("复式", []):
                cleaned = sanitize_prediction(lot, t, "复式")
                if cleaned and cleaned not in all_nums:
                    self.log(f"复式: {cleaned}")
                    all_nums.append(cleaned)
            for t in tickets.get("胆拖", []):
                if t and t not in all_nums:
                    self.log(f"胆拖: {t}")
                    all_nums.append(t)
            for t in tickets.get("直选推荐", []):
                if t and t not in all_nums:
                    self.log(f"🎯 直选: {t}")
                    all_nums.append(t)

            # 位置分析
            pos_info = tickets.get("位置分析")
            if pos_info:
                self.log(f"📊 位置感知: 百位Top3={pos_info.get('百位Top3')} "
                         f"十位Top3={pos_info.get('十位Top3')} "
                         f"个位Top3={pos_info.get('个位Top3')} "
                         f"大中小={pos_info.get('热门大中小')}")

            # 写入审计日志
            try:
                from core.infra.audit_log import log_predict
                log_predict("lottery", lot, scheme or "默认方案", len(all_nums))
            except Exception as e:
                # JS-20260921-03：审计落空会让"生成了多少注"无法追溯
                logger.debug("[%s] 预测审计写入失败(不影响出号): %s", lot, e)

            # 信号质量指数 SQI（诚实：仅反映信号清晰度+数据质量，非中奖概率）
            try:
                confidence = self._compute_signal_quality(
                    lot, arr, hurst, hot, kill, miss_data, corr,
                    kb_adjustments, vote, self.engine_states, ref_features)
            except Exception as e:
                # JS-20260921-03：SQI 计算失败会静默显示"不可用"，用户看到的质量分下降需可追溯
                logger.warning("[%s] 信号质量指数 SQI 计算失败(降级 unknown): %s", lot, e)
                confidence = {"score": None, "level": "unknown",
                              "signals": {}, "note": "信号质量指数暂不可用"}

            # 理论随机基线：随结果一并返回，用于说明彩票真实难度与对照。
            # 这是"瞎猜的水平"，不是本系统的预测能力（见 get_probability_baseline 诚实约束）。
            probability_baseline = get_probability_baseline(lot)

            return {
                "success": True,
                "lot": lot,
                "period": per,
                "tickets": tickets,
                "all_nums": all_nums,
                "messages": messages,
                "error": None,
                "confidence": confidence,
                "ref_features": ref_features,
                "dimension_consensus": dim_consensus,
                "six_ref": six_ref,
                "probability_baseline": probability_baseline,
            }

        except Exception as e:
            msg = f"❌ {lot} 生成预测失败: {e}"
            messages.append(msg)
            self.log(msg, "ERROR")
            self.log(traceback.format_exc(), "ERROR")
            return {
                "success": False,
                "lot": lot,
                "period": per,
                "error": str(e),
                "tickets": {},
                "all_nums": [],
                "messages": messages,
            }

    def _compute_signal_quality(self, lot, arr, hurst, hot, kill, miss_data, corr,
                                 kb_adjustments, vote, engine_states, ref_features=None):
        """计算信号质量指数 SQI（Signal Quality Index）。

        诚实约束：SQI 仅反映「模型当前信号清晰度 + 数据质量」，绝不表示中奖概率。
        彩票本质近随机（诚实基准见 JS-20260723-37），任何 SQI 都不可解读为命中率。
        整体 fail-safe：任一子信号异常记中性 50，整体异常返回 unknown，绝不抛异常影响主流程。
        """
        NEUTRAL = 50

        def _clamp(v, lo=0, hi=100):
            try:
                return max(lo, min(hi, int(round(v))))
            except Exception:
                return NEUTRAL

        try:
            # 1. 赫斯特趋势明确度：|hurst-0.5|/0.5，越大越非随机
            try:
                if hurst is None or not isinstance(hurst, (int, float)):
                    hurst_clarity = NEUTRAL
                else:
                    hurst_clarity = _clamp(abs(hurst - 0.5) / 0.5 * 100)
            except Exception:
                hurst_clarity = NEUTRAL

            # 2. 热号权重集中度：top6 权重和 / 总权重
            try:
                if isinstance(hot, dict) and hot:
                    total = sum(hot.values())
                    top6 = sorted(hot.values(), reverse=True)[:6]
                    hot_concentration = _clamp((sum(top6) / total) * 100) if total else NEUTRAL
                elif isinstance(hot, (list, tuple)) and hot:
                    from collections import Counter
                    cnt = Counter(hot)
                    total = sum(cnt.values())
                    top6 = sorted(cnt.values(), reverse=True)[:6]
                    hot_concentration = _clamp((sum(top6) / total) * 100) if total else NEUTRAL
                else:
                    hot_concentration = NEUTRAL
            except Exception:
                hot_concentration = NEUTRAL

            # 3. 杀号确定性：杀号数合理度（5-30 个为宜），偏离降分
            try:
                if isinstance(kill, (set, list, tuple)) and kill:
                    n = len(kill)
                    if 5 <= n <= 30:
                        kill_certainty = 80
                    elif n < 5:
                        kill_certainty = _clamp(40 + n * 8)
                    else:
                        kill_certainty = _clamp(80 - (n - 30) * 1.5)
                else:
                    kill_certainty = NEUTRAL
            except Exception:
                kill_certainty = NEUTRAL

            # 4. 多引擎共识：vote_mode 多方案一致度；无 vote 则按启用引擎数归一
            try:
                enabled = [k for k, v in (engine_states or {}).items() if v]
                if vote:
                    engine_consensus = 75
                elif enabled:
                    engine_consensus = _clamp(40 + len(enabled) * 6)
                else:
                    engine_consensus = NEUTRAL
            except Exception:
                engine_consensus = NEUTRAL

            # 5. 数据质量门槛：新鲜度 + 历史期数
            try:
                fm = Data.freshness_minutes(lot)
                # JS-20261012-20：分档按**彩种开奖节奏**缩放。原固定 1440/2880/4320
                # 会让非每日型彩种在正常状态下也永远落最低档（大乐透正常就 2700+ 分钟），
                # 与 domain.py 的静态阀值是同一个根因的两个同类项。
                _thr = suggest_fresh_threshold(lot)
                if fm is None:
                    fresh_score = 60
                elif fm <= _thr:
                    fresh_score = 100
                elif fm <= _thr * 2:
                    fresh_score = 70
                elif fm <= _thr * 3:
                    fresh_score = 40
                else:
                    fresh_score = 20
                n_hist = len(arr) if arr else 0
                if n_hist >= 100:
                    hist_score = 100
                elif n_hist >= 50:
                    hist_score = _clamp(50 + (n_hist - 50) * 1.0)
                else:
                    hist_score = _clamp(n_hist * 1.0)
                data_quality = _clamp(0.6 * fresh_score + 0.4 * hist_score)
            except Exception:
                data_quality = NEUTRAL

            # 6. 多维参考特征覆盖度（来自 feature_engine，福彩3D/排列三）
            try:
                if isinstance(ref_features, dict) and ref_features.get("supported"):
                    feature_coverage = _clamp(ref_features.get("feature_coverage", NEUTRAL))
                else:
                    feature_coverage = NEUTRAL
            except Exception:
                feature_coverage = NEUTRAL

            # 7. 遗漏回补信号（启用之前传入但未使用的 miss_data）
            try:
                miss_signal = NEUTRAL
                if miss_data:
                    if isinstance(miss_data, dict):
                        al = miss_data.get("cold_alerts") or []
                        miss_signal = _clamp(50 + min(len(al), 5) * 10) if al else 55
                    else:
                        miss_signal = 55
            except Exception:
                miss_signal = NEUTRAL

            # 合成 SQI（多指标加权，权重和=1.0，诚实：仅信号清晰度+数据质量+多维覆盖）
            sqi = (0.18 * hurst_clarity + 0.15 * hot_concentration
                   + 0.12 * kill_certainty + 0.15 * engine_consensus
                   + 0.15 * data_quality + 0.13 * feature_coverage
                   + 0.12 * miss_signal)
            sqi = _clamp(sqi)
            # 数据质量门槛：差则强制降档
            if data_quality < 60:
                sqi = min(sqi, 40)

            if sqi >= 70:
                level = "strong"
            elif sqi >= 40:
                level = "medium"
            else:
                level = "weak"

            return {
                "score": sqi,
                "level": level,
                "signals": {
                    "hurst_clarity": hurst_clarity,
                    "hot_concentration": hot_concentration,
                    "kill_certainty": kill_certainty,
                    "engine_consensus": engine_consensus,
                    "data_quality": data_quality,
                    "feature_coverage": feature_coverage,
                    "miss_signal": miss_signal,
                },
                "note": "信号质量指数(SQI)：反映信号清晰度+数据质量+多维参考覆盖度，非中奖概率。已纳入遗漏/冷热/振幅等参考维度。彩票本质近随机。",
            }
        except Exception as e:
            self.log(f"⚠️ {lot} SQI 计算异常，降级为 unknown: {e}", "WARNING")
            return {
                "score": None,
                "level": "unknown",
                "signals": {},
                "note": "信号质量指数暂不可用（计算异常），不代表预测不可用。",
            }

    def _consult_knowledge(self, lot):
        """咨询知识库：按engine_hook查询经验卡片，生成选号调整系数

        Returns:
            dict: {"kill_factor": float, "hot_factor": float, "cold_factor": float, "cards_used": int}
        """
        adjustments = {"kill_factor": 1.0, "hot_factor": 1.0, "cold_factor": 1.0, "cards_used": 0}
        try:
            from knowledge.mirofish_db import MiroFishDB
            db = MiroFishDB()
            # 注意: MiroFishDB 无 cards 属性, 必须走 _data["cards"] (历史 bug: 用 db.cards 抛异常被吞, 导致知识库从未生效)
            if not db._data.get("cards"):
                return adjustments

            # 映射彩种到知识库domain
            domain_map = {"福彩3D": "3d", "排列三": "3d", "双色球": "lottery",
                          "大乐透": "lottery", "七乐彩": "lottery", "七星彩": "lottery", "快乐8": "lottery"}
            domain = domain_map.get(lot, "lottery")

            # 查询三类引擎钩子的卡片
            hook_map = {
                "kill_strategy": "kill_factor",
                "weight_calibration": "hot_factor",
                "miss_breakthrough": "cold_factor",
            }
            consulted = []
            for hook, factor_key in hook_map.items():
                cards = db.get_for_engine(hook, domain=domain, limit=3)
                if not cards:
                    cards = db.get_for_engine(hook, limit=3)  # 降级：不限domain
                if cards:
                    avg_eff = sum(c.get("effectiveness", 50) for c in cards) / len(cards)
                    # effectiveness 50=中性, >50=增强, <50=保守
                    # 范围映射到 0.8~1.2 的调整系数
                    factor = 0.8 + (avg_eff / 100) * 0.4
                    adjustments[factor_key] = round(factor, 3)
                    consulted.append(f"{hook}({len(cards)}张,eff={avg_eff:.0f})")
                    adjustments["cards_used"] += len(cards)
                    # 更新use_count
                    for c in cards:
                        c["use_count"] = c.get("use_count", 0) + 1

            if consulted:
                self.log(f"📚 {lot} 知识库咨询: {' | '.join(consulted)}")
                # 保存更新后的use_count
                try:
                    db.save()
                except Exception as e:
                    # JS-20260921-03：use_count 落盘失败 → 经验卡"用得多的排前面"会失真
                    logger.warning("知识库 use_count 保存失败(卡片排序可能失真): %s", e)
        except Exception as e:
            logger.debug("知识库咨询失败(降级跳过): %s", e)
        return adjustments

    def _apply_brain_adjustments(self, lot, fg, uniform=False):
        """应用智能大脑号码修正（JS-20261203-10：让"学了在用"看得见）。

        用户反复问「大脑不能光学不练」。它其实一直在改号码权重（digit_bias），
        但改完一句日志都不打，用户当然以为没练。这里把实际被调整的号码打出来。
        `uniform=True` 表示该彩种已判定"追热无益、热号已均匀化"，此时不再叠加偏差。
        """
        if self.brain is None or uniform:
            return
        try:
            adj = self.brain.get_digit_adjustments(lot)
            if not fg.final_hot or not adj:
                return
            hit = []
            for d, factor in adj.items():
                if d in fg.final_hot and abs(float(factor) - 1.0) >= 0.05:
                    fg.final_hot[d] *= factor
                    hit.append("%s×%.2f" % (d, factor))
            if hit:
                self.log("🧠 %s 大脑修正热号权重: %s" % (lot, ", ".join(hit[:6])))
            else:
                try:
                    st = self.brain.learning_gate_status(lot)
                    if st:
                        self.log("🧠 %s 学习消化闸门: %s → 本次不改号码（只保留热号分布）"
                                 % (lot, st.get("reason")))
                except Exception as e:
                    logger.debug("[%s] 学习闸门状态读取失败(不影响出号): %s", lot, e)
        except Exception as e:
            # JS-20260921-03：大脑号码修正失效 → 出号退回未修正状态
            logger.debug("[%s] 大脑号码修正应用失败(降级不修正): %s", lot, e)
