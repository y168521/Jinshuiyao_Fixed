# -*- coding: utf-8 -*-
"""今日预测自动补点（JS-20261216-02）。

用户需求：「如果晚上七点半前没有点到今日预测，自动帮我点」。
本模块只放**纯判定 + 状态落盘**（可单测），真正生成仍由 GUI 的 `_today_job`
完成（与手点「今日预测」走同一条链路，不另写一套出号逻辑）。

规则：
1. 每天 19:30（可被环境变量覆盖）开始检查；当天已生成齐全/已处理则只记一次。
2. 19:30~21:00 之间（21:00 前各彩种尚未开奖，避免开奖后按「下期」误生成）若发现
   今日开奖彩种有缺，则只补缺的彩种；已有记录不重复生成。
3. 当日状态落 `金水谣数据/log/auto_today_YYYYMMDD.json`（已 gitignore，不算源码）。
4. 跨进程/重复触发用 O_EXCL 原子占位，只有一个进程能真正开跑。
5. 失败/部分失败最多重试 3 次，每次间隔 5 分钟；进程崩溃留下的「running」超过
   45 分钟或 PID 已死视为僵死，允许重试。
"""
from __future__ import annotations

import datetime
import json
import logging
import os
import time

logger = logging.getLogger(__name__)

DEFAULT_CUTOFF = "19:30"
DEFAULT_LATEST = "21:00"
MAX_ATTEMPTS = 3
RETRY_COOLDOWN_SEC = 300
RUNNING_STALE_SEC = 45 * 60
RECLAIM_LOCK_STALE_SEC = 60

ENV_CUTOFF = "JINSHUIYAO_AUTO_TODAY_CUTOFF"
ENV_LATEST = "JINSHUIYAO_AUTO_TODAY_LATEST"
ENV_STATE_DIR = "JINSHUIYAO_AUTO_TODAY_STATE_DIR"


def parse_hm(value):
    """把 HH:MM 解析成 (hour, minute)，非法值抛 ValueError。"""
    parts = str(value or "").strip().split(":")
    if len(parts) != 2:
        raise ValueError("时间须为 HH:MM，当前=%r" % (value,))
    hour, minute = int(parts[0]), int(parts[1])
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError("时间越界: %r" % (value,))
    return hour, minute


def get_cutoff():
    return os.environ.get(ENV_CUTOFF, DEFAULT_CUTOFF)


def get_latest():
    return os.environ.get(ENV_LATEST, DEFAULT_LATEST)


def get_state_dir():
    base = os.environ.get(ENV_STATE_DIR)
    if base:
        return base
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(root, "金水谣数据", "log")


def state_path(date_str, state_dir=None):
    """当日状态文件路径（date_str 形如 YYYY-MM-DD）。"""
    base = state_dir or get_state_dir()
    compact = str(date_str).replace("-", "")
    return os.path.join(base, "auto_today_%s.json" % compact)


def load_state(date_str, state_dir=None):
    """读取当日状态；文件不存在/损坏返回 None（不抛错）。"""
    path = state_path(date_str, state_dir)
    if not os.path.isfile(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else None
    except Exception as e:
        logger.debug("[自动今日预测] 读取状态失败(%s): %s", path, e)
        return None


def _atomic_write(path, payload):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = "%s.tmp.%d" % (path, os.getpid())
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def save_state(date_str, state, state_dir=None):
    """原子写入当日状态（失败会抛异常，由调用方捕获留痕）。"""
    _atomic_write(state_path(date_str, state_dir), state)


def append_log(text, state_dir=None):
    """追加一行运行记录到 auto_today.log；失败只留痕不打断主流程。"""
    try:
        base = state_dir or get_state_dir()
        os.makedirs(base, exist_ok=True)
        with open(os.path.join(base, "auto_today.log"), "a", encoding="utf-8") as f:
            f.write("[%s] %s\n" % (datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), text))
    except Exception as e:
        logger.debug("[自动今日预测] 写日志失败: %s", e)


