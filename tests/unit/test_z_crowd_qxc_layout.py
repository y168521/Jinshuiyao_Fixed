"""JS-20261203-04：七星彩避撞单注「像漏了」+ 表格列宽「该压不压」回归。

用户两条反馈：
  1) "避撞单注好像漏了七星彩" —— 按开奖日核对其实一注没丢，但 3 处真问题
     让它看着像漏：七星彩绕过避撞筛选、号码格式与其它彩种不一致、
     界面没说明"只列今日开奖彩种"。
  2) "该压缩的空间不压缩，有的空间压缩到没有了，强调很多次了" ——
     最大化时 date/matched 被撑到 243px 内容却只有几个字，type 列死钉
     60px 把「组六复式」切半字。

命名 test_z_* 排收集顺序最后，避免扰动既有测试顺序（项目已知顺序污染）。
"""
import os
import re
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import pytest  # noqa: E402

from engines.crowd_avoid import gen_single  # noqa: E402
from gui import main_window as mw  # noqa: E402


# ---------------------------------------------------------------- 七星彩避撞筛选
def test_qxc_gen_single_really_avoids_extreme_shapes():
    """七星彩也要和其它彩种一样做避撞筛选，不能纯随机一注就返回。

    当前实现 positional 分支直接 return，200 个 seed 里 33 个报「高」风险；
    修复后和值应落在常见区间 14~42（SUM_BAND['七星彩']）。
    """
    from engines.crowd_avoid import SUM_BAND
    lo, hi = SUM_BAND["七星彩"]
    bad = []
    for seed in range(60):
        nums, rep = gen_single("七星彩", seed=seed)
        shape = rep.get("形态", {})
        total = shape.get("和值")
        if total is None or not (lo <= total <= hi):
            bad.append((seed, nums, total))
    assert not bad, "七星彩没做避撞筛选，极端和值漏出来了：%s" % bad[:5]
    # 筛选后不应再出现「高」风险（连号/和值都避开了）
    highs = [s for s in range(60)
             if gen_single("七星彩", seed=s)[1].get("风险") == "高"]
    assert not highs, "七星彩仍报高风险：%s" % highs[:5]


def test_qxc_gen_single_still_valid_7_digits():
    """筛选不能把七星彩格式改坏：仍是 6 位按位数字 + 2 位特别号。"""
    for seed in range(20):
        nums, _ = gen_single("七星彩", seed=seed)
        assert re.fullmatch(r"\d{6}\+\d{2}", nums), (seed, nums)
        front, tail = nums.split("+")
        assert all(0 <= int(ch) <= 9 for ch in front)
        assert 0 <= int(tail) <= 14


# ---------------------------------------------------------------- 显示格式归一
def test_display_crowd_nums_normalizes_qxc():
    """七星彩显示成和其它彩种/开奖号一致的 7 位逗号格式，别再显示 696225+06。"""
    assert mw.display_crowd_nums("七星彩", "696225+06") == "06,09,06,02,02,05,06"
    # 其它彩种原样，不能误伤
    assert mw.display_crowd_nums("双色球", "05,06,12,23,24,29+09") == "05,06,12,23,24,29+09"
    assert mw.display_crowd_nums("福彩3D", "459") == "459"


# ---------------------------------------------------------------- 其余彩种留档
def _fake_tickets():
    return [
        {"date": "2026-12-01", "lot": "七星彩", "nums": "696225+06",
         "risk": "低", "base_period": "2026137"},
        {"date": "2026-12-02", "lot": "大乐透", "nums": "02,10,14,15,22+02,03",
         "risk": "低", "base_period": "2026137"},
        {"date": "2026-12-02", "lot": "七乐彩", "nums": "04,07,08,10,14,15,20",
         "risk": "低", "base_period": "2026138"},
        {"date": "2026-12-03", "lot": "双色球", "nums": "05,06,12,23,24,29+09",
         "risk": "低", "base_period": "2026138"},
    ]


