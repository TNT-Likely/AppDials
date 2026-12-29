import { demo } from "../demo/mode";
import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { useSearchParams } from "react-router-dom";
import { api, del, post, put } from "../api";
import { changePercent, ComparisonChart, Delta } from "./ComparisonChart";
import { Card, Drawer, InfoTip, PageTabs } from "./ui";
import { DetailSkeleton, StaleOverlay } from "./Loading";
import { Icon } from "./Icon";
import { DateField, Select, useConfirm } from "./controls";
import { fmt, round } from "../data";
import { locale, t } from "../i18n";
import type { Feedback, ReleaseWindow, Retrospective } from "../types";
import { FeedbackList } from "./FeedbackList";
import "../boards/release-observation.css";

const CHECKPOINTS = [1, 3, 7, 14];
const EVIDENCE_TABS = ["acquisition", "crashes", "reviews", "daily"] as const;
type EvidenceTab = typeof EVIDENCE_TABS[number];
const eventKinds = ["rollout", "full_rollout", "price", "store_assets", "campaign", "rollback", "other"] as const;
type EventKind = typeof eventKinds[number];

function kindName(kind: EventKind) {
  return {
    rollout: t("Phased rollout", "灰度发布"),
    full_rollout: t("Full rollout", "全量发布"),
    price: t("Price change", "改价"),
    store_assets: t("Store assets", "商店素材"),
    campaign: t("Campaign", "推广"),
    rollback: t("Rollback", "回滚"),
    other: t("Other", "其他"),
  }[kind];
}

type Window = ReleaseWindow & {
  impressions: number | null;
  acquisitions: number | null;
  version_crashes: number | null;
  crash_rate: number | null;
  crashes_per_1000_devices?: number | null;
  latest: Record<string, string | null>;
  observed: Record<string, number | null>;
};
type Day = Retrospective["days"][number] & { version_crashes: number | null; crash_rate: number | null };
type Notification = { channel_id: number | null; checkpoints: number[]; send_correction: boolean };
type Event = { id: number; date: string; kind: EventKind; title: string; note: string };

export interface Observation {
  date: string;
  date_source: "manual" | "version_created" | "first_seen";
  observed_date: string | null;
  observed_timestamp?: string | null;
  timezone: string;
  note: string;
  days: Day[];
  before: Window;
  after: Window;
  previous: { version: string; date: string; after: Window; overlaps?: string[] } | null;
  coverage: { before: Record<string, number>; after: Record<string, number>; previous?: Record<string, number> };
  overlaps: string[];
  weekday_mismatch: boolean;
  breakdown: Record<string, [string, number][]>;
  reviews: (Feedback & { attribution?: "version" | "concurrent" })[];
  attribution: {
    traffic: number | null;
    conversion: number | null;
    unclassified: number | null;
    territory_unclassified: number | null;
    traffic_delta?: number | null;
    conversion_delta_pp?: number | null;
    territories: { name: string; before: number; after: number; delta: number }[];
  };
  events: Event[];
  channels: { id: number; name: string }[];
  notification: Notification;
  deliveries?: { days: number; correction: boolean; status: "sent" | "failed" | "sending"; created_at: string }[];
}

interface Selection { app: string; source: "ios" | "play"; version: string }

function errorText(error: unknown) {
  return error instanceof Error ? error.message : String(error);
}

function dateSource(data: Observation) {
  if (data.date_source === "manual") return t("Confirmed rollout", "已确认放量");
  return data.date_source === "first_seen"
    ? t("Estimated · first observed", "估计 · 首次观测")
    : t("Estimated · version created", "估计 · 版本创建");
}

