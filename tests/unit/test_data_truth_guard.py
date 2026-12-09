# -*- coding: utf-8 -*-
"""数据真实性守卫模块测试"""
import os
import sys
import json
import csv
import tempfile
import time
import unittest
from datetime import datetime
from unittest import mock

# 确保项目路径
_this_dir = os.path.dirname(os.path.abspath(__file__))
_project_dir = os.path.normpath(os.path.join(_this_dir, "..", ".."))
if _project_dir not in sys.path:
    sys.path.insert(0, _project_dir)

from core.infra.data_truth_guard import (
    DataTruthGuard, SOURCE_REAL_API, SOURCE_CACHE, SOURCE_FALLBACK,
    SOURCE_HARDCODED, SOURCE_UNKNOWN, SOURCE_LABELS,
    get_guard, run_truth_check, format_truth_report, _dtg_check_lottery,
    _dtg_check_history_freshness, _dtg_check_fund_cache,
)


class TestDataTruthGuardInit(unittest.TestCase):
    """初始化测试"""

    def test_singleton(self):
        """get_guard返回单例"""
        g1 = get_guard()
        g2 = get_guard()
        self.assertIs(g1, g2)

    def test_source_labels_complete(self):
        """SOURCE_LABELS覆盖所有来源类型"""
        for src in [SOURCE_REAL_API, SOURCE_CACHE, SOURCE_FALLBACK,
                     SOURCE_HARDCODED, SOURCE_UNKNOWN]:
            self.assertIn(src, SOURCE_LABELS)


class TestCheckCSVMembers(unittest.TestCase):
    """CSV比赛时效性检测测试"""

    def setUp(self):
        self.guard = DataTruthGuard.__new__(DataTruthGuard)
        self.guard._report_items = []
        self.tmpdir = tempfile.mkdtemp()

    def _write_csv(self, filename, rows):
        path = os.path.join(self.tmpdir, filename)
        with open(path, "w", encoding="utf-8-sig", newline="") as f:
            writer = csv.writer(f)
            for row in rows:
                writer.writerow(row)
        return path

    def test_expired_match_detected(self):
        """过期比赛被检测为fail"""
        today = "2026-07-14"
        path = self._write_csv("m.csv", [
            ["match_id", "home", "away", "league", "match_time", "odds_win", "odds_draw", "odds_lose"],
            ["1", "巴西", "挪威", "世界杯", "2026-07-04 03:00", "2.5", "3.1", "2.8"],
            ["2", "法国", "西班牙", "世界杯", "2026-07-05 03:00", "2.8", "3.0", "2.6"],
        ])
        status, source, detail, action = self.guard._check_csv_matches(path, today)
        self.assertEqual(status, "fail")
        self.assertEqual(source, SOURCE_FALLBACK)
        self.assertIsNotNone(action)

    def test_today_match_passes(self):
        """今日比赛通过检测"""
        today = "2026-07-14"
        path = self._write_csv("m.csv", [
            ["match_id", "home", "away", "league", "match_time", "odds_win", "odds_draw", "odds_lose"],
            ["1", "杰尔", "维京人", "欧冠", "2026-07-14 22:00", "1.85", "3.40", "3.60"],
            ["2", "新圣徒", "萨巴赫", "欧冠", "2026-07-15 03:00", "2.10", "3.30", "3.15"],
        ])
        status, source, detail, action = self.guard._check_csv_matches(path, today)
        self.assertEqual(status, "pass")
        self.assertEqual(source, SOURCE_CACHE)

    def test_future_only_passes(self):
        """全部为未来赛事通过"""
        today = "2026-07-14"
        path = self._write_csv("m.csv", [
            ["match_id", "home", "away", "league", "match_time", "odds_win", "odds_draw", "odds_lose"],
            ["1", "英格兰", "阿根廷", "世界杯", "2026-07-16 03:00", "2.6", "3.2", "2.7"],
        ])
        status, source, detail, action = self.guard._check_csv_matches(path, today)
        self.assertEqual(status, "pass")

    def test_no_date_warns(self):
        """match_time只有时间（无日期）给出警告"""
        today = "2026-07-14"
        path = self._write_csv("m.csv", [
            ["match_id", "home", "away", "league", "match_time", "odds_win", "odds_draw", "odds_lose"],
            ["1", "杰尔", "维京人", "欧冠", "22:00", "1.85", "3.40", "3.60"],
        ])
        status, source, detail, action = self.guard._check_csv_matches(path, today)
        self.assertEqual(status, "warn")
        self.assertIn("缺少日期", detail)

    def test_missing_csv_warns(self):
        """CSV文件不存在给出警告"""
        status, source, detail, action = self.guard._check_csv_matches(
            os.path.join(self.tmpdir, "nonexistent.csv"), "2026-07-14")
        self.assertEqual(status, "warn")


