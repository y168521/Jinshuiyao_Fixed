# -*- coding: utf-8 -*-
"""路径解析工具 - 集中管理所有可配置路径"""
import os
import json

_CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "paths.json")

def _load_config():
    try:
        with open(_CONFIG_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return {}

def expand_env_path(path):
    """展开路径中的环境变量（%VAR% 和 $VAR 两种格式）"""
    return os.path.expandvars(os.path.expanduser(path))

def get_python_candidates():
    cfg = _load_config()
    candidates = []
    for item in cfg.get("python_candidates", []):
        if isinstance(item, dict):
            p = expand_env_path(item.get("path", ""))
        else:
            p = expand_env_path(item)
        if os.path.isfile(p):
            candidates.append(p)
    # 始终追加 PATH 搜索和当前解释器
    import shutil, sys
    found = shutil.which("python")
    if found:
        candidates.append(found)
    if sys.executable not in candidates:
        candidates.append(sys.executable)
    return candidates

def get_ffmpeg_candidates():
    cfg = _load_config()
    candidates = []
    for item in cfg.get("ffmpeg_candidates", []):
        if isinstance(item, dict):
            p = expand_env_path(item.get("path", ""))
        else:
            p = expand_env_path(item)
        candidates.append(p)
    candidates.append("ffmpeg")  # PATH fallback
    return candidates

def get_system_python():
    cfg = _load_config()
    for key in ("system_python", "system_python_fallback"):
        p = expand_env_path(cfg.get(key, ""))
        if p and os.path.isfile(p):
            return p
    # 兜底：上面写的专用路径都失效时，从 python_candidates 里挑第一个真实存在的。
    # 这样 paths.json 只要候选列表里有可用 Python（含环境变量覆盖、本机E盘venv），
    # check_env.py 等就不会退回根本不存在的 D:\python38。
    for p in get_python_candidates():
        if p and os.path.isfile(p) and p.lower().endswith("python.exe"):
            return p
    return None

def get_system_pythonw():
    cfg = _load_config()
    for key in ("system_pythonw", "system_pythonw_fallback"):
        p = expand_env_path(cfg.get(key, ""))
        if p and os.path.isfile(p):
            return p
    # 兜底：拿到 system_python 后推导同目录的 pythonw.exe（GUI 无控制台启动用）
    py = get_system_python()
    if py:
        sibling = os.path.join(os.path.dirname(py), "pythonw.exe")
        if os.path.isfile(sibling):
            return sibling
    return None


# ===== 本机运行时目录（JS-20261120 同步盘大文件整改）=====
# 【铁律】日志/缓存/备份/流水/索引等"运行产物"一律写本机，不进坚果云同步树。
# 坚果云只存代码 + 数据真源 → 换电脑重新下载即可完整跑起来。
# 与 venv(%LOCALAPPDATA%/Jinshuiyao/venv)、auto_backup 同一位置族，统一管理。
_LOCAL_APP = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~\\AppData\\Local")
LOCAL_RUNTIME_ROOT = os.path.join(_LOCAL_APP, "Jinshuiyao", "runtime")


def get_local_runtime_dir(subdir=""):
    """返回本机运行时子目录（不存在则创建）。subdir 如 'log'/'cache'/'backups'/'index'。"""
    path = os.path.join(LOCAL_RUNTIME_ROOT, subdir) if subdir else LOCAL_RUNTIME_ROOT
    os.makedirs(path, exist_ok=True)
    return path


def is_inside_sync_tree(path):
    """守卫：路径是否落在坚果云同步树内（含 Nutstore 字样）。供大文件写入前自检。"""
    return "nutstore" in str(path).replace("\\", "/").lower()


def assert_safe_runtime_path(path):
    """大文件写入前调用：在同步树里就拒绝，防止再犯。"""
    if is_inside_sync_tree(path):
        raise RuntimeError(
            "同步盘守卫拦截：运行产物禁止写入坚果云同步树 → " + str(path) +
            "；请使用 config.path_resolver.get_local_runtime_dir()"
        )
    return True
