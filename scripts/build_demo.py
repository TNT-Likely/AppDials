"""Regenerate browser fixtures exclusively from a temporary fictional installation."""

import json
import logging
from argparse import Namespace
from tempfile import TemporaryDirectory

import seed_sample as sample
from fastapi.testclient import TestClient


def generate():
    from src.main import app
    from src.services.dashboard.slices import BOARD_KEYS

    logging.disable(logging.INFO)
    client = TestClient(app)
    client.post("/api/auth/login", json={"password": "sample-only"}).raise_for_status()

    def get(path, **params):
        response = client.get("/api/" + path, params=params)
        response.raise_for_status()
        return response.json()

    def write(name, data):
        path = sample.ROOT / "web" / "src" / "demo" / (name + ".json")
        path.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n")

    apps = get("boards/apps")
    assert [row["key"] for row in apps] == ["orbit-notes", "inkwell", "tide-tracker", "hex-notes"]
    periods = {cadence: get("reports/periods", cadence=cadence)[:4] for cadence in ("weekly", "monthly")}
    write("index", dict(apps=apps, portfolio=get("portfolio"), periods=periods,
                        inbox=get("inbox", state="all", limit=100)))
    for row in apps:
        key = row["key"]
        boards = {name: get("boards/" + name, app=key) for name in ["meta", *BOARD_KEYS]}
        daily = get("data/export", app=key, start=sample.day(sample.START), end=sample.day(0), format="json")
        observations = {}
        for release in boards["releases"].get("retrospective", []):
            source, version = release["source"], release["version"]
            for days in (1, 3, 7, 14):
                observations[f"{source}/{version}/{days}"] = get(
                    "releases/observation", app=key, source=source, version=version, days=days)
        reports = {}
        for cadence, choices in periods.items():
            for choice in choices:
                path = f"reports/{cadence}/{choice['key']}"
                for lang in ("en", "zh"):
                    reports[f"{path}/{lang}"] = get(path, app=key, lang=lang, legacy=False)
        events = get("releases/events", app=key)
        catalog = get("data/catalog", app=key)
        catalog_records = {}
        for dataset in catalog["datasets"]:
            dataset["can_refresh"] = False
            if dataset["status"] == "disabled":
                dataset["status"] = "ok" if dataset["through"] or dataset["record_count"] else "waiting"
            if dataset["record_count"]:
                preview = get("data/catalog/records", app=key, dataset=dataset["id"], limit=50)
                preview["total"] = dataset["record_count"] = len(preview["rows"])
                catalog_records[dataset["id"]] = preview
        write(key, dict(boards=boards, daily=daily, observations=observations, reports=reports, events=events,
                        catalog=catalog, catalog_records=catalog_records))


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        sample.seed(Namespace(data_dir=directory, password="sample-only", webhook=None, serve=None))
        generate()