class TestCheckOddsValidity(unittest.TestCase):
    """赔率合理性检测测试"""

    def setUp(self):
        self.guard = DataTruthGuard.__new__(DataTruthGuard)
        self.guard._report_items = []
        self.tmpdir = tempfile.mkdtemp()

    def _write_csv(self, filename, rows):
        path = os.path.join(self.tmpdir, filename)
        with open(path, "w", encoding="utf-8-sig", newline="") as f:
            writer = csv.writer(f)
            for row in rows:
                writer.writerow(row)
        return path

    def test_valid_odds_pass(self):
        """合理赔率通过"""
        path = self._write_csv("o.csv", [
            ["match_id", "home_win", "draw", "away_win"],
            ["500_001", "1.85", "3.40", "3.60"],
            ["500_002", "2.10", "3.30", "3.15"],
        ])
        status, detail, action = self.guard._check_odds_validity(path)
        self.assertEqual(status, "pass")

    def test_match_id_not_treated_as_odds(self):
        """match_id字段不被当作赔率解析"""
        path = self._write_csv("o.csv", [
            ["match_id", "home_win", "draw", "away_win"],
            ["500_001", "1.85", "3.40", "3.60"],
        ])
        status, detail, action = self.guard._check_odds_validity(path)
        # match_id=500_001不应触发"超出合理范围"
        self.assertEqual(status, "pass")

    def test_same_odds_detected(self):
        """胜平负赔率完全相同被识别为假数据"""
        path = self._write_csv("o.csv", [
            ["match_id", "home_win", "draw", "away_win"],
            ["1", "2.50", "2.50", "2.50"],
        ])
        status, detail, action = self.guard._check_odds_validity(path)
        self.assertEqual(status, "fail")
        self.assertIn("相同", detail)

    def test_out_of_range_odds_fail(self):
        """赔率超出合理范围被检测"""
        path = self._write_csv("o.csv", [
            ["match_id", "home_win", "draw", "away_win"],
            ["1", "100.0", "3.0", "1.5"],
        ])
        status, detail, action = self.guard._check_odds_validity(path)
        self.assertEqual(status, "fail")


class TestCheckHardcoded(unittest.TestCase):
    """硬编码检测测试（检测 jinshuiyao/fetcher.py 残留的模拟兜底）"""

    def setUp(self):
        self.guard = DataTruthGuard.__new__(DataTruthGuard)
        self.guard._report_items = []
        self.tmpdir = tempfile.mkdtemp()

    def test_hardcoded_detected(self):
        """检测到模拟兜底逻辑"""
        path = os.path.join(self.tmpdir, "fetcher.py")
        with open(path, "w", encoding="utf-8") as f:
            f.write("""
def fetch_today(self):
    return self._generate_fallback_matches()

def _generate_fallback_matches(self):
    import random
    odds = {'win': round(random.uniform(1.1, 4.0), 2)}
    return odds
""")
        self.guard._jinshuiyao_dir = self.tmpdir
        status, detail, action = self.guard._check_hardcoded_football()
        self.assertEqual(status, "warn")
        self.assertIn("硬编码", detail)

    def test_clean_code_passes(self):
        """无模拟兜底的代码通过"""
        path = os.path.join(self.tmpdir, "fetcher.py")
        with open(path, "w", encoding="utf-8") as f:
            f.write("""
def fetch_from_api(self):
    response = requests.get(url)
    return response.json()
""")
        self.guard._jinshuiyao_dir = self.tmpdir
        status, detail, action = self.guard._check_hardcoded_football()
        self.assertEqual(status, "pass")


class TestCheckAkshare(unittest.TestCase):
    """akshare检测测试"""

    def setUp(self):
        self.guard = DataTruthGuard.__new__(DataTruthGuard)
        self.guard._report_items = []

    def test_akshare_installed(self):
        """akshare已安装时通过"""
        status, detail, action = self.guard._check_akshare()
        # 当前环境已安装akshare 1.18.64
        self.assertEqual(status, "pass")
        self.assertIn("akshare", detail)


