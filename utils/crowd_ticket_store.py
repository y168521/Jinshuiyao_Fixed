# -*- coding: utf-8 -*-
"""避撞单注的独立存储与开奖核对（JS-20261130-02）。

铁律：
  - 避撞单注是「少扎堆」的工具，不是预测——**不写 predictions.json**、
    不进命中率统计、不声称提高中奖率。
  - 只做一件事：把今日生成的注记下来，开奖后用官方奖级规则判"中没中"，
    让用户在界面上看得见。存储独立文件 crowd_tickets.json，与预测库物理隔离。

基准期号（base_period）= 生成时本地已有的最新开奖期。核对只认**比它更新**的期，
绝不用当时已开出的那期——否则等于拿答案对答案（未来函数）。
"""

import json
import os
import threading

from utils.safe_json import safe_load_json, safe_write_json

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STORE = os.path.join(ROOT, "金水谣数据", "crowd_tickets.json")
_LOCK = threading.Lock()
MAX_TICKETS = 200  # 只留最近若干注，防止无限膨胀


def _norm_period(v):
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        return None


def load_tickets():
    if not os.path.exists(STORE):
        return []
    data = safe_load_json(STORE, default=[])
    return data if isinstance(data, list) else []


def save_tickets(tickets):
    """整表安全写入（atomic + 备份），失败不抛给界面。"""
    try:
        with _LOCK:
            # JS-20261130-10：原传了 ensure_ascii=False → safe_write_json 不接受该参数，
            # 抛 TypeError 被 except 吞掉 → 界面显示已生成、文件却一直不存在（静默失败）。
            safe_write_json(STORE, (tickets or [])[-MAX_TICKETS:])
        return True
    except Exception:
        return False


def add_tickets(rows, base_periods, date_str):
    """把今日生成的一批注入库；同日同彩种已存在则跳过（防重复点击刷屏）。

    rows: build_today_crowd_rows 的输出；base_periods: {彩种: 最新期号}。
    """
    tickets = load_tickets()
    seen = {(t.get("date"), t.get("lot")) for t in tickets
            if isinstance(t, dict)}
    added = []
    for r in rows or []:
        if not isinstance(r, dict) or not r.get("号码"):
            continue  # 生成失败的注不入库
        lot = str(r.get("彩种", ""))
        if (date_str, lot) in seen:
            continue
        # JS-20261130-11：把形态一并留档，给将来「预测组 vs 避撞组」对照学习
        # 提供可量化的事前特征（最大跳空/首尾跨度/和值/连号）。
        # 只加字段、不改动任何原有内容；外部直接调接口没带报告时留空字典，
        # 绝不影响入库，也不碰 judge_prize / 中奖判定那条链。
        shape = {}
        rep = r.get("报告")
        if isinstance(rep, dict) and isinstance(rep.get("形态"), dict):
            src = rep["形态"]
            shape = {kk: src[kk] for kk in
                     ("个数", "和值", "最长连号", "最大跳空", "首尾跨度")
                     if kk in src}
        t = {
            "date": date_str,
            "lot": lot,
            "nums": str(r.get("号码", "")),
            "risk": str(r.get("风险", "-")),
            "base_period": str(base_periods.get(lot, "")),
            "shape": shape,
        }
        tickets.append(t)
        seen.add((date_str, lot))
        added.append(t)
    if added:
        save_tickets(tickets)
    return added


def normalize_nums(lot, nums):
    """把避撞单注号码归一成官方奖级规则(judge_prize)期待的格式。

    JS-20261130-02：七星彩避撞号生成的是「6位拼接+特别号」(013489+07)，
    而 config/lottery_prize_rules.json（版本2026-10-02）的 positional_consecutive
    判定期待逗号分隔的 7 位数字——不归一化就会判"不适用"，用户看不到中不中。
    只做格式转换（拆位/补零），**不改任何一个数字**，规则与金额全部沿用同一套
    官方规则文件，核对模块不自己编中奖条件、不自己算钱。
    """
    s = str(nums or "").strip()
    if lot == "七星彩" and "+" in s:
        front, _, tail = s.partition("+")
        # JS-20261203-11：兼容历史数据里的 '07,07,05,04,08,05+00'（按位补零写法）。
        # 不认这种写法 → judge_prize 判"不适用" → 七星彩中奖率被当成 0。
        parts = [p.strip() for p in front.replace(" ", "").split(",") if p.strip()]
        if len(parts) == 6 and all(p.isdigit() for p in parts):
            digits = [str(int(p)) for p in parts]
        else:
            digits = [ch for ch in front if ch.isdigit()]
        if len(digits) == 6 and tail.strip().isdigit():
            # 前6位每位0-9；特别号在开奖数据里是2位（07），统一补零对齐
            return ",".join(digits + ["%02d" % int(tail.strip())])
    return s


def check_ticket(ticket, draws):
    """用基准期之后的开奖记录核对一注，返回核对结果。

    Returns: {"status": 待开奖/中X等奖/未中奖/不适用/无开奖数据,
              "period": 核对用的期号, "tier": 奖级}
    """
    lot = str((ticket or {}).get("lot", ""))
    nums = str((ticket or {}).get("nums", ""))
    base = _norm_period((ticket or {}).get("base_period"))
    candidates = [d for d in (draws or []) if isinstance(d, dict)]
    if base is not None:
        candidates = [d for d in candidates
                      if (_norm_period(d.get("period")) or 0) > base]
    if not candidates:
        return {"status": "待开奖", "period": "", "tier": None}
    draw = candidates[0]  # draws 已按期号升序
    try:
        from utils.lottery_prize import judge_prize, STATUS_NOT_APPLICABLE, payout_reference
        r = judge_prize(lot, normalize_nums(lot, nums), str(draw.get("nums", "")),
                        pred_type=(ticket or {}).get("type"))
    except Exception:
        return {"status": "无法判定", "period": str(draw.get("period", "")),
                "tier": None, "prize": None}
    tier = r.get("tier")
    if r.get("status") == STATUS_NOT_APPLICABLE or r.get("status") == "not_applicable":
        status = "不适用"
    elif r.get("is_win"):
        status = "中%s" % tier if tier else "中奖"
    else:
        status = "未中奖"
    # 金额一律走同一套最新规则文件（payout_reference 读 config/lottery_prize_rules.json），
    # 浮动奖没官方单注奖金真值就返回"浮动待核"，绝不拿奖池÷注数编数字，
    # 也绝不把规则里的占位字符串"浮动"当金额显示给用户。
    prize_text = None
    if r.get("is_win") and tier:
        try:
            ref = payout_reference(lot, tier, prizegrades=draw.get("奖级明细"))
            amt = ref.get("金额")
            prize_text = ("¥%s" % amt) if isinstance(amt, (int, float)) else "浮动待核"
        except Exception:
            prize_text = "浮动待核"
    return {"status": status, "period": str(draw.get("period", "")),
            "tier": tier, "prize": prize_text}
