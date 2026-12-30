"""Daily brief: one push per day with what needs attention across all apps.

The brief is a snapshot of services/signals.py, so the message and the All apps
page always agree. It is checked every 15 minutes and sent once the configured
time has passed in the server time zone. A failed delivery is retried on later
checks, up to MAX_ATTEMPTS per day, and never more than once after success.
"""

from __future__ import annotations

import logging
import threading
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from ..config import get_settings
from ..database import SessionLocal
from ..models import NotifyChannel
from ..security import decrypt_credentials
from . import notify, portfolio, signals
from .automation import read, write
from .report_sender import public_url

logger = logging.getLogger("appdials.brief")
_lock = threading.Lock()
MAX_ATTEMPTS = 4
HISTORY = 30
# After the collectors (11:00–12:30 by default) and the weekly report (13:00).
DEFAULT_TIME = "14:00"


class BriefSettings(BaseModel):
    enabled: bool = False
    time: str = Field(default=DEFAULT_TIME, pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    channel_id: int | None = None
    # On: stay silent on days without signals. Off: one line confirms delivery still works.
    only_when_needed: bool = False


def settings(db) -> BriefSettings:
    return BriefSettings.model_validate(read(db, "brief", {}))


def configured(db) -> bool:
    config = settings(db)
    return config.enabled and config.channel_id is not None


def save(db, config: BriefSettings) -> None:
    """Store the settings. Changing the time never resends a brief that went out today.

    A new channel does get another chance when today's delivery failed, so fixing
    a wrong webhook does not have to wait until tomorrow. "Send now" covers the rest.
    """
    channel_changed = settings(db).channel_id != config.channel_id
    write(db, "brief", config.model_dump())
    state = read(db, "brief_status", {})
    if (channel_changed and state.get("date") == local_now().date().isoformat()
            and state.get("status") == "failed"):
        write(db, "brief_status", {})


def local_now(now: datetime | None = None) -> datetime:
    return (now or datetime.now(timezone.utc)).astimezone(ZoneInfo(get_settings().timezone))


def _due(config: BriefSettings, local: datetime) -> datetime:
    hour, minute = (int(part) for part in config.time.split(":"))
    return local.replace(hour=hour, minute=minute, second=0, microsecond=0)


def settled(state: dict, day: date) -> bool:
    """True once today's scheduled brief has been sent, skipped by choice or given up on."""
    if state.get("date") != day.isoformat():
        return False
    return (state.get("status") in ("sent", "skipped")
            or state.get("attempts", 0) >= MAX_ATTEMPTS)


def next_run(db, now: datetime | None = None) -> str | None:
    if not configured(db):
        return None
    local = local_now(now)
    due = _due(settings(db), local)
    if settled(read(db, "brief_status", {}), local.date()):
        target = due + timedelta(days=1)
    elif local < due:
        target = due
    else:
        target = local  # overdue: goes out on the next quarter-hour check
    return target.isoformat()


def summary(db, now: datetime | None = None) -> dict:
    """What the All apps page shows next to the digest."""
    history = read(db, "brief_history", [])
    return {"enabled": configured(db), "next_run": next_run(db, now),
            "last": {key: history[0].get(key) for key in ("date", "time", "status", "count")}
            if history else None}


def view(db, now: datetime | None = None) -> dict:
    return {"settings": settings(db).model_dump(), "status": read(db, "brief_status", {}),
            "history": read(db, "brief_history", []), "next_run": next_run(db, now)}


def _commercial_pulse(db, lang: str) -> str | None:
    """One-line cross-app commercial & traffic summary when live data is present."""
    totals = portfolio.commercial_totals(db)
    combined = totals.get("combined_proceeds_30d_usd")
    ios_usd = totals.get("ios_proceeds_30d_usd")
    play_usd = totals.get("play_proceeds_30d_usd")
    active_subs = totals.get("active_subs")
    free_trials = totals.get("free_trials")
    gh_views = totals.get("github_views_14d")
    if all(v is None for v in (combined, active_subs, free_trials, gh_views)):
        return None
    zh = lang.lower().startswith("zh")
    parts: list[str] = []
    if combined is not None:
        if ios_usd is not None and play_usd is not None:
            parts.append(f"双端 USD 收益 ${combined:,.2f}" if zh else f"${combined:,.2f} USD proceeds")
        elif ios_usd is not None:
            parts.append(f"iOS USD 收益 ${combined:,.2f}" if zh else f"${combined:,.2f} iOS USD proceeds")
        else:
            parts.append(f"Play USD 收益 ${combined:,.2f}" if zh else f"${combined:,.2f} Play USD proceeds")
    if active_subs is not None:
        if free_trials is not None:
            parts.append(f"在订 {active_subs:,} 人（试用 {free_trials:,}）" if zh
                         else f"{active_subs:,} active subs ({free_trials:,} trials)")
        else:
            parts.append(f"在订 {active_subs:,} 人" if zh else f"{active_subs:,} active subs")
    elif free_trials is not None:
        parts.append(f"试用 {free_trials:,} 人" if zh else f"{free_trials:,} trials")
    if gh_views is not None:
        parts.append(f"GitHub 近 14 天访问 {gh_views:,}" if zh else f"{gh_views:,} GitHub views (14d)")
    if not parts:
        return None
    prefix = "经营快照（近 30 天）：" if zh else "30d pulse: "
    return prefix + " · ".join(parts)


def send(trigger: str = "manual", now: datetime | None = None) -> dict | None:
    """Build and push one brief. Delivery failures are recorded, never raised."""
    if not _lock.acquire(blocking=False):
        return None
    try:
        with SessionLocal() as db:
            config = settings(db)
            channel = db.get(NotifyChannel, config.channel_id) if config.channel_id is not None else None
            local = local_now(now)
            day = local.date()
            scheduled = trigger != "manual"
            state = read(db, "brief_status", {})
            if scheduled and (not config.enabled or local < _due(config, local) or settled(state, day)):
                return None
            lang = "zh" if get_settings().report_lang.lower().startswith("zh") else "en"
            # Reports are judged on the UTC day, like the dashboards; the local day
            # only names the brief and decides when it is due.
            digest = signals.digest(signals.collect(db, local.astimezone(timezone.utc).date()),
                                    limit=signals.MAX_LINES)
            # Unlike the instant alerts, a brief repeats what is still true. Saying for
            # how long keeps a problem that is already known from reading as new.
            ages = _ages({item["key"] for group in digest["groups"] for item in group["items"]},
                         read(db, "brief_history", []), day)
            for group in digest["groups"]:
                for item in group["items"]:
                    item["days"] = ages[item["key"]]
            title, text = signals.render(digest, lang, day)
            pulse_line = _commercial_pulse(db, lang)
            if pulse_line:
                text = f"{text}\n\n{pulse_line}"
            attempts = state.get("attempts", 0) + 1 if state.get("date") == day.isoformat() else 1
            entry = {"date": day.isoformat(), "time": local.isoformat(timespec="seconds"),
                     "trigger": "schedule" if scheduled else "manual", "status": "sending",
                     "count": digest["total"], "alert_count": digest["alert_count"], "error": None,
                     "items": [_record(item) for group in digest["groups"] for item in group["items"]],
                     "hidden": digest["hidden"]}
            if scheduled:
                # Claim before sending: a crash must not reset the retry budget, and a
                # later check must not send a second copy after a success.
                write(db, "brief_status", {**entry, "attempts": attempts})
                db.commit()
                if config.only_when_needed and not digest["total"]:
                    entry["status"] = "skipped"
                    _record_state(db, entry, attempts)
                    return entry
            try:
                if channel is None or not channel.enabled:
                    raise RuntimeError("渠道已停用" if lang == "zh" else "Channel is missing or disabled.")
                base = public_url(db)
                items = [{**{key: item[key] for key in ("category", "apps", "level", "text_zh", "text_en")},
                          "url": f"{base}/#{item['href']}" if base else None}
                         for group in digest["groups"] for item in group["items"]]
                notify.send(channel.type, decrypt_credentials(channel.config_enc), title, text,
                            f"{base}/#/portfolio" if base else None,
                            data={"date": day.isoformat(), "items": items, "pulse": pulse_line})
                entry["status"] = "sent"
            except Exception as exc:  # noqa: BLE001 — shown on the settings page
                entry["status"] = "failed"
                entry["error"] = str(exc)[:300]
                logger.warning("Daily brief delivery failed: %s", entry["error"])
            _record_state(db, entry, attempts, scheduled=scheduled)
            return entry
    finally:
        _lock.release()


def _ages(keys: set[str], history: list[dict], today: date) -> dict[str, int]:
    """Days in a row a line has been in a brief, today included. 1 means it is new."""
    ages = dict.fromkeys(keys, 1)
    today_key = today.isoformat()
    seen, expected = set(), today - timedelta(days=1)
    for entry in history:                       # newest first; several sends may share a day
        day = entry.get("date")
        if not isinstance(day, str) or day >= today_key or day in seen:
            continue                            # earlier briefs of today are not earlier days
        if day != expected.isoformat():
            break                               # a day without a brief ends the streak
        seen.add(day)
        previous = {item["key"] for item in entry.get("items") or []}
        for key in keys:
            if ages[key] == len(seen) and key in previous:
                ages[key] += 1
        expected -= timedelta(days=1)
    return ages


def _record(item: dict) -> dict:
    """History keeps the sentences and where they point, not whole review texts."""
    keys = ("key", "category", "apps", "level", "text_zh", "text_en", "href", "count", "release", "days")
    record = {key: item[key] for key in keys if item.get(key) is not None}
    if item.get("children"):
        record["children"] = [child["key"] for child in item["children"]]
    return record


def _record_state(db, entry: dict, attempts: int, *, scheduled: bool = True) -> None:
    write(db, "brief_history", [entry, *read(db, "brief_history", [])][:HISTORY])
    if scheduled:
        write(db, "brief_status", {**entry, "attempts": attempts})
    db.commit()


def dispatch(now: datetime | None = None) -> None:
    """Scheduler entry point. A broken database must not take the thread down."""
    try:
        send("schedule", now)
    except Exception:  # noqa: BLE001
        logger.exception("Could not send the daily brief")
