# -*- coding: utf-8 -*-
"""大脑日报引擎 - 智能大脑第2步·长脑子

三个能力（全部免费模型优先、失败静默降级，不打扰主流程）：
1. ensure_daily_brief(lot)  生成前取当天AI简报（每天每彩种最多1次）→ 可注入 extra_hot
2. ensure_daily_summary()   当天AI复盘总结（每天1次，总结近期失误模式）
3. gen_daily_report()       生成《大脑日报》（纯统计+自动调整结论+AI总结段，人话版）
4. run_daily()              scheduler 定时入口：summary + report

数据位置：
- 简报缓存: 金水谣数据/brain/ai_brief_{lot}.json（date+brief，当天复用）
- 总结:     金水谣数据/brain/ai_summary_YYYY-MM-DD.md
- 日报:     金水谣数据/log/大脑日报_YYYY-MM-DD.md
"""
import io
import json
import logging
import math
import os
import re
import time
from datetime import datetime

# 单一真源（JS-20261204-06 P2）：期望命中基准在 config/expected_hits.py。
# 原来从 engines.prediction_service 导入会和它的延迟导入构成 A↔B 循环引用。
from config.expected_hits import PLAY_EXPECTED as _PLAY_EXPECTED
from utils.safe_json import safe_write_json

logger = logging.getLogger(__name__)

_BRAIN_DIR = os.path.join("金水谣数据", "brain")
_REPORT_DIR = os.path.join("金水谣数据", "log")
_PRED_FILE = os.path.join("金水谣数据", "predictions.json")


def _today():
    return datetime.now().strftime("%Y-%m-%d")


def _load_json(path, default=None):
    try:
        if os.path.isfile(path):
            with io.open(path, encoding="utf-8") as f:
                return json.load(f)
    except Exception as e:
        logger.debug("brain_daily 读取失败 %s: %s", path, e)
    return default


def _save_json(path, data):
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        safe_write_json(path, data)
    except Exception as e:
        logger.debug("brain_daily 写入失败 %s: %s", path, e)


def _get_ai():
    try:
        from core.ai.ai_service import get_ai_service
        return get_ai_service()
    except Exception:
        return None


def _ai_json(system_prompt, user_prompt, max_tokens=800):
    """调用AI并要求返回JSON对象，失败返回 None"""
    ai = _get_ai()
    if ai is None:
        return None
    try:
        raw = ai.chat(system_prompt, user_prompt, free_first=True, max_tokens=max_tokens)
        if not raw:
            return None
        m = re.search(r"```(?:json)?\s*(\{.*\})\s*```", raw, re.S)
        if m:
            raw = m.group(1)
        j = re.search(r"\{.*\}", raw, re.S)
        if j:
            raw = j.group(0)
        out = json.loads(raw)
        return out if isinstance(out, dict) else None
    except Exception as e:
        logger.debug("brain_daily AI调用失败: %s", e)
        return None


def _load_recent_predictions(lot=None, play_type=None, window=30):
    """从复盘数据取 (lot,type) 近N条 [lot,type,nums,hits]"""
    rows = _load_json(_PRED_FILE, [])
    if not isinstance(rows, list):
        return []
    if lot:
        rows = [r for r in rows if r.get("lot") == lot]
    if play_type:
        rows = [r for r in rows if r.get("type") == play_type]
    return rows[-window:]


# ============================================================ 1. AI 简报
def _build_brief(lot, arr):
    """近20期历史 → AI 结构化建议"""
    recent = [d for d in (arr or []) if d.get("nums")][-20:]
    if len(recent) < 10:
        return None
    lines = []
    for d in recent:
        lines.append(f"{d.get('period')}: {d.get('nums')}")
    system = (
        "你是资深彩票数据分析师。请基于给定的开奖历史序列，输出一个JSON对象，"
        '格式: {"hot":[3个最值得关注的号码,从小到大],"kill":[2个应回避的号码],'
        '"morph":"组三/组六/直选等形态提示","reason":"不超过50字的理由"}。'
        "只输出JSON，不要任何其他文字。"
    )
    out = _ai_json(system, "\n".join(lines))
    if not out:
        return None
    digits = []
    for x in (out.get("hot") or []):
        s = str(x).strip()
        if s.lstrip("-").isdigit():
            digits.append(int(s))
    kills = []
    for x in (out.get("kill") or []):
        s = str(x).strip()
        if s.lstrip("-").isdigit():
            kills.append(int(s))
    return {
        "hot": sorted(set(digits))[:5],
        "kill": sorted(set(kills))[:3],
        "morph": str(out.get("morph", ""))[:12],
        "reason": str(out.get("reason", ""))[:100],
    }


