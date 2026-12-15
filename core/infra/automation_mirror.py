# -*- coding: utf-8 -*-
"""
金水谣·自动化镜像模块（Automation Mirror）

背景（道衍·阴阳）：
  阳 = 定时触发；阴 = 免积分执行。原 13 个 WorkBuddy 自动化只是「阳」（计时器），
  实际脚本本就在本地免费 venv 跑（阴，0 成本），烧 WorkBuddy 积分仅因平台模型在「读 prompt + 按按钮」。
  本模块把触发器搬进金水谣进程内调度器（core/infra/scheduler.py），用 sys.executable 调同一批脚本
  → 阳阴合一，积分归零。此即「道生一·约束内建」：免费是默认，不需外部模型来按按钮。

守卫机制（调度器原生只支持「每 N 分钟」，用 guard 实现「每日/每周/每月某时刻」）：
  - daily@HH:MM     : 每天到 HH:MM 后触发一次（**含同日补跑**：错过整点那一小时，
                      当天晚些时候仍补跑一次；次日不再补，避免日期错位。JS-20260924-19）
  - weekly@WD@HH:MM : 每周几(WD=MON..SUN)到时刻后触发一次
  - monthly@DD      : 每月 DD 号触发一次（默认 03:00 起）
  _state 记「本周期已跑」，保证每周期仅一次（天/地/人：人复盘、地隔离、天规划）。

Batch 1：纯脚本、无 AI 的 7 个现成脚本 + （知识体检Lint 由原生 kb_lint 覆盖，不在此重复）。
Batch 2（见 memory）：记忆蒸馏/启动提示词同步（纯文件，写脚本）、AI抽考/联网新知（改用 free_model_pool）。
"""
import os
import sys
import re
import json
import threading
from datetime import datetime

_proj = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_log_dir = os.path.join(_proj, "金水谣数据", "log")
_interval_min = 15  # 每 15 分钟巡检一次守卫窗口

if _proj not in sys.path:
    sys.path.insert(0, _proj)
# JS-20261215-09：服务进程没有控制台，子进程若不带 CREATE_NO_WINDOW，Windows 会给
# 每个定时任务新开一个黑色控制台窗口 → 用户看到的就是一个个黑窗连环弹。
from utils.subproc import run as _run_hidden  # noqa: E402

