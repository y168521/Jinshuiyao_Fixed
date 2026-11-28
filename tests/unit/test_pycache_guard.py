# -*- coding: utf-8 -*-
"""字节码缓存守卫测试：缓存必须留在本机，绝不进坚果云同步树。"""
import os
import sys
import unittest
from unittest import mock

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

import pycache_guard


class TestPycacheGuard(unittest.TestCase):

    def setUp(self):
        self._orig_prefix = sys.pycache_prefix
        self._orig_installed = pycache_guard._installed
        self._orig_env = os.environ.get(pycache_guard._ENV_OVERRIDE)

    def tearDown(self):
        sys.pycache_prefix = self._orig_prefix
        pycache_guard._installed = self._orig_installed
        if self._orig_env is None:
            os.environ.pop(pycache_guard._ENV_OVERRIDE, None)
        else:
            os.environ[pycache_guard._ENV_OVERRIDE] = self._orig_env

    def test_default_dir_is_outside_sync_tree(self):
        d = pycache_guard.default_dir()
        self.assertFalse(pycache_guard.is_sync_path(d), "默认缓存目录不能在坚果云里：%s" % d)
        self.assertIn("Jinshuiyao", d)

    def test_install_sets_prefix_outside_sync_tree(self):
        sys.pycache_prefix = None
        pycache_guard._installed = False
        with mock.patch.object(pycache_guard.os, "makedirs") as mk:
            got = pycache_guard.install()
        self.assertIsNotNone(got)
        self.assertEqual(sys.pycache_prefix, got)
        self.assertFalse(pycache_guard.is_sync_path(sys.pycache_prefix))
        self.assertTrue(mk.called)

    def test_refuses_to_write_cache_into_sync_tree(self):
        """有人把缓存目录指到同步盘时，宁可不加速也不制造流量。"""
        sys.pycache_prefix = None
        pycache_guard._installed = False
        os.environ[pycache_guard._ENV_OVERRIDE] = (
            r"C:\Users\x\Nutstore\1\我的坚果云\cache")
        self.assertIsNone(pycache_guard.install())
        self.assertIsNone(sys.pycache_prefix, "被拦下时不该偷偷设缓存目录")

    def test_install_is_idempotent(self):
        sys.pycache_prefix = "C:/already/set"
        pycache_guard._installed = True
        with mock.patch.object(pycache_guard.os, "makedirs") as mk:
            self.assertEqual(pycache_guard.install(), "C:/already/set")
        self.assertFalse(mk.called, "重复调用不该反复建目录")

    def test_install_never_crashes_on_bad_dir(self):
        sys.pycache_prefix = None
        pycache_guard._installed = False
        with mock.patch.object(pycache_guard.os, "makedirs",
                               side_effect=OSError("磁盘不可写")):
            self.assertIsNone(pycache_guard.install(), "建目录失败要安静降级，不拖垮启动")


if __name__ == "__main__":
    unittest.main()