def test_other_lot_archive_brings_back_qxc():
    """今日没开奖的彩种，把最近一注真实留档显示出来，七星彩不再「消失」。"""
    today_rows = [{"彩种": "双色球", "号码": "05,06,12,23,24,29+09", "风险": "低"}]
    rows = mw.build_other_lot_archive_rows(today_rows, tickets=_fake_tickets())
    lots = [r["彩种"] for r in rows]
    assert "七星彩" in lots, "七星彩没出现在其余彩种留档里"
    assert "双色球" not in lots, "今日彩种不该重复出现在留档里"
    qxc = [r for r in rows if r["彩种"] == "七星彩"][0]
    assert qxc["号码"] == "06,09,06,02,02,05,06"  # 归一后的官方格式
    assert qxc["留档日期"] == "2026-12-01"
    assert qxc["下次开奖"], "要写清下次开奖日，用户才知道不是漏了"


def test_other_lot_archive_never_invents_data():
    """没有留档就不编，返回空。"""
    assert mw.build_other_lot_archive_rows([], tickets=[]) == []
    assert mw.build_other_lot_archive_rows(
        [{"彩种": "七星彩"}], tickets=_fake_tickets()) and all(
        r["彩种"] != "七星彩" for r in mw.build_other_lot_archive_rows(
            [{"彩种": "七星彩"}], tickets=_fake_tickets()))


def test_next_draw_text_is_human_readable():
    """下次开奖写成人话（周几 + 日期），daily 写「每天开奖」。"""
    import datetime
    d = datetime.date(2026, 12, 3)  # 周四
    assert "周五" in mw.next_draw_text("七星彩", d)   # 周二/五/日 → 下一个是周五
    assert "每天" in mw.next_draw_text("福彩3D", d)
    assert mw.next_draw_text("不存在的彩种", d) == ""


def test_archive_wired_into_crowd_bar_and_title_explains_today():
    """界面要真的接上留档 + 说明「今日只列开奖彩种」。"""
    src = open(os.path.join(_ROOT, "gui", "main_window.py"), encoding="utf-8").read()
    assert "build_other_lot_archive_rows" in src
    assert "next_draw_text" in src or "今日开奖" in src
    block = src[src.index("def _render_crowd_bar"):src.index("def _refresh_log_data_summary")]
    assert "build_other_lot_archive_rows" in block, "明细渲染没接留档"
    assert "七星彩" in block or "留档" in block


# ---------------------------------------------------------------- 列宽按内容分配
def test_type_column_wide_enough_for_zu_liu_fu_shi():
    """「组六复式」4 个字不能被切半边：type 列定义宽 ≥ 76，分配后也不能更小。"""
    defined = {cid: w for cid, _, w in mw.PRED_TABLE_COLUMNS}
    assert defined["type"] >= 76, "type 列 60px 装不下「组六复式」"
    w = mw.allocate_pred_column_widths(1980)
    assert w["type"] >= 76


def test_wide_columns_not_blown_up_on_maximized_window():
    """最大化窗口里短内容列不该再回到旧设计的虚胖宽度。

    新规则：长列先按内容需要保底，剩余按权重分且号码列封顶 780px；
    开奖日期只装 '2026-12-01'，不该再吃 243px；号码列仍够快乐8 20 个号。
    """
    w = mw.allocate_pred_column_widths(1980)
    # 旧实现实测（avail=1980）：date=243 / matched=243 / scheme=146 / prize=156
    for cid, old_bloat in (("date", 243), ("matched", 243),
                           ("scheme", 146), ("prize", 156)):
        assert w[cid] < old_bloat, (
            "%s 又被撑到 %dpx（旧虚胖 %dpx），内容只需 %dpx" % (
                cid, w[cid], old_bloat, mw.PRED_COL_CONTENT[cid]))
    assert w["nums"] >= mw.PRED_COL_CONTENT["nums"]
    assert max(w.values()) < 800, "不许把某一列单独撑成 839px 那种巨列"


def test_column_widths_fill_available_and_are_deterministic():
    """列宽总和要贴合可用宽度（否则右侧留白 / 被 Tk 乱撑），且幂等。"""
    for avail in (1200, 1600, 1980, 2400):
        w = mw.allocate_pred_column_widths(avail)
        assert w == mw.allocate_pred_column_widths(avail), "同宽度结果不稳定"
        if avail >= 1500:
            # 宽窗口：列宽总和要贴合可用宽度（否则右侧留白 / 被 Tk 乱撑）
            assert sum(w.values()) <= avail, "列宽总和超过可用宽度"
            assert sum(w.values()) >= avail - 80, "右侧留白过大：avail=%d sum=%d" % (
                avail, sum(w.values()))
            # JS-20261207-04：取整余数曾统一给号码列，2400 宽实测 nums=784
            # 顶破 780 硬上限。余数改给末列后，任何宽窗口都必须 ≤780。
            assert w["nums"] <= 780, "号码列被取整余数顶破 780 硬上限：avail=%d nums=%d" % (
                avail, w["nums"])
        # 窄窗口允许超出可用宽度（横向滚动条兜底），但绝不压缩内容
        assert w["nums"] >= mw.PRED_COL_CONTENT["nums"]
        assert w["type"] >= 76


