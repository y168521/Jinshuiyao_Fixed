# -*- coding: utf-8 -*-
"""
金水谣系统 - 定时任务调度器

基于 threading.Timer 的轻量级定时任务调度器，不引入额外依赖。
支持运行时动态注册/注销/启停，单例模式，可重入。

类:
  - TaskScheduler: 通用定时任务调度基类
  - JinshuiyaoScheduler: 金水谣专用调度器，预注册6项默认定时任务

模块级函数:
  - get_scheduler(): 获取全局金水谣调度器单例
  - start_background_scheduler(): 启动后台调度器（供 main.py 调用）
"""

import os
import sys
import glob
import time
import logging
import threading
from datetime import datetime

# 日志轮转工具（防止 JSONL 文件无限增长）
_proj_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _proj_root not in sys.path:
    sys.path.insert(0, _proj_root)
from utils.log_rotation import check_and_rotate

# JS-20261215-09：服务进程没有控制台，子进程必须带 CREATE_NO_WINDOW，否则每跑一个
# 定时任务就弹一个黑色控制台窗口（单一真源 utils/subproc.py）。
from utils.subproc import run as _run_hidden, check_output as _check_output_hidden

logger = logging.getLogger(__name__)

from .scheduler_tasks import TaskScheduler
# JS-20260925-06：档案清理唯一真源，禁止各写一份 [-N:] 截断
from .archive_guard import (
    trim_archive as _guard_trim_archive,
    extract_record_ts as _guard_extract_ts,
)
  # 拆分自本文件(J S-20260810-10), 重导出保持 import 兼容

# P2-2: PRED_CACHE 进程内短 TTL 缓存，避免同周期多任务重复整文件 reload
_PRED_CACHE_TTL = 30  # 秒

# JS-20260925-06：预测档案（金水谣数据/predictions.json）
# 语义是「历史复盘档案」（含 actual/prize_tier/prize_status），
# 不是缓存，禁止按条数硬截。
PRED_ARCHIVE_KEEP_DAYS = 1095        # 按时间保留：3 年
PRED_ARCHIVE_MAX_RECORDS = 50000    # 条数兜底上限（防文件无限膨胀；当前量级远低于此）
# 骤降守卫比例不在此定义：单一真源在 core.infra.archive_guard.ARCHIVE_SHRINK_GUARD_RATIO，
# 两处各写一个数字迟早会漂移（已跑过这个坑）。

_pred_cache_cache = {"data": None, "ts": 0.0}


def _pred_record_ts(item):
    """委托 core.infra.archive_guard.extract_record_ts（单一真源）。"""
    return _guard_extract_ts(item)


def _trim_pred_archive(records, keep_days=PRED_ARCHIVE_KEEP_DAYS,
                       max_records=PRED_ARCHIVE_MAX_RECORDS, now=None):
    """按时间保留预测档案并防骤降，委托 core.infra.archive_guard.trim_archive。
    
    返回 (kept, before, after, blocked)；blocked=True 时调用方必须放弃写入。
    """
    return _guard_trim_archive(records, keep_days=keep_days,
                               max_records=max_records, now=now,
                               label="预测档案")


def _load_pred_cache_cached():
    """带 TTL 的 PRED_CACHE 读取：30 秒内复用已解析结果，减少磁盘 IO。"""
    now = time.time()
    if _pred_cache_cache["data"] is not None and (now - _pred_cache_cache["ts"]) < _PRED_CACHE_TTL:
        return _pred_cache_cache["data"]
    from utils.safe_json import safe_load_json
    from config import PRED_CACHE
    data = safe_load_json(PRED_CACHE, default={})
    _pred_cache_cache["data"] = data
    _pred_cache_cache["ts"] = now
    return data



# ================================================================
# JinshuiyaoScheduler - 金水谣专用调度器
# ================================================================