class TestCheckStockCache(unittest.TestCase):
    """股票缓存时效性检测测试

    ⚠️ 2026-12-08：这两个用例原先假设「传个临时 _jinshuiyao_dir 就能隔离」，
    但 JS-20261120 起缓存路径改走 `config.path_resolver.get_local_runtime_dir()`
    （本机运行目录），参数 `_jinshuiyao_dir` 不再影响缓存定位 —— 测试实际
    一直在读本机真实缓存（26 个、23 个超 24h），所以恒红。
    这是「测试假设可证明错误」，改为显式注入缓存目录，断言口径不变。
    """

    def setUp(self):
        self.guard = DataTruthGuard.__new__(DataTruthGuard)
        self.guard._report_items = []

    def _check(self, cache_dir):
        self.guard._jinshuiyao_dir = tempfile.mkdtemp()
        with mock.patch("config.path_resolver.get_local_runtime_dir",
                        return_value=cache_dir):
            return self.guard._check_stock_cache()

    def test_no_cache_passes(self):
        """无缓存目录通过"""
        tmpdir = tempfile.mkdtemp()
        status, detail, action = self._check(os.path.join(tmpdir, "cache", "stock"))
        self.assertEqual(status, "pass")

    def test_fresh_cache_passes(self):
        """新鲜缓存通过"""
        tmpdir = tempfile.mkdtemp()
        cache_dir = os.path.join(tmpdir, "cache", "stock")
        os.makedirs(cache_dir)
        with open(os.path.join(cache_dir, "sh000001.json"), "w") as f:
            f.write("{}")
        status, detail, action = self._check(cache_dir)
        self.assertEqual(status, "pass")

    def test_stale_cache_warns(self):
        """超 24 小时的缓存必须 warn（喂坏样本不能绿）"""
        tmpdir = tempfile.mkdtemp()
        cache_dir = os.path.join(tmpdir, "cache", "stock")
        os.makedirs(cache_dir)
        path = os.path.join(cache_dir, "sh000001.json")
        with open(path, "w") as f:
            f.write("{}")
        old = time.time() - 30 * 3600
        os.utime(path, (old, old))
        status, detail, action = self._check(cache_dir)
        self.assertEqual(status, "warn")
        self.assertIn("超24小时", detail)


class TestCheckPredictionsFile(unittest.TestCase):
    """predictions.json检测测试"""

    def setUp(self):
        self.guard = DataTruthGuard.__new__(DataTruthGuard)
        self.guard._report_items = []

    def test_valid_predictions_pass(self):
        """有效的predictions.json通过"""
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False,
                                          encoding="utf-8") as f:
            json.dump({"predictions": {"ssq": [], "dlt": []}}, f)
            path = f.name
        try:
            status, detail, action = self.guard._check_predictions_file(path)
            self.assertEqual(status, "pass")
            self.assertIn("2", detail)  # 2个彩种
        finally:
            os.unlink(path)

    def test_missing_file_warns(self):
        """文件不存在警告"""
        status, detail, action = self.guard._check_predictions_file("nonexistent.json")
        self.assertEqual(status, "warn")

    def test_empty_predictions_warns(self):
        """空predictions警告"""
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False,
                                          encoding="utf-8") as f:
            json.dump({"predictions": {}}, f)
            path = f.name
        try:
            status, detail, action = self.guard._check_predictions_file(path)
            self.assertEqual(status, "warn")
        finally:
            os.unlink(path)

    def test_invalid_json_fails(self):
        """非法JSON失败"""
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False,
                                          encoding="utf-8") as f:
            f.write("{invalid json")
            path = f.name
        try:
            status, detail, action = self.guard._check_predictions_file(path)
            self.assertEqual(status, "fail")
        finally:
            os.unlink(path)


class TestRunFullCheck(unittest.TestCase):
    """完整检测流程测试"""

    def test_returns_valid_report_structure(self):
        """返回的报告结构正确"""
        report = run_truth_check()
        self.assertIn("timestamp", report)
        self.assertIn("overall", report)
        self.assertIn("subsystems", report)
        self.assertIn("summary", report)
        self.assertIn("source_distribution", report)
        self.assertIn("action_required", report)
        self.assertIn("football", report["subsystems"])
        self.assertIn("stock", report["subsystems"])
        self.assertIn("lottery", report["subsystems"])

    def test_overall_is_valid(self):
        """overall值有效"""
        report = run_truth_check()
        self.assertIn(report["overall"], ["healthy", "degraded", "critical"])

    def test_format_report_works(self):
        """格式化报告可调用"""
        report = run_truth_check()
        text = format_truth_report(report)
        self.assertIn("金水谣系统", text)
        self.assertIn("数据真实性", text)

    def test_each_check_has_required_fields(self):
        """每个检测项包含必要字段"""
        report = run_truth_check()
        for ss_name, ss in report["subsystems"].items():
            self.assertIn("status", ss)
            self.assertIn("checks", ss)
            for chk in ss["checks"]:
                self.assertIn("name", chk)
                self.assertIn("status", chk)
                self.assertIn("source", chk)
                self.assertIn("detail", chk)


