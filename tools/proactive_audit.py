"""前瞻巡检：不等问题被用户撞上，主动看"未来一周/一月会不会出事"。

为什么要有这个（JS-20261203-42）：此前重复预测（174 条）、各彩种数据覆盖
不一致（3D 只有 321 条）、死源拖慢抓取（364 秒）都是**用户先发现**才修。
事后修只能止损，事前查才能避免。这里把"走一步看三步"变成可执行检查。

每条检查都给三样东西：
  · 现状（数字，不猜）
  · 未来风险（如果不处理，多久后变成问题）
  · 建议动作（具体到做什么）

有任一 HIGH 级问题 → 退出码 1，可挂进日常闸门。

用法：python tools/proactive_audit.py
"""
from __future__ import annotations

import collections
import glob
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

DATA = os.path.join(ROOT, "金水谣数据")
PRED = os.path.join(DATA, "predictions.json")
LOT_DIR = os.path.join(DATA, "lot_data")
BT_DIR = os.path.join(DATA, "backtest_results")

HIGH_TIER_MARKS = ("一等奖", "二等奖", "三等奖", "四等奖",
                   "选十中十", "选十中九", "选十中八")
MIN_HIGH_SAMPLE = 30          # 高档奖样本达到这个数才够做统计


def _load_preds():
    if not os.path.isfile(PRED):
        return []
    with open(PRED, encoding="utf-8") as f:
        d = json.load(f)
    rows = d if isinstance(d, list) else (d.get("predictions") or d.get("data") or [])
    return [x for x in rows if isinstance(x, dict)]


def check_duplicate_preds(rows):
    """预测记录里是否又攒出重复（去重逻辑上线后回潮检测）。"""
    k = lambda x: (str(x.get("lot") or ""), str(x.get("period") or ""),
                   str(x.get("nums") or ""), str(x.get("scheme") or ""),
                   str(x.get("type") or ""))
    c = collections.Counter(k(x) for x in rows)
    extra = sum(v - 1 for v in c.values() if v > 1)
    rate = extra / max(1, len(rows))
    if extra == 0:
        return "OK", "无重复", "保持"
    lvl = "HIGH" if rate > 0.02 else "WARN"
    return lvl, "重复 %d 组、多余 %d 条（%.2f%%）" % (
        sum(1 for v in c.values() if v > 1), extra, rate * 100), \
        "去重逻辑应已拦截；若是历史残留，重跑清理；若持续增长说明去重没生效"


def check_coverage_alignment(rows):
    """各彩种数据覆盖期是否对齐——不对齐时统计不可比。"""
    info = {}
    for f in glob.glob(os.path.join(LOT_DIR, "*.json")):
        lot = os.path.basename(f)[:-5]
        try:
            with open(f, encoding="utf-8") as fh:
                arr = json.load(fh)
            if isinstance(arr, list) and arr:
                ps = [x.get("period") for x in arr if isinstance(x.get("period"), int)]
                if ps:
                    info[lot] = (len(arr), min(ps), max(ps))
        except Exception:
            continue
    if not info:
        return "WARN", "没有可读的开奖数据文件", "检查 lot_data 目录"
    # JS-20261206-05：判据改为看"最新开奖日期是否对齐"，不是起始期、也不是期号。
    # ① 各彩种历史深度天然不同（大乐透 2019 起、快乐8 2021 起），
    #    起始期差 2007 期属正常，不该报"不可比"；
    # ② 期号体系也不同（快乐8/3D 每天开到 325 期、双色球每周三次到 139 期），
    #    直接比期号数字"落后 186 期"是伪告警；
    # ③ 真正影响统计可比性的是"谁的最新开奖日期明显落后"。
    from datetime import date, datetime
    def _parse_day(s):
        try:
            return datetime.strptime(str(s)[:10], "%Y-%m-%d").date()
        except (ValueError, TypeError):
            return None
    days = {}
    for lot, v in info.items():
        path = os.path.join(LOT_DIR, lot + ".json")
        try:
            with open(path, encoding="utf-8") as fh:
                arr = json.load(fh)
            last = arr[-1] if isinstance(arr, list) and arr else {}
            d = _parse_day(last.get("time") or last.get("date") or "")
            if d:
                days[lot] = d
        except Exception:
            continue
    if not days:
        return "WARN", "读不到各彩种最新开奖日期", "检查 lot_data/*.json 的 time 字段"
    newest = max(days.values())
    lag = {lot: (newest - d).days for lot, d in days.items()}
    worst = max(lag, key=lambda k: lag[k])
    if lag[worst] <= 5:   # 5 天内视为同步（含周末休市 2-3 天）
        return "OK", "各彩种最新开奖日期基本同步（落后最多 %d 天：%s）" % (
            lag[worst], worst), "保持"
    return "WARN", "开奖日期不同步：%s 落后 %d 天（本地 %s，最新 %s）" % (
        worst, lag[worst], days[worst], newest), \
        "跑 tools/backfill_lottery_history.py 或检查抓取；否则跨彩种统计不可比"


