# -*- coding: utf-8 -*-
"""知识卡 archive/skill 失衡闸门（JS-20261204-06 P5）。

实测：440 张卡里 archive 365（83%）、skill 只有 75（17%）——大量原始记录
被"提取"了，却从未被"提炼"成可执行知识。数字本身是长期存量，不能因为
今天才发现就天天拦提交（闸门天天红必然被绕过，见 JS-20261203-05 教训）。

两段式设计：
  1. 提交门禁（本模块 + check_consistency）：棘轮基线，只拦**继续恶化**；
     基线随改善自动下调，永远不回头。
  2. 每日巡检（proactive_audit）：持续以 WARN 提醒"83% 是归档卡"这个结构问题，
     直到比例降到健康线以下。

边界：知识库不存在/空库视为"还没数据"，恒绿；skill 为 0 但总量 >0 视为
加工完全断层，直接报红。
"""
from __future__ import annotations

import json
import os
import time

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(BASE_DIR, "knowledge", "mirofish_db.json")
BASELINE_PATH = os.path.join(
    BASE_DIR, "金水谣数据", "knowledge_store", "card_balance_baseline.json")

ARCHIVE_WARN_RATIO = 0.80     # 每日巡检提示线：超过即结构失衡
WORSEN_TOLERANCE = 0.01       # 提交门禁：比基线恶化超过 1 个百分点才拦

# JS-20261206-02：自然衰减归档 vs 只归档不提炼，必须分开。
# 卡片 effectiveness 衰减到下限、且带 decay_archive 标记 → 系统正常新陈代谢，
# 不算"加工偷懒"。没有这个标记的 archive 增长才是要拦的。
DECAY_EFFECTIVENESS_MAX = 15  # 低于等于此值视为衰减到下限（与 memory_decay 阈值一致）
DECAY_MARKER_KEYS = ("decay_archive", "archived_by_decay")


def measure(base_dir=BASE_DIR):
    """现算知识卡分布——数量类结论是快照，绝不照抄文档。"""
    db_path = os.path.join(base_dir, "knowledge", "mirofish_db.json")
    if not os.path.isfile(db_path):
        return {"total": 0, "archive": 0, "skill": 0, "ratio": 0.0}
    try:
        with open(db_path, "r", encoding="utf-8") as f:
            cards = json.load(f).get("cards", [])
    except Exception:
        # 库读不出来不能静默当空库放行
        return {"total": -1, "archive": 0, "skill": 0, "ratio": 0.0,
                "error": "知识库无法解析"}
    total = len(cards)
    archives = [c for c in cards if c.get("category") == "archive"]
    archive = len(archives)
    skill = sum(1 for c in cards if c.get("category") == "skill")
    # 衰减归档：有明确标记、且 effectiveness 确已衰减到下限。
    # 两个条件都要满足，防止拿"衰减"当挡箭牌掩盖真恶化。
    decay_archived = sum(
        1 for c in archives
        if any(c.get(k) for k in DECAY_MARKER_KEYS)
        and isinstance(c.get("effectiveness"), (int, float))
        and c["effectiveness"] <= DECAY_EFFECTIVENESS_MAX)
    return {"total": total, "archive": archive, "skill": skill,
            "decay_archived": decay_archived,
            "ratio": round(archive / total, 4) if total else 0.0}


def evaluate_balance(stats, baseline):
    """纯函数：给定分布和基线，返回需要拦截的问题列表。"""
    alerts = []
    if stats.get("error"):
        return ["KB-BALANCE: %s → 不能按空库放行" % stats["error"]]
    total = int(stats.get("total") or 0)
    if total <= 0:
        return alerts                      # 空库 = 还没数据，恒绿
    archive = int(stats.get("archive") or 0)
    skill = int(stats.get("skill") or 0)
    ratio = archive / total
    if skill == 0:
        alerts.append(
            "KB-BALANCE: %d 张知识卡里 skill 为 0 —— 知识加工完全断层，"
            "一条都没提炼成可执行知识" % total)
    if baseline and baseline.get("archive_ratio") is not None:
        prev = float(baseline["archive_ratio"])
        # JS-20261206-02：只把"无法用自然衰减解释的那部分上升"算作恶化。
        # 一张衰减归档卡对占比的影响 = 1/total；N 张就是 N/total。
        # 若上升幅度 <= 衰减归档能解释的幅度 → 健康的新陈代谢，放行。
        # 这样闸门仍拦"新经验直接归档不提炼"，但不误伤衰减机制。
        decay_explainable = int(stats.get("decay_archived") or 0) / max(total, 1)
        rise = ratio - prev
        unexplained = rise - decay_explainable
        if unexplained > WORSEN_TOLERANCE:
            alerts.append(
                "KB-BALANCE: archive 占比从 %.1f%% 恶化到 %.1f%%（扣除 %d 张自然衰减归档后"
                "仍有 %.1f 个百分点无法解释，阈值 %.0f）"
                " → 先把新经验提炼成 skill，别只做归档"
                % (prev * 100, ratio * 100,
                   int(stats.get("decay_archived") or 0),
                   unexplained * 100, WORSEN_TOLERANCE * 100))
    return alerts


def _read_baseline(base_dir=BASE_DIR):
    path = os.path.join(base_dir, "金水谣数据", "knowledge_store",
                        "card_balance_baseline.json")
    if not os.path.isfile(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def _write_baseline(stats, base_dir=BASE_DIR):
    path = os.path.join(base_dir, "金水谣数据", "knowledge_store",
                        "card_balance_baseline.json")
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"archive_ratio": stats["ratio"],
                       "total": stats["total"],
                       "archive": stats["archive"],
                       "skill": stats["skill"],
                       "updated_at": time.strftime("%Y-%m-%d %H:%M:%S")},
                      f, ensure_ascii=False, indent=2)
        return True
    except Exception:
        return False


def check(base_dir=BASE_DIR):
    """返回 (stats, alerts, advisory)。advisory 给每日巡检用，不阻断提交。"""
    stats = measure(base_dir)
    baseline = _read_baseline(base_dir)
    alerts = evaluate_balance(stats, baseline)
    if stats.get("total", 0) > 0:
        # 首次建档，或占比改善（棘轮：只降不升）→ 更新基线，不报红
        if baseline is None or stats["ratio"] < float(
                baseline.get("archive_ratio", 1.0)):
            if not _write_baseline(stats, base_dir):
                alerts.append("KB-BALANCE: 基线无法落盘，棘轮守卫失效 → 检查目录权限")
    advisory = ""
    if stats.get("error"):
        advisory = stats["error"]
    elif stats["total"] > 0 and stats["ratio"] > ARCHIVE_WARN_RATIO:
        advisory = ("知识卡失衡：%d 张里 archive %d（%.1f%%）、skill 仅 %d —— "
                    "大量记录只归档未提炼，优先把高价值归档升级为 skill"
                    % (stats["total"], stats["archive"], stats["ratio"] * 100,
                       stats["skill"]))
    return stats, alerts, advisory


if __name__ == "__main__":
    st, alerts, advisory = check()
    print("知识卡：总 %d / archive %d / skill %d / 占比 %.1f%%"
          % (st["total"], st["archive"], st["skill"], st["ratio"] * 100))
    if advisory:
        print("[WARN] " + advisory)
    for a in alerts:
        print("[FAIL] " + a)
    raise SystemExit(1 if alerts else 0)
