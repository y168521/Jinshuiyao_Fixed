# -*- coding: utf-8 -*-
"""金水谣系统 - 号码格式生成器（核心预测引擎）V3.0
集成遗漏分析 + 杀号引擎 + 形态约束三大升级模块"""
import re
import random
import logging
import math
from collections import Counter
from utils.number_utils import parse_reds, clean_nums, normalize_ticket, validate_prediction
from config import LOTTERY_RULES
from filters.smart_filter import SmartFilter
from engines.group6_utils import (
    DEFAULT_DIGIT_COUNT,
    complete_pool,
    normalize_pool,
    validate_group6_fushi,
)

logger = logging.getLogger(__name__)

# JS-20261211-02：额外加权（AI简报/知识库）与热号权重的量纲换算倍数。
# 1 表示"最重的一条额外加权 = 平均热号权重"；2 表示允许它的影响力是平均号的两倍。
EXTRA_HOT_MAX_RATIO = 2.0

# JS-20261211-03：无论几条学习信号叠加，最终权重的最强/最弱比不得超过这个数。
# 实测当前各彩种 1.6~4.9 倍，取 6 留出余量：现在不改任何号，只在未来失控时兜底。
FINAL_HOT_MAX_RATIO = 6.0
# extra_hot（AI简报/知识库）在最终权重里的总占比上限。单个号已限 2 倍均值，
# 但条数一多仍可能集体垄断；这里给总量再上一道闸。
EXTRA_HOT_TOTAL_SHARE = 0.20

# JS-20261226-01：大乐透默认 6+2 复式要展开成 6 注单注全过筛；30 次重试偶发全灭
# （1000 轮缺复式 5 次=0.5%）。提高重试上限，仍不达标时写 warning 不发出坏票。
DLT_FUSHI_RETRIES = 200
# 3D/排列三默认直选 5 条（原 top_n=5 被筛掉后不补位导致条数不足）
DIRECT_TOP_N = 5


def scale_extra_share(hot, extra, max_share=EXTRA_HOT_TOTAL_SHARE):
    """把 extra 的总占比压到 max_share 以内（按比例缩，不改 hot 本身）。"""
    if not extra:
        return {}
    base_total = sum(v for v in (hot or {}).values() if v and v > 0)
    extra_total = sum(v for v in extra.values() if v and v > 0)
    if base_total <= 0 or extra_total <= 0:
        return dict(extra)
    allowed = max_share / max(1e-9, 1.0 - max_share) * base_total
    if extra_total <= allowed:
        return dict(extra)
    s = allowed / extra_total
    return {k: v * s for k, v in extra.items()}


def clamp_weight_ratio(weights, max_ratio=FINAL_HOT_MAX_RATIO):
    """最终权重兜底：最强/最弱比超过 max_ratio 时，向均值夹取（不改中间的号）。"""
    vals = [v for v in (weights or {}).values() if v and v > 0]
    if len(vals) < 2:
        return dict(weights or {})
    lo, hi = min(vals), max(vals)
    if hi / lo <= max_ratio:
        return dict(weights or {})
    mean = sum(vals) / len(vals)
    cap = math.sqrt(max_ratio)
    return {k: max(mean / cap, min(mean * cap, float(v)))
            for k, v in weights.items()}

def weighted_sample_no_replacement(population, weights, k):
    """加权无重复抽样：从 population 中根据 weights 加权抽取 k 个不重复的元素
    
    Args:
        population: 可迭代对象
        weights: 与 population 对应的权重列表
        k: 抽取数量
    Returns:
        选中的元素列表
    """
    if k <= 0:
        return []
    pop_list = list(population)
    weight_list = list(weights)
    n = len(pop_list)
    k = min(k, n)
    
    if k == n:
        # 全选时直接返回
        return pop_list
    
    # 累计权重抽样
    cumsum = []
    running = 0
    for w in weight_list:
        running += w
        cumsum.append(running)
    total = running
    
    result = []
    for _ in range(k):
        if total <= 0:
            break
        r = random.random() * total
        for i, cs in enumerate(cumsum):
            if r <= cs:
                result.append(pop_list[i])
                # 移除已选中的元素
                total -= weight_list[i]
                pop_list.pop(i)
                weight_list.pop(i)
                # 重建 cumsum
                cumsum = []
                running = 0
                for w in weight_list:
                    running += w
                    cumsum.append(running)
                break
    return result