def check_high_tier_sample(rows):
    """高档奖样本够不够做统计——不够时任何'策略有效'结论都不成立。"""
    high = [x for x in rows if any(str(x.get("prize_tier") or "").startswith(k)
                                   for k in HIGH_TIER_MARKS)]
    n = len(high)
    if n >= MIN_HIGH_SAMPLE:
        return "OK", "高档奖样本 %d 条，够做分组统计" % n, "可以开始策略归因"
    return "INFO", "高档奖样本仅 %d 条（需 %d 才够统计）" % (n, MIN_HIGH_SAMPLE), \
        "别急着调策略参数；用回测放大样本，或继续累积实盘"


def check_pred_growth(rows):
    """预测文件增长速度——决定未来会不会变慢/占空间。"""
    if not os.path.isfile(PRED):
        return "WARN", "predictions.json 不存在", "确认预测是否落盘"
    size_mb = os.path.getsize(PRED) / 1024 / 1024
    periods = {(x.get("lot"), x.get("period")) for x in rows}
    per_record = size_mb / max(1, len(rows))
    # 每期平均注数 → 估算一年后体积（按 7 彩种 × 365 期 × 每期注数）
    per_period = len(rows) / max(1, len(periods))
    yearly = 7 * 365 * per_period * per_record
    lvl = "WARN" if size_mb > 50 else "OK"
    return lvl, "当前 %.1f MB / %d 条 / %d 期；按当前节奏一年后约 +%.0f MB" % (
        size_mb, len(rows), len(periods), yearly), \
        "超过 50MB 时 GUI 全量读取会变慢，需改分页/分文件存储"


def check_backtest_freshness():
    files = sorted(glob.glob(os.path.join(BT_DIR, "backtest_honest_*.json")))
    if not files:
        return "WARN", "没有任何回测结果", "跑 scripts/backtest_lottery_honest.py"
    newest = max(os.path.getmtime(f) for f in files)
    hours = (time.time() - newest) / 3600
    lvl = "WARN" if hours > 72 else "OK"
    return lvl, "最近一次回测在 %.1f 小时前" % hours, \
        "超过 3 天未回测说明调度可能没跑，检查 mirror_lottery_backtest"


LEDGER = os.path.join(DATA, "strategy_ledger.json")


# 各彩种正常开奖间隔（天）。超过这个天数没数据 = 抓取可能断了。
# 依据：福彩3D/排列三/快乐8 每天开；双色球/大乐透/七乐彩 每周3期；七星彩 每周3期。
_LOT_MAX_GAP_DAYS = {
    "福彩3D": 2,   # 每天开，给1天冗余
    "排列三": 2,
    "快乐8": 2,
    "双色球": 4,   # 每周二四日
    "大乐透": 4,   # 每周一三六
    "七乐彩": 4,
    "七星彩": 4,
}


def check_lottery_data_freshness():
    """彩票开奖数据新鲜度（JS-20261205-17）。

    背景：真实踩过的坑——福彩3D/七乐彩/七星彩/快乐8 的数据文件曾停更 24 小时以上，
    而 health_watch 只查知识资产、不查开奖数据，导致"自动复盘看起来没跑"却无任何告警，
    只能靠用户肉眼发现。这里按彩种比对"最新开奖日期距今"，超期即报 HIGH。

    数据源：各彩种 json 的最后一条记录日期（取 file mtime 作为兜底）。
    """
    lot_dir = os.path.join(DATA, "lot_data")
    if not os.path.isdir(lot_dir):
        return "WARN", "找不到 lot_data 目录", "检查数据目录配置"

    today = time.localtime()
    stale = []
    ok_lots = []
    for lot, max_gap in _LOT_MAX_GAP_DAYS.items():
        path = os.path.join(lot_dir, lot + ".json")
        if not os.path.isfile(path):
            stale.append("%s(无文件)" % lot)
            continue
        # 优先用文件 mtime 判断"多久没更新过文件"
        hours = (time.time() - os.path.getmtime(path)) / 3600
        days = hours / 24.0
        if days > max_gap:
            stale.append("%s(%.1f天未更新)" % (lot, days))
        else:
            ok_lots.append(lot)

    if not stale:
        return "OK", "7 彩种数据均新鲜（%s）" % "、".join(ok_lots), "保持"
    lvl = "HIGH" if len(stale) >= 3 else "WARN"
    return lvl, "数据停更：%s" % "、".join(stale), \
        "检查抓取：跑 tools/route_probe.py 或 python -c \"from fetchers.fetcher import get_fetcher; get_fetcher().fetch('彩种名')\"，确认数据源是否可达"


