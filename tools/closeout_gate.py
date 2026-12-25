#!/usr/bin/env python3
"""金水谣 · 收工门禁 (closeout gate) — 强制三件套留存检查 + pre-commit 自愈

检查：
  1. AI协作交接中心.md   — 登记做了什么
  2. 经验收集箱.md        — 追加经验
  3. 工作留痕总索引.md     — 登记编号
  4. pre-commit hook 是否存活（缺失则自动安装）
  5. 禁用色合规
  6. 代码体检门禁（WARN-ONLY）
  7. 金水谣数据完整性（WARN）
  8. 本轮事项反向自查（tools/item_register.py）—— 防"排查/诊断类工作不留痕"
  9. 留痕文件行数骤降闸 —— 防"误把并发会话的中间态当最终版提交"导致历史留痕丢失
 10. 未跟踪源码闸 —— 防"新建目录被 git status 折叠成一行，源码数月未入库"
 11. 孤儿检查器闸 —— 防"检查脚本写完没人接进调用链，问题抓到了也没人看见"
 12. 编号四处齐全闸 —— 防"今天有登记但某个 JS 编号缺汇总行/明细段/经验箱"（JS-20261215-16）

硬阻断项（FAIL 即禁止收工）：1-5、8-12；6/7 仅告警。可用 --override 紧急跳过。
"""

import io
import os
import re
import shutil
import subprocess
import sys
from datetime import date

# GBK 控制台打印 ✅ 等 Unicode 会崩（债务-209 同类坑，W63补71 修）
try:
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')
except Exception:
    pass

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODEL_DIR = os.path.dirname(BASE_DIR)

# 防御性：确保 tools 包可被导入（from tools.xxx）
if MODEL_DIR not in sys.path:
    sys.path.insert(0, MODEL_DIR)

FILES = {
    "交接中心": os.path.join(MODEL_DIR, "AI协作交接中心.md"),
    "经验收集箱": os.path.join(BASE_DIR, "金水谣数据", "log", "经验收集箱.md"),
    "工作留痕总索引": os.path.join(MODEL_DIR, "工作留痕总索引.md"),
}

_FORCED_DATE = None  # JS-20261213-03：计划任务补跑时按"应检查的那一天"检查


def today_str():
    if _FORCED_DATE:
        return _FORCED_DATE
    return date.today().strftime("%Y-%m-%d")


def set_check_date(value):
    """强制检查日期（YYYY-MM-DD）。非法格式抛 ValueError。

    背景（JS-20261213-03）：Windows 任务定在 23:30，机器关机后次日 06:33 才由
    StartWhenAvailable 补跑；旧实现永远查"今天"，早上还没干活 → 三件套必然 MISS，
    每天固定一次假红，人就开始无视这个门禁。
    """
    global _FORCED_DATE
    value = (value or "").strip()
    if not value:
        _FORCED_DATE = None
        return None
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError("日期格式必须为 YYYY-MM-DD: %r" % value)
    _FORCED_DATE = value
    return value


def check_file_updated(path, name):
    if not os.path.isfile(path):
        return False, f"文件不存在: {path}"
    try:
        with open(path, "r", encoding="utf-8") as f:
            content = f.read()
    except Exception as e:
        return False, f"读取失败: {e}"

    today = today_str()
    if name == "工作留痕总索引":
        short_date = today[5:]  # "08-06"
        # 兼容两种登记写法：详细式 `### JS-编号 | 日期 |` 与紧凑表格式 `| JS-编号 | 日期 |`
        # 日期支持短日期(08-06)或全日期(2026-08-06)，避免格式漂移导致门禁误判"未登记"
        pattern = re.compile(
            rf"^(?:###\s*)?\|?\s*JS-\d{{8}}-\d{{2}}\s*\|\s*(?:\d{{4}}-)?{re.escape(short_date)}(?:\s+\d{{1,2}}:\d{{2}}(?::\d{{2}})?)?\s*\|",
            re.MULTILINE)
    else:
        # 交接中心/经验箱：日期字面 或 当日 JS 编号（JS-20260920-03 也算当日登记）
        # 背景（JS-20260920-03）：交接中心条目习惯只写「（JS-20260920-03）」不带日期字面，
        # 旧门禁只匹配日期 → 整天都判 MISS，属误报。
        compact = today.replace("-", "")
        pattern = re.compile(r"(%s|JS-%s-\d{2})" % (re.escape(today), re.escape(compact)))

    if pattern.search(content):
        return True, f"已找到 {today} 登记"
    return False, f"未找到 {today} 登记（支持日期字面或当日 JS 编号）"

