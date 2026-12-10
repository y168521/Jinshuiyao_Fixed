# -*- coding: utf-8 -*-
"""把「AI 开工令」扩散成各 AI 工具能自动读到的入口文件（JS-20261210-10）。

用户原话：「每个 AI 大模型接手金水谣模型，提示去先看文件或是其他吗？因为有的
AI 大模型也不会自己去看」。

真相不是「AI 懒」，而是**各家工具认的文件名不一样**：
  - OpenAI Codex / opencode  → AGENTS.md
  - Claude Code              → CLAUDE.md
  - Gemini CLI               → GEMINI.md
  - Qwen Code                → QWEN.md
  - Cursor（旧）             → .cursorrules
  - Cursor（新）             → .cursor/rules/*.mdc（要 frontmatter）
  - Windsurf                 → .windsurfrules
  - Cline / Roo Code         → .clinerules
  - Aider                    → CONVENTIONS.md
  - GitHub Copilot           → .github/copilot-instructions.md

只写 AGENTS.md 的话，接 Claude Code 的 AI 从头到尾看不到任何规范——它不是不
想看，是那个文件名不在它的查找列表里。所以本脚本把同一份开工令铺到所有入口。

单一真源仍是 `AI开工令.md`（仓库根）。入口文件是生成物，**不要手改**：
`tools/check_ai_entrypoints.py` 会在一致性门禁里比对，手改或过期都会报红。

用法：
    python tools/gen_ai_entrypoints.py            # 生成/更新全部入口
    python tools/gen_ai_entrypoints.py --check    # 只检查不写（等同 check 工具）
"""
import argparse
import os
import sys

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODEL_ROOT = os.path.dirname(BASE_DIR)          # 上一级「模型」目录
SOURCE = os.path.join(BASE_DIR, "AI开工令.md")

MARKER = "<!-- 本文件由 tools/gen_ai_entrypoints.py 从 AI开工令.md 生成，不要手改 -->"

HEAD = """{marker}
# 开工前必读（自动生成的入口文件）

> 你正在读的是**转发件**。真源是 `AI开工令.md`，内容与下面完全一致。
> 读完请回答文末 3 道自检题——答不出就说明没读，请回去读 `AI协作交接中心.md`。
"""

TAIL = """

---

> 本文件由 `tools/gen_ai_entrypoints.py` 生成，与 `AI开工令.md` 逐字一致。
> 要改规矩请改真源，然后重跑：`E:\\Python314\\python.exe tools\\gen_ai_entrypoints.py`
"""

# Cursor 的 .mdc 必须带 frontmatter，否则规则不生效
CURSOR_MDC_HEAD = """---
description: 金水谣模型开工令（必须先读，含留痕/验证/七域口径）
alwaysApply: true
---
"""


def _read_source():
    with open(SOURCE, "r", encoding="utf-8") as f:
        return f.read()


def _body(src):
    """去掉真源自己的一级标题，避免入口文件里出现两个 H1。"""
    lines = src.splitlines()
    out = []
    skipped_h1 = False
    for ln in lines:
        if not skipped_h1 and ln.startswith("# "):
            skipped_h1 = True
            continue
        out.append(ln)
    return "\n".join(out).lstrip("\n")


def render_all():
    """返回 {绝对路径: 文件内容}。生成与检查共用这一份，避免两套逻辑漂移。"""
    src = _read_source()
    body = _body(src)
    core = HEAD.format(marker=MARKER) + "\n" + body + TAIL

    plain = {
        "CLAUDE.md": core,          # Claude Code
        "GEMINI.md": core,          # Gemini CLI
        "QWEN.md": core,            # Qwen Code
        "CONVENTIONS.md": core,     # Aider
        ".cursorrules": core,       # Cursor 旧版
        ".windsurfrules": core,     # Windsurf
        ".clinerules": core,        # Cline / Roo Code
        os.path.join(".github", "copilot-instructions.md"): core,   # Copilot
        os.path.join(".cursor", "rules", "000-开工令.mdc"):
            CURSOR_MDC_HEAD + core,  # Cursor 新版
    }

    out = {}
    for rel, text in plain.items():
        out[os.path.join(BASE_DIR, rel)] = text
        out[os.path.join(MODEL_ROOT, rel)] = text
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="生成各 AI 工具的开工入口文件")
    ap.add_argument("--check", action="store_true", help="只检查是否与真源一致")
    args = ap.parse_args(argv)

    if not os.path.isfile(SOURCE):
        print("[aie] FAIL 找不到真源: %s" % SOURCE)
        return 2

    files = render_all()
    stale, missing = [], []
    for path, text in sorted(files.items()):
        if not os.path.isfile(path):
            missing.append(path)
            continue
        try:
            with open(path, "r", encoding="utf-8") as f:
                if f.read() != text:
                    stale.append(path)
        except OSError:
            stale.append(path)

    if args.check:
        for p in missing:
            print("  AIENTRY: 入口文件缺失 %s" % p)
        for p in stale:
            print("  AIENTRY: 入口文件与开工令不一致 %s" % p)
        if missing or stale:
            print("[aie] FAIL %d 个缺失 / %d 个过期 → 运行 tools/gen_ai_entrypoints.py"
                  % (len(missing), len(stale)))
            return 1
        print("[aie] OK 全部 %d 个入口文件与开工令一致" % len(files))
        return 0

    wrote = 0
    for path, text in sorted(files.items()):
        if path in missing or path in stale:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
            wrote += 1
    print("[aie] 已生成/更新 %d 个入口文件（共 %d 个），真源 %s"
          % (wrote, len(files), os.path.basename(SOURCE)))
    for p in sorted(files):
        print("   %s" % p)
    return 0


if __name__ == "__main__":
    sys.exit(main())