# 镜像任务表（Batch 1：纯脚本，无 AI，脚本均已存在）
MIRROR_TASKS = [
    # JS-20260925-05：健康看门狗 —— 把"孤儿检查器"接进自动链路。
    # 教训：staleness_check.py 早在 2026-08-02 就抓到过 kg_rebuild 没跑成功，
    # 但它从未被任何定时任务调用（全仓引用数 0），于是问题潜伏 46 天无人知晓。
    # **"有日志"不等于"会报警"，更不等于"有人看见"** —— 这里补的就是后两层。
    {"name": "mirror_health_watch", "script": "tools/health_watch.py",
     "guard": "daily@08:00", "desc": "健康看门狗(派生资产/长任务/决策卡)"},
    {"name": "mirror_closeout", "script": "tools/closeout_gate.py",
     "guard": "daily@23:30", "desc": "收工自检(五查门禁)"},
    {"name": "mirror_frontend_probe", "script": "scripts/frontend_health_probe.py",
     "guard": "daily@09:00", "desc": "前端健康巡检"},
    {"name": "mirror_graph_reconcile", "script": "scripts/graph_triples_reconcile.py",
     "guard": "weekly@SUN@05:30", "desc": "GraphRAG三元组调和"},
    {"name": "mirror_lottery_health", "script": "scripts/lottery_datasource_health.py",
     "guard": "daily@07:00", "desc": "彩票数据源健康日报"},
    {"name": "mirror_free_model_health", "script": "scripts/free_model_health_check.py",
     "guard": "daily@08:30", "desc": "免费模型健康巡检"},
    # JS-20261209-13：免费模型每日自动同步——硅基以官方价格页“免费”标记为准，
    # 百炼按每月免费额度候选探活；--auto 带安全闸（两平台都没可信数据或可用<2 个
    # 就不写，防止误删/误接付费）。
    {"name": "mirror_free_model_sync", "script": "tools/sync_free_models.py",
     "guard": "daily@04:10", "args": ["--auto"],
     "desc": "免费模型每日同步（官方价格页为准 + 探活）"},
    {"name": "mirror_lottery_backtest", "script": "scripts/backtest_lottery_honest.py",
     "guard": "daily@06:00", "desc": "诚实回测刷新"},
    # JS-20260923-01：基金三任务原排在 18:00/18:45/08:30，实测「工作日生成的报告
    # 8/8 基金日涨跌 100% 为空（22/22 天），周末反而不空」——因为交易日净值要到
    # 19:00-23:00 才陆续公布，18:00 时东财表"今日"列仍全空，只剩一个历史净值，
    # 涨跌无从计算。改到次日早上，昨日净值已全部就位。
    {"name": "mirror_fund_nav", "script": "scripts/fund_nav_daily_refresh.py",
     "guard": "daily@08:40", "desc": "基金净值每日刷新(持仓池,重试3次)"},
    {"name": "mirror_fund_daily", "script": "scripts/daily_fund_monitor.py",
     "guard": "daily@09:00", "desc": "基金监控日报",
     # JS-20261215-20：脚本已加硬超时（单次全量表150s + 8历史×60s + 10指数×30s + 外围风险240s + 排名120s），
     # 但最坏情况仍可能接近/超过 900s；给该任务单独放宽到 1800s，并配合失败重试（最多3次/天）。
     "timeout": 1800},
    {"name": "mirror_ai_fund_daily", "script": "scripts/ai_fund_daily_report.py",
     "guard": "daily@09:20", "desc": "AI深度版基金日报(付费DeepSeek+免费兜底)"},
    # ── Batch 2：纯文件脚本 + 免费模型（接硅基流动，0 积分）──
    {"name": "mirror_memory_distill", "script": "scripts/memory_distill.py",
     "guard": "weekly@SUN@04:00", "desc": "记忆蒸馏(>30天日志沉淀)"},
    {"name": "mirror_startup_sync", "script": "scripts/startup_prompt_sync.py",
     "guard": "weekly@MON@08:00", "desc": "启动提示词同步校验"},
    {"name": "mirror_ai_diligence", "script": "scripts/ai_diligence.py",
     "guard": "daily@23:45", "desc": "AI抽考门禁(免费模型)"},
    {"name": "mirror_knowledge_refresh", "script": "scripts/knowledge_refresh.py",
     "guard": "weekly@SUN@06:30", "desc": "联网新知注入(免费模型)"},
    # ── JS-20261020-02：主动发现体系 ──
    # 巡检聚合器：把已有但"结果没人看"的检查器统一跑一遍并**推送告警**
    # （此前 health_watch 只写 md 文件，一条告警挂 25 天无人知晓）。
    # 结果落 金水谣数据/log/inspect_status.json，告警走 utils/alert_hub.py。
    {"name": "mirror_inspect_all", "script": "tools/inspect_all.py",
     "guard": "daily@06:30", "desc": "巡检聚合器(一致性/AST/健康/卫生/API契约)+告警推送"},
    # 每日告警摘要：把当天累计的 WARN 汇总弹一次（兜底，避免降噪制造盲区）
    {"name": "mirror_alert_digest", "script": "tools/inspect_all.py",
     "guard": "daily@21:00", "args": ["--digest"], "desc": "每日告警汇总弹窗"},
]

_wd_map = {"MON": 0, "TUE": 1, "WED": 2, "THU": 3, "FRI": 4, "SAT": 5, "SUN": 6}
_state = {}            # name -> 周期键（本周期已跑标记）
_state_lock = threading.Lock()

# JS-20261215-09：去重标记必须落盘。
# 原来只存在内存里，服务一重启就全清空，于是「今天已经跑过的任务」在下次巡检时
# 全部被当成没跑 → 当天所有已过点的任务连环补跑一遍（用户看到的就是疯狂弹窗）。
# 落盘后仍保留设计意图：当天真没跑过的任务，窗口开着就补跑。
_STATE_FILE = os.path.join(_log_dir, "automation_mirror_state.json")


