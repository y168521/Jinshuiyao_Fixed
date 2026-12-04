#!/usr/bin/env python3
"""
留痕文件安全追加器 —— 解决多 AI 并发写留痕时相互覆盖的问题。

用法：
    py -3 tools/safe_append.py --file "工作留痕总索引.md" --content "要追加的内容"
    py -3 tools/safe_append.py --file "经验收集箱.md" --content-file "temp_entry.md"

逻辑：
1. 先 git pull --rebase 拉取最新（如果失败则跳过，提示用户）
2. 追加内容到文件末尾
3. 校验内容确实写入成功

约定（写在 AGENTS.md 铁律0）：
- 留痕三件套（交接中心/总索引/经验箱）**只追加不修改已有行**
- 追加前先跑本脚本拉取最新，减少覆盖风险
- 如果两个 AI 同时追加，后追加的内容在文件更后面，不会覆盖前者
"""
from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def run_git(args: list[str]) -> tuple[int, str, str]:
    """运行 git 命令，返回 (exit_code, stdout, stderr)。"""
    try:
        r = subprocess.run(
            ["git"] + args,
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="ignore",
            timeout=30,
        )
        return r.returncode, r.stdout, r.stderr
    except Exception as e:
        return -1, "", str(e)


def pull_latest() -> bool:
    """尝试 git pull --rebase 拉取最新。成功返回 True。"""
    # 先检查是否有远程
    code, out, err = run_git(["remote", "-v"])
    if code != 0 or not out.strip():
        print("[safe_append] 无远程仓库，跳过 pull", file=sys.stderr)
        return False

    code, out, err = run_git(["pull", "--rebase", "--no-edit"])
    if code == 0:
        print("[safe_append] git pull --rebase 成功")
        return True
    else:
        print(f"[safe_append] git pull 失败（可能有本地冲突），跳过拉取: {err.strip()[:200]}", file=sys.stderr)
        return False


def append_to_file(file_path: Path, content: str, expected_mtime: float | None = None) -> bool:
    """追加内容到文件末尾，返回是否成功。

    修复（JS-20260924-20）：原实现是 read-modify-write（先 read_text 再 write_text），
    两个 AI 并发执行时后者会覆盖前者。改为真正的追加模式 open(..., "a")，
    OS 层面保证追加写入的原子性（同进程内单次 write 不会被同文件其他 write 打断）。

    修复（JS-20260924-22）：新增 expected_mtime 参数。若传入，则在真正追加前检查
    文件当前 mtime 是否与 expected_mtime 一致；不一致说明 pull 后文件被其他 AI
    修改，返回 False 让调用方重新 pull 重试，避免基于过时版本追加。
    """
    try:
        # 并发冲突检测：mtime 不一致说明文件被其他 AI 修改
        if expected_mtime is not None:
            actual_mtime = get_mtime(file_path)
            if actual_mtime != expected_mtime:
                print("[safe_append] 文件在 pull 后被其他 AI 修改（mtime 不一致），需要重新拉取", file=sys.stderr)
                return False

        # 确保文件存在
        if not file_path.exists():
            file_path.write_text("", encoding="utf-8")
        # 检查末尾是否已有换行（只读最后 1 字节，避免读全文件）
        # 空文件不需要补换行；非空文件且末尾无换行时才补
        needs_newline = False
        try:
            size = file_path.stat().st_size
            if size > 0:
                with open(file_path, "rb") as f:
                    f.seek(-1, 2)  # 跳到最后一个字节
                    last = f.read(1)
                    needs_newline = last != b"\n"
        except OSError:
            needs_newline = False
        # 真正追加："a" 模式下 OS 保证写入原子性
        with open(file_path, "a", encoding="utf-8") as f:
            if needs_newline:
                f.write("\n")
            f.write(content)
        return True
    except Exception as e:
        print(f"[safe_append] 写入失败: {e}", file=sys.stderr)
        return False


def verify_write(file_path: Path, content: str) -> bool:
    """校验内容确实写入了文件。"""
    if not file_path.exists():
        return False
    written = file_path.read_text(encoding="utf-8", errors="ignore")
    # 取 content 的前 50 字符作为校验指纹
    fingerprint = content.strip()[:50]
    return fingerprint in written


def get_mtime(file_path: Path) -> float:
    """获取文件 mtime，文件不存在返回 0。"""
    try:
        return file_path.stat().st_mtime
    except OSError:
        return 0.0