def test_narrow_window_never_truncates_long_numbers():
    avail = 900
    w = mw.allocate_pred_column_widths(avail)
    assert w["nums"] >= mw.PRED_COL_MIN["nums"], "窄窗口把号码列压断了"
    assert w["type"] >= 76, "窄窗口也不能把「组六复式」切掉"


# ---------------------------------------------------------------- 避撞明细铺满
def test_crowd_detail_cols_fills_width_but_never_squeezes():
    """明细列数按宽度算：2048 窗口不再写死 3 列空出 700px，窄窗口自动收拢。

    JS-20261207-01：min_cell 12-03 已由 420 提到 700（JS-20261203-31，用户截图
    「4 格挤成一行看不清」），所以 2008 现在应排 2 列而不是 4 列——测试预期同步。
    """
    assert mw.crowd_detail_cols(2008) == 2, "每格至少 700px，2008 宽只够 2 列"
    assert mw.crowd_detail_cols(1400) == 2
    assert mw.crowd_detail_cols(800) == 1
    assert mw.crowd_detail_cols(0) == 2, "控件未映射时要有兜底"
    assert mw.crowd_detail_cols(99999) <= 6, "不许排成十几列把每格挤没"
    # 幂等
    assert mw.crowd_detail_cols(2008) == mw.crowd_detail_cols(2008)


def test_crowd_detail_relayout_is_wired_and_idempotent():
    """列表数变化要绑 Configure 重排，且方法真的存在（防「绑了没写」启动崩）。"""
    src = open(os.path.join(_ROOT, "gui", "main_window.py"), encoding="utf-8").read()
    assert "def _relayout_crowd_detail" in src
    assert "bind('<Configure>', self._relayout_crowd_detail)" in src
    assert "ncol = crowd_detail_cols" in src
    assert "row=idx // ncol, column=idx % ncol" in src
    # 旧的写死 3 列不能残留
    assert "row=idx // 3, column=idx % 3" not in src


# ---------------------------------------------------------------- 大脑状态可见
def test_brain_status_text_uses_real_state_without_advice():
    """用户「智能大脑好像没用过」→ 窗口显示真实复盘数；边界：不给选号建议。"""
    lots = ("双色球", "大乐透", "福彩3D", "排列三", "七乐彩", "七星彩", "快乐8")
    state = {"total_reviews": 981,
             "strategy_weights": {lot: {} for lot in lots},
             "last_updated": "2026-12-03 06:27:40"}
    txt = mw.build_brain_status_text(state)
    assert "981" in txt and "7 个彩种" in txt and "2026-12-03" in txt
    # 显著性闸门 0 条通过，AI 绝不接打法建议（JS-20261130-07~10）
    assert "建议" not in txt and "预测" not in txt and "推荐" not in txt
    assert mw.build_brain_status_text({}) == "大脑：尚未复盘学习"
    assert mw.build_brain_status_text(None) == "大脑：暂无学习数据"
    assert mw.build_brain_status_text({"total_reviews": "坏值"}) == "大脑：尚未复盘学习"


def test_brain_status_is_wired_into_window():
    """大脑状态要真的在窗口里、启动就有、随 60 秒刷新，且点击有真实入口。"""
    src = open(os.path.join(_ROOT, "gui", "main_window.py"), encoding="utf-8").read()
    assert "_brain_status_label" in src
    assert "def _refresh_brain_status" in src
    assert "def _open_brain_console" in src
    assert "after(850, self._refresh_brain_status)" in src
    assert "self._refresh_brain_status()" in src, "60秒自动刷新要带上大脑状态"
    assert "build_brain_status_text(state, gate_stats)" in src
    assert "CONSOLE_ROUTE" in src, "点击入口走单一真源路由，不硬编码"
