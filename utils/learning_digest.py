# -*- coding: utf-8 -*-
"""学习消化闸门：学到的号码偏差必须先通过「样本外检验」才允许影响出号。

为什么需要（用户原话）
  「不然智能大脑乱出号，相当于把吃进去的饭没有消化又乱吐出来，相当于没吃进去。」
  「要做到全部彩种都能顺利出号，不能点今日预测就把数据污染了。」

现状是：学到什么就直接乘到号码权重上，既没问「这条信号在没见过的数据上还成立吗」，
也没设「最多能影响多少」。抽奖是独立均匀的，绝大多数「学习」只是噪声；噪声直接进
出号，就等于把吃进去的饭原样吐出来。

消化三步（本模块只做第 1、2 步，第 3 步由调用方执行）
  1. 切开：把复盘记录按时间排序，前 70% 学、后 30% 验（不随机打乱，避免未来数据泄漏）。
  2. 检验：把号码按「学到的偏差」分高低两组，看验证期里升权组是否真的比降权组更准；
     用双侧比例 z + Bonferroni 校正（复用 utils.significance_gate）。
  3. 放行：只有方向正确且显著，才允许 ±ABSORBED_RANGE 的影响；否则一律 1.0
     （等于「没学」，但不伤害）。无论是否放行，最强/最弱乘数之比都不超过 MAX_RATIO。

诚实边界
  彩票为不放回独立抽样，没有任何「号码级学习」能改变中奖期望。本闸门的作用是**防止
  噪声改写输出**，不是提高命中率；通过检验也只代表「这段数据里方向还在」，不代表能预测。
"""
import datetime
import io
import json
import logging
import math
import os

from utils.significance_gate import bonferroni_threshold, two_proportion_z

logger = logging.getLogger(__name__)

# 学/验切分：验证段至少 30 条复盘，且不少于总条数的 30%
VERIFY_RATIO = 0.30
MIN_VERIFY_ROWS = 30
MIN_LEARN_ROWS = 30
# 学偏差时的样本收缩强度：n/(n+K)，单号样本少时自动贴近随机
SHRINK_K = 20.0
# 单号参与分组检验的最小学习样本
MIN_NUMBER_SAMPLES = 5
# 通过检验后允许的最大影响（±10%），以及最强/最弱乘数之比上限
ABSORBED_RANGE = 0.10
MAX_RATIO = 1.25


def _shrunk_bias(pred, hit, expected):
    """按样本量收缩后的「命中率 / 随机期望」。pred 为 0 时返回 1.0。"""
    if pred <= 0:
        return 1.0
    rate = (hit + expected * SHRINK_K) / (pred + SHRINK_K)
    return rate / max(1e-9, expected)