def _find_git_dir():
    """从常见位置找 .git 目录"""
    for d in [MODEL_DIR, BASE_DIR]:
        git_dir = os.path.join(d, ".git")
        if os.path.isdir(git_dir):
            return git_dir, d
    return None, None


def check_precommit_hook():
    """检查 pre-commit hook 是否存在且内容正确，缺失则自动重建"""
    git_dir, repo_root = _find_git_dir()
    if not git_dir:
        return True, "非 git 仓库，跳过"

    hook_path = os.path.join(git_dir, "hooks", "pre-commit")
    # 当前部署蓝本为 wrapper（install_hooks.py 与 2026-08-03 JS-20260803-02 起统一用 wrapper.sh）
    is_win = sys.platform == "win32"
    src_name = "pre-commit-hook-wrapper.sh"
    src_path = os.path.join(BASE_DIR, "tools", src_name)

    if not os.path.isfile(src_path):
        return True, f"规范源 {src_name} 不存在，跳过"

    # 读规范源内容
    with open(src_path, "r", encoding="utf-8") as f:
        src_content = f.read()

    if os.path.isfile(hook_path):
        with open(hook_path, "r", encoding="utf-8") as f:
            hook_content = f.read()
        if "check_consistency" in hook_content and "precommit_ai_review" in hook_content:
            return True, f"已存活 ({src_name})"

    # 缺失 → 自动安装
    try:
        shutil.copyfile(src_path, hook_path)
        print(f"  [HEAL] pre-commit hook 缺失，已自动重建: {hook_path}")
        return True, f"已自动安装 ({src_name})"
    except Exception as e:
        return False, f"自动安装失败: {e}"


# ---------------------------------------------------------------------------
# 禁用色合规门禁（JS-20260806-01 重新加回）
# 背景：原 [F] 禁用色门禁在 2026-08-03 重构（scripts→tools）时丢失，导致生成器
#       模板正文漏改的禁止色无人拦截。本门禁覆盖 .html/.css/.py，做到"改完即被守"。
# ---------------------------------------------------------------------------
FORBIDDEN_COLOR_RE = re.compile(
    r"#(?:ef4444|22c55e|eab308|8b5cf6|f97316)[0-9a-fA-F]{0,2}"
    r"|rgba\(\s*(?:239\s*,\s*68\s*,\s*68"
    r"|34\s*,\s*197\s*,\s*94"
    r"|234\s*,\s*179\s*,\s*8"
    r"|139\s*,\s*92\s*,\s*246"
    r"|249\s*,\s*115\s*,\s*22)\s*,",
    re.IGNORECASE,
)
COLOR_SKIP = [
    "agent_theme.py",      # 合法映射表（用于转换禁止色）
    "/knowledge/",         # 知识库数据字段
    "/log/",               # 经验箱/决策记录（文本说明）
    "docs/旧版资料",        # 归档遗留
    "/backups/",           # 备份副本
    "_old_backups",
    "/node_modules/",
    "/.workbuddy/",
    "/.git/",
    "mirofish_db",         # json 数据
]

def _check_forbidden_colors():
    """扫描 Jinshuiyao_Fixed 下 .html/.css/.py 是否含 L2 禁用色。命中即 FAIL。"""
    hits = []
    for root, dirs, files in os.walk(BASE_DIR):
        dirs[:] = [d for d in dirs
                   if not any(s in os.path.join(root, d).replace(os.sep, "/") for s in COLOR_SKIP)]
        for fn in files:
            ext = os.path.splitext(fn)[1].lower()
            if ext not in (".html", ".css", ".py"):
                continue
            fp = os.path.join(root, fn).replace(os.sep, "/")
            if any(s in fp for s in COLOR_SKIP):
                continue
            try:
                with open(fp, "r", encoding="utf-8") as f:
                    lines = f.readlines()
            except Exception:
                continue
            for i, line in enumerate(lines, 1):
                if FORBIDDEN_COLOR_RE.search(line):
                    rel = fp
                    if BASE_DIR.replace(os.sep, "/") in rel:
                        rel = rel[len(BASE_DIR.replace(os.sep, "/")) + 1:]
                    hits.append("%s:%d" % (rel, i))
    if hits:
        return False, "发现 %d 处禁用色: %s%s" % (
            len(hits), "; ".join(hits[:20]),
            " ..." if len(hits) > 20 else "")
    return True, "未检出禁用色"


