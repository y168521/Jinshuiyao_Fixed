# -*- coding: utf-8 -*-
"""金水谣系统 - 线程锁统一管理

所有全局线程锁集中在此模块定义，禁止在其他文件中重复创建。
其他模块通过 from utils.locks import json_lock, corr_lock, preds_lock 导入使用。
"""
import contextlib
import logging
import os
import threading
import time

logger = logging.getLogger(__name__)

# JSON数据文件读写锁（保护 lot_data/*.json 的并发写入）
json_lock = threading.Lock()

# 关联矩阵锁（保护 correlation_matrix.json 的读写）
corr_lock = threading.Lock()

# 预测记录锁（保护 predictions 列表的并发修改）
preds_lock = threading.Lock()

# 日志轮转锁（保护 JSONL 日志文件的轮转操作，防止并发重命名冲突）
log_rotate_lock = threading.Lock()

# 购票流水锁（保护 purchase_log.json 的并发读写，JS-20261012-20）
purchase_lock = threading.Lock()


@contextlib.contextmanager
def file_write_lock(path, timeout=10.0, stale_sec=60.0):
    """跨进程文件写锁（JS-20261219-01）：<path>.lock 独占创建，超时降级继续。

    threading.Lock 只能保护同进程线程；服务端调度任务与 GUI 是两个进程，
    同时写 predictions.json 时一方的新记录会被另一方旧内存覆盖。写盘前
    用本锁串行化（文件锁只覆盖毫秒级读改写）；万一持锁进程崩溃，锁文件
    超过 stale_sec 视为陈旧自动清掉。超时则降级继续（同进程 preds_lock 仍在），
    不让预测生成因锁异常彻底卡死。
    """
    lock_path = path + ".lock"
    deadline = time.time() + max(0.0, float(timeout))
    fd = None
    while True:
        try:
            os.makedirs(os.path.dirname(os.path.abspath(lock_path)), exist_ok=True)
            fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
            break
        except FileExistsError:
            try:
                if stale_sec and time.time() - os.path.getmtime(lock_path) > stale_sec:
                    os.remove(lock_path)
                    continue
            except OSError as e:
                logger.debug("[file_write_lock] 清理陈旧锁失败(忽略): %s", e)
            if time.time() >= deadline:
                logger.warning("[file_write_lock] 等锁超时，降级继续写: %s", lock_path)
                break
            time.sleep(0.05)
        except OSError as e:
            logger.warning("[file_write_lock] 建锁失败，降级继续写: %s (%s)", lock_path, e)
            break
    try:
        yield fd is not None
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError as e:
                logger.debug("[file_write_lock] 关闭锁文件句柄失败(忽略): %s", e)
            try:
                os.remove(lock_path)
            except OSError as e:
                logger.debug("[file_write_lock] 删除锁文件失败(忽略): %s", e)
