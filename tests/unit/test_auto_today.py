# -*- coding: utf-8 -*-
"""JS-20261216-02：今日预测 19:30 自动补点——判定/占位/状态 + GUI 接线测试。"""
import datetime
import os
import sys
import threading
import time

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from utils import auto_today as at  # noqa: E402


def _dt(hm="19:31", date="2026-12-16"):
    h, m = [int(x) for x in hm.split(":")]
    y, mo, d = [int(x) for x in date.split("-")]
    return datetime.datetime(y, mo, d, h, m)


def test_parse_hm_and_env_override(monkeypatch):
    assert at.parse_hm("19:30") == (19, 30)
    with pytest.raises(ValueError):
        at.parse_hm("7点30")
    with pytest.raises(ValueError):
        at.parse_hm("25:00")
    monkeypatch.setenv(at.ENV_CUTOFF, "20:15")
    monkeypatch.setenv(at.ENV_LATEST, "21:05")
    assert at.get_cutoff() == "20:15"
    assert at.get_latest() == "21:05"


def test_missing_today_lots_counts_date_or_time_and_ignores_old():
    preds = [
        {"lot": "双色球", "date": "2026-12-16 09:10"},
        {"lot": "大乐透", "time": "2026-12-16 10:00"},
        {"lot": "福彩3D", "date": "2026-12-15 21:00"},
        "不是字典",
        {"lot": "", "date": "2026-12-16 11:00"},
    ]
    lots = ["双色球", "大乐透", "福彩3D", "快乐8"]
    assert at.missing_today_lots(lots, preds, "2026-12-16") == ["福彩3D", "快乐8"]
    assert at.missing_today_lots([], preds, "2026-12-16") == []


def test_decide_wait_before_cutoff_and_missed_after_latest(tmp_path):
    calls = []

    def load_preds():
        calls.append(1)
        return []

    r = at.decide(_dt("19:29"), ["福彩3D"], load_preds, state_dir=str(tmp_path))
    assert r["action"] == "wait"
    assert calls == []
    r = at.decide(_dt("21:00"), ["福彩3D"], load_preds, state_dir=str(tmp_path))
    assert r["action"] == "missed_window"
    assert calls == []
    assert not list(tmp_path.glob("auto_today_*.json"))


def test_decide_trigger_only_missing_lots(tmp_path):
    preds = [{"lot": "双色球", "date": "2026-12-16 09:00"}]
    r = at.decide(_dt("19:30"), ["双色球", "福彩3D"], lambda: preds, state_dir=str(tmp_path))
    assert r["action"] == "trigger"
    assert r["date"] == "2026-12-16"
    assert r["missing"] == ["福彩3D"]
    assert r["attempt"] == 1
    # 仅判定，不提前落状态（真正占位在 claim_run）
    assert at.load_state("2026-12-16", str(tmp_path)) is None


def test_decide_covered_writes_skipped_once(tmp_path):
    preds = [{"lot": "福彩3D", "date": "2026-12-16 08:00"}]
    r1 = at.decide(_dt("19:35"), ["福彩3D"], lambda: preds, state_dir=str(tmp_path))
    assert r1["action"] == "covered"
    st = at.load_state("2026-12-16", str(tmp_path))
    assert st and st["status"] == "skipped"
    r2 = at.decide(_dt("19:36"), ["福彩3D"], lambda: preds, state_dir=str(tmp_path))
    assert r2["action"] == "already_decided"
    log_text = open(os.path.join(str(tmp_path), "auto_today.log"), encoding="utf-8").read()
    assert log_text.count("无需自动补点") == 1


def test_decide_running_fresh_vs_dead_or_stale(tmp_path):
    d = "2026-12-16"
    now = _dt("19:40")
    at.save_state(d, {"date": d, "status": "running", "pid": 999, "attempt": 1,
                      "started_ts": now.timestamp() - 60}, str(tmp_path))
    r = at.decide(now, ["福彩3D"], lambda: [], state_dir=str(tmp_path),
                  pid_alive_fn=lambda pid: True)
    assert r["action"] == "already_running"

    r = at.decide(now, ["福彩3D"], lambda: [], state_dir=str(tmp_path),
                  pid_alive_fn=lambda pid: False)
    assert r["action"] == "trigger" and r["attempt"] == 2

    at.save_state(d, {"date": d, "status": "running", "pid": 999, "attempt": 1,
                      "started_ts": now.timestamp() - at.RUNNING_STALE_SEC - 1}, str(tmp_path))
    r = at.decide(now, ["福彩3D"], lambda: [], state_dir=str(tmp_path),
                  pid_alive_fn=lambda pid: True)
    assert r["action"] == "trigger" and r["attempt"] == 2


