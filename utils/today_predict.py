# -*- coding: utf-8 -*-
"""今日预测无 GUI 共享服务（JS-20261219-01）。

背景（真实故障）：2026-12-18 19:30 服务进程在跑、但 GUI 没开，自动补点只在
`gui/main_window.py` 每 30 秒 tick，于是当天没有任何今日预测。修复思路：
1. 把「出号 → 归一化 entry → 打撞号/成本标记 → 5 元组去重 → 合并写盘」
   抽成不依赖 tkinter 的共享函数，GUI `_generate_for_lot` 与服务端调度任务共用；
2. 服务端 `core/infra/scheduler.py::_task_auto_today` 调用 `run_auto_today_task()`，
   复用 `utils/auto_today.py` 的 decide/claim_run/finish_run 与 GUI 互斥；
3. 写 predictions.json 用 `preds_lock` + 跨进程 `file_write_lock` 并合并磁盘新记录，
   防止服务端和 GUI 两个进程互相覆盖。
"""
from __future__ import annotations

import datetime
import logging

logger = logging.getLogger(__name__)

PLAY_TYPES = ("单注", "复式", "胆拖", "直选推荐", "合并单注", "补位单注")
_TD_LOTS = ("福彩3D", "排列三")
_ENGINE_NAMES = (
    "trend", "turning", "missing", "cycle", "antikill", "filter", "risk",
    "morph", "killcheck", "correlation", "cold_tunnel", "hurst", "vote", "hot_freq",
)
_SQI_LABEL = {"strong": "强", "medium": "中", "weak": "弱", "unknown": "-"}


def _crowd_text(p):
    """给一行预测算撞号风险文字（只读，不改号码）。失败降级为"-"。"""
    try:
        from engines.crowd_avoid import check_crowd
        rep = check_crowd(p.get("lot", ""), p.get("nums", ""))
        return rep.get("风险", "-")
    except Exception:
        return "-"


def stamp_crowd_on_entry(entry):
    """生成时给一条预测打撞号风险标记（只读，不改号码、不影响选号）。

    放在生成时而非复盘时：check_crowd 只需要彩种+号码，不需要开奖结果；
    历史数据不回填，新数据从今天起就有这个字段。
    """
    if not isinstance(entry, dict):
        return entry
    entry["crowd_risk"] = _crowd_text(entry)
    # JS-20261209-10：给新预测补单注成本（只补能确定的票型；估不出的不写，绝不编数）。
    if entry.get("cost") is None:
        try:
            from engines.prediction_service import estimate_ticket_cost
            _c = estimate_ticket_cost(entry)
            if _c is not None:
                entry["cost"] = _c
        except Exception as e:
            logger.debug("[成本] 估算失败(不影响生成): %s", e)
    return entry


def build_today_crowd_rows(lots):
    """今日附赠：给今日每个开奖彩种各出一注避撞号（JS-20261127-09）。

    不依赖界面的纯函数：好测、不写 predictions.json、不提高中奖率（铁律），
    失败就如实写失败，绝不编号码。
    """
    from engines.crowd_avoid import gen_single
    rows = []
    for lot in lots or []:
        try:
            nums, rep = gen_single(lot)
            rows.append({"彩种": lot, "号码": nums,
                         "风险": str(rep.get("风险", "-")),
                         "报告": rep or {}})
        except Exception:
            rows.append({"彩种": lot, "号码": "", "风险": "生成失败", "报告": {}})
    return rows


def pred_key(p):
    """预测记录去重键（同彩种/期号/号码/方案/类型视为重复）。"""
    return (str(p.get("lot") or ""), str(p.get("period") or ""),
            str(p.get("nums") or ""), str(p.get("scheme") or ""),
            str(p.get("type") or ""))


def load_predictions(path=None):
    """读取 predictions.json（损坏/非列表返回空列表，不抛错）。"""
    from config import PRED_CACHE
    from utils.safe_json import safe_load_json
    data = safe_load_json(path or PRED_CACHE, default=[])
    return data if isinstance(data, list) else []


def build_entries(result, scheme, existing=None, now_str=None):
    """从 PredictionService.generate 结果生成待落库 entry 列表。

    Returns:
        (entries, dup_count): entries 已打撞号/成本标记并去重；dup_count 为跳过条数。
    """
    if not result or not result.get("success"):
        return [], 0
    lot = result.get("lot", "")
    per = result.get("period", "")
    tickets = result.get("tickets", {}) or {}
    is_3d = lot in _TD_LOTS
    sqi = result.get("confidence", {}) or {}
    sqi_level = sqi.get("level", "unknown")
    sqi_score = sqi.get("score")
    sqi_label = _SQI_LABEL.get(sqi_level, "-")
    sqi_display = sqi_label if sqi_score is None else f"{sqi_label}{sqi_score}"
    now_str = now_str or datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    from gui.ticket_utils import detect_3d_type
    seen = {pred_key(p) for p in (existing or []) if isinstance(p, dict)}
    entries = []
    dup = 0

    def _add(nums, play_type):
        nonlocal dup
        if not nums:
            return
        display_type = detect_3d_type(nums, play_type) if is_3d else play_type
        entry = {"scheme": scheme, "lot": lot, "period": per,
                 "nums": str(nums), "type": display_type,
                 "confidence": sqi_display,
                 "date": now_str, "time": now_str, "reviewed": False, "hits": 0}
        k = pred_key(entry)
        if k in seen:
            dup += 1
            return
        seen.add(k)
        entries.append(stamp_crowd_on_entry(entry))

    for play_type in PLAY_TYPES:
        for nums in tickets.get(play_type, []) or []:
            _add(nums, play_type)
    # 兜底：如果 tickets 为空但 all_nums 有值
    if not entries:
        for nums in result.get("all_nums", []) or []:
            _add(nums, "单注")
    return entries, dup


