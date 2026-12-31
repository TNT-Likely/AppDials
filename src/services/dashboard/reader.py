"""看板构建的取数入口：把「App」解析成各平台的状态键，从 series 表读。

build.py 里的聚合函数只认这个对象，不知道数据库长什么样——
这样 verify-migration 也能用同一套构建代码对着测试库跑。
"""

from __future__ import annotations

import json

from sqlalchemy.orm import Session

from ...models import App, Connection, ReleaseWatch, Series, Target
from ...services.credentials import credentials_for


class StateReader:
    def __init__(self, db: Session, app: App):
        self.db = db
        self.app = app
        # provider → (conn_key, external_id)；github 允许多 target
        self._target_map: dict[str, tuple[str, str]] = {}
        self.github_repos: dict[str, list[str]] = {}
        self.main_repo: str = ""
        self._conn_by_provider: dict[str, Connection] = {}

        targets = (db.query(Target)
                   .join(Connection)
                   .filter(Target.app_id == app.id, Target.enabled.is_(True),
                           Connection.enabled.is_(True)).order_by(Target.id).all())
        for t in targets:
            provider = t.connection.provider
            self._conn_by_provider.setdefault(provider, t.connection)
            if provider == "github":
                self.github_repos.setdefault(t.connection.key, []).append(t.external_id)
                if not self.main_repo or json.loads(t.config or "{}").get("main"):
                    self.main_repo = t.external_id
            else:
                self._target_map.setdefault(provider, (t.connection.key, t.external_id))

    # ── 标识 ──
    @property
    def apple_id(self) -> str:
        return self._target_map.get("apple", ("", ""))[1]

    @property
    def play_package(self) -> str:
        return self._target_map.get("play", ("", ""))[1]

    def play_bucket_configured(self) -> bool:
        conn = self._conn_by_provider.get("play")
        return bool(conn and credentials_for(conn).get("PLAY_GCS_BUCKET"))

    def release_watches(self) -> dict:
        identifiers = {"ios": self.apple_id, "play": self.play_package}
        return {(row.source, row.version): row
                for row in self.db.query(ReleaseWatch).filter_by(app_id=self.app.id)
                if row.external_id == identifiers.get(row.source)}

    def rollout_dates(self) -> dict:
        return {key: row.rollout_date.isoformat()
                for key, row in self.release_watches().items() if row.rollout_date}

    # ── 状态读取 ──
    def _load(self, key: str, default):
        row = self.db.query(Series).filter(Series.key == key).first()
        if row is None:
            return default
        try:
            return json.loads(row.payload)
        except ValueError:
            return default

    def conn(self, provider: str, state: str, default=None):
        c = self._conn_by_provider.get(provider)
        if c is None:
            return default
        if provider != "github":
            return self._load(f"{provider}:{c.key}:{state}", default)

        # 每个账号只采一次，构建单个应用时再按绑定的仓库投影。
        latest, history = {}, {}
        direct = state in ("star_history", "traffic", "extended")
        for key, repos in self.github_repos.items():
            data = self._load(f"github:{key}:{state}", {})
            if direct:
                if isinstance(data, dict):
                    latest.update({r: data[r] for r in repos if r in data})
                continue
            snapshot = data.get("latest") or {}
            latest.update({r: snapshot[r] for r in repos if r in snapshot})
            for day, entries in (data.get("history") or {}).items():
                selected = {r: entries[r] for r in repos if r in entries}
                if selected:
                    history.setdefault(day, {}).update(selected)
        if direct:
            return latest
        return {"latest": latest, "history": history}

    def target(self, provider: str, state: str, default=None):
        pair = self._target_map.get(provider)
        if pair is None:
            return default
        conn_key, ext = pair
        return self._load(f"{provider}:{conn_key}:{ext}:{state}", default)
