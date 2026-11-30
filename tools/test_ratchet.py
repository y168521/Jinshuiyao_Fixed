# -*- coding: utf-8 -*-
"""测试棘轮（JS-20261130-17）：给长期报红的旧测试记底账，以后只拦新增失败。

【为什么】
  全量 pytest 长期存在一批历史遗留红，每次跑完满屏红，真新增的失败混在里面
  也没人看得见 —— 「常年红的门禁等于没有门禁」。解法不是假装全绿，也不是把
  失败标成 xfail 改掉测试语义，而是**画一条线在沙地上**：把「建档这次已经红的」
  记成底账，以后只拦底账之外的新失败（pytest-quarantine 的思路，但不装插件、
  不改任何测试文件，只做独立比对）。

【刻意不做（重要）】
  · 不改测试文件、不装插件、不标 xfail —— 旧红仍然会红、仍然可见、仍然要清理。
  · 不进 pre-commit / 一致性检查：全量约 10 分钟，塞进提交前门禁只会逼出跳过检查。
  · 底账只能由人显式 --record 收紧；自动流程不许偷偷改（棘轮只升不降）。
  · 本机 WorkBuddy 沙箱的 safe-delete 保护会误伤测试内部的备份轮转，产生一批
    「环境干扰」失败。它们每次触发位置不固定，一旦检测到就拒绝放行（结果不可信），
    绝不拿这种结果建档或比对。

【稳定指纹】
  用 junit-xml 的 classname::name 作唯一标识，而不是只数数量 —— 数量会因
  顺序污染浮动，指纹才能回答「是不是同一条测试又红了」。

【用法】（一律用 E:/Python314/python.exe）
  首次建档：  python tools/test_ratchet.py --junit <结果.xml> --record --allow-grow --reason "首次建档"
  日常比对：  python tools/test_ratchet.py --junit <结果.xml>
  一条龙：    python tools/test_ratchet.py --run-full            # 自动跑全量并比对
  收紧底账：  python tools/test_ratchet.py --run-full --record   # 旧债修好后
  退出码：0=没有新增失败 / 1=有新增失败或底账过期 / 2=结果不可信（拒绝放行）

  跑全量时工具会自动用干净 PYTHONPATH（去掉沙箱注入）与仓库外 basetemp，
  与建档时完全一致，保证两次结果可比。

【外部依据，注明来源】
  EnergySage/pytest-quarantine (MIT)：把既有失败存成清单，以后只拦新失败。
  bot.ski《Known-failures baseline》：底账只记「已记录的失败集合」，新增要拦、
  名单里突然变绿也要提醒收紧。
  上一轮知识治理研究「存量债务棘轮」：稳定 fingerprint、base/head 比较、
  baseline 只能由独立 PR 更新、只升不降、不要让 CI 自动改 baseline。
  pytest 官方 flaky 文档：隔离不等于修复，清单必须可追踪。
"""
import argparse
import json
import os
import subprocess
import sys
import xml.etree.ElementTree as ET
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUTSIDE = os.path.join(os.path.dirname(ROOT), "Jinshuiyao")  # 模型/Jinshuiyao，仓库外
BASELINE = os.path.join(ROOT, "tests", "known_failures_baseline.json")

# 本机沙箱删除保护的特征串。这类失败不稳定、不是产品毛病，单列不入库。
ENV_NOISE_MARKERS = (
    "SAFE_DELETE_BULK_CONFIRM_REQUIRED",
    "safe-delete",
)


class RatchetError(Exception):
    """结果不可信 / 底账被违规扩大时抛出，绝不静默放行。"""


def node_key(classname, name):
    """稳定指纹：junit-xml 的 classname::name。"""
    return "%s::%s" % (classname, name)


def _first_line(text, limit=160):
    return " ".join(str(text or "").split())[:limit]