class JinshuiyaoScheduler(TaskScheduler):
    """金水谣系统专用调度器

    继承 TaskScheduler，在初始化时自动注册6项金水谣默认定时任务：

    1. data_refresh     - 数据刷新（每 60 分钟）
    2. auto_review      - 自动复盘（每 120 分钟）
    3. knowledge_extract - 知识提取（每次复盘后触发）
    4. data_maintenance  - 数据维护（每 24 小时）
    5. health_backup     - 健康备份（每 24 小时）
    6. file_cleanup      - 文件清理（每 24 小时）

    每个任务的 func 实际调用对应子系统的方法，
    任何任务失败不影响其他任务。
    """

    def __init__(self):
        """创建金水谣调度器并注册所有默认定时任务"""
        super().__init__()
        self._register_default_tasks()

    def start(self):
        """启动调度器，并额外拉起经验收集箱文件监听线程（B：近实时同步）。

        先启动基类定时任务，再启动监听线程；任一失败都不影响其余。
        """
        super().start()
        try:
            from core.infra.auto_knowledge import start_experience_box_watcher
            start_experience_box_watcher(interval=15)
        except Exception as e:
            logger.warning("[经验监听] 启动失败（不影响其余定时任务）: %s", e)
        # 拉起 AI 决策监听线程（Layer A+B：让每个 AI 的"为什么改"都能被后续 AI 搜到）
        try:
            from core.infra.auto_knowledge import start_ai_decisions_watcher
            start_ai_decisions_watcher(interval=15)
        except Exception as e:
            logger.warning("[AI决策监听] 启动失败（不影响其余定时任务）: %s", e)

    # 数据表驱动（债务-215：原 193 行逐块注册 → 表+循环）
    # (name, method, interval_key, run_now, first_delay)
    # data_refresh/auto_review 开机会补跑（run_now），auto_review 延迟 420s 等数据抓取完成错峰
    _TASKS_ALWAYS = [
        ("data_refresh", "_task_data_refresh", "data_refresh", True, None),
        ("auto_review", "_task_auto_review", "auto_review", True, 420),
        ("knowledge_extract", "_task_knowledge_extract", "knowledge_extract", False, None),
        ("data_maintenance", "_task_data_maintenance", "data_maintenance", False, None),
        ("health_backup", "_task_health_backup", "health_backup", False, None),
        ("file_cleanup", "_task_file_cleanup", "file_cleanup", False, None),
        ("memory_decay", "_task_memory_decay", "memory_decay", False, None),
        ("cross_link", "_task_cross_link", "cross_link", False, None),
        ("kg_rebuild", "_task_kg_rebuild", "kg_rebuild", False, None),
        ("kb_lint", "_task_kb_lint", "kb_lint", False, None),
        ("vector_index_rebuild", "_task_vector_index_rebuild", "vector_index_rebuild", False, None),
        # JS-20261203-45：前瞻巡检每天自动跑一次，别等用户撞上问题。
        ("proactive_audit", "_task_proactive_audit", "proactive_audit", False, None),
        # JS-20261203-55：每日分析（归因/台账/奖池），让研究工具不再当孤儿。
        ("daily_analysis", "_task_daily_analysis", "daily_analysis", False, None),
        # JS-20261205-27：留痕缺口事后审计——外部 AI 不受项目约束，
        # pre-commit 只看暂存区、不 commit / SKIP / --no-verify 三条路都绕过。
        # 每天查一次历史，发现"改了代码没写留痕"就告警（只告警，不阻断）。
        ("trail_gap_audit", "_task_trail_gap_audit", "trail_gap_audit", False, None),
        # JS-20261219-01：服务端也跑自动补点，不再只靠 GUI 窗口开着时每 30 秒 tick
        # （2026-12-18 19:30 服务在跑但 GUI 没开 → 当天没有任何今日预测）。
        ("auto_today", "_task_auto_today", "auto_today", False, None),
    ]
    # 条件任务（config/scheduler.json 对应 key >0 才注册）
    _TASKS_CONDITIONAL = ["ai_code_review", "free_model_sync", "free_model_health"]
    # 兜底任务（注册失败不影响其余任务，间隔固定）
    _TASKS_SAFE = [
        ("proactive_reminder", "_task_proactive_reminder", 30),
        ("brain_daily", "_task_brain_daily", 1440),
    ]

    def _register_default_tasks(self):
        """注册金水谣系统的16项默认定时任务（11 无条件 + 3 条件开关 + 2 兜底注册；间隔可从 config/scheduler.json 覆盖；实际注册数随条件开关浮动，以 register() 调用为准）"""
        # 加载用户自定义间隔配置（可选）
        _defaults = {
            "data_refresh": 60,
            "auto_review": 120,
            "knowledge_extract": 120,
            "data_maintenance": 24 * 60,
            "health_backup": 24 * 60,
            "file_cleanup": 24 * 60,
            # 知识维护自动化（N1/N3）：每日/每月自动跑，免去手动
            "memory_decay": 24 * 60,   # 记忆衰减：每24小时
            "cross_link": 24 * 60,     # 双库自动发现链接：每24小时
            "kg_rebuild": 24 * 60,     # 知识图谱重建：每24小时
            "kb_lint": 24 * 60,        # 知识体检(Lint)：每日触发，但仅每月1号真正执行
            "vector_index_rebuild": 24 * 60,  # 向量索引重建(P3-4)：每24小时主动重建离线VSM索引，与 mtime 失效机制互补
            "ai_code_review": 24 * 60,  # AI代码语义审查(免费模型优先)：每日1次，0=禁用
            # JS-20261203-45：前瞻巡检每日一次（六项检查，HIGH 级写告警日志）
            "proactive_audit": 24 * 60,
            # JS-20261203-55：每日分析（归因/策略台账/奖池时机），每日一次
            "daily_analysis": 24 * 60,
            # JS-20261205-27：留痕缺口审计，每日一次（只告警不阻断）
            "trail_gap_audit": 24 * 60,
            # JS-20261219-01：服务端自动补点今日预测（19:30~21:00 窗口内检查，每 5 分钟）
            "auto_today": 5,
            # 免费模型自动化（W63补38）：配置自动更新+健康自动探活，零手动
            # JS-20261215-21：调度器侧关掉 free_model_sync——同一脚本已由
            # automation_mirror.mirror_free_model_sync（daily@04:10 --auto）每日跑；
            # 两套调度同一天各跑一遍是纯重复浪费（今天实测 07:05 与 09:17 各跑一次）。
            "free_model_sync": 0,         # 0=禁用（由 automation_mirror 04:10 统一负责）
            "free_model_health": 120,     # 免费模型健康探活：每2小时，0=禁用
        }
        try:
            import json as _json
            _cfg_path = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                                     "config", "scheduler.json")
            if os.path.isfile(_cfg_path):
                with open(_cfg_path, "r", encoding="utf-8") as _f:
                    _user_cfg = _json.load(_f)
                _defaults.update({k: v for k, v in _user_cfg.items() if isinstance(v, (int, float))})
        except Exception as e:
            # 配置文件不存在或格式错误时用默认值——但必须留痕，否则
            # 「配置没读进来」和「配置本来就是默认值」在日志上无法区分。
            logger.warning("[调度器] 读取 config/scheduler.json 失败(用默认值): %s", e)

        # 1. 无条件任务（数据驱动注册）
        for _name, _meth, _key, _run_now, _first_delay in self._TASKS_ALWAYS:
            self.register(
                name=_name,
                func=getattr(self, _meth),
                interval_minutes=_defaults[_key],
                enabled=True,
                run_now=_run_now,
                first_delay=_first_delay,
            )

        # 2. 条件任务（对应配置 key >0 才注册，0=禁用）
        for _name in self._TASKS_CONDITIONAL:
            if _defaults.get(_name, 0) > 0:
                self.register(
                    name=_name,
                    func=getattr(self, "_task_" + _name),
                    interval_minutes=_defaults[_name],
                    enabled=True,
                )

        # 3. 自动化镜像：把原 WorkBuddy 平台自动化（仅计时触发器）平移进金水谣调度器，
        #    用 sys.executable 调同一批本地 scripts/*.py → 免 WorkBuddy 积分（详见 core/infra/automation_mirror.py）。
        #    任何失败仅告警，不影响上述原生任务（地：隔离）。
        try:
            from core.infra.automation_mirror import register_mirrors
            register_mirrors(self)
        except Exception as e:
            logger.warning("[自动化镜像] 注册失败（不影响其余定时任务）: %s", e)

        # 4. 兜底任务（间隔固定，注册失败静默跳过，不影响其余任务）
        for _name, _meth, _interval in self._TASKS_SAFE:
            try:
                self.register(
                    name=_name,
                    func=getattr(self, _meth),
                    interval_minutes=_interval,
                    enabled=True,
                )
            except Exception as e:
                logger.warning("[%s] 注册失败（不影响其余定时任务）: %s", _name, e)

    @staticmethod
    def _task_data_refresh():
        """数据刷新任务 - 抓取最新彩票/股票/足彩数据

        依次调用:
          1. Fetcher 抓取各彩种最新数据
          2. StockFetcher 更新股票缓存
          3. 足彩数据更新
        """
        logger.info("[数据刷新] 开始刷新全部数据源...")

        # 1) 彩票数据刷新
        try:
            from fetchers.fetcher import get_fetcher
            from config import LOT_ALL
            fetcher = get_fetcher()
            for lot in LOT_ALL:
                try:
                    success, data = fetcher.fetch(lot)
                    if success and data:
                        # JS-20261205-17：区分"真拿到新数据"与"回退本地缓存"。
                        # 后者 success=True 但 last_fetch_stale=True，说明线上源全挂了，
                        # 此前被当成"获取到数据"静默通过，导致停更无人知。
                        if getattr(fetcher, "last_fetch_stale", False):
                            logger.warning(
                                "[数据刷新] %s: 线上源全部失效，回退本地缓存（数据可能是旧的！）",
                                lot)
                        else:
                            logger.info("[数据刷新] %s: 获取到 %d 条数据", lot, len(data))
                    else:
                        # 从 debug 提升为 warning：抓取失败必须能在日志里看到，
                        # 不能因为日志级别是 INFO 就静默（这是停更 24h 未被发现的直接原因）。
                        logger.warning("[数据刷新] %s: 未取到数据，原因=%s",
                                       lot, getattr(fetcher, "last_error", "") or "未知")
                except Exception as e:
                    logger.warning("[数据刷新] %s 抓取失败: %s", lot, e)
        except Exception as e:
            logger.error("[数据刷新] 彩票数据刷新异常: %s", e)

        # 2) 股票数据刷新
        try:
            from domains.stock.fetcher import StockFetcher
            stock_fetcher = StockFetcher()
            for sym in ["sh000001", "sz399001", "sh000300"]:
                try:
                    df = stock_fetcher.get_history(sym)
                    if df is not None and not df.empty:
                        logger.info("[数据刷新] 股票 %s: 获取到 %d 条K线", sym, len(df))
                except Exception as e:
                    logger.warning("[数据刷新] 股票 %s 抓取失败: %s", sym, e)
        except Exception as e:
            logger.error("[数据刷新] 股票数据刷新异常: %s", e)

        # 3) 足彩数据刷新（体彩官方竞彩 API 主源 + 500.com 兜底，真实赛事）
        try:
            from domains.football.fetcher import fetch_matches
            try:
                matches = fetch_matches(force_refresh=True)
                if matches:
                    logger.info("[数据刷新] 足彩: 获取到 %d 场真实赛事", len(matches))
            except Exception as e:
                logger.warning("[数据刷新] 足彩真实赛事抓取失败: %s", e)
        except Exception as e:
            logger.error("[数据刷新] 足彩模块加载失败: %s", e)

        logger.info("[数据刷新] 数据刷新完成")

    @staticmethod
    def _task_auto_today():
        """服务端自动补点今日预测（JS-20261219-01）。

        与 GUI `_auto_today_tick` 共用 utils/auto_today 的当日状态/O_EXCL 占位：
        19:30~21:00 缺今日彩种时直接生成并写 predictions.json，谁先抢到谁跑，
        不再依赖 GUI 窗口是否打开。
        """
        try:
            from utils.today_predict import run_auto_today_task
            res = run_auto_today_task()
            if res.get("action") == "trigger":
                logger.info("[自动今日预测] 服务端完成：成功%d 跳过%d 失败%d",
                            res.get("success", 0), res.get("skip", 0),
                            res.get("fail", 0))
            return res
        except Exception as e:
            logger.warning("[自动今日预测] 服务端任务异常: %s", e)
            return {"action": "error", "error": str(e)}

    @staticmethod
    def _task_auto_review():
        """自动复盘任务 - 对已开奖的预测自动复盘并喂给智能大脑

        与 GUI 手动复盘同口径（main_window._review_job）：
        - 只复盘"数据文件里已有开奖号码"的记录（未开奖/数据缺失的跳过，等下轮）
        - 命中数按彩种分别计算（福彩3D/排列三 多重集、快乐8 集合、其余红+蓝）
        - 写回 actual/reviewed/hits/hit_type/coverage/draw_date 到 predictions.json
          （JS-20260924-32：统一走 utils.review_writeback.stamp_review 单一真源，
           此前手写字段漏了 actual，导致自动复盘的记录查不到开奖号）
        - 分组喂给 SmartBrain.learn_from_review 学习

        Returns:
            dict: {"reviews": 本次复盘条数, "skipped": 未开奖跳过条数,
                   "reason"/"error": 可选说明}

                JS-20261002-20：此前本函数**无任何带值 return**，调用方（开机
                自迭代编排）永远拿不到复盘条数，只能硬编码 -1 哨兵占位，日志
                打出「复盘-1条」这种误导性数字。现统一返回真实条数。
        """
        logger.info("[自动复盘] 开始自动复盘...")

        try:
            from config import PRED_CACHE
            from utils.safe_json import safe_write_json, safe_load_json
            from utils.locks import preds_lock
            from models.lottery_data import Data
            from utils.number_utils import clean_nums, count_match, parse_reds
            from utils.review_writeback import stamp_review, determine_hit_type

            preds_data = _load_pred_cache_cached()
            if not isinstance(preds_data, list) or not preds_data:
                logger.info("[自动复盘] 无预测数据，跳过复盘")
                return {"reviews": 0, "skipped": 0, "holiday_skipped": 0, "reason": "无预测数据"}

            unreviewed = [p for p in preds_data if isinstance(p, dict) and not p.get("reviewed")]
            if not unreviewed:
                logger.info("[自动复盘] 无待复盘记录")
                return {"reviews": 0, "skipped": 0, "holiday_skipped": 0, "reason": "无待复盘记录"}

            logger.info("[自动复盘] 发现 %d 条待复盘记录", len(unreviewed))

            reviewed_now = []
            skip_no_draw = 0
            # JS-20261002-21：休市感知。国庆/春节停售期间本来就没有开奖，
            # 复盘必然跳过——但此前日志只笼统写「未开奖跳过」，人和 AI 都
            # 据此误判成「数据源断了/抓取挂了」，白白往错误方向排查一圈。
            # 现在把「休市」单独计数并写进日志，让跳过原因自解释。
            skip_holiday = 0
            market_closed_msg = None
            try:
                from utils.market_calendar import current_holiday
                _holiday = current_holiday()
                if _holiday is not None:
                    market_closed_msg = "%s（%s~%s，预计 %s 恢复）" % (
                        _holiday.get("name", "休市"),
                        _holiday.get("start"), _holiday.get("end"),
                        _holiday.get("resume_date") or "待公告")
            except Exception as e:  # 日历不可用不影响复盘主流程
                # 降级可以，静默不行：休市跳过原因写不进日志，事后就分不清
                # 「真的没休市」和「日历模块挂了」（JS-20261012-06）。
                logger.warning("[调度器] 读取休市日历失败(不影响复盘主流程): %s", e)

            for pred in unreviewed:
                lot = pred.get("lot", "")
                per = pred.get("period")
                if not Data.has_period(lot, per):
                    if market_closed_msg:
                        skip_holiday += 1
                    else:
                        skip_no_draw += 1
                    continue
                act, dt = Data.result(lot, per)
                if not act:
                    if market_closed_msg:
                        skip_holiday += 1
                    else:
                        skip_no_draw += 1
                    continue

                pn = clean_nums(pred.get("nums", ""))
                ac = clean_nums(act)
                # JS-20261211-04：命中数统一走 count_match（前端区/多重集/按位），
                # 不再在这里手写“集合交集 + 蓝球后区加成”。旧写法与 GUI/domains
                # 三套口径打架：3D 组三被去重少算、七星彩按集合算随机也必中、
                # 双色球蓝球单独命中还会让 hits 超过红球个数。
                hits, _ = count_match(lot, pn, ac)

                # JS-20261219-01：与 GUI 复盘共用 determine_hit_type 单一真源，
                # 按投注类型 + 整数归一比较（修「347 对 03,04,07」误标未中）。
                hit_type = determine_hit_type(lot, pred.get("type", ""), pn, ac, hits)
                # 覆盖度按主区（前区）开奖号个数算，与 hits 同口径。
                act_num_count = len(parse_reds(ac.split("+")[0]))
                # JS-20260924-32：回写统一走单一真源。此前此处手写 5 个字段却漏了
                # actual（开奖号）→ 自动复盘每天新增约 30 条「已复盘但查不到开奖号、
                # 事后无法重算」的记录。同类项在 gui/main_window.py 同样存在。
                stamp_review(pred, actual=act, draw_date=(dt if dt else ""),
                             hits=hits, hit_type=hit_type,
                             coverage=(round(hits / act_num_count, 3) if act_num_count else 0))
                reviewed_now.append(pred)

            if reviewed_now:
                from utils.locks import file_write_lock
                with preds_lock, file_write_lock(PRED_CACHE):
                    # JS-20261219-01：锁内重读磁盘，按去重键合并：本进程已复盘/修改的
                    # 记录优先写入，磁盘里其他进程（服务端自动补点/复盘/GUI）新增的
                    # 记录原样保留，不能用旧内存整体覆盖。
                    latest = safe_load_json(PRED_CACHE, default=[])
                    latest = latest if isinstance(latest, list) else []

                    def _pkey(p):
                        return (str(p.get("lot") or ""), str(p.get("period") or ""),
                                str(p.get("nums") or ""), str(p.get("scheme") or ""),
                                str(p.get("type") or ""), str(p.get("date") or ""))
                    mine = {_pkey(p): p for p in preds_data if isinstance(p, dict)}
                    merged = []
                    seen = set()
                    for p in latest:
                        if not isinstance(p, dict):
                            merged.append(p)
                            continue
                        k = _pkey(p)
                        if k in mine:
                            merged.append(mine[k])
                            seen.add(k)
                        else:
                            merged.append(p)
                            seen.add(k)
                    for p in preds_data:
                        if isinstance(p, dict):
                            k = _pkey(p)
                            if k not in seen:
                                merged.append(p)
                                seen.add(k)
                    safe_write_json(PRED_CACHE, merged)
                _pred_cache_cache["ts"] = 0.0  # 使 TTL 缓存失效
                logger.info("[自动复盘] 已复盘 %d 条并写回缓存文件", len(reviewed_now))

            # 智能大脑学习（按彩种分组，只学本次新复盘的最新一期）
            try:
                from engines.smart_brain import SmartBrain, main_zone_digits
                brain = SmartBrain()
                reviewed_lots = {p.get("lot", "") for p in reviewed_now}
                for lot_name in sorted(reviewed_lots):
                    lot_preds = [p for p in reviewed_now if p.get("lot") == lot_name]
                    if not lot_preds:
                        continue
                    latest_per = max(p.get("period", 0) for p in lot_preds)
                    if Data.has_period(lot_name, latest_per):
                        act_data, _ = Data.result(lot_name, latest_per)
                        if act_data:
                            # JS-20261208-11：只学主区（副区小号不得算主区命中）
                            act_nums = main_zone_digits(lot_name, act_data)
                            brain.learn_from_review(lot_name, lot_preds, act_nums)
                logger.info("[自动复盘] 智能大脑学习完成")
                # 策略卡提炼: 复盘统计 → 引擎挂钩知识卡（幂等, 失败降级不影响复盘）
                try:
                    from engines.strategy_cards import refresh_strategy_cards
                    refresh_strategy_cards()
                except Exception as e:
                    logger.warning("[自动复盘] 策略卡提炼失败(降级跳过): %s", e)

                # 策略修正器复盘后学习（JS-20261002-18）：
                # update_after_review 此前全仓 0 调用点 → 换血/组六对冲永久失效。
                # 统一委托 engines.risk_controller.learn_from_review（单一入口）。
                try:
                    from engines.risk_controller import learn_from_review as _rc_learn
                    for lot_name in sorted(reviewed_lots):
                        lp = [p for p in reviewed_now if p.get("lot") == lot_name]
                        if not lp:
                            continue
                        latest_p = max(lp, key=lambda p: p.get("period", 0))
                        if Data.has_period(lot_name, latest_p.get("period", 0)):
                            _ad, _ = Data.result(lot_name, latest_p.get("period", 0))
                            if _ad:
                                _rc_learn(lot_name, latest_p.get("nums", ""),
                                          clean_nums(_ad), latest_p.get("hits", 0))
                except Exception as e:
                    logger.warning("[自动复盘] 策略修正器学习失败(降级跳过): %s", e)

                # 自迭代闭环守卫：学习后刷新内存历史 + 链路失配探测。
                # 修复「学了但决策还在用旧状态」的静默停摆：
                # 复盘回写与大脑学习分处不同阶段，任一环节没跟上系统就会
                # 拿着旧状态继续出预测，日志却一切正常。此处把失配显式暴露。
                try:
                    brain.refresh_history()
                    # JS-20261203-09：catch_up_learning 写了却从没被任何定时任务调用，
                    # 于是「学习滞后」一路涨（实测 42）、每次开机都报「空转风险=True」，
                    # 用户看着像大脑停摆。这里补上接线：滞后>0 就消化掉（幂等，0 直接返回）。
                    _catch = brain.catch_up_learning()
                    if _catch.get("learned"):
                        logger.info("[自动复盘] 欠账补学：消化 %s 条（学习滞后 → 0）",
                                    _catch["learned"])
                    from engines.self_iteration import probe_linkage
                    st = probe_linkage(brain)
                    logger.info("[自动复盘] 链路探测: 失配=%s 学习滞后=%s 空转风险=%s 备注=%s",
                                st.mismatch_detected, st.learning_lag,
                                st.spin_risk, st.notes)
                except Exception as e:
                    logger.warning("[自动复盘] 链路探测失败(降级跳过): %s", e)
            except Exception as e:
                logger.error("[自动复盘] 智能大脑学习失败: %s", e)

            logger.info("[自动复盘] 复盘完成 (已复盘 %d 条 / 未开奖跳过 %d 条 / "
                        "休市跳过 %d 条%s)",
                        len(reviewed_now), skip_no_draw, skip_holiday,
                        ("，原因: " + market_closed_msg)
                        if (market_closed_msg and skip_holiday) else "")

        except Exception as e:
            logger.error("[自动复盘] 自动复盘异常: %s", e, exc_info=True)
            return {"reviews": 0, "skipped": 0, "holiday_skipped": 0, "error": str(e)}

        return {"reviews": len(reviewed_now), "skipped": skip_no_draw,
                "holiday_skipped": skip_holiday}

    @staticmethod
    def _task_knowledge_extract():
        """知识提取任务 - 从复盘中自动提取知识卡片

        读取最近的复盘结果，调用 MiroFishDB 提取知识。
        """
        logger.info("[知识提取] 开始知识提取...")

        try:
            from knowledge.mirofish_db import MiroFishDB

            db = MiroFishDB()
            stats = db.stats()
            before_count = stats.get("total_cards", 0)

            # JS-20261209-11：不再把"命中 X/0"这类单条元数据当 archive 卡片塞进知识库
            # （实测 5 张全是 total=0 的垃圾，触发知识卡失衡闸门）。
            # 复盘知识统一走 strategy_cards：按彩种提炼成可执行、带 engine_hook 的 skill 卡。
            try:
                from engines.strategy_cards import refresh_strategy_cards
                res = refresh_strategy_cards()
                logger.info("[知识提取] 策略卡刷新：新建 %d / 更新 %d / 跳过 %d",
                            len(res.get("created") or []),
                            len(res.get("updated") or []),
                            len(res.get("skipped") or []))
            except Exception as e:
                logger.warning("[知识提取] 策略卡刷新失败: %s", e)

            after_stats = db.stats()
            after_count = after_stats.get("total_cards", 0)
            new_cards = after_count - before_count

            logger.info("[知识提取] 提取完成 (新增 %d 张知识卡片, 总计 %d 张)", new_cards, after_count)

            # 从AI对话日志中提取通用经验知识
            try:
                from core.infra.auto_knowledge import extract_from_conversation_log
                conv_result = extract_from_conversation_log(max_new=30)
                if conv_result.get("extracted", 0) > 0:
                    logger.info(
                        "[知识提取] 对话经验提取: 处理%d条, 提取%d张, 保存%d张",
                        conv_result["processed"], conv_result["extracted"], conv_result["saved"],
                    )
            except Exception as e:
                logger.debug("[知识提取] 对话经验提取跳过: %s", e)

            # 从经验收集箱提取跨AI共享经验（Qoder/豆包/TRAE/WorkBuddy写入）
            try:
                from core.infra.auto_knowledge import extract_from_experience_box
                exp_result = extract_from_experience_box()
                if exp_result.get("extracted", 0) > 0:
                    logger.info(
                        "[知识提取] 经验收集箱: %d条新经验, 保存%d张卡片",
                        exp_result["new_entries"], exp_result["saved"],
                    )
            except Exception as e:
                logger.debug("[知识提取] 经验收集箱提取跳过: %s", e)

            # D：GraphRAG 三元组抽取（与卡片同步共用经验箱，独立标记/降级）
            try:
                from core.infra.auto_knowledge import extract_triples_from_experience_box
                triple_result = extract_triples_from_experience_box()
                if triple_result.get("saved", 0) > 0:
                    logger.info(
                        "[知识提取] GraphRAG: 处理%d条经验, 新增%d个三元组",
                        triple_result["processed"], triple_result["saved"],
                    )
            except Exception as e:
                logger.debug("[知识提取] GraphRAG 三元组抽取跳过: %s", e)

            # Layer A+B：从 AI 决策卡抽取知识（让每个 AI 的改动可被后续 AI 搜到）
            try:
                from core.infra.auto_knowledge import extract_from_ai_decisions
                ai_result = extract_from_ai_decisions()
                if ai_result.get("saved", 0) > 0:
                    logger.info(
                        "[知识提取] AI决策: %d条新决策, 保存%d张卡片",
                        ai_result["new_entries"], ai_result["saved"],
                    )
            except Exception as e:
                logger.debug("[知识提取] AI决策卡片抽取跳过: %s", e)
            try:
                from core.infra.auto_knowledge import extract_triples_from_ai_decisions
                ai_triple = extract_triples_from_ai_decisions()
                if ai_triple.get("saved", 0) > 0:
                    logger.info(
                        "[知识提取] AI决策 GraphRAG: 处理%d条, 新增%d个三元组",
                        ai_triple["processed"], ai_triple["saved"],
                    )
            except Exception as e:
                logger.debug("[知识提取] AI决策三元组抽取跳过: %s", e)

        except Exception as e:
            logger.error("[知识提取] 知识提取异常: %s", e, exc_info=True)

    @staticmethod
    def _task_data_maintenance():
        """数据维护任务 - 清理过期数据、压缩归档

        执行:
          1. 清理过期预测记录
          2. 清理旧的错误日志
          3. 清理离线同步队列中的已处理条目
        """
        logger.info("[数据维护] 开始数据维护...")

        # 1) 清理过期预测记录
        try:
            from utils.safe_json import safe_write_json
            from config import PRED_CACHE
            import json as _json

            preds_data = _load_pred_cache_cached()
            if preds_data:
                if isinstance(preds_data, dict) and "predictions" in preds_data:
                    cleaned = 0
                    blocked = False
                    for lot, items in preds_data["predictions"].items():
                        if not isinstance(items, list):
                            continue
                        kept, _b, _a, blk = _trim_pred_archive(items)
                        if blk:
                            blocked = True
                            continue
                        if _a != _b:
                            preds_data["predictions"][lot] = kept
                            cleaned += _b - _a
                    if blocked:
                        logger.error("[数据维护] 放弃本次预测档案清理")
                    elif cleaned > 0:
                        safe_write_json(PRED_CACHE, preds_data)
                        _pred_cache_cache["data"] = None  # P2-2: 写后失效缓存
                        logger.info("[数据维护] 清理过期预测记录 %d 条", cleaned)
                elif isinstance(preds_data, list):
                    kept, before_n, after_n, blocked = _trim_pred_archive(preds_data)
                    if blocked:
                        logger.error("[数据维护] 放弃本次预测档案清理")
                    elif after_n != before_n:
                        safe_write_json(PRED_CACHE, kept)
                        _pred_cache_cache["data"] = None  # P2-2: 写后失效缓存
                        logger.info("[数据维护] 清理过期预测记录 %d 条", before_n - after_n)
        except Exception as e:
            logger.error("[数据维护] 预测记录清理失败: %s", e)

        # 2) 清理旧的错误日志（保留最近7天）
        try:
            from config import ERR_LOG_DIR
            import re

            if os.path.isdir(ERR_LOG_DIR):
                cutoff = time.time() - 7 * 24 * 3600
                removed = 0
                for fname in os.listdir(ERR_LOG_DIR):
                    if not fname.startswith("error_") or not fname.endswith(".log"):
                        continue
                    fpath = os.path.join(ERR_LOG_DIR, fname)
                    try:
                        if os.path.getmtime(fpath) < cutoff:
                            os.remove(fpath)
                            removed += 1
                    except OSError:
                        pass
                if removed > 0:
                    logger.info("[数据维护] 清理旧错误日志 %d 个", removed)
        except Exception as e:
            logger.error("[数据维护] 错误日志清理失败: %s", e)

        # 3) 清理备份文件（保留最近5个）
        # JS-20261120：备份已改到本机运行目录，清理路径同步改，否则会扫同步树旧残留
        try:
            from config.path_resolver import get_local_runtime_dir
            backup_dir = get_local_runtime_dir("backups")
            if os.path.isdir(backup_dir):
                backups = sorted(
                    glob.glob(os.path.join(backup_dir, "jinshuiyao_backup_*.zip")),
                    key=os.path.getmtime,
                )
                if len(backups) > 5:
                    for old_backup in backups[:-5]:
                        try:
                            os.remove(old_backup)
                            logger.info("[数据维护] 删除旧备份: %s", os.path.basename(old_backup))
                        except OSError:
                            pass
        except Exception as e:
            logger.error("[数据维护] 备份清理失败: %s", e)

        logger.info("[数据维护] 数据维护完成")

    @staticmethod
    def _task_health_backup():
        """健康备份任务 - 全量数据备份

        调用 utils.data_backup.backup_all 创建带时间戳的 zip 备份。
        """
        logger.info("[健康备份] 开始全量数据备份...")

        try:
            from utils.data_backup import backup_all

            backup_path = backup_all()
            size_mb = os.path.getsize(backup_path) / (1024 * 1024) if os.path.isfile(backup_path) else 0
            logger.info("[健康备份] 备份完成: %s (%.2f MB)", backup_path, size_mb)

        except Exception as e:
            logger.error("[健康备份] 全量备份失败: %s", e, exc_info=True)

    @staticmethod
    def _task_file_cleanup():
        """文件清理任务 - 清理临时文件、整理目录

        执行:
          1. 清理 __pycache__ 目录
          2. 清理 .pyc 文件
          3. 清理临时数据文件
          4. 整理目录结构
        """
        logger.info("[文件清理] 开始文件清理...")

        # 获取项目根目录
        project_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

        # 1) 清理 __pycache__ 目录
        cache_count = 0
        for root, dirs, files in os.walk(project_root):
            if "__pycache__" in dirs:
                cache_dir = os.path.join(root, "__pycache__")
                try:
                    import shutil
                    shutil.rmtree(cache_dir)
                    cache_count += 1
                except OSError as e:
                    logger.debug("[文件清理] 删除 %s 失败: %s", cache_dir, e)

        if cache_count > 0:
            logger.info("[文件清理] 清理 __pycache__ 目录 %d 个", cache_count)

        # 2) 清理临时 .bak 文件（保留最近3个）
        try:
            for pattern in ["金水谣数据/*.bak.*", "金水谣数据/**/*.bak.*", "knowledge/*.bak.*"]:
                bak_files = sorted(glob.glob(os.path.join(project_root, pattern)), key=os.path.getmtime)
                if len(bak_files) > 3:
                    for old_bak in bak_files[:-3]:
                        try:
                            os.remove(old_bak)
                        except OSError:
                            pass
        except Exception as e:
            logger.debug("[文件清理] .bak 文件清理异常: %s", e)

        # 3) 清理离线队列中的已处理条目
        try:
            sync_queue = os.path.join(project_root, "金水谣数据", "sync", "offline_queue.jsonl")
            if os.path.isfile(sync_queue):
                import json as _json
                lines = []
                with open(sync_queue, "r", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            entry = _json.loads(line)
                            if not entry.get("processed"):
                                lines.append(line)
                        except _json.JSONDecodeError:
                            lines.append(line)

                with open(sync_queue, "r", encoding="utf-8") as _f:
                    _total_lines = sum(1 for _line in _f if _line.strip())
                if len(lines) < _total_lines:
                    with open(sync_queue, "w", encoding="utf-8") as f:
                        f.write("\n".join(lines) + "\n" if lines else "")
                    logger.info("[文件清理] 离线队列已清理")
        except Exception as e:
            logger.debug("[文件清理] 离线队列清理异常: %s", e)

        # 4) 确保必要目录存在
        # JS-20261120：缓存目录已改到本机，不再在同步树创建（log/lot_data 仍需保留）
        required_dirs = [
            os.path.join(project_root, "金水谣数据", "log"),
            os.path.join(project_root, "金水谣数据", "log", "err_log"),
            os.path.join(project_root, "金水谣数据", "lot_data"),
        ]
        try:
            from config.path_resolver import get_local_runtime_dir
            required_dirs.append(get_local_runtime_dir(os.path.join("cache", "stock")))
            required_dirs.append(get_local_runtime_dir(os.path.join("cache", "fund")))
        except Exception as e:
            # JS-20261201：基线后新建文件不许有静默吞异常；仍降级继续，
            # 但路径解析失败必须留痕，否则本机缓存目录没建起来却无人知晓。
            logger.warning("[文件清理] 本机运行目录解析失败，跳过本机缓存目录创建: %s", e)
        for d in required_dirs:
            os.makedirs(d, exist_ok=True)

        logger.info("[文件清理] 文件清理完成")

    # ------------------------------------------------------------------
    # 知识维护自动化任务（N1/N3）
    # ------------------------------------------------------------------

    @staticmethod
    def _task_memory_decay():
        """记忆衰减任务 - 对所有知识卡做衰减+自动归档（每24小时）"""
        logger.info("[记忆衰减] 开始衰减周期...")
        try:
            from core.infra.memory_decay import run_decay_cycle
            result = run_decay_cycle()
            logger.info(
                "[记忆衰减] 完成 (衰减:%d, 归档:%d, 强化:%d, 总计:%d)",
                result.get("decayed", 0), result.get("archived", 0),
                result.get("boosted", 0), result.get("total", 0),
            )
        except Exception as e:
            logger.error("[记忆衰减] 执行异常: %s", e, exc_info=True)

    @staticmethod
    def _task_cross_link():
        """双库自动发现链接任务 - 发现左脑MiroFish↔右脑用户库关联（每24小时）"""
        logger.info("[双库链接] 开始自动发现链接...")
        try:
            from knowledge.cross_linker import get_linker
            result = get_linker().discover()
            logger.info(
                "[双库链接] 完成 (本轮新发现:%d, 总链接:%d)",
                len(result.get("new_links", [])), result.get("total_links", 0),
            )
        except Exception as e:
            logger.error("[双库链接] 执行异常: %s", e, exc_info=True)

    @staticmethod
    def _task_kg_rebuild():
        """知识图谱重建任务 - 重建知识图谱（每24小时）

        JS-20261205-29（1+1≥2）：重建完成后**顺带刷新知识网关索引**。
        理由：索引里的"三元组 2 万多条 / 卡片 441 张"这些统计直接来自图谱，
        图谱不重建就生成索引 = 索引写的是旧数字。两个任务共用同一条数据链，
        串在一起才是 1+1=2；各自随机时间跑，索引可能永远落后一次。
        索引刷新失败不影响图谱本身（各自 try，互不连累）。
        """
        logger.info("[知识图谱] 开始重建...")
        try:
            from knowledge.knowledge_graph import get_graph
            result = get_graph().build()
            logger.info(
                "[知识图谱] 完成 (节点:%s, 边:%s)",
                result.get("nodes", 0), result.get("edges", 0),
            )
        except Exception as e:
            logger.error("[知识图谱] 执行异常: %s", e, exc_info=True)
        # 不论图谱成败都刷新索引：用现有图谱也比不刷新好（至少有接入状态/规模统计）
        # 调用点也包一层 try：即使 _refresh_knowledge_index 自身出意外（如被替换/改坏），
        # 也绝不能连累图谱重建这个主任务（测试 test_rebuild_survives_refresh_failure 锁住）。
        try:
            JinshuiyaoScheduler._refresh_knowledge_index()
        except Exception as e:
            logger.warning("[知识图谱] 索引刷新异常（不影响图谱本身）: %s", e)

    @staticmethod
    def _refresh_knowledge_index():
        """重新生成知识网关索引 + 自动回拷根目录（外部 AI 第一入口）。

        JS-20261205-29：此前索引靠人手跑 `gen_knowledge_index.py`，
        跑完还要手动 cp 到「模型」根目录 —— 一忘就两份不一致。
        JS-20261205-28 的坑（索引说拼多多"未接入"、实际早接了）就是这么来的。
        现在工具自带回拷，这里只负责按日触发。
        """
        root = os.path.dirname(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))))
        script = os.path.join(root, "tools", "gen_knowledge_index.py")
        if not os.path.isfile(script):
            logger.info("[网关索引] 跳过：生成脚本不存在")
            return
        try:
            # JS-20261206-01：text=True 在 Windows 按 GBK 解码子进程 UTF-8 中文输出，
            # 读取线程会抛 UnicodeDecodeError、输出被吞（日志只剩"(无输出)"）。
            # 显式 UTF-8 + errors=replace，与 review_report.py::_SUB 口径一致。
            proc = _run_hidden([sys.executable, script], cwd=root,
                               capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=180)
            tail = (proc.stdout or proc.stderr or "").strip().splitlines()
            if proc.returncode == 0:
                logger.info("[网关索引] 已刷新：%s",
                            " | ".join(tail[-2:]) if tail else "(无输出)")
            else:
                logger.warning("[网关索引] 刷新失败(rc=%s)：%s",
                               proc.returncode, (proc.stderr or "")[:200])
        except Exception as e:
            logger.warning("[网关索引] 刷新异常（不影响其余任务）: %s", e)

    @staticmethod
    def _task_kb_lint():
        """知识体检(Lint)任务 - 每月自动体检（孤儿卡片/空内容/缺字段）

        采用「跨月补跑」而非「认死 1 号」：记录上次体检月份，每次触发发现已跨月
        就补跑一次。旧实现用 `now.day != 1` 守卫，若 1 号未开机则整月漏检——
        实测 2026-09-01 全天未开机（watchdog 0 条巡检记录），导致 9 月体检被
        永久跳过（C-017）。新实现只要当月任意一天开机运行，即自动补上当月体检。
        """
        now = datetime.now()
        cur_month = now.strftime("%Y-%m")
        last_month = _read_kb_lint_month()
        if last_month == cur_month:
            logger.info("[知识体检] 本月已体检（%s），跳过", cur_month)
            return
        logger.info(
            "[知识体检] 开始体检（上次：%s，本次：%s）",
            last_month or "从未体检", cur_month,
        )
        try:
            import importlib
            mod = importlib.import_module("knowledge.用户知识库.lint_knowledge")
            report = mod.lint()
            rd = report.to_dict() if hasattr(report, "to_dict") else report
            errors = rd.get("errors", []) if isinstance(rd, dict) else []
            warns = rd.get("warns", []) if isinstance(rd, dict) else []
            cards = rd.get("cards", 0) if isinstance(rd, dict) else 0
            logger.info(
                "[知识体检] 完成 (卡片:%d, 错误:%d, 警告:%d)",
                cards, len(errors), len(warns),
            )
            # 无论是否有错都写日志：否则无法区分「跑过且健康」与「根本没跑」
            _write_kb_lint_log(rd, month=cur_month)
            _write_kb_lint_month(cur_month)
        except Exception as e:
            logger.error("[知识体检] 执行异常（不写状态，下轮重试）: %s", e, exc_info=True)

    @staticmethod
    def _task_vector_index_rebuild():
        """向量索引定时重建任务(P3-4) - 主动重建离线VSM语义索引（每24小时）

        与 get_vector_index 的 mtime 失效机制互补：
        - 主动重建使磁盘索引保持新鲜，首个语义检索无需临时构建
        - 索引文件 mtime/内容随知识库变化刷新，命中新增知识卡
        - 进程内缓存单例(_INDEX)同步指向最新索引，消除「磁盘新/内存旧」窗口期

        任何异常被隔离，不影响其他定时任务。
        """
        logger.info("[向量索引] 开始定时重建...")
        try:
            from knowledge.vector_index import rebuild_vector_index
            idx = rebuild_vector_index()
            logger.info(
                "[向量索引] 重建完成 (卡片:%d, 构建于:%s)",
                idx.doc_count, idx.built_at,
            )
        except Exception as e:
            logger.error("[向量索引] 重建异常: %s", e, exc_info=True)

    @staticmethod
    def _task_ai_code_review():
        """AI代码语义审查定时任务 - 对最近改动的 .py 文件做模型级审查

        与 pre-commit 钩子互补：钩子拦"本次提交"，此任务兜底"已入库/已改动代码"。
        模型策略（用户约定：能用免费模型就用，不然就算了）：
          - 优先免费：硅基流动免费模型池（free_models.json，GLM-4-9B 等），AI_REVIEW_PROVIDER=siliconflow
          - 免费无密钥/全部宕机 → 直接跳过（不调用付费 DeepSeek），记 WARN 日志
        范围：最近 7 天 git 修改过的 .py 文件（git log --since），上限 20 个，避免无界耗时。
        任何异常被隔离，不影响其他定时任务。
        """
        logger.info("[AI代码审查] 开始定时语义审查...")
        try:
            import json as _json

            _root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

            # 1) 收集最近7天改动的 .py 文件（git 跟踪的源码，排除测试/生成目录）
            try:
                out = _check_output_hidden(
                    ["git", "log", "--since=7.days", "--name-only", "--pretty=format:",
                     "--diff-filter=ACM"],
                    cwd=_root, text=True, timeout=30, errors="replace",
                )
            except Exception:
                out = ""
            files = []
            for f in (out or "").splitlines():
                f = f.strip()
                if not f.endswith(".py"):
                    continue
                if f.startswith(("tests/", "test_", "scripts/", "knowledge/")):
                    continue
                p = os.path.join(_root, f)
                if os.path.isfile(p):
                    files.append(p)
            files = list(dict.fromkeys(files))[:20]
            if not files:
                logger.info("[AI代码审查] 最近7天无 .py 改动，跳过")
                return

            # 2) 只走免费模型：硅基流动池；无密钥/不可用则跳过（用户约定不烧付费）
            secrets_dir = os.path.join(os.path.expanduser("~"), ".jinshuiyao-secrets")
            if not os.path.isfile(os.path.join(secrets_dir, "siliconflow_key.txt")):
                logger.info("[AI代码审查] 无硅基流动密钥，跳过（免费优先约定）")
                return

            env = dict(os.environ)
            env["AI_REVIEW_PROVIDER"] = "siliconflow"
            script = os.path.join(_root, "tools", "ai_review_agent.py")
            proc = _run_hidden(
                [sys.executable, script, "--files", ",".join(files), "--json"],
                cwd=_root, capture_output=True, timeout=30 * 60, env=env,
            )
            stdout = proc.stdout.decode("utf-8", errors="replace") if proc.stdout else ""
            if proc.returncode != 0 or not stdout.strip():
                logger.warning("[AI代码审查] 无结果(rc=%s)，跳过", proc.returncode)
                return
            report = _json.loads(stdout)
            issues = report.get("issues", [])
            p0 = sum(1 for i in issues if i.get("severity") == "P0")
            p1 = sum(1 for i in issues if i.get("severity") == "P1")
            logger.info(
                "[AI代码审查] 完成: 审查%d个文件, P0=%d, P1=%d, 其他=%d",
                len(files), p0, p1, len(issues) - p0 - p1,
            )
            if p0:
                logger.warning("[AI代码审查] 检出P0: %s", _json.dumps(
                    [{"file": i.get("file"), "line": i.get("line"),
                      "desc": i.get("description", "")[:100]} for i in issues
                     if i.get("severity") == "P0"][:5], ensure_ascii=False))
        except Exception as e:
            logger.warning("[AI代码审查] 执行失败（不影响其余定时任务）: %s", e)

    @staticmethod
    def _task_free_model_sync():
        """免费模型清单自动同步 - 每日拉取→探活→质量排序→写回 free_models.json

        调 tools/sync_free_models.py（子进程隔离，任何失败仅告警）。
        免费模型是"活"资源：官方免费额度随时下线（如 GLM-4-9B 免费档已 403），
        新模型随时出现。每日自动同步让免费池永远保持新鲜、精准。
        """
        logger.info("[免费模型] 开始每日自动同步...")
        try:
            _root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
            secrets_dir = os.path.join(os.path.expanduser("~"), ".jinshuiyao-secrets")
            if not os.path.isfile(os.path.join(secrets_dir, "siliconflow_key.txt")):
                logger.info("[免费模型] 无硅基流动密钥，跳过同步（免费优先约定）")
                return
            script = os.path.join(_root, "tools", "sync_free_models.py")
            proc = _run_hidden(
                [sys.executable, script],
                cwd=_root, capture_output=True, timeout=20 * 60,
            )
            stdout = (proc.stdout or b"").decode("utf-8", errors="replace")
            stderr = (proc.stderr or b"").decode("utf-8", errors="replace")
            tail = (stdout or stderr).strip().splitlines()[-3:]
            if proc.returncode == 0:
                logger.info("[免费模型] 同步完成: %s", " | ".join(tail))
            else:
                logger.warning("[免费模型] 同步退出码=%s: %s", proc.returncode, " | ".join(tail))
        except Exception as e:
            logger.warning("[免费模型] 自动同步失败（不影响其余定时任务）: %s", e)

    @staticmethod
    def _task_free_model_health():
        """免费模型健康探活 - 每2小时对池内模型发探活请求更新健康状态

        与外部 WorkBuddy 定时（scripts/free_model_health_check.py）互补：
        本任务内置于调度器，即使外部平台不跑，也能自动发现免费模型宕机。
        全池宕机时写告警（金水谣数据/free_model_status.json），供界面/日志预警。
        """
        logger.info("[免费模型] 开始健康探活...")
        try:
            import json as _json
            from core.ai.free_model_pool import health_check_all
            res = health_check_all()
            checked = res.get("checked", [])
            down = res.get("down", [])
            degraded = res.get("degraded", [])
            logger.info(
                "[免费模型] 探活完成: 检查%d 宕机%d 降级%d",
                len(checked), len(down), len(degraded),
            )
            if down:
                logger.warning("[免费模型] 宕机模型: %s", _json.dumps(down, ensure_ascii=False)[:300])
            if res.get("all_down"):
                logger.error("[免费模型] ⚠ 免费模型全池宕机！检查硅基流动额度/密钥")
        except Exception as e:
            logger.warning("[免费模型] 健康探活失败（不影响其余定时任务）: %s", e)

    @staticmethod
    def _task_proactive_audit():
        """前瞻巡检（JS-20261203-45）：每天跑六项检查，HIGH/WARN 写告警日志。

        为什么需要：重复预测（174 条）、各彩种数据覆盖不一致（3D 只有 321 条）、
        死源拖慢抓取（364 秒）——此前全是用户先撞上才修。让机器每天主动查一遍，
        问题在变成事故前先被看到。
        """
        try:
            import importlib.util
            root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
            path = os.path.join(root, "tools", "proactive_audit.py")
            spec = importlib.util.spec_from_file_location("proactive_audit", path)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            results = mod.audit()
            high = [r for r in results if r["level"] == "HIGH"]
            warn = [r for r in results if r["level"] == "WARN"]
            for r in results:
                if r["level"] in ("HIGH", "WARN"):
                    logger.warning("[前瞻巡检] %s(%s)：%s ｜ 建议：%s",
                                   r["name"], r["level"], r["now"], r["action"])
            logger.info("[前瞻巡检] 完成：HIGH=%d WARN=%d 共 %d 项",
                        len(high), len(warn), len(results))
            return {"high": len(high), "warn": len(warn), "total": len(results)}
        except Exception as e:
            logger.warning("[前瞻巡检] 执行失败（不影响其余任务）: %s", e)
            return {"error": str(e)}

    @staticmethod
    def _task_daily_analysis():
        """每日分析（JS-20261203-55）：把三个"建好却只能手动跑"的工具接进日常。

        · strategy_attribution —— 策略归因（哪个方案/局面真有优势）
        · strategy_ledger     —— 策略台账（记录表现与退役条件）
        · pool_timing_analysis—— 奖池时机（大乐透上浮/双色球派奖的真实收益）

        三个都只写自己的报告文件（金水谣数据/attribution/ 与 strategy_ledger.json），
        不改预测、不改大脑。失败逐个降级，不连累其它任务。
        """
        root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        tools = [
            ("strategy_attribution", "tools/strategy_attribution.py"),
            ("strategy_ledger", "tools/strategy_ledger.py"),
            ("pool_timing_analysis(双色球)", "tools/pool_timing_analysis.py 双色球"),
            ("pool_timing_analysis(大乐透)", "tools/pool_timing_analysis.py 大乐透"),
            ("crowd_cost_analysis(大乐透)", "tools/crowd_cost_analysis.py 大乐透"),
        ]
        done, failed = [], []
        for name, cmd in tools:
            try:
                parts = cmd.split()
                path = os.path.join(root, parts[0])
                argv = [sys.executable, path] + parts[1:]
                # JS-20261206-01：同上，显式 UTF-8 防 GBK 解码崩溃/输出被吞。
                proc = _run_hidden(argv, cwd=root, capture_output=True,
                                   text=True, encoding="utf-8",
                                   errors="replace", timeout=300)
                if proc.returncode == 0:
                    done.append(name)
                else:
                    failed.append("%s(rc=%s)" % (name, proc.returncode))
                    logger.warning("[每日分析] %s 失败: %s", name,
                                   (proc.stderr or "")[:200])
            except Exception as e:
                failed.append(name)
                logger.warning("[每日分析] %s 异常: %s", name, e)
        logger.info("[每日分析] 完成 %d 项%s",
                    len(done), ("；失败 " + "、".join(failed)) if failed else "")
        return {"done": done, "failed": failed}

    @staticmethod
    def _task_trail_gap_audit():
        """留痕缺口事后审计（JS-20261205-27）。

        用户原话：「你是外部的大模型，金水谣模型管不到你，你写不写金水谣模型
        干预不了，有时信息就是这样滞后了」。

        真相：pre-commit 留痕检查只看暂存区，AI 不 commit / SKIP_TRAIL_CHECK=1 /
        --no-verify 三条路都绕过 —— 等于靠自觉。本任务做事后兜底：每天扫最近
        7 天历史，找出「改了源码/文档但没碰留痕三件套」的提交并告警。

        只告警，不阻断、不改文件（改历史/阻断调度都很危险）。
        """
        root = os.path.dirname(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))))
        try:
            import importlib.util
            path = os.path.join(root, "tools", "audit_trail_gap.py")
            if not os.path.isfile(path):
                logger.info("[留痕审计] 跳过：工具不存在")
                return {"skipped": True}
            spec = importlib.util.spec_from_file_location("audit_trail_gap", path)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            gaps = mod.find_gaps(7)
            dirty = mod.find_dirty_gaps()
            if not gaps and not dirty:
                logger.info("[留痕审计] 最近7天无留痕缺口，工作区也干净")
                return {"gap_count": 0, "dirty_count": 0}
            parts = []
            if gaps:
                parts.append("近7天 %d 次提交改了代码没写留痕：%s" % (
                    len(gaps), "、".join(g["sha"] for g in gaps[:5])))
            if dirty:
                parts.append("工作区 %d 个文件改了没提交也没留痕（缺 %s）" % (
                    len(dirty["files"]), "、".join(dirty["missing"])))
            message = "；".join(parts)
            logger.warning("[留痕审计] %s", message)
            try:
                from utils.alert_hub import alert
                alert("WARN", "留痕缺口", message,
                      how_to_fix="在交接中心/总索引/经验箱补对应 JS 条目（append-only）")
            except Exception as e:
                # 告警失败不连累审计本身，但必须留痕（否则告警通道哑了没人知道）
                logger.warning("[留痕审计] 告警推送失败: %s", e)
            return {"gap_count": len(gaps or []),
                    "dirty_count": len(dirty["files"]) if dirty else 0,
                    "shas": [g["sha"] for g in (gaps or [])[:5]]}
        except Exception as e:
            # JS-20261210-04：「查不了」必须如实说，不能返回 gap_count=0 冒充干净。
            logger.warning("[留痕审计] 执行失败（不影响其余任务）: %s", e)
            try:
                from utils.alert_hub import alert
                alert("WARN", "留痕审计失效",
                      "审计跑不起来，等于没人管留痕：%s" % e,
                      how_to_fix="确认 git 可用（PATH 或 E:\\下载\\Git\\bin\\git.exe），再重跑 tools/audit_trail_gap.py")
            except Exception as e2:
                logger.warning("[留痕审计] 失效告警也推不出去: %s", e2)
            return {"error": str(e), "skipped": True}

    @staticmethod
    def _task_proactive_reminder():
        """主动提醒引擎：扫描到期提醒写入 pending_reminders.json（对话开始时助手主动开口）。

        系统级（收工23:30/探活08:30/基金18:00）+ 用户画像周期事项（"记住：每天X点Y事"）。
        同一规则当天只推一次（fired_log 去重），不骚扰。
        """
        try:
            from core.ai.agent_reminder import render_due
            mem_dir = os.path.join(
                os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                "金水谣数据", "agent_memory",
            )
            n = render_due(mem_dir)
            if n:
                logger.info("[主动提醒] 写入 %d 条待提醒", n)
        except Exception as e:
            logger.warning("[主动提醒] 执行失败（不影响其余定时任务）: %s", e)

    @staticmethod
    def _task_brain_daily():
        """大脑日报：每天1次AI复盘总结 + 生成《大脑日报》（人话版，免费模型优先，失败静默）"""
        try:
            from engines.brain_daily import run_daily
            ok = run_daily()
            if ok:
                logger.info("[大脑日报] 已生成（AI复盘总结+玩法健康度日报）")
        except Exception as e:
            logger.warning("[大脑日报] 执行失败（不影响其余定时任务）: %s", e)


