"""JS-20261205-27：留痕缺口事后审计——坏提交必须查得出。

用户指出：外部大模型不受项目约束，不写留痕也无人管。
现有 pre-commit 检查只看暂存区，AI 不 commit / SKIP / --no-verify 就绕过。
本审计做事后兜底：改源码却没写留痕的提交，事后一定能查出来。
"""
import os
import shutil
import subprocess
import sys
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))
sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "tools"))

import audit_trail_gap as a  # noqa: E402

# JS-20261207-01：本机 git 不在 PATH 时构造不出仓库。
# JS-20261210-04：改为走工具自己的定位逻辑（本机 git 在 E:\下载\Git\bin），
# 否则这 4 条真用例永远 skip —— 检查看着有，其实一次都没跑。
GIT = a.find_git()
pytestmark = pytest.mark.skipif(
    GIT is None, reason="本机找不到 git，留痕缺口审计用例无法构造仓库")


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


# ── JS-20261210-04：查不了 ≠ 没问题 / 改了没提交也要查 ──────────────────────

def test_cannot_check_must_not_report_clean(monkeypatch):
    """git 不可用时必须抛异常，绝不能返回 [] 冒充「没有缺口」。

    这就是「每个 AI 都不留痕却没人管」的根因：本机 git 不在 PATH，
    原实现把 FileNotFoundError 吞成空串 → 0 条提交 → 打印「未发现留痕缺口」。
    """
    monkeypatch.setattr(a, "find_git", lambda: None)
    with pytest.raises(a.GitUnavailable):
        a.find_gaps(7)
    with pytest.raises(a.GitUnavailable):
        a.find_dirty_gaps()


def _write_today_trail(repo):
    """在三件套里写一条今天的登记。"""
    from datetime import date
    d = date.today()
    txt = "登记 %s  JS-%s-01\n" % (d.strftime("%Y-%m-%d"), d.strftime("%Y%m%d"))
    for rel in a.TRAIL_PATHS.values():
        p = repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(txt, encoding="utf-8")


def test_dirty_change_without_trail_detected(tmp_path, monkeypatch):
    """改了源码但没提交、也没留痕 —— 必须查出来（外部 AI 最常见的做法）。"""
    repo = tmp_path
    _init_repo(repo)
    (repo / "core").mkdir()
    (repo / "core" / "a.py").write_text("x=1\n", encoding="utf-8")

    monkeypatch.setattr(a, "PROJECT_ROOT", str(repo))
    r = a.find_dirty_gaps()
    assert r is not None, "改了没提交又没留痕，却被当成干净"
    assert "core/a.py" in r["files"]
    assert r["missing"], "应指出缺哪几件"


def test_dirty_change_with_today_trail_ok(tmp_path, monkeypatch):
    """改了没提交，但当天三件套都写了 → 不算缺口。"""
    repo = tmp_path
    _init_repo(repo)
    (repo / "core").mkdir()
    (repo / "core" / "a.py").write_text("x=1\n", encoding="utf-8")
    _write_today_trail(repo)

    monkeypatch.setattr(a, "PROJECT_ROOT", str(repo))
    assert a.find_dirty_gaps() is None


def test_dirty_ignores_data_files(tmp_path, monkeypatch):
    """纯数据/日志改动不该被当成需要留痕。"""
    repo = tmp_path
    _init_repo(repo)
    d = repo / "金水谣数据"
    d.mkdir()
    (d / "x.json").write_text("{}", encoding="utf-8")

    monkeypatch.setattr(a, "PROJECT_ROOT", str(repo))
    assert a.find_dirty_gaps() is None


def test_dirty_flags_stale_trail(tmp_path, monkeypatch):
    """有今天的日期，但留痕文件比改动还旧 → 旧登记冒充新留痕。"""
    repo = tmp_path
    _init_repo(repo)
    _write_today_trail(repo)
    old = time.time() - 3600
    for rel in a.TRAIL_PATHS.values():
        os.utime(str(repo / rel), (old, old))
    (repo / "core").mkdir()
    (repo / "core" / "a.py").write_text("x=1\n", encoding="utf-8")

    monkeypatch.setattr(a, "PROJECT_ROOT", str(repo))
    r = a.find_dirty_gaps()
    assert r is not None
    assert any("旧登记" in m for m in r["missing"]), r


def test_clean_repo_reports_none(tmp_path, monkeypatch):
    """提交干净、工作区干净 → None（不误报）。"""
    repo = tmp_path
    _init_repo(repo)
    (repo / "core").mkdir()
    (repo / "core" / "a.py").write_text("x=1\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "init")

    monkeypatch.setattr(a, "PROJECT_ROOT", str(repo))
    assert a.find_dirty_gaps() is None
