"""JS-20261203-24：开机补跑必须错峰，否则十几个任务同一秒起跑导致启动卡顿。

`register()` 里有跨重启补跑：距上次成功执行超过间隔就 `run_now=True`。
开机时很多每日任务都"过期"，会被全部设为立即首跑，而 first_delay 默认都取
同一个 60 秒 → 同一秒起跑。实测用户感知为"开机 32 个任务同跑、启动卡顿"。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))

import core.infra.scheduler_tasks as st  # noqa: E402


def test_catchup_first_delay_increases(monkeypatch):
    monkeypatch.setattr(st, "_due_for_catchup", lambda *a, **k: True)
    s = st.TaskScheduler()
    for i in range(5):
        s.register("t%d" % i, lambda: None, interval_minutes=60)
    delays = [s._tasks["t%d" % i]["first_delay"] for i in range(5)]
    assert delays[0] == st._FIRST_RUN_DELAY, "第一个补跑仍应在默认 60 秒起跑"
    assert delays == sorted(delays), "补跑延迟必须递增（错峰）"
    assert len(set(delays)) == len(delays), "每个补跑任务的延迟必须不同"


def test_explicit_first_delay_not_overridden(monkeypatch):
    """显式指定 first_delay 的（如 auto_review=420s）不许被错峰改写。"""
    monkeypatch.setattr(st, "_due_for_catchup", lambda *a, **k: True)
    s = st.TaskScheduler()
    s.register("review", lambda: None, interval_minutes=120, first_delay=420)
    assert s._tasks["review"]["first_delay"] == 420


def test_non_catchup_task_keeps_none(monkeypatch):
    """没到补跑条件、也没 run_now 的任务不应被赋予首跑延迟。"""
    monkeypatch.setattr(st, "_due_for_catchup", lambda *a, **k: False)
    s = st.TaskScheduler()
    s.register("daily", lambda: None, interval_minutes=1440)
    assert s._tasks["daily"]["first_delay"] is None


def test_heavy_tasks_are_mutually_exclusive(monkeypatch):
    """抓取与复盘不许同时跑：抢不到锁的这轮直接跳过（不排队堆积）。"""
    import threading
    s = st.TaskScheduler()
    started, release = threading.Event(), threading.Event()

    def slow_fetch():
        started.set()
        release.wait(3)
        return "fetch-ok"

    s.register("data_refresh", slow_fetch, interval_minutes=60)
    s.register("auto_review", lambda: "review-ok", interval_minutes=120)

    t = __import__("threading").Thread(target=s._execute_task, args=("data_refresh",))
    t.start()
    assert started.wait(3), "抓取任务应已开始"
    assert s._execute_task("auto_review") is None, "抓取在跑时，复盘本轮应跳过"
    release.set()
    t.join(5)
    # 抓取结束后，复盘应能正常执行
    assert s._execute_task("auto_review") == "review-ok"


def test_same_heavy_task_does_not_run_twice(monkeypatch):
    """JS-20261203-37：同名重任务不许并发跑两份。

    日志实证：开机自迭代自己 run_once 了一次 data_refresh，调度器 60 秒定时器
    又起一次 → 同一秒两份、源站请求翻倍，第二份白等 120 秒才超时。
    """
    import threading
    s = st.TaskScheduler()
    started, release = threading.Event(), threading.Event()
    calls = []

    def slow():
        calls.append(1)
        started.set()
        release.wait(3)
        return "ok"

    s.register("data_refresh", slow, interval_minutes=60)
    t = threading.Thread(target=s._execute_task, args=("data_refresh",))
    t.start()
    assert started.wait(3)

    assert s._execute_task("data_refresh") is None, "同名任务在跑时应直接跳过"
    assert len(calls) == 1, "同名任务不能并发执行两次"

    release.set()
    t.join(5)


def test_data_refresh_waits_instead_of_skipping(monkeypatch):
    """JS-20261203-35：抓取是数据源，抢不到锁要等，不能像复盘那样跳过。

    实测复盘只占 0.2 秒，抓取一跳过就要等 60 分钟，期间复盘全在旧数据上
    空转（日志"已复盘 0 / 未开奖跳过 86"）。
    """
    import threading
    s = st.TaskScheduler()
    holding = threading.Event()
    release = threading.Event()

    # 用一个无锁的"假复盘"先占住重任务锁
    def fake_review():
        holding.set()
        release.wait(3)
        return "held"

    s.register("auto_review", fake_review, interval_minutes=120)
    s.register("data_refresh", lambda: "fetch-ok", interval_minutes=60)

    t = threading.Thread(target=s._execute_task, args=("auto_review",))
    t.start()
    assert holding.wait(3)

    def _release_soon():
        release.set()
    threading.Timer(0.3, _release_soon).start()

    # 抓取应"等"到锁释放后成功执行，而不是返回 None
    assert s._execute_task("data_refresh") == "fetch-ok"
    t.join(5)
