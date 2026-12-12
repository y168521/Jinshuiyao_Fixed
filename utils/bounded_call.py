# -*- coding: utf-8 -*-
"""带硬超时的外部调用（第三方库内部没有 timeout 时的唯一可靠兜底）。

背景（JS-20261213-07）：
    akshare 内部用 requests 发请求但**不传 timeout**。断网、DNS 卡住、上游限流时，
    调用会一直挂着；基金/股票页面、`/api/backtest` 都在请求线程里同步调用它，
    于是"点一下卡十几分钟"，健康探针只能报「超时(疑似挂起/死锁)」。
    requests 自己的 timeout 管不到第三方库内部，能做的是把**整个调用**丢到后台线程，
    由调用方按秒数硬熔断；超时后放弃等待，线程是 daemon，进程退出不受影响。

为什么不用 ThreadPoolExecutor：
    它的工作线程在解释器退出时会被 atexit 钩子 join；如果某个 akshare 调用真的
    永久挂住，进程退不掉（关窗口卡死）。daemon 线程没有这个问题。

设计要点：
  · 超时/异常都返回 default（默认 None），调用方原本就有"拿不到就降级"的分支；
  · 一定留 WARNING：降级必须可查，不能变成新的静默吞异常；
  · 不强杀线程（Python 做不到干净地杀线程），只是不再等它。
"""
import logging
import threading

logger = logging.getLogger(__name__)

# 单次外部调用硬上限（秒）。正常净值/日线接口 1~3s；超过 8s 基本可判定网络异常。
DEFAULT_TIMEOUT = 8.0


def call(fn, *args, timeout=DEFAULT_TIMEOUT, default=None, label="external", **kwargs):
    """执行 fn(*args, **kwargs)，超过 timeout 秒返回 default。

    Args:
        fn: 要执行的可调用对象（通常是 akshare 的某个函数）
        timeout: 硬超时秒数
        default: 超时或异常时的返回值（默认 None，调用方按"无数据"降级）
        label: 日志里标识是哪个调用（如 "akshare.fund_nav:000001"）

    Returns:
        fn 的返回值；超时或抛异常时返回 default。
    """
    box = {}

    def _target():
        try:
            box["value"] = fn(*args, **kwargs)
        except Exception as e:  # 异常要带回主线程再决定怎么记，不能在线程里静默
            box["error"] = e

    worker = threading.Thread(target=_target, daemon=True,
                              name="bounded-call:%s" % label)
    worker.start()
    worker.join(timeout)
    if worker.is_alive():
        logger.warning("[硬超时] %s 超过 %.1fs 未返回，按无数据降级", label, timeout)
        return default
    if "error" in box:
        logger.warning("[外部调用失败] %s: %s", label, box["error"])
        return default
    return box.get("value")