def test_decide_failed_retry_cooldown_and_give_up(tmp_path):
    d = "2026-12-16"
    now = _dt("19:50")
    at.save_state(d, {"date": d, "status": "failed", "attempt": 1,
                      "finished_ts": now.timestamp() - 60}, str(tmp_path))
    r = at.decide(now, ["福彩3D"], lambda: [], state_dir=str(tmp_path))
    assert r["action"] == "retry_later"

    at.save_state(d, {"date": d, "status": "partial", "attempt": 1,
                      "finished_ts": now.timestamp() - at.RETRY_COOLDOWN_SEC - 1}, str(tmp_path))
    r = at.decide(now, ["福彩3D"], lambda: [], state_dir=str(tmp_path))
    assert r["action"] == "trigger" and r["attempt"] == 2

    at.save_state(d, {"date": d, "status": "failed", "attempt": at.MAX_ATTEMPTS,
                      "finished_ts": now.timestamp() - 9999}, str(tmp_path))
    r = at.decide(now, ["福彩3D"], lambda: [], state_dir=str(tmp_path))
    assert r["action"] == "give_up"


def test_claim_run_is_exclusive_and_reclaim_rules(tmp_path, monkeypatch):
    monkeypatch.setattr(at, "get_state_dir", lambda: str(tmp_path))
    d = "2026-12-16"
    now = _dt("19:31")
    c1 = at.claim_run(d, ["福彩3D"], attempt=1, now=now)
    assert c1 and c1["status"] == "running"
    # 同一进程仍活着 → 第二个调用抢不到
    assert at.claim_run(d, ["福彩3D"], attempt=1, now=now) is None

    # 已结果(done/skipped) → 再占位被拒
    at.finish_run(d, status="done", success=1)
    assert at.claim_run(d, ["福彩3D"], attempt=2, now=_dt("19:45")) is None

    # 失败且过冷却 → 可以重新占位（attempt 递增由 decide 给出）
    at.save_state(d, {"date": d, "status": "failed", "pid": 1, "attempt": 1,
                      "finished_ts": _dt("19:40").timestamp()}, str(tmp_path))
    c2 = at.claim_run(d, ["福彩3D"], attempt=2, now=_dt("19:50"))
    assert c2 and c2["attempt"] == 2
    st = at.load_state(d, str(tmp_path))
    assert st["status"] == "running" and st["attempt"] == 2


def test_finish_run_records_counts_and_log(tmp_path, monkeypatch):
    monkeypatch.setattr(at, "get_state_dir", lambda: str(tmp_path))
    d = "2026-12-16"
    at.claim_run(d, ["福彩3D"], attempt=1, now=_dt("19:31"))
    out = at.finish_run(d, status="partial", success=1, skip=0, fail=2, note="超时")
    assert out["status"] == "partial" and out["fail"] == 2 and out["success"] == 1
    st = at.load_state(d, str(tmp_path))
    assert st["status"] == "partial" and st["note"] == "超时"
    assert "auto_today.log" in os.listdir(str(tmp_path))


class _RootStub:
    def __init__(self):
        self.afters = []

    def after(self, ms, fn):
        self.afters.append((ms, fn))


def _fake_app():
    from gui import main_window as mw
    app = mw.App.__new__(mw.App)
    app._lock = threading.Lock()
    app._auto_today_logged = set()
    app.root = _RootStub()
    app.logs = []
    app.log = lambda msg, level="INFO": app.logs.append((level, msg))
    app.starts = []
    app._start_today = lambda only_lots=None, auto_date=None: app.starts.append(
        (list(only_lots or []), auto_date))
    return app


def test_gui_tick_triggers_once_and_reschedules(tmp_path, monkeypatch):
    monkeypatch.setenv(at.ENV_STATE_DIR, str(tmp_path))
    from gui import main_window as mw
    monkeypatch.setattr(mw, "get_today_lots", lambda: ["福彩3D", "双色球"])
    monkeypatch.setattr(mw, "_load_preds_data", lambda: [])
    monkeypatch.setattr(at, "pid_alive", lambda pid: True)
    app = _fake_app()

    app._auto_today_tick(now=_dt("19:29"))
    assert app.starts == []
    assert app.root.afters and app.root.afters[-1][0] == 30000

    app._auto_today_tick(now=_dt("19:30"))
    assert app.starts == [(["福彩3D", "双色球"], "2026-12-16")]
    assert any("自动帮您点" in m for _, m in app.logs)
    assert at.load_state("2026-12-16", str(tmp_path))["status"] == "running"

    # 再次 tick：running 中不重复启动
    app._auto_today_tick(now=_dt("19:31"))
    assert len(app.starts) == 1

    at.finish_run("2026-12-16", status="done", success=2)
    app._auto_today_tick(now=_dt("19:32"))
    assert len(app.starts) == 1


