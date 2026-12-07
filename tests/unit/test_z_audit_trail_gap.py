"""JS-20261205-27：留痕缺口事后审计——坏提交必须查得出。

用户指出：外部大模型不受项目约束，不写留痕也无人管。
现有 pre-commit 检查只看暂存区，AI 不 commit / SKIP / --no-verify 就绕过。
本审计做事后兜底：改源码却没写留痕的提交，事后一定能查出来。
"""
import os
import shutil
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))
sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "tools"))

import audit_trail_gap as a  # noqa: E402

# JS-20261207-01：本机没有 git（不在 PATH）时，这些用例构造不出仓库，
# 原先是 4 条 FileNotFoundError 红——那是「环境缺失」，不是代码坏了。
# 缺环境应当 skip，门禁才能把红留给真缺陷。
GIT = shutil.which("git")
pytestmark = pytest.mark.skipif(
    GIT is None, reason="本机无 git，留痕缺口审计用例无法构造仓库")


def _git(cwd, *args):
    return subprocess.run([GIT] + list(args), cwd=cwd, capture_output=True,
                          text=True, encoding="utf-8", errors="replace")


def _init_repo(path):
    _git(path, "init", "-q", ".")
    _git(path, "config", "user.email", "t@t.c")
    _git(path, "config", "user.name", "t")


def test_detects_commit_without_trail(tmp_path, monkeypatch):
    """坏样本：只改 core/*.py、不碰留痕 → 必须报出来。"""
    repo = tmp_path
    _init_repo(repo)
    (repo / "core").mkdir()
    (repo / "core" / "a.py").write_text("x=1\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "改代码不写留痕")

    monkeypatch.setattr(a, "PROJECT_ROOT", str(repo))
    gaps = a.find_gaps(7)
    assert len(gaps) == 1, "应查出 1 个缺口，实际 %d" % len(gaps)
    assert gaps[0]["src_count"] >= 1


def test_passes_when_trail_written(tmp_path, monkeypatch):
    """好样本：改代码同时写交接中心 → 不算缺口。"""
    repo = tmp_path
    _init_repo(repo)
    (repo / "core").mkdir()
    (repo / "core" / "a.py").write_text("x=1\n", encoding="utf-8")
    (repo / "AI协作交接中心.md").write_text("# 交接\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "改代码并写留痕")

    monkeypatch.setattr(a, "PROJECT_ROOT", str(repo))
    assert a.find_gaps(7) == [], "有留痕却报缺口"


def test_data_only_commit_not_flagged(tmp_path, monkeypatch):
    """纯数据/日志改动不算缺口（避免噪声）。"""
    repo = tmp_path
    _init_repo(repo)
    d = repo / "金水谣数据" / "log"
    d.mkdir(parents=True)
    (d / "x.log").write_text("log\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "只改日志")

    monkeypatch.setattr(a, "PROJECT_ROOT", str(repo))
    assert a.find_gaps(7) == [], "纯日志被误报"


def test_trail_file_change_alone_not_a_gap(tmp_path, monkeypatch):
    """只改留痕文件本身（无源码）不算缺口。"""
    repo = tmp_path
    _init_repo(repo)
    (repo / "工作留痕总索引.md").write_text("# 索引\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "只登记留痕")

    monkeypatch.setattr(a, "PROJECT_ROOT", str(repo))
    assert a.find_gaps(7) == []


def test_needs_trail_judgement():
    """判定函数基本正确性。"""
    assert a._needs_trail("core/ai/ai_service.py") is True
    assert a._needs_trail("gui/main_window.py") is True
    assert a._needs_trail("金水谣数据/log/x.log") is False
    assert a._needs_trail("AI协作交接中心.md") is False  # 留痕文件自身
    assert a._needs_trail("tests/unit/xx.py") is False   # 测试不在需留痕前缀