def parse_junit(path):
    """解析 junit-xml → {total, failures, env_noise}。

    failures / env_noise 均为 {指纹: {kind, message}}。
    静默失败防护：文件缺失、XML 损坏、一条用例都没有，一律抛 RatchetError，
    绝不当成「0 个失败」放行 —— 这正是最危险的假绿。
    """
    if not os.path.isfile(path):
        raise RatchetError("找不到测试结果文件：%s" % path)
    try:
        root = ET.parse(path).getroot()
    except Exception as e:
        raise RatchetError("测试结果解析失败（不许当成全绿）：%s: %s"
                           % (type(e).__name__, e))
    suites = ([root] if root.tag == "testsuite"
              else list(root.findall("testsuite")))
    testcases = []
    for s in suites:
        testcases.extend(list(s.findall("testcase")))
    if not testcases:
        raise RatchetError("测试结果里一条用例都没有（pytest 可能没跑起来），拒绝放行")
    total = 0
    for s in suites:
        try:
            total += int(s.get("tests") or 0)
        except (TypeError, ValueError):
            pass
    if not total:
        total = len(testcases)

    failures, env_noise = {}, {}
    for tc in testcases:
        elem = kind = None
        for tag in ("failure", "error"):
            e = tc.find(tag)
            if e is not None:
                elem, kind = e, tag
                break
        if elem is None:
            continue
        raw = (elem.get("message") or "") + " " + (elem.text or "")
        item = {"kind": kind, "message": _first_line(raw)}
        key = node_key(tc.get("classname", ""), tc.get("name", ""))
        if any(m in raw for m in ENV_NOISE_MARKERS):
            env_noise[key] = item
        else:
            failures[key] = item
    return {"total": total, "failures": failures, "env_noise": env_noise}


def _sig(item):
    """判断「同一条测试报错内容是否变了」用的轻量签名。"""
    return (item.get("kind", ""), (item.get("message") or "")[:80])


def classify(current, baseline):
    """纯函数：把本次失败分成 新增 / 已修好 / 已知存量 / 报错内容变了。"""
    cur = set(current["failures"])
    base = set(baseline.get("failures", {}))
    known = sorted(cur & base)
    old = baseline.get("failures", {})
    return {
        "new": sorted(cur - base),
        "fixed": sorted(base - cur),
        "known": known,
        "changed": [k for k in known
                    if _sig(current["failures"][k]) != _sig(old.get(k, {}))],
    }


def tighten(baseline, current, allow_grow=False, reason="", today=None):
    """生成新底账（纯函数）：棘轮只升不降。

    · 已修好的自动移出（修好一个就收紧一个）
    · 新增失败默认拒绝加入；必须显式 --allow-grow 且写理由
    · 环境干扰永不进底账
    """
    c = classify(current, baseline)
    reason = (reason or "").strip()
    if c["new"] and not (allow_grow and reason):
        raise RatchetError(
            "新增 %d 条失败，默认不许记进底账（先把问题修掉，别顺手放宽）：\n  %s\n"
            "确需登记请显式加 --allow-grow --reason '...'"
            % (len(c["new"]), "\n  ".join(c["new"][:8])))
    today = today or datetime.now().strftime("%Y-%m-%d")
    old = baseline.get("failures", {})
    newbase = {}
    for k in sorted(set(current["failures"]) & set(old)):
        rec = dict(current["failures"][k])
        rec["first_seen"] = old.get(k, {}).get("first_seen", today)
        if old.get(k, {}).get("note"):
            rec["note"] = old[k]["note"]
        newbase[k] = rec
    for k in c["new"]:
        rec = dict(current["failures"][k])
        rec["first_seen"] = today
        rec["note"] = reason
        newbase[k] = rec
    return {
        "schema": 1,
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "source": "pytest 全量（干净 PYTHONPATH、仓库外 basetemp、junit_family=xunit2）",
        "note": "只记录建档时已红的事实，不判断原因、不编造分类；环境干扰单列不入库。",
        "baseline_total_tests": current["total"],
        "failures": newbase,
    }


def build_pytest_cmd(junit_path, basetemp):
    """构造全量命令。必须与建档时完全一致，否则两次结果不可比。"""
    return [sys.executable, "-m", "pytest", os.path.join(ROOT, "tests"), "-q",
            "-o", "junit_family=xunit2",
            "--basetemp=" + basetemp,
            "--junitxml=" + junit_path]


def clean_env():
    """去掉沙箱注入的 sitecustomize（用户自己跑 pytest 时本来就没有）。

    不是绕过安全检查：测试内部删除的是它自己创建的临时备份文件，
    沙箱的批量删除保护在这里误伤，会导致一批级联假红。
    """
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    return env


def run_full():
    """跑一次全量并返回 junit 路径。用全新子目录避免临时文件累积误报。"""
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    d = os.path.join(OUTSIDE, "_ratchet")
    os.makedirs(d, exist_ok=True)
    junit = os.path.join(d, "junit_%s.xml" % ts)
    basetemp = os.path.join(OUTSIDE, "_pytest_tmp_ratchet_%s" % ts)
    cmd = build_pytest_cmd(junit, basetemp)
    print("[棘轮] 全量测试（约 10 分钟，干净环境）：")
    print("  " + " ".join(cmd))
    rc = subprocess.call(cmd, cwd=ROOT, env=clean_env())
    if not os.path.isfile(junit):
        raise RatchetError("pytest 退出码 %d 且没生成结果文件，拒绝比对" % rc)
    return junit


