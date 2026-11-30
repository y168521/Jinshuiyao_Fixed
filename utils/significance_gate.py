# -*- coding: utf-8 -*-
"""显著性闸门：AI大脑接规律前的防假规律关口（JS-20261130-07）。

为什么需要：
  2026-11-30 实测发现"双色球上期无连号时单注中奖15% vs 连号5.2%"，
  单看 z=2.51 显著；但穷举25种组合后 Bonferroni 阈值 z>3.09 → 不显著，
  纯属多重比较偶然命中。若把它喂给AI，AI会学到假规律，
  用户点今日预测会得到看似智能实则坑人的建议——"越改越不理想"的同类陷阱。

闸门三关（全过才准进AI）：
  1. 最小样本：两组各 >= MIN_SAMPLE（默认30），小样本不判
  2. 双侧 z 检验：|z| >= 阈值
  3. Bonferroni 多重校正：阈值随检验总数 m 提高（α/m）

JS-20261130-16 追加第 4 道（由 tools/scan_reliable_patterns.py 调用）：
  4. 独立样本外复现：按时间切分，发现规律与验证规律不得用同一批数据，
     只有验证段方向一致、优势仍为正才允许交给 AI。见文件末尾 oos_verify()。
     外部依据：scikit-learn TimeSeriesSplit、López de Prado CPCV/PBO、
     Harvey-Liu-Zhu (RFS 2016)。多重校正仍故意保持最保守 Bonferroni——
     彩票本随机，换更宽松的 Holm/BH 只会放进假规律。

任何一关不过 → verdict="insufficient" 或 "not_significant"，
绝不返回 "significant"。宁可少用规律，也不让AI学假规律。
只做统计判定，不碰彩票算法、不声称提高中奖率。
"""

import math
from statistics import NormalDist

MIN_SAMPLE = 30
ALPHA = 0.05


def wilson_interval(hit, total, z=1.96):
    """Wilson 置信区间——小样本比正态近似稳。返回 (下限, 上限)。"""
    if not total:
        return (0.0, 0.0)
    p = hit / total
    d = 1 + z * z / total
    c = (p + z * z / (2 * total)) / d
    h = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / d
    return (max(0.0, c - h), min(1.0, c + h))


def two_proportion_z(hit_a, n_a, hit_b, n_b):
    """两比例双侧检验的 z 值。样本不足返回 None。"""
    if not n_a or not n_b:
        return None
    p1, p2 = hit_a / n_a, hit_b / n_b
    pool = (hit_a + hit_b) / (n_a + n_b)
    se = math.sqrt(pool * (1 - pool) * (1 / n_a + 1 / n_b))
    return (p1 - p2) / se if se else None


def bonferroni_threshold(num_tests, alpha=ALPHA):
    """多重校正后的 |z| 阈值。检验越多阈值越高。"""
    m = max(1, int(num_tests))
    return NormalDist().inv_cdf(1 - (alpha / m) / 2)


def evaluate(hit_a, n_a, hit_b, n_b, num_tests=1,
             min_sample=MIN_SAMPLE, alpha=ALPHA, label=""):
    """过闸门判定。

    Returns dict:
      verdict: significant / not_significant / insufficient
      rate_a/rate_b, diff, z, threshold, ci_a, ci_b, reason
    """
    result = {
        "label": label, "verdict": "insufficient",
        "hit_a": hit_a, "n_a": n_a, "hit_b": hit_b, "n_b": n_b,
        "rate_a": (hit_a / n_a) if n_a else None,
        "rate_b": (hit_b / n_b) if n_b else None,
        "diff": None, "z": None,
        "threshold": bonferroni_threshold(num_tests, alpha),
        "ci_a": wilson_interval(hit_a, n_a),
        "ci_b": wilson_interval(hit_b, n_b),
        "reason": "",
    }
    if n_a < min_sample or n_b < min_sample:
        result["reason"] = "样本不足（需每组≥%d）" % min_sample
        return result
    z = two_proportion_z(hit_a, n_a, hit_b, n_b)
    if z is None:
        result["reason"] = "无法计算z值"
        return result
    result["z"] = z
    result["diff"] = result["rate_a"] - result["rate_b"]
    if abs(z) >= result["threshold"]:
        result["verdict"] = "significant"
        result["reason"] = "通过显著性 + %d次多重校正" % num_tests
    else:
        result["verdict"] = "not_significant"
        result["reason"] = "|z|=%.2f < 阈值%.2f（可能是噪声）" % (
            abs(z), result["threshold"])
    return result


