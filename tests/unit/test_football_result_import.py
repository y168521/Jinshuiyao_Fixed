# -*- coding: utf-8 -*-
"""足彩赛果导入器的双向回归（JS-20261213-14）。

这是"人工可核验数据"的唯一入库通道，宁可拒收也不能让假数据/错行混进回测素材：
  · 正向：合法行能进、幂等（重复导入不重复）
  · 反向：比分与胜平负矛盾 / 来源不可核验 / 同名冲突 → 必须拒收且一个字节都不写
"""
import csv
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from tools import football_result_import as imp  # noqa: E402

EXISTING = [
    {"match_id": "REAL_0001", "home": "利物浦", "away": "伯恩茅斯", "league": "英超",
     "match_time": "2025-08-16", "result": "主胜", "score": "4-2",
     "collected_at": "2026-07-28", "source": "premierleague.com"},
]

FIELDS = ["match_time", "home", "away", "result", "score", "source", "league"]


def _write_csv(path, rows, fields=FIELDS):
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow(r)
    return str(path)


def _seed_target(path, rows=EXISTING):
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=imp.HEADER)
        w.writeheader()
        for r in rows:
            w.writerow(r)
    return str(path)


def _count(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        return len(list(csv.DictReader(f)))


def _good_row(**kw):
    row = {"match_time": "2026-09-06", "home": "曼城", "away": "切尔西",
           "result": "主胜", "score": "3-1", "source": "premierleague.com 2026-09-07", "league": "英超"}
    row.update(kw)
    return row


def test_valid_row_is_imported(tmp_path, capsys):
    target = _seed_target(tmp_path / "matches_real.csv")
    src = _write_csv(tmp_path / "in.csv", [_good_row()])
    rc = imp.main(["--input", src, "--apply", "--csv", target])
    assert rc == 0
    assert _count(target) == 2
    rows, _ = imp.load_existing(target)
    new = rows[-1]
    assert new["match_id"] == "REAL_0002"
    assert new["score"] == "3-1" and new["result"] == "主胜"


def test_dry_run_does_not_write(tmp_path):
    target = _seed_target(tmp_path / "matches_real.csv")
    src = _write_csv(tmp_path / "in.csv", [_good_row()])
    assert imp.main(["--input", src, "--csv", target]) == 0
    assert _count(target) == 1, "默认预演绝不能落盘"


def test_idempotent_second_import(tmp_path):
    target = _seed_target(tmp_path / "matches_real.csv")
    src = _write_csv(tmp_path / "in.csv", [_good_row()])
    assert imp.main(["--input", src, "--apply", "--csv", target]) == 0
    assert imp.main(["--input", src, "--apply", "--csv", target]) == 0
    assert _count(target) == 2, "同一场同一比分重复导入不应增加行"


def test_score_result_mismatch_rejected(tmp_path, capsys):
    target = _seed_target(tmp_path / "matches_real.csv")
    src = _write_csv(tmp_path / "in.csv", [_good_row(score="1-3")])
    assert imp.main(["--input", src, "--apply", "--csv", target]) == 2
    assert _count(target) == 1
    assert "矛盾" in capsys.readouterr().out


@pytest.mark.parametrize("bad_source", ["估算的", "模拟数据", "测试数据", "TODO", "占位"])
def test_unverifiable_source_rejected(tmp_path, bad_source):
    target = _seed_target(tmp_path / "matches_real.csv")
    src = _write_csv(tmp_path / "in.csv", [_good_row(source=bad_source)])
    assert imp.main(["--input", src, "--apply", "--csv", target]) == 2
    assert _count(target) == 1


def test_conflict_with_existing_aborts(tmp_path, capsys):
    """同一场已有 4-2，新给 3-1 → 必须中止且不覆盖历史。"""
    target = _seed_target(tmp_path / "matches_real.csv")
    src = _write_csv(tmp_path / "in.csv", [_good_row(
        match_time="2025-08-16", home="利物浦", away="伯恩茅斯", result="主胜", score="3-1")])
    assert imp.main(["--input", src, "--apply", "--csv", target]) == 2
    rows, _ = imp.load_existing(target)
    assert rows[0]["score"] == "4-2"


def test_missing_column_rejected(tmp_path, capsys):
    target = _seed_target(tmp_path / "matches_real.csv")
    src = _write_csv(tmp_path / "in.csv", [_good_row()], fields=FIELDS[:-2])  # 少 score/source
    assert imp.main(["--input", src, "--apply", "--csv", target]) == 2
    assert "缺少列" in capsys.readouterr().out


def test_bad_date_rejected(tmp_path):
    target = _seed_target(tmp_path / "matches_real.csv")
    src = _write_csv(tmp_path / "in.csv", [_good_row(match_time="2026/9/6 20:00")])
    assert imp.main(["--input", src, "--apply", "--csv", target]) == 2


def test_backup_created_on_apply(tmp_path):
    target = _seed_target(tmp_path / "matches_real.csv")
    src = _write_csv(tmp_path / "in.csv", [_good_row()])
    assert imp.main(["--input", src, "--apply", "--csv", target]) == 0
    backups = [n for n in os.listdir(tmp_path) if n.startswith("matches_real.csv.bak_")]
    assert backups, "写盘前必须备份原素材"


def test_template_has_required_columns(tmp_path):
    out = tmp_path / "tpl.csv"
    assert imp.main(["--template", str(out)]) == 0
    with open(out, encoding="utf-8-sig", newline="") as f:
        header = next(csv.reader(f))
    for col in imp.REQUIRED:
        assert col in header