class TestCheckLotteryFreshness(unittest.TestCase):
    """彩票数据新鲜度必须按「最新开奖日期」判，不能按文件 mtime。

    JS-20261208-01：这里原来用 mtime，抓取器失败但仍重写文件时 mtime 会刷新，
    巡检就把陈旧数据报成新鲜（假绿）。反向也要成立：日期是新的、文件 mtime 很旧，
    不能误报红。
    """

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.lot_dir = os.path.join(self.tmp, "金水谣数据", "lot_data")
        os.makedirs(self.lot_dir)
        self.jinshuiyao_dir = os.path.join(self.tmp, "sub")
        os.makedirs(self.jinshuiyao_dir)

    def tearDown(self):
        for root, _dirs, files in os.walk(self.tmp, topdown=False):
            for n in files:
                os.remove(os.path.join(root, n))
            os.rmdir(root)

    def _write(self, name, time_str):
        path = os.path.join(self.lot_dir, name)
        with open(path, "w", encoding="utf-8") as f:
            json.dump([{"period": 2026001, "nums": "01,02,03+04",
                        "time": time_str}], f, ensure_ascii=False)
        return path

    def test_old_dates_must_warn_even_if_file_rewritten(self):
        """喂 200 天前的开奖日期 + 刚写的文件：必须 warn（mtime 不能洗白）。"""
        self._write("双色球.json", "2025-01-01")
        res = _dtg_check_lottery(self.jinshuiyao_dir)
        chk = [c for c in res["checks"] if c["name"] == "彩票数据文件"][0]
        self.assertEqual(chk["status"], "warn", chk)
        self.assertIn("未更新", chk["detail"])

    def test_fresh_dates_pass_even_if_mtime_old(self):
        """喂今天开奖日期 + 旧 mtime：必须 pass（不能拿 mtime 误报红）。"""
        path = self._write("双色球.json", datetime.now().strftime("%Y-%m-%d"))
        old = time.time() - 200 * 86400
        os.utime(path, (old, old))
        res = _dtg_check_lottery(self.jinshuiyao_dir)
        chk = [c for c in res["checks"] if c["name"] == "彩票数据文件"][0]
        self.assertEqual(chk["status"], "pass", chk)

    def test_daily_lottery_two_days_old_warns(self):
        """每天开的彩种（快乐8）2 天没新号 = 少了一期，必须 warn。"""
        old = time.strftime("%Y-%m-%d", time.localtime(time.time() - 2 * 86400))
        self._write("快乐8.json", old)
        res = _dtg_check_lottery(self.jinshuiyao_dir)
        chk = [c for c in res["checks"] if c["name"] == "彩票数据文件"][0]
        self.assertEqual(chk["status"], "warn", chk)
        self.assertIn("快乐8", chk["detail"])
        self.assertIn("疑似抓取失败", chk["detail"])

    def test_thrice_weekly_two_days_old_passes(self):
        """每周 3 期的彩种（七星彩）2 天没新号属正常间隔，不能误报。"""
        old = time.strftime("%Y-%m-%d", time.localtime(time.time() - 2 * 86400))
        self._write("七星彩.json", old)
        res = _dtg_check_lottery(self.jinshuiyao_dir)
        chk = [c for c in res["checks"] if c["name"] == "彩票数据文件"][0]
        self.assertEqual(chk["status"], "pass", chk)

    def test_thrice_weekly_four_days_old_warns_with_lot_name(self):
        """七星彩 4 天没新号 = 漏了一期，warn 且必须点名彩种 + 疑似抓取失败。"""
        old = time.strftime("%Y-%m-%d", time.localtime(time.time() - 4 * 86400))
        self._write("七星彩.json", old)
        res = _dtg_check_lottery(self.jinshuiyao_dir)
        chk = [c for c in res["checks"] if c["name"] == "彩票数据文件"][0]
        self.assertEqual(chk["status"], "warn", chk)
        self.assertIn("七星彩", chk["detail"])
        self.assertIn("疑似抓取失败", chk["detail"])

    def test_no_files_warns(self):
        res = _dtg_check_lottery(self.jinshuiyao_dir)
        chk = [c for c in res["checks"] if c["name"] == "彩票数据文件"][0]
        self.assertEqual(chk["status"], "warn")
        self.assertEqual(chk["count"], 0)