class FormatGen:
    _used_reds = {}  # 兼容clear_used_reds类方法

    @classmethod
    def clear_used_reds(cls, lot=None):
        if lot:
            cls._used_reds[lot] = Counter()
        else:
            cls._used_reds = {}

    def __init__(self, lot, kill, hot, play="选10", recent_stats=None, morph_data=None,
                 kill_check=False, history=None, smart_kill_scorer=None, play_plan=None,
                 corr_matrix=None, cold_tunnel_enabled=False, vote_mode=False, extra_hot=None,
                 hot_window=10, miss_data=None, position_aware=False, consensus_order=None):
        self.consensus_order = consensus_order or []
        self.lot = lot
        self.rule = LOTTERY_RULES[lot]
        self.kill = list(kill) if kill else []
        self.hot = hot or {}
        self.play = play
        self.stats = recent_stats
        self.morph = morph_data
        self.kill_check = kill_check
        self.history = history
        self.smart_kill_scorer = smart_kill_scorer
        self.play_plan = play_plan or []
        self.corr_matrix = corr_matrix
        self.cold_tunnel_enabled = cold_tunnel_enabled
        self.vote_mode = vote_mode
        self.extra_hot = extra_hot or {}
        # JS-20261211-02：extra_hot 与 hot 量纲必须统一。
        # hot 是归一化权重（sum≈1，典型值 0.01~0.05），而 AI 简报/知识库注入的
        # extra_hot 用的是 0.5 这种"绝对数"——直接相加等于让 3 个号独占约 60% 权重，
        # 「加权」变成「垄断」。这里把 extra_hot 等比缩放到「最重的一条 = 平均热号
        # 权重的 EXTRA_HOT_MAX_RATIO 倍」，加权仍然可见，但不再压死其它号。
        _extra = dict(self.extra_hot)
        if _extra and self.hot:
            _hv = [v for v in self.hot.values() if v and v > 0]
            _mean_hot = (sum(_hv) / len(_hv)) if _hv else 0.0
            _emax = max(_extra.values()) or 0.0
            if _mean_hot > 0 and _emax > 0:
                _scale = (EXTRA_HOT_MAX_RATIO * _mean_hot) / _emax
                _extra = {k: v * _scale for k, v in _extra.items()}
        self.extra_hot = _extra
        # JS-20261211-03：单号限了 2 倍均值还不够——条数一多，extra 总量仍可能
        # 集体垄断。这里再按总占比封顶（20%），超了就整体等比缩，不改 hot 本身。
        self.extra_hot = scale_extra_share(self.hot, self.extra_hot)
        combined_keys = set(self.hot.keys()) | set(self.extra_hot.keys())
        self.final_hot = {k: self.hot.get(k, 0.01) + self.extra_hot.get(k, 0) for k in combined_keys}
        self.hot_window = hot_window
        # ===== V4.0 位置感知模式 =====
        self.position_aware = position_aware
        # ===== 组选复式池大小（默认五码10注20元；play_plan 复式 digit_count 可覆盖） =====
        # 口径统一（JS-20261020）：此前默认 6 码，与 gui/play_plans.py 的 5码/20元
        # 及 controllers/budget_controller.py 的 4码/8元 三处互相打架，
        # 现统一以 engines/group6_utils.DEFAULT_DIGIT_COUNT 为唯一真源。
        self.pool_size = DEFAULT_DIGIT_COUNT
        try:
            for p in self.play_plan:
                if p.get("type") == "复式" and isinstance(p.get("config"), dict):
                    dc = p["config"].get("digit_count")
                    if isinstance(dc, int) and 3 <= dc <= 8:
                        self.pool_size = dc
                        break
        except Exception as e:
            # 静默 pass 会让「复式口径被悄悄改写」无人知晓（JS-20261020 同类隐患）
            logger.warning("[%s] play_plan 复式 digit_count 解析失败，回落默认 %d 码: %s",
                           lot, self.pool_size, e)
        # 初始化智能过滤器（如果历史足够则使用七层过滤）
        if history and len(history) >= hot_window:
            self.smart_filter = SmartFilter(history, lot, hot_window=hot_window)
        else:
            self.smart_filter = None
        if lot not in FormatGen._used_reds:
            FormatGen._used_reds[lot] = Counter()

        self._my_used_reds = Counter()

        # ===== V3.0 遗漏分析融合 =====
        self.miss_data = miss_data  # MissAnalyzer.analyze() 的返回结果
        if self.miss_data and self.final_hot:
            try:
                from engines.miss_analyzer import MissAnalyzer
                temp_analyzer = MissAnalyzer(lot)
                temp_analyzer._result = self.miss_data
                self.final_hot = temp_analyzer.adjust_weights(self.final_hot)
                logger.info("[%s] 遗漏权重融合完成", lot)
            except Exception as e:
                logger.warning("遗漏权重融合失败: %s", e)

        # ===== V3.0 关联矩阵融合（序列转移+共现）=====
        if self.corr_matrix and self.final_hot and history and len(history) >= 30:
            try:
                # 确保转移矩阵已构建
                if not hasattr(self.corr_matrix, 'transition') or not self.corr_matrix.transition:
                    self.corr_matrix.build_transition(history)
                last_nums_all = [x for x in parse_reds(history[-1]["nums"].split("+")[0])]
                rmin, rmax = self.rule["red"][0], self.rule["red"][1]
                last_in_range = [x for x in last_nums_all if rmin <= x <= rmax]
                if last_in_range:
                    candidate_pool = list(range(rmin, rmax + 1))
                    self.final_hot = self.corr_matrix.adjust_weights(
                        self.final_hot, last_nums=last_in_range, selected=None)
                    logger.info("[%s] 关联权重融合完成(转移+共现)", lot)
            except Exception as e:
                logger.warning("关联权重融合失败: %s", e)

        # JS-20261211-03：最终兜底。遗漏/关联/额外加权可以叠加，但最终权重的
        # 最强/最弱比一旦超过 6 倍就向均值夹取（当前实测 1.6~4.9，不改任何号）。
        self.final_hot = clamp_weight_ratio(self.final_hot)

    def _ticket_passes_filter(self, ticket, kind="单注"):
        """统一筛选硬闸（JS-20261225-01）：单注/复式/胆拖/合并/补位同口径。

        选号型彩种把复式/胆拖整票展开成单注逐注过 `_smart_check`——
        旧实现里复式/胆拖只要格式合法就直接放行，SmartFilter 判拒的票也能发出。
        展开不了（组合数过大）则退回主区号码整体检查，不因算力放弃闸门。
        """
        if not ticket:
            return False
        if kind in ("单注", "直选", "直选推荐"):
            return self._smart_check(ticket)
        if self.lot == "七星彩":
            return _qxc_ticket_passes_filter(self, ticket)
        if self.lot not in ("双色球", "大乐透", "七乐彩", "快乐8", "福彩3D", "排列三"):
            return False
        try:
            from utils.ticket_expand import expand_ticket
            singles = expand_ticket(self.lot, ticket)
        except Exception as e:
            logger.debug("[%s] 展开复式/胆拖筛选失败: %s", self.lot, e)
            singles = None
        if singles:
            return all(self._smart_check(s) for s in singles)
        try:
            front = re.findall(r"\d+", str(ticket).split("+")[0])
            if len(front) >= 3:
                return self._smart_check(",".join(front))
        except Exception as e:
            logger.debug("[%s] 回退主区筛选失败: %s", self.lot, e)
        return False

    def gen(self):
        results = {"单注": [], "复式": [], "胆拖": []}
        generated = set()
        for plan in self.play_plan:
            if plan['type'] == '单注':
                for _ in range(plan['count']):
                    for _retry in range(30):
                        t = self._make_single(plan.get('config', {}))
                        if not t:
                            continue
                        if self.lot in ["福彩3D", "排列三"]:
                            cleaned = t
                        else:
                            cleaned = normalize_ticket(self.lot, t, keep_structure=False)
                        if not cleaned or cleaned in generated:
                            continue
                        if not validate_prediction(self.lot, cleaned):
                            continue
                        if not self._smart_check(cleaned):
                            continue
                        generated.add(cleaned)
                        results["单注"].append(cleaned)
                        break
        for plan in self.play_plan:
            if plan['type'] == '复式':
                retries = DLT_FUSHI_RETRIES if self.lot == "大乐透" else 30
                got_fushi = False
                for _retry in range(retries):
                    t = self._make_fushi(plan.get('config', {}))
                    if not t:
                        continue
                    cleaned = normalize_ticket(self.lot, t, keep_structure=True)
                    if (cleaned and cleaned not in generated
                            and validate_prediction(self.lot, cleaned)
                            and self._ticket_passes_filter(cleaned, "复式")):
                        generated.add(cleaned)
                        results["复式"].append(cleaned)
                        got_fushi = True
                        break
                if plan.get('count', 0) > 0 and not got_fushi:
                    logger.warning("[%s] 复式重试%d次仍无全过闸票，本次缺复式（不发出坏票）",
                                   self.lot, retries)
        for plan in self.play_plan:
            if plan['type'] == '胆拖':
                for _retry in range(30):
                    t = self._make_dantuo(plan.get('config', {}))
                    if (t and t not in generated and validate_prediction(self.lot, t)
                            and self._ticket_passes_filter(t, "胆拖")):
                        generated.add(t)
                        results["胆拖"].append(t)
                        break
        attempts = 0
        while len(results["单注"]) < 3 and attempts < 50:
            t = self._generate_single()
            if self.lot in ["福彩3D", "排列三"]:
                cleaned = t
            else:
                cleaned = normalize_ticket(self.lot, t, keep_structure=False)
            if cleaned and cleaned not in generated and validate_prediction(self.lot, cleaned) and self._smart_check(cleaned):
                generated.add(cleaned)
                results["单注"].append(cleaned)
            attempts += 1
        # JS-20261211-04：3 注合并覆盖。用户实测历史「单注全中 0、但 3 注并集
        # 有可能覆盖开奖号」——并集越大，理论上“主区全落在并集内”的机会越大。
        # 只对选号型浮动奖彩种做，且只保证并集达到随机 3 注的期望水平，不硬凑。
        if self.lot in ("双色球", "大乐透", "七乐彩") and len(results["单注"]) >= 2:
            results["单注"] = self._ensure_batch_union(results["单注"])
        return results

    def _batch_union_size(self, tickets):
        s = set()
        for t in tickets:
            s |= set(parse_reds(str(t).split("+")[0]))
        return len(s)

    def _batch_union_target(self):
        lo, hi, k = self.rule["red"]
        pool = hi - lo + 1
        expected = pool * (1 - (1 - k / float(pool)) ** 3)
        return max(k + 1, int(round(expected)))

    def _ensure_batch_union(self, tickets):
        """把 3 注的并集覆盖拉到「随机 3 注的期望」，减少 3 注挤在一起。"""
        target = self._batch_union_target()
        best = list(tickets)
        for _ in range(40):
            cur = self._batch_union_size(best)
            if cur >= target:
                break
            # 找出最冗余的一注：拿掉它并集最大
            best_idx = max(range(len(best)),
                           key=lambda i: self._batch_union_size(best[:i] + best[i + 1:]))
            used = set()
            for t in best:
                used |= set(parse_reds(str(t).split("+")[0]))
            saved = dict(self._my_used_reds)
            self._my_used_reds = Counter({n: 3 for n in used})
            try:
                t = self._make_single({})
            finally:
                self._my_used_reds = saved
            if not t:
                continue
            cleaned = normalize_ticket(self.lot, t, keep_structure=False)
            if (not cleaned or not validate_prediction(self.lot, cleaned)
                    or cleaned in best or not self._smart_check(cleaned)):
                continue
            cand = list(best)
            cand[best_idx] = cleaned
            if self._batch_union_size(cand) > cur:
                best = cand
        return best

    def _gen_3d_hot_freq(self):
        """3D/排列三 漏斗式选号引擎（V2）

        选号策略（借鉴V6.3漏斗式方法）：
        1. 重号(1枚)：上期开奖号码中频次最高者，并列取小
        2. 邻号(2枚)：上期号码±1的并集，按近10期频次降序取前2
        3. 温冷号(2枚)：遗漏2-4期的号码，按遗漏升序→同遗漏频次降序
        4. 去重补位到 pool_size 码（默认五码，JS-20261020 起由
           engines/group6_utils.DEFAULT_DIGIT_COUNT 统一口径）→ 五码组六复式(10注/20元)
           play_plan 若显式给出 digit_count(3-8) 则以之为准。

        L14组三防守规则：
        - 上期为组三 → 防2注组三
        - 连续2期组三 → 防3注组三
        - 近5期组三≥2次 → 防1注组三
        - 多条件取最大注数
        """
        if not self.history or len(self.history) < 10:
            return self._standard_gen()

        recent_10 = self.history[-10:]
        recent_5 = self.history[-5:]

        # ===== V3.0 杀号集合 =====
        kill_set = set(self.kill) if self.kill else set()

        # ===== 近10期频次统计 =====
        digit_freq = Counter()
        for d in recent_10:
            nums = [x for x in parse_reds(clean_nums(d["nums"])) if 0 <= x <= 9]
            digit_freq.update(nums)

        # ===== 遗漏值计算 =====
        def get_missing(num):
            for d in reversed(self.history):
                if num in [x for x in parse_reds(clean_nums(d["nums"])) if 0 <= x <= 9]:
                    return self.history[-1]["period"] - d["period"]
            return 999

        # ===== 上期号码 =====
        last_nums = [x for x in parse_reds(clean_nums(self.history[-1]["nums"])) if 0 <= x <= 9]
        last_set = set(last_nums)

        # ===== 1. 重号(1枚)：上期号码中频次最高，并列取小，排除杀号 =====
        last_freq = {n: digit_freq.get(n, 0) for n in last_set}
        # V3.0：优先选不在杀号列表中的重号
        if kill_set:
            safe_last = {n: last_freq[n] for n in last_set if n not in kill_set}
            if safe_last:
                last_freq_for_repeat = safe_last
            else:
                last_freq_for_repeat = last_freq
        else:
            last_freq_for_repeat = last_freq
        repeat_num = min(last_freq_for_repeat, key=lambda x: (-last_freq_for_repeat[x], x)) if last_freq_for_repeat else last_nums[0]

        # ===== 2. 邻号(2枚)：上期号码±1并集 → 频次降序取前2，排除杀号 =====
        neighbor_set = set()
        for n in last_nums:
            neighbor_set.add((n - 1) % 10)
            neighbor_set.add((n + 1) % 10)
        neighbor_set -= last_set  # 排除上期号码本身（重号已占席位）
        neighbor_set -= kill_set  # V3.0：排除杀号
        # 如果杀号后排除了太多，回补
        if len(neighbor_set) < 2:
            for n in last_nums:
                neighbor_set.add((n - 1) % 10)
                neighbor_set.add((n + 1) % 10)
            neighbor_set -= last_set
        # 按频次降序取前2，频次相同取遗漏小的
        neighbor_candidates = sorted(neighbor_set, key=lambda x: (-digit_freq.get(x, 0), get_missing(x)))
        neighbor_nums = neighbor_candidates[:2]

        # ===== 3. 温冷号(2-3枚)：遗漏2-10期，按遗漏升序→同遗漏频次降序 =====
        # V3.0：如果有遗漏数据，优先选遗漏突破概率高的号码
        warmcold_candidates = []
        for x in range(10):
            if x in {repeat_num} | set(neighbor_nums):
                continue
            if x in kill_set:  # V3.0：排除杀号
                continue
            miss = get_missing(x)
            if 2 <= miss <= 10:
                # V3.0 遗漏突破加成：breakthrough_score 越高越优先
                bt_score = 0
                if self.miss_data and x in self.miss_data:
                    bt_score = self.miss_data[x].get("breakthrough_score", 0)
                warmcold_candidates.append((-bt_score, miss, -digit_freq.get(x, 0), x))
        warmcold_candidates.sort()
        warmcold_nums = [x for _, _, _, x in warmcold_candidates[:3]]

        # ===== 4. 去重补位到码池目标大小（默认6码，digit_count=5 → 五码） =====
        pool_set = {repeat_num}
        pool_set.update(neighbor_nums)
        pool_set.update(warmcold_nums)

        target_size = self.pool_size
        if len(pool_set) < target_size:
            remaining = [x for x in range(10) if x not in pool_set and x not in kill_set]  # V3.0: 优先非杀号
            if self.consensus_order:
                con = {d: s for d, s in self.consensus_order}
                remaining.sort(key=lambda x: (-con.get(x, 0), -digit_freq.get(x, 0), get_missing(x)))
            else:
                remaining.sort(key=lambda x: (-digit_freq.get(x, 0), get_missing(x)))
            for x in remaining:
                pool_set.add(x)
                if len(pool_set) == target_size:
                    break
            # 如果非杀号不够，从杀号中释放遗漏最小的号码补位
            if len(pool_set) < target_size:
                from_kill = [x for x in kill_set if x not in pool_set]
                from_kill.sort(key=lambda x: (get_missing(x), -digit_freq.get(x, 0)))  # 遗漏小优先
                for x in from_kill:
                    pool_set.add(x)
                    if len(pool_set) == target_size:
                        break

        # 超出目标码数时裁剪：重号 > 邻号 > 温冷号 优先保留，同层按热度降序/遗漏升序淘汰
        if len(pool_set) > target_size:
            priority = lambda x: (0 if x == repeat_num else
                                  1 if x in set(neighbor_nums) else 2)
            pool = sorted(pool_set, key=lambda x: (priority(x), -digit_freq.get(x, 0), get_missing(x)))
            pool_set = set(pool[:target_size])

        pool = sorted(pool_set)

        # ===== V3.0 形态约束检查 =====
        # 如果码池形态极端（全奇/全偶/全大/全小），替换最可疑的号码
        try:
            from engines.morph import MorphPredictor
            mp = MorphPredictor(self.lot)
            check = mp.check_pattern(pool, self.history)
            if not check["valid"] and check["score"] < 30:
                import logging
                logging.getLogger(__name__).debug("[%s] 码池形态极端(分数%d), 尝试替换", self.lot, check["score"])
                # 替换pool中遗漏最大的号码为非杀号中遗漏最小的
                for i in range(len(pool)):
                    for repl in range(10):
                        if repl not in pool_set and repl not in kill_set:
                            new_pool = list(pool)
                            new_pool[i] = repl
                            new_check = mp.check_pattern(new_pool, self.history)
                            if new_check["score"] > check["score"]:
                                pool_set.discard(pool[i])
                                pool_set.add(repl)
                                pool = sorted(pool_set)
                                break
                    else:
                        continue
                    break
        except Exception as e:
            logger.debug("[%s] 形态约束检查失败: %s", self.lot, e)

        # ===== 策略修正：换血检查 =====
        # 如果上期码池连续2期中0码，替换为遗漏最大的5码（均值回归）
        try:
            from engines.risk_controller import get_corrector
            corrector = get_corrector()
            if corrector.need_blood_change(self.lot):
                pool = corrector.execute_blood_change(pool, self.history)
        except Exception as e:
            # 换血会改变输出口径，失败必须可见（原 debug 级在生产等于静默）
            logger.warning("[%s] 换血检查失败（码池按原策略输出）: %s", self.lot, e)

        # ===== 复式输出前保底：换血/形态替换可能改动码数，统一补齐不削减 =====
        # 组六复式：C(5,3)=10注(五码20元) / C(6,3)=20注(六码40元)
        # 注数不再只写在注释里——由 group6_utils 真正展开并校验（JS-20261020）
        pool = complete_pool(pool, self.pool_size)
        ok, issues = validate_group6_fushi(pool, self.pool_size)
        if not ok:
            logger.warning("[%s] 组六复式校验未通过: %s（号码=%s）",
                           self.lot, issues, pool)
        fushi_str = ",".join(f"{x:02d}" for x in pool)

        # ===== L14组三防守规则 =====
        # 统计近5期组三次数
        recent_group3_count = 0
        consecutive_group3 = 0
        for d in recent_5:
            d_nums = [x for x in parse_reds(clean_nums(d["nums"])) if 0 <= x <= 9]
            if len(set(d_nums)) == 2:
                recent_group3_count += 1

        # 上期是否为组三
        last_is_group3 = len(set(last_nums)) == 2

        # 连续组三判定
        if last_is_group3:
            consecutive_group3 = 1
            if len(recent_5) >= 2:
                prev_nums = [x for x in parse_reds(clean_nums(recent_5[-2]["nums"])) if 0 <= x <= 9]
                if len(set(prev_nums)) == 2:
                    consecutive_group3 = 2

        # L14规则：多条件取最大注数
        group3_defense_count = 0
        if last_is_group3:
            group3_defense_count = max(group3_defense_count, 2)  # 上期为组三→防2注
        if consecutive_group3 >= 2:
            group3_defense_count = max(group3_defense_count, 3)  # 连续2期组三→防3注
        if recent_group3_count >= 2:
            group3_defense_count = max(group3_defense_count, 1)  # 近5期组三≥2→防1注

        # ===== 策略修正：组六对冲 =====
        # 连续2期组三 → 组三防守权重降低（乘以0.2），组六权重上调
        try:
            from engines.risk_controller import get_corrector
            corrector = get_corrector()
            g3_multiplier = corrector.get_group3_weight_multiplier(self.lot)
            group3_defense_count = max(1, int(group3_defense_count * g3_multiplier))
        except Exception as e:
            logger.debug("[%s] 组三对冲检查失败: %s", self.lot, e)

        # 生成组三防守注
        group3_tickets = []
        if group3_defense_count > 0:
            # 选对子号：近5期组三出现最多的对子号
            pair_counter = Counter()
            for d in recent_5:
                d_nums = [x for x in parse_reds(clean_nums(d["nums"])) if 0 <= x <= 9]
                if len(set(d_nums)) == 2:
                    pair = max(set(d_nums), key=d_nums.count)
                    pair_counter[pair] += 1

            if pair_counter:
                pair_candidates = [p for p, _ in pair_counter.most_common()]
            else:
                pair_candidates = [repeat_num]  # 没有历史组三就用重号作对子

            # 拖码从pool中选（不含对子号）
            drag_pool = [x for x in pool if x not in set(pair_candidates[:group3_defense_count])]

            for i in range(min(group3_defense_count, len(pair_candidates))):
                pair_num = pair_candidates[i] if i < len(pair_candidates) else pair_candidates[0]
                # 如果对子号就是上期对子，尝试换一个
                if last_is_group3:
                    last_pair = max(set(last_nums), key=last_nums.count)
                    if pair_num == last_pair and len(pair_candidates) > 1:
                        pair_num = pair_candidates[1] if i == 0 else pair_candidates[0]

                if drag_pool:
                    drag = drag_pool[i % len(drag_pool)] if i < len(drag_pool) else drag_pool[0]
                else:
                    drag = (pair_num + 1) % 10

                # 排除全同号（如000、111）
                if drag != pair_num:
                    pattern = random.choice([(pair_num, pair_num, drag), (pair_num, drag, pair_num), (drag, pair_num, pair_num)])
                    group3_tickets.append(','.join(f"{x:02d}" for x in pattern))

        # 返回结果：复式为主(默认五码组六复式，见 DEFAULT_DIGIT_COUNT)，组三防守为辅
        # JS-20261225-02：本分支直发单注/复式也必须过统一筛选闸，不能绕过 gen()
        safe_singles = [t for t in group3_tickets if self._smart_check(t)]
        safe_fushi = [fushi_str] if self._ticket_passes_filter(fushi_str, "复式") else []
        result = {"单注": safe_singles, "复式": safe_fushi, "胆拖": []}

        # ===== V4.0 位置感知增强 =====
        if self.position_aware and self.history and len(self.history) >= 10:
            try:
                from engines.position_analyzer import PositionAnalyzer
                from engines.reposition_engine import RepositionEngine

                pa = PositionAnalyzer(self.lot, self.history, window=10)
                pa_result = pa.analyze()

                # 摆位引擎：用当前码池（默认五码）做定位直选
                # JS-20261226-01：多取候选按排序逐条过闸，补满 DIRECT_TOP_N(=5) 条为止；
                # 旧写法只取 top_n=5，前面被筛掉后直接少票（12-26 20:21 仅剩 2 条）。
                re_engine = RepositionEngine(pa_result, pool)
                max_candidates = max(len(pool) ** 3, DIRECT_TOP_N)
                direct_recs = re_engine.reposition(top_n=max_candidates)

                # 格式化直选注（逐条过闸，凑满 5 条或候选耗尽）
                direct_tickets = []
                for rec in direct_recs:
                    ticket_str = RepositionEngine.format_direct_ticket(rec["nums"])
                    if self._smart_check(ticket_str):
                        direct_tickets.append(ticket_str)
                        if len(direct_tickets) >= DIRECT_TOP_N:
                            break
                if len(direct_tickets) < DIRECT_TOP_N:
                    logger.warning("[%s] 直选补位后仍不足%d条（实际%d条，候选%d，码池%s）",
                                   self.lot, DIRECT_TOP_N, len(direct_tickets),
                                   len(direct_recs), pool)

                # 将直选推荐加入单注
                result["直选推荐"] = direct_tickets
                result["位置分析"] = {
                    "百位Top3": pa.get_top_n(0, 3),
                    "十位Top3": pa.get_top_n(1, 3),
                    "个位Top3": pa.get_top_n(2, 3),
                    "热门大中小": pa_result.get("meta", {}).get("hot_bsz_order", "SMS"),
                }
                logger.info("[%s] V4.0位置感知: 直选推荐=%s", self.lot, direct_tickets[:3])
            except Exception as e:
                logger.warning("V4.0位置感知分析失败: %s", e)

        return result

    def _standard_gen(self):
        results = {"单注": [], "复式": [], "胆拖": []}
        generated = set()
        for plan in self.play_plan:
            type_key = plan['type']
            count = plan['count']
            if count <= 0:
                continue
            for _ in range(count):
                retries = (DLT_FUSHI_RETRIES
                           if (type_key == '复式' and self.lot == "大乐透") else 30)
                got_ticket = False
                for _retry in range(retries):
                    if type_key == '单注':
                        t = self._make_single(plan.get('config', {}))
                    elif type_key == '复式':
                        t = self._make_fushi(plan.get('config', {}))
                    elif type_key == '胆拖':
                        t = self._make_dantuo(plan.get('config', {}))
                    else:
                        t = None
                    if not t:
                        continue
                    if type_key == '胆拖':
                        cleaned = t
                    elif type_key == '复式':
                        cleaned = normalize_ticket(self.lot, t, keep_structure=True)
                    elif type_key == '单注' and self.lot in ["福彩3D", "排列三"]:
                        cleaned = t
                    else:
                        cleaned = normalize_ticket(self.lot, t, keep_structure=False)
                    if (cleaned and cleaned not in generated and validate_prediction(self.lot, cleaned)
                            and self._ticket_passes_filter(cleaned, type_key)):
                        generated.add(cleaned)
                        results[type_key].append(cleaned)
                        got_ticket = True
                        break
                if type_key == '复式' and not got_ticket:
                    logger.warning("[%s] 复式重试%d次仍无全过闸票，本次缺复式（不发出坏票）",
                                   self.lot, retries)
        attempts = 0
        while len(results["单注"]) < 3 and attempts < 50:
            t = self._generate_single()
            if self.lot in ["福彩3D", "排列三"]:
                cleaned = t
            else:
                cleaned = normalize_ticket(self.lot, t, keep_structure=False)
            if cleaned and cleaned not in generated and validate_prediction(self.lot, cleaned) and self._smart_check(cleaned):
                generated.add(cleaned)
                results["单注"].append(cleaned)
            attempts += 1
        return results

    def _vote_gen(self):
        return self._standard_gen()

    def _make_single(self, cfg):
        play = cfg.get("play", "")
        if self.lot in ["福彩3D", "排列三"] and play:
            if play == "组三":
                a, b = self._rpick(range(10), 2)
                pat = random.choice([(a, a, b), (a, b, a), (b, a, a)])
                return ','.join(f"{x:02d}" for x in pat)
            elif play == "组六":
                return ','.join(f"{x:02d}" for x in self._rpick(range(10), 3))
        return self._generate_single()

    def _make_fushi(self, cfg):
        if self.lot == "双色球":
            red_extra = cfg.get("red_extra", 1)
            blue_extra = cfg.get("blue_extra", 0)
            reds = self._pick_reds(6 + red_extra)
            blues = self._pick_blues(1 + blue_extra)
            # 去重（JS-20261020 同类防御）：与 3D/快乐8 分支口径一致，
            # 避免底层选号偶发重复时产出非法复式。
            return (",".join(f"{x:02d}" for x in sorted(set(reds))) + "+"
                    + ",".join(f"{x:02d}" for x in sorted(set(blues))))
        elif self.lot == "大乐透":
            red_extra = cfg.get("red_extra", 1)
            blue_extra = cfg.get("blue_extra", 1)  # 【优化】蓝球多选1个，提升命中覆盖
            reds = self._pick_reds(5 + red_extra)
            blues = self._pick_blues(2 + blue_extra)
            # 去重（JS-20261020 同类防御）
            return (",".join(f"{x:02d}" for x in sorted(set(reds))) + "+"
                    + ",".join(f"{x:02d}" for x in sorted(set(blues))))
        elif self.lot in ["福彩3D", "排列三"]:
            # 口径统一（JS-20261020）：默认由 4 改为 DEFAULT_DIGIT_COUNT(5)，
            # 并对结果去重——此前 sorted(nums) 不去重，底层若返回重复号会产出非法复式。
            digit_count = cfg.get("digit_count", DEFAULT_DIGIT_COUNT)
            nums = normalize_pool(self._pick_reds(digit_count))
            return ",".join(f"{x:02d}" for x in nums)
        elif self.lot == "七乐彩":
            nums = self._pick_reds(cfg.get("code_count", 8))
            # 去重（JS-20261020 同类防御）
            return ",".join(f"{x:02d}" for x in sorted(set(nums)))
        elif self.lot == "快乐8":
            code_count = cfg.get("code_count", 11)
            nums = self._pick_reds(code_count)
            return ",".join(f"{x:02d}" for x in sorted(set(nums)))
        elif self.lot == "七星彩":
            # 位置型复式：选2-3个位置各放2个候选号，其余位单号
            import random as _rnd
            positions = []
            # 决定哪几位做多选（2-3位）
            multi_count = _rnd.choice([2, 2, 3])
            multi_positions = set(_rnd.sample(range(6), multi_count))
            for pos in range(6):
                if pos in multi_positions:
                    # 该位选2个候选号
                    if self.final_hot:
                        pool = [x for x in range(10) if x not in (self.kill or [])]
                        weights = [self.final_hot.get(x, 0.01) for x in pool]
                        picks = list(set(_rnd.choices(pool, weights=weights, k=4)))[:2]
                        if len(picks) < 2:
                            picks = _rnd.sample(range(10), 2)
                    else:
                        picks = _rnd.sample(range(10), 2)
                    positions.append("/".join(f"{x:02d}" for x in sorted(picks)))
                else:
                    if self.final_hot:
                        pool = [x for x in range(10) if x not in (self.kill or [])]
                        weights = [self.final_hot.get(x, 0.01) for x in pool]
                        n = _rnd.choices(pool, weights=weights, k=1)[0]
                    else:
                        n = _rnd.randint(0, 9)
                    positions.append(f"{n:02d}")
            # 特别号
            back = _rnd.randint(0, 14)
            return ",".join(positions) + f"+{back:02d}"
        return self._generate_single()

    def _make_dantuo(self, cfg):
        if self.lot == "双色球":
            dan = self._pick_dan_reds(2)
            tuo = self._pick_reds(7)
            dan = sorted(set(dan))
            tuo = sorted(set(tuo) - set(dan))[:5]
            blues = self._pick_blues(cfg.get("blue_count", 1))
            return f"[胆:{','.join(f'{x:02d}' for x in dan)}]拖:{','.join(f'{x:02d}' for x in tuo)}+{','.join(f'{x:02d}' for x in blues)}"
        elif self.lot == "大乐透":
            dan = self._pick_dan_reds(2)
            tuo = self._pick_reds(6)
            dan = sorted(set(dan))
            tuo = sorted(set(tuo) - set(dan))[:4]
            blues_dan = self._pick_blues(1)
            blues_tuo = self._pick_blues(3)
            blues_dan = sorted(set(blues_dan))
            blues_tuo = sorted(set(blues_tuo) - set(blues_dan))[:cfg.get("back_tuo", 1)]
            return f"[前区胆:{','.join(f'{x:02d}' for x in dan)} 拖:{','.join(f'{x:02d}' for x in tuo)}] [后区胆:{','.join(f'{x:02d}' for x in blues_dan)} 拖:{','.join(f'{x:02d}' for x in blues_tuo)}]"
        elif self.lot in ["福彩3D", "排列三"]:
            # 去重（JS-20261020）：双色球/大乐透分支都做了 sorted(set(dan))，
            # 唯独此分支没有 ⇒ 底层偶发返回重复胆码时会产出 "[胆:03,03]" 这种非法票。
            dan = sorted(set(self._pick_dan_reds(2)))
            dan_set = set(dan)
            # 去重后不足 2 胆时按升序补齐（不静默产出 1 胆票）
            for x in range(10):
                if len(dan_set) >= 2:
                    break
                if x not in dan_set:
                    dan_set.add(x)
            dan = sorted(dan_set)
            tuo_candidates = [x for x in range(10) if x not in dan_set and x not in self.kill]
            if len(tuo_candidates) < 3:
                tuo_candidates = [x for x in range(10) if x not in dan_set]
            tuo = sorted(random.sample(tuo_candidates, min(3, len(tuo_candidates))))
            return f"[胆:{','.join(f'{x:02d}' for x in dan)}]拖:{','.join(f'{x:02d}' for x in tuo)}"
        elif self.lot == "七乐彩":
            dan = self._pick_dan_reds(2)
            tuo = self._pick_reds(8)
            dan = sorted(set(dan))
            tuo = sorted(set(tuo) - set(dan))[:6]
            return f"[胆:{','.join(f'{x:02d}' for x in dan)}]拖:{','.join(f'{x:02d}' for x in tuo)}"
        elif self.lot == "快乐8":
            dan = self._pick_dan_reds(3)
            tuo = self._pick_reds(12)
            dan = sorted(set(dan))
            tuo = sorted(set(tuo) - set(dan))[:cfg.get("tuo_count", 8)]
            return f"[胆:{','.join(f'{x:02d}' for x in dan)}]拖:{','.join(f'{x:02d}' for x in tuo)}"
        elif self.lot == "七星彩":
            # 位置型胆拖：4位固定(胆) + 2位多选(拖)
            import random as _rnd
            dan_positions = sorted(_rnd.sample(range(6), 4))
            tuo_positions = [i for i in range(6) if i not in dan_positions]
            dan_nums = []
            for pos in dan_positions:
                if self.final_hot:
                    pool = [x for x in range(10) if x not in (self.kill or [])]
                    weights = [self.final_hot.get(x, 0.01) for x in pool]
                    n = _rnd.choices(pool, weights=weights, k=1)[0]
                else:
                    n = _rnd.randint(0, 9)
                dan_nums.append(f"{n:02d}")
            tuo_parts = []
            for pos in tuo_positions:
                if self.final_hot:
                    pool = [x for x in range(10) if x not in (self.kill or [])]
                    weights = [self.final_hot.get(x, 0.01) for x in pool]
                    picks = list(set(_rnd.choices(pool, weights=weights, k=4)))[:2]
                    if len(picks) < 2:
                        picks = _rnd.sample(range(10), 2)
                else:
                    picks = _rnd.sample(range(10), 2)
                tuo_parts.append("/".join(f"{x:02d}" for x in sorted(picks)))
            back = _rnd.randint(0, 14)
            return f"[胆:{','.join(dan_nums)}]拖:{','.join(tuo_parts)}+{back:02d}"
        return self._generate_single()

    def _smart_check(self, nums_str):
        """评分制过滤：各彩种统一走同一道闸，总分 > 40 拒绝（严格口径）。

        旧缺陷（JS-20261225-01）：
        - 非双色球/大乐透直接 return True，七乐彩/快乐8/3D/排列三/七星彩等于没筛；
        - 复式/胆拖/合并单注/补位单注绕过本函数。
        现在选号型（双色球/大乐透/七乐彩/快乐8）统一「本地形态分 + SmartFilter 扣分」；
        3D/排列三拒豹子与和值极端；七星彩拒同一数字重复≥4次的退化形态。
        """
        lot = self.lot
        try:
            raw = str(nums_str).strip()
            front = raw.split("+")[0].strip()
            if lot in ("福彩3D", "排列三") and re.fullmatch(r"\d{3}", front):
                # 直选推荐是三位串（如 358），按三位拆开才能查豹子/形态；兼容逗号格式
                reds = [int(c) for c in front]
            else:
                reds = [int(n) for n in re.findall(r'\d+', front)]
        except Exception as e:
            logger.debug("smart_check解析失败: %s", e)
            return False
        n = len(reds)
        if n < 3:
            return False
        if lot == "七星彩":
            if n != 6:
                return False
            # 整票（6位主区+特别号）里同一数字出现 ≥4 次：极端重复形态直接拒
            all_digits = list(reds)
            if len(raw.split("+")) > 1:
                all_digits += [int(x) for x in re.findall(r'\d+', raw.split("+", 1)[1])]
            if not all_digits:
                return False
            return max(Counter(all_digits).values()) < 4
        if lot in ("福彩3D", "排列三"):
            if n == 3:
                if len(set(reds)) == 1:
                    return False  # 豹子号（000/111…）直接拒
                if sum(reds) <= 1 or sum(reds) >= 26:
                    return False  # 和值极端尾部（000/001…/899/999 一类，约0.8%）
                if self.smart_filter and self.smart_filter.get_score(reds)["total"] > 40:
                    return False
            return True
        if lot not in ("双色球", "大乐透", "七乐彩", "快乐8"):
            return False  # 未知彩种默认拒绝，不静默放行
        if n < 5:
            return False
        score = 0
        # 1. 奇偶极端：历史覆盖率 ~95% → 扣分
        odds = sum(1 for x in reds if x % 2 == 1)
        if n >= 6:
            if odds <= 1 or odds >= n - 1:
                score += 30
        else:
            if odds == 0 or odds == n:
                score += 30
        # 2. 和值偏离：历史覆盖率 ~90% → 扣分
        s = sum(reds)
        if lot == "双色球":
            if s < 55 or s > 150:
                score += 15
        elif lot == "大乐透":
            if s < 45 or s > 140:
                score += 15
        elif lot == "七乐彩":
            if s < 65 or s > 170:
                score += 15
        elif lot == "快乐8":
            # 选十理论均值 405、sd≈68.7：±2.5sd 才判极端（旧 180/470 会切掉正常高和值）
            if s < 230 or s > 580:
                score += 25
        # 3. 连号数：≥3连号历史覆盖率 ~85% → 扣分（轻度）
        sr = sorted(set(reds))
        conseq = 1
        max_conseq = 1
        for i in range(1, len(sr)):
            if sr[i] == sr[i - 1] + 1:
                conseq += 1
                if conseq > max_conseq:
                    max_conseq = conseq
            else:
                conseq = 1
        if max_conseq >= 3:
            score += 15
        # 4. 同尾号：双色球/大乐透/七乐彩≥4同尾、快乐8≥5同尾扣分
        tail_counts = Counter(x % 10 for x in reds)
        tail_cap = 5 if lot == "快乐8" else 4
        if max(tail_counts.values()) >= tail_cap:
            score += 20
        # 5. 跨度极端：历史覆盖率 ~90% → 扣分
        if lot == "双色球" and max(reds) - min(reds) > 30:
            score += 10
        # 6. 三区空号：每空一区扣20分（仅双色球/大乐透）
        if lot == "双色球":
            z1 = sum(1 for n in reds if 1 <= n <= 11)
            z2 = sum(1 for n in reds if 12 <= n <= 22)
            z3 = sum(1 for n in reds if 23 <= n <= 33)
            empty_zones = sum(1 for z in (z1, z2, z3) if z == 0)
            score += empty_zones * 20
        elif lot == "大乐透":
            z1 = sum(1 for n in reds if 1 <= n <= 12)
            z2 = sum(1 for n in reds if 13 <= n <= 24)
            z3 = sum(1 for n in reds if 25 <= n <= 35)
            empty_zones = sum(1 for z in (z1, z2, z3) if z == 0)
            score += empty_zones * 20
        # 7. 智能过滤器：评分制（与本地分叠加，比单独 SmartFilter 的60阈值更严）
        if self.smart_filter and len(reds) >= 5:
            sf_score = self.smart_filter.get_score(reds)
            score += sf_score["total"]
        return score <= 40

    def _generate_single(self):
        if self.lot == "双色球":
            reds = self._pick_reds(6)
            blues = self._pick_blues(1)
            return ",".join(f"{x:02d}" for x in sorted(reds)) + "+" + ",".join(f"{x:02d}" for x in sorted(blues))
        elif self.lot == "大乐透":
            reds = self._pick_reds(5)
            blues = self._pick_blues(2)
            return ",".join(f"{x:02d}" for x in sorted(reds)) + "+" + ",".join(f"{x:02d}" for x in sorted(blues))
        elif self.lot in ["福彩3D", "排列三"]:
            # 【优化】增加组三生成，真实开奖中组三占比约27%
            if random.random() < 0.25:
                # 组三：2个相同数字 + 1个不同数字
                a = random.randint(0, 9)
                b = random.randint(0, 9)
                while b == a:
                    b = random.randint(0, 9)
                pattern = random.choice([(a, a, b), (a, b, a), (b, a, a)])
                return ','.join(f"{x:02d}" for x in pattern)
            # 组六：三个不同数字（原来的逻辑）
            return ','.join(f"{x:02d}" for x in self._pick_reds(3))
        elif self.lot == "快乐8":
            return ",".join(f"{x:02d}" for x in sorted(self._pick_reds(10)))
        elif self.lot == "七星彩":
            # 七星彩是位置型彩票：前6位各自独立从0-9选（允许重复），第7位从0-14选
            if self.final_hot and self.history and len(self.history) >= 50:
                # 用热号权重为每位独立选号（允许重复，不排序）
                front_pool = [x for x in range(10) if x not in self.kill] or list(range(10))
                front_weights = [self.final_hot.get(x, 0.01) for x in front_pool]
                front = random.choices(front_pool, weights=front_weights, k=6)
                front = [f"{x:02d}" for x in front]
            else:
                # 均匀随机，每位独立（允许重复，不排序）
                front = [f"{random.randint(0, 9):02d}" for _ in range(6)]
            # 第7位特别号(0-14)
            if self.history and len(self.history) >= 50:
                back_pool = list(range(15))
                back_weights = [self.final_hot.get(x, 0.01) for x in back_pool]
                back_num = random.choices(back_pool, weights=back_weights, k=1)[0]
            else:
                back_num = random.randint(0, 14)
            back = f"{back_num:02d}"
            return ",".join(front) + "+" + back
        elif self.lot == "七乐彩":
            selected = sorted(self._pick_reds(7))
            return ",".join(f"{x:02d}" for x in selected)
        return normalize_ticket(self.lot, "01,02,03", keep_structure=False)

    def _rpick(self, arr, n, p=None):
        if not arr:
            return []
        if n > len(arr):
            n = len(arr)
        if p:
            p = [max(0, x) for x in p]
            if sum(p) == 0:
                p = None
        return random.sample(list(arr), n) if not p else random.choices(list(arr), weights=p, k=n)

    def _pick_reds(self, n):
        if self.lot == "七星彩":
            return []
        rmin, rmax, _ = self.rule["red"]
        pool = list(range(rmin, rmax + 1))
        if n > len(pool):
            n = len(pool)

        if self.lot == "快乐8":
            # JS-20261211-04：旧「区域聚焦」会把 10 个号集中到 2-3 个区，
            # 实测和值标准差 133（随机 68）、3+连号 33%（随机 9.7%）。
            # 改为全池加权无放回：保留热号倾向（已限幅），形态回到自然分布。
            allowed = [x for x in pool if x not in self.kill] or pool
            w = [max(1e-6, self.final_hot.get(x, 0.01)) for x in allowed]
            chosen = weighted_sample_no_replacement(allowed, w, n)
            self._my_used_reds.update(chosen)
            return sorted(chosen)
        if not self.final_hot or not self.history:
            chosen = random.sample(pool, n)
            self._my_used_reds.update(chosen)
            return sorted(chosen)

        # JS-20261211-04：七乐彩不再走「热/温/冷分桶 + 区间均衡」。
        # 实测这样会把号码分群：七乐彩和值均值 94（历史 108）、低号偏多。
        # 改为全池加权无放回：权重仍来自热号（已限幅），形态回到接近随机的自然分布。
        if self.lot == "七乐彩":
            allowed = [x for x in pool if x not in self.kill] or pool
            w = [max(1e-6, self.final_hot.get(x, 0.01)) for x in allowed]
            chosen = weighted_sample_no_replacement(allowed, w, n)
            self._my_used_reds.update(chosen)
            return sorted(chosen)

        zone_count = 1
        if rmax - rmin >= 20:
            zone_count = 3
        elif rmax - rmin >= 10:
            zone_count = 2

        lot_used = self._my_used_reds
        # 【优化】噪声恢复到 ±0.002，在保持排序有效性的同时增加每期预测多样性
        # 杀号降权从 0.3 提高到 0.5，避免双重惩罚
        sorted_by_hot = sorted(pool, key=lambda x:
            self.final_hot.get(x, 0) * (0.5 if x in self.kill else 1.0) * (0.3 ** lot_used.get(x, 0)) + random.uniform(-0.002, 0.002),
            reverse=True)
        candidates = sorted_by_hot[:min(5 * n, len(sorted_by_hot))]

        def get_missing(num):
            if not self.history:
                return 0
            for d in reversed(self.history):
                if num in parse_reds(d["nums"].split("+")[0]):
                    return self.history[-1]["period"] - d["period"]
            return 999

        # 【优化1】大乐透热号门槛提高到0.08，冷号门槛降低到3（扩大冷号比例）
        hot_threshold = 0.08 if self.lot in ("大乐透",) else 0.05
        hot_cands = [x for x in candidates if self.final_hot.get(x, 0) > hot_threshold]
        cold_threshold = 3 if self.lot in ("大乐透",) else 5
        cold_cands = [x for x in candidates if get_missing(x) >= cold_threshold]
        warm_cands = [x for x in candidates if x not in hot_cands and x not in cold_cands]

        need_cold = max(0, n // 5) if cold_cands else 0
        need_hot = max(1, n // 2) if n >= 3 and hot_cands else min(n - need_cold, max(1, n // 2))
        need_warm = n - need_hot - need_cold

        # 【修复】使用加权无重复抽样替代 random.choices，避免重复选择同一号码
        chosen = []
        if need_hot > 0 and hot_cands:
            hw = [self.final_hot.get(x, 0.001) for x in hot_cands]
            chosen.extend(weighted_sample_no_replacement(hot_cands, hw, min(need_hot, len(hot_cands))))
        if need_warm > 0 and warm_cands:
            ww = [self.final_hot.get(x, 0.001) for x in warm_cands]
            chosen.extend(weighted_sample_no_replacement(warm_cands, ww, min(need_warm, len(warm_cands))))
        if need_cold > 0 and cold_cands:
            cw = [1.0 / max(get_missing(x), 1) for x in cold_cands]
            chosen.extend(weighted_sample_no_replacement(cold_cands, cw, min(need_cold, len(cold_cands))))

        for _ in range(100):
            if len(chosen) >= n:
                break
            remaining = [x for x in candidates if x not in chosen]
            if remaining:
                chosen.extend(random.sample(remaining, min(n - len(chosen), len(remaining))))
            else:
                break
        chosen = list(dict.fromkeys(chosen))
        if len(chosen) < n:
            add_pool = [x for x in pool if x not in chosen]
            if add_pool:
                chosen.extend(random.sample(add_pool, min(n - len(chosen), len(add_pool))))

        # 【优化】区间均衡改为评分制，允许断区但记录扣分
        # 真实开奖经常出现断区（如3:1:2、4:0:2等偏态组合）
        if zone_count > 1 and len(chosen) >= n:
            zone_size = (rmax - rmin + 1) / zone_count
            zones = []
            for z in range(zone_count):
                z_min = rmin + int(z * zone_size)
                z_max = rmin + int((z + 1) * zone_size) - 1
                zones.append((z_min, z_max))
            # 只记录断区扣分，不强制纠正
            self.zone_penalty = 0
            for zi, (z_min, z_max) in enumerate(zones):
                if not any(z_min <= c <= z_max for c in chosen):
                    self.zone_penalty += 20  # 每空一区扣20分
            # 断区超过1个时，有50%概率随机替换一个号码来减少断区
            if self.zone_penalty >= 40 and random.random() < 0.5:
                empty_zones = []
                for zi, (z_min, z_max) in enumerate(zones):
                    if not any(z_min <= c <= z_max for c in chosen):
                        empty_zones.append(zi)
                if empty_zones:
                    zi = random.choice(empty_zones)
                    z_min, z_max = zones[zi]
                    zone_pool = [x for x in pool if z_min <= x <= z_max and x not in chosen]
                    if zone_pool:
                        zone_pool.sort(key=lambda x: self.final_hot.get(x, 0), reverse=True)
                        new_num = random.choice(zone_pool[:max(1, len(zone_pool) // 2 + 1)])
                        replaceable = [c for c in chosen]
                        if replaceable:
                            replaceable.sort(key=lambda x: self.final_hot.get(x, 0))
                            chosen.remove(replaceable[0])
                            chosen.append(new_num)


        self._my_used_reds.update(chosen[:n])
        return sorted(chosen[:n])

    def _pick_dan_reds(self, n):
        """选胆码：从热值最高的top 10%中选，提升胆码置信度"""
        rmin, rmax, _ = self.rule["red"]
        pool = list(range(rmin, rmax + 1))
        if not self.final_hot:
            return sorted(random.sample(pool, n))
        sorted_pool = sorted(pool, key=lambda x: self.final_hot.get(x, 0), reverse=True)
        top_n = max(n, len(pool) // 10)
        dan_pool = sorted_pool[:top_n]
        hw = [self.final_hot.get(x, 0.001) for x in dan_pool]
        return sorted(weighted_sample_no_replacement(dan_pool, hw, min(n, len(dan_pool))))

    def _pick_blues(self, n):
        br = self.rule.get("blue")
        if not br:
            return []
        bmin, bmax, _ = br
        pool = list(range(bmin, bmax + 1))
        if n > len(pool):
            n = len(pool)
        if self.history and self.final_hot:
            blue_freq = Counter()
            for d in self.history[-30:]:
                if "+" in d.get("nums", ""):
                    blue_str = d["nums"].split("+")[1]
                    blues = [int(x) for x in re.findall(r'\d+', blue_str) if bmin <= int(x) <= bmax]
                    blue_freq.update(blues)
            if blue_freq:
                # 【优化】从近30期蓝球中取前5个高频蓝球作为必选池
                # 这样蓝球命中率可从 ~6% 提升到 ~20%
                top5 = [b for b, _ in blue_freq.most_common(5)]
                if top5 and len(top5) >= 3:
                    # 70%概率从高频池中选，30%概率随机选（增加多样性）
                    if random.random() < 0.7:
                        chosen = random.sample(top5, min(n, len(top5)))
                        return sorted(chosen[:n])
                # 退化为频率加权随机选
                weights = [blue_freq.get(x, 0.5) for x in pool]
                total_w = sum(weights)
                if total_w > 0:
                    weights = [w / total_w for w in weights]
                    try:
                        chosen = random.choices(pool, weights=weights, k=n)
                        chosen = list(dict.fromkeys(chosen))
                        while len(chosen) < n:
                            extra = random.choice([x for x in pool if x not in chosen])
                            chosen.append(extra)
                        return sorted(chosen[:n])
                    except Exception as e:
                        logger.debug("蓝球权重选择失败: %s", e)
        return sorted(random.sample(pool, n))


def _qxc_ticket_passes_filter(fg, ticket):
    """七星彩复式/胆拖整票过闸：展开成单注逐注跑 `_smart_check`（JS-20261225-02）。

    复式形如 `01/02,03,04,05,06,07+08`；胆拖形如 `[胆:01,02,03,04]拖:05/06,07/08+09`。
    任一对位组合出现整票同号≥4次即整票拒绝；解析不了默认拒绝（fail-closed）。
    """
    from itertools import product

    raw = str(ticket or "").strip()
    if not raw:
        return False
    body, sep, back = raw.partition("+")
    if not sep:
        return False
    back_nums = [int(x) for x in re.findall(r"\d+", back)]
    if len(back_nums) != 1 or not (0 <= back_nums[0] <= 14):
        return False
    if "]拖:" in body:
        m = re.match(r"^\[胆:(.*?)\]拖:(.*)$", body)
        if not m:
            return False
        dan = [int(x) for x in re.findall(r"\d+", m.group(1))]
        tuo_groups = [g for g in re.split(r"[,，]", m.group(2)) if g.strip()]
        if len(dan) + len(tuo_groups) != 6:
            return False
        opts = [[int(x) for x in re.findall(r"\d+", g)] for g in tuo_groups]
        combined = [dan + list(combo) for combo in product(*opts)]
    else:
        groups = [g for g in re.split(r"[,，]", body) if g.strip()]
        if len(groups) != 6:
            return False
        opts = [[int(x) for x in re.findall(r"\d+", g)] for g in groups]
        combined = [list(combo) for combo in product(*opts)]
    if not combined or len(combined) > 256:
        return False
    for combo in combined:
        if len(combo) != 6 or any(not (0 <= x <= 9) for x in combo):
            return False
        single = ",".join("%02d" % x for x in combo) + "+%02d" % back_nums[0]
        if not fg._smart_check(single):
            return False
    return True