def _brief_enabled():
    """简报总开关（config.LOTTERY_AI_BRIEF_ENABLED，默认 False）。

    默认关闭的依据：预测 336s 中 97.6% 花在本简报的 AI 调用，而官方与学界已定性
    AI 不能提高中奖概率，且简报失败时 generate 仍 success=True（对出号非必需）。
    """
    try:
        import config as _cfg
        return bool(getattr(_cfg, "LOTTERY_AI_BRIEF_ENABLED", False))
    except Exception:
        return False


def _brief_timeout():
    """简报 AI 调用硬超时（秒）。超时即降级为无简报，绝不拖住出号主流程。"""
    try:
        import config as _cfg
        return int(getattr(_cfg, "LOTTERY_AI_BRIEF_TIMEOUT_SEC", 15))
    except Exception:
        return 15


def _brief_negative_ttl():
    """负面缓存有效期（秒），默认 3600（1 小时）。

    为何不锁死一整天：负面缓存是反模式高发区——若是瞬时故障（网络抖动、
    免费模型临时限流），锁死整天会导致当天再也不重试、简报整天缺失。
    业界共识是负面 TTL 应**远短于**正面缓存，且必须能自愈。
    """
    try:
        import config as _cfg
        return int(getattr(_cfg, "LOTTERY_AI_BRIEF_NEGATIVE_TTL_SEC", 3600))
    except Exception:
        return 3600


def _run_capped(fn, timeout_sec):
    """在子线程执行 fn 并限时，返回 (结果, 是否超时)。

    ai_service.chat() 不暴露 timeout 参数，故在此层用线程 join 兜底。

    ⚠️ 诚实边界（2026-10-12 全网检索确认）：线程超时**只是停止等待，
    并不能杀死已经在跑的工作**——"Do Not Pretend Threads Kill Work"。
    超时后该 AI 请求仍会在后台跑完，daemon=True 仅保证不阻碍进程退出。

    ── 2026-10-12 更正（JS-20261012-18，勿再做「推进到库层」的优化）──
    上一版此处写「真正停止工作需要库层超时，那是最优解」，方向对但**场景用错**：
    本仓 `core/ai/free_model_pool.py:: _http_call` 早就用
    `urllib.request.urlopen(req, timeout=timeout)`，库层超时**一直就位**
    （`_ais_try_free_first` 传 timeout=60）。实测每次约 40s 是**模型真实响应
    耗时**（< 60s 上限，并未被截断），40s×3 ≈ 大乐透 124s，完全吻合。
    因此「把超时推进到库层」在本仓是**伪优化，已撤销**。
    剩余影响可控：兜底超时先触发后，那次请求仍在后台跑完约 40s，不阻塞出号。
    （另注：DNS 解析确实不受 urlopen timeout 控制，但 socket.setdefaulttimeout
    是**全局**设置，会波及 Ollama 探活与 server 监听，收益 < 风险，决定不做。）
    """
    import threading
    box = {}

    def _run():
        try:
            box["v"] = fn()
        except Exception:
            box["v"] = None

    t = threading.Thread(target=_run, daemon=True)
    t.start()
    t.join(timeout_sec)
    if t.is_alive():
        return None, True
    return box.get("v"), False


def ensure_daily_brief(lot, arr=None):
    """生成前取当天AI简报（每天每彩种≤1次；失败当天不再重试）

    JS-20261012-16 三道守卫：
    ① 总开关 LOTTERY_AI_BRIEF_ENABLED（默认 False）
    ② 硬超时 LOTTERY_AI_BRIEF_TIMEOUT_SEC（默认 15s）
    ③ 负面缓存：失败/超时也按天落盘，避免每次重复支付约 123s 的学费
    """
    if not _brief_enabled():
        return None
    try:
        os.makedirs(_BRAIN_DIR, exist_ok=True)
        path = os.path.join(_BRAIN_DIR, "ai_brief_%s.json" % lot)
        data = _load_json(path, {})
        if data.get("date") == _today():
            if isinstance(data.get("brief"), dict):
                return data["brief"]
            # ③ 负面缓存：当天失败过且在 TTL 内则跳过；TTL 过期后允许自愈重试
            #    （不锁死整天——瞬时故障被锁死是负面缓存的经典反模式）
            if data.get("failed"):
                try:
                    _fts = float(data.get("failed_ts") or 0)
                except (TypeError, ValueError):
                    _fts = 0.0
                if _fts and (time.time() - _fts) < _brief_negative_ttl():
                    logger.debug("brain_daily 简报负面缓存命中(%.0fs内)，跳过重试: %s",
                                 time.time() - _fts, lot)
                    return None
        if arr is None:
            return None
        brief, timed_out = _run_capped(lambda: _build_brief(lot, arr), _brief_timeout())
        if timed_out:
            logger.warning("brain_daily 简报超时(>%ss)，本次降级为无简报: %s",
                           _brief_timeout(), lot)
        if brief is not None:
            _save_json(path, {"date": _today(), "brief": brief})
        else:
            # 失败/超时也记一笔，但带时间戳与 TTL（默认 1h），过期自动重试自愈
            _save_json(path, {"date": _today(), "brief": None, "failed": True,
                              "failed_ts": time.time()})
        return brief
    except Exception as e:
        logger.debug("brain_daily 简报失败: %s", e)
        return None