class TestCheckHistoryFreshness(unittest.TestCase):
    """足球历史赛果「回测素材」新鲜度：旧素材必须 warn/fail，不能报绿。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        for n in os.listdir(self.tmp):
            os.remove(os.path.join(self.tmp, n))
        os.rmdir(self.tmp)

    def _write(self, days_ago):
        from datetime import timedelta
        d = (datetime.now() - timedelta(days=days_ago)).strftime("%Y-%m-%d")
        path = os.path.join(self.tmp, "matches_real.csv")
        with open(path, "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow(["match_id", "home", "away", "league", "match_time",
                        "result", "score", "collected_at", "source"])
            w.writerow(["1", "利物浦", "伯恩茅斯", "英超", d,
                        "主胜", "4-2", "2026-08-01", "test"])
        return path

    def test_fresh_passes(self):
        status, detail, action = _dtg_check_history_freshness(self._write(1))
        self.assertEqual(status, "pass", detail)

    def test_stale_warns(self):
        status, detail, action = _dtg_check_history_freshness(self._write(99))
        self.assertEqual(status, "warn", detail)
        self.assertIn("回测素材", detail)
        self.assertIn("不受影响", detail)

    def test_very_stale_fails(self):
        status, detail, action = _dtg_check_history_freshness(self._write(200))
        self.assertEqual(status, "fail", detail)

    def test_missing_file_warns(self):
        status, detail, action = _dtg_check_history_freshness(
            os.path.join(self.tmp, "nope.csv"))
        self.assertEqual(status, "warn")


class TestFundCacheSourceKind(unittest.TestCase):
    """基金缓存来源分类：真实来源名不能被当成「无标记」假红。

    JS-20261208-04：真实缓存写的是 "天天基金(fundf10.eastmoney.com)"，
    旧判据只认字面 "real"，24 个真实缓存全被判成不可信。
    """

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.cache_dir = os.path.join(self.tmp, "cache", "fund")
        os.makedirs(self.cache_dir)
        self.jinshuiyao_dir = os.path.join(self.tmp, "sub")
        os.makedirs(self.jinshuiyao_dir)

    def tearDown(self):
        for root, _dirs, files in os.walk(self.tmp, topdown=False):
            for n in files:
                os.remove(os.path.join(root, n))
            os.rmdir(root)

    def _write(self, name, source, age_hours=0):
        path = os.path.join(self.cache_dir, name)
        payload = {"code": "000001", "fetched_at": "2026-12-08 10:00:00",
                   "rows": [], "ok": True}
        if source is not None:
            payload["source"] = source
        with open(path, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False)
        if age_hours:
            old = time.time() - age_hours * 3600
            os.utime(path, (old, old))

    def _check(self):
        with mock.patch("config.path_resolver.get_local_runtime_dir",
                        return_value=self.cache_dir):
            return _dtg_check_fund_cache(self.jinshuiyao_dir)

    def test_descriptive_source_is_trusted(self):
        self._write("profile_limit_000001.json", "天天基金(fundf10.eastmoney.com)")
        status, detail, action = self._check()
        self.assertEqual(status, "pass", detail)

    def test_real_tag_is_trusted(self):
        self._write("info_000001.json", "real")
        status, detail, action = self._check()
        self.assertEqual(status, "pass", detail)

    def test_mock_source_fails(self):
        self._write("info_000001.json", "mock")
        status, detail, action = self._check()
        self.assertEqual(status, "fail", detail)

    def test_missing_source_warns(self):
        self._write("info_000001.json", None)
        status, detail, action = self._check()
        self.assertEqual(status, "warn", detail)
        self.assertIn("无来源标记", detail)

    def test_stale_real_cache_warns(self):
        self._write("info_000001.json", "real", age_hours=30)
        status, detail, action = self._check()
        self.assertEqual(status, "warn", detail)
        # 测试假设可证明错误（JS-20261208-10）：原文案断言"超24小时"，但守卫
        # 现在按缓存类型各自 TTL 判（规模 7 天、经理/限购 24 小时），统一 24 小时
        # 的措辞本身已不成立。断言行为（判陈旧 + 文案说清"未更新"）而不是死守数字。
        self.assertIn("未更新", detail)


if __name__ == "__main__":
    unittest.main()
