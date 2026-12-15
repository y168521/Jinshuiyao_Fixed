# -*- coding: utf-8 -*-
"""JS-20261215-19：第 9 步"集思广益固化检查"补真：写在台账上才算，写个编号不算。

原来（JS-20261205-31 时代）的判定太松：
  - 只要暂存里出现 docs/调研台账.md 就放行（改一个空格也算更新）；
  - RES_ID 环境变量给了就放行，不查台账里有没有这条、有没有内容；
  - audit() 的 load_ledger 只收 JS- 编号，拿 RES 编号去比对永远 False（第 9 步审计假绿）。
本文件钉住修好的行为。
"""
import importlib.util
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "tools"))
_spec = importlib.util.spec_from_file_location(
    "check_research_trail_ut", os.path.join(ROOT, "tools", "check_research_trail.py"))
crt = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(crt)

GOOD_ROW = ("| RES-20261215-99 | 12-15 | 测试问题 | **实证**：跑了 foo 得到 3 条反例 | "
            "结论：按实测改，不按拍脑袋 | JS-20261215-99 |")


def _patch_staged(monkeypatch, new_files, all_files, ledger_added):
    monkeypatch.setattr(crt, "staged_new_files", lambda: new_files)
    monkeypatch.setattr(crt, "staged_all_files", lambda: all_files)
    monkeypatch.setattr(crt, "_staged_ledger_added_res", lambda: ledger_added)
    monkeypatch.delenv("RES_ID", raising=False)
    monkeypatch.delenv("NO_RESEARCH", raising=False)


def test_staged_ledger_touch_without_new_res_row_rejected(monkeypatch):
    """只碰了台账文件、没新增 RES 行 → 不放行（旧逻辑会放行）。"""
    _patch_staged(monkeypatch, ["tools/foo.py"], ["tools/foo.py", "docs/调研台账.md"], [])
    ok, why = crt.check_staged()
    assert ok is False, why


def test_staged_ledger_with_new_res_row_passes(monkeypatch):
    _patch_staged(monkeypatch, ["tools/foo.py"], ["tools/foo.py", "docs/调研台账.md"],
                  ["RES-20261215-99"])
    ok, why = crt.check_staged()
    assert ok is True, why
    assert "RES-20261215-99" in why


def test_res_id_env_must_exist_in_ledger(monkeypatch, tmp_path):
    ledger = tmp_path / "调研台账.md"
    ledger.write_text("| 编号 | 日期 |\n|---|---|\n" + GOOD_ROW + "\n", encoding="utf-8")
    monkeypatch.setattr(crt, "LEDGER", str(ledger))
    _patch_staged(monkeypatch, ["tools/foo.py"], ["tools/foo.py"], [])
    monkeypatch.setenv("RES_ID", "RES-99999999-99")
    ok, why = crt.check_staged()
    assert ok is False
    assert "不在调研台账里" in why


def test_res_id_env_with_real_ledger_row_passes(monkeypatch, tmp_path):
    ledger = tmp_path / "调研台账.md"
    ledger.write_text(GOOD_ROW + "\n", encoding="utf-8")
    monkeypatch.setattr(crt, "LEDGER", str(ledger))
    _patch_staged(monkeypatch, ["tools/foo.py"], ["tools/foo.py"], [])
    monkeypatch.setenv("RES_ID", "RES-20261215-99")
    ok, why = crt.check_staged()
    assert ok is True, why


def test_placeholder_ledger_row_rejected(monkeypatch, tmp_path):
    """台账行写着"待补"→ 有编号没内容，照样不算。"""
    bad = "| RES-20261215-98 | 12-15 | 问题 | 待补 | 待补 | JS-1 |"
    ledger = tmp_path / "调研台账.md"
    ledger.write_text(bad + "\n", encoding="utf-8")
    assert crt._res_row_ok(bad) is False
    monkeypatch.setattr(crt, "LEDGER", str(ledger))
    _patch_staged(monkeypatch, ["tools/foo.py"], ["tools/foo.py"], [])
    monkeypatch.setenv("RES_ID", "RES-20261215-98")
    ok, _why = crt.check_staged()
    assert ok is False


def test_load_ledger_collects_res_and_js(tmp_path):
    """audit() 拿 RES 编号来比 'in used'——旧 load_ledger 只收 JS，永远 False。"""
    p = tmp_path / "调研台账.md"
    p.write_text(GOOD_ROW + " 关联 JS-20261215-88\n", encoding="utf-8")
    used = crt.load_ledger(str(p))
    assert "RES-20261215-99" in used
    assert "JS-20261215-88" in used


def test_git_exe_used_for_audit(monkeypatch):
    """_git 必须优先用 git_exe 定位的完整路径（PATH 里没 git 时 audit 不该全空）。"""
    calls = {}

    def fake_run(cmd, **kw):
        calls["cmd"] = cmd

        class R:
            stdout = "ok\n"
        return R()

    monkeypatch.setattr(crt, "_git_exe", lambda: r"E:\下载\Git\bin\git.exe")
    monkeypatch.setattr(crt.subprocess, "run", fake_run)
    out = crt._git(["log", "-1"])
    assert out.strip() == "ok"
    assert calls["cmd"][0] == r"E:\下载\Git\bin\git.exe"


def test_no_research_one_is_rejected(monkeypatch):
    """JS-20261215-20：NO_RESEARCH=1 一句话绕过去的日子结束——必须写理由。"""
    _patch_staged(monkeypatch, ["tools/foo.py"], ["tools/foo.py"], [])
    monkeypatch.setenv("NO_RESEARCH", "1")
    ok, why = crt.check_staged()
    assert ok is False
    assert "不算理由" in why


def test_no_research_with_real_reason_passes(monkeypatch):
    _patch_staged(monkeypatch, ["tools/foo.py"], ["tools/foo.py"], [])
    monkeypatch.setenv("NO_RESEARCH", "内部检查脚本，无需外部资料")
    ok, why = crt.check_staged()
    assert ok is True, why


def test_audit_reads_res_id_from_commit_body(monkeypatch):
    """JS-20261215-22：RES_ID 写在提交信息正文（%b）也算——只搜首行 %s 会误报 234a659。"""
    monkeypatch.setattr(crt, "collect_commits", lambda days=7: [
        ("234a659b", "2026-12-15", "feat: 集思广益环节机制设计文档",
         ["docs/集思广益环节_机制设计.md"])])
    monkeypatch.setattr(crt, "_git",
                        lambda args: "feat: x\n\nRES_ID=RES-20261215-08"
                        if "--pretty=format:%B" in " ".join(args) else "")
    monkeypatch.setattr(crt, "load_ledger", lambda path=None: {"RES-20261215-08"})
    assert crt.audit(days=7) == []


def test_audit_still_flags_when_no_res_anywhere(monkeypatch):
    monkeypatch.setattr(crt, "collect_commits", lambda days=7: [
        ("deadbeef", "2026-12-15", "feat: 新增方案文档", ["docs/某机制设计.md"])])
    monkeypatch.setattr(crt, "_git", lambda args: "feat: 新增方案文档")
    monkeypatch.setattr(crt, "load_ledger", lambda path=None: set())
    probs = crt.audit(days=7)
    assert len(probs) == 1 and probs[0]["sha"] == "deadbeef"