def _write_kb_lint_log(rd, month=None):
    """把知识体检结果写入日志（便于追溯每月体检情况）

    无论体检是否发现问题都会写日志——否则无法区分「跑过且健康」与「根本没跑」。
    旧实现仅在 `if errors:` 时才写，导致 kb_lint.jsonl 长期空白（C-017），
    健康检查因此失去可观测性。status 字段显式标记 ok / error。
    """
    try:
        import json as _json
        _log_dir = os.path.join(
            os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
            "金水谣数据", "log",
        )
        os.makedirs(_log_dir, exist_ok=True)
        _log_path = os.path.join(_log_dir, "kb_lint.jsonl")
        from utils.log_rotation import check_and_rotate
        check_and_rotate(_log_path, max_size_mb=5)
        _is_dict = isinstance(rd, dict)
        _errors = rd.get("errors", []) if _is_dict else []
        _entry = {
            "timestamp": datetime.now().isoformat(),
            "month": month or datetime.now().strftime("%Y-%m"),
            "status": "error" if _errors else "ok",
            "cards": rd.get("cards", 0) if _is_dict else 0,
            "errors": _errors,
            "warns": rd.get("warns", []) if _is_dict else [],
        }
        with open(_log_path, "a", encoding="utf-8") as _f:
            _f.write(_json.dumps(_entry, ensure_ascii=False) + "\n")
    except Exception as e:
        # 不静默吞错：日志写不出来本身就是需要让人知道的问题
        logger.warning("[知识体检] 日志写入失败（不影响任务执行）: %s", e)


