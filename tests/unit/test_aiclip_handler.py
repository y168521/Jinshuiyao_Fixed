# -*- coding: utf-8 -*-
"""AI剪辑上传 handler 单测（JS-20261120）：安全闸门 / 参数校验 / 模块加载。"""
import os
import sys
import io
import json
import time
import shutil
import tempfile
import unittest
from unittest import mock
from urllib.parse import urlparse

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from server.handlers import aiclip


class FakeHandler:
    """最小化的 handler 桩：只提供 handler 用到的接口。

    支持 POST：传 body(dict) 就会准备好 Content-Length 和 rfile，
    让 _read_json 能像真请求一样读出来。
    """
    def __init__(self, local=True, origin=None, command="GET", body=None):
        self._local = local
        self.origin = origin
        self.command = command
        self.sent = []
        raw = (json.dumps(body, ensure_ascii=False).encode("utf-8")
               if body is not None else b"")
        self.rfile = io.BytesIO(raw)
        self._headers = {"Content-Length": str(len(raw))}
        if origin:
            self._headers["Origin"] = origin

    def _is_local(self):
        return self._local

    def _is_same_origin(self, origin):
        return origin == "http://localhost:18888"

    def _send_json(self, data, code=200):
        self.sent.append((code, data))

    @property
    def headers(self):
        return self._headers


class TestGuard(unittest.TestCase):
    def test_reject_non_local(self):
        h = FakeHandler(local=False)
        self.assertFalse(aiclip._guard(h))
        self.assertEqual(h.sent[0][0], 403)
        self.assertIn("本机", h.sent[0][1]["error"])

    def test_reject_cross_origin(self):
        h = FakeHandler(local=True, origin="http://evil.com")
        self.assertFalse(aiclip._guard(h))
        self.assertEqual(h.sent[0][0], 403)

    def test_allow_local_same_origin(self):
        h = FakeHandler(local=True, origin="http://localhost:18888")
        self.assertTrue(aiclip._guard(h))
        self.assertEqual(h.sent, [])

    def test_allow_local_no_origin(self):
        h = FakeHandler(local=True, origin=None)
        self.assertTrue(aiclip._guard(h))


class TestMediaLoading(unittest.TestCase):
    def test_load_media_under_core_conflict(self):
        # 服务进程里 core 已被占用——这是真实场景
        m, p = aiclip._load_media()
        self.assertIsNotNone(m, "media_import 应能加载")
        self.assertIsNotNone(p, "paths 应能加载")
        self.assertTrue(callable(m.import_files))
        self.assertFalse(p._is_sync_path(p.MATERIALS_DIR), "素材库不能在任何同步盘")

    def test_upload_page_exists(self):
        self.assertTrue(os.path.isfile(aiclip._UPLOAD_PAGE), "上传页 aiclip.html 必须存在")


class TestTypeWhitelist(unittest.TestCase):
    def test_media_kind_via_loaded_module(self):
        m, _ = aiclip._load_media()
        self.assertEqual(m.media_kind("video.mp4"), "video")
        self.assertEqual(m.media_kind("pic.PNG"), "image")
        self.assertEqual(m.media_kind("sound.mp3"), "audio")
        self.assertIsNone(m.media_kind("virus.exe"))
        self.assertIsNone(m.media_kind("doc.txt"))


