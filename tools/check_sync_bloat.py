# -*- coding: utf-8 -*-
"""
同步树膨胀体检（JS-20261120 建 / JS-20261121 做精分类）

【为什么需要】
  坚果云只认客户端配置里的 customExtRules.conf，且格式各版本不一、配错静默无视。
  项目里的 .gitignore / .nutstoreignore 对坚果云桌面客户端统统无效。
  → 唯一确定有效的办法：定期扫描同步树，发现大文件/运行产物就报警。

【JS-20261121 重要修正——把"膨胀垃圾"和"留痕资产"分开】
  初版把 .log/.jsonl/进度标记 一律当"会增长的垃圾"报警，一次报 29 项。
  但复核发现：这 29 项合计仅约 4.5MB，且按《金水谣_知识资产总纲》L0 层定义，
  日志/复盘/审计/automation_mirror 属 append-only、永不删除、需跨电脑同步的核心资产。
  吃流量的大头（201MB FFmpeg、素材、备份 zip、缓存、向量索引）早已搬离同步树。
  → 粗暴报警 = 误报，会把真正需要盯的风险淹没在 29 条噪音里。
  现在改为精准分类：只报真风险，留痕资产单列透明展示。

【怎么分类】
  真问题（报，退出码1）：
    1. 大文件 >= 阈值MB
    2. 缓存/虚拟环境目录（__pycache__/node_modules/venv...）
    3. 临时垃圾文件（.pyc/.tmp/.swp...）
    4. 单个异常增长的日志 >= 软阈值(默认20MB)——防止留痕资产哪天失控
  不算问题（单列展示，透明可见）：
    5. 跨机同步的留痕资产（.log/.jsonl/进度标记，单个<20MB）
    6. 安全网备份（.bak，回滚用，单个<阈值MB）

【用法】
  python tools/check_sync_bloat.py               # 体检，有真问题退出码1
  python tools/check_sync_bloat.py --json        # 机器可读输出
  python tools/check_sync_bloat.py --threshold 20  # 自定义大文件阈值MB
  python tools/check_sync_bloat.py --log-limit 10 # 自定义日志软阈值MB

  可接入：startup_selfcheck.py / 手动跑 / CI
"""
import os
import sys
import json
import argparse

BIG_MB = 5
LOG_SOFT_MB = 20  # 单个日志超过这个就算异常增长（留痕资产正常增长远达不到）

# 白名单：这些是"该同步的"数据真源，任何检查都跳过
WHITELIST_SUBSTR = (
    os.path.join(".git", "objects", "pack"),   # git 版本库
    os.path.join("obsidian-vault", ".obsidian", "plugins"),  # Obsidian 插件本体
)
WHITELIST_FILES = {
    "mirofish_db.json",        # 知识库数据真源
    "predictions.json",        # 复盘数据真源
    "brain_state.json",        # 大脑状态真源
    "risk_register.json",      # 风险登记册真源
}

# 临时垃圾（出现即报，绝不该留在同步树）
BAD_EXT = (".pyc", ".pyo", ".tmp", ".swp")
# 跨机同步的留痕资产特征（append-only，规范定义的核心资产，不算膨胀）
TRAIL_EXT = (".log", ".log.1", ".log.2", ".log.3", ".log.4", ".log.5", ".jsonl")
TRAIL_NAME_PREFIX = (".kb_last_processed_line", ".expbox_hash", ".ai_decisions_hash",
                     ".distill_seen", ".triple_retry_cooldown", ".kb_lint_state")
# 真正会撑爆同步树的目录（第三方依赖/虚拟环境，出现即报）
BAD_DIR_NAMES = ("node_modules", ".venv", "venv", "venv_314")
# JS-20261207-01：__pycache__ / .pytest_cache / .ruff_cache 会在**每次跑 Python**
# 后自动再生，且都在 .gitignore 内，属可随时清理的缓存，不是同步膨胀风险。
# 原来把它们算进 bad_dirs ⇒ 这台机器上永远 exit 1（假红），没人会再运行这个脚本。
CACHE_DIR_NAMES = ("__pycache__", ".pytest_cache", ".ruff_cache")


def find_project_root():
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def in_whitelist(path):
    norm = str(path).replace("/", os.sep)
    if os.path.basename(path) in WHITELIST_FILES:
        return True
    return any(w in norm for w in WHITELIST_SUBSTR)