def _load_state():
    """从磁盘恢复「本周期已跑」标记；文件缺失/损坏都当空表，绝不影响调度。"""
    import logging
    try:
        with open(_STATE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            return {str(k): str(v) for k, v in data.items()}
    except FileNotFoundError:
        return {}  # 首次运行还没有状态文件，属正常
    except Exception as e:
        logging.getLogger(__name__).warning(
            "[automation_mirror] 状态文件读取失败，按空表处理: %s", e)
        return {}
    return {}


def _prune_state(data):
    """只留还有用的键：daily 的旧日期标记今天用不上，直接丢。"""
    today = datetime.now().strftime("%Y-%m-%d")
    keep = {}
    for k, v in data.items():
        if k.endswith("#tries"):
            if str(v).startswith(today + "|"):
                keep[k] = v
            continue
        if re.match(r"^\d{4}-\d{2}-\d{2}$", v) and v != today:
            continue  # 昨天/更早的 daily 标记，过期无用
        keep[k] = v
    return keep


MAX_DAILY_TRIES = 3   # 一个 daily 任务当天最多尝试次数（JS-20261215-20）


def _note_failure(name, pk):
    """任务失败记账：当天还没到上限就清掉"已跑"标记，下个巡检周期重试。

    JS-20261215-20：今天 mirror_fund_daily 在 09:17 跑超 900s 被杀（rc=-1），
    而原实现"先标记已跑"从不回滚 → 当天不会再试，基金日报就整天没了。
    现在：失败 → 重试（最多 MAX_DAILY_TRIES 次），到上限才放弃（避免每 15 分钟无限重试）。
    """
    if len(pk) != 10 or "-" not in pk:
        return
    try:
        with _state_lock:
            tk = name + "#tries"
            cur = str(_state.get(tk) or "")
            n = 0
            if cur.startswith(pk + "|"):
                try:
                    n = int(cur.split("|", 1)[1])
                except ValueError:
                    n = 0
            n += 1
            _state[tk] = "%s|%d" % (pk, n)
            if n < MAX_DAILY_TRIES:
                _state.pop(name, None)   # 允许下个巡检周期重试
            _save_state()
    except Exception as e:
        import logging
        logging.getLogger(__name__).warning("[automation_mirror] 失败记账出错: %s", e)


def _save_state():
    """原子写盘（先写 tmp 再替换），失败只记 debug，不打断任务。"""
    try:
        os.makedirs(_log_dir, exist_ok=True)
        tmp = _STATE_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(_prune_state(_state), f, ensure_ascii=False, indent=2)
        os.replace(tmp, _STATE_FILE)
    except Exception as _se:
        import logging
        logging.getLogger(__name__).debug("[automation_mirror] 状态写盘失败: %s", _se)


# 模块导入时把上次落盘的「本周期已跑」标记取回来（重启不丢）。
_state = _load_state()


def _period_key(guard):
    """本周期的唯一键，用于去重（每天/每周/每月一键）。"""
    now = datetime.now()
    if guard.startswith("daily@"):
        return now.strftime("%Y-%m-%d")
    if guard.startswith("weekly@"):
        return now.strftime("%Y-W%W")
    if guard.startswith("monthly@"):
        return now.strftime("%Y-%m")
    return now.strftime("%Y-%m-%d")


def _guard_open(guard):
    """当前是否已进入触发窗口？"""
    now = datetime.now()
    try:
        if guard.startswith("daily@"):
            hh, mm = map(int, guard.split("@")[1].split(":"))
            # JS-20260924-19：原实现只判 `hour == hh`，窗口仅「整点那一小时」，
            # 该小时若没开机则当天永久跳过（实测 09-07~09-18 连续 12 天无基金日报）。
            # 模块 docstring 的规格是「到 HH:MM **后**触发一次」，故同日内晚于
            # 该时刻放行一次（补跑）；每日仍只跑一次由 _period_key 去重保证。
            if now.hour == hh:
                return now.minute >= mm
            return now.hour > hh
        if guard.startswith("weekly@"):
            _, wd, t = guard.split("@")
            hh, mm = map(int, t.split(":"))
            return now.weekday() == _wd_map[wd] and now.hour == hh and now.minute >= mm
        if guard.startswith("monthly@"):
            dd = int(guard.split("@")[1])
            return now.day == dd and now.hour >= 3
    except Exception:
        return False
    return False


def _write_log(name, desc, rc, out, err):
    """写入执行日志（失败不影响任务本身，地：隔离）。"""
    try:
        os.makedirs(_log_dir, exist_ok=True)
        from utils.log_rotation import check_and_rotate
        p = os.path.join(_log_dir, "automation_mirror.jsonl")
        check_and_rotate(p, max_size_mb=5)
        with open(p, "a", encoding="utf-8") as f:
            f.write(json.dumps({
                "ts": datetime.now().isoformat(),
                "name": name,
                "desc": desc,
                "rc": rc,
                "out": (out or "")[-1500:],
                "err": (err or "")[-1500:],
            }, ensure_ascii=False) + "\n")
    except Exception as _we:
        import logging
        logging.getLogger(__name__).debug("[automation_mirror] 镜像日志写入失败: %s", _we)


def _make_func(task):
    """构造守卫触发函数：到窗口且本周期未跑 → 用 sys.executable 跑同款脚本。"""
    script = os.path.join(_proj, task["script"])
    name = task["name"]
    guard = task["guard"]
    desc = task["desc"]

    def _run():
        pk = _period_key(guard)
        with _state_lock:
            if _state.get(name) == pk:
                return  # 本周期已跑（天：规划去重）
        if not _guard_open(guard):
            return
        try:
            with _state_lock:
                _state[name] = pk  # 先标记，防同周期重复（地：隔离）
                _save_state()      # 立刻落盘：进程重启后不再重跑今天已跑过的任务
            if not os.path.isfile(script):
                sys.stderr.write("[mirror] 脚本缺失: %s\n" % script)
                _write_log(name, desc, 127, "", "脚本缺失: %s" % script)
                return
            # JS-20261020-02：支持 task 的 args 字段（向后兼容，旧任务无此键则行为不变）。
            # 不加这行的话 `--digest` 这类参数会被静默丢弃——又一处"配置写了但没生效"。
            cmd = [sys.executable, script] + list(task.get("args") or [])
            # JS-20261213-02：子进程必须显式 UTF-8 输出。
            # 计划任务/服务态控制台是 GBK，脚本里 print("✅"/"⚠️") 会抛
            # UnicodeEncodeError，rc=1——健康看门狗自身就在 12-10/11/12 连续
            # 这样"死"了三天，而巡检聚合器还报"健康看门狗 OK"。
            # 只设 capture_output 的 encoding 管不了子进程自己的 stdout 编码。
            env = dict(os.environ)
            env["PYTHONIOENCODING"] = "utf-8"
            env["PYTHONUTF8"] = "1"
            r = _run_hidden(
                cmd,
                cwd=_proj, capture_output=True, text=True,
                encoding='utf-8', errors='replace', timeout=task.get("timeout", 900), env=env,
            )
            _write_log(name, desc, r.returncode, r.stdout, r.stderr)
            if r.returncode != 0:
                _note_failure(name, pk)   # 失败回滚"已跑"标记，后续周期重试（最多3次/天）
        except Exception as e:
            _write_log(name, desc, -1, "", "EXC:%s" % e)
            _note_failure(name, pk)

    return _run


def register_mirrors(scheduler):
    """把镜像任务注册进调度器（每 15 分钟巡检守卫窗口）。"""
    for task in MIRROR_TASKS:
        scheduler.register(
            name=task["name"],
            func=_make_func(task),
            interval_minutes=_interval_min,
            enabled=True,
        )


if __name__ == "__main__":
    print("金水谣自动化镜像任务表（Batch 1，共 %d 项，全部无 AI、0 积分）：" % len(MIRROR_TASKS))
    for t in MIRROR_TASKS:
        print("  - %-26s %-12s %s" % (t["name"], t["guard"], t["desc"]))
