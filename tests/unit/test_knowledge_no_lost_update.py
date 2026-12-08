# -*- coding: utf-8 -*-
"""知识库保存不许丢更新（JS-20261208-11）。

事故：桌面 GUI / 网页服务 / 定时任务各自持有一份 MiroFishDB 内存快照，
`_save()` 直接整库覆盖，谁后写谁把别人的新增冲掉。实测 20:02 一次覆盖把
21 张策略卡（engine_hook 卡）全冲没，预测时 `_consult_knowledge` 永远
cards_used=0 —— 知识库"在"但等于没被用。

这里钉死：写前合并磁盘，按 id 取并集，内存优先。
"""
import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from knowledge.mirofish_db import MiroFishDB  # noqa: E402


class TestNoLostUpdate(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.mkdtemp()
        self.path = os.path.join(self.td, "mirofish_db.json")

    def tearDown(self):
        shutil.rmtree(self.td, ignore_errors=True)

    def _disk_titles(self):
        with open(self.path, encoding="utf-8") as f:
            return {c.get("title") for c in json.load(f).get("cards", [])}

    def test_late_save_keeps_other_instance_cards(self):
        a = MiroFishDB(self.path)
        b = MiroFishDB(self.path)          # b 是早于 a 写入的旧快照
        a.add_card(title="[策略] 福彩3D 杀号策略", content="x", domain="3d",
                   engine_hook="kill_strategy", effectiveness=68)
        # b 内存里没有这张卡，但之后它也要保存自己的数据
        b._data.setdefault("cards", []).append({
            "id": "manual-b", "title": "B实例的卡", "content": "y",
            "tags": [], "domain": "general", "category": "skill",
            "engine_hook": "", "priority": 5, "effectiveness": 50, "use_count": 0,
        })
        b._save()
        titles = self._disk_titles()
        self.assertIn("[策略] 福彩3D 杀号策略", titles, "后写者冲掉了别人刚写的策略卡")
        self.assertIn("B实例的卡", titles)

    def test_engine_hook_survives_merge(self):
        a = MiroFishDB(self.path)
        b = MiroFishDB(self.path)
        a.add_card(title="[策略] 双色球 权重校准", content="x", domain="lottery",
                   engine_hook="weight_calibration", effectiveness=72)
        b._data.setdefault("cards", []).append({
            "id": "manual-b2", "title": "填充卡", "content": "y", "tags": [],
            "domain": "general", "category": "skill", "engine_hook": "",
            "priority": 5, "effectiveness": 50, "use_count": 0,
        })
        b._save()
        with open(self.path, encoding="utf-8") as f:
            cards = json.load(f)["cards"]
        hooks = {c.get("engine_hook") for c in cards}
        self.assertIn("weight_calibration", hooks, "合并后 engine_hook 被抹掉，等于知识库空转")

    def test_memory_value_wins_for_same_id(self):
        a = MiroFishDB(self.path)
        cid = a.add_card(title="同 id 卡", content="x", engine_hook="kill_strategy")
        b = MiroFishDB(self.path)
        for c in b._data["cards"]:
            if c.get("id") == cid:
                c["effectiveness"] = 88
        b._save()
        with open(self.path, encoding="utf-8") as f:
            cards = json.load(f)["cards"]
        got = [c for c in cards if c.get("id") == cid]
        self.assertEqual(len(got), 1, "同 id 卡被写成两份")
        self.assertEqual(got[0]["effectiveness"], 88, "内存里改过的值应当优先")


if __name__ == "__main__":
    unittest.main()