def filter_reliable(candidates, min_sample=MIN_SAMPLE, alpha=ALPHA,
                    num_tests=None):
    """批量筛选：先按检验总数定阈值，再逐个过闸。

    candidates: [{"label","hit_a","n_a","hit_b","n_b"}, ...]
    num_tests: **实际搜索过的规律总数**（不是最终候选数！）。
      关键：若先筛出3个候选再校正，阈值只按3算会放过假规律；
      必须传探索过的全部组合数（如25），才不会自欺欺人。
      不传则退回 len(candidates)，但最终候选数往往偏小、不够保守。
    返回 (reliable, rejected) 两个列表，rejected 带原因。
    """
    m = num_tests if num_tests is not None else len(candidates)
    reliable, rejected = [], []
    for c in candidates:
        r = evaluate(c.get("hit_a", 0), c.get("n_a", 0),
                     c.get("hit_b", 0), c.get("n_b", 0),
                     num_tests=m, min_sample=min_sample, alpha=alpha,
                     label=c.get("label", ""))
        if r["verdict"] == "significant":
            reliable.append(r)
        else:
            rejected.append(r)
    return reliable, rejected


# ─────────────────────────────────────────────────────────────────────────────
# JS-20261130-16：独立样本外核验（时间切分）
#
# 外部依据（2026-11-30 集思广益核对，详见决策卡 JS-20261130-16）：
#   · scikit-learn 官方 Common pitfalls / TimeSeriesSplit：时序数据必须按时间切，
#     先切分再拟合，否则「用未来训练、评估过去」，离线指标虚高。
#   · López de Prado, Advances in Financial ML (2018) Ch.12：Purged K-Fold / CPCV，
#     IS 冠军在 OOS 常沦为中位（纯噪声选择时 PBO≈0.50）。
#   · Harvey-Liu-Zhu (RFS 2016)：多重检验下新因子门槛 t>3.0；
#     Bailey et al. (2016) CSCV/PBO：应报告路径分布而非单一最优。
#   · Google SRE / ADR 治理：修复必须转成回归用例，先红后绿，不靠「看着对」。
#
# 项目适配（不照搬金融公式，避免为用而用）：
#   本项目是「二分类中奖率」而非收益矩阵，CSCV/DSR 的 Sharpe 口径套不上；
#   只取上述方法共同的最小内核 —— **找规律与验规律必须用不同数据**，
#   且不要求 OOS 再做一次显著性（样本更小、会过严），只要求方向一致、优势仍为正。
#   这两点是纯函数，可算可测，测试见 tests/unit/test_significance_gate.py。
# ─────────────────────────────────────────────────────────────────────────────


def split_by_period(records, ratio=0.7, key=None):
    """按时间(期号)升序切成 (发现段, 验证段)。纯函数，可算可测。

    records: 可迭代；元素为 dict（取 period 字段）或 (period, ...) 元组。
    ratio:   发现段占比，默认 0.7。
    返回 (is_rows, oos_rows)；不丢记录、不重复、顺序稳定、与输入顺序无关。
    """
    if key is None:
        def key(r):
            if isinstance(r, dict):
                return str(r.get("period", ""))
            if isinstance(r, (tuple, list)):
                return str(r[0])
            return str(r)
    rows = sorted(records, key=key)
    cut = int(len(rows) * ratio)
    return rows[:cut], rows[cut:]


def oos_verify(is_diff, oos_hit_a, oos_n_a, oos_hit_b, oos_n_b,
               min_sample=MIN_SAMPLE):
    """独立样本外复现核验：只有过完统计闸门的规律才调用。

    判据（三条全满足才 reproduced）：
      1. OOS 两组各 >= min_sample（样本太小不判，不算通过）
      2. OOS 差异方向与发现段一致（is_diff 的符号）
      3. OOS 优势仍为正（差异不为 0，不许「打平」混过）

    返回 dict: verdict = reproduced / flipped / insufficient，
              oos_diff, reason。
    方向翻转、优势消失、样本不足都不许进 AI —— 宁可少用规律。
    """
    r = {"verdict": "insufficient", "oos_diff": None, "reason": ""}
    if is_diff is None or not oos_n_a or not oos_n_b:
        r["reason"] = "样本外无数据或发现段无有效差异"
        return r
    if oos_n_a < min_sample or oos_n_b < min_sample:
        r["reason"] = "样本外每组需≥%d（当前 %d/%d）" % (
            min_sample, oos_n_a, oos_n_b)
        return r
    d = oos_hit_a / oos_n_a - oos_hit_b / oos_n_b
    r["oos_diff"] = d
    if is_diff > 0:
        same = d > 0
    elif is_diff < 0:
        same = d < 0
    else:
        same = False
    if same:
        r["verdict"] = "reproduced"
        r["reason"] = "样本外方向一致、优势仍为正"
    else:
        r["verdict"] = "flipped"
        r["reason"] = "样本外方向翻转或优势消失（发现段结论不成立）"
    return r