def _check_code_health():
    """6 代码体检门禁（JS-20260812-01 · 四 Agent 重构管线方法论落地）。

    默认 WARN-ONLY（BLOCKING=False）：现有代码库体量未清，直接硬拦会阻断收工。
    待基线清理干净后，把 code_health_gate.BLOCKING 改为 True 即变硬拦截。
    """
    try:
        import importlib.util as _ilu
        _spec = _ilu.spec_from_file_location(
            "code_health_gate",
            os.path.join(BASE_DIR, "tools", "code_health_gate.py"),
        )
        _chg = _ilu.module_from_spec(_spec)
        _spec.loader.exec_module(_chg)
        ok_ch, msg_ch, violated_ch = _chg.check_code_health()
        status_ch = "OK" if ok_ch else "FAIL"
        if violated_ch and ok_ch:
            status_ch = "WARN"
        print(f"  [{status_ch}] 代码体检门禁: {msg_ch}")
        return bool(ok_ch)
    except Exception as e:
        print(f"  [WARN] 代码体检门禁: 检查不可用 ({e})")
        return True


def _hygiene_tag(ok: bool, msg: str) -> str:
    """仓库卫生闸的标签判定（JS-20261012-02 · 抽为纯函数以便单测锁死）。

    事故：`tools/repo_hygiene.py::check()` 在 git 不可用 / 仓库为空时返回
    `(True, "SKIP ...")`，调用方只看 `ok` 就打成 `[OK]`，于是「整闸根本没跑」
    和「检查通过」在日志里长得一模一样。实测收工门禁 2026-10-11 06:02、
    2026-10-12 04:52 连续两次打印 `[OK] 仓库卫生: SKIP git 不可用或仓库为空`，
    而仓库里明明有 830 个跟踪文件。

    守卫有两种失败模式：报错和静默，静默才是真敌人 → SKIP 必须单独显形。
    仍按 ok 决定是否阻断（git 不可用不是本次改动的错），但标签不许说谎。
    """
    if isinstance(msg, str) and msg.strip().upper().startswith("SKIP"):
        return "SKIP"
    return "OK" if ok else "FAIL"


def _check_repo_hygiene():
    """6b 仓库卫生闸（JS-20260921-03 · 备份/临时类文件不得入仓）。

    事故：`git add -A` 把 3 个 <file>.<tag>_bak 形态的一次性迁移备份（1.66 MB）
    扫进仓库，而 .gitignore 当时只覆盖 *.bak / *.json.bak.*，漏了 *_bak。
    本闸调用 tools/repo_hygiene.py 扫 git ls-files 兜底，FAIL 即阻断收工。
    独立成函数的原因：内联会让 main() 从 101 行涨到 118 行，触发代码体检门禁告警。
    """
    try:
        import importlib.util as _ilu2
        _spec2 = _ilu2.spec_from_file_location(
            "repo_hygiene",
            os.path.join(BASE_DIR, "tools", "repo_hygiene.py"),
        )
        _rh = _ilu2.module_from_spec(_spec2)
        _spec2.loader.exec_module(_rh)
        ok_rh, msg_rh = _rh.check()
        tag_rh = _hygiene_tag(ok_rh, msg_rh)
        if tag_rh == "SKIP":
            print(f"  [SKIP] 仓库卫生: {msg_rh} —— 守卫未生效，不算通过")
        else:
            print(f"  [{tag_rh}] 仓库卫生: {msg_rh}")
        return bool(ok_rh)
    except Exception as e:
        print(f"  [WARN] 仓库卫生: 检查不可用 ({e})")
        return True


# ══════════════════════════════════════════════════════════════════
# 9 留痕文件行数骤降闸（JS-20260924-28）
#
# 事故：JS-20260924-15 的提交误把并发会话**正在重写中的中间态**（728 行）
#       当作最终版提交，工作留痕总索引.md 由 3148 行掉到 728 行，
#       2692 行历史留痕丢失且**没有任何归档**；当时门禁只查"今天有没有登记"，
#       不查行数，所以全程无告警，靠人工警觉才发现。
# 机制：留痕三件套是 append-only 的，行数骤降几乎必然是事故 →
#       与 git HEAD 版本比对，同时满足「降幅 > 20%」与「绝对减少 > 50 行」即 FAIL。
#       两个条件取 AND：避免小文件正常编辑产生误报。
# 阈值登记：金水谣_标准唯一真源.md §三（改动须同步，由 check_consistency ⑦校验）。
# ══════════════════════════════════════════════════════════════════
TRAIL_SHRINK_RATIO = 0.2      # 相对降幅阈值：减少行数 > HEAD 行数的 20%
TRAIL_SHRINK_MIN_LINES = 50   # 绝对减少行数下限：低于此值不告警（防小文件误报）

