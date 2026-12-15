# -*- coding: utf-8 -*-
"""JS-20261205-33：提交前两道新闸，必须"读不到就拦"，不能静默放行。

## 为什么加这一组（用户原话）

「你新增的管外部大模型的好像没有起到任何作用，你就是最活生生的例子」

上一轮已经把"提示"升级成"阻断"，并做了 5 种真实提交验证（拦得住/放得开）。
但还有一个更深的静默失效点：

    pitfall_matcher / check_research_trail 读 git 暂存区时，
    用的是 `except Exception: return []`，命令失败/超时就当成"本次没改动"→ 放行。

这不是理论风险：钩子注释 v4 明确记过真实事故——
「git 不在 hook 继承的 PATH 上」，非交互瘦 sh 里 git 调用会失败。
真出事时，第 8、9 步会一起静默失效，又变成"看起来有闸、其实没有"。

**安全口径：读不到暂存区 = 无法判断 = 阻断（fail-closed）**，并给出可排查的原因。
另外本文件还把两件"看起来测了其实没测到"的缺口补齐：
  · 只测了 match_content 能识别 P0，没测 main() 真的返回 1
  · 只测了"无暂存时 PIT_OK 放行"，没测"真命中 P0 时 PIT_OK 放行"
以及把"文档还在说 退出码恒为 0"做成静态闸门，防文档继续骗下一个 AI。
"""
import os
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

import pitfall_matcher as pm  # noqa: E402
import check_research_trail as crt  # noqa: E402


class _GitOK:
    """git 成功，但暂存区是空的（正常空提交，不该被误拦）。"""
    returncode = 0
    stdout = ""
    stderr = ""


class _GitBroken:
    """git 执行了但失败（如不在 PATH / 不是仓库 / 超时返回非 0）。"""
    returncode = 128
    stdout = ""
    stderr = "fatal: not a git repository"


def _fake_subprocess(result=None, boom=False):
    def run(*args, **kwargs):
        if boom:
            raise OSError("git 不在 PATH")
        return result if result is not None else _GitOK()
    return types.SimpleNamespace(run=run)


def _argv(monkeypatch, argv):
    old = sys.argv
    sys.argv = argv
    # 用完还原，避免污染后续用例
    monkeypatch.setattr(sys, "argv", argv)
    return old


# ── 先红：读不到暂存区必须阻断，不能静默放行 ──────────────────

def test_pitfall_blocks_when_git_command_fails(monkeypatch):
    """git 返回非 0 → pitfall_matcher.main() 必须返回 1（阻断）。"""
    monkeypatch.delenv("PIT_OK", raising=False)
    monkeypatch.setattr(pm, "subprocess", _fake_subprocess(_GitBroken()))
    monkeypatch.setattr(sys, "argv", ["pitfall_matcher.py", "--staged", "--quiet"])
    assert pm.main() == 1, "读不到暂存区却放行了（静默失效）"


def test_pitfall_blocks_when_git_raises(monkeypatch):
    """git 调用直接抛异常 → 同样必须阻断。"""
    monkeypatch.delenv("PIT_OK", raising=False)
    monkeypatch.setattr(pm, "subprocess", _fake_subprocess(boom=True))
    monkeypatch.setattr(sys, "argv", ["pitfall_matcher.py", "--staged", "--quiet"])
    assert pm.main() == 1


def test_research_blocks_when_git_fails(monkeypatch):
    """git 读不到 → check_research_trail.main() 必须返回 1（阻断）。"""
    monkeypatch.delenv("NO_RESEARCH", raising=False)
    monkeypatch.delenv("RES_ID", raising=False)
    monkeypatch.setattr(crt, "subprocess", _fake_subprocess(_GitBroken()))
    monkeypatch.setattr(sys, "argv", ["check_research_trail.py", "--staged"])
    assert crt.main() == 1, "读不到暂存区却放行了（静默失效）"


def test_research_blocks_when_git_raises(monkeypatch):
    monkeypatch.delenv("NO_RESEARCH", raising=False)
    monkeypatch.delenv("RES_ID", raising=False)
    monkeypatch.setattr(crt, "subprocess", _fake_subprocess(boom=True))
    monkeypatch.setattr(sys, "argv", ["check_research_trail.py", "--staged"])
    assert crt.main() == 1