def _load_coordinator():
    """加载会话租约协调器（scripts/session_coordinator.py），失败返回 None。"""
    path = REPO_ROOT / "scripts" / "session_coordinator.py"
    if not path.exists():
        return None
    try:
        spec = importlib.util.spec_from_file_location("_js_session_coordinator", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    except Exception as e:
        print(f"[safe_append] 会话协调器加载失败: {e}", file=sys.stderr)
        return None


def _append_with_retry(file_path, content, do_pull=True):
    """保留原有 pull → mtime 快照 → 追加 → 校验 的 3 次重试，返回 (ok, reason)。"""
    max_retries = 3
    for attempt in range(1, max_retries + 1):
        if do_pull:
            if not pull_latest():
                return False, "拉取最新失败，中止写入以避免覆盖他人留痕。请手动 git pull 后重试。"
        mtime_before = get_mtime(file_path)
        if not append_to_file(file_path, content, expected_mtime=mtime_before):
            if attempt < max_retries:
                print(f"[safe_append] 第 {attempt} 次追加失败（可能并发冲突），重新拉取后重试...", file=sys.stderr)
                continue
            return False, f"连续 {max_retries} 次追加失败，中止写入。请稍后重试。"
        if verify_write(file_path, content):
            return True, "ok"
        return False, f"校验失败：内容未正确写入 {file_path}"
    return False, "重试耗尽"


def _load_model_guard():
    """加载模型运行闸门（utils/model_guard.py），失败返回 None。

    P4：模型级"只读/叫停"缰绳接进写入口。加载不到时返回 None，
    由调用方决定（此处按"放行"处理，因为闸门是新增能力，
    缺失不应阻断既有留痕流程；但闸门存在时必须遵守其判决）。
    """
    path = REPO_ROOT / "utils" / "model_guard.py"
    if not path.exists():
        return None
    try:
        spec = importlib.util.spec_from_file_location("_js_model_guard", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    except Exception as e:
        print(f"[safe_append] 模型闸门加载失败: {e}", file=sys.stderr)
        return None


def append_with_lease(file_path, content, holder=None, intent=None,
                      coordinator=None, do_pull=True):
    """占会话租约后再写；租约被占用/协调器不可用 → fail-closed 拒绝写入。

    JS-20261204-06 P0：session_coordinator 的 advisory lease 此前只是「有实现、
    没接线」，留痕写入仍可能多 AI 并发。这里把 acquire/release 包住真正写入段：
    - 被他者活占 → acquire 抛错 → 根本不写，也不误释放别人的锁；
    - 协调器加载不到 → 拒绝无锁裸写；
    - 写入任意异常 → finally 必定释放，避免租约泄漏卡死后续写入。

    JS-20261205-15 P4：再加模型级闸门——stopped/readonly 态下拒绝写入，
    让"一键叫停/只读默认"真正落到写路径上，而不是只写在文档里。
    """
    guard = _load_model_guard()
    if guard is not None:
        try:
            ok, why = guard.allows("append_evidence", is_write=True)
            if not ok:
                return False, "模型闸门拒绝写入: %s" % why
        except Exception as e:
            # 闸门判决异常不能静默放行（否则等于没有闸门）
            return False, "模型闸门判决异常，拒绝写入（fail-closed）: %s" % e

    if coordinator is None:
        coordinator = _load_coordinator()
    if coordinator is None:
        return False, "会话协调器不可用，拒绝无锁写入（fail-closed）"
    holder = holder or getattr(coordinator, "DEFAULT_HOLDER", "unknown@unknown")
    intent_text = intent or f"安全追加 {Path(file_path).name}"
    try:
        coordinator.acquire(intent_text, holder=holder)
    except Exception as e:
        return False, f"会话租约被占用，拒绝无锁写入（fail-closed）: {e}"
    try:
        return _append_with_retry(Path(file_path), content, do_pull=do_pull)
    finally:
        try:
            coordinator.release(holder=holder)
        except Exception as e:
            print(f"[safe_append] 释放租约失败: {e}", file=sys.stderr)


def main() -> int:
    args = sys.argv[1:]
    file_path = None
    content = None
    content_file = None

    i = 0
    while i < len(args):
        if args[i] == "--file" and i + 1 < len(args):
            file_path = args[i + 1]
            i += 2
        elif args[i] == "--content" and i + 1 < len(args):
            content = args[i + 1]
            i += 2
        elif args[i] == "--content-file" and i + 1 < len(args):
            content_file = args[i + 1]
            i += 2
        else:
            print(f"未知参数: {args[i]}", file=sys.stderr)
            print("用法: safe_append.py --file <文件> --content <内容> [--content-file <文件>]", file=sys.stderr)
            return 1

    if not file_path:
        print("必须指定 --file", file=sys.stderr)
        return 1

    if content_file:
        content = Path(content_file).read_text(encoding="utf-8")

    if content is None:
        print("必须指定 --content 或 --content-file", file=sys.stderr)
        return 1

    full_path = REPO_ROOT / file_path

    # JS-20261204-06 P0：先占会话租约再写（fail-closed），写后必定释放。
    # 原有的 pull → mtime 冲突检测 → 3 次重试 逻辑保留在 _append_with_retry 内。
    ok, reason = append_with_lease(full_path, content)
    if ok:
        print(f"[safe_append] 成功追加到 {file_path}")
        return 0
    print(f"[safe_append] {reason}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