# 本机 git 不在 PATH（真实 git 在 E:\下载\Git\bin\git.exe），逐个候选探测。
# 与 tools/repo_hygiene.py、tools/gate_all.py 保持同一份候选清单。
_GIT_CANDS = (
    r"E:\下载\Git\bin\git.exe",
    r"C:\Program Files\Git\bin\git.exe",
    r"C:\Program Files\Git\cmd\git.exe",
    "git",
)


def _git_exe():
    """探测可用的 git 可执行文件；找不到返回 None。"""
    for c in _GIT_CANDS:
        if c == "git":
            return "git" if shutil.which("git") else None
        if os.path.isfile(c):
            return c
    return None


def _git_baseline_path(abs_path):
    """取该文件在 git 里的基线路径。

    交接中心/总索引 的 FILES 指向**根镜像**（`模型\\`，该目录不是 git 仓库），
    而真正被跟踪的是仓库内的同名真源（`Jinshuiyao_Fixed\\`）→ 基线要换到真源。
    返回 None 表示找不到基线。
    刻意**不用** `except Exception: pass` 兜底：静默吞异常会让本闸变成不响的警报器，
    异常统一交给调用方记为 ERROR（见 _check_trail_line_shrink）。
    """
    rp = os.path.realpath(abs_path)
    rb = os.path.realpath(BASE_DIR)
    rm = os.path.realpath(MODEL_DIR)
    if rp.startswith(rb + os.sep):
        return abs_path
    if rp.startswith(rm + os.sep):
        cand = os.path.join(BASE_DIR, os.path.basename(abs_path))
        if os.path.isfile(cand):
            return cand
    return None


def _head_line_count(git, abs_path):
    """取 git HEAD 版本的行数。

    返回 None 表示**无基线**（未被跟踪 / 不在 git 仓库 / git 报错）。
    ⚠️ 必须判 returncode：`git show` 失败时 stdout 是错误文本，
    直接 `wc -l` 会得到 1 行 → 伪造出"基线 = 1 行"从而永远不告警（静默假绿）。
    """
    baseline = _git_baseline_path(abs_path)
    if not baseline:
        return None
    root = None
    for d in (os.path.dirname(baseline), BASE_DIR):
        r = subprocess.run(
            [git, "-c", "core.quotepath=false", "rev-parse", "--show-toplevel"],
            cwd=d, capture_output=True, text=True,
            encoding="utf-8", errors="replace")
        if r.returncode == 0 and r.stdout.strip():
            root = r.stdout.strip()
            break
    if not root:
        return None
    rel = os.path.relpath(baseline, root).replace("\\", "/")
    r2 = subprocess.run(
        [git, "-c", "core.quotepath=false", "show", "HEAD:" + rel],
        cwd=root, capture_output=True, text=True,
        encoding="utf-8", errors="replace")
    if r2.returncode != 0:
        return None
    return len(r2.stdout.splitlines())


def _check_trail_line_shrink():
    """9 留痕文件行数骤降闸（JS-20260924-28）。

    硬阻断（FAIL）。git 不可用也 FAIL —— "检查不可用"绝不能退化成静默放行，
    否则本闸就是一根永远不响的警报器。
    """
    git = _git_exe()
    if not git:
        print("  [FAIL] 留痕行数骤降闸: git 不可用（已探测 %d 个候选路径）"
              " → 闸门无法工作，禁止收工" % len(_GIT_CANDS))
        return False
    bad, skipped = [], []
    for name, path in FILES.items():
        if not os.path.isfile(path):
            bad.append("%s 文件不存在: %s" % (name, path))
            continue
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                cur = len(f.read().splitlines())
        except Exception as e:
            bad.append("%s 读取失败: %s" % (name, e))
            continue
        try:
            head = _head_line_count(git, path)
        except Exception as e:
            # 基线读不出来 = 本闸对该文件失效，必须报出来，不能当"没变化"放过
            bad.append("%s 基线读取异常: %s: %s" % (name, type(e).__name__, e))
            continue
        if head is None:
            skipped.append("%s（HEAD 无基线）" % name)
            continue
        drop = head - cur
        if drop >= TRAIL_SHRINK_MIN_LINES and drop >= head * TRAIL_SHRINK_RATIO:
            bad.append("%s %d 行 → %d 行（−%d 行，降幅 %.0f%%）"
                       % (name, head, cur, drop, drop * 100.0 / head))
    if bad:
        print("  [FAIL] 留痕行数骤降闸: " + "；".join(bad))
        print("         留痕三件套是 append-only 的，行数骤降几乎必然是误提交中间态。")
        print("         确属蒸馏归档：请先落 archive/ 保留原文，再用 --override 跳过。")
        return False
    note = ("（无基线跳过: %s）" % "、".join(skipped)) if skipped else ""
    print("  [OK] 留痕行数骤降闸: 三件套行数均未骤降%s" % note)
    return True


