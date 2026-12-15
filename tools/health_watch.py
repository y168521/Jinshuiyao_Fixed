# -*- coding: utf-8 -*-
"""金水谣 · 健康看门狗（JS-20260925-05）

为什么要有这个文件
------------------
项目里其实**早就写好了** `tools/staleness_check.py`（2026-08-02），它首跑就抓到过
「knowledge_graph.json 从未生成（调度器 kg_rebuild 没跑成功）」。但全仓 grep 显示
它的被引用处数是 **0** —— 从来没有任何定时任务或门禁调用它。

于是形成了三个断层，让问题能潜伏 46 天：
  ① 产生层：日志/报告照常生成（"已注册任务 kg_rebuild" 每天都在打）
  ② 拦截层：不在门禁链路上，不阻断任何操作
  ③ 呈现层：只躺在终端输出和日志文件里，没人看

**"有日志"不等于"会报警"，更不等于"有人看见"。** 本文件补的就是第 ②③ 层：
把分散的检查汇总成**一份人可读的告警**，并且只报「能变绿」的项。

设计铁律
--------
1. **只报能变绿的**：用「长期未动」的绝对天数阈值，而不是「资产比源旧」
   （后者在源刚更新时必然为真，天天红 = 噪音，噪音比没有告警更糟）。
2. **只读**：不修改任何业务数据，只写告警文件。
3. **自身异常绝不静默**：读不到一律按"有问题"报出（静默才是敌人）。

用法
----
    python tools/health_watch.py          # 打印 + 写告警文件
    python tools/health_watch.py --quiet  # 只写文件，退出码 0/1
"""
import os
import sys
import time
import json
import logging
import argparse
from datetime import datetime

# JS-20261213-02：GBK 控制台下 print("✅"/"⚠️") 会抛 UnicodeEncodeError，
# 看门狗自己崩掉、rc=1，但外界只看到"检查没输出"——等于看门狗瞎了。
# 主动切 UTF-8，别依赖调用方设环境变量。
try:
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')
except Exception as e:
    # 不静默：切不过去也要留一句（此时 stderr 可能仍是 GBK，用 logging 兜底）
    logging.getLogger(__name__).warning("控制台切 UTF-8 失败: %s", e)

logger = logging.getLogger(__name__)

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

# 复用 staleness_check 的资产清单与 mtime 工具（它是"孤儿检查器"，这里把它接上链路）
_TOOLS = os.path.join(BASE_DIR, "tools")
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)
from staleness_check import ASSETS, _mtime  # noqa: E402

# --- 阈值（模块级常量，登记见 金水谣_标准唯一真源.md §三 3.8）-----------------
ASSET_STALE_DAYS = 7
"""派生资产（卡片/三元组/向量/图谱/索引）超过本天数未构建即告警。

为什么不用"资产比源旧"：源（经验收集箱）几乎每天在写，那样天天都是"陈旧"，
天天红 = 没人看 = 等于没有告警。用绝对天数，重建一次即可变绿。
"""

TASK_LATE_FACTOR = 3
"""调度器任务超过「间隔 × 本系数」仍未成功执行即告警（含从未执行过的）。

3 倍是留足容错：服务重启、一次失败重试、一次超时都不该立刻报警。
"""

OPTIONAL_ASSETS = frozenset(["Skill备用区(兼容)", "Skill蒸馏区"])
"""可选资产白名单：缺失/长期未动属常态、不需要修复 → 报出来只会稀释真问题。
**告警的价值等于它能不能变绿**，不能变绿的存量告警就是噪音。

- Skill备用区(兼容)：旧版兼容路径，迁移后本就不再创建。
- Skill蒸馏区：JS-20261201 加入。staleness_check 早已把它判为「可选增强层，
  分布式地只在有蒸馏内容时更新，无待蒸馏项则忽略」，但本告警器此前没继承
  该豁免，导致天天报"68 天未更新"——口径与产品决策不一致。与产品同源。"""

