"""Persist complete report instances and read their business-date batches."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from datetime import date, timedelta
from itertools import chain

from .._http import PermissionDenied, http_get
from .client import API, paged
from .parse import newest_rows_per_date


_LEGACY_FILE = re.compile(r"^(\d{4}-\d{2}-\d{2})(?:_(\d+))?\.csv$")
_DATE_FIELDS = ("Date", "Install Day")


class ReportSchemaError(RuntimeError):
    """The report's business-date schema is unrecognized."""


def _rows(body: bytes):
    return csv.DictReader(io.StringIO(body.decode("utf-8-sig")), delimiter="\t", strict=True)


def _manifest(raw, folder):
    path = f"{folder}/manifest.json"
    if not raw.exists(path):
        return None
    try:
        m = json.loads(raw.read(path))
        date.fromisoformat(m["processing_date"])
        count = m["segments"]
        if isinstance(count, int) and count > 0 and all(
            raw.exists(f"{folder}/{part}.csv") for part in range(count)
        ):
            return m
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def fetch_instance(ctx, prefix: str, instance: dict, access: str, *,
                   date_fields: tuple[str, ...] = _DATE_FIELDS,
                   validate_dates: bool = False) -> tuple[dict, bool]:
    """Save segments and commit their manifest only after the full download."""
    instance_id = instance["id"]
    processing = date.fromisoformat(instance["attributes"]["processingDate"]).isoformat()
    batch_id = hashlib.sha256(instance_id.encode()).hexdigest()
    folder = f"{prefix}/instances/{processing}-{batch_id}"
    previous = _manifest(ctx.raw, folder)
    if previous:
        return previous, False

    parts = paged(ctx, f"{API}/analyticsReportInstances/{instance_id}/segments")
    if not parts:
        raise RuntimeError("Apple listed no segments for this report instance")
    # Keep signed URLs out of logs and discard provisional instance files until
    # a manifest proves that every segment belongs to a completed fetch.
    columns, row_count = [], 0
    for part, segment in enumerate(parts):
        try:
            body = http_get(segment["attributes"]["url"])
            rows = _rows(body)
            if not set(date_fields).intersection(rows.fieldnames or []):
                raise ReportSchemaError(f"Unrecognized Apple report header in segment {part + 1}/{len(parts)}")
            if columns and set(columns) != set(rows.fieldnames):
                raise ValueError("inconsistent report columns")
            columns = rows.fieldnames
            for row in rows:
                if None in row or None in row.values():
                    raise ValueError("incomplete report row")
                if validate_dates:
                    value = next((row.get(field) for field in date_fields if row.get(field)), None)
                    if not value:
                        raise ValueError("missing report business date")
                    date.fromisoformat(value)
                row_count += 1
            ctx.raw.write(f"{folder}/{part}.csv", body)
        except PermissionDenied:
            raise PermissionDenied(f"Apple denied access to report segment {part + 1}/{len(parts)}") from None
        except ReportSchemaError:
            raise
        except (RuntimeError, OSError, ValueError, KeyError, csv.Error):
            raise RuntimeError(f"Could not store Apple report segment {part + 1}/{len(parts)}") from None

    manifest = {"processing_date": processing, "segments": len(parts), "rows": row_count,
                "access": access, "columns": columns}
    ctx.raw.write(f"{folder}/manifest.json", json.dumps(manifest))
    return manifest, True


def read_report(raw, prefix: str, legacy_dates: dict, *, purchase_days: set[str] | None = None,
                date_fields: tuple[str, ...] = _DATE_FIELDS, include_processing: bool = False):
    """Read complete batches, including pre-0.6.0 files named by date and segment."""
    legacy: dict[str, dict[int, str]] = {}
    batches = []
    for path in raw.list(f"{prefix}/"):
        relative = path.removeprefix(f"{prefix}/")
        if match := _LEGACY_FILE.fullmatch(relative):
            day, segment = match.groups()
            legacy.setdefault(day, {})[int(segment or 0)] = path
        elif relative.startswith("instances/") and relative.endswith("/manifest.json"):
            folder = path.rsplit("/", 1)[0]
            if instance := _manifest(raw, folder):
                files = [f"{folder}/{i}.csv" for i in range(instance["segments"])]
                # If both sources have equal processing dates, prefer ongoing data.
                priority = 2 if instance.get("access") == "ONGOING" else 1
                batches.append((instance["processing_date"], priority, files, instance.get("access")))
    for day, parts in legacy.items():
        metadata = legacy_dates.get(day)
        expected = metadata.get("segments", len(parts)) if isinstance(metadata, dict) else len(parts)
        if not isinstance(expected, int) or set(parts) != set(range(expected)):
            continue
        # Prefer manifests over legacy files when a historical instance was fetched again.
        batches.append((day, 0, [parts[i] for i in range(expected)], None))

    def batch_rows(processed: str, paths: list[str], access: str | None):
        rows = chain.from_iterable(_rows(raw.read(path)) for path in paths)
        if purchase_days is None:
            if include_processing:
                yield from ({**row, "_processing_date": processed, "_access": access} for row in rows)
            else:
                yield from rows
            return
        # Purchases are final two dates after the events. The dated ONGOING
        # instance proves coverage of that finalized date even if it had no
        # purchases. Snapshots only prove dates with a reported record.
        try:
            through = date.fromisoformat(processed) - timedelta(days=2)
        except ValueError:
            return
        final_day = through.isoformat()
        found_final_day = False
        for row in rows:
            day = row.get("Date") or ""
            if day and day != "Date":
                if day <= final_day:
                    purchase_days.add(day)
                found_final_day |= day == final_day
            yield row
        if access == "ONGOING":
            purchase_days.add(final_day)
            if not found_final_day:
                yield {"Date": final_day, "Purchases": "0", "Proceeds in USD": "0", "Sales in USD": "0",
                       "_covered_only": True}

    return newest_rows_per_date(
        ((processed, batch_rows(processed, paths, access))
         for processed, _, paths, access in sorted(batches)),
        date_fields=date_fields,
    )
