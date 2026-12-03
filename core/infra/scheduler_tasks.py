# -*- coding: utf-8 -*-
"""
金水谣系统 - 通用定时任务调度器（TaskScheduler）

从 core/infra/scheduler.py 拆分（JS-20260810-10 架构整理）：
通用调度基类独立成模块，scheduler.py 重导出保持兼容。

基于 threading.Timer 的轻量级定时任务调度器，不引入额外依赖。
"""
import os
import sys
import time
import logging
import threading
from datetime import datetime

# 日志轮转工具（防止 JSONL 文件无限增长）
_proj_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _proj_root not in sys.path:
    sys.path.insert(0, _proj_root)
from utils.log_rotation import check_and_rotate

logger = logging.getLogger(__name__)

# ================================================================
# TaskScheduler - 通用定时任务调度器
# ================================================================

# run_now=True 任务的启动后首跑延迟（秒）：
# 避免开机瞬间所有"启动即补"任务 + 后台审查同时抢占 CPU/网络，
# 统一延后 60 秒错峰，同时保证"开机 1 分钟内即可自动补给"。
_FIRST_RUN_DELAY = 60
# JS-20261203-25：重任务互斥组——同一时刻只允许一个在跑（都吃磁盘/网络/CPU）
_HEAVY_MUTEX_TASKS = {"data_refresh", "auto_review"}
_HEAVY_LOCK = threading.Lock()
# JS-20261203-37：谁正在跑（同名任务并发没有意义，直接跳过）。
# 日志实证：开机自迭代自己 run_once 了一次 data_refresh，调度器 60 秒定时器
# 又起一次 → 同一秒两份、源站请求翻倍，第二份白等 120 秒才超时。
_HEAVY_STATE = {"running": None}
_HEAVY_STATE_LOCK = threading.Lock()

# JS-20260925-04：跨重启补跑 —— 长周期任务的 last_run 持久化。
# 背景（实测取证）：服务实际连续运行时间只有几小时（日志显示 09-24 04:42 启动、
# 08 点后中断，直到 09-25 05:41 才重启），而 kg_rebuild / data_maintenance /
# memory_decay / cross_link / kb_lint / vector_index_rebuild / health_backup /
# file_cleanup 全是 24 小时周期 —— 必须等满一个间隔才首跑的任务永远等不到，
# 于是 knowledge_graph.json 停在 2026-08-10 长达 46 天无人察觉（调度器每次都
# 正常打印「已注册任务 kg_rebuild」，看起来一切正常，实际一次都没跑过）。
# 修法：把各任务「上次成功执行时间」落盘，注册时若距上次已超过一个间隔就按
# run_now 处理（开机即补）。读写失败一律降级，绝不影响调度器本身。
_LASTRUN_FILE = os.path.join(_proj_root, "金水谣数据", "log", "scheduler_lastrun.json")
_LASTRUN_LOCK = threading.Lock()


def _load_lastrun():
    """读取持久化的各任务上次成功执行时间。读不到/损坏一律返回空 dict（降级）。"""
    try:
        if not os.path.isfile(_LASTRUN_FILE):
            return {}
        import json as _json
        with open(_LASTRUN_FILE, "r", encoding="utf-8") as f:
            data = _json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception as e:
        logger.warning("[调度器] last_run 持久化读取失败（降级为不补跑）: %s", e)
        return {}


def _persist_lastrun(name):
    """记录某任务本次**成功**执行时间（失败不记，留待下次补跑）。"""
    try:
        import json as _json
        with _LASTRUN_LOCK:
            data = _load_lastrun()
            data[name] = datetime.now().isoformat()
            try:
                from utils.safe_json import safe_write_json
                safe_write_json(_LASTRUN_FILE, data)
            except Exception:
                tmp = _LASTRUN_FILE + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    _json.dump(data, f, ensure_ascii=False, indent=2)
                os.replace(tmp, _LASTRUN_FILE)
    except Exception as e:
        logger.warning("[调度器] last_run 持久化写入失败（不影响任务本身）: %s", e)


def _due_for_catchup(name, interval_minutes):
    """距上次成功执行是否已超过一个间隔（决定本次开机是否补跑）。"""
    last = _load_lastrun().get(name)
    if not last:
        return True  # 从未成功执行过 → 必须补
    try:
        dt = datetime.fromisoformat(last)
        return (datetime.now() - dt).total_seconds() >= interval_minutes * 60
    except Exception:
        return True

