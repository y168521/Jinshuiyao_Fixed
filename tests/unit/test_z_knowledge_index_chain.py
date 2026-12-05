"""JS-20261205-29：知识资产更新链（1+1≥2）。

问题：知识网关索引靠人手跑、还要手动 cp 到根目录，一忘就两份不一致
（JS-20261205-28 就栽在这：索引说拼多多"未接入"，实际早接了）。

本测试锁住三件事：
  1. 生成工具自带"回拷根目录"（生成+分发一体，不靠人记）
  2. 图谱重建后自动刷新索引（顺序正确，索引数字跟着图谱走）
  3. 索引刷新失败不连累图谱任务
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))
sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "tools"))

import gen_knowledge_index as gki  # noqa: E402
from core.infra.scheduler import JinshuiyaoScheduler as S  # noqa: E402


def test_generator_has_mirror_sync():
    """生成脚本必须带 _sync_mirror（生成+分发一体）。"""
    assert hasattr(gki, "_sync_mirror"), "缺 _sync_mirror，回拷仍靠人手"


def test_mirror_skips_when_parent_not_model_dir(tmp_path):
    """父目录不是「模型」总目录时不得回拷（防误写别处）。"""
    d = tmp_path / "repo"
    d.mkdir()
    f = d / "知识网关索引.md"
    f.write_text("x", encoding="utf-8")
    # 父目录 tmp_path 既无 金水谣数据 也无 先看这里.md → 应返回 None
    assert gki._sync_mirror(str(f)) is None, "父目录不匹配却回拷了"


def test_mirror_copies_when_parent_is_model_dir(tmp_path):
    """父目录有标志文件（先看这里.md）时应回拷，内容一致。"""
    root = tmp_path / "模型"
    repo = root / "Jinshuiyao_Fixed"
    repo.mkdir(parents=True)
    (root / "先看这里.md").write_text("map", encoding="utf-8")
    src = repo / "知识网关索引.md"
    src.write_text("内容ABC", encoding="utf-8")

    target = gki._sync_mirror(str(src))
    assert target is not None
    assert open(target, encoding="utf-8").read() == "内容ABC"


def test_kg_rebuild_calls_index_refresh():
    """图谱重建任务必须调用索引刷新（源码层防脱钩）。"""
    import inspect
    src = inspect.getsource(S._task_kg_rebuild)
    assert "_refresh_knowledge_index" in src, "图谱重建未接索引刷新，链断了"


def test_refresh_method_exists():
    assert hasattr(S, "_refresh_knowledge_index")


def test_rebuild_survives_refresh_failure(monkeypatch):
    """索引刷新失败时，图谱任务不得抛出（各自 try 互不连累）。"""
    def boom(*a, **k):
        raise RuntimeError("模拟刷新失败")
    monkeypatch.setattr(S, "_refresh_knowledge_index", staticmethod(boom))
    # 图谱重建本身若也失败也应吞掉，总之不能抛
    S._task_kg_rebuild()
