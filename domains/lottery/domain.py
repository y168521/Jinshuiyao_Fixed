# -*- coding: utf-8 -*-
"""彩票子系统 - 金水谣内核适配层

将现有 jinshuiyao.py 中的彩票预测引擎群封装为 DomainBase 标准接口。
所有实际计算仍复用现有引擎（engines/），本模块仅做接口适配。
"""
import os
import logging
from domains.base import DomainBase, project_data_dir
from config import LOT_ALL, DEGRADED_LOTS
from core.infra.context import run_in_subsystem
from models.lottery_data import Data, suggest_fresh_threshold

logger = logging.getLogger(__name__)


class LotteryDomain(DomainBase):
    """彩票预测子系统
    
    支持7个彩种：双色球、大乐透、福彩3D、排列三、七乐彩、七星彩、快乐8
    复用现有引擎群（16个引擎），通过 DomainBase 标准接口与内核交互。
    """
    DOMAIN_ID = "lottery"
    DESCRIPTION = "彩票预测（双色球/大乐透/3D/排列三/七乐彩/七星彩/快乐8）"

    def __init__(self, config=None):
        super().__init__(config)
        self.data_dir = self.config.get("data_dir", project_data_dir(""))
        self._engines = {}
        self._smart_brain = None
        self._brain_state_file = os.path.join(self.data_dir, "brain_state.json")

    # ------------------------------------------------------------------
    # 生命周期
    # ------------------------------------------------------------------

    def setup(self):
        """加载引擎和学习状态"""
        try:
            # 初始化 SmartBrain（如果需要）
            from engines.smart_brain import SmartBrain
            self._smart_brain = SmartBrain(self.data_dir)

            # 引擎开关（默认全部开启）
            self._engine_states = {
                "hurst": True, "morph": True, "correlation": True,
                "cold_tunnel": True, "antikill": True, "killcheck": False,
            }

            # 初始化核心引擎引用
            self._engines = {
                "killer": "engines.killer",
                "format_gen": "engines.format_gen",
                "evolve": "engines.evolve",
                "morph": "engines.morph",
                "correlation": "engines.correlation",
                "hurst": "engines.hurst",
                "cold_tunnel": "engines.cold_tunnel",
                "smart_filter": "filters.smart_filter",
            }
            
            self._initialized = True
            logger.info("彩票子系统初始化完成 (7彩种, %d引擎)", len(self._engines))
            return True
        except Exception as e:
            logger.error("彩票子系统初始化失败: %s", e)
            return False

    def teardown(self):
        """保存学习状态"""
        try:
            # SmartBrain自动保存
            self._initialized = False
            logger.info("彩票子系统已关闭")
            return True
        except Exception as e:
            logger.error("彩票子系统关闭失败: %s", e)
            return False

    # ------------------------------------------------------------------
    # 核心流程
    # ------------------------------------------------------------------

    def fetch(self, lots=None, **kwargs):
        """抓取数据
        
        Args:
            lots: 彩种列表，None表示全部
            
        Returns:
            dict: {"success": bool, "data": {彩种: [...]}, "message": str}
        """
        try:
            from fetchers.fetcher import get_fetcher
            fetcher = get_fetcher()
            target = lots or LOT_ALL
            results = {}
            for lot in target:
                data = fetcher.fetch(lot)
                results[lot] = data
            return {"success": True, "data": results, "message": f"抓取完成 {len(target)}个彩种"}
        except Exception as e:
            logger.error("彩票数据抓取失败: %s", e)
            return {"success": False, "data": {}, "message": str(e)}

    def analyze(self, data, lots=None, budget=None, play=None, **kwargs):
        """多引擎分析

        对每个目标彩种读取历史开奖，调用统计分析引擎（遗漏/热冷/跟随/走势）
        产出真实分析结果，供 predict_full 链路与外部调研使用。
        数据契约与 engines/lottery_stats.py 一致（Data.load 单真源）。

        Args:
            data: 抓取的数据（未使用，历史数据统一经 Data.load 读取）
            lots: 目标彩种
            budget: 预算
            play: 玩法

        Returns:
            dict: {
                "lots": [...], "results": {彩种: {...}}, "status": str,
                "engine_count": int, "analyzed_count": int,
            }
        """
        def _do_analyze():
            target_lots = [l for l in (lots or LOT_ALL) if l not in ("排除", "")]
            results = {}

            for lot in target_lots:
                try:
                    history = Data.load(lot) or []
                except Exception as e:
                    logger.warning("分析 %s 读取历史失败: %s", lot, e)
                    history = []

                if not history:
                    results[lot] = {"status": "no_data", "error": "无历史开奖数据"}
                    continue

                from engines.lottery_stats import (
                    omission_table,
                    number_follow_up,
                    trend_classification,
                )
                results[lot] = {
                    "omission": omission_table(history, lot),
                    "trend": trend_classification(history),
                    "follow_up": number_follow_up(history, lot_type=lot),
                    "history_count": len(history),
                    "status": "ok",
                }

            return {
                "lots": target_lots,
                "results": results,
                "budget": budget,
                "play": play,
                "engine_count": len(self._engines),
                "analyzed_count": sum(1 for r in results.values() if r.get("status") == "ok"),
                "status": "ok" if results else "no_data",
            }
        return run_in_subsystem("lottery", _do_analyze)

    def generate(self, params=None, lots=None, **kwargs):
        """生成预测方案
        
        通过 PredictionService 调用完整预测流水线：
        杀号 → 热号 → 赫斯特 → 遗漏 → 形态 → 关联 → FormatGen → 输出
        
        Returns:
            dict: {"predictions": [...], "summary": str, "status": str}
        """
        target_lots = lots or LOT_ALL

        # 惰性自初始化兜底：未 setup() 直接 generate() 时 _engine_states/_smart_brain 缺失，
        # 会导致每个彩种静默 AttributeError 只出日志不报错（2026-07-27 实测发现）。
        if not getattr(self, "_initialized", False):
            self.setup()

        play_plan = kwargs.get("play_plan")
        play = kwargs.get("play")
        scheme = kwargs.get("scheme", "默认方案")
        hot_window = kwargs.get("hot_window", 50)

        # 数据新鲜度门禁：任一目标彩种数据陈旧则拒绝生成，避免静默陈旧预测。
        # JS-20261012-20：阈值改为**按彩种开奖节奏动态计算**（suggest_fresh_threshold）。
        # 原固定 1440 分钟会让非每日型彩种（大乐透/七乐彩相邻开奖间隔 2~3 天）在数据
        # 完全最新时也恒判陈旧 —— 实测 2026-10-12 七彩种 is_fresh 全 False 而数据都是新的
        # ⇒ 整批返回 stale_data 拒绝出号 ⇒ 表象就是「某个开奖日压根没生成预测」。
        # 调用方仍可用 fresh_threshold_min 显式覆盖（回测脚本等有明确意图的场景）。
        default_threshold = kwargs.get("fresh_threshold_min")
        stale_lots = []
        for lot in target_lots:
            if lot in ("排除", ""):
                continue
            thr = default_threshold or suggest_fresh_threshold(lot)
            if not Data.is_fresh(lot, threshold_min=thr):
                stale_lots.append(lot)
        if stale_lots:
            thr_desc = ", ".join("%s(%d分钟)" % (l, default_threshold or suggest_fresh_threshold(l))
                                 for l in stale_lots)
            msg = (f"⚠️ 数据陈旧，已拒绝生成预测：{', '.join(stale_lots)}"
                   f"（超过各自开奖节奏阈值未更新，请先抓取最新开奖；阈值：{thr_desc}）")
            logger.warning(msg)
            return {
                "predictions": [],
                "summary": msg,
                "status": "stale_data",
                "domain_id": self.DOMAIN_ID,
                "stale_lots": stale_lots,
            }

        results = []
        conf_map = {}

        def _do_generate():
            nonlocal results, conf_map
            for lot in target_lots:
                if lot in ("排除", ""):
                    continue
                # 构建 PredictionService（复用缓存的引擎实例，避免每次重建）
                try:
                    from engines.prediction_service import PredictionService
                    from engines.killer import Killer
                    from engines.evolve import Evolve

                    # 引擎实例缓存：首次创建后复用（Killer/Evolve 无状态可安全共享）
                    if not hasattr(self, '_killer_cache'):
                        self._killer_cache = Killer()
                    if not hasattr(self, '_evolve_cache'):
                        self._evolve_cache = Evolve()

                    killer = self._killer_cache
                    evolve = self._evolve_cache
                    brain = self._smart_brain

                    svc = PredictionService(
                        killer=killer,
                        evolve=evolve,
                        brain=brain,
                        engine_states=self._engine_states,
                        hot_window=hot_window,
                    )

                    gen_result = svc.generate(
                        lot=lot,
                        play_plan=play_plan,
                        scheme=scheme,
                        play_value=play,
                    )

                    if gen_result["success"]:
                        conf_map[lot] = gen_result.get("confidence")
                        for num in gen_result.get("all_nums", []):
                            results.append({
                                "lot": lot,
                                "nums": num,
                                "period": gen_result["period"],
                                "scheme": scheme,
                                "confidence": gen_result.get("confidence"),
                            })
                except Exception as e:
                    logger.error("LotteryDomain.generate %s 失败: %s", lot, e)

            return results

        run_in_subsystem("lottery", _do_generate)

        # 大盘彩诚实降级（config.DEGRADED_LOTS）：预测条目与汇总强制附警示，前端必须展示。
        # 依据：诚实回测+随机基准实测（2026-12-25 体检：双色球 gain +2.00% 但需更大样本复核，
        # 其余彩种≈随机；七星彩 0 命中）。
        honest_warnings = {}
        for lot in target_lots:
            if lot in DEGRADED_LOTS:
                honest_warnings[lot] = DEGRADED_LOTS[lot]
        if honest_warnings:
            for item in results:
                w = honest_warnings.get(item.get("lot"))
                if w:
                    item["honest_warning"] = w

        summary = f"生成 {len(results)} 条预测（{len(target_lots)}个彩种）"
        if honest_warnings:
            summary += " ⚠️ 大盘彩降级警示：" + "；".join(
                f"[{lot}] {msg}" for lot, msg in honest_warnings.items())
        return {
            "predictions": results,
            "summary": summary,
            "status": "ok",
            "domain_id": self.DOMAIN_ID,
            "confidences": conf_map,
            "honest_warnings": honest_warnings,
        }

    def review(self, predictions=None, actual=None, **kwargs):
        """复盘学习
        
        对比预测与实际开奖，统计命中率。
        
        Returns:
            dict: {"reviews": int, "hits": int, "updated": bool, "details": list}
        """
        try:
            if not predictions or not actual:
                return {"reviews": 0, "hits": 0, "updated": False, "details": [], "status": "no_data"}

            hits = 0
            total = len(predictions)
            details = []

            for pred in predictions:
                lot = pred.get("lot", "")
                pred_nums_str = pred.get("nums", "")
                act_nums_str = actual.get("nums", "")

                # 命中计数统一走单一真源（JS-20260917-02）：
                # ① 此前此处用 set 去重，与 gui/main_window.py 的多重集口径不一致，
                #    导致 3D/排列三 的组三/豹子号（如 06,06,02）被误判为未命中；
                # ② 七星彩沿用「任意1码命中」，7 位数字在 0–9 空间下随机也必中，
                #    历史命中率恒 100%，指标完全失效。
                # 现统一委托 utils.number_utils.count_match，禁止再各写一份。
                from utils.number_utils import count_match
                match_count, is_hit = count_match(lot, pred_nums_str, act_nums_str)

                if is_hit:
                    hits += 1

                details.append({
                    "lot": lot,
                    "period": pred.get("period", 0),
                    "pred": pred_nums_str,
                    "actual": act_nums_str,
                    "match": match_count,
                    "hit": is_hit,
                })

            # 更新 SmartBrain —— 调用正确的学习方法
            if self._smart_brain:
                try:
                    # 按彩种分组，调用 learn_from_review
                    from collections import defaultdict
                    lot_groups = defaultdict(lambda: {"preds": [], "actual": []})
                    for d in details:
                        lot = d.get("lot", "")
                        if lot:
                            lot_groups[lot]["preds"].append({
                                "nums": d.get("pred", ""),
                                "hits": d.get("match", 0),
                            })
                            lot_groups[lot]["actual"].append(d.get("actual", ""))
                    for lot, group in lot_groups.items():
                        actual_nums = []
                        for s in group["actual"]:
                            from utils.number_utils import parse_reds
                            actual_nums.extend(parse_reds(s.split("+")[0]) if "+" in s else parse_reds(s))
                        self._smart_brain.learn_from_review(lot, group["preds"], actual_nums)
                    # 复盘回写后刷新内存历史：本会话是常驻单例大脑，
                    # 不刷新则后续决策会一直用复盘前的旧历史（静默停摆）。
                    self._smart_brain.refresh_history()

                    # 策略修正器复盘后学习（JS-20261002-18）：
                    # update_after_review 此前全仓 0 调用点，导致换血/组六对冲
                    # 永久失效。统一走 risk_controller.learn_from_review 单一入口。
                    try:
                        from engines.risk_controller import learn_from_review as _rc_learn
                        latest = max(group["preds"], key=lambda p: p.get("nums", "")) \
                            if group["preds"] else None
                        _rc_learn(lot,
                                  (latest or {}).get("nums", ""),
                                  group["actual"][0] if group["actual"] else "",
                                  max((p.get("hits", 0) for p in group["preds"]), default=0))
                    except Exception as _e:
                        logger.warning("策略修正器学习失败(降级跳过): %s", _e)
                except Exception as e:
                    logger.warning("SmartBrain学习失败: %s", e)

            # 策略卡提炼: 复盘统计 → 引擎挂钩知识卡（幂等, 失败降级不影响复盘）
            try:
                from engines.strategy_cards import refresh_strategy_cards
                refresh_strategy_cards()
            except Exception as e:
                logger.warning("策略卡提炼失败(降级跳过): %s", e)

            # 回写 predictions.json —— 标记已复盘的记录
            try:
                from utils.safe_json import safe_load_json, safe_write_json
                from utils.review_writeback import stamp_review
                pred_file = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "金水谣数据", "predictions.json")
                all_preds = safe_load_json(pred_file, default=[])
                if isinstance(all_preds, list):
                    # JS-20260921-04：原实现只按 period 匹配，而期号在不同彩种间会重复
                    # （实测双色球 2026109 与七星彩 2026109 同期号并存）→ 会跨彩种串写
                    # reviewed/hits，造成「复盘张冠李戴」。改为 (lot, period) 复合键。
                    detail_map = {(d.get("lot"), d.get("period")): d for d in details}
                    for p in all_preds:
                        d = detail_map.get((p.get("lot"), p.get("period")))
                        if d is None:
                            continue
                        # JS-20260924-32：回写统一走单一真源（与 scheduler/GUI 同端点）。
                        # 本路径原本就会写 actual，改单一真源后行为不变，
                        # 但字段集合由 stamp_review 统一定义，不会再出现漏项。
                        stamp_review(p, actual=d.get("actual"),
                                     hits=d.get("match", 0))
                    safe_write_json(pred_file, all_preds)
            except Exception as e:
                logger.warning("回写predictions.json失败: %s", e)

            # 写入审计日志
            try:
                from core.infra.audit_log import log_review, log_fetch
                hit_rate = round(hits / total, 4) if total > 0 else 0
                for d in details:
                    if d["lot"]:
                        log_review("lottery", d["lot"], hit_rate, str(d.get("period", "")))
            except Exception:
                pass

            return {
                "reviews": total,
                "hits": hits,
                "hit_rate": round(hits / total, 4) if total > 0 else 0,
                "updated": True,
                "details": details,
                "status": "ok",
            }
        except Exception as e:
            logger.error("复盘失败: %s", e)
            return {"reviews": 0, "hits": 0, "updated": False, "error": str(e)}

    def status(self):
        """健康状态
        
        Returns:
            dict: {"ready": bool, "engines": [...], "last_run": str}
        """
        return {
            "ready": self._initialized,
            "domain_id": self.DOMAIN_ID,
            "engines": list(self._engines.keys()),
            "lots": LOT_ALL,
            "last_run": None,
            "errors": [],
        }
