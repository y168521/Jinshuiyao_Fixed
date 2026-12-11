# -*- coding: utf-8 -*-
"""
金水谣智能大脑 - 自适应学习模块

基于历史复盘数据实现三大核心能力：
1. 置信度评分 - 每次预测前评估信心水平
2. 策略权重自适应 - 根据复盘表现自动调整方案权重
3. 号码级自我修正 - 精确到每个数字的偏态修正

数据来源: 金水谣数据/predictions.json (复盘数据)
持久化:   金水谣数据/brain_state.json (学习状态)
"""

import json
import os
import math
import logging
import threading
from datetime import datetime
from collections import defaultdict
from utils.safe_json import safe_load_json, safe_write_json

try:
    import config
except ImportError:
    config = None

logger = logging.getLogger(__name__)

# JS-20261207-04：单号学习的最小累计样本量。写侧、读侧、重算侧必须用同一把尺子，
# 否则会出现"写侧控噪、读侧照用老噪声"的半修状态（实测双色球 32 个号非 1.0）。
_MIN_LEARN_SAMPLES = 20

# 偏差收缩强度：n/(n+K)。K 越大越保守。取 200 是因为组合型彩票单号中位样本
# 只有 50~100，K=200 时 50 个样本只信 20%，不会把噪声当规律。
_SHRINK_K = 200.0


def _dynamic_enabled():
    """灵动升级总开关；config 缺失或异常时默认关闭，保持旧行为不添乱。"""
    try:
        return bool(getattr(config, "SMART_BRAIN_DYNAMIC_ENABLED", False))
    except Exception:
        return False


def _cfg(name, default):
    """安全读取 config 数值参数（缺失/非法时用默认值）。"""
    try:
        return getattr(config, name, default)
    except Exception:
        return default


def _split_digits(nums_str):
    """稳健拆号：区分「逗号分隔的单号」与「逐位连写」。

    JS-20261203-18：旧实现只要 token 长度>1 就逐位拆，导致 '02,03,11,19,26,33'
    被拆成 [0,2,0,3,1,1,1,9,2,6,3,3] —— 双色球/大乐透/七乐彩/快乐8 的两位数
    全变成个位数，号码池里永远只有 1~9，digit_bias 完全学错（实测双色球 383 条
    记录里 10~33 号一次都没出现，而 1~9 被顶到上限）。

    新规则（按数据真实写法判断，不猜彩种）：
      · 有逗号   → 每个 token 就是一个号（'02,03,11' → 2,3,11）
      · 无逗号有+ → 前半逐位、后半当一个号（'696225+06' → 6,9,6,2,2,5,6）
      · 都没有   → 逐位连写（'612' → 6,1,2）
    """
    s = str(nums_str or "").strip().replace(']', ',').replace('[', ',')
    if "," in s:
        out = []
        for part in s.split(','):
            part = part.strip()
            # JS-20261207-04：'29+16' 这种「主区号+特别号」不能整段丢掉。
            # 旧实现 `part.isdigit()` 对 '29+16' 为 False 直接跳过，导致双色球/
            # 大乐透/七乐彩**每次开奖都漏掉最后一个主区号**（实测双色球 29、
            # 大乐透 25 从未被算作命中）。
            # '+' 是主区/副区的分隔符：取 '+' 前的主区号，'+' 之后（含后续
            # 逗号项，如 '25+04,08' 的 08）都属于副区，一律不计入主区统计。
            if '+' in part:
                main = part.split('+', 1)[0].strip()
                if main.isdigit():
                    out.append(int(main))
                break
            if part.isdigit():
                out.append(int(part))
        return out
    if "+" in s:
        front, _, back = s.partition("+")
        out = [int(ch) for ch in front if ch.isdigit()]
        if back.strip().isdigit():
            out.append(int(back.strip()))
        return out
    return [int(ch) for ch in s if ch.isdigit()]


# 主区号码池彩种：'+' 之后是另一套号码区（蓝球/后区/特别号），不能混进主区
# 号码级统计，否则等于给另一套池子的小号系统性加分（双色球蓝球 1~16 与红球
# 1~33 重叠、大乐透后区 1~12 与前区 1~35 重叠）。
_ZONE_LOTS = ("双色球", "大乐透", "七乐彩")


def _split_zone_digits(nums_str, lot):
    """只取主区号码；有 '+' 分区的彩种先截断，再做稳健拆号。"""
    s = str(nums_str or "")
    if lot in _ZONE_LOTS:
        s = s.split('+', 1)[0]
    return _split_digits(s)


# 主区应有的号码个数（用于把调用方传来的"全量开奖号"收敛回主区）
_MAIN_ZONE_SIZE = {"双色球": 6, "大乐透": 5, "七乐彩": 7}

# 各彩种主区号码范围与每期选出个数（学习/校准共用的单一真源）
# JS-20261211-02：这三个字典原来在 get_digit_adjustments / _update_digit_bias 里各写
# 一遍，改一处漏一处就会让"写侧"和"读侧"用不同的尺子；统一到这里。
_LOT_RANGES = {
    "福彩3D": (0, 9), "排列三": (0, 9), "七星彩": (0, 9),
    "七乐彩": (1, 30), "快乐8": (1, 80), "双色球": (1, 33), "大乐透": (1, 35),
}
_LOT_PICK_SIZES = {"福彩3D": 3, "排列三": 3, "双色球": 6, "大乐透": 5,
                   "七乐彩": 7, "快乐8": 20, "七星彩": 7}



def main_zone_digits(lot, raw):
    """一期开奖号码在「主区口径」下的数字列表（学习用，单一真源）。

    JS-20261208-11：副区（蓝球/后区/特别号）和主区共用数字范围，一旦混进主区
    统计等于给另一套池子的小号系统性加分。实测证据：brain_state 里双色球
    1~16 的命中比 1.592、17~33 只有 0.921，偏差被顶到 1.15 上限——而自动复盘
    （scheduler / GUI）此前正是用 parse_reds 取全量。这里统一成主区口径。
    """
    if lot in _ZONE_LOTS:
        return _split_zone_digits(raw, lot)
    return _split_digits(raw)


