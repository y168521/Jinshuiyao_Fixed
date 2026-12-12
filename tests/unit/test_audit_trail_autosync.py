# -*- coding: utf-8 -*-
"""留痕缺口审计：auto-sync 机器提交按「同日有留痕」判（JS-20261213-05）。

背景：12-09~12-12 报了 4 条缺口，全是 `auto-sync:` 提交；当天其实都有 JS 登记，
只是留痕三件套在另一次提交里。机器提交严格按"同提交"判 → 天天喊狼来了。
人工提交仍按"同提交"判，真缺口一条不漏。
"""
import importlib.util
import os

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
P = os.path.join(ROOT, "tools", "audit_trail_gap.py")


def _load():
    spec = importlib.util.spec_from_file_location("audit_trail_gap_under_test", P)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _setup(tmp_path, monkeypatch, day_text, js_id="JS-20261213-01",
           commit_date="2026-12-13 09:23:45 +0800"):
    mod = _load()
    (tmp_path / "AI协作交接中心.md").write_text(
        "| W98 | 某件事 %s | opencode | 已完成 | ... | %s |\n" % (day_text, js_id),
        encoding="utf-8")
    monkeypatch.setattr(mod, "PROJECT_ROOT", str(tmp_path))
    monkeypatch.setattr(mod, "TRAIL_PATHS", {"交接中心": "AI协作交接中心.md"})
    return mod


def test_autosync_same_day_trail_is_not_a_gap(tmp_path, monkeypatch):
    mod = _setup(tmp_path, monkeypatch, "2026-12-13")
    monkeypatch.setattr(mod, "collect_commits", lambda days=7: [
        ("abc12345", "2026-12-13 09:23:45 +0800",
         "auto-sync: automatic sync 2026-12-13", ["tools/paper_test.py"])])
    assert mod.find_gaps() == []


def test_autosync_without_trail_still_reported(tmp_path, monkeypatch):
    # 当天没有任何登记：日期字面与 JS 编号都指向 12-10
    mod = _setup(tmp_path, monkeypatch, "2026-12-10", js_id="JS-20261210-05")
    monkeypatch.setattr(mod, "collect_commits", lambda days=7: [
        ("abc12345", "2026-12-13 09:23:45 +0800",
         "auto-sync: automatic sync 2026-12-13", ["tools/paper_test.py"])])
    gaps = mod.find_gaps()
    assert len(gaps) == 1


def test_manual_commit_same_day_trail_also_covers(tmp_path, monkeypatch):
    """手工提交拆成两次（代码一次、文档一次）时，当天有登记即算覆盖。"""
    mod = _setup(tmp_path, monkeypatch, "2026-12-13")
    monkeypatch.setattr(mod, "collect_commits", lambda days=7: [
        ("def67890", "2026-12-13 10:00:00 +0800",
         "fix(lottery): 改了出号逻辑", ["tools/paper_test.py"])])
    assert mod.find_gaps() == []


def test_manual_commit_without_any_trail_is_gap(tmp_path, monkeypatch):
    """真缺口：改了代码，当天完全没有任何登记。"""
    mod = _setup(tmp_path, monkeypatch, "2026-12-10", js_id="JS-20261210-05")
    monkeypatch.setattr(mod, "collect_commits", lambda days=7: [
        ("def67890", "2026-12-13 10:00:00 +0800",
         "fix(lottery): 改了出号逻辑", ["tools/paper_test.py"])])
    gaps = mod.find_gaps()
    assert len(gaps) == 1


def test_day_variants_recognized():
    mod = _load()
    import tempfile
    d = tempfile.mkdtemp()
    try:
        with open(os.path.join(d, "x.md"), "w", encoding="utf-8") as f:
            f.write("2026/12/13 干了活\n")
        old_root, old_paths = mod.PROJECT_ROOT, mod.TRAIL_PATHS
        mod.PROJECT_ROOT = d
        mod.TRAIL_PATHS = {"交接中心": "x.md"}
        try:
            assert mod._day_has_trail("2026-12-13") is True
            assert mod._day_has_trail("2026-12-12") is False
        finally:
            mod.PROJECT_ROOT, mod.TRAIL_PATHS = old_root, old_paths
    finally:
        import shutil
        shutil.rmtree(d, ignore_errors=True)
