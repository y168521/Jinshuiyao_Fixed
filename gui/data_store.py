# -*- coding: utf-8 -*-
"""数据持久化工具（预测/参考池/设置的JSON读写）

从 main_window.py 拆出的纯数据操作函数，零 GUI 依赖。
调用方传入数据即可，GUI 层负责同步 self.xxx 状态。
"""

import logging
from config import PRED_CACHE, ENGINE_SET, REFERENCE_CACHE
from utils.safe_json import safe_load_json, safe_write_json
from utils.locks import preds_lock, file_write_lock

logger = logging.getLogger(__name__)


# ==================== 预测数据 ====================

def load_preds_data():
    """从 PRED_CACHE 加载预测数据（纯数据函数）

    Returns:
        list: 预测列表，失败返回空列表
    """
    try:
        data = safe_load_json(PRED_CACHE, default=[])
        return data if isinstance(data, list) else []
    except Exception:
        return []


def save_preds_data(preds):
    """保存预测数据到 PRED_CACHE（纯数据函数）

    JS-20261219-01：写盘前在锁内重读磁盘，合并「磁盘已有但本进程内存里没有」
    的记录（例如服务端自动补点新生成的条目），避免 GUI 旧内存把服务端新预测
    覆盖掉；再把合并结果同步回传入列表。用 preds_lock + 跨进程 file_write_lock
    串行化读改写，防止两个进程同时写。
    """
    try:
        with preds_lock, file_write_lock(PRED_CACHE):
            mem = list(preds or [])
            disk = safe_load_json(PRED_CACHE, default=[])
            merged = list(mem)
            if isinstance(disk, list):
                def _key(p):
                    return (str(p.get("lot") or ""), str(p.get("period") or ""),
                            str(p.get("nums") or ""), str(p.get("scheme") or ""),
                            str(p.get("type") or ""))
                pos = {}
                for i, p in enumerate(merged):
                    if isinstance(p, dict) and _key(p) not in pos:
                        pos[_key(p)] = i
                for p in disk:
                    if not isinstance(p, dict):
                        continue
                    k = _key(p)
                    if k not in pos:
                        pos[k] = len(merged)
                        merged.append(p)
                    else:
                        # JS-20261219-03：同键冲突时，服务端刚写回的「已复盘」
                        # 记录绝不能被 GUI 旧内存里的「未复盘」覆盖（实测会把
                        # 奖级/命中清空，永久丢一次复盘）。两边都复盘/未复盘
                        # 时仍以内存为准（用户刚操作的状态优先）。
                        i = pos[k]
                        cur = merged[i]
                        if p.get("reviewed") and not cur.get("reviewed"):
                            merged[i] = p
            safe_write_json(PRED_CACHE, merged)
            if isinstance(preds, list):
                preds[:] = merged
    except Exception as e:
        logger.error("保存预测失败: %s", e)


# ==================== 参考池（JS-20261203-55 已退役，勿再使用） ====================
# 选号档案已改用 predictions.json：自动生成、带开奖号与命中数。
# 下列函数仅为兼容历史调用保留，不再有新代码引用。

def load_reference_pool_data():
    """从 REFERENCE_CACHE 加载参考池（纯数据函数）

    Returns:
        list: 参考池列表，失败返回空列表
    """
    try:
        data = safe_load_json(REFERENCE_CACHE, default=[])
        return data if isinstance(data, list) else []
    except Exception:
        return []


def save_reference_pool_data(pool):
    """保存参考池到 REFERENCE_CACHE（纯数据函数）

    Args:
        pool: 参考池列表
    """
    try:
        safe_write_json(REFERENCE_CACHE, pool)
    except Exception as e:
        logger.error("保存参考池失败: %s", e)


def add_to_pool_data(pool, lot, period, nums, date_str=None):
    """添加条目到参考池（纯数据函数）

    Args:
        pool: 当前参考池列表
        lot: 彩种名称
        period: 期号
        nums: 号码字符串
        date_str: 日期字符串（可选）

    Returns:
        list: 更新后的参考池列表
    """
    import datetime
    entry = {
        "lot": lot,
        "period": period,
        "nums": nums,
        "date": date_str or datetime.datetime.now().strftime('%Y-%m-%d %H:%M'),
        "time": date_str or datetime.datetime.now().strftime('%Y-%m-%d %H:%M')
    }
    pool.append(entry)
    return pool


# ==================== 设置管理 ====================

def load_settings_data(engine_list):
    """从 ENGINE_SET 加载引擎设置（纯数据函数，不含tk变量同步）

    Args:
        engine_list: 引擎名称列表

    Returns:
        dict: 设置字典，包含引擎开关/预算/热号窗口等
    """
    try:
        settings = safe_load_json(ENGINE_SET, default={})
        return settings if isinstance(settings, dict) else {}
    except Exception:
        return {}


def save_settings_data(engine_states, engine_list, max_budget, hot_window, vote, debug_mode):
    """组装设置字典并保存到 ENGINE_SET（纯数据函数，不含tk变量读取）

    Args:
        engine_states: dict, 引擎名→布尔值
        engine_list: 引擎名称列表
        max_budget: 最大预算值
        hot_window: 热号窗口值
        vote: 是否投票
        debug_mode: 是否调试模式

    Returns:
        dict: 保存的设置字典
    """
    try:
        settings = {}
        for eng in engine_list:
            settings[eng] = engine_states.get(eng, False)
        settings["max_budget"] = max_budget
        settings["hot_window"] = hot_window
        settings["vote"] = vote
        settings["debug_mode"] = debug_mode
        safe_write_json(ENGINE_SET, settings)
        return settings
    except Exception as e:
        logger.error("保存设置失败: %s", e)
        return {}
