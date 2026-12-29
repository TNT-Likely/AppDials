/** 每日简报：每天在设定时间把各应用要处理的事项推到一个渠道（后端 services/brief_sender.py）。 */

import { useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { get, post, put } from "../api";
import { Select, TimeField } from "../components/controls";
import { AdminSkeleton } from "../components/Loading";
import { isEnglish, t } from "../i18n";
import type { BriefDay, BriefRecord, BriefSettings, BriefView } from "../portfolio/types";
import { adminMessage } from "./messages";
import { AdminSection, fmtTime } from "./shared";
import type { ChannelRow } from "./types";

const endpoint = "/api/notify/brief";
const MINUTE = 60_000;
// brief_sender.MAX_ATTEMPTS: after this many tries a day's delivery is given up on.
const MAX_ATTEMPTS = 4;

const STATUS: Record<BriefRecord["status"], string> = {
  sent: t("Sent", "已发送"), failed: t("Failed", "发送失败"),
  skipped: t("Skipped", "未推送"), sending: t("Sending", "发送中"),
};

const items = (n: number) => t(`${n} ${n === 1 ? "item" : "items"}`, `${n} 项`);
const alerts = (n: number) => t(`${n} ${n === 1 ? "alert" : "alerts"}`, `${n} 条提醒`);
const same = (a: BriefSettings, b: BriefSettings) => JSON.stringify(a) === JSON.stringify(b);

/** MM-DD of an instant, in the browser's time zone. */
const monthDay = (iso: string) => fmtTime(iso).slice(0, 5);

/** `status` is the whole record of the day's scheduled delivery, plus `attempts`. */
type Today = BriefDay & { count?: number };

/**
 * The calendar day of `now` on the server, which owns "today": the record of a
 * brief keeps yesterday's date until the first check after today's time. The
 * zone is not part of the API, so read its offset from one of its timestamps.
 */
function serverDay(iso: string | null | undefined, now: number): string {
  const found = iso ? /([+-])(\d{2}):(\d{2})$/.exec(iso) : null;
  const minutes = found
    ? (found[1] === "-" ? -1 : 1) * (Number(found[2]) * 60 + Number(found[3]))
    : -new Date(now).getTimezoneOffset();
  return new Date(now + minutes * MINUTE).toISOString().slice(0, 10);
}

function nextRunText(nextRun: string, now: number): string {
  const at = new Date(nextRun).getTime();
  if (Number.isNaN(at)) return "";
  if (now >= at - MINUTE) {
    // Overdue: the server answers with "now" until one of its checks has dealt with it.
    return t("Due now. It goes out on the next check, within 15 minutes.",
             "已到发送时间，将在 15 分钟内的下一次检查时发送。");
  }
  const day = monthDay(nextRun);
  const clock = fmtTime(nextRun).slice(6);
  const tomorrow = new Date(now);
  tomorrow.setDate(tomorrow.getDate() + 1);
  if (day === monthDay(new Date(now).toISOString())) return t(`Next: today ${clock}`, `下次：今天 ${clock}`);
  if (day === monthDay(tomorrow.toISOString())) return t(`Next: tomorrow ${clock}`, `下次：明天 ${clock}`);
  return t(`Next: ${day} ${clock}`, `下次：${day} ${clock}`);
}

function todayText(day: Today, scheduled: boolean): string {
  const clock = fmtTime(day.time).slice(6);
  if (day.status === "sent") {
    return t(`Sent today at ${clock}`, `今天 ${clock} 已发送`)
      + (day.count === undefined ? "" : t(` · ${items(day.count)}`, ` · ${day.count} 项`));
  }
  if (day.status === "skipped") {
    return t("Nothing to report today. Nothing was sent.", "今天没有需要处理的事项，未推送。");
  }
  if (day.status === "sending") return t("Sending…", "发送中…");
  // failed. Nothing retries while the brief is off or has no channel.
  const failed = day.error
    ? t("Delivery failed: ", "发送失败：") + adminMessage(day.error)
    : t("Delivery failed", "发送失败");
  if (!scheduled) return failed;
  return day.attempts < MAX_ATTEMPTS
    ? `${failed} ${t(`Retrying on the next check (attempt ${day.attempts + 1} of ${MAX_ATTEMPTS}).`,
                     `将在下一次检查时重试（第 ${day.attempts + 1} 次，共最多 ${MAX_ATTEMPTS} 次）。`)}`
    : `${failed} ${t("AppDials will try again tomorrow.", "今天不再重试，明天继续。")}`;
}

export default function DailyBrief({ channels, show }: {
  channels: ChannelRow[];
  show: (kind: "ok" | "err", text: string) => void;
}) {
  const [state, setState] = useState<{ view: BriefView; draft: BriefSettings } | null>(null);
  const [loadError, setLoadError] = useState(false);
  const [now, setNow] = useState(Date.now);
  const [saving, setSaving] = useState(false);
  const [sending, setSending] = useState(false);
  const [revealed, setRevealed] = useState(false);   // opened once a send by hand has an outcome to show
  const [params] = useSearchParams();
  const controls = useRef<HTMLDivElement>(null);
  const loaded = state !== null;
  useEffect(() => {
    if (loaded && params.get("section") === "brief") {
      controls.current?.closest("section")?.scrollIntoView({ block: "nearest" });
    }
  }, [loaded, params]);
  const latest = useRef(0);   // newest request wins: a slow read must not undo a save
  const busy = useRef(false);
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => { alive.current = false; };
  }, []);

  const apply = (view: BriefView) => {
    if (!alive.current) return;
    setLoadError(false);
    setNow(Date.now());
    // Keep edits that are not saved yet; a form with none of its own follows changes made elsewhere.
    setState((old) => ({ view, draft: old && !same(old.draft, old.view.settings) ? old.draft : view.settings }));
  };
  const fetchView = async () => {
    const id = ++latest.current;
    const view = await get<BriefView>(endpoint);
    if (id === latest.current) apply(view);
    return view;
  };
  const fail = (e: unknown) => {
    if (alive.current) show("err", adminMessage((e as Error).message));
  };

  useEffect(() => {
    // Runs again when the channel list is reloaded: deleting the chosen channel above clears it on the server.
    fetchView().catch((e) => {
      if (alive.current) setLoadError(true);
      fail(e);
    });
  }, [channels]);

  const nextRun = state?.view.next_run;
  useEffect(() => {
    if (!nextRun) return;
    // The scheduler acts on quarter-hour checks, so the status lines must not go stale on an open page.
    const due = new Date(nextRun).getTime() - MINUTE;
    const tick = (poll: boolean) => {
      if (!alive.current) return;
      setNow(Date.now());
      if (poll && !busy.current && !document.hidden) fetchView().catch(() => {});
    };
    const timer = window.setInterval(() => tick(Date.now() >= due), 30_000);
    const visible = () => tick(true);
    document.addEventListener("visibilitychange", visible);
    return () => {
      clearInterval(timer);
      document.removeEventListener("visibilitychange", visible);
    };
  }, [nextRun]);

  if (!state) {
    return loadError ? null : <AdminSkeleton rows={3} />;
  }
  const { view, draft } = state;
  const { settings, status } = view;
  const changed = !same(draft, settings);
  // Enabled with a channel: the scheduler has a job for it. Only then is anything retried or sent later today.
  const scheduled = settings.enabled && settings.channel_id !== null;
  const recorded = "date" in status ? status as Today : null;
  const today = recorded && recorded.date === serverDay(recorded.time, now) ? recorded : null;
  const edit = (patch: Partial<BriefSettings>) =>
    setState((old) => old && { ...old, draft: { ...old.draft, ...patch } });
  // A channel that was switched off after it was chosen stays listed, so the select keeps telling the truth.
  const options = channels.filter((c) => c.enabled || c.id === draft.channel_id);

  const save = async () => {
    setSaving(true);
    busy.current = true;
    latest.current++;
    try {
      const saved = await put<BriefView>(endpoint, draft);
      latest.current++;   // anything asked before this answer is older than it
      apply(saved);
      if (alive.current) show("ok", t("Daily brief settings saved", "已保存每日简报设置"));
    } catch (e) {
      fail(e);
    } finally {
      setSaving(false);
      busy.current = false;
    }
  };

  const sendNow = async () => {
    setSending(true);
    busy.current = true;
    try {
      const previous = view.history.find(entry => entry.trigger === "manual");
      await post(`${endpoint}/send`);
      for (const delay of [500, 1000, 2000, 4000, 8000, 15000]) {
        await new Promise(resolve => window.setTimeout(resolve, delay));
        if (!alive.current) return;
        const record = (await fetchView()).history.find(entry => entry.trigger === "manual");
        if (record && record.time !== previous?.time) {
          setRevealed(true);
          return;
        }
      }
      show("ok", t("Delivery is pending. Check Recent briefs for the result.", "等待投递结果，请稍后查看最近简报。"));
    } catch (e) {
      fail(e);
    } finally {
      setSending(false);
      busy.current = false;
    }
  };

  return (
    <AdminSection title={t("Daily brief", "每日简报")}>
      <p className="hint">
        {t(
          "Once a day at the set time, AppDials sends what needs attention across all apps: failing collectors, crash spikes, new low ratings, delayed reports and notable changes. Each line links to its evidence in All apps.",
          "每天在设定时间推送一份各应用需要处理的事项：采集失败、崩溃异常、新增低分评论、数据延迟和明显变化。每一行都可以点到「全部应用」里的对应依据。",
        )}
      </p>
      <div className="brief-controls" ref={controls}>
        <label className="af-inline">
          <input type="checkbox" checked={draft.enabled} disabled={saving}
                 onChange={(e) => edit({ enabled: e.target.checked })} />
          {t("Send a daily brief", "每天推送简报")}
        </label>
        <div className="brief-fields">
          <div className="admin-field">
            <span className="af-label">{t("Time (server time zone)", "执行时间（服务时区）")}</span>
            <TimeField value={draft.time} disabled={saving} onChange={time => edit({ time })}
              aria-label={t("Brief time", "简报时间")} />
            <span className="af-help">
              {t("Default 14:00, after the daily collectors and the weekly report.", "默认 14:00，在每日采集和周报之后。")}
            </span>
          </div>
          <div className="admin-field">
            <span className="af-label">{t("Channel", "通知渠道")}</span>
            <Select value={draft.channel_id ?? ""} disabled={saving}
              aria-label={t("Brief channel", "简报渠道")}
              onChange={id => edit({ channel_id: id ? Number(id) : null })}
              options={[{ value: "", label: t("Off", "关闭") }, ...options.map(c => ({
                value: c.id, label: c.enabled ? c.name : `${c.name} · ${t("Disabled", "已停用")}`, disabled: !c.enabled,
              }))]} />
          </div>
        </div>
        <label className="af-inline">
          <input type="checkbox" checked={draft.only_when_needed} disabled={saving}
                 onChange={(e) => edit({ only_when_needed: e.target.checked })} />
          {t("Only send when something needs attention", "没有需要处理的事项时不推送")}
        </label>
        <div className="admin-actions">
          <button className="btn primary" onClick={save}
                  disabled={saving || sending || !changed || !draft.time || (draft.enabled && !draft.channel_id)}>
            {t("Save", "保存")}
          </button>
          {/* Sends with the saved channel, so it waits for unsaved edits like "Back up and verify" does. */}
          <button className="btn" onClick={sendNow} disabled={saving || sending || changed || !draft.channel_id}>
            {sending ? t("Sending…", "发送中…") : t("Send now", "立即发送")}
          </button>
        </div>
      </div>
      {(nextRun || today || scheduled) && (
        <div className="brief-status">
          {nextRun && <p className="hint">{nextRunText(nextRun, now)}</p>}
          {today
            ? <p className="hint">{todayText(today, scheduled)}</p>
            : scheduled && <p className="hint">{t("Not sent yet today.", "今天还没有发送。")}</p>}
        </div>
      )}
      {!!view.history.length && (
        <details className="backup-history brief-history" open={revealed || undefined}>
          <summary>{t("Recent briefs", "最近简报")}</summary>
          {view.history.map((entry, index) => (
            <div key={index}>
              <p>
                {fmtTime(entry.time)} · {STATUS[entry.status]}
                {entry.trigger === "manual" && ` · ${t("sent by hand", "手动发送")}`}
                {" · "}{items(entry.count)} · {alerts(entry.alert_count)}
                {entry.status === "failed" && entry.error && ` · ${adminMessage(entry.error)}`}
              </p>
              {!!entry.items?.length && (
                <ul>
                  {entry.items.map((item) => (
                    <li key={item.key}>
                      <Link to={item.href}>{isEnglish ? item.text_en : item.text_zh}</Link>
                      {item.days && item.days > 1 ? t(` (day ${item.days})`, `（第 ${item.days} 天）`) : null}
                    </li>
                  ))}
                  {entry.hidden > 0 && <li>{t(`And ${entry.hidden} more`, `另有 ${entry.hidden} 项`)}</li>}
                </ul>
              )}
            </div>
          ))}
        </details>
      )}
    </AdminSection>
  );
}
