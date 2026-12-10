# -*- coding: utf-8 -*-
"""桌面通知不许弹黑窗（JS-20261210-13）。

事故：用户连续三次截图「管理员: …powershell.exe」空窗口，每次停留 5~10 秒后自己关。
前两次都去查计划任务（那三条确实没有可见窗口），方向错了。真凶在自己的代码里：
`utils/alert_hub.py` 和 `scripts/daily_fund_monitor.py` 发托盘通知时写
`creationflags=CREATE_NEW_CONSOLE`，本意是「别继承父进程控制台」，
实际效果是**新建一个可见控制台窗口**——每发一条通知就黑窗一闪。

本测试钉死：调用 popup 时的进程创建参数必须是 CREATE_NO_WINDOW，
并且全仓除了「故意摊日志」的启动器外，不许再出现 CREATE_NEW_CONSOLE。
"""
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, BASE)
sys.path.insert(0, os.path.join(BASE, "tools"))

import utils.alert_hub as hub  # noqa: E402
import check_recurring_pitfalls as pitfalls  # noqa: E402

CREATE_NO_WINDOW = 0x08000000
CREATE_NEW_CONSOLE = 0x00000010


def test_popup_uses_create_no_window(monkeypatch):
    captured = {}

    class FakePopen:
        def __init__(self, args, **kwargs):
            captured["args"] = args
            captured.update(kwargs)

    monkeypatch.setattr(hub.subprocess, "Popen", FakePopen)
    assert hub.popup("标题", "内容", 1000) is True

    flags = captured.get("creationflags")
    assert flags == CREATE_NO_WINDOW, "必须用 CREATE_NO_WINDOW，当前=%r" % flags
    assert not (flags & CREATE_NEW_CONSOLE), "CREATE_NEW_CONSOLE 会真的弹一个黑窗"
    args = captured["args"]
    assert "-WindowStyle" in args and "Hidden" in args, "还要显式要求隐藏窗口"


def test_no_console_popup_anywhere():
    """全仓静态扫描：除白名单外，任何 .py 都不许用 CREATE_NEW_CONSOLE。"""
    errs = pitfalls.check_no_hidden_console_popup(BASE)
    assert errs == [], "发现会弹黑窗的写法：\n" + "\n".join(errs)


def test_scanner_is_not_false_negative(tmp_path):
    """喂一个坏样本，扫描必须报红（防止检查本身假绿）。"""
    bad = tmp_path / "utils"
    bad.mkdir()
    (bad / "notifier.py").write_text(
        "import subprocess\n"
        "subprocess.Popen(['powershell'], creationflags=subprocess.CREATE_NEW_CONSOLE)\n",
        encoding="utf-8")
    errs = pitfalls.check_no_hidden_console_popup(str(tmp_path))
    assert errs, "扫描器没抓到明显的 CREATE_NEW_CONSOLE"


def test_scanner_allows_launcher(tmp_path):
    """启动器故意把服务器日志摊在窗口里，属于白名单，不能误报。"""
    p = tmp_path / "jinshuiyao-guide"
    p.mkdir()
    (p / "launcher.py").write_text(
        "import subprocess\nsubprocess.Popen(['python'], creationflags=subprocess.CREATE_NEW_CONSOLE)\n",
        encoding="utf-8")
    errs = pitfalls.check_no_hidden_console_popup(str(tmp_path))
    assert errs == [], "白名单文件被误报：%r" % errs


# ---------------- 弹窗总开关（JS-20261210-15） ----------------

def _isolate(tmp_path, monkeypatch):
    monkeypatch.setattr(hub, "LOG_DIR", str(tmp_path))
    monkeypatch.setattr(hub, "ALERT_LOG", str(tmp_path / "a.jsonl"))
    monkeypatch.setattr(hub, "STATE_FILE", str(tmp_path / "s.json"))
    monkeypatch.setattr(hub, "DIGEST_FILE", str(tmp_path / "d.json"))
    calls = []
    monkeypatch.setattr(hub, "popup", lambda t, m, timeout_ms=5000: (calls.append(t) or True))
    return calls


def test_popup_switch_off_still_logs(tmp_path, monkeypatch):
    """关了弹窗也要照常落盘——降噪不能制造盲区。"""
    calls = _isolate(tmp_path, monkeypatch)
    monkeypatch.setenv("JINSHUIYAO_ALERT_POPUP", "0")
    r = hub.alert("CRITICAL", "系统一致性", "检查挂了", "看日志")
    assert calls == [], "开关关了还弹窗"
    assert r["popped"] is False
    assert len(hub.recent()) == 1, "关了弹窗也必须落盘"


def test_popup_switch_on_works(tmp_path, monkeypatch):
    calls = _isolate(tmp_path, monkeypatch)
    monkeypatch.setenv("JINSHUIYAO_ALERT_POPUP", "1")
    r = hub.alert("CRITICAL", "自动同步", "推不上去", "")
    assert r["popped"] is True
    assert calls, "开关开着却没弹"


def test_inspect_all_defaults_to_silent():
    """巡检脚本必须默认不弹窗（否则每跑一次检查就弹一次）。"""
    import io
    src = io.open(os.path.join(BASE, "tools", "inspect_all.py"),
                  encoding="utf-8", errors="replace").read()
    assert 'JINSHUIYAO_ALERT_POPUP", "0"' in src, "巡检默认值不是 0，会继续弹窗"
