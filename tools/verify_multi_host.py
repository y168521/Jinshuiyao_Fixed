# -*- coding: utf-8 -*-
"""P5 多宿主验证：证明模型内核能脱离金水谣、装到别处独立运行。

验证什么（对着需求 V9 / V14 验）：
    1. 把模型内核**单独拷贝**到一个"假想项目"（空目录 + 自己的配置），
       不 import 任何金水谣业务模块，能否独立工作；
    2. 内核源码里不含任何金水谣业务名（内核纯净 V14）；
    3. 假想宿主能用自己的数据/配置接入，且与金水谣互不干扰（数据隔离）。

不做的事：不真的部署、不写金水谣任何文件。全部在临时目录里做，跑完即弃。

用法：
    py -3.14 tools/verify_multi_host.py
退出码 0=通过，1=不通过。
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CORE_FILE = os.path.join(PROJECT_ROOT, "utils", "model_guard.py")

# 内核里不许出现的金水谣业务名（V14 内核纯净）
BIZ_WORDS = ["彩票", "lottery", "双色球", "大乐透", "选号", "股票", "基金", "足球"]


def _check_kernel_pure():
    """内核源码不含业务名 → 宿主无关。"""
    with open(CORE_FILE, "r", encoding="utf-8") as f:
        src = f.read()
    hits = [w for w in BIZ_WORDS if w in src]
    if hits:
        return False, "内核含业务名 %s，不纯净（V14 不通过）" % hits
    return True, "内核纯净：零业务名"


def _check_kernel_std_only():
    """内核只依赖标准库 → 换项目能独立跑。"""
    with open(CORE_FILE, "r", encoding="utf-8") as f:
        lines = f.readlines()
    bad = []
    for ln in lines:
        s = ln.strip()
        if s.startswith("import ") or s.startswith("from "):
            # 白名单：标准库
            mod = s.replace("import ", "").replace("from ", "").split()[0]
            if mod.split(".")[0] not in ("__future__", "json", "os", "sys",
                                         "tempfile", "shutil", "pathlib"):
                bad.append(s)
    if bad:
        return False, "内核依赖了非标准库: %s" % bad
    return True, "内核只用标准库"


def _simulate_foreign_host():
    """把内核拷进一个"假想项目"，独立跑一遍三态，证明可脱离金水谣。"""
    tmp = tempfile.mkdtemp(prefix="js_foreign_host_")
    try:
        # 假想项目的目录结构：<host>/utils/model_guard.py + <host>/config/model_guard.json
        os.makedirs(os.path.join(tmp, "utils"))
        os.makedirs(os.path.join(tmp, "config"))
        dst = os.path.join(tmp, "utils", "model_guard.py")
        shutil.copy2(CORE_FILE, dst)

        cfg = os.path.join(tmp, "config", "model_guard.json")
        with open(cfg, "w", encoding="utf-8") as f:
            json.dump({"state": "readonly", "note": "假想宿主自己的配置"}, f,
                      ensure_ascii=False)

        # 动态加载"假想宿主"里的内核，完全不 import 金水谣
        import importlib.util
        spec = importlib.util.spec_from_file_location("foreign_guard", dst)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        # 用假想宿主自己的配置验证：只读态拦写、放行读
        st, _ = mod.current_state(cfg)
        if st != "readonly":
            return False, "假想宿主配置未生效: %s" % st
        if mod.allows("write", is_write=True, path=cfg)[0] is not False:
            return False, "假想宿主只读态未拦住写"
        if mod.allows("analyze", path=cfg)[0] is not True:
            return False, "假想宿主只读态误拦了读"

        # 数据隔离：假想宿主的配置路径与金水谣配置文件是不同文件
        js_real = os.path.join(PROJECT_ROOT, "config", "model_guard.json")
        if os.path.abspath(cfg) == os.path.abspath(js_real):
            return False, "假想宿主配置与金水谣是同一个文件（未隔离）"

        return True, "假想宿主独立运行通过，且配置与金水谣隔离"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    checks = [
        ("内核纯净(无业务名)", _check_kernel_pure),
        ("内核仅标准库", _check_kernel_std_only),
        ("假想宿主独立运行", _simulate_foreign_host),
    ]
    print("=" * 60)
    print("  P5 多宿主验证：模型内核能否脱离金水谣")
    print("=" * 60)
    all_ok = True
    for name, fn in checks:
        try:
            ok, msg = fn()
        except Exception as e:
            ok, msg = False, "异常: %s: %s" % (type(e).__name__, e)
        print("  [%s] %s — %s" % ("OK" if ok else "ERR", name, msg))
        all_ok = all_ok and ok
    print("=" * 60)
    print("  结论:", "[PASS] 内核可脱离金水谣独立运行" if all_ok
          else "[FAIL] 仍有耦合，见上方")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
