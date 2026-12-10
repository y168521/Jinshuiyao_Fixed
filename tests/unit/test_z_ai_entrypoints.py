# -*- coding: utf-8 -*-
"""AI 开工入口一致性（JS-20261210-10）。

用户原话：「每个 AI 大模型接手金水谣模型，提示去先看文件或是其他吗？因为有的
AI 大模型也不会自己去看」。

根因：各家工具认的入口文件名不同（Claude Code→CLAUDE.md、Cursor→.cursorrules、
Copilot→.github/copilot-instructions.md、Aider→CONVENTIONS.md…），只写 AGENTS.md
等于对一半工具隐身。本测试钉死两件事：
  1. 真仓库里所有入口文件都在、且与 `AI开工令.md` 逐字一致；
  2. 一旦有人手改入口文件或改了真源忘记重新生成，检查必须报红（不许假绿）。
"""
import os
import sys

import pytest

BASE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, BASE)
sys.path.insert(0, os.path.join(BASE, "tools"))

import check_consistency  # noqa: E402
import gen_ai_entrypoints as g  # noqa: E402


def test_real_repo_entrypoints_in_sync():
    """真仓库：18 个入口文件必须都在，且与开工令一致。"""
    errs = check_consistency.check_ai_entrypoints()
    assert errs == [], "入口文件缺失或过期：\n" + "\n".join(errs)


def test_entrypoints_cover_major_tools():
    """覆盖主流工具的文件名——少一个就等于那家 AI 看不到规矩。"""
    files = {os.path.basename(p) for p in g.render_all()}
    for name in ("CLAUDE.md", "GEMINI.md", "QWEN.md", "CONVENTIONS.md",
                 ".cursorrules", ".windsurfrules", ".clinerules",
                 "copilot-instructions.md", "000-开工令.mdc"):
        assert name in files, "缺少 %s 入口，对应工具将读不到开工令" % name


def test_generated_content_contains_self_check():
    """入口文件本身必须带 3 道自检题——AI 只读这一个文件也要被问到。"""
    for path, text in g.render_all().items():
        assert "3 道自检题" in text or "3 道题" in text, path
        assert "七个域" in text, path


def test_source_change_changes_entrypoints(tmp_path, monkeypatch):
    """真源变了，生成物必须跟着变（否则就是写死了一份拷贝）。"""
    src = tmp_path / "AI开工令.md"
    src.write_text("# 标题\n\n旧内容\n", encoding="utf-8")
    monkeypatch.setattr(g, "SOURCE", str(src))
    before = g.render_all()

    src.write_text("# 标题\n\n新内容-标记ABC\n", encoding="utf-8")
    after = g.render_all()

    assert before != after
    assert any("新内容-标记ABC" in v for v in after.values())


def test_check_mode_red_on_tampered_file(tmp_path, monkeypatch):
    """变异验证：手改一个入口文件 → --check 必须返回 1，不许报绿。"""
    src = tmp_path / "AI开工令.md"
    src.write_text("# 标题\n\n正文\n", encoding="utf-8")
    monkeypatch.setattr(g, "SOURCE", str(src))
    monkeypatch.setattr(g, "BASE_DIR", str(tmp_path / "repo"))
    monkeypatch.setattr(g, "MODEL_ROOT", str(tmp_path / "model"))
    (tmp_path / "repo").mkdir()

    assert g.main([]) == 0, "初次生成应成功"
    assert g.main(["--check"]) == 0, "刚生成完应当是绿的"

    target = tmp_path / "repo" / "CLAUDE.md"
    target.write_text("被人手改过了\n", encoding="utf-8")
    assert g.main(["--check"]) == 1, "手改入口文件必须报红"


def test_check_mode_red_on_missing_file(tmp_path, monkeypatch):
    """变异验证：删掉一个入口文件 → --check 必须返回 1。"""
    src = tmp_path / "AI开工令.md"
    src.write_text("# 标题\n\n正文\n", encoding="utf-8")
    monkeypatch.setattr(g, "SOURCE", str(src))
    monkeypatch.setattr(g, "BASE_DIR", str(tmp_path / "repo"))
    monkeypatch.setattr(g, "MODEL_ROOT", str(tmp_path / "model"))
    (tmp_path / "repo").mkdir()
    g.main([])

    (tmp_path / "repo" / "GEMINI.md").unlink()
    assert g.main(["--check"]) == 1


def test_missing_source_is_not_silent(tmp_path, monkeypatch):
    """真源不存在时不许静默通过——返回 2 表示「查不了」。"""
    monkeypatch.setattr(g, "SOURCE", str(tmp_path / "不存在.md"))
    assert g.main(["--check"]) == 2


def test_ai_boot_brief_is_small(capsys):
    """接手包必须足够小：默认输出 ≤ 2KB，否则又变成「塞一堆东西给模型」。"""
    import ai_boot
    assert ai_boot.main([]) == 0
    out = capsys.readouterr().out
    assert len(out.encode("utf-8")) <= 2048, "接手包 %d 字节，太大了" % len(out.encode("utf-8"))
    assert "七域" in out
    assert "3 题" in out or "自检" in out


def test_ai_boot_warns_about_big_ledgers(capsys):
    """四本大账超 200KB 时必须提示「别通读」——这是省 token 的关键。"""
    import ai_boot
    ai_boot.main([])
    out = capsys.readouterr().out
    assert "别通读" in out
    assert "--js" in out


def test_ai_boot_js_lookup(capsys):
    """按编号检索能真的搜到四本账里的记录（替代通读）。"""
    import ai_boot
    rc = ai_boot.main(["--js", "JS-20261210-14"])
    out = capsys.readouterr().out
    assert rc == 0, out
    assert "JS-20261210-14" in out