# ============================================================ 2. AI 复盘总结
def verdict_for_play(st, play_type="", num_tests=1):
    """给日报单个玩法判 (效果, 结论) —— JS-20261207-11 加显著性闸门。

    原逻辑 ratio>=1.4 就写"良好/自动加注"，30 期小样本的正常波动也能触发
    （实测排列三直选 0.53 vs 期望 0.30, ratio 1.77 被误标"良好"）——把噪声
    当规律。这里改成：均值 vs 理论期望的单样本 t 检验 + 多重比较校正。

    st: {n, avg, exp, ratio, 可选 _values=每期命中列表}
    num_tests: 本次日报同时评估的玩法总数（Bonferroni 用），调用方传入。
    返回 (eff, verdict)：只影响显示的标签文字，不写回选号、不动钱。
    """
    n = int(st.get("n") or 0)
    avg = st.get("avg")
    exp = st.get("exp")
    ratio = st.get("ratio")
    if ratio is None or not exp or exp <= 0:
        return "-", "数据不足"

    # JS-20261213-01：原写"胆拖全禁"来自 JS-20261204，但 JS-20261211-03 实测
    # 七乐彩/快乐8 胆拖并不低于随机，且生成侧早已"绝不自动删除任何玩法"。
    # 日报再写"已停用"会与真实出号矛盾，这里只给效果标签，不再宣称停用。
    if play_type == "胆拖":
        return ("偏低" if ratio < 1.0 else "正常", "维持·不自动停用")
    # 样本太少连方差都估不了：不判。
    MIN_N = 10
    if n < MIN_N:
        return "-", "样本不足·仅供参考"

    # 差的玩法只提示人工复核，不宣称"已停用"（生成侧不会删玩法）
    if ratio < 0.6:
        return "亏损", "建议人工复核"
    # 普通波动（0.6~1.4）：维持原样，不需要显著性检验
    if ratio < 1.4:
        return ("正常" if ratio >= 1.0 else "偏弱"), "维持"

    # ===== 只有 ratio>=1.4 想"自动加注"时，才必须过显著性闸门 =====
    # 单样本检验：样本均值 vs 理论期望。命中是计数，无原始值用泊松近似 var≈exp。
    vals = st.get("_values")
    if vals and len(vals) == n:
        mean = sum(vals) / n
        var = sum((v - mean) ** 2 for v in vals) / (n - 1) if n > 1 else 0.0
    else:
        mean = avg
        var = exp
    se = math.sqrt(var / n) if n else 0.0
    if se <= 0:
        return "正常", "维持"
    t_stat = (mean - exp) / se
    # Bonferroni 双侧阈值：日报一次评多个玩法，检验越多阈值越高。
    # 实测排列三直选 n=30 ratio=1.44 时 t=2.30，单检验显著但 35 检验阈值 3.19
    # → 不显著 = 噪声，正是本项目 significance_gate 抓假规律的核心逻辑。
    from statistics import NormalDist
    z_crit = NormalDist().inv_cdf(1 - (0.05 / max(1, num_tests)) / 2)
    if t_stat >= z_crit:
        return "良好", "自动加注"
    # 没过硬闸门：中性词，绝不出现"良好/加注"误导
    return "偏高", "波动范围·仅供参考"


def _stats_by_play(lot=None, window=30):
    """统计 (lot,type) 近N期: {lot: {type: {n, avg, exp, ratio}}}"""
    stats = {}
    rows = _load_recent_predictions(lot=lot, window=10000)
    buckets = {}
    for r in rows:
        key = (r.get("lot"), r.get("type"))
        buckets.setdefault(key, []).append(r.get("hits", 0))
    for (l, t), hs in buckets.items():
        hs = hs[-window:]
        exp = _PLAY_EXPECTED.get((l, t))
        st = {"n": len(hs), "avg": sum(hs) / len(hs) if hs else 0}
        st["exp"] = exp
        st["ratio"] = (st["avg"] / exp) if (exp and exp > 0) else None
        stats.setdefault(l, {})[t] = st
    return stats


def _load_recent_history(limit=50):
    rows = _load_json(_PRED_FILE, [])
    if not isinstance(rows, list):
        return []
    return rows[-limit:]


