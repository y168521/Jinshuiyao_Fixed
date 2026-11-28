"""硅基官网价格字段兼容 · GLM-5.3-Flash 免费识别（JS-20261117-04）

背景（真实缺陷，由 sync --dry-run 暴露）：
    tools/sync_free_models.py 只认官网新价格字段 inputPrice/outputPrice，
    但官网对一批免费老模型仍用旧字段 price:"0"（且没有 outputPrice），
    解析器把 output 读成 None → _in_free_hint 要求 input==0 AND output==0
    → 判定"不免费" → dry-run 报"免费 0 个、保留现有配置"。
    结果是官网明明有 20+ 个免费模型，同步工具却一个都发现不了。

修法：
    抽取纯函数 parse_price_fields(d)，同时兼容三种字段：
      - 新体系 inputPrice / outputPrice
      - 旧体系 price（单一价，0=免费，input 与 output 同值）
      - 二者都不存在的异常数据 → (None, None) 保守判收费

覆盖：
  1. 旧字段 price:"0" → (0.0, 0.0) 免费（本次核心回归）
  2. 新字段 inputPrice/outputPrice 均为 0 → (0.0, 0.0)
  3. 新字段收费模型 → 原样返回，不误判免费
  4. 旧字段 price 有值（收费）→ 同值，不误判免费
  5. 两字段都不存在 → (None, None) 保守
  6. GLM-5.3-Flash 用旧字段 price:"0" → 被判免费（新增目标模型）
"""
import os
import sys
import unittest

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from tools.sync_free_models import parse_price_fields, _in_free_hint, _OFFICIAL_PRICES


class TestParsePriceFields(unittest.TestCase):

    def test_legacy_price_zero_is_free(self):
        """官网免费老模型：只有 price:'0'，无 input/outputPrice → 应解析为 0/0"""
        inp, out = parse_price_fields({"price": "0"})
        self.assertEqual((inp, out), (0.0, 0.0))

    def test_new_fields_zero_is_free(self):
        """官网新体系：inputPrice/outputPrice 都是 '0'"""
        inp, out = parse_price_fields({"inputPrice": "0", "outputPrice": "0"})
        self.assertEqual((inp, out), (0.0, 0.0))

    def test_new_fields_paid_kept(self):
        """收费新模型：原样返回，不误判"""
        inp, out = parse_price_fields({"inputPrice": "4.13", "outputPrice": "8.26"})
        self.assertEqual((inp, out), (4.13, 8.26))

    def test_legacy_price_paid_kept(self):
        """旧体系单一价有值：input/output 同值，不误判免费"""
        inp, out = parse_price_fields({"price": "1.5"})
        self.assertEqual((inp, out), (1.5, 1.5))

    def test_missing_fields_conservative(self):
        """两字段都不存在：保守返回 None，调用方判收费"""
        inp, out = parse_price_fields({})
        self.assertIsNone(inp)
        self.assertIsNone(out)

    def test_glm53_flash_recognized_free(self):
        """GLM-5.3-Flash 官网用旧字段 price:'0'，必须被识别为免费"""
        inp, out = parse_price_fields({"modelName": "zai-org/GLM-5.3-Flash",
                                       "price": "0", "subType": "chat", "type": "text"})
        self.assertEqual((inp, out), (0.0, 0.0), "GLM-5.3-Flash 应识别为免费")


class TestInFreeHint(unittest.TestCase):

    def setUp(self):
        self._saved = dict(_OFFICIAL_PRICES)

    def tearDown(self):
        _OFFICIAL_PRICES.clear()
        _OFFICIAL_PRICES.update(self._saved)

    def test_chat_zero_price_is_free(self):
        _OFFICIAL_PRICES.clear()
        _OFFICIAL_PRICES["zai-org/GLM-5.3-Flash"] = {
            "input": 0.0, "output": 0.0, "sub_type": "chat",
            "json_mode": False, "context_len": 200000.0, "mtype": "text"}
        self.assertTrue(_in_free_hint("zai-org/GLM-5.3-Flash"))

    def test_non_chat_not_free(self):
        """非对话类（如 embedding/OCR）即使 0 价也不进对话免费池"""
        _OFFICIAL_PRICES.clear()
        _OFFICIAL_PRICES["BAAI/bge-m3"] = {
            "input": 0.0, "output": 0.0, "sub_type": "embedding",
            "json_mode": False, "context_len": 8192.0, "mtype": "text"}
        self.assertFalse(_in_free_hint("BAAI/bge-m3"))


if __name__ == "__main__":
    unittest.main()