def pid_alive(pid):
    """进程探活；探测不可用时按「活着」处理（宁可等，不误抢正在跑的任务）。"""
    try:
        from utils.single_instance import _pid_alive
        return bool(_pid_alive(pid))
    except Exception as e:
        logger.debug("[自动今日预测] 进程探活不可用(按存活处理): %s", e)
        return True


def _pred_on_date(pred, date_str):
    for key in ("date", "time"):
        value = str(pred.get(key) or "").strip()
        if value.startswith(date_str):
            return True
    return False


def missing_today_lots(today_lots, preds, today_str):
    """今日开奖彩种里，没有任何一条「今天生成」记录的彩种（保序）。"""
    covered = set()
    for pred in (preds or []):
        if not isinstance(pred, dict):
            continue
        lot = str(pred.get("lot") or "")
        if lot and _pred_on_date(pred, today_str):
            covered.add(lot)
    return [lot for lot in (today_lots or []) if lot not in covered]


def _running_blocking(state, now, pid_alive_fn):
    """running 状态是否仍应阻止重试（活进程且未超时）。"""
    started = float(state.get("started_ts") or 0)
    if now.timestamp() - started > RUNNING_STALE_SEC:
        return False
    pid = state.get("pid")
    if pid and pid_alive_fn:
        return bool(pid_alive_fn(pid))
    return True


def _retry_decision(state, now):
    """已有失败/部分失败状态时，返回 (是否可重试, 下一次 attempt, 动作名)。"""
    attempt = int(state.get("attempt") or 1)
    if attempt >= MAX_ATTEMPTS:
        return False, attempt, "give_up"
    last_ts = float(state.get("finished_ts") or state.get("started_ts") or 0)
    if now.timestamp() - last_ts < RETRY_COOLDOWN_SEC:
        return False, attempt, "retry_later"
    return True, attempt + 1, ""


def decide(now, today_lots, load_preds_fn, cutoff=None, latest=None,
           state_dir=None, pid_alive_fn=None):
    """核心判定：返回 {action, ...}，不产生副作用（除 covered 时写 skipped 状态）。

    action: wait / missed_window / already_decided / already_running /
            retry_later / give_up / covered / trigger
    """
    today = now.strftime("%Y-%m-%d")
    hour, minute = now.hour, now.minute
    cutoff_hm = parse_hm(cutoff or get_cutoff())
    latest_hm = parse_hm(latest or get_latest())
    if (hour, minute) < cutoff_hm:
        return {"action": "wait", "date": today}
    if (hour, minute) >= latest_hm:
        return {"action": "missed_window", "date": today}

    state = load_state(today, state_dir)
    next_attempt = 1
    if state:
        status = state.get("status")
        attempt = int(state.get("attempt") or 1)
        if status in ("done", "skipped"):
            return {"action": "already_decided", "date": today, "state": state}
        if status == "running":
            if _running_blocking(state, now, pid_alive_fn):
                return {"action": "already_running", "date": today, "state": state}
            if attempt >= MAX_ATTEMPTS:
                return {"action": "give_up", "date": today, "state": state}
            next_attempt = attempt + 1
        elif status in ("failed", "partial"):
            can_retry, attempt, action = _retry_decision(state, now)
            if not can_retry:
                return {"action": action, "date": today, "state": state}
            next_attempt = attempt
        else:
            next_attempt = attempt + 1

    preds = load_preds_fn() or []
    missing = missing_today_lots(today_lots, preds, today)
    if not missing:
        stamp = now.strftime("%Y-%m-%d %H:%M:%S")
        record = {
            "date": today, "status": "skipped", "reason": "今日预测已齐全，无需自动补点",
            "attempt": 0, "pid": os.getpid(), "started_ts": now.timestamp(),
            "started_at": stamp, "finished_ts": now.timestamp(), "finished_at": stamp,
        }
        save_state(today, record, state_dir)
        append_log("%s 检查：今日预测已齐全，无需自动补点" % stamp, state_dir)
        return {"action": "covered", "date": today, "state": record}
    return {"action": "trigger", "date": today, "missing": missing,
            "attempt": next_attempt, "state": state}


