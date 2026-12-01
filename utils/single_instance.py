# -*- coding: utf-8 -*-
"""单实例保护：防止重复双击开出两个助手窗口（JS-20261201-05）。

背景（用户实证）：用户 08:50 开了两个窗口（两个 pythonw 进程），两个进程
都把日志写进同一个文件 → 每条日志出现两遍（"开始抓取"×2、"抓取成功"×2）；
而且两个窗口读写同一批数据，"关掉重开"时容易看错窗口 → 反复出现"改了没变化"。

设计铁律
--------
1. 只在本机运行目录放锁文件，不进同步树（遵循 JS-20261120 本机运行产物约定）。
2. 锁里记 PID；PID 已死 = 旧锁自动失效（崩溃/强关不留死锁）。
3. Windows 用 OpenProcess 探活（os.kill(pid,0) 在本机对 GUI 进程不可靠，实测）。
4. 逃生舱：环境变量 JINSHUIYAO_ALLOW_MULTI=1 时跳过保护（需要开两个的极端场景）。
5. 探测失败一律"放行"——宁可偶尔多开一个，也不能因为锁 BUG 让用户开不了程序。
"""
import os
import ctypes
from config.path_resolver import get_local_runtime_dir

LOCK_NAME = "app_instance.lock"
ALLOW_MULTI_ENV = "JINSHUIYAO_ALLOW_MULTI"


def _lock_path():
    return os.path.join(get_local_runtime_dir(), LOCK_NAME)


def _pid_alive(pid):
    """Windows 进程探活：OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION)。"""
    try:
        h = ctypes.windll.kernel32.OpenProcess(0x1000, False, int(pid))
        if not h:
            return False
        ctypes.windll.kernel32.CloseHandle(h)
        return True
    except Exception:
        return False


def acquire():
    """尝试获取单实例锁。

    Returns:
        (ok, reason): ok=True 表示可以启动；False 表示已有实例在跑。
    """
    if os.environ.get(ALLOW_MULTI_ENV) == "1":
        return True, "已设置 %s，跳过单实例保护" % ALLOW_MULTI_ENV
    try:
        path = _lock_path()   # 路径计算也可能异常（缺环境变量等），必须在 try 内
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as f:
                old = int((f.read() or "0").strip() or 0)
            if old and old != os.getpid() and _pid_alive(old):
                return False, "已有一个助手在运行（进程 %d）" % old
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(str(os.getpid()))
        return True, "锁已写入（进程 %d）" % os.getpid()
    except Exception as e:
        # 探测/写锁失败一律放行，绝不因为保护机制把用户挡在门外
        return True, "单实例检查异常，放行：%s" % e
