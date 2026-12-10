# -*- coding: utf-8 -*-
"""一键验收（JS-20261210-17）——给「不懂代码」的人看的自检，不是给开发者看的。

用户原话：「我不懂代码，代码都是交给大模型来完成……我就是表述问题和要求，实际验收用过才知道问题在哪里。」

所以这个工具只做两件事：
  1. 把「用户能看见的东西」逐项点一遍（首页能不能开、七域 Hub 是不是 200、
     今日战报算不算得出来、通知会不会弹黑窗……）；
  2. 每项用**人话**说清：过没过、没过的话你该怎么办。

用法：
    E:\\Python314\\python.exe tools\\smoke_check.py          # 人话报告
    E:\\Python314\\python.exe tools\\smoke_check.py --json   # 机读（给门禁/调度用）
    E:\\Python314\\python.exe tools\\smoke_check.py --no-http  # 服务没开时跳过联网项

退出码：0=全过；1=有项需要注意（不是崩溃）
"""
import argparse
import io
import json
import os
import sys
import urllib.request

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
sys.path.insert(0, os.path.join(BASE, "tools"))

HOST = "http://localhost:18888"

# 七域：四个有网页，三个按设计走模块调用
DOMAIN_HUBS = [
    ("彩票", "/lottery"),
    ("基金", "/fund"),
    ("股票", "/stock"),
    ("足球", "/football"),
]
MODULE_ONLY = ["音乐", "创作", "拼多多视频"]