function ObservationSettings({ data, selection, horizon, refresh }: {
  data: Observation;
  selection: Selection;
  horizon: number;
  refresh: () => void;
}) {
  const [date, setDate] = useState(data.date_source === "manual" ? data.date : "");
  const [timezone, setZone] = useState(data.timezone);
  const [note, setNote] = useState(data.note);
  const [notification, setNotification] = useState(() => ({
    ...data.notification,
    channel_id: data.channels.some(c => c.id === data.notification.channel_id) ? data.notification.channel_id : null,
  }));
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [failed, setFailed] = useState(false);

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setMessage("");
    setFailed(false);
    try {
      await put(`/api/releases/observation?days=${horizon}`, { ...selection, date: date || null, timezone, note, notification });
      refresh();
      setMessage(t("Saved", "已保存"));
    } catch (error) {
      setMessage(errorText(error));
      setFailed(true);
    } finally {
      setBusy(false);
    }
  }

  return <>
    <form onSubmit={save} className="release-form">
      <div className="release-fields">
        <div className="release-field">{t("Confirmed date", "确认放量日")}
          <DateField min="1900-01-01" max="9998-12-31" value={date} onChange={setDate}
            aria-label={t("Confirmed date", "确认放量日")} />
        </div>
        <label>{t("Time zone", "时区")}
          <input required placeholder="Asia/Shanghai" value={timezone} onChange={e => setZone(e.target.value)} />
        </label>
      </div>
      <p className="hint" title={data.observed_timestamp ?? undefined}>
        {t("Leave the date blank to use the platform estimate. The time zone sets reminder timing.",
          "日期留空时使用平台估计。时区用于计算提醒时间。")}
        {data.observed_date && ` ${t("Platform estimate", "平台估计")} ${data.observed_date}`}
      </p>
      <label>{t("Release notes", "复盘备注")}
        <textarea rows={3} maxLength={2000} value={note} onChange={e => setNote(e.target.value)} />
      </label>
      <div className="release-field">{t("Reminder channel", "提醒渠道")}
        <Select value={notification.channel_id ?? ""} aria-label={t("Reminder channel", "提醒渠道")}
          onChange={id => setNotification({ ...notification, channel_id: id ? Number(id) : null })}
          options={[{ value: "", label: t("Off", "关闭") },
            ...data.channels.map(c => ({ value: c.id, label: c.name }))]} />
      </div>
      {notification.channel_id !== null && <fieldset>
        <legend>{t("Checkpoint", "观察点")}</legend>
        <div className="release-options">
          {CHECKPOINTS.map(day => <label key={day}>
            <input type="checkbox" checked={notification.checkpoints.includes(day)}
              onChange={e => setNotification({
                ...notification,
                checkpoints: e.target.checked ? [...notification.checkpoints, day].sort((a, b) => a - b)
                  : notification.checkpoints.filter(d => d !== day),
              })} /> {t(`Day ${day}`, `第 ${day} 天`)}
          </label>)}
        </div>
        <label className="release-options">
          <input type="checkbox" checked={notification.send_correction}
            onChange={e => setNotification({ ...notification, send_correction: e.target.checked })} />
          {t("Send an update when missing reports arrive", "数据补齐后再提醒一次")}
        </label>
      </fieldset>}
      <div className="release-form-actions">
        <button className="btn primary" disabled={busy || (notification.channel_id !== null && !notification.checkpoints.length)}>
          {t("Save", "保存")}
        </button>
        {message && <span className={failed ? "release-form-err" : "release-form-ok"} role={failed ? "alert" : "status"}>{message}</span>}
      </div>
    </form>
    {!!data.deliveries?.length && <div className="release-deliveries-block">
      <h3>{t("Reminder history", "提醒记录")}</h3>
      <ul className="release-deliveries">
        {data.deliveries.map(delivery => <li key={`${delivery.days}/${delivery.correction}`}>
          {t(`Day ${delivery.days}`, `第 ${delivery.days} 天`)}
          {delivery.correction && ` · ${t("Update", "补齐通知")}`} · {{
            sent: t("Sent", "已发送"), failed: t("Failed", "发送失败"), sending: t("Unconfirmed", "未确认"),
          }[delivery.status]} · {new Date(delivery.created_at).toLocaleString(locale)}
        </li>)}
      </ul>
    </div>}
  </>;
}

