import { useEffect, useState, type FormEvent } from "react";
import { api, del, post } from "../api";
import { fmt, round } from "../data";
import { demo } from "../demo/mode";
import { t } from "../i18n";
import { DateField, Select } from "./controls";
import { Card, Drawer } from "./ui";
import "../boards/release-observation.css";

export interface AttributionMetric {
  before: number | null;
  after: number | null;
  before_cov: number;
  after_cov: number;
  complete: boolean;
  delta_pct: number | null;
}

export interface AttributedEvent {
  id: number;
  source: "ios" | "play" | "all";
  date: string;
  kind: string;
  title: string;
  note: string;
  attribution: {
    d3: Record<string, AttributionMetric>;
    d7: Record<string, AttributionMetric>;
  };
}

type AttributionWindow = "d3" | "d7";
type EventSource = "all" | "ios" | "play";

const EVENT_KINDS = [
  "launch",
  "campaign",
  "featured",
  "price",
  "store_assets",
  "rollout",
  "full_rollout",
  "rollback",
  "other",
] as const;

const METRIC_ORDER = [
  "ios_downloads",
  "play_installs",
  "ios_proceeds_usd",
  "github_views",
] as const;

function errorText(error: unknown) {
  return error instanceof Error ? error.message : String(error);
}

function todayIso() {
  const now = new Date();
  const y = now.getFullYear();
  const m = String(now.getMonth() + 1).padStart(2, "0");
  const day = String(now.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

function kindMeta(kind: string): { label: string; color: string; bg: string; border: string } {
  switch (kind) {
    case "launch":
      return {
        label: t("Launch", "宣传发布"),
        color: "var(--accent)",
        bg: "color-mix(in oklab, var(--accent) 12%, transparent)",
        border: "color-mix(in oklab, var(--accent) 34%, transparent)",
      };
    case "campaign":
      return {
        label: t("Campaign", "推广活动"),
        color: "var(--series-2)",
        bg: "color-mix(in oklab, var(--series-2) 12%, transparent)",
        border: "color-mix(in oklab, var(--series-2) 34%, transparent)",
      };
    case "featured":
      return {
        label: t("Featured", "商店推荐"),
        color: "var(--good-text)",
        bg: "color-mix(in oklab, var(--good) 14%, transparent)",
        border: "color-mix(in oklab, var(--good) 36%, transparent)",
      };
    case "price":
      return {
        label: t("Price", "价格调整"),
        color: "var(--warning)",
        bg: "color-mix(in oklab, var(--warning) 14%, transparent)",
        border: "color-mix(in oklab, var(--warning) 38%, transparent)",
      };
    case "store_assets":
      return {
        label: t("Store assets", "商店素材"),
        color: "var(--accent)",
        bg: "color-mix(in oklab, var(--accent) 10%, transparent)",
        border: "color-mix(in oklab, var(--accent) 28%, transparent)",
      };
    case "rollout":
      return {
        label: t("Phased rollout", "灰度发布"),
        color: "var(--ink-2)",
        bg: "var(--surface-sunk)",
        border: "var(--rule-strong)",
      };
    case "full_rollout":
      return {
        label: t("Full rollout", "全量发布"),
        color: "var(--good-text)",
        bg: "color-mix(in oklab, var(--good) 12%, transparent)",
        border: "color-mix(in oklab, var(--good) 32%, transparent)",
      };
    case "rollback":
      return {
        label: t("Rollback", "回滚"),
        color: "var(--critical)",
        bg: "color-mix(in oklab, var(--critical) 12%, transparent)",
        border: "color-mix(in oklab, var(--critical) 34%, transparent)",
      };
    case "other":
      return {
        label: t("Other", "其他"),
        color: "var(--ink-3)",
        bg: "var(--surface-sunk)",
        border: "var(--rule)",
      };
    default:
      return {
        label: kind,
        color: "var(--ink-2)",
        bg: "var(--surface-sunk)",
        border: "var(--rule)",
      };
  }
}

function sourceMeta(source: AttributedEvent["source"]): { label: string; color: string } {
  if (source === "ios") return { label: "iOS", color: "var(--src-ios)" };
  if (source === "play") return { label: "Play", color: "var(--src-play)" };
  return { label: t("All platforms", "全平台"), color: "var(--ink-3)" };
}

function metricLabel(metric: string) {
  switch (metric) {
    case "ios_downloads":
      return t("iOS downloads", "iOS 下载");
    case "play_installs":
      return t("Play installs", "Play 安装");
    case "ios_proceeds_usd":
      return t("iOS proceeds", "iOS 净收入");
    case "github_views":
      return t("GitHub views", "GitHub 访问");
    default:
      return metric;
  }
}

function formatMetricValue(metric: string, value: number | null) {
  if (value == null) return "—";
  if (metric === "ios_proceeds_usd") {
    return `$${fmt(round(value, 2))}`;
  }
  return fmt(round(value, 0));
}

function orderedMetricKeys(record: Record<string, AttributionMetric> | undefined): string[] {
  if (!record) return [];
  const present = Object.keys(record);
  const known = METRIC_ORDER.filter(key => key in record);
  const extra = present.filter(key => !METRIC_ORDER.includes(key as (typeof METRIC_ORDER)[number]));
  return [...known, ...extra];
}

function LogEventForm({
  appKey,
  onCreated,
}: {
  appKey: string;
  onCreated: () => void;
}) {
  const [source, setSource] = useState<EventSource>("all");
  const [kind, setKind] = useState<string>("launch");
  const [date, setDate] = useState<string>(() => todayIso());
  const [title, setTitle] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const trimmed = title.trim();
    if (!trimmed || !date || busy) return;
    setBusy(true);
    setError("");
    try {
      await post("/api/releases/events", {
        app: appKey,
        source,
        date,
        kind,
        title: trimmed,
        note: note.trim(),
      });
      setTitle("");
      setNote("");
      setSource("all");
      setKind("launch");
      setDate(todayIso());
      onCreated();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="release-form" onSubmit={submit}>
      <div className="release-fields">
        <div className="release-field">
          {t("Date", "日期")}
          <DateField
            aria-label={t("Date", "日期")}
            value={date}
            onChange={setDate}
            min="1900-01-01"
            max="9998-12-31"
            required
          />
        </div>
        <div className="release-field">
          {t("Scope", "作用范围")}
          <Select
            aria-label={t("Scope", "作用范围")}
            value={source}
            onChange={value => setSource(value as EventSource)}
            options={[
              { value: "all", label: t("All platforms", "全平台") },
              { value: "ios", label: "App Store (iOS)" },
              { value: "play", label: "Google Play" },
            ]}
          />
        </div>
      </div>

      <div className="release-field">
        {t("Event type", "事件类型")}
        <Select
          aria-label={t("Event type", "事件类型")}
          value={kind}
          onChange={setKind}
          options={EVENT_KINDS.map(value => ({ value, label: kindMeta(value).label }))}
        />
      </div>

      <label>
        {t("Title", "标题")}
        <input
          required
          maxLength={120}
          value={title}
          onChange={e => setTitle(e.target.value)}
          placeholder={t("e.g. Product Hunt launch, X post, App Store Featured", "例如：Product Hunt 发布、推文推广、App Store 推荐")}
        />
      </label>

      <label>
        {t("Notes", "备注")}
        <textarea
          rows={3}
          maxLength={2000}
          value={note}
          onChange={e => setNote(e.target.value)}
          placeholder={t("Optional URL, channel, or campaign details…", "可选：链接、渠道或活动细节…")}
        />
      </label>

      {error && (
        <p className="alert critical" role="alert">
          {error}
        </p>
      )}

      <div className="release-form-actions">
        <button type="submit" className="btn primary" disabled={busy || !title.trim() || !date}>
          {busy ? t("Saving…", "保存中…") : t("Log event", "保存事件")}
        </button>
      </div>
    </form>
  );
}

export function MarketingEventsPanel({ appKey }: { appKey: string }) {
  const [win, setWin] = useState<AttributionWindow>("d3");
  const [showAll, setShowAll] = useState(false);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [revision, setRevision] = useState(0);
  const [confirmDeleteId, setConfirmDeleteId] = useState<number | null>(null);
  const [deletingId, setDeletingId] = useState<number | null>(null);
  const [deleteError, setDeleteError] = useState("");
  const [state, setState] = useState<{
    appKey: string;
    loading: boolean;
    events: AttributedEvent[];
    error: string;
  }>({ appKey, loading: true, events: [], error: "" });

  const refresh = () => setRevision(n => n + 1);

  useEffect(() => {
    setDrawerOpen(false);
  }, [appKey]);

  useEffect(() => {
    const controller = new AbortController();
    setState(prev => ({
      appKey,
      loading: true,
      events: prev.appKey === appKey ? prev.events : [],
      error: "",
    }));
    setConfirmDeleteId(null);
    setDeleteError("");
    const url = `/api/releases/events?app=${encodeURIComponent(appKey)}`;
    api<AttributedEvent[]>(url, { signal: controller.signal }).then(
      rows => {
        if (!controller.signal.aborted) {
          setState({
            appKey,
            loading: false,
            events: Array.isArray(rows) ? rows : [],
            error: "",
          });
        }
      },
      err => {
        if (!controller.signal.aborted) {
          setState(prev => ({
            appKey,
            loading: false,
            events: prev.appKey === appKey ? prev.events : [],
            error: errorText(err),
          }));
        }
      },
    );
    return () => controller.abort();
  }, [appKey, revision]);

  async function removeEvent(eventId: number) {
    if (demo || deletingId !== null) return;
    setDeletingId(eventId);
    setDeleteError("");
    try {
      const query = new URLSearchParams({ app: appKey });
      await del(`/api/releases/events/${eventId}?${query}`);
      setConfirmDeleteId(null);
      refresh();
    } catch (err) {
      setDeleteError(errorText(err));
    } finally {
      setDeletingId(null);
    }
  }

  const events = state.appKey === appKey ? state.events : [];
  const visibleEvents = showAll ? events : events.slice(0, 6);
  const k = win === "d3" ? 3 : 7;

  return (
    <>
      <Card
        title={t("Marketing & launch events", "营销与发布事件归因")}
        info={t(
          "Compares the k days immediately before an event against the k days starting on the event date. Percentage deltas are shown only when both before and after windows have full daily coverage.",
          "对比事件前 k 天与事件当天起 k 天的核心指标。仅当前后窗口均完整覆盖时才计算百分比变化，未完整窗口绝不伪造涨幅。",
        )}
        action={
          <>
            <div className="period-picker" role="group" aria-label={t("Attribution window", "归因窗口")}>
              <button
                type="button"
                aria-pressed={win === "d3"}
                onClick={() => setWin("d3")}
              >
                {t("+3d", "前后 3 天")}
              </button>
              <button
                type="button"
                aria-pressed={win === "d7"}
                onClick={() => setWin("d7")}
              >
                {t("+7d", "前后 7 天")}
              </button>
            </div>
            {!demo && (
              <button
                type="button"
                className="btn primary"
                onClick={() => setDrawerOpen(true)}
              >
                {t("Log event", "记录营销事件")}
              </button>
            )}
          </>
        }
      >
        {state.error && (
          <div className="alert critical" role="alert" style={{ marginBottom: 10, alignItems: "center", justifyContent: "space-between", flexWrap: "wrap" }}>
            <span className="txt">{state.error}</span>
            <button type="button" className="btn" onClick={refresh}>
              {t("Retry", "重试")}
            </button>
          </div>
        )}

        {deleteError && (
          <div className="alert critical" role="alert" style={{ marginBottom: 10 }}>
            <span className="txt">{deleteError}</span>
          </div>
        )}

        {state.loading && events.length === 0 ? (
          <p className="empty" style={{ margin: "6px 0" }}>
            {t("Loading events…", "正在加载事件…")}
          </p>
        ) : events.length === 0 ? (
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: 10, padding: "4px 0" }}>
            <p className="empty" style={{ margin: 0 }}>
              {t(
                "No marketing or launch events logged yet. Log a launch post, campaign, or store feature to track +3d / +7d lift automatically.",
                "暂无营销或发布事件。记录一次发帖、推广活动或商店推荐，自动核算前后 3 天／7 天的真实拉动。",
              )}
            </p>
            {!demo && (
              <button type="button" className="btn" onClick={() => setDrawerOpen(true)}>
                {t("Log first event", "记录第一条事件")}
              </button>
            )}
          </div>
        ) : (
          <>
            <ul style={{ listStyle: "none", margin: 0, padding: 0, display: "grid", gap: 10 }}>
              {visibleEvents.map(ev => {
                const badge = kindMeta(ev.kind);
                const scope = sourceMeta(ev.source);
                const attrMap = ev.attribution?.[win] ?? {};
                const keys = orderedMetricKeys(attrMap);
                const confirming = confirmDeleteId === ev.id;

                return (
                  <li
                    key={ev.id}
                    style={{
                      padding: "11px 14px",
                      borderRadius: 12,
                      border: "1px solid var(--rule)",
                      background: "var(--surface-sunk)",
                      display: "grid",
                      gap: 8,
                    }}
                  >
                    <div style={{ display: "flex", alignItems: "flex-start", justifyContent: "space-between", gap: "8px 12px", flexWrap: "wrap" }}>
                      <div style={{ display: "flex", alignItems: "center", flexWrap: "wrap", gap: "6px 8px", minWidth: 0 }}>
                        <span style={{ fontSize: 12.5, fontWeight: 600, color: "var(--ink-2)", fontVariantNumeric: "tabular-nums" }}>
                          {ev.date}
                        </span>
                        <span
                          style={{
                            display: "inline-flex",
                            alignItems: "center",
                            padding: "1px 8px",
                            borderRadius: 99,
                            fontSize: 11.5,
                            fontWeight: 620,
                            color: badge.color,
                            background: badge.bg,
                            border: `1px solid ${badge.border}`,
                          }}
                        >
                          {badge.label}
                        </span>
                        <span
                          style={{
                            display: "inline-flex",
                            alignItems: "center",
                            padding: "1px 7px",
                            borderRadius: 99,
                            fontSize: 11,
                            fontWeight: 600,
                            color: scope.color,
                            background: "var(--surface)",
                            border: "1px solid var(--rule)",
                          }}
                        >
                          {scope.label}
                        </span>
                        <strong style={{ fontSize: 13.5, fontWeight: 620, color: "var(--ink)", overflowWrap: "anywhere" }}>
                          {ev.title}
                        </strong>
                      </div>

                      {!demo && (
                        <div style={{ display: "inline-flex", alignItems: "center", gap: 6, flexShrink: 0 }}>
                          {confirming ? (
                            <>
                              <button
                                type="button"
                                className="btn danger"
                                disabled={deletingId === ev.id}
                                onClick={() => void removeEvent(ev.id)}
                                style={{ padding: "3px 9px", fontSize: 12 }}
                              >
                                {deletingId === ev.id ? t("Deleting…", "删除中…") : t("Confirm delete", "确认删除")}
                              </button>
                              <button
                                type="button"
                                className="btn"
                                disabled={deletingId === ev.id}
                                onClick={() => setConfirmDeleteId(null)}
                                style={{ padding: "3px 9px", fontSize: 12 }}
                              >
                                {t("Cancel", "取消")}
                              </button>
                            </>
                          ) : (
                            <button
                              type="button"
                              className="btn"
                              disabled={deletingId !== null}
                              onClick={() => { setConfirmDeleteId(ev.id); setDeleteError(""); }}
                              style={{ padding: "3px 9px", fontSize: 12 }}
                            >
                              {t("Delete", "删除")}
                            </button>
                          )}
                        </div>
                      )}
                    </div>

                    {ev.note && (
                      <p style={{ margin: 0, fontSize: 12.5, color: "var(--ink-3)", overflowWrap: "anywhere" }}>
                        {ev.note}
                      </p>
                    )}

                    <div style={{ display: "flex", alignItems: "center", flexWrap: "wrap", gap: 6 }}>
                      {keys.length > 0 ? (
                        keys.map(metric => {
                          const item = attrMap[metric];
                          if (!item) return null;
                          const label = metricLabel(metric);
                          const beforeStr = formatMetricValue(metric, item.before);
                          const afterStr = formatMetricValue(metric, item.after);
                          const hasDelta = item.complete && item.delta_pct != null;
                          const positive = hasDelta && (item.delta_pct as number) > 0;
                          const negative = hasDelta && (item.delta_pct as number) < 0;
                          const deltaStr = hasDelta
                            ? `${(item.delta_pct as number) > 0 ? "+" : ""}${(item.delta_pct as number).toFixed(1)}%`
                            : null;
                          const tooltip = `${label} (±${k}d): ${beforeStr} (${item.before_cov}/${k}d) → ${afterStr} (${item.after_cov}/${k}d)`;

                          const chipColor = positive
                            ? "var(--good-text)"
                            : negative
                              ? "var(--critical)"
                              : "var(--ink-2)";
                          const chipBg = positive
                            ? "color-mix(in oklab, var(--good) 12%, var(--surface))"
                            : negative
                              ? "color-mix(in oklab, var(--critical) 10%, var(--surface))"
                              : "var(--surface)";
                          const chipBorder = positive
                            ? "color-mix(in oklab, var(--good) 32%, transparent)"
                            : negative
                              ? "color-mix(in oklab, var(--critical) 30%, transparent)"
                              : "var(--rule)";

                          return (
                            <span
                              key={metric}
                              title={tooltip}
                              style={{
                                display: "inline-flex",
                                alignItems: "center",
                                gap: 6,
                                padding: "3px 9px",
                                borderRadius: 8,
                                fontSize: 12,
                                background: chipBg,
                                border: `1px solid ${chipBorder}`,
                                fontVariantNumeric: "tabular-nums",
                              }}
                            >
                              <span style={{ color: "var(--ink-3)", fontWeight: 500 }}>{label}</span>
                              {hasDelta && deltaStr ? (
                                <>
                                  <strong style={{ color: chipColor, fontWeight: 680 }}>{deltaStr}</strong>
                                  <span style={{ color: "var(--ink-3)", fontSize: 11.5 }}>
                                    {beforeStr} → {afterStr}
                                  </span>
                                </>
                              ) : (
                                <>
                                  <span style={{ color: "var(--ink-2)", fontWeight: 550 }}>
                                    {beforeStr} → {afterStr}
                                  </span>
                                  {!item.complete && (
                                    <span
                                      style={{
                                        fontSize: 11,
                                        color: "var(--ink-3)",
                                        padding: "0 5px",
                                        borderRadius: 99,
                                        background: "var(--surface-sunk)",
                                        border: "1px solid var(--rule)",
                                      }}
                                    >
                                      {item.after_cov < k
                                        ? t(`incomplete (${item.after_cov}/${k}d)`, `未完整 (${item.after_cov}/${k}天)`)
                                        : t(`incomplete (pre ${item.before_cov}/${k}d)`, `未完整 (前 ${item.before_cov}/${k}天)`)}
                                    </span>
                                  )}
                                </>
                              )}
                            </span>
                          );
                        })
                      ) : (
                        <span style={{ fontSize: 12, color: "var(--ink-3)" }}>
                          {t(`No overlapping metric data in ±${k}d window`, `前后 ${k} 天窗口内暂无可对比指标`)}
                        </span>
                      )}
                    </div>
                  </li>
                );
              })}
            </ul>

            {events.length > 6 && (
              <div style={{ marginTop: 10, display: "flex", justifyContent: "flex-start" }}>
                <button
                  type="button"
                  className="btn"
                  onClick={() => setShowAll(prev => !prev)}
                >
                  {showAll
                    ? t("Show less", "收起")
                    : t(`Show all (${events.length})`, `查看全部 (${events.length})`)}
                </button>
              </div>
            )}
          </>
        )}
      </Card>

      {!demo && (
        <Drawer
          open={drawerOpen}
          title={t("Log marketing event", "记录营销事件")}
          onClose={() => setDrawerOpen(false)}
        >
          <LogEventForm
            key={appKey}
            appKey={appKey}
            onCreated={() => {
              setDrawerOpen(false);
              refresh();
            }}
          />
        </Drawer>
      )}
    </>
  );
}
