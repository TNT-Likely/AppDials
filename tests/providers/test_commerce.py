"""App Store business-day totals, refunds and independent acquisition dimensions."""

from appdials_providers.apple.parse import parse_analytics_raw
from src.services.dashboard.build import _acquisition, _purchases
from src.services.dashboard.slices import slice_payload


def test_refunds_survive_netting_and_product_names_do_not_merge_skus():
    def line(product, quantity, sales, proceeds):
        return {"Date": "2026-11-30", "Content Name": "Premium", "Content Apple Identifier": product,
                "Purchases": quantity, "Sales in USD": sales, "Proceeds in USD": proceeds}

    rows = [
        line("20", "3", "15", "12"),
        line("20", "-1", "-5", "-4"),
        line("20", "0", "-1.20", "-0.80"),
        line("21", "1", "10", "8"),
        {"Date": "2026-12-01", "_covered_only": True},
        {**line("20", "1", "5", "4"), "Date": "2026-12-02"},
    ]
    parsed = parse_analytics_raw(lambda name: rows if name == "App_Store_Purchases_Standard" else [])
    parsed["purchases_complete_days"] = ["2026-11-30", "2026-12-01"]
    revenue = _purchases(parsed)
    net, empty_day, provisional = revenue["daily"]
    assert net == {"date": "2026-11-30", "complete": True, "purchases": 3, "refunds": 1,
                   "sales_usd": 18.8, "proceeds_usd": 15.2, "partial_refund_usd": -1.2,
                   "adjustment_sales_usd": -6.2, "adjustment_proceeds_usd": -4.8}
    assert empty_day["complete"] and empty_day["purchases"] == empty_day["sales_usd"] == 0
    assert not provisional["complete"] and provisional["sales_usd"] == 5
    assert [(p["date"], p["product_id"], p["sales_usd"]) for p in revenue["products"]] == [
        ("2026-11-30", "20", 8.8), ("2026-11-30", "21", 10), ("2026-12-02", "20", 5),
    ]
    assert revenue["products"][0]["refunds"] == 1
    assert revenue["products"][0]["partial_refund_usd"] == -1.2
    boards = slice_payload({"purchases": revenue})
    assert boards["revenue"]["purchases"] == revenue
    assert "products" not in boards["overview"]["purchases"]
    assert all("purchases" not in board for key, board in boards.items() if key not in ("revenue", "overview"))


def test_old_purchase_totals_do_not_invent_refunds_or_product_dates():
    revenue = _purchases({"purchases_daily": [{"date": "2026-08-01", "purchases": 1, "proceeds_usd": 1}],
                          "purchase_items": [{"name": "Premium", "proceeds_usd": 1, "purchases": 1}],
                          "purchases_complete_days": ["2026-08-01", "2026-08-03"]})
    assert not revenue["has_product_detail"] and not revenue["products"]
    first, zero = revenue["daily"]
    assert first["proceeds_usd"] == 1
    assert first["refunds"] is first["sales_usd"] is first["adjustment_proceeds_usd"] is None
    assert zero["date"] == "2026-08-03" and zero["complete"] and zero["proceeds_usd"] == 0
    assert [entry["date"] for entry in revenue["daily"]] == ["2026-08-01", "2026-08-03"]


def test_replaying_corrected_purchase_files_preserves_missing_sales_and_rounds_per_item(tmp_path):
    from appdials_providers.apple.analytics_files import read_report
    from src.services.stores import FsRawStore

    raw = FsRawStore(tmp_path)
    report = "App_Store_Purchases_Standard"
    header = "Date\tItem Identifier\tItem Name\tPurchases\tProceeds in USD\n"
    raw.write(f"analytics/{report}/2026-11-09.csv", header + "2026-11-08\tA\tOld\t8\t99\n")
    raw.write(f"analytics/{report}/2026-11-10.csv", header +
              "2026-11-08\tA\tMonthly%20plan\t2\t1.004\n"
              "2026-11-08\tA\tMonthly%20plan\t1\t0.004\n"
              "2026-11-08\tB\tBasic\t1\t0.005\n")
    complete = set()
    parsed = parse_analytics_raw(lambda name: read_report(
        raw, f"analytics/{name}", {}, purchase_days=complete) if name == report else [])
    board = _purchases({**parsed, "purchases_complete_days": sorted(complete)})
    day, = board["daily"]
    assert day["complete"] and day["purchases"] == 4 and day["proceeds_usd"] == 1.02
    assert day["sales_usd"] is day["partial_refund_usd"] is day["adjustment_sales_usd"] is None
    assert [(p["name"], p["proceeds_usd"]) for p in board["products"]] == [
        ("Monthly plan", 1.01), ("Basic", .01),
    ]


def test_acquisition_separates_download_types_and_matches_each_projection():
    def line(day, region, source, count, kind="First-time download"):
        return {"Date": day, "Source Type": source, "Territory": region,
                "Download Type": kind, "Counts": str(count)}

    before, after = "2026-02-28", "2026-03-01"
    rows = [line(before, "US", "App Store search", 10), line(before, "JP", "App Store browse", 20),
            line(before, "GB", "", 18), line(after, "US", "App Store search", 90),
            line(after, "JP", "App Store browse", 55), line(after, "GB", "", 3),
            line(after, "JP", "App Store search", 3, "Redownload"),
            line(after, "JP", "App Store search", 2, "Auto-update"),
            line(after, "JP", "App Store search", 1, "Manual update"),
            line(after, "JP", "App Store search", 6, "Restore")]
    parsed = parse_analytics_raw(lambda name: rows if name == "App_Downloads_Standard" else [])
    board = _acquisition(parsed, [{"date": after, "value": 999, "by_country": {"US": 999}}])
    assert board["report"] == "downloads"
    old, new = board["days"]
    assert [new["first"]["regions"][code] - old["first"]["regions"][code]
            for code in ("US", "JP", "GB")] == [80, 35, -15]
    assert new["first"]["sources"]["未知"] == 3
    for dimension in ("regions", "sources"):
        assert sum(new["first"][dimension].values()) - sum(old["first"][dimension].values()) == 100
        assert sum(new["redownloads"][dimension].values()) == 3
        assert sum(new["updates"][dimension].values()) == 3
        assert sum(new["other"][dimension].values()) == 6
    legacy = _acquisition({}, [{"date": before, "value": 15, "by_country": {"US": 12}}])
    assert legacy == {"report": "sales", "days": [{"date": before, "first": {"regions": {"US": 12, "未知": 3}}}]}