class TestProgressHelpers(unittest.TestCase):
    """进度透明：任务字段齐全、剩余时间估算靠谱、内部字段不外泄。"""

    def setUp(self):
        aiclip._JOBS.clear()

    def tearDown(self):
        aiclip._JOBS.clear()

    def test_new_job_has_all_progress_fields(self):
        jid = aiclip._job_new("plan_x")
        job = aiclip._job_get(jid)
        for k in ("阶段", "百分比", "明细", "当前画幅", "已用秒",
                  "预计剩余秒", "最近更新", "开始时间"):
            self.assertIn(k, job, "任务缺了「%s」字段，网页就显示不全" % k)
        self.assertEqual(job["百分比"], 0)

    def test_estimate_remaining_is_sane(self):
        self.assertEqual(aiclip._estimate_remaining(20, 100), 0, "完工就说 0")
        self.assertGreaterEqual(aiclip._estimate_remaining(0, 0), 3, "开头别显示还要等 0 秒")
        # 干得越多，剩得越少
        self.assertLess(aiclip._estimate_remaining(10, 80),
                        aiclip._estimate_remaining(10, 20))
        self.assertLess(aiclip._estimate_remaining(5, 5), 100000, "分母要兜底，别算出天文数字")

    def test_active_job_is_reused_not_duplicated(self):
        """连点两次出片：同方案已有在跑的任务，必须能查到并接回去。"""
        self.assertIsNone(aiclip._find_active_job("plan_dup"))
        jid = aiclip._job_new("plan_dup")
        aiclip._job_set(jid, 状态="剪辑中")
        self.assertEqual(aiclip._find_active_job("plan_dup"), jid)
        aiclip._job_set(jid, 状态="完成")
        self.assertIsNone(aiclip._find_active_job("plan_dup"), "剪完了就该允许再点一次")

    def test_handle_job_exposes_silence_but_hides_internals(self):
        jid = aiclip._job_new("plan_j")
        aiclip._job_set(jid, 阶段="正在裁段", 百分比=42, 已用秒=9,
                        预计剩余秒=12, 最近更新=time.time() - 3)
        h = FakeHandler()
        aiclip.handle_job(h, urlparse("/api/aiclip/job?id=" + jid))
        code, data = h.sent[0]
        self.assertEqual(code, 200)
        self.assertEqual(data["百分比"], 42)
        self.assertGreaterEqual(data["距上次更新秒"], 2, "要能看出多久没动静")
        self.assertFalse(data["疑似卡住"], "刚更新过，不该误报卡住")
        for hidden in ("_ts", "开始时间", "最近更新"):
            self.assertNotIn(hidden, data, "内部时间戳不该发给网页")

    def test_stalled_job_is_flagged_instead_of_spinning_forever(self):
        """90 秒没进展要如实报"疑似卡住"，别让网页无限转圈。"""
        jid = aiclip._job_new("plan_stall")
        aiclip._job_set(jid, 状态="剪辑中", 阶段="正在自检", 百分比=80,
                        最近更新=time.time() - 120)
        h = FakeHandler()
        aiclip.handle_job(h, urlparse("/api/aiclip/job?id=" + jid))
        _, data = h.sent[0]
        self.assertTrue(data["疑似卡住"])
        self.assertGreaterEqual(data["距上次更新秒"], 119)


class TestRenderGuards(unittest.TestCase):
    """出片前置防坑：连点复用、素材被删过时给清楚提示。"""

    def setUp(self):
        aiclip._JOBS.clear()

    def tearDown(self):
        aiclip._JOBS.clear()

    def _fake_mods(self, plan):
        pg = mock.Mock()
        pg.load_plan.return_value = plan
        return {"plan_generator": pg, "editor": mock.Mock()}

    def test_double_click_reuses_running_job(self):
        mods = self._fake_mods({"方案编号": "plan_d", "状态": "待确认", "片段": []})
        jid = aiclip._job_new("plan_d")
        aiclip._job_set(jid, 状态="剪辑中")
        with mock.patch.object(aiclip, "_load_aiclip", return_value=mods), \
             mock.patch.object(aiclip.threading, "Thread") as th:
            h = FakeHandler(command="POST", body={"plan_id": "plan_d"})
            aiclip.handle_render(h, urlparse("/api/aiclip/render"))
            self.assertFalse(th.called, "已有任务在跑，绝不能再开一个线程剪第二份")
        _, data = h.sent[0]
        self.assertTrue(data["ok"])
        self.assertTrue(data.get("reused"))
        self.assertEqual(data["job_id"], jid)
        self.assertFalse(mods["editor"].confirm.called, "复用的任务不该被重新确认/重剪")

    def test_stale_plan_is_rejected_with_clear_message(self):
        plan = {"方案编号": "plan_old", "状态": "已确认",
                "片段": [{"素材名": "被删掉的视频.mp4",
                          "素材路径": os.path.join("绝不存在的目录", "gone.mp4")}]}
        mods = self._fake_mods(plan)
        with mock.patch.object(aiclip, "_load_aiclip", return_value=mods), \
             mock.patch.object(aiclip.threading, "Thread") as th:
            h = FakeHandler(command="POST", body={"plan_id": "plan_old"})
            aiclip.handle_render(h, urlparse("/api/aiclip/render"))
            self.assertFalse(th.called, "素材没了就别白跑一趟")
        code, data = h.sent[0]
        self.assertEqual(code, 409)
        self.assertTrue(data.get("stale"))
        self.assertIn("重新出一张方案", data["error"])
        self.assertIn("被删掉的视频.mp4", data["error"])