def _build_summary_text(ai_out):
    return str(ai_out or "")


def ensure_daily_summary():
    """当天AI复盘总结（每天1次）。返回总结文本，失败返回 None。"""
    try:
        path = os.path.join(_BRAIN_DIR, "ai_summary_%s.md" % _today())
        if os.path.isfile(path):
            with io.open(path, encoding="utf-8") as f:
                return f.read()
        os.makedirs(_BRAIN_DIR, exist_ok=True)
        history = _load_recent_history(60)
        if len(history) < 10:
            return None
        sample = []
        for r in history[-15:]:
            sample.append("%s %s %s hits=%s" % (r.get("lot"), r.get("period"), r.get("nums"), r.get("hits")))
        system = (
            "你是彩票预测系统的复盘教练。给定最近若干期的预测记录（格式: 彩种 期号 预测号码 hits=命中数），"
            "请用中文总结近期的失误模式与改进方向，输出一个JSON对象，"
            '格式: {"pattern":"不超过80字的失误模式总结","advice":"不超过80字的下期改进建议"}。'
            "只输出JSON，不要其他文字。"
        )
        out = _ai_json(system, "\n".join(sample), max_tokens=400)
        if not out:
            return None
        text = (
            "### AI 复盘总结 %s\n"
            "- 失误模式：%s\n"
            "- 改进建议：%s\n" % (_today(), out.get("pattern", ""), out.get("advice", ""))
        )
        with io.open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return text
    except Exception as e:
        logger.debug("brain_daily 复盘总结失败: %s", e)
        return None


# ============================================================ 3. 大脑日报
def _collect_stats():
    return _stats_by_play(window=30)


def gen_daily_report(date=None):
    """生成《大脑日报》（人话版）。返回文件路径。"""
    try:
        date = date or _today()
        stats = _collect_stats()
        lines = []
        lines.append("# 大脑日报 %s" % date)
        lines.append("")
        lines.append("> 这份日报由系统自动生成：今天的玩法健康度、自动调整结论、AI 复盘总结。")
        lines.append("")
        # JS-20261127-02：日报原本只讲命中不讲钱，会强化"命中率错觉"。
        # 补一句官方返奖率的钱视角——它对所有号码一视同仁，不进选号逻辑。
        try:
            from utils.purchase_log import official_payout_ratio
            r = official_payout_ratio("双色球")
            if r:
                lines.append("> 钱的视角：官方返奖率约 %.0f%%（每投100元长期约返%.0f元）。"
                             "这是规则定死的，选号方式改不了它；日报下面的命中数只是描述，不代表赚钱。"
                             % (r * 100, r * 100))
                lines.append("")
        except Exception:
            pass
        if not stats:
            lines.append("暂无复盘数据，明天再来。")
        for lot in sorted(stats.keys()):
            lines.append("## %s" % lot)
            lines.append("")
            lines.append("| 玩法 | 近30期 | 平均命中 | 随机期望 | 效果 | 结论 |")
            lines.append("|------|-------|---------|---------|------|------|")
            # JS-20261207-11：日报总评估数作为 Bonferroni 多重校正的检验数。
            num_tests = sum(len(v) for v in stats.values())
            for t, st in sorted(stats[lot].items(), key=lambda x: -(x[1]["ratio"] if x[1]["ratio"] is not None else 1)):
                ratio = st["ratio"]
                eff, verdict = verdict_for_play(st, t, num_tests=num_tests)
                exp_txt = "%.2f" % st["exp"] if st["exp"] else "-"
                ratio_txt = "%.0f%%" % (ratio * 100) if ratio is not None else "-"
                lines.append("| %s | %d | %.2f | %s | %s | %s |" % (t, st["n"], st["avg"], exp_txt, eff, verdict))
            lines.append("")
        summary = ensure_daily_summary()
        if summary:
            lines.append("## AI 复盘总结")
            lines.append("")
            lines.append(summary)
        os.makedirs(_REPORT_DIR, exist_ok=True)
        out_path = os.path.join(_REPORT_DIR, "大脑日报_%s.md" % date)
        with io.open(out_path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        logger.info("大脑日报已生成: %s", out_path)
        return out_path
    except Exception as e:
        logger.debug("brain_daily 日报失败: %s", e)
        return None


# ============================================================ 4. 定时入口
def run_daily():
    """scheduler 每天1次：AI总结 + 日报"""
    try:
        ensure_daily_summary()
    except Exception as e:
        # JS-20261201：基线后多出的静默吞异常，降级继续但必须留痕
        logger.warning("[大脑日报] 每日总结失败(降级继续): %s", e)
    try:
        gen_daily_report()
    except Exception:
        pass
    return True
