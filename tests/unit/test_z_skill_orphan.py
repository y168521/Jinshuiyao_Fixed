"""JS-20261205-02：技能孤儿只读盘点——当前零孤儿，工具本身必须能识别孤儿。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))

from tools import skill_orphan_scan as sos  # noqa: E402


def test_no_orphans_now():
    result = sos.scan()
    assert result["total"] == 40
    assert result["never_mentioned"] == [], result["never_mentioned"]


def test_scan_detects_orphan(tmp_path):
    """工具不能是摆设：喂一个从没被提到的技能必须被抓出来。"""
    wb = tmp_path / ".workbuddy" / "skills" / "jinshuiyao-never-used-xyz"
    wb.mkdir(parents=True)
    (wb / "SKILL.md").write_text("# never used\n", encoding="utf-8")
    (tmp_path / "readme.md").write_text("普通文档，不提这个技能", encoding="utf-8")
    result = sos.scan(str(tmp_path))
    assert "jinshuiyao-never-used-xyz" in result["never_mentioned"]
