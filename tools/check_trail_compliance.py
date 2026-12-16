#!/usr/bin/env python3
"""金水谣 · 留痕合规检查 (trail compliance)

用途：pre-commit hook 第6步 + 自动同步 commit 前预检。
逻辑：若本次暂存区包含「需要留痕的源码/文档改动」，但交接中心 / 总索引 / 经验箱
      三者中任意一个没有当日新增登记，则阻断提交，强制 AI 先补留痕。

被判定为「需要留痕的改动」：
  - 扩展名属于 .py/.md/.html/.css/.js/.json/.bat/.sh/.ps1/.mermaid
  - 且不属于三个留痕文件本身（留痕文件的改动不算"需要留痕的源码改动"）
  - 且不属于运行时噪音（predictions.json / brain_state.json / token_usage.json 等）

退出码：
  0 = 通过（无源码改动，或三件套齐全）
  1 = 缺留痕（打印缺失项）
  2 = 环境异常（git 不可用等）

环境变量：
  SKIP_TRAIL_CHECK=1  紧急跳过（仅用于自动同步自身配置变更等极少数场景）
"""

import os
import re
import time
import logging
import subprocess
import sys
from datetime import date

logger = logging.getLogger(__name__)

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception as e:
    # 编码设置失败不阻断（Windows 控制台可能已被重定向），但留痕：
    # 之后所有中文输出乱码时，这条是唯一的归因线索。
    logger.warning("[留痕检查] 标准输出编码设置失败: %s", e)

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 需要留痕的扩展名
TRAIL_REQUIRED_EXTS = {".py", ".md", ".html", ".css", ".js", ".json", ".bat", ".sh", ".ps1", ".mermaid"}

# 运行时噪音（即便扩展名命中，也不算"需要留痕的改动"）
NOISE_PATTERNS = [
    "predictions.json", "brain_state.json", "token_usage.json",
    "correlation_matrix.json", "auto_audit_report.json",
    "auto_sync.log", "telemetry.jsonl", "scheduler_exec.jsonl",
    "ai_conversations.jsonl", "knowledge_refresh.jsonl",
    "model_route_stats.jsonl", "risk_state.json",
    "free_model_status.json", "user_themes.json",
    "football_matches.json",
    "schemes.json", "engines.json", "evolution_",
    "server/config.py", "__pycache__", ".ruff_cache", ".pytest_cache",
    ".git", "金水谣数据/backups", "金水谣数据/insurance",
    # ── 运行时状态文件（JS-20261021-03 修）──────────────────────────────────
    # 这些是**运行中的服务按小时自动重写**的产物，不是人改的源码。
    # 它们曾是留痕新鲜度关口的基准来源：人 08:50 写完留痕，服务 08:51 重写一次
    # archive_baseline.json，关口就判"留痕比本次改动旧 = 旧登记冒充新留痕"——
    # 一周内误报三次（JS-20261021-01/02/03 全被拦过一次）。
    # 判据必须是"人改的源码"，不能是"机器顺手写的状态"。
    "金水谣数据/log/archive_baseline.json",
    "金水谣数据/log/learning_lag_baseline.json",
    "金水谣数据/log/code_health_baseline.json",
    "金水谣数据/log/file_knowledge_index.json",
    "金水谣数据/log/本轮事项清单.json",
    "金水谣数据/log/健康告警.md",
    "金水谣数据/log/留痕缺口.md",
    "金水谣数据/log/待蒸馏队列.md",
    "金水谣数据/log/system_alerts.md",
    # ── JS-20261215-22：自动任务/巡检的生成物（非人改源码，不该被留痕新鲜度闸
    # 当成"旧登记冒充新留痕"而挡住自动同步 → 堆积在未提交列表里）。12-15 实测：
    # 知识网关索引.md(自动同步11:23生成)被留痕新鲜度闸拦、strategy_ledger/attribution(调度器09:07)、
    # pattern_library/agenda(ops --close 12:32) 一直躺着没入库。
    "knowledge/pattern_library.json",
    "tools/agenda.md",
    "知识网关索引.md",
    "strategy_ledger.json",
    "金水谣数据/attribution/",
    # JS-20261215-24：事后复查清单（运行时状态，像本轮事项清单一样不入留痕新鲜度闸）
    "金水谣数据/log/待复查清单.json",
    # JS-20261216-02：今日预测 19:30 自动补点的当日状态/日志（运行时产物，非人改源码）
    "金水谣数据/log/auto_today_",
    # JS-20261216-02：运行期反复重写的生成物（此前只写了 correlation_matrix.json 漏了带彩种后缀的，
    # 导致闭环遗留归零闸一直把定时/运行时产物当人改源码）。只影响留痕/归零闸，不影响 git 跟踪。
    "金水谣数据/correlation_matrix",
    "金水谣数据/crowd_tickets.json",
    "金水谣数据/scheme_compare.json",
    "金水谣数据/log/gui_boot.json",
    "config/free_models.json",
]