def append_predictions(entries, path=None):
    """把新 entry 合并追加到 predictions.json（锁内重读，避免覆盖并发新记录）。

    Returns:
        int: 实际新增条数（与磁盘已有记录重复的跳过）。
    """
    if not entries:
        return 0
    from config import PRED_CACHE
    from utils.locks import preds_lock, file_write_lock
    from utils.safe_json import safe_write_json
    path = path or PRED_CACHE
    added = 0
    with preds_lock, file_write_lock(path):
        rows = load_predictions(path)
        seen = {pred_key(p) for p in rows if isinstance(p, dict)}
        for e in entries:
            if not isinstance(e, dict):
                continue
            k = pred_key(e)
            if k in seen:
                continue
            seen.add(k)
            rows.append(e)
            added += 1
        if added:
            safe_write_json(path, rows)
    return added


def resolve_scheme(brain, lot, picked="自动", log_fn=None):
    """方案解析：与 GUI `_resolve_scheme` 同一规则，供服务端无 GUI 调用。"""
    name = (picked or "").strip()
    if name and name != "自动":
        return name

    def _log(msg):
        if log_fn:
            log_fn(msg)
        else:
            logger.info(msg)

    try:
        w = brain.get_strategy_weights(lot) if brain is not None else {}
        if w:
            best, score = max(w.items(), key=lambda kv: kv[1])
            uniform = 1.0 / len(w)
            top = [k for k, v in w.items() if abs(v - score) < 0.01]
            if len(top) > 1:
                best = "默认方案" if "默认方案" in top else sorted(top)[0]
                _log("🧠 %s 自动选方案：%s（%s 并列最高，按约定取默认）"
                     % (lot, best, "/".join(sorted(top))))
                return best
            if score > uniform + 0.02:
                _log("🧠 %s 自动选方案：%s（权重 %.2f > 均匀 %.2f）"
                     % (lot, best, score, uniform))
                return best
            _log("🧠 %s 自动选方案：默认方案（三套差异不明显 %.2f/%.2f/%.2f）"
                 % (lot, w.get("默认方案", 0), w.get("智能融合", 0),
                    w.get("参考方案", 0)))
    except Exception as e:
        logger.warning("[%s] 自动方案解析失败，回退默认方案: %s", lot, e)
    return "默认方案"


def generate_for_lot(lot, play_plan, scheme="默认方案", per_value=None,
                     vote_value=False, merge_single=False, coverage_single=False,
                     brain=None, killer=None, evolve=None, engine_states=None,
                     hot_window=None, log_fn=None, existing=None, now_str=None):
    """无 GUI 生成一个彩种的预测 entry（服务端自动补点与 GUI 共用归一化逻辑）。"""
    from config import EXCLUDED_LOTS, DEFAULT_HOT_WINDOW
    if lot in EXCLUDED_LOTS:
        return {"status": "skip", "message": "排除彩种", "entries": []}
    from models.lottery_data import Data
    from utils.number_utils import fmt_period
    try:
        per = int(per_value) if per_value else Data.latest(lot) + 1
    except Exception:
        per = Data.latest(lot) + 1
    if Data.has_period(lot, per):
        return {"status": "skip",
                "message": f"{lot} 第{fmt_period(lot, per)}期已开奖，跳过",
                "entries": []}
    from engines.prediction_service import PredictionService
    svc = PredictionService(
        killer=killer, evolve=evolve, brain=brain,
        engine_states=engine_states,
        hot_window=DEFAULT_HOT_WINDOW if hot_window is None else hot_window,
        on_log=log_fn or (lambda *a, **k: None),
    )
    result = svc.generate(
        lot, play_plan=play_plan, scheme=scheme, hot_window=None,
        per_value=per_value, vote_value=vote_value,
        merge_single=merge_single, coverage_single=coverage_single,
    )
    if not result or not result.get("success"):
        return {"status": "fail",
                "message": (result or {}).get("error", "未知错误"),
                "entries": [], "result": result}
    entries, dup = build_entries(result, scheme, existing=existing, now_str=now_str)
    return {"status": "success", "entries": entries, "dup_skipped": dup,
            "result": result, "period": result.get("period", "")}


