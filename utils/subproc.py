# -*- coding: utf-8 -*-
"""子进程启动的单一真源：Windows 下**绝不弹控制台黑窗**。

为什么要有这个文件（第三次踩同一个坑）
--------------------------------------------------
1. 2026-12-10 `utils/alert_hub.py` 用 `CREATE_NEW_CONSOLE` 发桌面通知，
   每条通知真弹一个黑色 PowerShell 窗口停 5~10 秒（JS-20261210-13，用户连拍三次截图）。
2. 2026-12-15 `core/infra/automation_mirror.py` 与 `core/infra/scheduler.py`
   从**无控制台的服务进程**里起子进程（`subprocess.run` 不带 creationflags），
   Windows 会给每个子进程新建一个可见控制台窗口 → 每跑一个定时任务就闪一个黑窗。
3. 更糟的是 `_state` 去重标记只存在内存里，服务一重启，当天所有已过点的任务全部
   「补跑」一遍，于是黑窗不是一个个来，而是**连环弹**。

规矩（写进代码而不是靠记性）
--------------------------------------------------
- 任何**没有人盯着看**的子进程（定时任务、后台同步、探活）都必须走 `run()` / `check_output()`；
- 只有"用户点了按钮、就该看到窗口"的场景（比如手动打开一个控制台程序）才用原生 subprocess；
- `CREATE_NO_WINDOW` 写死常量 0x08000000，不用 `getattr(subprocess, ...)` 兜底：
  兜底成 0 等于「不设标志位」，在 Windows 上照常新建可见窗口，这种"悄悄退化成弹窗"
  正是上面第 1 条的实际成因。
"""
import subprocess
import sys

# CREATE_NO_WINDOW = 0x08000000（Win32 CreateProcess 标志：不新建控制台窗口）
CREATE_NO_WINDOW = 0x08000000


def no_window_flag():
    """返回 creationflags 数值：Windows 用 CREATE_NO_WINDOW，其它平台 0。"""
    return CREATE_NO_WINDOW if sys.platform == "win32" else 0


def no_window_kwargs():
    """可直接 `**` 展开进 subprocess 调用的关键字参数。

    只在 Windows 上给 `creationflags`：POSIX 下传非 0 会抛 ValueError。
    """
    if sys.platform == "win32":
        return {"creationflags": CREATE_NO_WINDOW}
    return {}


def _merge(kwargs):
    """调用方显式传的 creationflags 优先，其次才是我们的隐藏窗口标志。"""
    merged = dict(no_window_kwargs())
    merged.update(kwargs)
    return merged


def run(cmd, **kwargs):
    """等于 subprocess.run()，但 Windows 下不弹黑窗。"""
    return subprocess.run(cmd, **_merge(kwargs))


def check_output(cmd, **kwargs):
    """等于 subprocess.check_output()，但 Windows 下不弹黑窗。"""
    return subprocess.check_output(cmd, **_merge(kwargs))


def popen(cmd, **kwargs):
    """等于 subprocess.Popen()，但 Windows 下不弹黑窗（长时间后台子进程用）。"""
    return subprocess.Popen(cmd, **_merge(kwargs))