# ===== 第 10 闸：未跟踪源码 = 0（JS-20260925-09）=====


def _check_untracked_sources():
    """未跟踪源码闸：任何从未入库的 .py/.sh/.ps1/.bat 都会阻断收工。

    背景（JS-20260925-09）：`git status` 把未跟踪**目录**折叠成一行
    `?? audio_toolkit/`，看不出里面有 5 个 .py；曾因此让 20 个源码文件
    长期停留在未跟踪状态（此前 2026-09-24 的 core/ 子包也栽过一次，61 文件）。

    git 不可用一律 FAIL：不可用绝不能退化成"看起来干净"而放行，
    否则本闸就是一根永远不响的警报器。
    """
    git = _git_exe()
    if not git:
        print("  [FAIL] 未跟踪源码闸: git 不可用（已探测 %d 个候选路径）"
              " → 闸门无法工作，禁止收工" % len(_GIT_CANDS))
        return False
    try:
        if os.path.join(BASE_DIR, "scripts") not in sys.path:
            sys.path.insert(0, os.path.join(BASE_DIR, "scripts"))
        import git_commit_gate as _gcg
        _gcg.GIT_EXE = git
        untracked = _gcg.untracked_sources()
    except Exception as e:
        print("  [FAIL] 未跟踪源码闸: 检查不可用 (%s: %s) → 禁止收工"
              % (type(e).__name__, e))
        return False
    if untracked:
        print("  [FAIL] 未跟踪源码闸: %d 个源码文件从未入库" % len(untracked))
        for p in untracked[:UNTRACKED_REPORT_MAX]:
            print("         ?? %s" % p)
        if len(untracked) > UNTRACKED_REPORT_MAX:
            print("         ... 另有 %d 个" % (len(untracked) - UNTRACKED_REPORT_MAX))
        print("         修复：git add <路径>；新建目录必须显式 add（目录会被折叠成一行）")
        return False
    print("  [OK] 未跟踪源码闸: 无未跟踪源码文件")
    return True


# ===== 第 11 闸：孤儿检查器（JS-20260925-05 复盘）=====

# 扫描范围：只有这三类目录下、名字含这些关键字的 .py 才算"检查器"
ORPHAN_SCAN_DIRS = ("tools", "scripts")
ORPHAN_NAME_KEYS = ("_check", "_guard", "_watch", "_gate", "_probe", "_monitor", "_lint",
                    # JS-20261215-20：check_sync_bloat.py 用 check_ 前缀（不是 _check 子串），
                    # 旧名单漏掉它 → 它建成后没接任何巡检/门禁也没人管。补上前缀名。
                    "check_")
# 引用来源的文件类型（md/txt 里的散文提及不算执行，但要先收集再逐行判定）
ORPHAN_REF_EXTS = (".py", ".ps1", ".bat", ".sh", ".md", ".txt", ".json", ".yaml", ".yml")
ORPHAN_SKIP_DIRS = (".git", "__pycache__", "node_modules", "venv", ".venv",
                    "archive", "90_归档文档")
UNTRACKED_REPORT_MAX = 20

# "确实会执行"的命令特征。两处防假警（缺一不可）：
#  - `(?<![\w.])` 排除 `xxx.py` 里那个 `py`（前接句点）。否则任何提到文件名的
#    散文都会被判成"有执行语义"——这正是 staleness_check 潜伏 46 天的假象来源。
#  - 反引号包裹的 markdown 行内代码（`tools/x_check.py`）属散文，判定前先剔除。
EXEC_CMD_RE = re.compile(
    r"(?<![\w.])(?:python|py)\b|subprocess|Popen|sys\.executable|runpy|"
    r"Start-Process|(?<![\w.])exec\s", re.I)


def _is_exec_reference(line, mod, base, ref_ext):
    """判断一行是否构成"真实执行引用"，而非散文/注释提及。

    为什么必须区分（JS-20260925-10 取证）：`staleness_check.py` 曾在 4 个文件里
    被提到，但全是注释与 docstring 里的"背景介绍"——按"名字出现次数"统计是 4，
    看起来很健康，实际一次都没被调用过（潜伏 46 天）。
    所以：出现名字 ≠ 会被执行，必须配上执行语义才算数。
    """
    s = line.strip()
    if not s:
        return False
    if s[0] in "#/*-":
        return False
    # 1) import / from 语句（含 `from pkg import mod` 与 `from mod import X`）
    if s.startswith("import ") or s.startswith("from "):
        if re.search(r"\b" + re.escape(mod) + r"\b", s):
            return True
    # 2) 函数调用 mod(...)
    if re.search(r"\b" + re.escape(mod) + r"\s*\(", s):
        return True
    # 3) 文件名出现 + 执行语义（subprocess / sys.executable / 命令行）
    #    判定前先剔除 markdown 行内代码（`xxx`）——那是散文的一部分，不是执行。
    if base in re.sub(r"`[^`]*`", "", s):
        if ref_ext in (".ps1", ".bat", ".sh"):
            return True
        if EXEC_CMD_RE.search(s):
            return True
    return False


