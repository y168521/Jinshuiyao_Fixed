# -*- coding: utf-8 -*-
"""改动前留痕工具（JS-20261127-04）：以后每次动代码前先跑它。

一条命令同时做三件事：
  1. Git 隐形检查点（不碰分支、不碰工作区，随时能整体回去）；
  2. 把要改的文件旧版原样拷到本机快照目录（能直接打开对照，不依赖 git 命令）；
  3. 生成一张清单：改前测试数、文件哈希、时间——改完能对比"有没有退化"。

用法：
  python tools/snapshot_before_change.py "JS-xxxx 改了什么"
  python tools/snapshot_before_change.py "JS-xxxx 改了什么" --files gui/main_window.py engines/x.py

放在本机 AppData，不占坚果云流量；旧版本是"改前"真值，不是隔了几天的旧提交。
"""
import argparse
import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SNAP_ROOT = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Jinshuiyao",
                         "_snapshots")


def _git(*args):
    r = subprocess.run(["git", "-C", ROOT] + list(args),
                       capture_output=True, text=True, encoding="utf-8",
                       errors="replace")
    return r.returncode, (r.stdout or "").strip(), (r.stderr or "").strip()


def _hash(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()[:16]


def _pick_py():
    """找一个装了 pytest 的 Python。

    本机至少有三套 Python（WorkBuddy 自带精简版、WorkBuddy env、E 盘主力版），
    直接用"当前解释器"大概率撞上没装 pytest 的那个。按候选顺序逐个探测。
    """
    import sys
    cands = [r"E:\Python314\python.exe",
             os.path.join(os.environ.get("LOCALAPPDATA", ""), ".workbuddy",
                          "binaries", "python", "envs", "default",
                          "Scripts", "python.exe"),
             sys.executable, "python", "py"]
    for c in cands:
        if not c:
            continue
        try:
            r = subprocess.run([c, "-B", "-c", "import pytest"],
                               capture_output=True, timeout=30)
            if r.returncode == 0:
                return c, ""
        except Exception:
            pass
    return None, "本机没找到装了pytest的Python（候选都试过）"


def _checkpoint(label):
    """Git 隐形检查点：stash create 存工作区全量快照，挂在 refs/checkpoints/。"""
    rc, out, err = _git("stash", "create", label)
    # stash create 的哈希在 stdout 第一行纯 40 位 hex（警告走 stderr）
    m = re.search(r"\b([0-9a-f]{40})\b", out)
    if not m or rc != 0:
        return None, "检查点失败：%s" % (err or out)[:150]
    sha = m.group(1)
    safe = re.sub(r"[^A-Za-z0-9_-]", "-", label)[:50]
    ref = "refs/checkpoints/%s-%s" % (datetime.datetime.now().strftime("%m%d_%H%M"), safe)
    rc2, _, err2 = _git("update-ref", ref, sha)
    if rc2 != 0:
        return None, "检查点挂ref失败：%s" % err2[:150]
    return {"sha": sha, "ref": ref}, ""


def main():
    ap = argparse.ArgumentParser(description="改动前留痕：Git检查点 + 旧文件副本 + 基线清单")
    ap.add_argument("label", help="这次改动的名字，如 JS-20261128 修复xx")
    ap.add_argument("--files", default="", help="要改的文件，逗号分隔；不填则自动取 git 已改文件")
    ap.add_argument("--full", action="store_true",
                    help="跑全量测试通过数（约10分钟）；默认只做快速基线（测试收集数，几秒）")
    args = ap.parse_args()

    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    snap = os.path.join(SNAP_ROOT, stamp + "_" + re.sub(r"[^A-Za-z0-9_-]", "-", args.label)[:40])
    os.makedirs(snap, exist_ok=True)

    cp, err = _checkpoint(args.label)
    if cp:
        print("检查点：%s → %s" % (cp["sha"][:12], cp["ref"]))

    files = [f.strip() for f in args.files.split(",") if f.strip()]
    if not files:
        _, changed, _ = _git("status", "--short")
        files = [re.sub(r"^\s*\S+\s+", "", ln).strip() for ln in changed.splitlines()
                 if ln.strip()][:80]

    old_dir = os.path.join(snap, "_old")
    manifest = {"时间": datetime.datetime.now().isoformat(timespec="seconds"),
                "说明": args.label, "检查点": cp, "文件": []}
    count = 0
    for rel in files:
        src = os.path.join(ROOT, rel)
        if not os.path.isfile(src):
            continue
        dst = os.path.join(old_dir, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(src, dst)
        manifest["文件"].append({"路径": rel, "改前哈希": _hash(src)})
        count += 1

    # 改前基线：测试通过数——改完能对比"测试有没有变少/变红"
    baseline = {"git脏文件数": 0, "测试通过数": None}
    _, test_out, _ = _git("status", "--short")
    baseline["git脏文件数"] = len([x for x in test_out.splitlines() if x.strip()])
    if os.path.isdir(os.path.join(ROOT, "tests")):
        py, why = _pick_py()
        if not py:
            # 找不到能跑 pytest 的 Python，必须如实写原因，不给含糊的 None
            baseline["测试备注"] = why
        else:
            baseline["测试解释器"] = py
            try:
                if args.full:
                    # 全量基线：真实通过数（全套约10分钟，改大改动前后各跑一次）
                    cmd = [py, "-B", "-m", "pytest", "tests/unit", "-q",
                           "-p", "no:cacheprovider"]
                    timeout, key = 1500, "测试通过数"
                else:
                    # 快速基线：测试收集数（防测试被误删；几秒完成）
                    cmd = [py, "-B", "-m", "pytest", "tests/unit", "-q", "--collect-only",
                           "-p", "no:cacheprovider"]
                    timeout, key = 120, "测试收集数"
                r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True,
                                   encoding="utf-8", errors="replace", timeout=timeout)
                if key == "测试收集数":
                    m = re.search(r"(\d+) tests collected", r.stdout or "")
                else:
                    m = re.search(r"(\d+) passed", r.stdout or "")
                if m:
                    baseline[key] = int(m.group(1))
                baseline["测试退出码"] = r.returncode
                if r.returncode != 0 and not m:
                    tail = (r.stdout or "").strip().splitlines()[-3:]
                    baseline["测试备注"] = "退出码%d，末尾：%s" % (
                        r.returncode, " / ".join(x[:60] for x in tail))
            except Exception as e:
                baseline["测试备注"] = "跑测试失败：%s" % str(e)[:80]
    manifest["改前基线"] = baseline
    shown = baseline.get("测试通过数") or baseline.get("测试收集数")
    if shown is None:
        print("改前基线：测试没跑成（%s）" % baseline.get("测试备注", "未知原因"))
    else:
        key = "通过" if baseline.get("测试通过数") is not None else "收集"
        print("改前基线：测试%s %s 项" % (key, shown))

    with open(os.path.join(snap, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    print("旧文件副本：%d 份 → %s" % (count, snap))
    print("改完请跑：python tools/verify_after_change.py <这个快照目录>")
    if err:
        print("注意：" + err)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
