# -*- coding: utf-8 -*-
"""JS-20261215-23：commit-msg 闸测试（每条提交必须关联闭环 CR 或写 NO_CR=理由）。"""
import importlib.util
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "tools"))
_spec = importlib.util.spec_from_file_location(
    "check_commit_msg_ut", os.path.join(ROOT, "tools", "check_commit_msg.py"))
ccm = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ccm)


class _FakeCR(object):
    @staticmethod
    def check_review(rid):
        if rid == "CR-20261215-01":
            return True, []
        return False, ["未闭环/不合规"]


def _patch(monkeypatch):
    monkeypatch.delenv("SKIP_CR_GATE", raising=False)
    monkeypatch.setattr(ccm, "_collective", lambda: _FakeCR())


def test_missing_cr_is_rejected(monkeypatch):
    _patch(monkeypatch)
    ok, why = ccm.check_message("fix: 随便改改")
    assert ok is False
    assert "CR" in why


def test_valid_closed_cr_passes(monkeypatch):
    _patch(monkeypatch)
    ok, why = ccm.check_message("feat: 做完了 (JS-20261215-23 CR-20261215-01)")
    assert ok is True, why


def test_invalid_or_open_cr_is_rejected(monkeypatch):
    _patch(monkeypatch)
    ok, why = ccm.check_message("feat: xxx CR-20261215-99")
    assert ok is False
    assert "CR-20261215-99" in why


def test_no_cr_requires_reason(monkeypatch):
    _patch(monkeypatch)
    ok, _ = ccm.check_message("NO_CR=1")
    assert ok is False, "NO_CR=1 不算理由"
    ok2, why = ccm.check_message('chore: 错别字\n\nNO_CR="纯文档错别字，无需审议"')
    assert ok2 is True, why


def test_no_cr_mentioned_in_prose_does_not_bypass(monkeypatch):
    """自检发现的漏洞：正文里写"例外：NO_CR=理由"这句话本身不该被当成 NO_CR 声明。"""
    _patch(monkeypatch)
    msg = "fix: 随便改\n\n说明：如果琐碎改动可写 NO_CR=\"理由\" 放行。"
    ok, _ = ccm.check_message(msg)
    assert ok is False, "NO_CR 必须独占一行才算声明"


def test_autosync_commit_passes(monkeypatch):
    _patch(monkeypatch)
    ok, why = ccm.check_message("auto-sync: automatic sync 2026-12-15 13:23")
    assert ok is True, why


def test_skip_env_bypass(monkeypatch):
    _patch(monkeypatch)
    monkeypatch.setenv("SKIP_CR_GATE", "1")
    ok, _ = ccm.check_message("x")
    assert ok is True
