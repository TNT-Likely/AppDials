"""Upgrade a synthetic pre-rename volume and restore both backup formats."""

import base64
import hashlib
import json
import os
import tarfile
from unittest.mock import patch

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import create_engine
from sqlalchemy.orm import Session


def test_legacy_settings_and_database_selection(tmp_path):
    from src.config import Settings

    old_db = tmp_path / "beemetrics.db"
    old_db.touch()
    old_key = os.urandom(32).hex()
    with patch.dict(os.environ, {"BEEMETRICS_DATA_DIR": str(tmp_path),
                                 "BEEMETRICS_SECRET_KEY": old_key}, clear=True):
        settings = Settings(_env_file=None)
        assert settings.database_url == f"sqlite:///{old_db}"
        assert settings.secret_key == old_key

        current = tmp_path / "appdials.db"
        current.touch()
        assert settings.database_url == f"sqlite:///{current}"
        os.environ["BEEMETRICS_DATABASE_URL"] = f"sqlite:///{old_db}"
        assert Settings(_env_file=None).database_url == f"sqlite:///{old_db}"
        os.environ["APPDIALS_SECRET_KEY"] = os.urandom(32).hex()
        assert Settings(_env_file=None).secret_key == os.environ["APPDIALS_SECRET_KEY"]


@pytest.mark.parametrize(("version", "include_key"), [(1, False), (2, True), (2, False)])
def test_restore_legacy_archive(tmp_path, monkeypatch, version, include_key):
    from src.bootstrap import ensure_master_key
    from src.config import get_settings
    from src.database import Base
    from src.models import Connection
    from src.security import decrypt_credentials
    from src.services.archive import import_archive

    # Reproduce the old format independently of the current encryption and export code.
    key = os.urandom(32)
    derived = hashlib.sha256(key + b"|beemetrics|credentials").digest()
    blob = Fernet(base64.urlsafe_b64encode(derived)).encrypt(b'{"token": "synthetic"}')
    source = tmp_path / "beemetrics.db"
    engine = create_engine(f"sqlite:///{source}")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add(Connection(provider="github", name="Demo", credentials_enc=blob.decode()))
        db.commit()
    engine.dispose()

    files = {"beemetrics.db": source, "raw/report.txt": tmp_path / "report.txt"}
    files["raw/report.txt"].write_text("sample")
    if include_key:
        files[".master_key"] = tmp_path / ".master_key"
        files[".master_key"].write_text(key.hex())
    manifest = {"format": version, "app": "beemetrics", "includes_master_key": include_key}
    if version == 2:
        manifest["sha256"] = {name: hashlib.sha256(path.read_bytes()).hexdigest()
                              for name, path in files.items()}
    files["MANIFEST.json"] = tmp_path / "MANIFEST.json"
    files["MANIFEST.json"].write_text(json.dumps(manifest))
    archive = tmp_path / "legacy.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        for name, path in files.items():
            tar.add(path, arcname=name)

    settings = get_settings()
    monkeypatch.setattr(settings, "data_dir", tmp_path / "restore")
    monkeypatch.setattr(settings, "database_url_override", "")
    monkeypatch.setattr(settings, "secret_key", "")
    ensure_master_key()
    if not include_key:
        settings.master_key_path.write_text(key.hex())
    result = import_archive(archive)
    assert result["master_key"] is include_key
    assert (settings.raw_dir / "report.txt").read_text() == "sample"
    assert settings.database_url == f"sqlite:///{settings.data_dir / 'appdials.db'}"
    assert settings.master_key_path.stat().st_mode & 0o777 == 0o600
    restored = create_engine(settings.database_url)
    with Session(restored) as db:
        assert decrypt_credentials(db.query(Connection).one().credentials_enc) == {"token": "synthetic"}
    restored.dispose()