function AddEventForm({ data, selection, onAdded }: {
  data: Observation;
  selection: Selection;
  onAdded: () => void;
}) {
  const [date, setDate] = useState(data.date);
  const [kind, setKind] = useState<string>("campaign");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => { setDate(data.date); }, [data.date]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const values = new FormData(form);
    setBusy(true);
    setError("");
    try {
      await post("/api/releases/events", {
        app: selection.app, source: selection.source, date, kind,
        title: values.get("title"), note: values.get("note"),
      });
      form.reset();
      setDate(data.date);
      setKind("campaign");
      onAdded();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="release-form" onSubmit={submit}>
      <div className="release-fields">
        <div className="release-field">{t("Date", "日期")}
          <DateField aria-label={t("Date", "日期")} value={date} onChange={setDate}
            min={data.days[0]?.date} max={data.days.at(-1)?.date} required />
        </div>
        <div className="release-field">{t("Type", "类型")}
          <Select aria-label={t("Type", "类型")} value={kind} onChange={setKind}
            options={eventKinds.map(value => ({ value, label: kindName(value) }))} />
        </div>
      </div>
      <label>{t("Title", "标题")}<input name="title" required maxLength={120} /></label>
      <label>{t("Notes", "备注")}<textarea name="note" rows={3} maxLength={2000} /></label>
      {error && <p className="alert critical" role="alert">{error}</p>}
      <div className="release-form-actions">
        <button className="btn primary" disabled={busy}>{t("Add to timeline", "加入时间轴")}</button>
      </div>
    </form>
  );
}