# 三个留痕文件（相对项目根）
TRAIL_FILES = {
    "交接中心": "AI协作交接中心.md",
    "总索引": "工作留痕总索引.md",
    "经验箱": os.path.join("金水谣数据", "log", "经验收集箱.md"),
}

# 留痕新鲜度宽限（秒）——JS-20261020-06
# 背景：原逻辑只检查「当日有没有任意登记」。2026-10-20 实测踩坑——
# 自动同步在 07:23 把第一批改动直接提交，而当天早有 01/02 两条登记，
# 于是「旧登记冒充新留痕」，改动没写任何记录就进了库。
# 对策：留痕文件的修改时间不得早于「本次改动文件的最新修改时间」减本宽限。
# 宽限 60s 是给文件系统时间精度/写入顺序留余量；改大等于拆掉这道关口。
TRAIL_FRESHNESS_GRACE = 60


# JS-20261210-04：git 定位统一走 tools/git_exe.py。原先这里只试 PATH 和两个
# 写死路径（其中一个是已失效的 WorkBuddy 目录），漏了本机真实位置
# `E:\下载\Git\bin\git.exe` → 拿到空暂存区 → 打印「暂存区为空，无需留痕」＝假绿。
_TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
if _TOOLS_DIR not in sys.path:
    sys.path.insert(0, _TOOLS_DIR)
from git_exe import find_git  # noqa: E402


def _run_git(args):
    """运行 git 命令，返回 (stdout_lines, returncode)；找不到 git 返回 rc=127。"""
    exe = find_git()
    if not exe:
        return [], 127
    try:
        r = subprocess.run(
            [exe] + args,
            cwd=BASE_DIR, capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        return r.stdout.splitlines(), r.returncode
    except OSError as e:
        logger.warning("[留痕检查] git 调用失败: %s", e)
        return [], 127


def get_staged_files():
    """获取暂存区文件列表"""
    lines, rc = _run_git(["diff", "--cached", "--name-only"])
    if rc != 0:
        return []
    return [l.strip() for l in lines if l.strip()]


def is_trail_required(path):
    """判断该文件改动是否需要留痕"""
    # 留痕文件本身的改动不算"需要留痕的源码改动"
    rel = path.replace("\\", "/")
    for tf in TRAIL_FILES.values():
        if rel == tf.replace("\\", "/"):
            return False
    # 噪音排除
    for noise in NOISE_PATTERNS:
        if noise in rel:
            return False
    # 扩展名检查
    ext = os.path.splitext(rel)[1].lower()
    return ext in TRAIL_REQUIRED_EXTS


def today_str():
    return date.today().strftime("%Y-%m-%d")


def date_variants(today: str) -> list[str]:
    """生成今日日期的多种写法变体，用于宽松匹配。

    today 格式 "2026-09-24"，返回：
    ["2026-09-24", "2026-9-24", "2026/09/24", "2026/9/24", "09-24", "9-24", "09/24", "9/24",
     "20260924", "9月24日", "09月24日"]
    """
    y, m, d = today.split("-")
    mi, di = int(m), int(d)
    return [
        today,                          # 2026-09-24
        f"{y}-{mi}-{di}",               # 2026-9-24
        f"{y}/{m}/{d}",                 # 2026/09/24
        f"{y}/{mi}/{di}",               # 2026/9/24
        f"{m}-{d}",                     # 09-24
        f"{mi}-{di}",                   # 9-24
        f"{m}/{d}",                     # 09/24
        f"{mi}/{di}",                   # 9/24
        f"{y}{m}{d}",                   # 20260924
        f"{mi}月{di}日",                 # 9月24日
        f"{m}月{d}日",                   # 09月24日
    ]


def _fmt_ts(ts):
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts))