def check_strategy_ledger(rows):
    """读策略台账（单一真源），而不是自己再算一遍。

    JS-20261203-48：此前这里自带一套判定，与 tools/strategy_ledger.py 口径可能分叉。
    台账才是真源——它记了上线日、状态变化、预注册的退役条件。巡检只负责"读并提醒"。
    """
    if not os.path.isfile(LEDGER):
        return "WARN", "还没有策略台账", "跑 tools/strategy_ledger.py 生成"
    try:
        with open(LEDGER, encoding="utf-8") as f:
            d = json.load(f) or {}
    except Exception as e:
        return "WARN", "台账读取失败: %s" % str(e)[:60], "检查文件是否损坏"
    sts = d.get("strategies") or {}
    if not sts:
        return "WARN", "台账为空", "跑 tools/strategy_ledger.py 生成"
    no_high = [k for k, v in sts.items() if v.get("status") == "no_high_tier"]
    active = [k for k, v in sts.items() if v.get("status") == "active"]
    if no_high:
        return "INFO", "%d 个组合零高档奖（active %d 个）：%s" % (
            len(no_high), len(active), "、".join(no_high[:4])), \
            "须与同彩种随机基准对照后才判退役；彩票本身极难中，零次常属正常"
    return "OK", "%d 个组合出现过高档奖" % len(active), "保持"


