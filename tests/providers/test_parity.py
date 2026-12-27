"""离线 parity：用仓库里的真实 raw 重放新解析器，比对迁移前的状态文件。

只在真实数据存在时跑（CI 没有 data/，自动跳过）。这是 R1（静默回归）的主防线：
解析改坏了不会报错，只会让某个数字悄悄变小。
"""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent.parent
HAS_DATA = (REPO / "data" / "raw" / "apple" / "sales").exists()

pytestmark = pytest.mark.skipif(not HAS_DATA, reason="Requires local legacy report fixtures")


def test_sales_parse_parity():
    from appdials_providers.apple.parse import parse_sales_tsv, sales_entry_metrics

    old = json.loads((REPO / "data/apple/sales_daily.json").read_text())["days"]
    checked = 0
    for tsv in sorted((REPO / "data/raw/apple/sales").glob("*.tsv")):
        day = tsv.stem
        if day not in old or old[day].get("_empty"):
            continue
        parsed = parse_sales_tsv(tsv.read_text())
        assert parsed.keys() == old[day].keys(), f"{day} report identifiers differ"
        for app_id, original in old[day].items():
            expected = sales_entry_metrics(original)
            actual = parsed[app_id]
            assert actual.keys() == expected.keys(), f"{day} sales fields differ"
            for field in expected:
                # Legacy exports mixed unknown product types into downloads and
                # lacked a territory by type breakdown. Check the territory totals
                # only when the old breakdown can still be interpreted.
                if field == "by_country" and (expected["unknown_by_type"] or "FI1" in expected["by_type"]):
                    continue
                assert actual[field] == expected[field], f"{day} {field} differs"
        checked += 1
    assert checked > 200, "样本量异常，parity 没有真的跑到"


def test_analytics_parse_parity():
    from appdials_providers.apple.parse import newest_rows_per_date, parse_analytics_raw

    base = REPO / "data/raw/apple/analytics"

    def read_rows(report):
        folder = base / report
        if not folder.exists():
            return []
        return newest_rows_per_date(
            (p.name, csv.DictReader(io.StringIO(p.read_text(encoding="utf-8",
                                                            errors="replace")),
                                    delimiter="\t"))
            for p in sorted(folder.glob("*.csv")))

    new = parse_analytics_raw(read_rows)
    old = json.loads((REPO / "data/apple/analytics/series.json").read_text())
    old.pop("_updated_at", None)
    # Per-row payers cannot be summed into unique paying users.
    for row in old.get("purchases_daily", []):
        row.pop("paying_users", None)

    # 两处 0.1.3 的有意口径变更，旧管线快照不再是逐字节基准：
    #  1) 多实例快照去重——苹果自 2026-07-28（数据日）起同一数据日重复投递在
    #     多份实例里，旧管线重复累加 → 只对单实例时代（≤ 07-27）严格比对
    #  2) 安装剔除被记成 Install 事件的更新 → 改验守恒：安装+更新 == 旧口径安装
    # download_dimensions 是全窗口聚合、旧快照已被重复计数污染，跳过
    # （两处解析正确性都有 test_pitfalls 的合成用例守着）
    CUTOFF = "2026-07-27"

    def trim(rows):
        def day(r):
            return r.get("date") or r.get("download_date") or ""
        out = []
        for r in rows:
            if not day(r) or day(r) > CUTOFF:
                continue
            if isinstance(r.get("days"), list):   # cohort 的活动序列也伸进多实例时代
                r = {**r, "days": [x for x in r["days"] if x.get("date", "") <= CUTOFF]}
            out.append(r)
        return out

    new.pop("download_dimensions")
    old.pop("download_dimensions")
    new_ide = trim(new.pop("install_delete_daily"))
    old_ide = trim(old.pop("install_delete_daily"))
    # 只要求旧字段不静默变化；新增字段（如 0.2.1 的 opt_in_daily）不算回归
    assert set(old) <= set(new), f"旧字段丢了：{set(old) - set(new)}"
    for key in old:      # 逐个旧字段比对；新增字段不在基准里，跳过
        assert trim(new[key]) == trim(old[key]), f"{key} 在单实例时代出现差异"
    assert len(new_ide) > 200, "样本量异常，parity 没有真的跑到"
    assert [r["date"] for r in new_ide] == [r["date"] for r in old_ide]
    for n, o in zip(new_ide, old_ide):
        assert n["delete"] == o["delete"], f"{n['date']} 卸载数变了"
        assert n["install"] + n["update_installs"] == o["install"], \
            f"{n['date']} 安装+更新不守恒"


def test_play_parse_parity():
    from appdials_providers.play.parse import parse_gcs_reports, rows_from_csv_text

    praw = REPO / "data/raw/play"

    def read_rows(kind, dim):
        folder = praw / kind
        if not folder.exists():
            return []
        rows = []
        for p in sorted(folder.glob(f"*_{dim}.csv")):
            rows += rows_from_csv_text(p.read_text(encoding="utf-8", errors="replace"))
        return rows

    new = parse_gcs_reports(read_rows)
    new.pop("_updated_at", None)
    old = json.loads((REPO / "data/play/series.json").read_text())
    old.pop("_updated_at", None)
    # 同苹果侧：只要求旧字段不静默变化，新增字段（0.2.1 的 rating_dimensions）不算回归
    assert set(old) <= set(new), f"旧字段丢了：{set(old) - set(new)}"
    for key in old:
        assert new[key] == old[key], f"{key} 与迁移前不一致"