def _main_zone_list(lot, actual_nums):
    """把调用方传来的数字列表收敛到主区长度，防御所有历史/未来调用点。

    双色球 6+1、大乐透 5+2、七乐彩 7+1 —— 超出主区长度的尾巴都是副区。
    """
    size = _MAIN_ZONE_SIZE.get(lot)
    if not size or not isinstance(actual_nums, (list, tuple)):
        return list(actual_nums or [])
    return list(actual_nums[:size])


def _expected_hit_rate(lot, pool_size, pick_size):
    """单个号码在开奖中出现的真实概率。

    JS-20261207-04：有放回逐位开奖（3D/排列三/七星彩）不能用
    pick_size/pool_size——七星彩 7 位每位 0~9，某个数字至少出现一次的概率是
    1-(9/10)^7≈0.522，而 7/10=0.7 会把所有偏差压到 0.75、再被 0.85 下限夹平，
    整类学习等于失效。这里按开奖方式分开算，写侧/重算侧共用同一把尺子。
    """
    positional = {"福彩3D": 3, "排列三": 3, "七星彩": 7}
    if lot in positional:
        return 1.0 - (9.0 / 10.0) ** positional[lot]
    return min(1.0, pick_size / max(1, pool_size))

class SmartBrain:
    """智能大脑 - 越跑越稳的自适应预测引擎"""

    # 状态文件路径
    STATE_FILE = None  # 初始化时设置

    def __init__(self, data_dir="金水谣数据"):
        self.data_dir = data_dir
        self.STATE_FILE = os.path.join(data_dir, "brain_state.json")
        self.pred_file = os.path.join(data_dir, "predictions.json")

        # 加载持久化状态
        self.state = self._load_state()

        # 加载复盘数据
        self.history = self._load_history()

        # 跨实例自愈基准时间（_ensure_fresh 据此判定文件是否已更新）
        self._history_loaded_at = self._mtime(self.pred_file)
        self._state_loaded_at = self._mtime(self.STATE_FILE)

        # 线程锁：服务线程化后多实例可能并发写同一个 brain_state.json，串行化防互相覆盖
        self._state_lock = threading.RLock()

        # 消化闸门结果缓存：{彩种: (复盘指纹, verdict)}。复盘不增加就不重复验算。
        self._digest_cache = {}

        logger.info("智能大脑就绪 (学习记录: %d条)", len(self.history))

    def _load_state(self):
        """加载学习状态（持久化）"""
        default = {
            "version": 1,
            "strategy_weights": {},     # {彩种: {方案: 权重}}
            "digit_bias": {},            # {彩种: {数字: 偏差值}}
            "confidence_history": [],    # [{lot, confidence, actual_hits}]
            "total_reviews": 0,
            "learned_review_count": 0,   # 大脑已学习的复盘记录数（链路失配检测用）
            "last_updated": "",
        }
        loaded = safe_load_json(self.STATE_FILE, default=None)
        if loaded:
            for key, val in default.items():
                if key not in loaded:
                    loaded[key] = val
            return loaded
        return default

    def _save_state(self):
        """保存学习状态（原子写入）"""
        try:
            os.makedirs(os.path.dirname(self.STATE_FILE), exist_ok=True)
            safe_write_json(self.STATE_FILE, self.state)
        except Exception as e:
            logger.warning("保存大脑状态失败: %s", e)

    def _load_history(self):
        """加载复盘数据（兼容 list / dict 两种 predictions.json 格式）"""
        recovered = safe_load_json(self.pred_file, default=None)
        if not recovered:
            return []
        # 兼容 dict 格式（按彩种分组的嵌套结构）
        if isinstance(recovered, dict):
            predictions = []
            if "predictions" in recovered:
                for _lot, items in recovered["predictions"].items():
                    if isinstance(items, list):
                        predictions.extend(items)
            else:
                predictions = list(recovered.values())
        elif isinstance(recovered, list):
            predictions = recovered
        else:
            return []
        return [p for p in predictions
                if isinstance(p, dict) and p.get('reviewed') and p.get('hits') is not None]

    def refresh_history(self):
        """刷新历史数据（复盘回写后调用，确保generate使用最新数据）"""
        self.history = self._load_history()

    def _mtime(self, path):
        """取文件 mtime（不存在/异常一律返回 0.0，绝不抛错）。"""
        try:
            return os.path.getmtime(path) if os.path.isfile(path) else 0.0
        except OSError:
            return 0.0

    def _ensure_fresh(self):
        """跨实例自愈：predictions.json / brain_state.json 比内存副本新时自动重载。

        这是「越用越聪明、不空转」的核心 —— 任何长生命周期大脑实例
        （domain 单例、prediction_service 单例）在每次决策前都会借此拿到
        最新数据与最新学习成果，无需外部手动 refresh_history。
        """
        pred_mt = self._mtime(self.pred_file)
        if pred_mt and pred_mt > getattr(self, "_history_loaded_at", 0.0):
            self.history = self._load_history()
            self._history_loaded_at = pred_mt
        state_mt = self._mtime(self.STATE_FILE)
        if state_mt and state_mt > getattr(self, "_state_loaded_at", 0.0):
            self.state = self._load_state()
            self._state_loaded_at = state_mt

    # ================================================================
    # 能力1: 置信度评分
    # ================================================================

    def assess_confidence(self, lot, hot_weights=None, final_hot=None, period=None):
        """评估当前预测的置信度

        决策前先自愈，确保基于最新历史而非陈旧内存副本。

        综合三个维度:
        1. 近期命中率趋势 (40%权重) - 最近10期的命中趋势
        2. 热号稳定性 (30%权重) - 热号分布是否集中
        3. 多策略一致性 (30%权重) - 多种策略是否指向相似号码

        Returns:
            float: 0.0-1.0 的置信度分数
        """
        # 决策前自愈：确保基于最新历史而非陈旧内存副本
        self._ensure_fresh()

        # 维度1: 近期命中率趋势
        trend_score = self._calc_hit_trend(lot)

        # 维度2: 热号稳定性
        stability_score = self._calc_hot_stability(lot, final_hot)

        # 维度3: 多策略一致性
        consistency_score = self._calc_strategy_consistency(lot)

        # 加权综合
        confidence = (trend_score * 0.4 + stability_score * 0.3 + consistency_score * 0.3)
        confidence = max(0.0, min(1.0, confidence))

        # 记录
        # JS-20261211-02：带上期号，否则复盘时无法把「这一期给的分」和「这一期的
        # 真实命中」对上（原记录只有分数、actual_hits 永远是 None，等于从未对账）。
        self.state["confidence_history"].append({
            "lot": lot,
            "period": "" if period is None else str(period),
            "confidence": round(confidence, 3),
            "trend": round(trend_score, 3),
            "stability": round(stability_score, 3),
            "consistency": round(consistency_score, 3),
            "actual_hits": None,
        })
        # 只保留最近100条
        if len(self.state["confidence_history"]) > 100:
            self.state["confidence_history"] = self.state["confidence_history"][-100:]

        logger.info("[%s] 置信度: %.1f%% (趋势%.0f%% + 稳定%.0f%% + 一致%.0f%%)",
                    lot, confidence * 100, trend_score * 100,
                    stability_score * 100, consistency_score * 100)

        return confidence

    def _calc_hit_trend(self, lot, window=10):
        """近期命中率趋势 (0-1)"""
        lot_reviews = [p for p in self.history if p.get('lot') == lot]
        if len(lot_reviews) < 5:
            return 0.5  # 数据不足，中性

        # 按期号分组，取最近window期
        periods = defaultdict(list)
        for p in lot_reviews:
            periods[p.get('period', '')].append(p.get('hits', 0))

        sorted_periods = sorted(periods.keys())[-window:]
        if not sorted_periods:
            return 0.5

        # 每期平均命中
        period_avg = []
        for per in sorted_periods:
            hits_list = periods[per]
            period_avg.append(sum(hits_list) / len(hits_list))

        # 计算趋势：后半段 vs 前半段
        mid = len(period_avg) // 2
        if mid == 0:
            return 0.5

        recent_avg = sum(period_avg[mid:]) / len(period_avg[mid:])
        older_avg = sum(period_avg[:mid]) / len(period_avg[:mid]) if period_avg[:mid] else 0

        if older_avg == 0:
            return 0.8 if recent_avg > 0 else 0.3

        improvement = (recent_avg - older_avg) / max(0.1, older_avg)
        # improvement: -1到+1，映射到0-1
        score = 0.5 + improvement * 0.3
        return max(0.0, min(1.0, score))

    def _calc_hot_stability(self, lot, final_hot):
        """热号稳定性 (0-1) - 热号越集中越稳定"""
        if not final_hot:
            return 0.5

        values = list(final_hot.values())
        if len(values) < 3:
            return 0.5

        # 用变异系数(CV)衡量稳定性：CV越小越稳定
        mean_val = sum(values) / len(values)
        if mean_val == 0:
            return 0.5

        variance = sum((v - mean_val) ** 2 for v in values) / len(values)
        std_val = math.sqrt(variance)
        cv = std_val / mean_val

        # CV范围大约0-3，映射到1-0（越稳定分数越高）
        score = max(0.0, min(1.0, 1.0 - cv * 0.5))
        return score

    def _calc_strategy_consistency(self, lot):
        """多策略一致性 (0-1)"""
        lot_reviews = [p for p in self.history if p.get('lot') == lot]
        if len(lot_reviews) < 10:
            return 0.5

        # 按方案分组的命中率
        scheme_hits = defaultdict(list)
        for p in lot_reviews:
            scheme = p.get('scheme', '默认方案')
            scheme_hits[scheme].append(p.get('hits', 0))

        if len(scheme_hits) < 2:
            return 0.6

        # 如果多种方案的命中率都>0，说明一致性高
        avg_by_scheme = {}
        for scheme, hits in scheme_hits.items():
            avg_by_scheme[scheme] = sum(hits) / len(hits)

        values = list(avg_by_scheme.values())
        # 所有方案都至少有1个命中 = 高一致性
        all_positive = all(v > 0.5 for v in values)
        if all_positive:
            return 0.8 + 0.1 * min(1, len(values) - 2)

        # 部分方案有命中
        positive_ratio = sum(1 for v in values if v > 0.5) / len(values)
        return max(0.2, 0.3 + positive_ratio * 0.5)

    # ================================================================
    # 能力2: 策略权重自适应
    # ================================================================

    def get_strategy_weights(self, lot):
        """获取各方案的推荐权重

        决策前先自愈，确保基于最新历史而非陈旧内存副本。

        Returns:
            dict: {方案名: 权重(0-1)} 如 {"默认方案": 0.45, "智能融合": 0.30, "参考方案": 0.25}
        """
        self._ensure_fresh()
        lot_reviews = [p for p in self.history if p.get('lot') == lot]

        if len(lot_reviews) < 10:
            # 数据不足，使用均等权重
            return {"默认方案": 0.40, "智能融合": 0.30, "参考方案": 0.30}

        # 按方案统计
        scheme_stats = defaultdict(lambda: {'total': 0, 'hits_sum': 0, 'zero_count': 0})
        for p in lot_reviews:
            scheme = p.get('scheme', '默认方案')
            scheme_stats[scheme]['total'] += 1
            scheme_stats[scheme]['hits_sum'] += p.get('hits', 0)
            if p.get('hits', 0) == 0:
                scheme_stats[scheme]['zero_count'] += 1

        # 计算每个方案的综合得分
        scores = {}
        for scheme, stats in scheme_stats.items():
            if stats['total'] < 3:
                continue
            avg_hits = stats['hits_sum'] / stats['total']
            zero_rate = stats['zero_count'] / stats['total']

            # 得分 = 平均命中 * 2 - 零码率惩罚
            score = avg_hits * 2.0 - zero_rate * 0.5
            scores[scheme] = max(0.05, score)

        # 归一化
        total_score = sum(scores.values())
        if total_score == 0:
            return {"默认方案": 0.40, "智能融合": 0.30, "参考方案": 0.30}

        weights = {s: v / total_score for s, v in scores.items()}

        # 确保三种方案都有权重
        for s in ["默认方案", "智能融合", "参考方案"]:
            if s not in weights:
                weights[s] = 0.15
                total_score += 0.15
        # 重新归一化
        total_score = sum(weights.values())
        weights = {s: v / total_score for s, v in weights.items()}

        # 【灵动升级】探索下限 + 滑动混合：开关打开时保证每个方案都有最低权重，
        # 且新旧权重平滑过渡，防止表现好的方案把其它方案权重吃光（塌缩=不再探索）。
        if _dynamic_enabled():
            floor = float(_cfg("SMART_BRAIN_EXPLORATION_FLOOR", 0.10))
            n = len(weights)
            # 下限总和不能超过1，留余量给按表现分配
            floor = min(floor, 0.9 / max(1, n))
            floor_weights = {s: floor for s in weights}
            remain = 1.0 - floor * n
            for s in weights:
                floor_weights[s] += remain * weights[s]
            weights = floor_weights

        # 缓存
        self.state.setdefault("strategy_weights", {})[lot] = weights

        return weights

    def recommend_budget_split(self, lot, total_budget=149):
        """根据策略权重推荐预算分配

        Returns:
            dict: {方案: 预算金额}
        """
        weights = self.get_strategy_weights(lot)

        # 基础预算分配（3个方案）
        split = {}
        remaining = total_budget

        # 默认方案至少占40%预算
        schemes = ["默认方案", "智能融合", "参考方案"]

        for i, scheme in enumerate(schemes):
            if i == len(schemes) - 1:
                split[scheme] = remaining
            else:
                amount = int(remaining * weights.get(scheme, 0.33) / sum(weights.get(s, 0.33) for s in schemes[i:]))
                split[scheme] = max(20, min(amount, remaining - 40))
                remaining -= split[scheme]

        return split

    # ================================================================
    # 能力3: 号码级自我修正
    # ================================================================

    def get_digit_adjustments(self, lot):
        """获取号码级修正权重

        分析历史预测中每个数字的命中偏差:
        - 预测多但命中少 → 降权 (负偏差)
        - 预测少但命中多 → 升权 (正偏差)
        - 遗漏极久的号码 → 升权 (冷号突破)

        决策阶段优先复用复盘学到的精确偏差（基于真实开奖号），避免每次
        从头重算并覆盖学习成果（「旧数据空转」根因修复）。

        Returns:
            dict: {数字: 修正系数(0.5-1.5)}
        """
        self._ensure_fresh()
        lot_reviews = [p for p in self.history if p.get('lot') == lot]

        # 确定号码范围
        rmin, rmax = _LOT_RANGES.get(lot, (1, 35))
        all_digits = list(range(rmin, rmax + 1))

        # 优先复用复盘学到的精确偏差（基于真实开奖号，跨实例可见且最准）
        persisted = self.state.get("digit_bias", {}).get(lot)
        if persisted and len(lot_reviews) >= 20:
            # JS-20261207-01：不再对持久偏差打五折。写侧已用累计样本+窄夹取
            # (0.85~1.15) 控噪，再打五折等于学习成果到决策只剩一半，属双重惩罚。
            # 冷号奖励只作用于"没有学习信号"的号，避免把两条信号混在一格里。
            # JS-20261207-04：读侧必须和写侧用同一把尺子——**单号**累计预测
            # ≥ _MIN_LEARN_SAMPLES 才允许套用学习偏差。旧实现只看"本彩种复盘
            # ≥20 条"，于是老代码留下的噪声偏差（双色球实测 32 个号非 1.0、
            # 5 个顶格 1.15）照样进选号，等于"样本不足不许当规律"只写了一半。
            lot_stat = self.state.get("digit_bias_stat", {}).get(lot, {})
            adjustments = {}
            learned_digits = set()
            for d in all_digits:
                _st = lot_stat.get(str(d)) or [0, 0]
                if int(_st[0]) >= _MIN_LEARN_SAMPLES:
                    learned_digits.add(d)
                    adjustments[d] = float(persisted.get(str(d), 1.0))
                else:
                    adjustments[d] = 1.0
            cold_bonus = self._get_cold_breakthrough(lot, all_digits)
            adjustments = self._digest_gate(lot, adjustments, lot_reviews)
            for d, bonus in cold_bonus.items():
                # 只给"还没有足够学习样本"的号加冷号奖励；已有学习信号的号
                # 不能被冷号奖励覆盖/混淆（两条信号分开计量）。
                if d in learned_digits:
                    continue
                adjustments[d] = min(1.5, adjustments.get(d, 1.0) + bonus)
            # 冷号奖励加上后仍要守住"最强/最弱乘数之比"上限（防压窄号码池）
            try:
                from utils.learning_digest import cap_ratio
                adjustments = cap_ratio(adjustments)
            except Exception as e:
                logger.debug("[%s] 乘数比值封顶失败(降级不封顶): %s", lot, e)
            logger.info("[%s] 号码修正(复用学习偏差): 升权TOP3=%s, 降权TOP3=%s",
                        lot,
                        sorted(adjustments.items(), key=lambda x: -x[1])[:3],
                        sorted(adjustments.items(), key=lambda x: x[1])[:3])
            return adjustments

        if len(lot_reviews) < 20:
            return {d: 1.0 for d in all_digits}

        # 统计每个数字的出现次数和命中次数
        digit_pred_count = defaultdict(int)   # 预测中出现的次数
        digit_hit_count = defaultdict(int)    # 真实命中次数

        for p in lot_reviews:
            pred_digits = set(d for d in _split_zone_digits(p.get('nums', ''), lot) if rmin <= d <= rmax)
            for d in pred_digits:
                digit_pred_count[d] += 1

            # 【灵动升级·真实对账】用 actual 与预测求交集，而不是"假设前 N 个命中"。
            # 只有真正开出的号码才算命中；连写在首位的号没开出就不该被升权。
            actual = p.get('actual')
            if actual:
                actual_digits = set(d for d in _split_zone_digits(actual, lot) if rmin <= d <= rmax)
                for d in pred_digits & actual_digits:
                    digit_hit_count[d] += 1
            elif _dynamic_enabled():
                # 开关打开且有历史，但没有 actual 字段 → 保守不臆测命中（宁可不算，不假账）
                logger.debug("[%s] 复盘记录缺 actual 字段，跳过该条命中统计", lot)

        # 计算偏差
        adjustments = {}
        learned_digits = set()
        for d in all_digits:
            pred_count = digit_pred_count.get(d, 0)
            hit_count = digit_hit_count.get(d, 0)

            # JS-20261203-17：样本不足一律不调。某号只被预测几次时的命中率
            # （如 2/5=40%）全是噪声，却会把权重顶到 1.5，造成系统性偏向。
            # JS-20261207-04：阈值统一到 _MIN_LEARN_SAMPLES（原来这里是 10、
            # 写侧是 20，同一件事两把尺子）。
            if pred_count < _MIN_LEARN_SAMPLES:
                adjustments[d] = 1.0
                continue
            learned_digits.add(d)
            hit_rate = hit_count / pred_count
            # JS-20261203-17：单号被开出的真实概率 = 每期选出的号数 / 号码池大小。
            # 原来写死 3（或 3/池），对 3D 是 0.25（实际 3/10=0.3）、对双色球是 3/33
            # （实际 6/33），基准偏低 → bias 系统性偏高（实测 3D 全部 10 个号都 >1.0）。
            pick_sizes = _LOT_PICK_SIZES
            expected_rate = _expected_hit_rate(
                lot, rmax - rmin + 1, pick_sizes.get(lot, 3))
            if expected_rate == 0:
                expected_rate = 0.05
            bias = hit_rate / max(0.01, expected_rate)
            # JS-20261203-18：中性点必须落在 bias=1（命中率恰好等于随机期望）。
            # 旧式 0.7 + bias*0.5 的中性点是 bias=0.6，等于把所有"正常"的号
            # 一律抬到 1.2 再夹到顶 1.25——实测五个彩种均值全在 1.1~1.2，
            # 即"每个号都被加权"，等于没加权、还白白引入偏向。
            adj = 1.0 + (bias - 1.0) * 0.35
            adjustments[d] = max(0.8, min(1.25, adj))

        # 学到的偏差先原样记账（这是"吃进去的饭"）；能不能用在出号上由闸门另判
        learned_adjustments = dict(adjustments)

        # 冷号突破修正：只给"没有足够学习样本"的号加权，避免两条信号叠加
        adjustments = self._digest_gate(lot, adjustments, lot_reviews)
        cold_bonus = self._get_cold_breakthrough(lot, all_digits)
        for d, bonus in cold_bonus.items():
            if d in learned_digits:
                continue
            adjustments[d] = min(1.5, adjustments.get(d, 1.0) + bonus)
        try:
            from utils.learning_digest import cap_ratio
            adjustments = cap_ratio(adjustments)
        except Exception as e:
            logger.debug("[%s] 乘数比值封顶失败(降级不封顶): %s", lot, e)

        # 缓存「学习记录」而不是「生效值」：闸门今天拒绝，明天证据够了可以直接生效，
        # 不会被一串 1.0 永久覆盖。digit_bias_stat 记录单号样本计数。
        self.state.setdefault("digit_bias", {})[lot] = {
            str(k): round(v, 3) for k, v in learned_adjustments.items()}
        stat = self.state.setdefault("digit_bias_stat", {}).setdefault(lot, {})
        for d in all_digits:
            stat[str(d)] = [digit_pred_count.get(d, 0), digit_hit_count.get(d, 0)]

        logger.info("[%s] 号码修正: 升权TOP3=%s, 降权TOP3=%s",
                    lot,
                    sorted(adjustments.items(), key=lambda x: -x[1])[:3],
                    sorted(adjustments.items(), key=lambda x: x[1])[:3])

        return adjustments

    def _digest_gate(self, lot, adjustments, reviews=None):
        """学习消化闸门：号码偏差必须先通过「样本外检验」才允许影响出号。

        用户原话：「不然智能大脑乱出号，相当于把吃进去的饭没有消化又乱吐出来」。
        闸门做三件事：
          1. 按时间切分：前 70% 复盘学偏差，后 30% 看升权组是否真的更准；
          2. 双侧比例 z + Bonferroni（七个彩种一起测）判显著；
          3. 不显著 → 全部 1.0（学习成果保留在 state 里，只是不许改出号）。
        通过时也不是放开：乘数夹到 ±10%，且全池最强/最弱比 ≤ 1.25。
        """
        try:
            verdict = self._digit_bias_verdict(lot, reviews)
        except Exception as e:  # 闸门自己出错时保守处理，绝不带着异常去改号
            logger.debug("[%s] 消化闸门计算失败，按未通过处理: %s", lot, e)
            verdict = {"lot": lot, "verdict": "error", "reason": "闸门计算异常，保守不生效"}
        if verdict.get("verdict") != "absorbed":
            logger.info("[%s] 学习消化闸门: %s → 本期不改号码权重", lot, verdict.get("reason"))
            return {d: 1.0 for d in (adjustments or {})}
        try:
            from utils.learning_digest import ABSORBED_RANGE, gate_weights
            gated = gate_weights(adjustments, verdict)
            logger.info("[%s] 学习消化闸门: %s → 已放行（±%.0f%%）",
                        lot, verdict.get("reason"), ABSORBED_RANGE * 100)
            return gated
        except Exception as e:
            logger.debug("[%s] 消化闸门放行失败，保守不生效: %s", lot, e)
            return {d: 1.0 for d in (adjustments or {})}

    def _digit_bias_verdict(self, lot, reviews=None):
        """按时间切分检验「号码偏差」本身的样本外有效性（结果按复盘指纹缓存）。"""
        source = reviews if reviews is not None else [
            p for p in self.history if p.get('lot') == lot]
        rows = []
        for p in source:
            actual = p.get('actual')
            if not actual:
                continue
            pred = set(_split_zone_digits(p.get('nums', ''), lot))
            act = set(_split_zone_digits(actual, lot))
            if pred and act:
                rows.append((str(p.get('period', '')), pred, act))
        rows.sort(key=lambda r: r[0])
        fingerprint = (len(rows), rows[0][0] if rows else "",
                       rows[-1][0] if rows else "")
        cached = self._digest_cache.get(lot)
        if cached and cached[0] == fingerprint:
            return cached[1]

        rmin, rmax = _LOT_RANGES.get(lot, (1, 35))
        expected = _expected_hit_rate(
            lot, rmax - rmin + 1, _LOT_PICK_SIZES.get(lot, 3))
        from utils.learning_digest import record, verify_digit_bias
        verdict = verify_digit_bias(lot, rows, expected or 0.05,
                                    num_tests=len(_LOT_RANGES))
        self._digest_cache[lot] = (fingerprint, verdict)
        try:
            record(self.data_dir, lot, "digit_bias", verdict)
        except Exception as e:
            logger.debug("[%s] 学习消化账本写入失败(不影响出号): %s", lot, e)
        return verdict

    def _get_cold_breakthrough(self, lot, all_digits):
        """冷号突破检测：从真实开奖历史算遗漏，只给最冷的 N 个号有限加权。

        【诚实边界】冷号不是"更可能开出"——彩票无记忆。这里只是让长期被忽视、
        可能因盲区而漏选的号码获得一点探索机会，且严格封顶、只给最冷的几个，
        避免把选号拖向"追冷"的赌徒谬误。
        """
        if not _dynamic_enabled():
            return {d: 0.0 for d in all_digits}

        cap = float(_cfg("SMART_BRAIN_COLD_BONUS_CAP", 0.20))
        top_n = int(_cfg("SMART_BRAIN_COLD_TOP_N", 3))
        lot_reviews = [p for p in self.history if p.get('lot') == lot]
        # 至少要有一定样本才谈"遗漏"，否则冷号无意义
        if len(lot_reviews) < 12:
            return {d: 0.0 for d in all_digits}

        # 统计每个号在真实开奖中出现的期号序号（按 period 排序后的位置）
        ordered = sorted(lot_reviews, key=lambda p: str(p.get('period', '')))
        last_seen = {}
        for idx, p in enumerate(ordered):
            actual = p.get('actual')
            if not actual:
                continue
            for d in set(_split_zone_digits(actual, lot)):
                if d in all_digits:
                    last_seen[d] = idx  # 最近一次出现的位置

        total = len(ordered)
        # 遗漏期数 = 当前期 - 最后出现期；从未出现视为最长遗漏
        omission = {d: (total - last_seen[d] if d in last_seen else total + 1) for d in all_digits}

        # 只取最冷的 top_n 个，按遗漏比例给分，封顶 cap
        coldest = sorted(all_digits, key=lambda d: -omission[d])[:top_n]
        max_om = max(omission.values()) or 1
        bonus = {d: 0.0 for d in all_digits}
        for d in coldest:
            bonus[d] = round(cap * (omission[d] / max_om), 3)
        return bonus

    def catch_up_learning(self, dry_run=False):
        """欠账补学：把大脑还没学过的历史复盘一次性消化掉。

        【口径】learned_review_count 是"已学复盘条数"；history 是全部已复盘记录。
        差值即欠账。补学按真实开奖号更新 digit_bias，然后把计数对齐到 history 长度。

        Args:
            dry_run: True 只算不落盘（给体检/预览用），False 真正补学并保存。

        Returns:
            dict: {lag, learned, skipped, ...}
        """
        if not _dynamic_enabled():
            return {"lag": 0, "learned": 0, "skipped": True, "reason": "动态总开关关闭"}

        with self._state_lock:
            self._ensure_fresh()
            learned = int(self.state.get("learned_review_count", 0) or 0)
            total = len(self.history)
            lag = max(0, total - learned)
            if lag == 0:
                return {"lag": 0, "learned": 0, "skipped": False, "reason": "无欠账"}
            if dry_run:
                return {"lag": lag, "learned": 0, "skipped": False, "reason": "dry_run预览"}

            # 真正补学：从学过的那条之后开始，逐条用真实开奖号更新偏差
            pending = self.history[learned:]
            done = 0
            for p in pending:
                lot = p.get('lot', '')
                actual = _split_zone_digits(p.get('actual', ''), lot)
                if not actual:
                    continue
                self._update_digit_bias(lot, [p], actual)
                done += 1

            self.state["learned_review_count"] = total
            # JS-20261205-24：此前误赋 str(total)（计数），界面显示"最近 5013"。
            # last_updated 语义是"最后更新时间"，必须写真实时间戳。
            self.state["last_updated"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            self._save_state()
            self._state_loaded_at = self._mtime(self.STATE_FILE)
            logger.info("欠账补学完成：消化 %d 条，计数对齐 %d", done, total)
            return {"lag": 0, "learned": done, "skipped": False, "reason": "补学完成"}

    def rebuild_digit_bias(self, save=True):
        """按当前公式从历史复盘重建号码偏差（口径变更/脏数据修复专用）。

        为什么需要它：`digit_bias_stat` 是后加的字段，历史学习成果没有样本计数，
        读侧无法判断"这条偏差可不可信"。而 `_split_digits` 又修过两次（两位数
        被拆成个位、'+' 主区号被漏掉），旧偏差是用错口径算出来的。唯一可靠的
        做法是从历史复盘按当前公式重放一遍，让偏差和样本计数同源。

        Args:
            save: 是否落盘（False 用于预览）。

        Returns:
            dict: {"replayed": 重放条数, "lots": {彩种: 条数}}
        """
        with self._state_lock:
            self.refresh_history()
            self.state["digit_bias"] = {}
            self.state["digit_bias_stat"] = {}
            replayed = 0
            lots = {}
            for p in self.history:
                if not p.get("reviewed"):
                    continue
                lot = p.get("lot", "")
                actual = _split_zone_digits(p.get("actual", ""), lot)
                if not actual:
                    continue
                self._update_digit_bias(lot, [p], actual)
                replayed += 1
                lots[lot] = lots.get(lot, 0) + 1
            # 口径：已学习数 = 已复盘记录数（history 只含 reviewed 且带 hits 的记录）。
            # 这里必须用 len(self.history) 而不是 replayed：个别复盘记录开奖号解析
            # 不出来时不会被重放，但它们"已经处理过了"，若不计入就会让
            # probe_linkage 永远报"学习滞后 N 条"——那是新的假红。
            self.state["learned_review_count"] = len(self.history)
            self.state["last_updated"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            if save:
                self._save_state()
                self._state_loaded_at = self._mtime(self.STATE_FILE)
            logger.info("号码偏差重建完成：重放 %d 条，彩种分布 %s", replayed, lots)
            return {"replayed": replayed, "lots": lots}

    # ================================================================
    # 学习更新（复盘后调用）
    # ================================================================

    def learn_from_review(self, lot, predictions, actual_nums):
        """复盘后学习更新

        Args:
            lot: 彩种名
            predictions: 本期所有预测 [{nums, type, scheme, hits}]
            actual_nums: 实际开奖号码列表
        """
        with self._state_lock:
            self.state["total_reviews"] = self.state.get("total_reviews", 0) + 1
            self.state["last_updated"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

            # JS-20261208-11：只学主区。定时任务/GUI 复盘传的是全量开奖号（含蓝球/
            # 后区/特别号），不收敛就会把副区小号算成主区命中，偏差被顶到 1.15。
            actual_nums = _main_zone_list(lot, actual_nums)

            # 更新号码偏差
            self._update_digit_bias(lot, predictions, actual_nums)

            # JS-20261211-02：把这一期给出的「置信度」与真实结果回填对上账，
            # 否则置信度永远自我循环、无法证明高分对应高命中。
            _filled = self._backfill_confidence(lot, predictions, actual_nums)
            if _filled:
                logger.info("[%s] 置信度回填 %d 条（用于校准）", lot, _filled)

            # 关键修复：学习后立即刷新内存历史，使同一实例的后续决策即时用上新数据
            self.refresh_history()

            # JS-20261207-06：计数必须对齐"真实复盘总数"，不能只做累加。
            # 桌面复盘与定时任务会各学一次同一批，旧写法 += len(predictions)
            # 每次都加，台账被顶到真实值之上（实测 5084 > 真实 5069）；
            # 而 probe_linkage 算的是 total_reviewed - learned，一旦 learned 超前，
            # 学习滞后就永远算 0 —— 大脑停学也报"健康"，这是最隐蔽的假绿。
            _prev_learned = int(self.state.get("learned_review_count", 0) or 0)
            self.state["learned_review_count"] = min(
                _prev_learned + len(predictions), len(self.history))

            # 每次复盘都保存状态（确保重启不丢失学习成果）
            self._save_state()
            logger.info("智能大脑学习状态已保存 (累计%d次复盘)", self.state["total_reviews"])

    def _backfill_confidence(self, lot, predictions, actual_nums):
        """把本期的置信度记录回填真实命中（学习闭环的最后一段）。

        JS-20261211-02：置信度此前只会被写进 state、从不回填结果——实测 100 条记录
        里 actual_hits 全为 None，等于"自己打分自己信"，无法证明高分对应高命中。
        这里按「同彩种 + 同期号 + 尚未回填」精确回填；老记录没有期号时，只回填
        最近 len(predictions) 条（保守：宁可少填，不填错）。
        """
        if not predictions:
            return 0
        hist = self.state.get("confidence_history") or []
        if not hist:
            return 0
        rmin, rmax = _LOT_RANGES.get(lot, (1, 35))
        pool = max(1, rmax - rmin + 1)
        size = _MAIN_ZONE_SIZE.get(lot) or len(_main_zone_list(lot, actual_nums)) or 1
        hits_vals = [float(p.get("hits", 0) or 0) for p in predictions]
        mean_hits = sum(hits_vals) / len(hits_vals)
        period = str(predictions[0].get("period", "") or "")
        filled = 0
        for rec in reversed(hist):
            if filled >= len(predictions):
                break
            if rec.get("lot") != lot or rec.get("actual_hits") is not None:
                continue
            rec_period = str(rec.get("period", "") or "")
            if period and rec_period and rec_period != period:
                continue
            rec["actual_hits"] = round(mean_hits, 3)
            rec["hit_rate"] = round(mean_hits / max(1, size), 4)
            # JS-20261211-03：基准不能用 size/pool。逐位开奖（3D/排列三/七星彩）
            # 允许重复号，正确概率是 1-(9/10)^n（七星彩 0.522，不是 7/10=0.7），
            # 用错基准会让"置信度 vs 命中率"的校准整体偏移。
            rec["baseline_rate"] = round(
                _expected_hit_rate(lot, pool, size), 4)
            filled += 1
        return filled

    def confidence_calibration(self, lot=None):
        """置信度校准：高分到底有没有对应高命中？没证据就不许拿它改出号。

        返回 dict：
          n       已回填样本数
          r       置信度与命中率的相关系数（样本不足/无波动时为 None）
          gap     高分组平均命中率 − 低分组平均命中率（比 r 更直白）
          usable  是否「有区分度且统计显著」——只有 True 才允许拿它调热号
          verdict 一句人话结论
        """
        self._ensure_fresh()
        pairs = []
        for c in (self.state.get("confidence_history") or []):
            if lot and c.get("lot") != lot:
                continue
            conf = c.get("confidence")
            rate = c.get("hit_rate")
            if conf is None or rate is None:
                continue
            pairs.append((float(conf), float(rate)))
        n = len(pairs)
        if n < 30:
            return {"n": n, "r": None, "gap": None, "usable": False,
                    "verdict": "样本不足（%d/30），置信度暂不可用于调号" % n}
        xs = [p[0] for p in pairs]
        ys = [p[1] for p in pairs]
        mx = sum(xs) / n
        my = sum(ys) / n
        cov = sum((x - mx) * (y - my) for x, y in pairs)
        vx = math.sqrt(sum((x - mx) ** 2 for x in xs))
        vy = math.sqrt(sum((y - my) ** 2 for y in ys))
        r = cov / (vx * vy) if vx > 1e-12 and vy > 1e-12 else 0.0
        if abs(r) >= 1.0:
            t = float("inf")
        else:
            t = r * math.sqrt((n - 2) / max(1e-12, 1 - r * r))
        order = sorted(pairs, key=lambda p: p[0])
        half = max(1, n // 2)
        low = sum(p[1] for p in order[:half]) / half
        high = sum(p[1] for p in order[-half:]) / half
        gap = high - low
        usable = bool(r > 0 and t > 2.0 and gap > 0)
        if usable:
            verdict = ("有区分度（r=%+.2f, t=%.1f, 高分组命中率高 %.1f 个百分点），可用于调号"
                       % (r, t, gap * 100))
        elif r > 0:
            verdict = "方向对但不显著（r=%+.2f, t=%.1f），置信度不能用来改出号" % (r, t)
        else:
            verdict = "无区分度（r=%+.2f），置信度不能用来改出号" % r
        return {"n": n, "r": round(r, 3), "t": round(t, 2), "gap": round(gap, 4),
                "usable": usable, "verdict": verdict}

    def confidence_damping_allowed(self, lot):
        """低置信度是否允许收敛热号：没通过校准就不许（拿噪声改出号 = 有害）。"""
        cal = self.confidence_calibration(lot)
        return bool(cal.get("usable")), cal

    def learning_gate_status(self, lot):
        """给界面/日志看的闸门结论（只读、带缓存）。"""
        self._ensure_fresh()
        reviews = [p for p in self.history if p.get('lot') == lot]
        return self._digit_bias_verdict(lot, reviews)

    def gate_summary(self, lots=None):
        """跨彩种的闸门结论汇总（给界面看，只读）。"""
        out = {"total": 0, "absorbed": 0, "rejected": 0, "insufficient": 0}
        for lot in (lots or list(_LOT_RANGES)):
            try:
                v = self.learning_gate_status(lot)
            except Exception:
                v = {"verdict": "insufficient"}
            out["total"] += 1
            key = v.get("verdict") if v.get("verdict") in out else "insufficient"
            out[key] += 1
        return out

    def _update_digit_bias(self, lot, predictions, actual_nums):
        """更新号码偏差"""
        if not actual_nums:
            return

        actual_set = set(actual_nums)
        pred_all_digits = defaultdict(int)
        pred_hit_digits = defaultdict(int)

        # 只统计落在彩种合法号码范围内的号，杜绝 612 这种越界脏 key
        rmin, rmax = _LOT_RANGES.get(lot, (0, 9))

        for p in predictions:
            nums_str = p.get('nums', '')
            digits = [d for d in _split_zone_digits(nums_str, lot) if rmin <= d <= rmax]
            for d in digits:
                pred_all_digits[d] += 1
                if d in actual_set:
                    pred_hit_digits[d] += 1

        # 记录偏差
        lot_bias = self.state.setdefault("digit_bias", {}).setdefault(lot, {})
        # JS-20261207-01：样本量必须用**累计**，不能用"本次这一批里同号出现几次"。
        # 旧口径 pred 是单期计数（大乐透单期最多 10 次），门槛 pred>=10 几乎不可达，
        # 于是每期都走"旧值×0.9+1.0×0.1"，把学到的偏差一路擦回 1.0——实测大乐透
        # 28 个 key、快乐8 68 个 key 全部 1.000，整条学习通道空转。
        lot_stat = self.state.setdefault("digit_bias_stat", {}).setdefault(lot, {})
        for d in set(list(pred_all_digits.keys()) + list(actual_nums)):
            pred = pred_all_digits.get(d, 0)
            hit = pred_hit_digits.get(d, 0)

            _prev = lot_stat.get(str(d)) or [0, 0]
            _total_pred = int(_prev[0]) + pred
            _total_hit = int(_prev[1]) + hit
            lot_stat[str(d)] = [_total_pred, _total_hit]

            # 期望中奖率
            rmin, rmax = _LOT_RANGES.get(lot, (0, 9))

            pool_size = rmax - rmin + 1
            pick_size = len(actual_nums) if actual_nums else 3
            expected = _expected_hit_rate(lot, pool_size, pick_size)

            # JS-20261207-04：固定学习率（old*0.8+ratio*0.2）在样本很少时也会
            # 快速追着噪声跑——大乐透每号中位样本仅 52，命中率标准误约 0.05，
            # 折算成偏差噪声约 ±0.34，远大于 ±15% 的夹取范围，等于把噪声当规律。
            # 改为「按样本量收缩」：1 + (ratio-1) * n/(n+K)，n 越小越贴近 1.0，
            # 只有证据足够多才相信实测偏差。公式只用累计计数，重放幂等。
            if _total_pred <= 0:
                new_bias = 1.0
            else:
                ratio = (_total_hit / _total_pred) / max(0.01, expected)
                weight = _total_pred / (_total_pred + _SHRINK_K)
                new_bias = 1.0 + (ratio - 1.0) * weight
            new_bias = max(0.85, min(1.15, new_bias))

            lot_bias[str(d)] = round(new_bias, 3)

    # ================================================================
    # 辅助方法
    # ================================================================

    def get_confidence_level(self, lot, hot_weights=None, final_hot=None):
        """获取置信度等级和对应建议"""
        conf = self.assess_confidence(lot, hot_weights, final_hot)

        if conf >= 0.7:
            return "HIGH", conf, "高置信 - 可适当扩大覆盖"
        elif conf >= 0.5:
            return "MEDIUM", conf, "中置信 - 标准策略"
        else:
            return "LOW", conf, "低置信 - 保守策略，缩窄范围"

    def get_status_report(self):
        """获取智能大脑状态报告"""
        return {
            "total_reviews": self.state.get("total_reviews", 0),
            "history_size": len(self.history),
            "saved_strategy_weights": self.state.get("strategy_weights", {}),
            "digit_bias_lots": list(self.state.get("digit_bias", {}).keys()),
            "confidence_records": len(self.state.get("confidence_history", [])),
        }