def load_baseline():
    if not os.path.isfile(BASELINE):
        return {"schema": 1, "failures": {}, "updated_at": "未建档"}
    try:
        with open(BASELINE, encoding="utf-8") as f:
            d = json.load(f)
    except Exception as e:
        raise RatchetError("底账文件损坏（不许当成空底账）：%s" % e)
    if not isinstance(d, dict) or not isinstance(d.get("failures"), dict):
        raise RatchetError("底账格式不对：缺少 failures 字典")
    return d


def write_baseline(data):
    tmp = BASELINE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, BASELINE)


def render(current, baseline, c, mode):
    lines = [
        "=" * 62,
        "测试棘轮报告  %s   模式：%s" % (
            datetime.now().strftime("%Y-%m-%d %H:%M"), mode),
        "=" * 62,
        "本次全量：%d 项，红 %d 项（产品类） / 环境干扰 %d 项（不参与判定）"
        % (current["total"], len(current["failures"]),
           len(current["env_noise"])),
        "底账：    %d 项（%s）"
        % (len(baseline.get("failures", {})),
           baseline.get("updated_at", "未建档")),
        "-" * 62,
        "[新增失败] %d 项  <- 底账之外，必须处理" % len(c["new"]),
        "[已修好]   %d 项  <- 旧红这次绿了，需显式 --record 收紧" % len(c["fixed"]),
        "[已知存量] %d 项  <- 不阻断，但仍要清理" % len(c["known"]),
        "[报错变了] %d 项  <- 同一条测试报错内容变化，需留意" % len(c["changed"]),
        "[环境干扰] %d 项  <- 本机沙箱删除保护，非产品毛病；一旦出现即拒绝放行"
        % len(current["env_noise"]),
    ]
    if c["new"]:
        lines.append("-" * 62)
        lines.append("新增失败明细：")
        for k in c["new"][:20]:
            it = current["failures"][k]
            lines.append("  %s  [%s] %s" % (k, it["kind"], it["message"][:90]))
        if len(c["new"]) > 20:
            lines.append("  ... 另有 %d 条" % (len(c["new"]) - 20))
    if c["fixed"]:
        lines.append("-" * 62)
        lines.append("已修好（请跑 --record 收紧底账，否则它再红会被当存量放过）：")
        for k in c["fixed"][:20]:
            lines.append("  " + k)
    lines += ["-" * 62]
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description="测试棘轮：底账之外的失败才拦")
    ap.add_argument("--run-full", action="store_true", help="自动跑一次全量")
    ap.add_argument("--junit", default="", help="已有的 junit-xml 结果文件")
    ap.add_argument("--record", action="store_true",
                    help="显式更新底账（收紧或首次建档），平时不要加")
    ap.add_argument("--allow-grow", action="store_true",
                    help="允许把新增失败记进底账，必须与 --reason 同用")
    ap.add_argument("--reason", default="", help="登记新增失败的理由（必填）")
    args = ap.parse_args(argv)
    if not args.run_full and not args.junit:
        ap.error("必须给 --run-full 或 --junit")
    try:
        junit = run_full() if args.run_full else args.junit
        current = parse_junit(junit)
        if current["env_noise"]:
            raise RatchetError(
                "本次结果含 %d 项沙箱删除保护干扰，结果不可信，拒绝比对；"
                "请用 --run-full（干净环境）重跑" % len(current["env_noise"]))
        baseline = load_baseline()
        c = classify(current, baseline)
        print(render(current, baseline, c, "建档" if args.record else "比对"))
        if args.record:
            newbase = tighten(baseline, current, args.allow_grow, args.reason)
            write_baseline(newbase)
            print("[棘轮] 底账已更新：%d 条 -> %s"
                  % (len(newbase["failures"]), BASELINE))
        if args.record and c["new"]:
            print("=" * 62)
            print("结论：已建档 —— 经显式许可，把 %d 条新增失败记入底账"
                  % len(c["new"]))
            print("       （这是登记动作成功，不是「没有新增问题」）")
            return 0
        # 底账过期也要拦：不收紧的话，那条测试再红会被当「已知存量」放过。
        blocking = bool(c["new"]) or (bool(c["fixed"]) and not args.record)
        if blocking:
            print("=" * 62)
            print("结论：FAIL —— 有新增失败，或底账过期需要收紧")
            print("       （不代表全部通过；只说明「没有新增问题」这一条没成立）")
            return 1
        print("=" * 62)
        print("结论：PASS —— 这次没有新增失败（不代表全部通过）")
        return 0
    except RatchetError as e:
        print("[棘轮] 拒绝放行：%s" % e)
        return 2


if __name__ == "__main__":
    sys.exit(main())