# ── 防误伤：git 正常但暂存为空，不该被拦 ──────────────────────

def test_pitfall_allows_empty_stage(monkeypatch):
    monkeypatch.delenv("PIT_OK", raising=False)
    monkeypatch.setattr(pm, "subprocess", _fake_subprocess(_GitOK()))
    monkeypatch.setattr(sys, "argv", ["pitfall_matcher.py", "--staged", "--quiet"])
    assert pm.main() == 0


def test_research_allows_empty_stage(monkeypatch):
    monkeypatch.setattr(crt, "subprocess", _fake_subprocess(_GitOK()))
    monkeypatch.setattr(sys, "argv", ["check_research_trail.py", "--staged"])
    assert crt.main() == 0


# ── 补缺口：main() 层的真阻断 / 真放行（不只是识别 P0）────────

def _staged_p0(monkeypatch):
    monkeypatch.setattr(pm, "staged_files", lambda: ["core/new.py"])
    monkeypatch.setattr(pm, "staged_added_lines", lambda: {
        "core/new.py": ["try:", "    x=1", "except Exception:", "    pass"]})


def test_pitfall_main_returns_1_on_p0_content(monkeypatch):
    """识别到 P0 ≠ 拦住了。必须断言 main() 真的返回 1。"""
    monkeypatch.delenv("PIT_OK", raising=False)
    _staged_p0(monkeypatch)
    monkeypatch.setattr(sys, "argv", ["pitfall_matcher.py", "--staged", "--quiet"])
    assert pm.main() == 1


def test_pitfall_main_pit_ok_really_allows_p0(monkeypatch):
    """真命中 P0 时，PIT_OK=1 必须能放行（旧测试只测了无暂存的空放行）。"""
    monkeypatch.setenv("PIT_OK", "1")
    _staged_p0(monkeypatch)
    monkeypatch.setattr(sys, "argv", ["pitfall_matcher.py", "--staged", "--quiet"])
    assert pm.main() == 0


# ── 静态闸门：文档不许再宣称"只提示不阻断" ────────────────────

def test_pitfall_doc_matches_real_behavior():
    """文件头若还写着'退出码恒为 0'，下一个 AI 会被骗（本轮真发生过）。"""
    src = open(pm.__file__, encoding="utf-8").read()
    assert "退出码恒为 0" not in src, "文档还在说'退出码恒为 0'，与 P0 阻断矛盾"
    assert "**只提示，不阻断提交**" not in src, "文档还在说'只提示不阻断'"


def test_hook_hints_match_real_staged_check():
    """钩子补救提示必须给"环境变量"方式，不能让人往提交信息里写。

    钩子在 commit 之前跑，**读不到本次提交信息**（这个坑本场踩过）。
    旧提示写"提交信息带 RES-编号 / 提交信息写 no-research"，照做仍会被拦，
    用户会以为机制坏了。真实检查看的是：本次暂存是否含调研台账、
    或环境变量 RES_ID / NO_RESEARCH。
    """
    hook_path = os.path.join(ROOT, "tools", "pre-commit-hook-wrapper.sh")
    hook = open(hook_path, encoding="utf-8").read()
    # JS-20261215-15：第9步文案从 "9/9" 改为 "9/10"（新增证据链闸），
    # 兼容两种写法，避免测试因文案调整而脆断。
    pos = hook.find("9/10 集思广益")
    if pos < 0:
        pos = hook.find("9/9 集思广益")
    seg = hook[pos:] if pos >= 0 else ""
    assert seg, "找不到第 9 步（集思广益检查）"
    assert "RES_ID=" in seg, "没给出 RES_ID 环境变量的正确做法"
    # JS-20261215-20：NO_RESEARCH=1 不再放行（必须写理由），提示文案已改成带理由的形式
    assert "NO_RESEARCH=" in seg, "没给出 NO_RESEARCH 环境变量的正确做法"
    assert "NO_RESEARCH=1" not in seg, "提示还在教人写 NO_RESEARCH=1（现在会被拒：必须写理由）"
    assert "提交信息带 RES-YYYYMMDD-NN" not in seg, "提示让人写进提交信息，钩子读不到"
    assert "提交信息写 no-research" not in seg, "提示让人写进提交信息，钩子读不到"