def check_trail_file(name, rel_path, min_mtime=None):
    """检查留痕文件是否有当日登记，返回 (ok, message)

    min_mtime：本次改动文件的最新修改时间。传入时额外做「新鲜度关口」——
    留痕文件的修改时间不得早于 min_mtime 减宽限，否则判为
    「旧登记冒充新留痕」（JS-20261020-06）。
    """
    full = os.path.join(BASE_DIR, rel_path)
    if not os.path.isfile(full):
        return False, f"文件不存在: {rel_path}"
    try:
        with open(full, "r", encoding="utf-8") as f:
            content = f.read()
    except Exception as e:
        return False, f"读取失败: {e}"

    today = today_str()
    variants = date_variants(today)
    compact = today.replace("-", "")

    if name == "总索引":
        # 总索引：匹配 "### JS-YYYYMMDD-NN | YYYY-MM-DD | ..." 或表格行
        # 宽松匹配：JS 编号 + 任一日期变体
        short_variants = [v for v in variants if len(v) <= 5]  # 09-24, 9-24, 09/24, 9/24
        date_alt = "|".join(re.escape(v) for v in short_variants)
        pattern = re.compile(
            rf"JS-\d{{8}}-\d{{2}}.*?(?:{date_alt})",
            re.MULTILINE)
    else:
        # 交接中心 / 经验箱：匹配任一日期变体 或 JS-YYYYMMDD-NN 编号
        date_alt = "|".join(re.escape(v) for v in variants)
        pattern = re.compile(rf"({date_alt}|JS-{compact}-\d{{2}})")

    if not pattern.search(content):
        return False, f"未找到 {today} 登记（支持格式：2026-09-24 / 2026/9/24 / 9月24日 / JS-20260924-NN）"

    # 新鲜度关口（JS-20261020-06）：内容对不代表是本次的登记
    if min_mtime is not None:
        try:
            trail_mtime = os.path.getmtime(full)
        except OSError as e:
            return False, f"读取修改时间失败: {e}"
        if trail_mtime < min_mtime - TRAIL_FRESHNESS_GRACE:
            return False, (
                f"登记时间({_fmt_ts(trail_mtime)})早于本次改动"
                f"({_fmt_ts(min_mtime)})，疑似旧登记冒充新留痕——"
                f"请为本次改动补一条当日登记"
            )

    return True, "已登记"


def latest_source_mtime(paths):
    """取本次改动文件的最新修改时间；文件已不存在则跳过，全不存在返回 None。"""
    latest = None
    for p in paths:
        full = os.path.join(BASE_DIR, p)
        try:
            m = os.path.getmtime(full)
        except OSError:
            continue
        if latest is None or m > latest:
            latest = m
    return latest


# ============================================================================
# 编号四处齐全校验（JS-20261215-16）
# ============================================================================
# 背景：2026-12-15 复盘查出——旧门禁只查「今天有没有任意一条登记」，
# 一整天 17 个编号里：汇总表缺 14 行、一个任务(02)三件套全无、一个补提交(06)
# 只剩悬空号、经验箱缺 13 条目，门禁一次都没响。
# 规矩：今天提交里出现的每个 JS 编号，必须在四处都留名（缺一即 FAIL）：
#   ① 交接中心 bullet   `- **JS-编号（`
#   ② 总索引汇总表行     `| JS-编号 |`
#   ③ 总索引明细段       `## JS-编号 `
#   ④ 经验箱              完整出现 `JS-编号`（`12/13` 简写不算 13 有记录）
# 只查「今天 git 提交里出现的编号」，历史欠账不追。

_JS_ID_RE = re.compile(r"JS-\d{8}-\d{2}(?:/\d{2})*")


def extract_js_ids(text):
    """从文本提取 JS 编号；`JS-YYYYMMDD-12/13` 简写展开成两个完整编号。"""
    out = set()
    for m in _JS_ID_RE.finditer(text or ""):
        sid = m.group(0)
        head, nums = sid.rsplit("-", 1)
        for n in nums.split("/"):
            out.add("%s-%s" % (head, n))
    return out


def today_commit_js_ids(day=None):
    """今日（本地日期）提交里出现过的 JS 编号；git 不可用返回 None（≠ 通过）。"""
    day = day or today_str()
    lines, rc = _run_git(["log", "--since=%s 00:00:00" % day,
                          "--pretty=format:%s%n%b"])
    if rc != 0:
        return None
    return sorted(extract_js_ids("\n".join(lines)))