def _scan_orphan_checkers(root=None):
    """扫描孤儿检查器，返回 {"total": n, "orphans": [relpath, ...]}。

    判定：tools/ scripts/ 下名字含检查器关键字的 .py，若全仓找不到任何
    "执行引用"即判为孤儿。排除自身文件。
    """
    root = root or BASE_DIR
    cands = []
    for d in ORPHAN_SCAN_DIRS:
        dd = os.path.join(root, d)
        if not os.path.isdir(dd):
            continue
        for fn in sorted(os.listdir(dd)):
            if not fn.endswith(".py") or fn == "__init__.py":
                continue
            if not any(k in fn for k in ORPHAN_NAME_KEYS):
                continue
            cands.append(d + "/" + fn)

    docs = []
    failed = []   # 读取失败必须记账：静默跳过会让"扫描覆盖不全"伪装成"没有孤儿"
    for dp, dns, fns in os.walk(root):
        dns[:] = [x for x in dns if x not in ORPHAN_SKIP_DIRS]
        for fn in fns:
            if not fn.endswith(ORPHAN_REF_EXTS):
                continue
            fp = os.path.join(dp, fn)
            rel = os.path.relpath(fp, root).replace("\\", "/")
            try:
                with io.open(fp, "r", encoding="utf-8", errors="ignore") as f:
                    docs.append((rel, f.read()))
            except Exception as e:
                failed.append("%s (%s)" % (rel, type(e).__name__))

    orphans = []
    for c in cands:
        mod = os.path.basename(c)[:-3]
        base = os.path.basename(c)
        hits = 0
        for rel, txt in docs:
            if rel == c:
                continue
            # 性能预筛（JS-20261225-01）：执行语义判定必然要求整行/整文出现模块名或
            # 文件名；整篇都不含二者时逐行正则必不命中，跳过可把全仓扫描从 ~179s 降到秒级。
            if mod not in txt and base not in txt:
                continue
            ext = os.path.splitext(rel)[1].lower()
            for line in txt.splitlines():
                if _is_exec_reference(line, mod, base, ext):
                    hits += 1
                    break
        if hits == 0:
            orphans.append(c)
    return {"total": len(cands), "orphans": orphans, "failed": failed}


def _check_orphan_checkers():
    """孤儿检查器闸：检查脚本写完必须接进调用链，否则 FAIL 阻断。

    背景（JS-20260925-05）：`tools/staleness_check.py` 2026-08-02 首跑就抓到过
    kg_rebuild 失败，但因为没人调用它，问题潜伏 46 天。铁律：
    "有日志 ≠ 会报警 ≠ 有人看见"——产生/拦截/呈现三层都要通。
    """
    try:
        res = _scan_orphan_checkers()
    except Exception as e:
        print("  [FAIL] 孤儿检查器闸: 扫描异常 (%s: %s) → 禁止收工"
              % (type(e).__name__, e))
        return False
    if res.get("failed"):
        print("  [WARN] 孤儿检查器闸: %d 个文件读取失败，本次扫描覆盖不全：%s"
              % (len(res["failed"]), "；".join(res["failed"][:5])))
    orphans = res["orphans"]
    if orphans:
        print("  [FAIL] 孤儿检查器闸: %d/%d 个检查器从未被调用："
              % (len(orphans), res["total"]))
        for p in orphans[:UNTRACKED_REPORT_MAX]:
            print("         %s" % p)
        print("         修复：接进调用链（automation_mirror / 定时任务 / 门禁），"
              "或确认废弃后归档到 archive/ 并在原位留指针")
        return False
    print("  [OK] 孤儿检查器闸: %d 个检查器均有调用方" % res["total"])
    return True


def _log_gate_result(all_ok, override):
    """记录门禁结果到审计轨迹。

    独立成函数的原因（与 _check_repo_hygiene 同理）：内联会让 main() 行数
    顶到代码体检门禁的 max_func 阈值，新增检查项时必然恶化 → 抽出来后
    新增检查只净增 3 行，不触发"较基线恶化"。
    """
    try:
        from tools.audit_trail import log_event
        event = "gate_pass" if all_ok else "gate_fail"
        detail = "全部通过" if all_ok else "存在未通过项"
        if override:
            detail += " (--override 跳过)"
        log_event(event, detail=detail)
    except Exception:
        pass


