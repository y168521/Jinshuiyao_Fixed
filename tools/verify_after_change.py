# -*- coding: utf-8 -*-
"""改完验证（JS-20261127-04）：对照 snapshot_before_change 拍的快照。

用法：python tools/verify_after_change.py <快照目录>
输出：哪些文件被改了、哪些没动、改前改后哈希对照、检查点怎么回滚。
"""
import argparse
import hashlib
import json
import os
import subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _hash(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()[:16]


def main():
    ap = argparse.ArgumentParser(description="改完对照快照验证")
    ap.add_argument("snapshot", help="snapshot_before_change 生成的快照目录")
    args = ap.parse_args()
    mf_path = os.path.join(args.snapshot, "manifest.json")
    if not os.path.isfile(mf_path):
        print("找不到清单：" + mf_path)
        return 1
    mf = json.load(open(mf_path, encoding="utf-8"))
    changed, same, missing = [], [], []
    for item in mf["文件"]:
        rel, before = item["路径"], item["改前哈希"]
        cur = os.path.join(ROOT, rel)
        if not os.path.isfile(cur):
            missing.append(rel)
        elif _hash(cur) != before:
            changed.append(rel)
        else:
            same.append(rel)
    print("=== 改完对照：" + mf["说明"] + " ===")
    print("已改 %d 个：" % len(changed))
    for f in changed:
        print("  M " + f)
    print("未动 %d 个；找不到 %d 个" % (len(same), len(missing)))
    cp = mf.get("检查点") or {}
    if cp.get("ref"):
        print()
        print("如需只回滚本次改动的文件（最小回滚，不碰其他文件）：")
        for f in changed:
            print("  git -C \"%s\" checkout %s -- \"%s\"" % (ROOT, cp["ref"], f))
        print("（旧文件副本也在快照 _old 目录，可直接复制回去；")
        print("  checkout 只恢复文件、不碰分支；执行前确认没有要保留的新改动）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