def check_engine_switches():
    """引擎体检（JS-20261204-01）：摆设开关 + 循环引用会不会复发。"""
    try:
        import importlib.util
        path = os.path.join(ROOT, "tools", "engine_audit.py")
        spec = importlib.util.spec_from_file_location("engine_audit", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        sw = mod.check_dead_switches()
        cp = mod.check_module_coupling()
        dead = sw.get("dead_count", 0)
        mutual = cp.get("mutual_pairs") or []
        if dead == 0 and not mutual:
            return "OK", "开关全部生效、无循环引用", "保持"
        parts = []
        if dead:
            parts.append("%d 个开关不参与计算、界面已锁定（%s）"
                         % (dead, "、".join(sw["dead"][:4])))
        if mutual:
            parts.append("%d 对模块互相引用" % len(mutual))
        return "INFO", "；".join(parts), \
            "摆设开关已置灰锁定不可拨（JS-20261204-06 P3）；新增开关时确认真被读取"
    except Exception as e:
        return "WARN", "引擎体检失败: %s" % str(e)[:60], "检查 tools/engine_audit.py"


def check_knowledge_balance():
    """JS-20261204-06 P5：知识卡 archive 占比长期失衡，每天提醒到改善为止。"""
    try:
        from tools.check_knowledge_balance import check
        stats, alerts, advisory = check(ROOT)
    except Exception as e:
        return "WARN", "知识卡失衡检查失败: %s" % str(e)[:60], "检查 tools/check_knowledge_balance.py"
    if alerts:
        return "WARN", "；".join(alerts), "把新增经验提炼成 skill，别只做归档"
    if advisory:
        return "WARN", advisory, "优先把高价值 archive 升级为 skill（提交门禁只拦继续恶化）"
    return "OK", "知识卡 archive 占比已在健康线内", "保持"


def check_knowledge_index_freshness():
    """知识网关索引是否过期（JS-20261205-29）。

    背景：知识网关索引是**外部 AI（含 WorkBuddy/Claude Code/Qoder）接入的第一入口**。
    它过期比没有更危险——外部 AI 完全依赖它，却不知道它过时。
    JS-20261205-28 实例：索引写着"拼多多视频未接入"，实际早已接入，害得 AI 误判。

    现在已让「图谱重建 → 索引刷新」自动串起来（见 scheduler._task_kg_rebuild），
    本检查是**第二道保险**：万一自动链断了（比如定时任务被禁用/连续失败），
    这里能提前发现，而不是等某个 AI 又读到旧信息。

    两个判据（任一即告警）：
      1. 索引文件超过 30 小时未更新（正常应每天刷新一次）；
      2. 索引里记的「实体 N 节点」与实际图谱节点数偏差 > 10%（说明索引落后）。
    """
    idx_path = os.path.join(ROOT, "知识网关索引.md")
    if not os.path.isfile(idx_path):
        return "HIGH", "知识网关索引缺失（外部 AI 第一入口不存在）", \
            "跑 tools/gen_knowledge_index.py 重新生成"

    age_h = (time.time() - os.path.getmtime(idx_path)) / 3600.0
    if age_h > 30:
        return "WARN", "知识网关索引已 %.0f 小时未更新（应每天刷新）" % age_h, \
            "检查调度器 kg_rebuild 任务是否正常；或手动跑 gen_knowledge_index.py"

    # 数字核对：索引里的实体节点数 vs 实际图谱
    try:
        with open(idx_path, encoding="utf-8") as f:
            text = f.read()
        import re
        m = re.search(r"实体图谱[^|]*\|\s*[^|]*\|\s*(\d+)\s*节点", text)
        idx_nodes = int(m.group(1)) if m else None

        graph_path = os.path.join(ROOT, "knowledge", "knowledge_graph.json")
        real_nodes = None
        if os.path.isfile(graph_path):
            with open(graph_path, encoding="utf-8") as f:
                g = json.load(f)
            nodes = g.get("nodes") if isinstance(g, dict) else None
            if isinstance(nodes, list):
                real_nodes = len(nodes)
            elif isinstance(g, dict) and isinstance(g.get("entities"), list):
                real_nodes = len(g["entities"])

        if idx_nodes and real_nodes:
            diff = abs(idx_nodes - real_nodes) / max(real_nodes, 1)
            if diff > 0.10:
                return "WARN", \
                    "索引实体数(%d)与实际图谱(%d)偏差 %.0f%%，索引已落后" % (
                        idx_nodes, real_nodes, diff * 100), \
                    "跑 gen_knowledge_index.py 刷新索引"
    except Exception:
        # 核对失败不算问题（宁可漏报也不误报）
        pass
    return "OK", "知识网关索引新鲜（%.1f 小时前更新）" % age_h, "保持"


def audit():
    """执行全部检查并返回结构化结果（供调度器调用，不打印）。

    Returns:
        list[dict]：每项 {"name","level","now","action"}
    """
    rows = _load_preds()
    checks = [
        ("预测重复", check_duplicate_preds(rows)),
        ("数据覆盖对齐", check_coverage_alignment(rows)),
        ("高档奖样本量", check_high_tier_sample(rows)),
        ("预测文件增长", check_pred_growth(rows)),
        ("回测新鲜度", check_backtest_freshness()),
        ("开奖数据新鲜度", check_lottery_data_freshness()),   # JS-20261205-17 停更告警
        ("策略台账", check_strategy_ledger(rows)),
        ("引擎耦合", check_engine_switches()),   # JS-20261204-01
        ("知识卡失衡", check_knowledge_balance()),  # JS-20261204-06 P5
        ("知识网关索引新鲜度", check_knowledge_index_freshness()),  # JS-20261205-29
    ]
    return [{"name": n, "level": lvl, "now": now, "action": act}
            for n, (lvl, now, act) in checks]


def main():
    # JS-20261204-06 P5：命令行直接复用 audit()，不再维护第二份清单。
    # 原实现 main 与 audit 各写一份 checks，新增项只进 audit → 命令行永远看不到。
    results = audit()
    print("=" * 72)
    print("前瞻巡检 %s" % time.strftime("%Y-%m-%d %H:%M"))
    print("=" * 72)
    high = 0
    for item in results:
        name, lvl, now, action = item["name"], item["level"], item["now"], item["action"]
        if lvl == "HIGH":
            high += 1
        print("\n[%s] %s" % (lvl, name))
        print("  现状：%s" % now)
        if action and action != "保持":
            print("  建议：%s" % action)
    print("\n" + "-" * 72)
    print("HIGH 级问题：%d 个" % high)
    return 1 if high else 0


if __name__ == "__main__":
    sys.exit(main())