def _kb_lint_state_path():
    """知识体检状态文件路径（记录上次体检的月份，用于跨月补跑判断）"""
    return os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
        "金水谣数据", "log", "kb_lint_state.json",
    )


def _read_kb_lint_month():
    """读取上次体检的月份（YYYY-MM），从未体检或读取失败返回 None

    返回 None 时调用方按「未体检」处理，即本次触发会执行体检，
    保证状态文件损坏/丢失时不会永久卡住不跑。
    """
    try:
        from utils.safe_json import safe_load_json
        _p = _kb_lint_state_path()
        if not os.path.isfile(_p):
            return None
        data = safe_load_json(_p, default=None)
        if not isinstance(data, dict):
            return None
        _m = data.get("last_run_month")
        return _m if isinstance(_m, str) and _m else None
    except Exception as e:
        logger.warning("[知识体检] 状态读取失败，按未体检处理: %s", e)
        return None


def _write_kb_lint_month(month):
    """写入本次体检的月份（原子写，避免进程被杀产生 0 字节文件）"""
    try:
        from utils.safe_json import safe_write_json
        os.makedirs(os.path.dirname(_kb_lint_state_path()), exist_ok=True)
        safe_write_json(
            _kb_lint_state_path(),
            {
                "last_run_month": month,
                "updated_at": datetime.now().isoformat(timespec="seconds"),
            },
        )
    except Exception as e:
        logger.warning("[知识体检] 状态写入失败（下轮会重复体检一次）: %s", e)


# ================================================================
# 模块级函数
# ================================================================

_global_scheduler = None
_global_scheduler_lock = threading.Lock()


def get_scheduler():
    """获取全局金水谣调度器单例

    首次调用时创建 JinshuiyaoScheduler 实例，后续调用返回同一实例。

    Returns:
        JinshuiyaoScheduler: 全局金水谣调度器单例
    """
    global _global_scheduler
    with _global_scheduler_lock:
        if _global_scheduler is None:
            _global_scheduler = JinshuiyaoScheduler()
            logger.info("全局金水谣调度器单例已创建")
        return _global_scheduler


def start_background_scheduler():
    """启动后台调度器

    供 main.py 调用。获取全局单例并启动所有已注册的任务。
    多次调用安全（可重入）。

    Returns:
        JinshuiyaoScheduler: 已启动的调度器实例
    """
    scheduler = get_scheduler()
    scheduler.start()
    return scheduler