def run_auto_today_task(now=None, state_dir=None, generate_fn=None,
                        append_fn=None, lots_fn=None, load_preds_fn=None,
                        resolve_fn=None, make_deps_fn=None):
    """服务端自动补点主流程（无 GUI，供调度器每 5 分钟调用）。

    与 GUI 共用 utils/auto_today.py 的 decide/claim_run/finish_run：
    谁先抢到当日 O_EXCL 占位谁跑，另一方看到 running/already_decided 就不重复。

    Returns:
        dict: {action, date, missing, success, skip, fail, ...}（便于调度器日志/测试）
    """
    from utils import auto_today as at
    now = now or datetime.datetime.now()
    generate_fn = generate_fn or generate_for_lot
    append_fn = append_fn or append_predictions
    if lots_fn is None:
        from utils.number_utils import get_today_lots as lots_fn
    if load_preds_fn is None:
        load_preds_fn = lambda: load_predictions()
    if resolve_fn is None:
        resolve_fn = resolve_scheme
    decision = at.decide(now, lots_fn(), load_preds_fn,
                         state_dir=state_dir, pid_alive_fn=at.pid_alive)
    action = decision.get("action")
    out = {"action": action, "date": decision.get("date")}
    if action != "trigger":
        return out
    date = decision["date"]
    missing = list(decision.get("missing") or [])
    out["missing"] = missing
    claim = at.claim_run(date, missing, attempt=decision.get("attempt", 1),
                         now=now, state_dir=state_dir)
    if not claim:
        out["action"] = "claim_failed"
        return out
    success = skip = fail = 0
    errors = []
    try:
        deps = (make_deps_fn() if make_deps_fn else _make_deps())
        brain = deps.get("brain")
        from gui.play_plans import PLAY_PLANS, DEFAULT_PLAY_PLAN
        now_str = now.strftime("%Y-%m-%d %H:%M")
        for lot in missing:
            plan = PLAY_PLANS.get(lot, DEFAULT_PLAY_PLAN)
            try:
                sch = resolve_fn(brain, lot)
                existing = load_preds_fn() or []
                res = generate_fn(
                    lot, plan, scheme=sch, per_value=None,
                    vote_value=bool(deps.get("vote", False)),
                    merge_single=bool(deps.get("merge_single", False)),
                    coverage_single=bool(deps.get("coverage_single", False)),
                    brain=brain, killer=deps.get("killer"),
                    evolve=deps.get("evolve"),
                    engine_states=deps.get("engine_states"),
                    hot_window=deps.get("hot_window"),
                    log_fn=deps.get("log_fn"), existing=existing,
                    now_str=now_str,
                )
                status = (res or {}).get("status")
                if status == "success":
                    append_fn((res or {}).get("entries") or [])
                    success += 1
                    _invalidate_pred_cache()
                elif status == "skip":
                    skip += 1
                else:
                    fail += 1
                    errors.append("%s: %s" % (lot, (res or {}).get("message", "失败")))
            except Exception as e:
                fail += 1
                errors.append("%s: %s" % (lot, str(e)[:100]))
                logger.warning("[自动今日预测] %s 生成异常: %s", lot, e)
        status = "done" if fail == 0 else "partial"
        at.finish_run(date, status=status, success=success, skip=skip, fail=fail,
                      note="; ".join(errors)[:180], state_dir=state_dir)
        out.update({"action": "trigger", "success": success, "skip": skip,
                    "fail": fail, "errors": errors})
    except Exception as e:
        at.finish_run(date, status="failed", success=success, skip=skip,
                      fail=max(fail, 1), note=str(e)[:180], state_dir=state_dir)
        out.update({"action": "trigger", "success": success, "skip": skip,
                    "fail": max(fail, 1), "errors": [str(e)[:200]]})
        logger.warning("[自动今日预测] 服务端生成异常: %s", e)
    return out


def _make_deps():
    """构造服务端生成依赖（全部无 GUI 依赖）。失败降级为 None，不阻断。"""
    from config import DEFAULT_HOT_WINDOW
    brain = killer = evolve = None
    try:
        from engines.smart_brain import SmartBrain
        brain = SmartBrain()
    except Exception as e:
        logger.warning("[自动今日预测] 智能大脑初始化失败(降级继续): %s", e)
    try:
        from engines.killer import Killer
        killer = Killer()
    except Exception as e:
        logger.warning("[自动今日预测] 杀号引擎初始化失败(降级继续): %s", e)
    try:
        from engines.evolve import Evolve
        evolve = Evolve()
    except Exception as e:
        logger.warning("[自动今日预测] 进化引擎初始化失败(降级继续): %s", e)
    return {"brain": brain, "killer": killer, "evolve": evolve,
            "engine_states": {name: True for name in _ENGINE_NAMES},
            "hot_window": DEFAULT_HOT_WINDOW,
            "vote": False, "merge_single": False, "coverage_single": False,
            "log_fn": None}


def _invalidate_pred_cache():
    """服务端写入 predictions.json 后让调度器进程内 TTL 缓存失效。"""
    try:
        from core.infra import scheduler as _sch
        _sch._pred_cache_cache["ts"] = 0.0
    except Exception as e:
        logger.debug("[自动今日预测] 失效预测缓存失败(忽略): %s", e)