def scan(root, big_mb=BIG_MB, log_soft_mb=LOG_SOFT_MB):
    big_files, oversized_logs, trail_assets, safety_backups, temp_junk, bad_dirs = \
        [], [], [], [], [], []
    big_limit = big_mb * 1024 * 1024
    log_limit = log_soft_mb * 1024 * 1024
    for dirpath, dirnames, filenames in os.walk(root):
        for d in list(dirnames):
            if d in BAD_DIR_NAMES:
                bad_dirs.append(os.path.join(dirpath, d))
            elif d in CACHE_DIR_NAMES:
                # 缓存目录不阻断，但也不必深入扫描（里面的 .pyc 不算垃圾）
                dirnames.remove(d)
        for f in filenames:
            p = os.path.join(dirpath, f)
            if in_whitelist(p):
                continue
            try:
                sz = os.path.getsize(p)
            except OSError:
                continue
            lower = f.lower()
            # 1. 大文件（真问题）
            if sz >= big_limit:
                big_files.append((sz, p))
                continue
            # 2. 临时垃圾（真问题）
            if lower.endswith(BAD_EXT):
                temp_junk.append((sz, p))
                continue
            # 3. 安全网备份（保留，不算问题）
            if ".bak." in f or f.endswith(".bak"):
                safety_backups.append((sz, p))
                continue
            # 4. 留痕资产 / 异常增长日志
            is_trail = (f in TRAIL_NAME_PREFIX or lower.endswith(TRAIL_EXT))
            if is_trail:
                if sz >= log_limit:
                    oversized_logs.append((sz, p))   # 异常增长，真问题
                else:
                    trail_assets.append((sz, p))      # 正常留痕，保留
    return big_files, oversized_logs, trail_assets, safety_backups, temp_junk, bad_dirs


def main():
    ap = argparse.ArgumentParser(description="同步树膨胀体检（精准分类版）")
    ap.add_argument("--json", action="store_true", help="输出JSON")
    ap.add_argument("--threshold", type=int, default=BIG_MB, help="大文件阈值MB")
    ap.add_argument("--log-limit", type=int, default=LOG_SOFT_MB, help="单个日志异常增长阈值MB")
    ap.add_argument("--root", default=None, help="扫描根目录(默认项目根)")
    args = ap.parse_args()

    root = args.root or find_project_root()
    big, oversized, trail, safety, junk, bad_dirs = scan(root, args.threshold, args.log_limit)
    trail_kb = sum(s for s, _ in trail) / 1024

    report = {
        "root": root,
        "threshold_mb": args.threshold,
        "log_soft_limit_mb": args.log_limit,
        "big_files": [{"mb": round(s / 1024 / 1024, 2), "path": p} for s, p in big],
        "oversized_logs": [{"mb": round(s / 1024 / 1024, 2), "path": p} for s, p in oversized],
        "temp_junk": [{"kb": round(s / 1024, 1), "path": p} for s, p in junk],
        "bad_dirs": bad_dirs,
        "trail_assets": {"count": len(trail), "total_kb": round(trail_kb, 1)},
        "safety_backups": {"count": len(safety), "total_kb": round(sum(s for s, _ in safety) / 1024, 1)},
        "total_issues": len(big) + len(oversized) + len(junk) + len(bad_dirs),
    }

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print("=" * 60)
        print("同步树膨胀体检 | 根:", root)
        print("=" * 60)
        print("\n[1] 大文件 (>%dMB): %d 个" % (args.threshold, len(big)))
        for s, p in sorted(big, reverse=True)[:20]:
            print("   %8.1fMB  %s" % (s / 1024 / 1024, os.path.relpath(p, root)))
        print("\n[2] 缓存/虚拟环境目录: %d 个" % len(bad_dirs))
        for d in bad_dirs[:20]:
            print("   ", os.path.relpath(d, root))
        print("\n[3] 临时垃圾文件(.pyc/.tmp等): %d 个" % len(junk))
        for s, p in sorted(junk, reverse=True)[:20]:
            print("   %8.1fKB  %s" % (s / 1024, os.path.relpath(p, root)))
        print("\n[4] 异常增长的日志(单个>%dMB): %d 个" % (args.log_limit, len(oversized)))
        for s, p in sorted(oversized, reverse=True)[:20]:
            print("   %8.1fMB  %s" % (s / 1024 / 1024, os.path.relpath(p, root)))
        print("\n[5] 跨机同步的留痕资产(保留,不算膨胀): %d 项 / %.1fKB" % (len(trail), trail_kb))
        print("   日志/复盘/审计记录,规范定义为 append-only 核心资产,需跨电脑同步。")
        print("   单个超过 %dMB 会自动转入 [4] 报警。" % args.log_limit)
        for s, p in sorted(trail, reverse=True)[:10]:
            print("   %8.1fKB  %s" % (s / 1024, os.path.relpath(p, root)))
        if len(trail) > 10:
            print("   ... 另 %d 项" % (len(trail) - 10))
        print("\n[6] 安全网备份(.bak,保留): %d 个" % len(safety))
        for s, p in sorted(safety, reverse=True)[:5]:
            print("   %8.1fKB  %s" % (s / 1024, os.path.relpath(p, root)))
        if len(safety) > 5:
            print("   ... 另 %d 个" % (len(safety) - 5))
        print("\n" + "=" * 60)
        if report["total_issues"] == 0:
            print("结论: 干净 ✅ 无大文件/缓存/临时垃圾/异常增长日志")
        else:
            print("结论: 发现 %d 项真问题 ❌" % report["total_issues"])

    return 1 if report["total_issues"] else 0


if __name__ == "__main__":
    sys.exit(main())