# JS-20261215-22：集思广益覆盖率从"只 WARN"收紧为硬门槛（自本编号起；之前的历史编号不追溯）。
CR_MANDATORY_SINCE = "JS-20261215-22"
# 历史遗留的「编号日期漂移」编号：它们是 12-15 当天的工作、但手写编号写成了 16/17 日，
# 字符串比较会误当作 >= 22 的新编号 → 显式豁免，不追溯。
DRIFTED_LEGACY_JS = frozenset({"JS-20261216-01", "JS-20261217-01"})


def _split_cr_mandate(ids, covered, since=CR_MANDATORY_SINCE, exempt=DRIFTED_LEGACY_JS):
    """把今日 JS 编号分成 (必须有关联闭环 CR 而缺失的, 历史编号只提示的)。"""
    missing = [j for j in ids if j not in covered]
    old = [j for j in missing if j < since or j in (exempt or ())]
    must = [j for j in missing if j not in old]
    return must, old


def main():
    override = "--override" in sys.argv

    # --date YYYY-MM-DD：计划任务补跑时检查"应跑的那一天"（JS-20261213-03）
    argv = sys.argv[1:]
    for i, a in enumerate(argv):
        if a == "--date" and i + 1 < len(argv):
            try:
                set_check_date(argv[i + 1])
            except ValueError as e:
                print("[ERROR] %s" % e)
                return 2
        elif a.startswith("--date="):
            try:
                set_check_date(a.split("=", 1)[1])
            except ValueError as e:
                print("[ERROR] %s" % e)
                return 2

    print("=" * 60)
    print("  金水谣 · 收工门禁")
    print(f"  检查日期: {today_str()}" + ("（补跑：按应跑日检查）" if _FORCED_DATE else ""))
    print("=" * 60)

    all_ok = True

    # 1-3: 三件套
    for name, path in FILES.items():
        ok, msg = check_file_updated(path, name)
        status = "OK" if ok else "MISS"
        print(f"  [{status}] {name}: {msg}")
        if not ok:
            all_ok = False

    # 4: pre-commit hook 自愈
    ok, msg = check_precommit_hook()
    status = "OK" if ok else "MISS"
    print(f"  [{status}] pre-commit 钩子: {msg}")
    if not ok:
        all_ok = False

    # 5: 禁用色合规（JS-20260806-01 重新加回，防复发）
    ok, msg = _check_forbidden_colors()
    status = "OK" if ok else "FAIL"
    print(f"  [{status}] 禁用色合规: {msg}")
    if not ok:
        all_ok = False

    # 6 / 6b: 代码体检门禁 + 仓库卫生（均抽为独立函数，见下方定义）
    if not _check_code_health():
        all_ok = False
    if not _check_repo_hygiene():
        all_ok = False

    # 7: 金水谣数据完整性（盲区告警 · JS-20260810-13 还原 T04 集成断言）
    # 仅告警(WARN)不阻断：数据缺失可能只是未开奖/未生成，不应拦收工
    try:
        sys.path.insert(0, os.path.join(BASE_DIR, "scripts"))
        from jinshuiyao_data_guard import check_jinshuiyao_data
        ok_data = check_jinshuiyao_data()
        if ok_data:
            print("  [OK] 金水谣数据完整性: 无盲区")
        else:
            print("  [WARN] ❌ 金水谣数据盲区: 数据文件缺失，请运行 scripts/quality_gate.py 查看详情")
    except Exception as e:
        print(f"  [WARN] 金水谣数据完整性: 检查不可用 ({e})")

    # 8: 本轮事项反向自查（JS-20260920-03）
    # 背景：JS-20260920-02 整轮漏登三件套 —— 原因是"排查/诊断类工作没改代码"，
    #       就默认不用留痕；而旧门禁只查"今天有没有登记过"，当天有别的事登记就放行。
    # 机制：干活前 tools/item_register.py add 申报 → 收工前 close <id> JS-编号 回填 →
    #       此处校验：存在 open 或 done 但无编号的事项即 FAIL 阻断。
    try:
        import importlib.util as _ilu2
        _spec2 = _ilu2.spec_from_file_location(
            "item_register",
            os.path.join(BASE_DIR, "tools", "item_register.py"),
        )
        _ir = _ilu2.module_from_spec(_spec2)
        _spec2.loader.exec_module(_ir)
        ok_ir, msg_ir, _, _ = _ir.check_items()
        print(f"  [{'OK' if ok_ir else 'FAIL'}] 本轮事项反向自查: {msg_ir}")
        if not ok_ir:
            all_ok = False
    except Exception as e:
        print(f"  [WARN] 本轮事项反向自查: 检查不可用 ({e})")

    # 9: 留痕文件行数骤降闸（JS-20260924-28）—— 防误提交并发会话重写中的中间态
    if not _check_trail_line_shrink():
        all_ok = False

    # 10: 未跟踪源码闸（JS-20260925-09）—— 防"新建目录被折叠，源码数月未入库"
    if not _check_untracked_sources():
        all_ok = False

    # 11: 孤儿检查器闸（JS-20260925-05）—— 防"检查脚本写完没人接进调用链"
    if not _check_orphan_checkers():
        all_ok = False

    # 12: 编号四处齐全闸（JS-20261215-16）——
    # 旧门禁只查"今天有没有任意一条登记"；2026-12-15 复盘查出汇总表缺 14 行、
    # 一个任务三件套全无、一个补提交只剩悬空号、经验箱缺条目，一次都没响。
    try:
        import importlib.util as _ilu3
        _spec3 = _ilu3.spec_from_file_location(
            "check_trail_compliance",
            os.path.join(BASE_DIR, "tools", "check_trail_compliance.py"),
        )
        _ctc = _ilu3.module_from_spec(_spec3)
        _spec3.loader.exec_module(_ctc)
        ok_m, msg_m, missing_m = _ctc.check_js_matrix()
        if ok_m:
            print("  [OK] 编号四处齐全闸: %s" % msg_m)
        else:
            print("  [FAIL] 编号四处齐全闸: %s" % msg_m)
            for js, lack in sorted((missing_m or {}).items()):
                print("         %s 缺: %s" % (js, "、".join(lack)))
            print("         四处 = 交接中心bullet / 总索引汇总行 / 总索引明细段 / 经验箱")
            all_ok = False
    except Exception as e:
        # 不可用 ≠ 通过：闸坏了自己必须报红（否则又是不会响的警报器）
        print("  [FAIL] 编号四处齐全闸: 检查不可用 (%s: %s) → 禁止收工" % (type(e).__name__, e))
        all_ok = False

    # 12b: 集思广益覆盖度提示（WARN，不阻断）—— JS-20261215-19
    # 台账显示今天有些 JS 编号没有经过 collective_review（动手前没集思广益）。
    # 先透明展示缺口，等覆盖率上来再考虑收紧为阻断。
    try:
        import importlib.util as _ilu4
        _spec4 = _ilu4.spec_from_file_location(
            "collective_review_cov",
            os.path.join(BASE_DIR, "tools", "collective_review.py"))
        _crv = _ilu4.module_from_spec(_spec4)
        _spec4.loader.exec_module(_crv)
        _ids = _ctc.today_commit_js_ids()
        if _ids:
            _covered = _crv.closed_reviews_by_js()
            _must, _old = _split_cr_mandate(_ids, _covered)
            if _must:
                print("  [FAIL] 集思广益覆盖: %d 个编号自 %s 起必须有关联的闭环 CR 台账，缺失: %s"
                      % (len(_must), CR_MANDATORY_SINCE, "、".join(_must[:12])))
                print("         修复：先 tools/collective_review.py start/ask/verdict/close（CR 的 js 填对应编号），"
                      "逐条核实后再收工")
                all_ok = False
            if _old:
                print("  [WARN] 集思广益覆盖: 今日另有 %d 个历史编号（< %s）无 CR 台账，不追溯: %s"
                      % (len(_old), CR_MANDATORY_SINCE, "、".join(_old[:12])))
            if not _must and not _old:
                print("  [OK] 集思广益覆盖: 今日 %d 个 JS 编号都有闭环 CR 台账" % len(_ids))
    except Exception as e:
        # 不可用 ≠ 通过：覆盖率检查坏了也要报红（否则又成不会响的警报器）
        print("  [FAIL] 集思广益覆盖: 检查不可用 (%s: %s) → 禁止收工" % (type(e).__name__, e))
        all_ok = False

    _log_gate_result(all_ok, override)

    print("-" * 60)
    if all_ok:
        print("  结果: 全部通过，可以收工提交！")
        print("=" * 60)
        return 0
    elif override:
        print("  结果: 存在未通过项 (--override 跳过)")
        print("=" * 60)
        return 0
    else:
        print("  结果: 存在未通过项 —— 禁止收工提交！")
        print()
        print("  缺失项必须先补充。或 py -3.14 tools/closeout_gate.py --override 紧急跳过")
        print("=" * 60)
        return 1

if __name__ == "__main__":
    sys.exit(main())