class TestHotwordsAndCleanup(unittest.TestCase):
    """词表网页编辑 / 成片删除：都要洗干净输入、不许真删。"""

    def test_clean_hotword_map(self):
        raw = {"  云雾绿插 ": " 云雾绿茶 ", "": "有值没键", "只有键": "  ",
               "x" * 99: "太长该丢", "正常": "对"}
        out = aiclip._clean_hotword_map(raw)
        self.assertEqual(out.get("云雾绿插"), "云雾绿茶")
        self.assertEqual(out.get("正常"), "对")
        self.assertNotIn("", out)
        self.assertNotIn("只有键", out)
        self.assertNotIn("x" * 99, out)
        self.assertEqual(aiclip._clean_hotword_map("不是字典"), {})

    def test_save_hotwords_uses_replace_semantics(self):
        """网页删掉的行要真删掉：必须走整表覆盖，不是追加合并。"""
        hw = mock.Mock()
        hw.replace_words.return_value = {"店名": "正确店名"}
        mods = {"hotwords": hw}
        with mock.patch.object(aiclip, "_load_aiclip", return_value=mods):
            h = FakeHandler(command="POST", body={"词表": {"店名": "正确店名"}})
            aiclip.handle_hotwords(h, urlparse("/api/aiclip/hotwords"))
        self.assertTrue(hw.replace_words.called, "整表覆盖才会把删掉的行真删掉")
        self.assertFalse(hw.add_words.called)
        self.assertTrue(h.sent[0][1]["ok"])

    def test_output_delete_moves_to_trash_not_remove(self):
        """成片删除和素材删除一样：移进回收站，不触发真删（safe-delete 锁）。"""
        tmp = tempfile.mkdtemp(prefix="aiclip_test_")
        try:
            out_dir = os.path.join(tmp, "output")
            os.makedirs(out_dir)
            fname = "clip_9x16.mp4"
            src = os.path.join(out_dir, fname)
            with open(src, "wb") as f:
                f.write(b"fake video")
            fake_paths = mock.Mock()
            fake_paths.RUNTIME_ROOT = tmp
            fake_paths._is_sync_path.return_value = False
            mods = {"paths": fake_paths}
            with mock.patch.object(aiclip, "_load_aiclip", return_value=mods), \
                 mock.patch.object(aiclip, "_output_dir", return_value=out_dir), \
                 mock.patch.object(aiclip.os, "replace", wraps=os.replace) as rep:
                h = FakeHandler(command="POST")
                aiclip.handle_output_delete(
                    h, urlparse("/api/aiclip/output-delete?name=" + fname))
            self.assertFalse(os.path.isfile(src), "原位置该消失")
            self.assertTrue(any(os.path.basename(a[0][1]).endswith(fname)
                                for a in rep.call_args_list), "必须是用移动，不是删除")
            self.assertTrue(h.sent[0][1]["ok"])
            trash = os.path.join(tmp, "_trash")
            self.assertTrue(os.path.isdir(trash) and os.listdir(trash), "回收站里要能找回")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