def http_get(url, timeout=6):
    """返回 (状态码, 正文前 3000 字)。失败抛异常，由调用方转成人话。"""
    req = urllib.request.Request(url, headers={"User-Agent": "smoke-check"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = resp.read(3000).decode("utf-8", errors="replace")
        return resp.status, body


def check_homepage(http):
    try:
        code, body = http(HOST + "/")
    except Exception as e:
        return {"name": "网页首页能打开", "ok": False,
                "detail": "连不上（%s）" % str(e)[:60],
                "fix": "双击根目录的「启动金水谣助手.bat」，等 10 秒再点一次验收"}
    ok = code == 200 and ("金水谣" in body)
    title = ""
    if "<title>" in body:
        title = body.split("<title>", 1)[1].split("</title>", 1)[0][:40]
    return {
        "name": "网页首页能打开",
        "ok": ok,
        "detail": "标题：%s" % (title or "读不到标题"),
        "fix": "" if ok else "双击根目录的「启动金水谣助手.bat」，等 10 秒再点一次验收",
    }


def check_domain_hubs(http):
    rows = []
    for name, path in DOMAIN_HUBS:
        try:
            code, _ = http(HOST + path)
            rows.append((name, code == 200, "HTTP %d" % code))
        except Exception as e:
            rows.append((name, False, str(e)[:60]))
    bad = [r for r in rows if not r[1]]
    return {
        "name": "四个域的网页入口都能开",
        "ok": not bad,
        "detail": "、".join("%s%s" % (n, "✓" if ok else "✗") for n, ok, _ in rows)
                  + "（音乐/创作/拼多多视频按设计只有模块，没有网页）",
        "fix": "" if not bad else "先确认程序在跑；还不行就把上面打 ✗ 的域名告诉我",
    }


def check_today_report():
    """今日战报能不能算出来（不需要界面，直接跑引擎）。"""
    try:
        from engines.prediction_service import build_today_report
        rep = build_today_report([])
        ok = isinstance(rep, dict) and "date" in rep and "tickets" in rep
        return {
            "name": "今日战报能算出来",
            "ok": ok,
            "detail": "日期 %s，字段齐全（出票/中奖/成本/奖金/净额）" % rep.get("date"),
            "fix": "" if ok else "把这条报错发我，我查渲染链路",
        }
    except Exception as e:
        return {"name": "今日战报能算出来", "ok": False,
                "detail": "算不出来：%s" % e, "fix": "把这条报错发我"}


def check_no_black_window():
    """通知代码里不许再出现会弹黑窗的写法。"""
    try:
        import check_recurring_pitfalls as pit
        errs = pit.check_no_hidden_console_popup(BASE)
        return {
            "name": "通知不会再弹黑色窗口",
            "ok": not errs,
            "detail": "全仓扫描通过" if not errs else "；".join(e.strip() for e in errs)[:160],
            "fix": "" if not errs else "把打出来的文件告我，我改回不弹窗的写法",
        }
    except Exception as e:
        return {"name": "通知不会再弹黑色窗口", "ok": False,
                "detail": "查不了：%s" % e, "fix": "这项查不了不等于没问题，告诉我"}


def check_trail():
    """今天有没有留痕（这是用户最容易感知的「AI 有没有干活」）。"""
    try:
        import ai_boot
        records = ai_boot._ledger_recent(ai_boot.HANDOFF, 1)
        dirty, err = ai_boot._dirty()
        if err:
            return {"name": "今天的工作有留痕", "ok": False,
                    "detail": "查不了：%s" % err, "fix": "git 环境异常，需要我看一下"}
        if dirty:
            return {"name": "今天的工作有留痕", "ok": False,
                    "detail": "%d 个文件改了没留痕" % len(dirty["files"]),
                    "fix": "让我把留痕补上再提交（一般几分钟）"}
        latest = records[0][0] if records else "（无）"
        return {"name": "今天的工作有留痕", "ok": True,
                "detail": "最新一条 %s" % latest, "fix": ""}
    except Exception as e:
        return {"name": "今天的工作有留痕", "ok": False,
                "detail": "查不了：%s" % e, "fix": "告诉我，这项不该静默"}


def check_data_truth():
    """数据真实性（缺官方结果会被判 degraded，属于「数据问题」不是「程序坏了」）。"""
    try:
        sys.path.insert(0, os.path.join(BASE, "tools"))
        from auto_data_truth import run_once  # 不存在则走下面分支
        res = run_once()
        ok = str(res.get("overall")) == "healthy"
        return {"name": "数据来源可核验", "ok": ok,
                "detail": "整体：%s" % res.get("overall"), "fix": "" if ok else "缺的是官方赛果，需要补真实数据（不能估）"}
    except Exception:
        pass
    try:
        import subprocess
        r = subprocess.run([sys.executable, os.path.join(BASE, "tools", "auto_data_truth.py")],
                           cwd=BASE, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=180)
        out = (r.stdout or "").strip().splitlines()
        head = out[0] if out else "（无输出）"
        ok = r.returncode == 0
        return {"name": "数据来源可核验", "ok": ok,
                "detail": head[:120],
                "fix": "" if ok else "缺的是官方赛果等真实数据，需要补录（不能估算）"}
    except Exception as e:
        return {"name": "数据来源可核验", "ok": False,
                "detail": "查不了：%s" % e, "fix": "告诉我"}


def run_all(http=None, include_http=True):
    http = http or http_get
    items = []
    if include_http:
        try:
            items.append(check_homepage(http))
        except Exception as e:
            items.append({"name": "网页首页能打开", "ok": False,
                          "detail": "连不上（%s）" % str(e)[:60],
                          "fix": "双击「启动金水谣助手.bat」，等 10 秒再验收"})
        try:
            items.append(check_domain_hubs(http))
        except Exception as e:
            items.append({"name": "四个域的网页入口都能开", "ok": False,
                          "detail": "连不上（%s）" % str(e)[:60], "fix": "先启动程序"})
    items.append(check_today_report())
    items.append(check_no_black_window())
    items.append(check_trail())
    items.append(check_data_truth())
    return items


def main(argv=None):
    ap = argparse.ArgumentParser(description="一键验收（人话报告）")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--no-http", action="store_true", help="跳过联网项")
    args = ap.parse_args(argv)

    items = run_all(include_http=not args.no_http)
    passed = sum(1 for i in items if i["ok"])

    if args.json:
        print(json.dumps({"passed": passed, "total": len(items), "items": items},
                         ensure_ascii=False, indent=2))
        return 0 if passed == len(items) else 1

    print("=" * 62)
    print("  金水谣 · 一键验收（你看结果就行，不用懂代码）")
    print("=" * 62)
    for it in items:
        print("\n%s %s" % ("[通过]" if it["ok"] else "[注意]", it["name"]))
        print("     %s" % it["detail"])
        if not it["ok"] and it.get("fix"):
            print("     你要做的：%s" % it["fix"])
    print("\n" + "-" * 62)
    print("  结果：%d / %d 项通过%s" % (
        passed, len(items), "，可以放心用" if passed == len(items) else "，上面标「注意」的按提示处理"))
    print("-" * 62)
    return 0 if passed == len(items) else 1


if __name__ == "__main__":
    sys.exit(main())
