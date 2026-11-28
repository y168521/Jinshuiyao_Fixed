# -*- coding: utf-8 -*-
"""把 Python 字节码缓存(.pyc / __pycache__)赶出坚果云同步树。

【为什么要有这个】
  服务每重启一次、每跑一次测试，Python 就会在源码旁边生成一批 .pyc。
  这些是"运行产物"，按项目铁律只该待在本机，不该同步到坚果云占上传流量
  （JS-20261120 同步盘整改）。以前的做法是"发现一堆就清一堆"，属于补漏。

【怎么治本】
  Python 3.8+ 官方支持 sys.pycache_prefix：设了它，之后所有 import 生成的
  .pyc 都会写到指定目录（按原路径分层级），源码旁边一个都不留。
  这样"启动秒开"的缓存加速照旧，只是缓存搬到了本机 —— 用户完全无感。

【规矩】
  · 目录固定落 %LOCALAPPDATA%\\Jinshuiyao\\runtime\\pycache，和日志/venv 同族；
  · 可用环境变量 JINSHUIYAO_PYCACHE_DIR 覆盖（换电脑不用改代码）；
  · 若目标在同步树里（有人乱设环境变量），宁可不重定向也不往同步盘写；
  · 幂等：重复调用不会反复重建；任何异常都安静跳过，绝不拖垮启动。
"""
import os
import sys

_ENV_OVERRIDE = "JINSHUIYAO_PYCACHE_DIR"
_FOLDER = "pycache"
_installed = False


def default_dir():
    """本机缓存目录（不创建、不抛错，纯计算，方便测试与守卫）。"""
    override = os.environ.get(_ENV_OVERRIDE, "").strip()
    if override:
        return os.path.abspath(override)
    local_app = (os.environ.get("LOCALAPPDATA")
                 or os.path.expanduser("~\\AppData\\Local"))
    return os.path.join(local_app, "Jinshuiyao", "runtime", _FOLDER)


def is_sync_path(path):
    """和 config.path_resolver 同一口径：路径带 nutstore 就是同步树。"""
    return "nutstore" in str(path).replace("\\", "/").lower()


def install():
    """在进程最早期调用一次。返回最终生效的缓存目录；被安全闸拦下返回 None。"""
    global _installed
    if _installed and sys.pycache_prefix:
        return sys.pycache_prefix
    try:
        target = default_dir()
        if is_sync_path(target):
            # 有人把缓存目录指到了同步盘 —— 宁可不加速，也绝不制造流量
            return None
        os.makedirs(target, exist_ok=True)
        sys.pycache_prefix = target
        _installed = True
        return target
    except OSError:
        # 目录建不出来（权限/磁盘）就维持默认，不能因为缓存问题挡住服务启动
        return None


if __name__ == "__main__":
    print("字节码缓存目录:", install())
