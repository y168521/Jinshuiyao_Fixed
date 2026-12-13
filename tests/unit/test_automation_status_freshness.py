# -*- coding: utf-8 -*-
"""首页自动化状态：自动同步"活着"必须按新鲜度判（JS-20261213-09）。

背景：旧判据 `sync_ok = 日志里出现过任何一行` → 12-12 21:24 之后自动同步彻底没跑，
`/api/automation-status` 仍返回 `auto_sync.ok: true`，首页照旧显示「正常」。
看门狗虽然补了停摆检查，但用户第一眼看的还是首页——两边口径必须一致。
"""
import datetime
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from server.handlers import static as h  # noqa: E402


class FakeHandler:
    def __init__(self):
        self.headers = {}

    def _send_json(self, payload, status=200):
        self.sent = payload


def _prepare(tmp_path, monkeypatch, log_text):
    base = tmp_path / "repo"
    log_dir = base / "金水谣数据" / "log"
    log_dir.mkdir(parents=True)
    (log_dir / "auto_sync.log").write_text(log_text, encoding="utf-8")
    monkeypatch.setattr(h, "BASE_DIR", str(base))
    return base


def _call():
    fh = FakeHandler()
    h.handle_automation_status(fh)
    return fh.sent


def test_stale_autosync_is_not_ok(tmp_path, monkeypatch):
    old = (datetime.datetime.now() - datetime.timedelta(hours=10)).strftime("%Y-%m-%d %H:%M:%S")
    _prepare(tmp_path, monkeypatch, "%s nothing staged, skip commit\n" % old)
    data = _call()
    assert data["auto_sync"]["ok"] is False, "停摆 10 小时不能还显示正常"
    assert data["auto_sync"]["stale_hours"] >= 9


def test_fresh_autosync_is_ok(tmp_path, monkeypatch):
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    _prepare(tmp_path, monkeypatch, "%s nothing staged, skip commit\n" % now)
    data = _call()
    assert data["auto_sync"]["ok"] is True
    assert data["auto_sync"]["stale_hours"] < 1


def test_no_log_at_all_is_not_ok(tmp_path, monkeypatch):
    _prepare(tmp_path, monkeypatch, "")
    data = _call()
    assert data["auto_sync"]["ok"] is False
    assert data["auto_sync"]["last_run"] is None


# --- 直接锁 _autosync_freshness 的语义（提取出来的单一判活点）------------------
def test_freshness_none_means_not_alive():
    assert h._autosync_freshness(None) == (False, None)


def test_freshness_old_is_not_alive():
    old = (datetime.datetime.now() - datetime.timedelta(hours=9)).isoformat()
    ok, hours = h._autosync_freshness(old)
    assert ok is False and hours >= 8


def test_freshness_recent_is_alive():
    now = datetime.datetime.now().isoformat()
    ok, hours = h._autosync_freshness(now)
    assert ok is True and hours < 1


def test_freshness_unparsable_keeps_old_semantics():
    """解析不出时间就按"有过活动=正常"，不因格式问题误报停摆。"""
    assert h._autosync_freshness("不是时间") == (True, None)
