# -*- coding: utf-8 -*-
"""全模型系统地图自动同步（JS-20261209-12）。"""
import io
import os

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def test_system_map_generated_and_in_sync():
    from tools.gen_system_map import generate_text, check, check_text
    gen = generate_text()
    for token in ("## 二、七个域", "## 三、内核", "## 四、引擎", "## 六、定时任务"):
        assert token in gen, token
    for dom in ("彩票", "股票", "基金", "足彩", "音乐", "创作", "拼多多视频"):
        assert dom in gen, dom
    assert check_text(gen) == []
    assert check() == []


def test_system_map_drift_is_caught():
    from tools.gen_system_map import generate_text, check_text
    bad = generate_text().replace("## 二、七个域", "## 二、被删掉的域")
    errs = check_text(bad)
    assert errs and "地图与代码不一致" in errs[0]


def test_agents_points_to_system_map():
    src = io.open(os.path.join(ROOT, "AGENTS.md"), encoding="utf-8").read()
    assert "docs/金水谣系统地图.md" in src
    assert "不要再全仓摸底" in src