function EventTimeline({ data, selection, refresh, focus, readOnly, onAddEvent }: {
  data: Observation;
  readOnly: boolean;
  selection: Selection;
  refresh: () => void;
  focus: (date: string) => void;
  onAddEvent: () => void;
}) {
  const confirm = useConfirm();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function remove(event: Event) {
    if (!await confirm({
      title: t("Remove event?", "删除事件？"),
      message: t(`Remove “${event.title}” from the timeline?`, `从时间轴删除「${event.title}」？`),
      action: t("Remove", "删除"),
    })) return;
    setBusy(true);
    setError("");
    try {
      const query = new URLSearchParams({ app: selection.app });
      await del(`/api/releases/events/${event.id}?${query}`);
      refresh();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }
  const events = [...data.events].sort((a, b) => a.date.localeCompare(b.date) || a.id - b.id);
  const timeline = [...events.map(event => ({ date: event.date, event })), { date: data.date, event: null }]
    .sort((a, b) => a.date.localeCompare(b.date));
  return <Card
    className="release-timeline-card"
    title={t("Event timeline", "运营事件时间轴")}
    info={t("Click any date to inspect that day in Daily data.", "点击任意日期可跳转到「逐日数据」并定位到当天。")}
    action={!readOnly && (
      <button type="button" className="btn" onClick={onAddEvent}>{t("Add event", "添加事件")}</button>
    )}
  >
    <ol className="release-timeline">
      {timeline.map(({ date, event }) => <li key={event?.id ?? "rollout"}>
        <button type="button" className="review-link" onClick={() => focus(date)}>{date}</button>
        <div>
          <strong>{event?.title ?? `${selection.version} · ${dateSource(data)}`}</strong>
          {event && <small>{kindName(event.kind)}</small>}
          {(event?.note || (!event && data.note)) && <p>{event?.note || data.note}</p>}
        </div>
        {event && !readOnly && <button type="button" className="btn" disabled={busy}
          onClick={() => void remove(event)}>{t("Remove", "删除")}</button>}
      </li>)}
    </ol>
    {error && <p className="alert critical" role="alert">{error}</p>}
  </Card>;
}

function valueLabel(value: number | null | undefined, unit = "") {
  return value == null ? "—" : `${fmt(round(value))}${unit}`;
}

function CoverageValue({ window, count, days, metric, unit }: {
  window: Window; count?: number; days: number; metric: keyof Window; unit: string;
}) {
  const value = window[metric];
  const observed = window.observed?.[metric];
  const latest = window.latest?.[metric];
  const partial = value == null && observed != null;
  return <span className="coverage-value">
    <b>{valueLabel(typeof value === "number" ? value : observed, unit)}</b>
    <small>{count != null ? `${count}/${days} ${t("days", "天")}` : "—"}
      {partial && ` · ${t("partial", "待补")}`}{latest && ` · ${latest}`}</small>
  </span>;
}

export function ReleaseObservation({ app, selected, nextVersion, toolbarPrefix }: {
  app: string;
  selected: Retrospective;
  nextVersion: (version: string) => void;
  toolbarPrefix?: ReactNode;
}) {
  const [params, setParams] = useSearchParams();
  const requested = Number(params.get("window") ?? params.get("days"));
  const horizon = CHECKPOINTS.includes(requested) ? requested : 7;
  const selection: Selection = { app, source: selected.source, version: selected.version };
  const query = new URLSearchParams({ ...selection, days: String(horizon) });
  const path = `/api/releases/observation?${query}`;
  const [revision, setRevision] = useState(0);
  const requestKey = `${path}#${revision}`;
  const [state, setState] = useState<{
    key: string;
    data?: Observation;
    error?: string;
    selection?: Selection;
    horizon?: number;
  }>();
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [eventOpen, setEventOpen] = useState(false);
  const refresh = () => setRevision(i => i + 1);

  useEffect(() => {
    const controller = new AbortController();
    api<Observation>(path, { signal: controller.signal }).then(
      data => {
        if (!controller.signal.aborted) {
          setState({ key: requestKey, data, selection: { app, source: selected.source, version: selected.version }, horizon });
        }
      },
      error => {
        if (!controller.signal.aborted) {
          setState(prev => prev?.selection?.app === app
            ? { ...prev, key: requestKey, error: errorText(error) }
            : { key: requestKey, error: errorText(error) });
        }
      },
    );
    return () => controller.abort();
  }, [path, requestKey, app, selected.source, selected.version, horizon]);

  const sameApp = state?.selection?.app === app;
  const activeData = sameApp ? state?.data : undefined;
  const activeSelection = sameApp && state?.selection ? state.selection : selection;
  const activeHorizon = sameApp && state?.horizon ? state.horizon : horizon;
  const activeError = state?.key === requestKey ? state.error : undefined;
  const isRefreshing = state?.key !== requestKey;

  const evidenceParam = params.get("evidence");
  const validEvidence = EVIDENCE_TABS.find(tab => tab === evidenceParam);
  const activeTab: EvidenceTab = validEvidence ?? "acquisition";
  const focusDay = params.get("day");

  const initialEvidenceScroll = useRef(Boolean(validEvidence));
  const [scrollNonce, setScrollNonce] = useState(0);

  useEffect(() => {
    if (!activeData) return;
    if (scrollNonce === 0 && !initialEvidenceScroll.current) return;
    initialEvidenceScroll.current = false;
    const id = activeTab === "daily" && focusDay ? `release-day-${focusDay}` : "release-evidence";
    const target = document.getElementById(id) ?? document.getElementById("release-evidence");
    target?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }, [activeData, activeTab, focusDay, scrollNonce]);

  function selectTab(tab: EvidenceTab) {
    const next = new URLSearchParams(params);
    next.set("source", selected.source);
    next.set("version", selected.version);
    next.set("evidence", tab);
    if (tab !== "daily") next.delete("day");
    setParams(next, { replace: true });
  }

  function focus(evidence: EvidenceTab, day?: string) {
    const next = new URLSearchParams(params);
    next.set("source", selected.source);
    next.set("version", selected.version);
    next.set("evidence", evidence);
    if (day) next.set("day", day);
    else next.delete("day");
    setParams(next, { replace: true });
    setScrollNonce(n => n + 1);
  }

  function chooseWindow(size: number) {
    const next = new URLSearchParams(params);
    next.set("window", String(size));
    next.delete("days");
    next.delete("evidence");
    next.delete("day");
    setParams(next);
  }

  const scope = `${activeSelection.app}/${activeSelection.source}/${activeSelection.version}`;

  let content: ReactNode;
  if (!activeData && activeError) {
    content = <div className="alert critical" role="alert">{activeError}{" "}
      <button className="btn" onClick={refresh}>{t("Retry", "重试")}</button></div>;
  } else if (activeData) {
    content = <>
      {activeError && <div className="alert critical" role="alert">{activeError}{" "}
        <button className="btn" onClick={refresh}>{t("Retry", "重试")}</button></div>}
      <StaleOverlay loading={isRefreshing}>
        <ObservationResults
          data={activeData}
          selection={activeSelection}
          horizon={activeHorizon}
          activeTab={activeTab}
          focusedDay={focusDay}
          nextVersion={nextVersion}
          refresh={refresh}
          focus={focus}
          selectTab={selectTab}
          onOpenEvent={() => setEventOpen(true)}
          readOnly={demo}
        />
      </StaleOverlay>
    </>;
  } else {
    content = <DetailSkeleton />;
  }

  return <>
    <div className="release-toolbar release-toolbar-unified">
      {toolbarPrefix}
      <div className="period-picker" role="group" aria-label={t("Observation window", "观察窗口")}>
        {CHECKPOINTS.map(day => <button key={day} aria-pressed={day === horizon} onClick={() => chooseWindow(day)}>
          {t(`Day ${day}`, `第 ${day} 天`)}
        </button>)}
      </div>
      {!demo && activeData && (
        <div className="release-toolbar-actions">
          <button type="button" className="btn release-action-btn" onClick={() => setSettingsOpen(true)}>
            <Icon name="sliders" size={14} />
            <span>{t("Rollout & reminders", "放量设置与提醒")}</span>
          </button>
          <button type="button" className="btn primary" onClick={() => setEventOpen(true)}>
            {t("Add event", "添加事件")}
          </button>
        </div>
      )}
    </div>
    {activeData && (
      <div className="release-meta">
        <span className="release-meta-badge">{activeData.date} · {dateSource(activeData)} · {activeData.timezone}</span>
        {activeData.note && <span className="release-meta-note" title={activeData.note}>{activeData.note}</span>}
      </div>
    )}
    {content}
    {!demo && activeData && <>
      <Drawer
        open={settingsOpen}
        title={t("Rollout date and reminders", "放量日期与提醒")}
        onClose={() => setSettingsOpen(false)}
      >
        <ObservationSettings
          key={`${scope}/${activeData.date}/${activeData.timezone}`}
          data={activeData}
          selection={activeSelection}
          horizon={activeHorizon}
          refresh={refresh}
        />
      </Drawer>
      <Drawer
        open={eventOpen}
        title={t("Add timeline event", "添加运营事件")}
        onClose={() => setEventOpen(false)}
      >
        <AddEventForm
          key={`${scope}/${activeData.date}`}
          data={activeData}
          selection={activeSelection}
          onAdded={() => {
            setEventOpen(false);
            refresh();
          }}
        />
      </Drawer>
    </>}
  </>;
}

function ObservationResults({
  data,
  selection,
  horizon,
  activeTab,
  focusedDay,
  nextVersion,
  refresh,
  focus,
  selectTab,
  onOpenEvent,
  readOnly,
}: {
  data: Observation;
  selection: Selection;
  horizon: number;
  activeTab: EvidenceTab;
  focusedDay: string | null;
  readOnly: boolean;
  nextVersion: (version: string) => void;
  refresh: () => void;
  focus: (evidence: EvidenceTab, day?: string) => void;
  selectTab: (tab: EvidenceTab) => void;
  onOpenEvent: () => void;
}) {
  const ios = selection.source === "ios";
  const volume = ios ? t("First-time downloads", "首次下载") : t("Device installs", "设备安装");
  const traffic = ios ? t("Impressions", "展示") : t("Store visitors", "商店访客");
  const conversion = ios ? t("Downloads per impression", "下载／展示") : t("Visitor conversion", "访客转化");
  const crashCount = t("Version crashes", "本版本崩溃");
  const metrics: { key: keyof Window; name: string; unit?: string; evidence: EvidenceTab }[] = [
    { key: "count", name: volume, evidence: "daily" },
    { key: "impressions", name: traffic, evidence: "daily" },
    { key: "conversion", name: conversion, unit: "%", evidence: "acquisition" },
    { key: "updates", name: t("Updates", "更新"), evidence: "daily" },
    { key: "version_crashes", name: crashCount, evidence: "crashes" },
    { key: "crashes", name: t("App-wide crashes", "全应用崩溃"), evidence: "crashes" },
  ];
  if (!ios) {
    metrics.push({ key: "share", name: t("Version share", "版本占比"), unit: "%", evidence: "daily" },
      { key: "crash_rate", name: t("Play Vitals user crash rate", "Play Vitals 用户崩溃率"), unit: "%", evidence: "crashes" },
      { key: "crashes_per_1000_devices", name: t("Crashes per 1,000 active device-days", "每千活跃设备日的崩溃"),
        evidence: "crashes" });
  }
  const reviewMatches = data.reviews.filter(review => review.attribution === "version");
  const concurrent = data.reviews.filter(review => review.attribution !== "version");
  const scope = `${selection.app}/${selection.source}/${selection.version}`;
  const before = data.days.slice(0, horizon);
  const after = data.days.slice(horizon);
  const compare = (days: Day[]) => days.map(day => ({ date: day.date, value: day.count }));
  const lowVolume = [data.before.count, data.after.count, data.previous?.after.count]
    .some(count => count != null && count < 30);
  const previousOverlaps = data.previous?.overlaps ?? [];

  const evidenceTabs: { key: EvidenceTab; label: string; badge?: number }[] = [
    { key: "acquisition", label: t("Acquisition", "获客依据") },
    { key: "crashes", label: t("Stability", "稳定性依据") },
    { key: "reviews", label: t("Reviews", "评论依据"), badge: data.reviews.length },
    { key: "daily", label: t("Daily data", "逐日数据"), badge: data.days.length },
  ];

  const evidenceInfo = activeTab === "acquisition"
    ? (ios
      ? t("Impressions and downloads come from separate App Store reports. Compare them as context for changes in downloads.",
        "展示与下载来自独立的 App Store 报告，可用来了解下载变化的背景。")
      : t("Changes in Play listing acquisitions are estimated from visitor volume and conversion. Timing alone cannot establish a release’s impact.",
        "按商店访客数和转化率估算 Google Play 获客变化。时间上的重合无法证明变化由发版造成。"))
    : activeTab === "crashes"
      ? (ios
        ? t("Apple crash reports can omit events due to sample or privacy limits.", "Apple 崩溃报告受样本或隐私限制。")
        : t("The Play Vitals rate is a daily user-weighted average. Bulk reports count crash events against active device-days.",
          "Play Vitals 为按每日用户数加权的崩溃率。批量报告按活跃设备日计算崩溃事件次数。"))
      : null;

  return <>
    <div className="stat-row release-summary">
      {metrics.filter(({ key }) => key === "count" || key === "conversion" || key === "version_crashes")
        .map(({ key, name, unit, evidence }) => {
          const a = data.after[key] as number | null;
          const b = data.before[key] as number | null;
          return <button type="button" className="card" key={key} onClick={() => focus(evidence)}>
            <span>{name}</span>
            <div><strong>{valueLabel(a ?? data.after.observed?.[key], unit)}</strong>
              {a != null && b != null && <Delta value={unit ? a - b : changePercent(a, b)} points={unit === "%"} />}
            </div>
            <small>{data.coverage.after[key] ?? 0}/{horizon} {t("days", "天")}
              {a == null && data.after.observed?.[key] != null && ` · ${t("partial", "待补")}`}
              {data.after.latest?.[key] && ` · ${data.after.latest[key]}`}</small>
          </button>;
        })}
    </div>

    <div className="w-grid">
      <div className="span-8 w-stack">
        <ComparisonChart key={scope + horizon + data.date} release title={volume}
          previous={compare(before)} current={compare(after)}
          note={t("Day 1 includes the rollout date. Blank bars are missing report days.", "第 1 天包含放量当天。柱子缺口表示当天缺报。")} />
      </div>
      <div className="span-4 w-stack">
        <EventTimeline key={scope} data={data} selection={selection} refresh={refresh}
          focus={date => focus("daily", date)} readOnly={readOnly} onAddEvent={onOpenEvent} />
      </div>
    </div>

    <Card title={t("Compare periods", "对比观察窗口")}
      info={t("Coverage and the latest reported day appear under each metric. Changes are shown when both windows are comparable.", "每项指标下方标出覆盖天数和最新数据日。两边窗口可比时显示变化。")}>
      {(!!data.overlaps.length || !!previousOverlaps.length || data.weekday_mismatch || lowVolume) && <div className="alert">
        {!!data.overlaps.length && <p>{t(`Overlapping versions: ${data.overlaps.join(", ")}. Review changes in context.`,
          `同期还有版本 ${data.overlaps.join("、")}，需要结合各版本和活动查看。`)}</p>}
        {!!previousOverlaps.length && <p>{t(
          `The previous release’s window overlaps ${previousOverlaps.join(", ")}.`,
          `上一版本的观察窗口与 ${previousOverlaps.join("、")} 重叠。`)}</p>}
        {data.weekday_mismatch && <p>{t("The previous release started on a different weekday.", "上一版本从不同的星期几开始放量。")}</p>}
        {lowVolume && <p>{t("A complete window has fewer than 30 downloads or installs. Small changes can produce large percentages.",
          "至少一个完整窗口的下载或安装少于 30 次，少量变化也可能造成较大的百分比波动。")}</p>}
      </div>}
      <div className="scroll-x">
        <table className="data">
          <thead><tr>
            <th>{t("Metric", "指标")}</th>
            <th>{t("Before", "放量前")}<small className="date-range">{before[0]?.date} — {before.at(-1)?.date}</small></th>
            <th>{t("After", "放量后")}<small className="date-range">{after[0]?.date} — {after.at(-1)?.date}</small></th>
            <th>{t("Change", "变化")}</th>
            {data.previous && <th><button className="review-link" onClick={() => nextVersion(data.previous!.version)}>
              {data.previous.version} · {t(`Day ${horizon}`, `第 ${horizon} 天`)}
            </button><small className="date-range">{data.previous.date}</small></th>}
          </tr></thead>
          <tbody>{metrics.map(({ key, name, unit = "", evidence }) => {
            const now = data.after[key], prior = data.before[key];
            const diff = typeof now === "number" && typeof prior === "number"
              ? unit ? `${valueLabel(now - prior)} pp` : valueLabel(now - prior) : "—";
            return <tr key={key}>
              <td><button className="review-link" onClick={() => focus(evidence)}>{name}</button></td>
              <td><CoverageValue window={data.before} count={data.coverage.before[key]} days={horizon} metric={key} unit={unit} /></td>
              <td><CoverageValue window={data.after} count={data.coverage.after[key]} days={horizon} metric={key} unit={unit} /></td>
              <td>{diff}</td>
              {data.previous && <td><CoverageValue window={data.previous.after} count={data.coverage.previous?.[key]}
                days={horizon} metric={key} unit={unit} /></td>}
            </tr>;
          })}</tbody>
        </table>
      </div>
    </Card>

    <section id="release-evidence" className="card release-evidence">
      <div className="release-evidence-head">
        <h2>
          {t("Release evidence", "发版依据")}
          {evidenceInfo && <InfoTip text={evidenceInfo} />}
        </h2>
        <PageTabs
          items={evidenceTabs}
          value={activeTab}
          onChange={selectTab}
          ariaLabel={t("Release evidence", "发版依据")}
        />
      </div>

      {activeTab === "acquisition" && (
        <div className="release-evidence-panel" role="tabpanel">
          <dl className="release-contributions">
            {ios ? <>
              <div><dt>{t("Impression change", "展示变化")}</dt><dd>{valueLabel(data.attribution.traffic_delta)}</dd></div>
              <div><dt>{t("Downloads per impression change", "下载／展示变化")}</dt>
                <dd>{valueLabel(data.attribution.conversion_delta_pp, " pp")}</dd></div>
              <div><dt>{t("Unclassified download change", "未分类下载变化")}</dt>
                <dd>{valueLabel(data.attribution.unclassified)}</dd></div>
            </> : <>
              <div><dt>{t("Acquisitions from volume change", "访客量贡献")}</dt><dd>{valueLabel(data.attribution.traffic)}</dd></div>
              <div><dt>{t("Acquisitions from conversion change", "转化率贡献")}</dt><dd>{valueLabel(data.attribution.conversion)}</dd></div>
            </>}
          </dl>
          {!!data.attribution.territories.length && <div className="scroll-x"><table className="data">
            <thead><tr><th>{t("Territory", "地区")}</th><th>{t("Before", "放量前")}</th>
              <th>{t("After", "放量后")}</th><th>{t("Change", "变化")}</th></tr></thead>
            <tbody>{data.attribution.territories.map(row => <tr key={row.name}>
              <td>{row.name}</td><td>{fmt(row.before)}</td><td>{fmt(row.after)}</td><td>{fmt(row.delta)}</td>
            </tr>)}
            {data.attribution.territory_unclassified != null && <tr><td>{t("Unclassified", "未分类")}</td>
              <td>—</td><td>—</td><td>{fmt(data.attribution.territory_unclassified)}</td></tr>}</tbody>
          </table></div>}
        </div>
      )}

      {activeTab === "crashes" && (
        <div className="release-evidence-panel" role="tabpanel">
          <dl className="release-contributions">
            <div><dt>{crashCount}</dt><dd>{fmt(data.after.version_crashes ?? data.after.observed?.version_crashes)}</dd></div>
            <div><dt>{t("App-wide crashes", "全应用崩溃")}</dt><dd>{fmt(data.after.crashes ?? data.after.observed?.crashes)}</dd></div>
            <div><dt>{t("Version coverage", "本版本覆盖")}</dt><dd>{data.coverage.after.version_crashes ?? 0}/{horizon}</dd></div>
          </dl>
          <div className="release-breakdowns">
            {Object.entries(data.breakdown).map(([key, rows]) => !!rows.length && <details key={key} className="release-breakdown">
              <summary>{{ app_version: t("Builds", "版本代码"), device: t("Devices", "机型"), os_version: t("OS", "系统") }[key] ?? key} · {rows.length}</summary>
              <ul>{rows.map(([label, count]) => <li key={label}>{label} · {fmt(count)}</li>)}</ul>
            </details>)}
          </div>
        </div>
      )}

      {activeTab === "reviews" && (
        <div className="release-evidence-panel" role="tabpanel">
          {data.reviews.length === 0 ? (
            <p className="empty">{t("No low-rating or version-tagged reviews during this window.", "该观察窗口内暂无关联评论或低分反馈。")}</p>
          ) : (
            <div className={reviewMatches.length && concurrent.length ? "grid2 release-reviews-grid" : "release-reviews-stack"}>
              <div>
                <h3 className="release-subhead">{t("Matches this version", "明确对应本版本")} · {reviewMatches.length}</h3>
                {reviewMatches.length ? <FeedbackList items={reviewMatches} /> : <p className="empty">{t("None", "暂无")}</p>}
              </div>
              <div>
                <h3 className="release-subhead">{t("Concurrent feedback", "同期低分反馈")} · {concurrent.length}</h3>
                {concurrent.length ? <FeedbackList items={concurrent} /> : <p className="empty">{t("None", "暂无")}</p>}
              </div>
            </div>
          )}
        </div>
      )}

      {activeTab === "daily" && (
        <div className="release-evidence-panel" role="tabpanel">
          <div className="scroll-x"><table className="data">
            <thead><tr><th>{t("Date", "日期")}</th><th>{volume}</th><th>{traffic}</th><th>{conversion}</th>
              <th>{crashCount}</th><th>{t("App-wide crashes", "全应用崩溃")}</th></tr></thead>
            <tbody>{data.days.map(day => <tr key={day.date} id={`release-day-${day.date}`}
              className={day.date === data.date || day.date === focusedDay ? "release-start" : undefined}>
              <td>{day.date}</td><td>{fmt(day.count)}</td><td>{fmt(day.denominator)}</td>
              <td>{day.denominator && day.numerator != null ? valueLabel(day.numerator * 100 / day.denominator, "%") : "—"}</td>
              <td>{fmt(day.version_crashes)}</td><td>{fmt(day.crashes)}</td>
            </tr>)}</tbody>
          </table></div>
        </div>
      )}
    </section>
  </>;
}