def test_gui_tick_skips_when_covered_and_logs_once(tmp_path, monkeypatch):
    monkeypatch.setenv(at.ENV_STATE_DIR, str(tmp_path))
    from gui import main_window as mw
    monkeypatch.setattr(mw, "get_today_lots", lambda: ["福彩3D"])
    monkeypatch.setattr(mw, "_load_preds_data",
                        lambda: [{"lot": "福彩3D", "date": "2026-12-16 09:00"}])
    app = _fake_app()
    app._auto_today_tick(now=_dt("19:30"))
    app._auto_today_tick(now=_dt("19:31"))
    assert app.starts == []
    nice = [m for _, m in app.logs if "无需自动补点" in m]
    assert len(nice) == 1


def test_gui_tick_does_not_start_when_lock_busy(tmp_path, monkeypatch):
    monkeypatch.setenv(at.ENV_STATE_DIR, str(tmp_path))
    from gui import main_window as mw
    monkeypatch.setattr(mw, "get_today_lots", lambda: ["福彩3D"])
    monkeypatch.setattr(mw, "_load_preds_data", lambda: [])
    app = _fake_app()
    app._lock.acquire()
    try:
        app._auto_today_tick(now=_dt("19:30"))
        app._auto_today_tick(now=_dt("19:31"))
    finally:
        app._lock.release()
    assert app.starts == []
    assert at.load_state("2026-12-16", str(tmp_path)) is None
    warns = [m for lv, m in app.logs if lv == "WARNING" and "有任务在运行" in m]
    assert len(warns) == 1


def test_reclaim_lock_stale_cleared_fresh_blocks(tmp_path, monkeypatch):
    monkeypatch.setattr(at, "get_state_dir", lambda: str(tmp_path))
    d = "2026-12-16"
    now = _dt("19:50")
    at.save_state(d, {"date": d, "status": "failed", "pid": 1, "attempt": 1,
                      "finished_ts": _dt("19:40").timestamp()}, str(tmp_path))
    path = at.state_path(d, str(tmp_path))
    lock = path + ".lock"
    # 新鲜锁：拒绝重占
    open(lock, "w").close()
    assert at.claim_run(d, ["福彩3D"], attempt=2, now=now) is None
    # 陈旧锁（>60s）：自动清理并重占成功
    old = time.time() - at.RECLAIM_LOCK_STALE_SEC - 5
    os.utime(lock, (old, old))
    c = at.claim_run(d, ["福彩3D"], attempt=2, now=now)
    assert c and c["attempt"] == 2
    assert not os.path.exists(lock)


def test_cross_day_resets_and_corrupt_state_falls_back(tmp_path):
    d1, d2 = "2026-12-16", "2026-12-17"
    at.save_state(d1, {"date": d1, "status": "done", "attempt": 1}, str(tmp_path))
    # 当天完成不阻塞次日
    r = at.decide(_dt("19:30", date=d2), ["福彩3D"], lambda: [], state_dir=str(tmp_path))
    assert r["action"] == "trigger" and r["attempt"] == 1
    # 损坏状态文件：按无状态处理，不抛错
    with open(at.state_path(d2, str(tmp_path)), "w", encoding="utf-8") as f:
        f.write("{坏json")
    assert at.load_state(d2, str(tmp_path)) is None
    r = at.decide(_dt("19:30", date=d2), ["福彩3D"], lambda: [], state_dir=str(tmp_path))
    assert r["action"] == "trigger" and r["attempt"] == 1


def test_gui_wiring_source():
    src = open(os.path.join(ROOT, "gui", "main_window.py"), encoding="utf-8").read()
    assert "from utils import auto_today as _auto_today" in src
    assert "self.root.after(5000, self._auto_today_tick)" in src
    assert "def _auto_today_tick" in src
    assert "def _start_today" in src
    job = src[src.index("def _today_job"):src.index("def _detect_3d_type")]
    assert "only_lots=None, auto_date=None" in job
    assert "finish_run" in job
    assert "auto_today.claim_run" in src and "auto_today.decide" in src
