# -*- coding: utf-8 -*-
"""数据真实性分级回归：回测素材过期不拉低总状态，但必须照常报出来（JS-20261213-09）。

背景：`jinshuiyao/data/matches_real.csv` 历史赛果只作**回测素材**，官方赛果接口
（webapi.sporttery.cn 开奖页）对本机 403，无法自动补录。旧口径把这个 warn 算进
足球子系统状态 → 整条数据链每天 12 次判 degraded，自动同步日志里刷了整整一个月
"data truth: degraded"，真正的数据问题从此淹没。

锁住的语义（双向）：
  1. 回测素材 warn → 子系统仍 pass、notes 有提示、action 仍在（不隐瞒）
  2. 回测素材 fail（180 天以上）→ 仍然 fail（烂到不可用不许放过）
  3. 实时数据 warn → 必须 degraded（没有把真告警一起干掉）
"""
import csv
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core.infra import data_truth_guard as g  # noqa: E402

HEADER = ["match_id", "home", "away", "league", "match_time", "result",
          "score", "collected_at", "source"]


def _make_dir(tmp_path, days_ago):
    jdir = tmp_path / "jinshuiyao"
    (jdir / "data").mkdir(parents=True)
    real_json = tmp_path / "金水谣数据" / "football_matches.json"
    real_json.parent.mkdir(parents=True, exist_ok=True)
    real_json.write_text("{}", encoding="utf-8")
    date = g.datetime.now() - g.timedelta(days=days_ago)
    with open(jdir / "data" / "matches_real.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=HEADER)
        w.writeheader()
        w.writerow({"match_id": "REAL_1", "home": "主", "away": "客", "league": "英超",
                    "match_time": date.strftime("%Y-%m-%d"), "result": "主胜",
                    "score": "1-0", "collected_at": "2026-09-20", "source": "测试"})
    return jdir


def _neutral_live(monkeypatch, hardcoded_status="pass"):
    monkeypatch.setattr(g, "_dtg_check_real_json",
                        lambda p, t: ("pass", g.SOURCE_REAL_API, "26场真实赛事", None))
    monkeypatch.setattr(g, "_dtg_check_real_odds", lambda p: ("pass", "赔率正常", None))
    monkeypatch.setattr(g, "_dtg_check_hardcoded_football",
                        lambda p: (hardcoded_status, "兜底检测", None))
    monkeypatch.setattr(g, "_dtg_count_real_json", lambda p: 26)


def _hist(check):
    return [c for c in check["checks"] if c["name"] == "历史赛果新鲜度"][0]


def test_backtest_warn_does_not_degrade_but_is_reported(tmp_path, monkeypatch):
    jdir = _make_dir(tmp_path, days_ago=100)
    _neutral_live(monkeypatch)
    res = g._dtg_check_football(str(jdir))
    assert res["status"] == "pass", "回测素材过期不该把足球子系统拖成 warn"
    assert _hist(res)["status"] == "warn", "明细里必须仍然显示过期"
    assert _hist(res)["impact"] == "backtest"
    assert _hist(res)["action"], "必须保留处置动作（不隐瞒）"
    assert res["notes"] and "历史赛果" in res["notes"][0]


def test_backtest_fail_still_fails(tmp_path, monkeypatch):
    jdir = _make_dir(tmp_path, days_ago=g.MATCH_STALE_FAIL_DAYS + 10)
    _neutral_live(monkeypatch)
    res = g._dtg_check_football(str(jdir))
    assert _hist(res)["status"] == "fail"
    assert res["status"] == "fail", "素材烂到不可用必须仍然判红"


def test_live_warn_still_degrades(tmp_path, monkeypatch):
    jdir = _make_dir(tmp_path, days_ago=0)  # 回测素材新鲜
    _neutral_live(monkeypatch, hardcoded_status="warn")
    res = g._dtg_check_football(str(jdir))
    assert res["status"] == "warn", "实时数据出问题必须照旧降级"


def test_overall_healthy_with_only_backtest_notes(monkeypatch, tmp_path):
    jdir = str(_make_dir(tmp_path, days_ago=100))
    monkeypatch.setattr(g, "_dtg_check_stock", lambda d: {"status": "pass", "checks": []})
    monkeypatch.setattr(g, "_dtg_check_lottery", lambda d: {"status": "pass", "checks": []})
    monkeypatch.setattr(g, "_dtg_check_fund", lambda d: {"status": "pass", "checks": []})
    _neutral_live(monkeypatch)
    monkeypatch.setattr(g, "log_event", None, raising=False)  # 不写审计日志
    try:
        report = g._dtg_run_full_check(jdir)
    except Exception:
        # audit_log 写盘分支失败不影响主流程；真失败说明聚合逻辑有问题
        raise
    assert report["overall"] == "healthy"
    assert report["backtest_notes"], "总状态健康时也必须把回测素材提示带上"
    assert report["action_required"], "处置动作不能因为状态健康就丢掉"