def claim_run(date_str, missing, attempt=1, now=None, state_dir=None):
    """原子占位开始生成；返回占位记录，未抢到返回 None。"""
    now = now or datetime.datetime.now()
    payload = {
        "date": date_str, "status": "running", "pid": os.getpid(),
        "attempt": int(attempt), "missing": list(missing),
        "started_ts": now.timestamp(),
        "started_at": now.strftime("%Y-%m-%d %H:%M:%S"),
    }
    path = state_path(date_str, state_dir)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
    except FileExistsError:
        fd = None
    if fd is not None:
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False, indent=2)
        except Exception:
            try:
                os.remove(path)
            except OSError as rm_err:
                logger.debug("[自动今日预测] 清理半成品占位失败: %s", rm_err)
            raise
        append_log("%s 自动补点占位：缺 %s（第%d次）" % (
            payload["started_at"], "、".join(missing), payload["attempt"]), state_dir)
        return payload
    if not _can_reclaim(path, date_str, now, state_dir):
        return None
    _atomic_write(path, payload)
    append_log("%s 自动补点重新占位：缺 %s（第%d次）" % (
        payload["started_at"], "、".join(missing), payload["attempt"]), state_dir)
    return payload


def _can_reclaim(path, date_str, now, state_dir):
    """失败/僵死状态是否允许重新占位（用独占锁避免两进程同时重占）。

    占位锁只覆盖毫秒级读改写；若进程在持有瞬间崩溃留下锁文件（>60 秒），
    视为陈旧锁清掉重试，避免该日永远无法重试（CR-20261216-01 采纳点）。
    """
    lock = path + ".lock"
    lock_fd = None
    for _ in range(2):
        try:
            lock_fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
            break
        except FileExistsError:
            try:
                if time.time() - os.path.getmtime(lock) > RECLAIM_LOCK_STALE_SEC:
                    os.remove(lock)
                    continue
            except OSError as e:
                logger.debug("[自动今日预测] 清理陈旧重占锁失败: %s", e)
            return False
    if lock_fd is None:
        return False
    try:
        cur = load_state(date_str, state_dir)
        if not cur:
            return True
        status = cur.get("status")
        if status in ("done", "skipped"):
            return False
        if status == "running":
            if _running_blocking(cur, now, pid_alive):
                return False
            return int(cur.get("attempt") or 1) < MAX_ATTEMPTS
        if status in ("failed", "partial"):
            can_retry, _, _ = _retry_decision(cur, now)
            return can_retry
        return False
    finally:
        try:
            os.close(lock_fd)
        except OSError as e:
            logger.debug("[自动今日预测] 关闭重占锁失败: %s", e)
        try:
            os.remove(lock)
        except OSError as e:
            logger.debug("[自动今日预测] 删除重占锁失败: %s", e)


def finish_run(date_str, status="done", success=0, skip=0, fail=0, note="", state_dir=None):
    """记录本次自动补点结果（status: done/partial/failed/skipped）。写失败只记日志不抛。"""
    now = datetime.datetime.now()
    cur = load_state(date_str, state_dir) or {"date": date_str}
    cur.update({
        "status": status, "success": int(success), "skip": int(skip), "fail": int(fail),
        "note": str(note or "")[:200], "finished_ts": now.timestamp(),
        "finished_at": now.strftime("%Y-%m-%d %H:%M:%S"),
    })
    try:
        save_state(date_str, cur, state_dir)
    except Exception as e:
        logger.warning("[自动今日预测] 写结果状态失败: %s", e)
    append_log("%s 自动补点结果：%s（成功%d 跳过%d 失败%d）%s" % (
        cur["finished_at"], status, int(success), int(skip), int(fail),
        (" " + note) if note else ""), state_dir)
    return cur
