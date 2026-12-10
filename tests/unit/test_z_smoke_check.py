# -*- coding: utf-8 -*-
"""一键验收工具本身要可信（JS-20261210-17）。

它存在的意义是「让不懂代码的人自己判断好没好」，所以最怕两件事：
  1. 明明坏了却报「通过」（假绿）——比没有这个工具更糟；
  2. 明明好了却报「注意」——用户会失去信任，以后不看。

这里用假 HTTP 做双向验证：好样本必须过、坏样本必须报。
"""
import io
import json
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, BASE)
sys.path.insert(0, os.path.join(BASE, "tools"))

import smoke_check as sc  # noqa: E402


def fake_http_ok(url, timeout=6):
    return 200, "<html><head><title>金水谣助手门户 · 主功能入口</title></head></html>"


def fake_http_dead(url, timeout=6):
    raise ConnectionRefusedError("连不上")


def fake_http_500(url, timeout=6):
    return 500, "boom"


def test_homepage_green():
    item = sc.check_homepage(fake_http_ok)
    assert item["ok"] is True
    assert "门户" in item["detail"]


def test_homepage_red_when_dead():
    item = sc.check_homepage(fake_http_dead)
    assert item["ok"] is False
    assert item["fix"], "失败时必须告诉用户该做什么"


def test_domain_hubs_green():
    item = sc.check_domain_hubs(fake_http_ok)
    assert item["ok"] is True
    assert "彩票" in item["detail"] and "足球" in item["detail"]


def test_domain_hubs_red_on_500():
    def mixed(url, timeout=6):
        return (500, "x") if url.endswith("/fund") else (200, "ok")

    item = sc.check_domain_hubs(mixed)
    assert item["ok"] is False
    assert "基金" in item["detail"]


def test_today_report_runs_headless():
    item = sc.check_today_report()
    assert item["ok"] is True, item


def test_black_window_scan_is_green_now():
    item = sc.check_no_black_window()
    assert item["ok"] is True, item


def test_json_mode_shape(capsys, monkeypatch):
    """--json 输出必须结构化，供调度器判断。"""
    monkeypatch.setattr(sc, "run_all", lambda include_http=True: [
        {"name": "A", "ok": True, "detail": "d", "fix": ""},
        {"name": "B", "ok": False, "detail": "d", "fix": "f"},
    ])
    rc = sc.main(["--json"])
    out = capsys.readouterr().out
    data = json.loads(out)
    assert data["passed"] == 1 and data["total"] == 2
    assert rc == 1


def test_human_report_uses_plain_words(capsys, monkeypatch):
    """报告里不许出现「API/HTTP 500/Exception」这类词当主结论。"""
    monkeypatch.setattr(sc, "run_all", lambda include_http=True: [
        {"name": "网页首页能打开", "ok": False, "detail": "连不上",
         "fix": "双击「启动金水谣助手.bat」"},
    ])
    sc.main([])
    out = capsys.readouterr().out
    assert "你要做的" in out
    assert "启动金水谣助手" in out


def test_no_http_mode_skips_network(monkeypatch):
    monkeypatch.setattr(sc, "check_data_truth", lambda: {
        "name": "数据来源可核验", "ok": True, "detail": "stub", "fix": ""})
    items = sc.run_all(include_http=False)
    names = [i["name"] for i in items]
    assert "网页首页能打开" not in names
    assert all("fix" in i for i in items)