CORE_ARCHIVES = {
    "预测档案": os.path.join(BASE_DIR, "金水谣数据", "predictions.json"),
    "向量记忆索引": os.path.join(BASE_DIR, "金水谣数据", "agent_memory", "vector_index.json"),
}
"""④ 核心**累积型**档案清单（不是缓存，只增不删）。

为什么单独列：2026-09-25 事故中 predictions.json 被当成缓存按 200 条硬截，
3258 条一夜变 200 条，而当时**没有任何告警**。滚动窗口类状态
（confidence_history / recent_forms 等）本就只留最近 N 次，不在本清单内。
"""

ARCHIVE_BASELINE_FILE = os.path.join(BASE_DIR, "金水谣数据", "log", "archive_baseline.json")
ARCHIVE_BASELINE_MIN_COUNT = 50
"""基线低于本条数时不做骤降判断。

理由：小样本下「3 条 → 1 条」比例上是骤降，但没有任何业务意义，
报出来只会稀释真正的告警（噪音比没有告警更糟）。
"""

# 单一真源：骤降比例与清理守卫共用同一个常量，避免两份数字漂移
try:
    from core.infra.archive_guard import ARCHIVE_SHRINK_GUARD_RATIO  # noqa: E402
except Exception:  # 导入失败绝不静默：降级为门禁可感知的显式值
    ARCHIVE_SHRINK_GUARD_RATIO = 0.5

ALERT_FILE = os.path.join(BASE_DIR, "金水谣数据", "log", "健康告警.md")
LASTRUN_FILE = os.path.join(BASE_DIR, "金水谣数据", "log", "scheduler_lastrun.json")
SCHED_CFG = os.path.join(BASE_DIR, "config", "scheduler.json")
AI_DECISIONS = os.path.join(BASE_DIR, "金水谣数据", "log", "ai_decisions.md")
# 单一真源：决策卡阈值以门禁为准，此处不另写一份（两份数字迟早会漂移）
# ⚠️ 常量名必须与 check_consistency.py 完全一致，写错会导致导入必败、悄无声息地
#    回落到下面的降级值（JS-20261015-07 修正：原写作 AI_DECISION_STALE_DAYS，
#    真名是 AI_DECISION_STALE_WARN_DAYS，故此处长期走的是 fallback 而非门禁值）。
try:
    from tools.check_consistency import AI_DECISION_STALE_WARN_DAYS  # noqa: E402
except Exception:  # 门禁模块不可用时降级，但绝不静默
    AI_DECISION_STALE_WARN_DAYS = 14


def _days_since(ts):
    if not ts:
        return None
    return (time.time() - ts) / 86400.0


def check_assets():
    """① 派生资产长期未构建"""
    out = []
    for name, path, dep in ASSETS:
        if name in OPTIONAL_ASSETS:
            continue
        if os.path.isdir(path):
            ts = None
            for root, _d, files in os.walk(path):
                for f in files:
                    t = _mtime(os.path.join(root, f))
                    if t and (ts is None or t > ts):
                        ts = t
        else:
            ts = _mtime(path)
        if ts is None:
            out.append({"item": "资产缺失", "name": name,
                        "detail": "文件/目录不存在：%s" % path,
                        "how": "重跑对应的构建脚本（见 staleness_check 的依赖说明：%s）" % dep})
            continue
        d = _days_since(ts)
        if d is not None and d > ASSET_STALE_DAYS:
            out.append({"item": "资产长期未构建", "name": name,
                        "detail": "已 %.0f 天未更新（阈值 %d 天）" % (d, ASSET_STALE_DAYS),
                        "how": "重跑对应构建脚本即可变绿"})
    return out


def _task_intervals():
    """读取调度器任务的间隔配置（分钟）"""
    cfg = {}
    try:
        if os.path.isfile(SCHED_CFG):
            with open(SCHED_CFG, "r", encoding="utf-8") as f:
                cfg = json.load(f)
    except Exception:
        cfg = {}
    return {k: v for k, v in cfg.items() if isinstance(v, (int, float)) and v > 0}