def verify_digit_bias(lot, rows, expected_rate, num_tests=1):
    """检验「号码偏差」本身在样本外还有没有延续性。

    Args:
        lot: 彩种名（只用于报告）
        rows: 按时间升序的 [(期号, 预测号集合, 开奖号集合)]
        expected_rate: 单个号码出现在一期开奖里的随机概率
        num_tests: 本次一共做了几个检验（Bonferroni 用）

    Returns:
        dict: verdict(absorbed/rejected/insufficient) / z / threshold / reason /
              n_learn / n_verify / up / down
    """
    clean = []
    for period, pred, act in (rows or []):
        pred, act = set(pred or ()), set(act or ())
        if pred and act:
            clean.append((str(period), pred, act))
    clean.sort(key=lambda r: r[0])
    periods = sorted({r[0] for r in clean})
    base = {"lot": lot, "n_learn": 0, "n_verify": 0,
            "up": [], "down": [], "z": None, "threshold": None}
    if len(periods) < 2:
        base.update({"verdict": "insufficient", "reason": "没有可切分的期号（至少 2 期）"})
        return base
    # JS-20261211-03：按「期号」切分而不是按「记录条数」切分。
    # 同一期可能有多注预测，按条数切会把同一期同时放进学习段和验证段，
    # 等于用"见过的答案"去验证自己（未来信息泄漏）。
    cut = int(len(periods) * (1 - VERIFY_RATIO))
    cut = max(1, min(cut, len(periods) - 1))
    learn_periods = set(periods[:cut])
    learn = [r for r in clean if r[0] in learn_periods]
    verify = [r for r in clean if r[0] not in learn_periods]
    n_learn, n_verify = len(learn), len(verify)
    base.update({"n_learn": n_learn, "n_verify": n_verify})
    if n_learn < MIN_LEARN_ROWS or n_verify < MIN_VERIFY_ROWS:
        base.update({"verdict": "insufficient",
                     "reason": "复盘样本不足（需学习段 ≥%d 条、验证段 ≥%d 条，现有 %d / %d 条）"
                               % (MIN_LEARN_ROWS, MIN_VERIFY_ROWS, n_learn, n_verify)})
        return base

    pred_cnt, hit_cnt = {}, {}
    for _p, pred, act in learn:
        for d in pred:
            pred_cnt[d] = pred_cnt.get(d, 0) + 1
            if d in act:
                hit_cnt[d] = hit_cnt.get(d, 0) + 1
    bias = {}
    for d, c in pred_cnt.items():
        if c >= MIN_NUMBER_SAMPLES:
            bias[d] = _shrunk_bias(c, hit_cnt.get(d, 0), expected_rate)
    if len(bias) < 6:
        base.update({"verdict": "insufficient",
                     "reason": "可检验的号码太少（%d 个，至少 6 个）" % len(bias)})
        return base

    order = sorted(bias, key=lambda d: (-bias[d], d))
    k = max(1, len(order) // 3)
    up, down = order[:k], order[-k:]

    up_hit = up_n = down_hit = down_n = 0
    up_set, down_set = set(up), set(down)
    for _p, pred, act in verify:
        for d in pred & up_set:
            up_n += 1
            if d in act:
                up_hit += 1
        for d in pred & down_set:
            down_n += 1
            if d in act:
                down_hit += 1

    z = two_proportion_z(up_hit, up_n, down_hit, down_n)
    threshold = bonferroni_threshold(num_tests)
    base.update({"up": up, "down": down, "z": z, "threshold": round(threshold, 3),
                 "verify_up": [up_hit, up_n], "verify_down": [down_hit, down_n]})
    if z is None:
        base.update({"verdict": "insufficient", "reason": "验证段没有可比的号码"})
        return base
    if z >= threshold:
        base.update({"verdict": "absorbed",
                     "reason": "样本外方向一致且显著（z=%.2f ≥ 阈值 %.2f），允许 ±%.0f%% 影响"
                               % (z, threshold, ABSORBED_RANGE * 100)})
    elif z > 0:
        base.update({"verdict": "rejected",
                     "reason": "样本外方向对但不显著（z=%.2f < 阈值 %.2f），学到的偏差不生效"
                               % (z, threshold)})
    else:
        base.update({"verdict": "rejected",
                     "reason": "样本外方向相反（z=%.2f），学到的偏差不生效" % z})
    return base


def _split_rows(rows):
    """按期号切学习/验证段（同一期多注不跨段）。返回 (learn, verify, base_or_None)。"""
    periods = sorted({r[0] for r in rows})
    if len(periods) < 2:
        return None, None, {"verdict": "insufficient", "reason": "没有可切分的期号（至少 2 期）"}
    cut = int(len(periods) * (1 - VERIFY_RATIO))
    cut = max(1, min(cut, len(periods) - 1))
    learn_set = set(periods[:cut])
    learn = [r for r in rows if r[0] in learn_set]
    verify = [r for r in rows if r[0] not in learn_set]
    if len(learn) < MIN_LEARN_ROWS or len(verify) < MIN_VERIFY_ROWS:
        return None, None, {
            "verdict": "insufficient",
            "reason": "样本不足（需学习段 ≥%d 期、验证段 ≥%d 期，现有 %d / %d 期）"
                      % (MIN_LEARN_ROWS, MIN_VERIFY_ROWS, len(learn), len(verify))}
    return learn, verify, None


def _appearance(rows, group):
    """一组号码在验证期里的出现次数 / 试次。"""
    g = set(group)
    hit = 0
    for _p, ds in rows:
        hit += len(ds & g)
    return hit, len(rows) * max(1, len(g))


def _verdict(lot, z, threshold, up_name, down_name, n_learn, n_verify, extra=None):
    base = {"lot": lot, "n_learn": n_learn, "n_verify": n_verify,
            "z": z, "threshold": round(threshold, 3)}
    if z is None:
        base.update({"verdict": "insufficient", "reason": "验证段没有可比的号码"})
    elif z >= threshold:
        base.update({"verdict": "absorbed",
                     "reason": "样本外方向一致且显著（z=%.2f ≥ 阈值 %.2f），允许 ±%.0f%% 影响"
                               % (z, threshold, ABSORBED_RANGE * 100)})
    elif z > 0:
        base.update({"verdict": "rejected",
                     "reason": "样本外方向对但不显著（z=%.2f < 阈值 %.2f），%s 不生效"
                               % (z, threshold, up_name)})
    else:
        base.update({"verdict": "rejected",
                     "reason": "样本外方向相反（z=%.2f），%s 不生效" % (z, up_name)})
    if extra:
        base.update(extra)
    return base


def verify_omission_signal(lot, draws, expected_rate, num_tests=1):
    """检验「冷号（遗漏久）会在下期回补」是否成立。

    学习段末尾算每个号的遗漏，取最冷/最热各三分之一；验证段比较两组出现率。
    冷号若真的"该回补"，最冷组应显著更高（z ≥ 阈值）——否则遗漏信号不生效。
    """
    rows = [(str(p), set(ds or ())) for p, ds in (draws or []) if ds]
    rows.sort(key=lambda r: r[0])
    learn, verify, bad = _split_rows(rows)
    if bad:
        bad.update({"lot": lot, "n_learn": 0, "n_verify": 0, "z": None, "threshold": None})
        return bad
    numbers = sorted({d for _p, ds in learn for d in ds})
    if len(numbers) < 6:
        return {"lot": lot, "verdict": "insufficient", "z": None, "threshold": None,
                "n_learn": len(learn), "n_verify": len(verify),
                "reason": "号码种类太少（%d 个，至少 6 个）" % len(numbers)}
    last = {}
    for idx, (_p, ds) in enumerate(learn):
        for d in ds:
            last[d] = idx
    total = len(learn)
    omission = {d: (total - last[d] if d in last else total + 1) for d in numbers}
    order = sorted(numbers, key=lambda d: (-omission[d], d))
    k = max(1, len(order) // 3)
    cold, hot = order[:k], order[-k:]
    cold_hit, cold_n = _appearance(verify, cold)
    hot_hit, hot_n = _appearance(verify, hot)
    z = two_proportion_z(cold_hit, cold_n, hot_hit, hot_n)
    return _verdict(lot, z, bonferroni_threshold(num_tests), "遗漏/冷号信号",
                    "热号", len(learn), len(verify),
                    extra={"cold": cold, "hot": hot,
                           "verify_cold": [cold_hit, cold_n],
                           "verify_hot": [hot_hit, hot_n]})


def verify_correlation_signal(lot, draws, expected_rate, num_tests=1):
    """检验「上期号码带出的关联号会在下期出现」是否成立。

    学习段统计 "上期某号 → 下期某号" 的转移比例；验证段按上期号码算每个候选的
    转移得分，取最高/最低各三分之一，比较实际出现率。最高组应显著更高，否则不生效。
    """
    rows = [(str(p), set(ds or ())) for p, ds in (draws or []) if ds]
    rows.sort(key=lambda r: r[0])
    learn, verify, bad = _split_rows(rows)
    if bad:
        bad.update({"lot": lot, "n_learn": 0, "n_verify": 0, "z": None, "threshold": None})
        return bad
    numbers = sorted({d for _p, ds in learn for d in ds})
    if len(numbers) < 6 or len(learn) < 3:
        return {"lot": lot, "verdict": "insufficient", "z": None, "threshold": None,
                "n_learn": len(learn), "n_verify": len(verify),
                "reason": "可学的转移样本太少（号码 %d 个 / 学习 %d 期）"
                          % (len(numbers), len(learn))}
    trans = {}
    for (_p1, a), (_p2, b) in zip(learn, learn[1:]):
        for x in a:
            row = trans.setdefault(x, {})
            for y in b:
                row[y] = row.get(y, 0.0) + 1.0
    prob = {}
    for x, cnt in trans.items():
        tot = sum(cnt.values()) or 1.0
        prob[x] = {y: c / tot for y, c in cnt.items()}

    allrows = learn + verify
    start = len(learn)
    top_hit = top_n = bot_hit = bot_n = 0
    for i in range(max(1, start), len(allrows)):
        prev, act = allrows[i - 1][1], allrows[i][1]
        denom = max(1, len(prev))
        scores = {}
        for y in numbers:
            scores[y] = sum(prob.get(x, {}).get(y, 0.0) for x in prev) / denom
        order = sorted(numbers, key=lambda y: (-scores[y], y))
        k = max(1, len(order) // 3)
        top, bot = order[:k], order[-k:]
        for d in top:
            top_n += 1
            if d in act:
                top_hit += 1
        for d in bot:
            bot_n += 1
            if d in act:
                bot_hit += 1
    z = two_proportion_z(top_hit, top_n, bot_hit, bot_n)
    return _verdict(lot, z, bonferroni_threshold(num_tests), "关联/转移信号",
                    "无关号", len(learn), len(verify),
                    extra={"verify_top": [top_hit, top_n],
                           "verify_bottom": [bot_hit, bot_n]})


def gate_weights(weights, verdict):
    """按检验结论决定学到的权重能不能用。

    未通过 → 全部 1.0（不伤害）；通过 → 夹到 ±ABSORBED_RANGE；最后统一压比值。
    """
    absorbed = bool(verdict and verdict.get("verdict") == "absorbed")
    out = {}
    for d, w in (weights or {}).items():
        try:
            w = float(w)
        except (TypeError, ValueError):
            w = 1.0
        if not absorbed:
            out[d] = 1.0
            continue
        out[d] = max(1.0 - ABSORBED_RANGE, min(1.0 + ABSORBED_RANGE, w))
    return cap_ratio(out)


def cap_ratio(weights, max_ratio=MAX_RATIO):
    """最强/最弱乘数之比不得超过 max_ratio（防止把号码池压成几个号）。

    用幂次收缩 w^γ 而不是硬夹：守住比值上限，同时保持号码之间的排序，
    不会把两个本来不同的号压成同一个乘数。
    """
    vals = [v for v in (weights or {}).values() if v and v > 0]
    if len(vals) < 2:
        return dict(weights or {})
    lo, hi = min(vals), max(vals)
    if lo <= 0 or hi / lo <= max_ratio:
        return dict(weights or {})
    gamma = math.log(max_ratio) / math.log(hi / lo)
    return {d: (float(v) ** gamma if v and v > 0 else 0.0)
            for d, v in weights.items()}


def record(data_dir, lot, signal, verdict):
    """把每次检验写进账本（追加，不覆盖），供事后倒查。异常一律吞掉不影响出号。"""
    try:
        d = os.path.join(data_dir, "log")
        os.makedirs(d, exist_ok=True)
        row = {"lot": lot, "signal": signal,
               "time": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
               "verdict": verdict.get("verdict"), "z": verdict.get("z"),
               "threshold": verdict.get("threshold"), "reason": verdict.get("reason")}
        with io.open(os.path.join(d, "learning_digest.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    except Exception as e:
        logger.debug("学习消化账本写入失败(不影响出号): %s", e)