def check_js_matrix(ids=None, base_dir=None):
    """返回 (ok, msg, missing: dict[js -> list[str]])。

    ids 不传则查今天提交里的编号；base_dir 默认 BASE_DIR（测试可注入临时目录）。
    """
    if ids is None:
        ids = today_commit_js_ids()
        if ids is None:
            return False, "git log 不可用，取不到今日提交编号（这不等于通过）", {}
    ids = sorted(set(ids))
    if not ids:
        return True, "今日提交未出现 JS 编号（0 个）", {}

    base = base_dir or BASE_DIR
    paths = {
        "交接中心": os.path.join(base, TRAIL_FILES["交接中心"]),
        "总索引": os.path.join(base, TRAIL_FILES["总索引"]),
        "经验箱": os.path.join(base, TRAIL_FILES["经验箱"]),
    }
    texts = {}
    for k, fp in paths.items():
        try:
            with open(fp, "r", encoding="utf-8") as f:
                texts[k] = f.read()
        except Exception as e:
            return False, "读取 %s 失败: %s（这不等于通过）" % (k, e), {}

    missing = {}
    for js in ids:
        esc = re.escape(js)
        lack = []
        # JS-20261215-22：撞号检测——同一编号在交接中心出现 ≥2 条 bullet（或汇总行重复）
        # 说明两个会话各自登记了同一个号（本次 JS-21 撞号若早有此检查，当场就能看见）。
        center_bullets = re.findall(r"^- \*\*" + esc + r"[（(]", texts["交接中心"], re.M)
        if not center_bullets:
            lack.append("交接中心bullet")
        elif len(center_bullets) > 1:
            lack.append("交接中心bullet重复%d条(疑撞号)" % len(center_bullets))
        rows = re.findall(r"^\| " + esc + r" \|", texts["总索引"], re.M)
        if not rows:
            lack.append("总索引汇总行")
        elif len(rows) > 1:
            lack.append("总索引汇总行重复%d条(疑撞号)" % len(rows))
        if not re.search(r"^## " + esc + r"[ \u3000]", texts["总索引"], re.M):
            lack.append("总索引明细段")
        if js not in texts["经验箱"]:
            lack.append("经验箱")
        if lack:
            missing[js] = lack
    if missing:
        return False, "今日 %d 个编号里 %d 个四处不全" % (len(ids), len(missing)), missing
    return True, "今日 %d 个编号四处齐全" % len(ids), {}


def main():
    if os.environ.get("SKIP_TRAIL_CHECK") == "1":
        print("[trail] SKIP 留痕检查（SKIP_TRAIL_CHECK=1）")
        return 0

    # JS-20261210-04：找不到 git 时，原实现会拿到空暂存区并打印
    # 「暂存区为空，无需留痕检查」——把「查不了」说成「没问题」，等于放行。
    # 这里必须先判环境：hook 由 git 自己拉起，正常情况一定能找到 git。
    if find_git() is None:
        print("[trail] FAIL 本机找不到 git，无法判断暂存区与留痕（这不等于通过）")
        print("[trail] 修复：安装 git 或把 git.exe 路径加入 PATH；紧急跳过：SKIP_TRAIL_CHECK=1")
        return 2

    staged = get_staged_files()
    if not staged:
        print("[trail] OK 暂存区为空，无需留痕检查")
        return 0

    # 筛选需要留痕的改动
    need_trail = [p for p in staged if is_trail_required(p)]
    if not need_trail:
        print(f"[trail] OK 暂存 {len(staged)} 文件均为留痕文件/运行时数据，无需留痕")
        return 0

    print(f"[trail] 检测到 {len(need_trail)} 个需要留痕的文件改动，检查三件套...")

    # 新鲜度基准：本次改动文件的最新修改时间（JS-20261020-06）
    min_mtime = latest_source_mtime(need_trail)

    missing = []
    for name, rel in TRAIL_FILES.items():
        ok, msg = check_trail_file(name, rel, min_mtime=min_mtime)
        status = "OK" if ok else "MISS"
        print(f"[trail]   {status} {name}: {msg}")
        if not ok:
            missing.append(name)

    if missing:
        print("[trail] FAIL 缺少留痕：" + "、".join(missing))
        print("[trail] 修复：在对应文件追加当日登记（JS编号 / 日期 / 做了什么），再重新提交")
        print("[trail] 紧急跳过：SKIP_TRAIL_CHECK=1 git commit")
        return 1

    print("[trail] OK 三件套齐全，留痕合规")

    # 编号四处齐全校验（JS-20261215-16）
    ok_m, msg_m, missing_m = check_js_matrix()
    if not ok_m:
        print("[trail-matrix] FAIL %s" % msg_m)
        for js, lack in sorted(missing_m.items()):
            print("[trail-matrix]   %s 缺: %s" % (js, "、".join(lack)))
        print("[trail-matrix] 四处 = 交接中心bullet / 总索引汇总行 / 总索引明细段 / 经验箱")
        print("[trail-matrix] 修复：给缺的编号补齐四处留痕再提交")
        return 1
    print("[trail-matrix] OK %s" % msg_m)
    return 0


if __name__ == "__main__":
    sys.exit(main())