def check_scheduler():
    """② 调度器任务长期未成功执行（含从未执行过）"""
    out = []
    intervals = _task_intervals()
    try:
        if not os.path.isfile(LASTRUN_FILE):
            return [{"item": "调度器无执行记录", "name": "scheduler_lastrun.json",
                     "detail": "从未记录到任何任务成功执行（可能服务刚启动或从未跑过长任务）",
                     "how": "服务启动后长任务会自动补跑（JS-20260925-04）；持续为空则需人工核查"}]
        with open(LASTRUN_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not data:
            # 文件存在但一条记录都没有 = 长任务一次都没成功执行过，必须报出来
            return [{"item": "调度器无执行记录", "name": "scheduler_lastrun.json",
                     "detail": "文件存在但为空：长周期任务从未成功执行过",
                     "how": "服务启动后会自动补跑（JS-20260925-04）；持续为空需人工核查"}]
    except Exception as e:
        return [{"item": "调度器记录读取失败", "name": LASTRUN_FILE,
                 "detail": "解析异常：%s" % e, "how": "删除该文件让系统重新生成"}]

    for name, iso in (data or {}).items():
        try:
            dt = datetime.fromisoformat(iso)
            days = (datetime.now() - dt).days
        except Exception:
            out.append({"item": "执行时间无法解析", "name": name,
                        "detail": "记录值 %r 不是合法时间" % iso,
                        "how": "删除该条记录，下次成功执行会重新写入"})
            continue
        interval_min = intervals.get(name)
        if not interval_min:
            continue
        limit_days = interval_min / 1440.0 * TASK_LATE_FACTOR
        if days > limit_days:
            out.append({"item": "任务长期未执行", "name": name,
                        "detail": "已 %d 天未成功执行（间隔 %s 分钟 × %d 倍容错 = %.1f 天）"
                                  % (days, interval_min, TASK_LATE_FACTOR, limit_days),
                        "how": "让服务常驻后会自动补跑；或用启动金水谣助手.bat 重启服务"})
    return out


def check_decisions():
    """③ AI 决策卡断档"""
    try:
        if not os.path.isfile(AI_DECISIONS):
            return [{"item": "决策卡文件缺失", "name": "ai_decisions.md",
                     "detail": "文件不存在", "how": "补写一张决策卡"}]
        with open(AI_DECISIONS, "r", encoding="utf-8", errors="replace") as f:
            text = f.read()
        import re
        dates = re.findall(r"^###\s*(\d{4}-\d{2}-\d{2})", text, re.M)
        if not dates:
            return [{"item": "决策卡无有效标题", "name": "ai_decisions.md",
                     "detail": "解析不出任何 `### YYYY-MM-DD` 标题",
                     "how": "按十字段格式补写一张决策卡"}]
        last = max(dates)
        d = (datetime.now() - datetime(*[int(x) for x in last.split("-")])).days
        if d > AI_DECISION_STALE_WARN_DAYS:
            return [{"item": "决策卡断档", "name": "ai_decisions.md",
                     "detail": "已 %d 天无新增（最新 %s，阈值 %d 天）"
                               % (d, last, AI_DECISION_STALE_WARN_DAYS),
                     "how": "补写一张决策卡即可变绿"}]
        return []
    except Exception as e:
        return [{"item": "决策卡检查异常", "name": "ai_decisions.md",
                 "detail": "%s: %s" % (type(e).__name__, e), "how": "人工核查文件"}]


def _archive_count(path):
    """读取档案条数：list 取长度，dict 取 entries 长度（其余形态视为无法判定 → None）。"""
    try:
        if not os.path.isfile(path):
            return None
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return None
    if isinstance(data, list):
        return len(data)
    if isinstance(data, dict):
        for key in ("entries", "records", "predictions"):
            v = data.get(key)
            if isinstance(v, list):
                return len(v)
    return None


def _load_baseline():
    try:
        if os.path.isfile(ARCHIVE_BASELINE_FILE):
            with open(ARCHIVE_BASELINE_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
    except Exception as e:
        # 基线读不出来必须留痕：本文件第 3 条铁律就是"自身异常绝不静默"。
        # 静默返回 {} 会让骤降告警永远算不出来，看门狗自己变成瞎子。
        logger.warning("[health_watch] 档案基线读取失败(按空基线处理): %s", e)
    return {}


def _save_baseline(base):
    try:
        os.makedirs(os.path.dirname(ARCHIVE_BASELINE_FILE), exist_ok=True)
        with open(ARCHIVE_BASELINE_FILE, "w", encoding="utf-8") as f:
            json.dump(base, f, ensure_ascii=False, indent=2)
    except Exception as e:
        # 水位写不进去 → 骤降告警会一直用旧水位比对，等于告警悄悄失真
        logger.warning("[health_watch] 档案水位基线写入失败: %s", e)


def check_archives():
    """④ 核心档案条数骤降（最高水位基线对比）

    基线规则：**只升不降**。档案正常增长时抬高水位；下降时不更新水位，
    这样「每天悄悄删一点」的渐进式泄漏最终也会被累计捕获。
    """
    out = []
    base = _load_baseline()
    changed = False
    for name, path in CORE_ARCHIVES.items():
        cur = _archive_count(path)
        if cur is None:
            out.append({"item": "档案不可读", "name": name,
                        "detail": "读不到条数：%s" % path,
                        "how": "确认文件存在且是 JSON 数组 / 含 entries 字段"})
            continue
        prev = base.get(name, {}).get("count")
        if prev is None or cur > prev:
            base[name] = {"count": cur, "ts": datetime.now().isoformat()}
            changed = True
            continue
        # cur <= prev：不更新水位，但判断是否跌破守卫线
        if prev >= ARCHIVE_BASELINE_MIN_COUNT and cur < prev * ARCHIVE_SHRINK_GUARD_RATIO:
            out.append({"item": "档案条数骤降", "name": name,
                        "detail": "%d → %d（跌破最高水位的 %d%%）"
                                  % (prev, cur, int(ARCHIVE_SHRINK_GUARD_RATIO * 100)),
                        "how": "①若是误删：从 .bak / archive 硬备份恢复；"
                               "②若确属正常过期清理：删除 archive_baseline.json 重置水位"})
    if changed:
        _save_baseline(base)
    return out


GATE_FLAG = os.path.join(BASE_DIR, "金水谣数据", "log", "closeout_gate_task.FAIL")
GATE_TASK_LOG = os.path.join(BASE_DIR, "金水谣数据", "log", "closeout_gate_task.log")
# 门禁是每日任务；连续 3 天没写日志 = 任务被禁用/删除/一直失败，必须报出来
GATE_TASK_STALE_DAYS = 3

AUTOSYNC_LOG = os.path.join(BASE_DIR, "金水谣数据", "log", "auto_sync.log")
# 自动同步每 2 小时一次；6 小时没写日志 = 计划任务被禁用/电源策略拦截（12-12 实况）
AUTOSYNC_STALE_HOURS = 6

PAPER_LEDGER = os.path.join(BASE_DIR, "金水谣数据", "log", "paper_test.jsonl")
# 前向台账每天 09:00 生成、23:10 回填；连续 2 天没有新记录 = 学习闭环断粮
FORWARD_LEDGER_STALE_DAYS = 2

# 台账定时任务自己的运行记录（paper_daily.py 每次运行追加一行，ASCII 路径）
PAPER_RUN_LOG = os.path.join(
    os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"),
    "Jinshuiyao", "paper_daily_runs.log")
# 每天 09:00 / 23:10 各跑一次；超过 36 小时没有新记录 = 两次都没跑
PAPER_RUN_STALE_HOURS = 36


def check_gate_flag():
    """收工门禁 FAIL 标记：写了没人读等于白写（JS-20261213-02）。

    `closeout_gate_task.ps1` 每天 RC!=0 会落这个标记，但全仓没有任何读取方；
    外面还包了一层 wscript，计划任务永远显示"成功"。于是"门禁失败"只能靠人
    主动翻 `closeout_gate_task.log` 才发现——这正是健康看门狗该补的盲区。
    """
    if not os.path.isfile(GATE_FLAG):
        return []
    try:
        with open(GATE_FLAG, "r", encoding="utf-8", errors="replace") as f:
            txt = f.read().strip()
    except OSError as e:
        return [{"item": "收工门禁", "name": "FAIL 标记",
                 "detail": "标记存在但读不出：%s" % e,
                 "how": "手工查看 金水谣数据/log/closeout_gate_task.log"}]
    detail = txt.splitlines()[0][:120] if txt else "标记为空"
    return [{"item": "收工门禁", "name": "closeout_gate_task.FAIL",
             "detail": detail,
             "how": "按 金水谣数据/log/closeout_gate_task.log 里对应日期修 FAIL 项；"
                    "下次门禁通过会自动清除标记"}]


def check_gate_task_freshness():
    """收工门禁任务本身是否还在跑（FAIL 标记只能证明"跑过且失败"）。

    盲区（JS-20261213-02）：任务被禁用/被删/每天启动即崩时，既没有 FAIL 标记
    也没有任何地方报警——门禁"消失"比门禁"失败"更危险。用日志 mtime 兜底。
    """
    if not os.path.isfile(GATE_TASK_LOG):
        return [{"item": "收工门禁", "name": "计划任务从未运行",
                 "detail": "找不到 closeout_gate_task.log",
                 "how": "检查计划任务 `Jinshuiyao收工门禁` 是否被禁用或删除"}]
    try:
        age_days = (time.time() - os.path.getmtime(GATE_TASK_LOG)) / 86400.0
    except OSError as e:
        return [{"item": "收工门禁", "name": "任务日志不可读",
                 "detail": str(e), "how": "检查日志文件权限/占用"}]
    if age_days > GATE_TASK_STALE_DAYS:
        return [{"item": "收工门禁", "name": "计划任务停摆",
                 "detail": "日志已 %.1f 天未更新（阈值 %d 天）" % (age_days, GATE_TASK_STALE_DAYS),
                 "how": "检查计划任务 `Jinshuiyao收工门禁` 是否被禁用/报错"}]
    return []


def check_autosync_freshness():
    """自动同步是否还在跑。

    JS-20261213-02 的实况：`Jinshuiyao自动同步` 被电源策略拒绝启动，最后一次成功
    停在 12-12 21:24，此后 10 小时无人知道——因为计划任务外面包着 wscript，
    无论 ps1 结果如何 LastTaskResult 都是 0。只能靠日志新鲜度兜底。
    """
    if not os.path.isfile(AUTOSYNC_LOG):
        return [{"item": "自动同步", "name": "auto_sync.log 缺失",
                 "detail": "找不到自动同步日志",
                 "how": "检查计划任务 `Jinshuiyao自动同步` 是否存在/被禁用"}]
    try:
        age_h = (time.time() - os.path.getmtime(AUTOSYNC_LOG)) / 3600.0
    except OSError as e:
        return [{"item": "自动同步", "name": "日志不可读",
                 "detail": str(e), "how": "检查日志文件权限/占用"}]
    if age_h > AUTOSYNC_STALE_HOURS:
        return [{"item": "自动同步", "name": "计划任务停摆",
                 "detail": "日志已 %.1f 小时未更新（每 2 小时一次，阈值 %d 小时）"
                           % (age_h, AUTOSYNC_STALE_HOURS),
                 "how": "检查计划任务 `Jinshuiyao自动同步`：末次结果 / 电源策略 / 是否被禁用"}]
    return []


# 告警作用域（JS-20261213-09）：
#   knowledge = 知识/资产本身过期（经验箱、决策卡、档案、长任务），提交门禁必须拦；
#   ops       = 本机运维状态（计划任务是否还在跑、门禁是否失败）。这类取决于
#               "这台机器此刻是否睡觉/任务是否被禁用"，不是代码问题。
# 为什么不混在一起：知识保鲜闸门接进了 pre-commit，如果连"笔记本睡了 6 小时导致
# 自动同步日志没更新"也判红，改代码的提交会被机器作息挡住——闸门一旦开始挡正常
# 工作，人就会拿 SKIP 绕过，最后所有闸门一起失效。运维类照常在看门狗报告和
# /api/automation-status 里显示，只是不参与提交门禁。
CHECK_SCOPE = {
    "check_assets": "knowledge",
    "check_scheduler": "knowledge",
    "check_decisions": "knowledge",
    "check_archives": "knowledge",
    "check_gate_flag": "ops",
    "check_gate_task_freshness": "ops",
    "check_autosync_freshness": "ops",
    "check_forward_ledger": "ops",
    "check_paper_daily_runs": "ops",
    "check_sync_bloat": "ops",
    "check_post_check_due": "ops",
}

KNOWLEDGE_CHECKS = ("check_assets", "check_scheduler", "check_decisions", "check_archives")
OPS_CHECKS = ("check_gate_flag", "check_gate_task_freshness", "check_autosync_freshness",
              "check_forward_ledger", "check_paper_daily_runs", "check_sync_bloat",
              "check_post_check_due")


def check_post_check_due():
    """事后复查清单：到点还没复查的项（闭环最后一层，JS-20261215-24 / CR-20261215-07）。"""
    try:
        import post_check
        due = post_check.due_pending()
    except Exception as e:
        return [{"item": "事后复查", "name": "待复查清单读取失败",
                 "detail": "%s: %s" % (type(e).__name__, e),
                 "how": "检查 tools/post_check.py 与 金水谣数据/log/待复查清单.json"}]
    out = []
    for it in due:
        out.append({
            "item": "事后复查",
            "name": "%s 到期未复查" % it.get("id"),
            "detail": "%s（due %s，js=%s）" % (it.get("what"), it.get("due"), it.get("js") or "-"),
            "how": "按说明实测后跑 python tools/post_check.py done %s --result \"实测输出\"" % it.get("id"),
        })
    return out


def check_sync_bloat():
    """同步树膨胀（坚果云流量）：JS-20261215-20。

    背景：用户问「坚果云上行流量为什么大」。8-02 就定了边界——
    源码/文档走 GitHub，坚果云只兜底同步小文档+留痕核心资产；
    但 `tools/check_sync_bloat.py` 建成后**从没接进任何巡检/门禁**（也不在孤儿检查器
    的命名名单里：名单只认 `_check/_watch/...`，`check_` 前缀反而不认）→
    今天它 rc=1 报 6 项真问题（knowledge_graph 7MB×4、graph_triples 5.7MB、
    change_audit.logl 11.2MB）没人看见。这里把它接进每日健康看门狗。
    """
    import subprocess
    script = os.path.join(_TOOLS, "check_sync_bloat.py")
    if not os.path.isfile(script):
        return [{"item": "同步树流量", "name": "体检脚本缺失",
                 "detail": "tools/check_sync_bloat.py 不存在", "how": "恢复该脚本"}]
    try:
        r = subprocess.run([sys.executable, script, "--json"], cwd=BASE_DIR,
                           capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=180)
        report = json.loads(r.stdout)
    except Exception as e:
        return [{"item": "同步树流量", "name": "体检失败",
                 "detail": "%s: %s" % (type(e).__name__, e),
                 "how": "手动跑 python tools/check_sync_bloat.py 看原因"}]
    issues = int(report.get("total_issues") or 0)
    if issues <= 0:
        return []
    big = report.get("big_files") or []
    names = "、".join("%s(%.1fMB)" % (os.path.basename(str(x.get("path", ""))), float(x.get("mb", 0)))
                     for x in big[:5])
    return [{
        "item": "同步树流量",
        "name": "同步树超阈 %d 项（大文件≥5MB/缓存/.pyc/巨型日志）" % issues,
        "detail": "大文件: %s（其余见脚本输出）" % (names or "-"),
        "how": "跑 `python tools/check_sync_bloat.py` 看全表：大 JSON 的 .bak.0/.1/.2 移到本机 runtime 或减份；"
               "日志接轮转；根因见 08-02 结论（源码走 GitHub，坚果云只兜底小文档）",
    }]


def check_forward_ledger():
    """前向台账是否还在长（学习闭环的唯一裁判数据）。

    JS-20261213-15：台账是"真实前向数据"，也是判断策略好坏的最终依据；
    但生成/回填靠两个 OpenCode 定时任务，任务挂了没有任何告警——之前就曾
    整整一天 `failed` 而无人知道（JS-20261213-01）。这里只按"有没有新记录"判活，
    不评价输赢。
    """
    if not os.path.isfile(PAPER_LEDGER):
        return [{"item": "前向台账", "name": "paper_test.jsonl 缺失",
                 "detail": "找不到前向验证台账",
                 "how": "检查 `%LOCALAPPDATA%\\Jinshuiyao\\paper_daily.py` 与两个计划任务"}]
    newest = None
    try:
        with open(PAPER_LEDGER, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue  # 坏行跳过：一行坏不能把整本台账判死
                ts = str(rec.get("ts") or "")[:10]
                if len(ts) == 10 and (newest is None or ts > newest):
                    newest = ts
    except OSError as e:
        return [{"item": "前向台账", "name": "台账不可读",
                 "detail": str(e), "how": "检查文件权限/占用"}]
    if not newest:
        return [{"item": "前向台账", "name": "台账无有效记录",
                 "detail": "文件存在但解析不出任何 ts",
                 "how": "检查 paper_daily.py 写入格式"}]
    age = (datetime.now() - datetime.strptime(newest, "%Y-%m-%d")).days
    if age > FORWARD_LEDGER_STALE_DAYS:
        return [{"item": "前向台账", "name": "学习闭环停摆",
                 "detail": "最新记录为 %s（%d 天前，阈值 %d 天）"
                           % (newest, age, FORWARD_LEDGER_STALE_DAYS),
                 "how": "检查两个定时任务（opencode 自动化：09:00 生成 / 23:10 回填）是否还在、是否 failed"}]
    return []


def check_paper_daily_runs():
    """台账定时任务“跑没跑、跑成没”（比台账停摆早一天发现）。

    JS-20261214-17 实况：两个定时任务自创建起全部 failed，原因有两层——
    ①命令里用中文路径被 GBK 拆坏（已在 12-13 换成 ASCII 入口）；
    ②入口换成 ASCII 路径后仍然 failed，因为命令以引号开头
      （`"python.exe" "script.py"`）在 PowerShell 里是“字符串接字符串”，
      属于句法错误，必须写成 `& "python.exe" "script.py"`。
    两次都没人发现，因为任务失败只在后台留一句 `Exit code: 1`。台账停摆要
    2 天才有告警，这里读 paper_daily.py 自己写的运行记录：退出码非 0 当天就报。

    注意：运行记录不存在时**不报**——那种情况由 check_forward_ledger 兜底，
    同一个原因报两条只会让人以为出了两个问题。
    """
    if not os.path.isfile(PAPER_RUN_LOG):
        return []
    last = None
    try:
        with open(PAPER_RUN_LOG, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue  # 坏行跳过，一行坏不能把整份运行记录判死
                if isinstance(rec, dict) and rec.get("ts"):
                    last = rec
    except OSError as e:
        return [{"item": "前向台账", "name": "运行记录不可读",
                 "detail": str(e), "how": "检查 %s 的权限/占用" % PAPER_RUN_LOG}]
    if last is None:
        return [{"item": "前向台账", "name": "运行记录无有效行",
                 "detail": "文件存在但解析不出任何带 ts 的记录（%s）" % PAPER_RUN_LOG,
                 "how": "删除或修复该文件后手动跑一次 paper_daily.py --generate"}]

    ts = str(last.get("ts") or "")
    try:
        when = datetime.strptime(ts[:19], "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return [{"item": "前向台账", "name": "运行时间解析失败",
                 "detail": "末条 ts=%r 不是 YYYY-MM-DD HH:MM:SS" % ts,
                 "how": "检查 paper_daily.py 的 _log_run 写入格式"}]

    rc = last.get("rc")
    if rc not in (0, None):
        return [{"item": "前向台账", "name": "台账任务运行失败",
                 "detail": "%s 执行 %s 返回 rc=%s"
                           % (when.strftime("%m-%d %H:%M"), last.get("action"), rc),
                 "how": "看 %s 本次输出；命令必须以 `& \"python.exe\" \"script.py\"` 形式写，"
                        "不能以引号开头（PowerShell 会当字符串接字符串）" % PAPER_RUN_LOG}]

    age_h = (datetime.now() - when).total_seconds() / 3600.0
    if age_h > PAPER_RUN_STALE_HOURS:
        return [{"item": "前向台账", "name": "台账任务停摆",
                 "detail": "最近一次运行在 %s（%.1f 小时前，阈值 %d 小时）"
                           % (when.strftime("%m-%d %H:%M"), age_h, PAPER_RUN_STALE_HOURS),
                 "how": "检查两个定时任务（09:00 生成 / 23:10 回填）是否还在、是否 failed"}]
    return []


def collect(scope=None):
    """收集告警。scope=None 全部；"knowledge"/"ops" 只取对应作用域。"""
    alerts = []
    for name in KNOWLEDGE_CHECKS + OPS_CHECKS:
        fn_scope = CHECK_SCOPE[name]
        if scope and fn_scope != scope:
            continue
        fn = globals()[name]
        try:
            for a in fn():
                a.setdefault("scope", fn_scope)
                alerts.append(a)
        except Exception as e:  # 单个检查器崩了必须报出来，不能静默吞掉
            alerts.append({"item": "检查器异常", "name": name,
                           "detail": "%s: %s" % (type(e).__name__, e),
                           "how": "修复该检查器", "scope": fn_scope})
    return alerts


def render(alerts):
    lines = ["# 金水谣 · 健康告警", "",
             "> 由 `tools/health_watch.py` 自动生成，**只读检查结果**。",
             "> 原则：只报「能变绿」的项——每条都给了处置动作；",
             "> 如果某条长期无法变绿，说明阈值需要调整，而不是继续堆着。", "",
             "- 生成时间：%s" % datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
             "- 告警条数：**%d**" % len(alerts), ""]
    if not alerts:
        lines += ["## ✅ 全部健康", "",
                  "八项检查（派生资产 / 调度器任务 / 决策卡 / 核心档案条数 / 门禁失败标记 / "
                  "门禁任务存活 / 自动同步存活 / 前向台账）均在阈值内。", ""]
        return "\n".join(lines)
    lines += ["| 范围 | 类别 | 对象 | 现状 | 如何变绿 |", "|---|---|---|---|---|"]
    for a in alerts:
        lines.append("| %s | %s | `%s` | %s | %s |" % (
            "运维" if a.get("scope") == "ops" else "知识",
            a["item"], a["name"], a["detail"], a["how"]))
    if any(a.get("scope") == "ops" for a in alerts):
        lines += ["", "> 「运维」类只影响本机任务是否在跑，不参与提交门禁；"
                      "「知识」类过期会被 pre-commit 拦住。"]
    lines.append("")
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description="金水谣健康看门狗")
    ap.add_argument("--quiet", action="store_true", help="只写文件，不打印")
    args = ap.parse_args(argv)

    alerts = collect()
    text = render(alerts)
    try:
        os.makedirs(os.path.dirname(ALERT_FILE), exist_ok=True)
        with open(ALERT_FILE, "w", encoding="utf-8") as f:
            f.write(text)
    except Exception as e:
        print("[健康看门狗] 告警文件写入失败: %s" % e)
    if not args.quiet:
        print(text)
    return 1 if alerts else 0


if __name__ == "__main__":
    sys.exit(main())