class TaskScheduler:
    """基于 threading.Timer 的通用定时任务调度器

    使用 threading.Timer 实现循环调度，每次执行后重新创建 Timer。
    单个任务异常不会影响其他任务的执行。

    Usage:
        scheduler = TaskScheduler()
        scheduler.register("my_task", my_func, interval_minutes=10)
        scheduler.start()
        # ...
        scheduler.stop()
    """

    def __init__(self):
        """初始化调度器"""
        self._tasks = {}          # {name: task_info_dict}
        self._timers = {}         # {name: threading.Timer}
        self._lock = threading.Lock()
        self._started = False
        # JS-20261203-24：跨重启补跑的错峰计数（开机时十几个过期任务会同时补跑）
        self._catchup_stagger = 0
        logger.info("定时任务调度器已初始化")

    # ------------------------------------------------------------------
    # 任务注册/注销
    # ------------------------------------------------------------------

    def register(self, name, func, interval_minutes, enabled=True, run_now=False, first_delay=None):
        """注册定时任务

        Args:
            name: 任务名称（唯一标识）
            func: 要执行的函数（无参）
            interval_minutes: 执行间隔（分钟）
            enabled: 是否启用，默认 True
            run_now: 是否在调度器启动后立即首跑（默认延迟 _FIRST_RUN_DELAY 秒，
                后续循环仍按 interval_minutes）。用于"开机即补"型任务
                （自动复盘/数据抓取/探活），避免要等一个完整间隔才第一次执行。
            first_delay: 首跑延迟（秒），仅 run_now=True 时生效；
                覆盖默认 _FIRST_RUN_DELAY。用于依赖型任务错峰，
                如 auto_review 须等 data_refresh 完成后首跑。
        """
        # JS-20260925-04：跨重启补跑判定（必须放在加锁之前，
        # _due_for_catchup 内部会读盘，不要持锁做 IO）
        if enabled and _due_for_catchup(name, interval_minutes):
            if not run_now:
                logger.info("任务 '%s' 距上次成功执行已超过 %d 分钟 → 本次开机补跑", name, interval_minutes)
            run_now = True
            # JS-20261203-24：补跑必须错峰。开机时十几个"过期"任务会同时被设为立即
            # 首跑，而 first_delay 默认都取同一个 60 秒 → 同一秒起跑、启动明显卡顿
            # （实测"开机 32 个任务同跑"）。这里给每个补跑任务递增延迟：
            # 第 1 个 60s、第 2 个 72s、第 3 个 84s……重任务自然摊开。
            # data_refresh 是第一个注册的，仍拿 60s 先跑（它是其它任务的数据源）；
            # 显式指定了 first_delay 的（如 auto_review=420s）不受影响。
            if first_delay is None:
                first_delay = _FIRST_RUN_DELAY + self._catchup_stagger * 12
                self._catchup_stagger += 1

        with self._lock:
            if name in self._tasks:
                logger.warning("任务 '%s' 已存在，将更新配置", name)

            self._tasks[name] = {
                "func": func,
                "interval_minutes": interval_minutes,
                "enabled": enabled,
                "run_now": run_now,
                "first_delay": first_delay,
                "last_run": None,
                "next_run": None,
                "run_count": 0,
                "last_error": None,
            }
            logger.info(
                "已注册任务 '%s' (间隔: %d分钟, 启用: %s%s)",
                name, interval_minutes, enabled,
                ", 启动立即首跑" if run_now else "",
            )

            # 如果调度器已启动且任务启用，立即开始调度
            if self._started and enabled:
                self._schedule_task(name)

    def unregister(self, name):
        """注销任务

        停止该任务的定时器并从注册表中移除。

        Args:
            name: 任务名称
        """
        with self._lock:
            self._cancel_timer(name)
            if name in self._tasks:
                del self._tasks[name]
                logger.info("已注销任务 '%s'", name)
            else:
                logger.warning("尝试注销不存在的任务 '%s'", name)

    # ------------------------------------------------------------------
    # 启动/停止
    # ------------------------------------------------------------------

    def start(self):
        """启动所有已注册且已启用的任务

        run_now=True 的任务在启动后延迟 _FIRST_RUN_DELAY 秒优先首跑一次，
        之后循环按各自 interval_minutes 走。

        可重入：多次调用不会创建重复的定时器。
        """
        with self._lock:
            if self._started:
                logger.debug("调度器已在运行中，忽略重复启动")
                return

            self._started = True
            for name, task in self._tasks.items():
                if task["enabled"]:
                    if task.get("run_now"):
                        first_delay = task.get("first_delay") or _FIRST_RUN_DELAY
                    else:
                        first_delay = None
                    self._schedule_task(name, delay=first_delay)

            enabled_count = sum(1 for t in self._tasks.values() if t["enabled"])
            logger.info(
                "定时任务调度器已启动 (共 %d 个任务, 已启用 %d 个)",
                len(self._tasks), enabled_count,
            )

    def stop(self):
        """停止所有任务

        可重入：多次调用安全。
        """
        with self._lock:
            if not self._started:
                logger.debug("调度器未在运行中，忽略停止请求")
                return

            self._started = False
            for name in list(self._timers.keys()):
                self._cancel_timer(name)

            logger.info("定时任务调度器已停止")

    # ------------------------------------------------------------------
    # 手动触发
    # ------------------------------------------------------------------

    def run_once(self, name, wait=False, timeout=None):
        """手动触发某个任务执行一次

        Args:
            name: 任务名称
            wait: False(默认)=在独立线程异步执行并立即返回 True（旧行为）；
                  True=**同步等待**执行完毕，并回传任务函数的返回值。
            timeout: wait=True 时的最长等待秒数（None=不限）。
                     超时返回 None，但后台线程会继续跑完，不中断任务。

        Returns:
            wait=False → bool（是否成功触发）
            wait=True  → 任务函数返回值；任务不存在/执行异常/超时 → None

        为什么需要 wait（JS-20261002-20）：
            调用方若要在任务**做完之后**再读它写的数据（典型是开机自迭代：
            先复盘 → 再探测「感知→推理→决策」链路是否闭合），异步触发会
            让后续步骤读到任务完成前的旧状态，探测结果变成**恒真的假失配**
            ——这比没有探测更糟，因为常驻假警会让人习惯性忽略真异常。
        """
        with self._lock:
            task = self._tasks.get(name)
            if task is None:
                logger.warning("尝试执行不存在的任务 '%s'", name)
                return None if wait else False

        if wait:
            done = threading.Event()
            box = {}

            def _sync_run():
                try:
                    box["value"] = self._execute_task(name)
                finally:
                    done.set()

            t = threading.Thread(target=_sync_run, daemon=True)
            t.name = "scheduler_once_sync_{}".format(name)
            t.start()
            if not done.wait(timeout):
                logger.warning("[调度器] 任务 '%s' 同步等待超时(%ss)，"
                               "转为后台继续执行", name, timeout)
                return None
            return box.get("value")

        # 在独立线程中执行，避免阻塞调用方
        thread = threading.Thread(
            target=self._execute_task,
            args=(name,),
            daemon=True,
        )
        thread.name = "scheduler_once_{}".format(name)
        thread.start()
        return True

    # ------------------------------------------------------------------
    # 状态查询
    # ------------------------------------------------------------------

    def status(self):
        """返回所有任务的状态

        Returns:
            list[dict]: 每个任务的状态信息，包含:
              - name: 任务名称
              - enabled: 是否启用
              - interval_minutes: 执行间隔
              - last_run: 上次执行时间 (ISO 格式字符串或 None)
              - next_run: 下次执行时间 (ISO 格式字符串或 None)
              - run_count: 累计执行次数
              - last_error: 上次错误信息 (或 None)
              - last_result: 上次执行的产出（任务函数返回值，可能为 None）
        """
        with self._lock:
            result = []
            for name, task in self._tasks.items():
                result.append({
                    "name": name,
                    "enabled": task["enabled"],
                    "interval_minutes": task["interval_minutes"],
                    "last_run": task["last_run"],
                    "next_run": task["next_run"],
                    "run_count": task["run_count"],
                    "last_error": task["last_error"],
                    # JS-20261002-20：任务上一次执行的产出（如复盘条数），
                    # 便于外部确认"跑了"之外还能确认"跑出了什么"
                    "last_result": task.get("last_result"),
                })
            return result

    # ------------------------------------------------------------------
    # 内部实现
    # ------------------------------------------------------------------

    def _schedule_task(self, name, delay=None):
        """为指定任务创建并启动 Timer

        必须在持有 _lock 的情况下调用。

        Args:
            name: 任务名称
            delay: 首次延迟（秒）；None=用任务自身 interval_minutes
        """
        task = self._tasks.get(name)
        if task is None or not task["enabled"]:
            return

        # 取消已有的 Timer（防止重复）
        self._cancel_timer(name)

        interval_seconds = task["interval_minutes"] * 60
        if delay is None:
            delay = interval_seconds
        next_run = datetime.now().timestamp() + delay
        task["next_run"] = datetime.fromtimestamp(next_run).isoformat()

        timer = threading.Timer(
            delay,
            self._timer_callback,
            args=(name,),
        )
        timer.name = "scheduler_{}".format(name)
        timer.daemon = True
        self._timers[name] = timer
        timer.start()

    def _cancel_timer(self, name):
        """取消指定任务的 Timer

        必须在持有 _lock 的情况下调用（或由持有锁的方法调用）。

        Args:
            name: 任务名称
        """
        timer = self._timers.pop(name, None)
        if timer is not None:
            timer.cancel()

    def _timer_callback(self, name):
        """Timer 回调：执行任务并重新调度

        Args:
            name: 任务名称
        """
        # 执行任务（在 Timer 线程中）
        self._execute_task(name)

        # 重新调度（需要获取锁）
        with self._lock:
            if self._started:
                task = self._tasks.get(name)
                if task is not None and task["enabled"]:
                    self._schedule_task(name)

    def _execute_task(self, name):
        """执行单个任务（带异常隔离）

        Args:
            name: 任务名称
        """
        with self._lock:
            task = self._tasks.get(name)
            if task is None:
                return

        logger.info("[调度器] 开始执行任务: %s", name)
        t_start = time.time()
        _exec_success = False
        _exec_error = None
        result = None

        try:
            func = task["func"]
            # JS-20261203-25：数据抓取与自动复盘互斥。两个都是重任务、都读同一批
            # 数据文件，同时跑会互相拖慢（用户看到的"复盘和抓取撞车"）。
            # 抢不到锁的一律本轮跳过，下一轮再来——绝不排队等待，避免任务堆积。
            _heavy = name in _HEAVY_MUTEX_TASKS
            if _heavy:
                # JS-20261203-37：同名任务已在跑就直接跳过——重复抓取不会带来新数据，
                # 却会让源站请求翻倍、还要白等锁超时。
                with _HEAVY_STATE_LOCK:
                    if _HEAVY_STATE["running"] == name:
                        logger.info("[调度器] '%s' 已在执行中，本次跳过（不做重复劳动）", name)
                        return None
                got = _HEAVY_LOCK.acquire(blocking=False)
                if not got and name == "data_refresh":
                    # JS-20261203-35：数据抓取是数据源，且别人通常只占几百毫秒
                    # （复盘实测 0.2s）。抢不到就等一会儿重试——不能像复盘那样
                    # 直接跳过：一跳过就要等整整一个周期（60 分钟），期间所有
                    # 复盘都在旧数据上空转（日志"已复盘 0 / 未开奖跳过 86"）。
                    got = _HEAVY_LOCK.acquire(timeout=120)
                if not got:
                    logger.info("[调度器] '%s' 与另一重任务冲突，本轮跳过（下一轮再来）", name)
                    with self._lock:
                        task["last_error"] = "跳过：重任务互斥"
                    return None
                with _HEAVY_STATE_LOCK:
                    _HEAVY_STATE["running"] = name
                try:
                    result = func()
                finally:
                    with _HEAVY_STATE_LOCK:
                        _HEAVY_STATE["running"] = None
                    _HEAVY_LOCK.release()
            else:
                result = func()

            elapsed = time.time() - t_start
            _exec_success = True
            with self._lock:
                task["last_run"] = datetime.now().isoformat()
                task["run_count"] += 1
                task["last_error"] = None
                # JS-20261002-20：保留任务产出，供 run_once(wait=True) 与
                # status() 回传。此前 result 被丢弃，调用方拿不到任务结果
                # （如自动复盘的条数），只能靠日志猜。
                task["last_result"] = result
            # JS-20260925-04：仅在成功时落盘，失败留待下次补跑
            _persist_lastrun(name)

            logger.info(
                "[调度器] 任务 '%s' 执行完成 (耗时: %.1fs)", name, elapsed,
            )

        except Exception as e:
            elapsed = time.time() - t_start
            _exec_error = str(e)
            with self._lock:
                task["last_run"] = datetime.now().isoformat()
                task["run_count"] += 1
                task["last_error"] = str(e)

            logger.error(
                "[调度器] 任务 '%s' 执行异常 (耗时: %.1fs): %s",
                name, elapsed, e, exc_info=True,
            )

        # 写入 JSONL 执行日志（供前端可视化使用，写入失败不影响任务本身）
        try:
            import json as _json
            _log_dir = os.path.join(
                os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                "金水谣数据", "log",
            )
            os.makedirs(_log_dir, exist_ok=True)
            _log_path = os.path.join(_log_dir, "scheduler_exec.jsonl")
            check_and_rotate(_log_path, max_size_mb=5)
            _entry = {
                "timestamp": datetime.now().isoformat(),
                "name": name,
                "duration_ms": int(elapsed * 1000),
                "success": _exec_success,
                "error": _exec_error,
            }
            with open(_log_path, "a", encoding="utf-8") as _f:
                _f.write(_json.dumps(_entry, ensure_ascii=False) + "\n")
        except Exception as e:
            # 日志写入失败不影响任务执行，但必须留痕：任务执行日志写不进去时，
            # 「任务没跑」和「跑了但没记」在产物上完全一样，事后无法取证。
            logger.warning("[调度任务] 执行日志写入失败 %s: %s", name, e)

        # JS-20261002-20：回传任务产出（失败时为 None），
        # 让 run_once(wait=True) 的调用方能拿到真实结果而不是 bool。
        return result
