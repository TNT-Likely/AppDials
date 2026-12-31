"""Bounded imports of aggregate rows from the three linked channels."""

from __future__ import annotations

import csv
import io
import json
from datetime import date, timezone
from decimal import Decimal, InvalidOperation
from itertools import islice
from math import isfinite

from ..models import Series

IMPORTS = {
    "apple_install_history": ("apple", "App Store 安装历史", ("date", "metric", "territory", "version"), ("value",)),
    "play_console_export": ("play", "Play Console 报表", ("date", "metric", "country", "version"), ("value",)),
    "github_sponsors": ("github", "GitHub Sponsors", ("date", "event", "currency", "tier"), ("amount", "count")),
}
MAX_BYTES = 2_000_000
MAX_ROWS = 20_000


def supports_import(reader, kind: str) -> bool:
    provider = IMPORTS[kind][0]
    return bool({"apple": reader.apple_id, "play": reader.play_package, "github": reader.main_repo}[provider])


def _series_key(app, kind: str) -> str:
    return f"report_import:{app.id}:{kind}"


def _stored(db, app, kind: str):
    series = db.query(Series).filter_by(key=_series_key(app, kind), app_id=app.id).one_or_none()
    return series, json.loads(series.payload) if series else []


def imported_datasets(db, app, reader):
    for kind, (provider, label, dims, metrics) in IMPORTS.items():
        if not supports_import(reader, kind):
            continue
        series, records = _stored(db, app, kind)
        seen_at = series.updated_at.replace(tzinfo=timezone.utc).isoformat() if series else None
        info = {
            "id": f"import:{kind}", "key": kind, "provider": provider, "collector": None,
            "name": label, "status": "ok" if records else "waiting",
            "through": series.latest_date if series else None, "expected_lag_days": None,
            "mode": "import", "can_refresh": False, "last_checked": seen_at, "last_success": seen_at,
            "run_id": None, "rebuild_status": None, "record_count": len(records), "detail": None,
            "import_fields": [*dims, *metrics],
        }
        yield info, [(None, {"records": records})]


def _invalid_json_number(_value: str):
    raise ValueError("JSON 数值必须有限。")


def parse_report(kind: str, payload: bytes, filename: str) -> list[dict]:
    """Read the documented aggregate format and retain only allowlisted fields."""
    if not payload or len(payload) > MAX_BYTES:
        raise ValueError("报告为空或超过 2 MB。")
    _, _, dimensions, metrics = IMPORTS[kind]
    try:
        data = payload.decode("utf-8-sig")
    except UnicodeError as exc:
        raise ValueError("使用 UTF-8 编码的报告。") from exc
    if filename.lower().endswith(".json"):
        try:
            raw = json.loads(data, parse_float=str, parse_constant=_invalid_json_number)
        except RecursionError as exc:
            raise ValueError("JSON 报告嵌套过深。") from exc
    else:
        reader = csv.DictReader(io.StringIO(data, newline=""), strict=True)
        columns = reader.fieldnames or []
        if len(set(columns)) != len(columns):
            raise ValueError("CSV 列名应唯一。")
        raw = list(islice(reader, MAX_ROWS + 1))
    if not isinstance(raw, list) or not 0 < len(raw) <= MAX_ROWS:
        raise ValueError("报告需包含 1 至 20,000 行。")

    rows = []
    seen = set()
    for index, candidate in enumerate(raw, 1):
        try:
            row = _normalize_row(candidate, dimensions, metrics)
            key = _row_key(row, dimensions)
            if key in seen:
                raise ValueError("请先把相同日期和维度的记录汇总为一行。")
        except (ValueError, InvalidOperation) as exc:
            raise ValueError(f"第 {index} 行：{exc}") from exc
        seen.add(key)
        rows.append(row)
    return rows


def _normalize_row(candidate, dimensions: tuple[str, ...], metrics: tuple[str, ...]) -> dict:
    if not isinstance(candidate, dict):
        raise ValueError("需要字段对象。")
    parts: dict[str, str] = {}
    for key in (*dimensions, *metrics):
        value = candidate.get(key)
        if value is not None and (type(value) not in (str, int, float)
                                  or isinstance(value, float) and not isfinite(value)):
            raise ValueError("字段需为文本或有限数值。")
        text = "" if value is None else str(value)
        if len(text) > 120 or any(ord(char) < 32 or ord(char) == 127 for char in text):
            raise ValueError("字段过长或包含控制字符。")
        parts[key] = text.strip()
    try:
        day = date.fromisoformat(parts["date"])
    except ValueError as exc:
        raise ValueError("日期需要 YYYY-MM-DD 格式。") from exc
    if day.isoformat() != parts["date"] or not parts[dimensions[1]]:
        raise ValueError("缺少标准日期或指标名称。")
    row = {key: parts[key] for key in dimensions if parts[key]}
    if "currency" in dimensions and (parts["currency"] or parts.get("amount")):
        currency = parts["currency"].upper()
        if len(currency) != 3 or not currency.isascii() or not currency.isalpha():
            raise ValueError("币种需要填写三字母代码。")
        row["currency"] = currency
    for key in metrics:
        if not parts[key]:
            continue
        value = Decimal(parts[key])
        if not value.is_finite() or value.copy_abs() > 10**15:
            raise ValueError("数值超出范围。")
        if key == "count" and (value < 0 or value != value.to_integral_value()):
            raise ValueError("次数需要非负整数。")
        number = int(value) if key == "count" else float(value)
        if number == 0 and value != 0:
            raise ValueError("数值超出范围。")
        row[key] = number
    if not any(key in row for key in metrics):
        raise ValueError("至少提供一列数值。")
    return row


def _row_key(row: dict, dimensions: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(row.get(key, "") for key in dimensions)


def save_report(db, app, kind: str, rows: list[dict]) -> int:
    """Replace corrected aggregate rows and keep disjoint dates on repeat imports."""
    dimensions = IMPORTS[kind][2]
    series, previous = _stored(db, app, kind)
    merged = {_row_key(row, dimensions): row for row in previous}
    merged.update({_row_key(row, dimensions): row for row in rows})
    if len(merged) > MAX_ROWS:
        raise ValueError("该报告累计超过 20,000 行。")
    if series is None:
        series = Series(key=_series_key(app, kind), app_id=app.id)
        db.add(series)
    series.payload = json.dumps([merged[key] for key in sorted(merged, reverse=True)], ensure_ascii=False)
    series.latest_date = max(row["date"] for row in merged.values())
    db.commit()
    return len(merged)
