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
import type {
  AppleDiagnosticMetric,
  AppleDiagnosticSignature,
  DiagnosticLogEntry,
  Feedback,
  PhasedReleaseInfo,
  PlayErrorIssue,
  PlayRolloutInfo,
  ReleaseWindow,
  Retrospective,
} from "../types";
import { FeedbackList } from "./FeedbackList";
import "../boards/release-observation.css";

const CHECKPOINTS = [1, 3, 7, 14];
const EVIDENCE_TABS = ["acquisition", "crashes", "reviews", "daily"] as const;
type EvidenceTab = typeof EVIDENCE_TABS[number];
const eventKinds = [
  "launch",
  "campaign",
  "featured",
  "rollout",
  "full_rollout",
  "price",
  "store_assets",
  "rollback",
  "other",
] as const;
type EventKind = typeof eventKinds[number];
type TimelineEventKind = EventKind | "app_event" | (string & {});

function kindName(kind: TimelineEventKind) {
  switch (kind) {
    case "launch": return t("Launch", "宣传发布");
    case "featured": return t("Featured", "商店推荐");
    case "rollout": return t("Phased rollout", "灰度发布");
    case "full_rollout": return t("Full rollout", "全量发布");
    case "price": return t("Price change", "改价");
    case "store_assets": return t("Store assets", "商店素材");
    case "campaign": return t("Campaign", "推广活动");
    case "rollback": return t("Rollback", "回滚");
    case "other": return t("Other", "其他");
    case "app_event": return t("App Event", "App 内活动");
    default: return kind;
  }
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
type Event = {
  id: number | null;
  source?: "ios" | "play" | "all";
  date: string;
  kind: TimelineEventKind;
  title: string;
  note: string;
  readonly?: boolean;
};

export interface ObservationDiagnostics {
  signatures: AppleDiagnosticSignature[];
  metrics: AppleDiagnosticMetric[];
  version_matched: boolean;
  metrics_version_matched: boolean;
  permission_denied: boolean;
}

export interface Observation {
  source?: "ios" | "play";
  version?: string;
  state?: string | null;
  date: string;
  date_source: "manual" | "phased_release" | "version_created" | "first_seen";
  observed_date: string | null;
  observed_timestamp?: string | null;
  phased_release?: PhasedReleaseInfo | null;
  play_rollout?: PlayRolloutInfo | null;
  diagnostics?: ObservationDiagnostics | null;
  error_issues?: PlayErrorIssue[];
  error_issues_version_matched?: boolean;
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

const PHASED_DAY_PERCENT: Record<number, string> = {
  1: "1%", 2: "2%", 3: "5%", 4: "10%", 5: "20%", 6: "50%", 7: "100%",
};
type PhasedAction = "PAUSE" | "RESUME" | "COMPLETE";
type PlayRolloutAction = "HALT" | "RESUME" | "UPDATE_FRACTION" | "COMPLETE";
const PLAY_FRACTION_PRESETS = [10, 25, 50, 75] as const;

function playTrackLabel(track: string) {
  switch (track.toLowerCase()) {
    case "production": return t("Production", "正式版");
    case "beta": return "Beta";
    case "alpha": return "Alpha";
    case "internal": return "Internal";
    default: return track;
  }
}

function playRolloutStateMeta(status: string): { label: string; color: string; bg: string; border: string } {
  switch (status) {
    case "inProgress":
      return {
        label: t("In progress", "放量中"),
        color: "var(--src-play)",
        bg: "color-mix(in oklab, var(--src-play) 12%, transparent)",
        border: "color-mix(in oklab, var(--src-play) 36%, transparent)",
      };
    case "halted":
      return {
        label: t("Halted", "已暂停"),
        color: "var(--warning)",
        bg: "color-mix(in oklab, var(--warning) 14%, transparent)",
        border: "color-mix(in oklab, var(--warning) 40%, transparent)",
      };
    case "completed":
      return {
        label: t("Completed", "已全量"),
        color: "var(--good-text)",
        bg: "color-mix(in oklab, var(--good) 14%, transparent)",
        border: "color-mix(in oklab, var(--good) 35%, transparent)",
      };
    case "draft":
      return {
        label: t("Draft", "草稿"),
        color: "var(--ink-3)",
        bg: "var(--surface-sunk)",
        border: "var(--rule-strong)",
      };
    default:
      return {
        label: status || "—",
        color: "var(--ink-2)",
        bg: "var(--surface-sunk)",
        border: "var(--rule-strong)",
      };
  }
}

function PlayRolloutStrip({
  data,
  rollout,
  selection,
  horizon,
  readOnly,
  onReplaceObservation,
  refresh,
}: {
  data: Observation;
  rollout: PlayRolloutInfo;
  selection: Selection;
  horizon: number;
  readOnly: boolean;
  onReplaceObservation: (next: Observation) => void;
  refresh: () => void;
}) {
  const [pendingAction, setPendingAction] = useState<PlayRolloutAction | null>(null);
  const [fractionInput, setFractionInput] = useState<string>(() => {
    const currentPct = rollout.user_fraction != null ? Math.round(rollout.user_fraction * 100) : 25;
    const nextPreset = PLAY_FRACTION_PRESETS.find(p => p > currentPct) ?? Math.min(99, Math.max(1, currentPct));
    return String(nextPreset);
  });
  const [busy, setBusy] = useState(false);
  const [statusMsg, setStatusMsg] = useState("");
  const [errorMsg, setErrorMsg] = useState("");

  const badge = playRolloutStateMeta(rollout.status);
  const trackLabel = playTrackLabel(rollout.track);
  const canControl = !readOnly && (rollout.status === "inProgress" || rollout.status === "halted");
  const pct = rollout.user_fraction != null
    ? Math.max(0, Math.min(100, Math.round(rollout.user_fraction * 100)))
    : rollout.status === "completed"
      ? 100
      : null;
  const parsedPct = Number(fractionInput);
  const validFraction = Number.isInteger(parsedPct) && parsedPct >= 1 && parsedPct <= 99;
  const versionCode = rollout.version_codes.includes(selection.version)
    ? selection.version
    : (rollout.version_codes[0] || selection.version);

  function openAction(action: PlayRolloutAction) {
    setPendingAction(action);
    setErrorMsg("");
    setStatusMsg("");
    if (action === "UPDATE_FRACTION") {
      const currentPct = rollout.user_fraction != null ? Math.round(rollout.user_fraction * 100) : 25;
      const suggested = PLAY_FRACTION_PRESETS.find(p => p > currentPct) ?? Math.min(99, Math.max(1, currentPct));
      setFractionInput(String(suggested));
    }
  }

  function confirmPrompt(action: PlayRolloutAction) {
    if (action === "COMPLETE") {
      return t(
        `Release build ${versionCode} on ${trackLabel} to 100% of users immediately? This action cannot be undone.`,
        `确定将 ${trackLabel} 轨道上的版本代码 ${versionCode} 立即向 100% 用户全量发布？此操作不可撤销。`,
      );
    }
    if (action === "HALT") {
      return t(
        `Halt Google Play staged rollout for build ${versionCode}? New users stop receiving the update until resumed.`,
        `确定暂停版本代码 ${versionCode} 的 Google Play 灰度放量？恢复前将停止向新用户推送。`,
      );
    }
    if (action === "RESUME") {
      return t(
        `Resume Google Play staged rollout for build ${versionCode}${pct != null ? ` at ${pct}%` : ""}?`,
        `确定恢复版本代码 ${versionCode} 的 Google Play 灰度放量${pct != null ? `（当前 ${pct}%）` : ""}？`,
      );
    }
    return t(
      `Choose the target rollout percentage (1–99%) for build ${versionCode} on ${trackLabel}.`,
      `选择 ${trackLabel} 轨道版本代码 ${versionCode} 的目标放量比例（1–99%）。`,
    );
  }

  function confirmButtonLabel(action: PlayRolloutAction) {
    if (busy) return t("Updating…", "更新中…");
    if (action === "COMPLETE") return t("Confirm release to 100%", "确认立即全量");
    if (action === "HALT") return t("Confirm halt", "确认暂停");
    if (action === "RESUME") return t("Confirm resume", "确认恢复");
    return validFraction
      ? t(`Confirm ${parsedPct}% rollout`, `确认调整为 ${parsedPct}%`)
      : t("Confirm percentage", "确认比例");
  }

  async function runAction() {
    if (!pendingAction || busy || readOnly) return;
    if (pendingAction === "UPDATE_FRACTION" && !validFraction) return;
    setBusy(true);
    setErrorMsg("");
    setStatusMsg("");
    try {
      const payload: Record<string, unknown> = {
        app: selection.app,
        track: rollout.track,
        version_code: versionCode,
        version: selection.version,
        action: pendingAction,
        days: horizon,
      };
      if (pendingAction === "UPDATE_FRACTION") {
        payload.user_fraction = Number((parsedPct / 100).toFixed(2));
      }
      const res = await post<Observation | { ok: true; play_rollout: PlayRolloutInfo }>(
        "/api/releases/play-rollout",
        payload,
      );
      if (res && "days" in res && Array.isArray(res.days)) {
        onReplaceObservation(res);
      } else if (res && "play_rollout" in res) {
        onReplaceObservation({ ...data, play_rollout: res.play_rollout });
        refresh();
      } else {
        refresh();
      }
      setStatusMsg(t("Google Play rollout updated.", "Google Play 灰度状态已更新。"));
      setPendingAction(null);
    } catch (err) {
      setErrorMsg(errorText(err));
      setPendingAction(null);
    } finally {
      setBusy(false);
    }
  }

  const barColor = rollout.status === "halted"
    ? "var(--warning)"
    : rollout.status === "completed"
      ? "var(--good)"
      : "var(--src-play)";

  return (
    <section
      className="card"
      aria-label={t("Google Play staged rollout", "Google Play 灰度放量")}
      style={{ padding: "14px 18px", display: "grid", gap: 10 }}
    >
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: "8px 14px" }}>
        <div style={{ display: "flex", alignItems: "center", flexWrap: "wrap", gap: "6px 10px", fontSize: 13 }}>
          <strong style={{ fontWeight: 630 }}>{t("Play staged rollout", "Play 灰度放量")}</strong>
          <span
            style={{
              display: "inline-flex",
              alignItems: "center",
              padding: "2px 8px",
              borderRadius: 99,
              fontSize: 11.5,
              fontWeight: 620,
              color: "var(--ink-2)",
              background: "var(--surface-sunk)",
              border: "1px solid var(--rule-strong)",
            }}
          >
            {trackLabel}
          </span>
          <span
            style={{
              display: "inline-flex",
              alignItems: "center",
              padding: "2px 9px",
              borderRadius: 99,
              fontSize: 11.5,
              fontWeight: 650,
              color: badge.color,
              background: badge.bg,
              border: `1px solid ${badge.border}`,
            }}
          >
            {badge.label}
          </span>
          {pct != null && (
            <span style={{ display: "inline-flex", alignItems: "center", gap: 7, color: "var(--ink-2)", fontVariantNumeric: "tabular-nums" }}>
              <span
                aria-hidden="true"
                style={{
                  display: "inline-block",
                  width: 72,
                  height: 7,
                  borderRadius: 99,
                  background: "var(--surface-sunk)",
                  border: "1px solid var(--rule)",
                  overflow: "hidden",
                }}
              >
                <span
                  style={{
                    display: "block",
                    height: "100%",
                    width: `${pct}%`,
                    background: barColor,
                    borderRadius: 99,
                  }}
                />
              </span>
              <strong>{pct}%</strong>
            </span>
          )}
          {rollout.version_codes.length > 0 && (
            <span style={{ color: "var(--ink-3)", fontSize: 12, fontVariantNumeric: "tabular-nums" }}>
              {t("Version codes", "版本代码")}: {rollout.version_codes.join(", ")}
              {rollout.name && rollout.name !== rollout.version_codes.join(", ") ? ` · ${rollout.name}` : ""}
            </span>
          )}
        </div>

        <div style={{ display: "flex", alignItems: "center", flexWrap: "wrap", gap: 8 }}>
          {canControl && rollout.status === "inProgress" && (
            <>
              <button
                type="button"
                className="btn"
                disabled={busy}
                onClick={() => openAction("HALT")}
              >
                {t("Halt rollout", "暂停灰度")}
              </button>
              <button
                type="button"
                className="btn"
                disabled={busy}
                onClick={() => openAction("UPDATE_FRACTION")}
              >
                {t("Update %", "调整比例")}
              </button>
              <button
                type="button"
                className="btn"
                disabled={busy}
                onClick={() => openAction("COMPLETE")}
              >
                {t("Release to 100%", "立即全量")}
              </button>
            </>
          )}
          {canControl && rollout.status === "halted" && (
            <>
              <button
                type="button"
                className="btn primary"
                disabled={busy}
                onClick={() => openAction("RESUME")}
              >
                {t("Resume rollout", "恢复灰度")}
              </button>
              <button
                type="button"
                className="btn"
                disabled={busy}
                onClick={() => openAction("UPDATE_FRACTION")}
              >
                {t("Update %", "调整比例")}
              </button>
              <button
                type="button"
                className="btn"
                disabled={busy}
                onClick={() => openAction("COMPLETE")}
              >
                {t("Release to 100%", "立即全量")}
              </button>
            </>
          )}
          {readOnly && (rollout.status === "inProgress" || rollout.status === "halted") && (
            <span style={{ fontSize: 12, color: "var(--ink-3)" }}>
              {t("Read-only in demo", "演示模式只读")}
            </span>
          )}
        </div>
      </div>

      {pendingAction && (
        <div
          className={pendingAction === "COMPLETE" ? "alert critical" : "alert"}
          role="region"
          aria-label={t("Confirm Google Play rollout action", "确认 Google Play 灰度操作")}
          style={{ alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: 10 }}
        >
          <div style={{ display: "grid", gap: 8, flex: "1 1 280px" }}>
            <span className="txt">{confirmPrompt(pendingAction)}</span>
            {pendingAction === "UPDATE_FRACTION" && (
              <div style={{ display: "flex", alignItems: "center", flexWrap: "wrap", gap: 6 }}>
                {PLAY_FRACTION_PRESETS.map(preset => (
                  <button
                    key={preset}
                    type="button"
                    className={Number(fractionInput) === preset ? "btn primary" : "btn"}
                    disabled={busy}
                    onClick={() => setFractionInput(String(preset))}
                    style={{ padding: "4px 10px", fontSize: 12.5 }}
                  >
                    {preset}%
                  </button>
                ))}
                <label style={{ display: "inline-flex", alignItems: "center", gap: 5, fontSize: 12.5, color: "var(--ink-2)", marginLeft: 4 }}>
                  <span>{t("Custom", "自定义")}</span>
                  <input
                    type="number"
                    min={1}
                    max={99}
                    step={1}
                    value={fractionInput}
                    disabled={busy}
                    aria-label={t("Custom rollout percentage", "自定义灰度比例")}
                    onChange={e => setFractionInput(e.target.value)}
                    style={{
                      width: 68,
                      padding: "4px 8px",
                      borderRadius: 7,
                      border: "1px solid var(--rule-strong)",
                      background: "var(--surface-sunk)",
                      color: "inherit",
                      fontVariantNumeric: "tabular-nums",
                    }}
                  />
                  <span>%</span>
                </label>
                {!validFraction && (
                  <span style={{ fontSize: 12, color: "var(--critical)" }}>
                    {t("Enter an integer from 1 to 99.", "请输入 1–99 之间的整数。")}
                  </span>
                )}
              </div>
            )}
          </div>
          <div style={{ display: "inline-flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
            <button
              type="button"
              className={pendingAction === "COMPLETE" ? "btn danger" : "btn primary"}
              disabled={busy || (pendingAction === "UPDATE_FRACTION" && !validFraction)}
              onClick={() => void runAction()}
            >
              {confirmButtonLabel(pendingAction)}
            </button>
            <button
              type="button"
              className="btn"
              disabled={busy}
              onClick={() => setPendingAction(null)}
            >
              {t("Cancel", "取消")}
            </button>
          </div>
        </div>
      )}

      {statusMsg && (
        <div className="alert good" role="status">
          <span className="txt">{statusMsg}</span>
        </div>
      )}
      {errorMsg && (
        <div className="alert critical" role="alert">
          <span className="txt">{errorMsg}</span>
        </div>
      )}
    </section>
  );
}

interface DiagnosticLogsResponse {
  signature_id: string;
  sample: boolean;
  logs: DiagnosticLogEntry[];
}

function DiagnosticLogsDrawer({
  app,
  signature,
  onClose,
}: {
  app: string;
  signature: AppleDiagnosticSignature | null;
  onClose: () => void;
}) {
  const sigId = signature?.id ?? "";
  const [reloadNonce, setReloadNonce] = useState(0);
  const [state, setState] = useState<{
    key: string;
    loading: boolean;
    data?: DiagnosticLogsResponse;
    error?: string;
  }>({ key: "", loading: false });

  useEffect(() => {
    if (!sigId) return;
    const key = `${app}/${sigId}#${reloadNonce}`;
    const controller = new AbortController();
    setState({ key, loading: true });
    const query = new URLSearchParams({ app, signature_id: sigId });
    api<DiagnosticLogsResponse>(`/api/releases/diagnostic-logs?${query}`, { signal: controller.signal }).then(
      data => {
        if (!controller.signal.aborted) {
          setState({ key, loading: false, data });
        }
      },
      err => {
        if (!controller.signal.aborted) {
          setState({ key, loading: false, error: errorText(err) });
        }
      },
    );
    return () => controller.abort();
  }, [app, sigId, reloadNonce]);

  return (
    <Drawer
      open={Boolean(signature && sigId)}
      title={t("Diagnostic stack trace", "诊断堆栈日志")}
      onClose={onClose}
    >
      {signature && (
        <div style={{ display: "grid", gap: 14 }}>
          <div
            style={{
              padding: "10px 12px",
              borderRadius: 10,
              border: "1px solid var(--rule)",
              background: "var(--surface-sunk)",
              display: "grid",
              gap: 6,
            }}
          >
            <div style={{ display: "flex", alignItems: "center", flexWrap: "wrap", gap: 6, fontSize: 12 }}>
              {signature.type && (
                <span
                  style={{
                    padding: "1px 8px",
                    borderRadius: 99,
                    fontWeight: 620,
                    background: "var(--surface)",
                    border: "1px solid var(--rule-strong)",
                    color: "var(--ink-2)",
                  }}
                >
                  {signature.type}
                </span>
              )}
              {signature.version && (
                <span style={{ color: "var(--ink-3)", fontVariantNumeric: "tabular-nums" }}>
                  v{signature.version}
                </span>
              )}
              {signature.weight != null && (
                <span style={{ color: "var(--ink-3)", fontVariantNumeric: "tabular-nums" }}>
                  {t("Weight", "权重")} {round(signature.weight, 1)}%
                </span>
              )}
              {state.data?.sample && (
                <span
                  style={{
                    padding: "1px 8px",
                    borderRadius: 99,
                    fontWeight: 620,
                    color: "var(--warning)",
                    background: "color-mix(in oklab, var(--warning) 14%, transparent)",
                    border: "1px solid color-mix(in oklab, var(--warning) 36%, transparent)",
                  }}
                >
                  {t("Sample data", "示例堆栈")}
                </span>
              )}
            </div>
            <div
              style={{
                fontFamily: "ui-monospace, SFMono-Regular, Menlo, monospace",
                fontSize: 12,
                color: "var(--ink)",
                overflowWrap: "anywhere",
              }}
            >
              {signature.signature || "—"}
            </div>
          </div>

          {state.loading && (
            <p className="empty" style={{ margin: "4px 0" }}>
              {t("Fetching diagnostic stack traces from App Store Connect…", "正在从 App Store Connect 拉取诊断堆栈…")}
            </p>
          )}

          {state.error && (
            <div className="alert critical" role="alert" style={{ alignItems: "center", justifyContent: "space-between", flexWrap: "wrap" }}>
              <span className="txt">{state.error}</span>
              <button type="button" className="btn" onClick={() => setReloadNonce(n => n + 1)}>
                {t("Retry", "重试")}
              </button>
            </div>
          )}

          {!state.loading && !state.error && state.data && (
            state.data.logs.length === 0 ? (
              <p className="empty">
                {t("No stack traces returned for this diagnostic signature.", "该诊断签名暂无可展示的堆栈日志。")}
              </p>
            ) : (
              <div style={{ display: "grid", gap: 14 }}>
                {state.data.logs.map((entry, idx) => (
                  <article
                    key={`${entry.version}-${entry.build}-${entry.device}-${idx}`}
                    style={{
                      padding: "12px 14px",
                      borderRadius: 10,
                      border: "1px solid var(--rule)",
                      background: "var(--surface)",
                      display: "grid",
                      gap: 10,
                    }}
                  >
                    <div style={{ display: "flex", alignItems: "center", flexWrap: "wrap", gap: 6, fontSize: 12 }}>
                      <strong style={{ fontSize: 12.5, color: "var(--ink)" }}>
                        #{idx + 1}
                      </strong>
                      {entry.version && (
                        <span style={{ padding: "1px 7px", borderRadius: 6, background: "var(--surface-sunk)", border: "1px solid var(--rule)", color: "var(--ink-2)" }}>
                          v{entry.version}{entry.build ? ` (${entry.build})` : ""}
                        </span>
                      )}
                      {entry.os_version && (
                        <span style={{ padding: "1px 7px", borderRadius: 6, background: "var(--surface-sunk)", border: "1px solid var(--rule)", color: "var(--ink-2)" }}>
                          {entry.os_version}
                        </span>
                      )}
                      {entry.device && (
                        <span style={{ padding: "1px 7px", borderRadius: 6, background: "var(--surface-sunk)", border: "1px solid var(--rule)", color: "var(--ink-2)" }}>
                          {entry.device}
                        </span>
                      )}
                    </div>

                    {entry.termination_reason && (
                      <div style={{ fontSize: 12.5, color: "var(--critical)", overflowWrap: "anywhere" }}>
                        <strong>{t("Termination", "终止原因")}:</strong> {entry.termination_reason}
                      </div>
                    )}

                    {entry.frames.length > 0 ? (
                      <pre
                        style={{
                          margin: 0,
                          padding: "10px 12px",
                          borderRadius: 8,
                          background: "var(--surface-sunk)",
                          border: "1px solid var(--rule)",
                          fontFamily: "ui-monospace, SFMono-Regular, Menlo, monospace",
                          fontSize: 12,
                          lineHeight: 1.55,
                          overflowX: "auto",
                          color: "var(--ink)",
                        }}
                      >
                        {entry.frames.map((frame, frameIdx) => `${String(frameIdx).padStart(2, " ")}  ${frame}`).join("\n")}
                      </pre>
                    ) : (
                      <p className="empty" style={{ margin: 0 }}>
                        {t("No call stack frames in this log entry.", "此条日志未包含调用栈帧。")}
                      </p>
                    )}
                  </article>
                ))}
              </div>
            )
          )}
        </div>
      )}
    </Drawer>
  );
}

function errorText(error: unknown) {
  return error instanceof Error ? error.message : String(error);
}

function dateSource(data: Observation) {
  if (data.date_source === "manual") return t("Confirmed rollout", "已确认放量");
  if (data.date_source === "phased_release") return t("Phased release start", "分阶段放量首日");
  return data.date_source === "first_seen"
    ? t("Estimated · first observed", "估计 · 首次观测")
    : t("Estimated · version created", "估计 · 版本创建");
}

function phasedStateMeta(state: string): { label: string; color: string; bg: string; border: string } {
  switch (state) {
    case "ACTIVE":
      return {
        label: t("ACTIVE", "放量中"),
        color: "var(--accent)",
        bg: "color-mix(in oklab, var(--accent) 12%, transparent)",
        border: "color-mix(in oklab, var(--accent) 35%, transparent)",
      };
    case "PAUSED":
      return {
        label: t("PAUSED", "已暂停"),
        color: "var(--warning)",
        bg: "color-mix(in oklab, var(--warning) 14%, transparent)",
        border: "color-mix(in oklab, var(--warning) 40%, transparent)",
      };
    case "COMPLETE":
      return {
        label: t("COMPLETE", "已全量"),
        color: "var(--good-text)",
        bg: "color-mix(in oklab, var(--good) 14%, transparent)",
        border: "color-mix(in oklab, var(--good) 35%, transparent)",
      };
    case "INACTIVE":
      return {
        label: t("INACTIVE", "未开始"),
        color: "var(--ink-3)",
        bg: "var(--surface-sunk)",
        border: "var(--rule-strong)",
      };
    default:
      return {
        label: state,
        color: "var(--ink-2)",
        bg: "var(--surface-sunk)",
        border: "var(--rule-strong)",
      };
  }
}

function PhasedReleaseStrip({
  data,
  phased,
  selection,
  horizon,
  readOnly,
  onReplaceObservation,
  refresh,
}: {
  data: Observation;
  phased: PhasedReleaseInfo;
  selection: Selection;
  horizon: number;
  readOnly: boolean;
  onReplaceObservation: (next: Observation) => void;
  refresh: () => void;
}) {
  const [pendingAction, setPendingAction] = useState<PhasedAction | null>(null);
  const [busy, setBusy] = useState(false);
  const [statusMsg, setStatusMsg] = useState("");
  const [errorMsg, setErrorMsg] = useState("");

  const badge = phasedStateMeta(phased.state);
  const dayPct = phased.current_day != null ? PHASED_DAY_PERCENT[phased.current_day] : undefined;
  const canControl = !readOnly && (phased.state === "ACTIVE" || phased.state === "PAUSED");

  function confirmPrompt(action: PhasedAction) {
    if (action === "COMPLETE") {
      return t(
        `Release v${selection.version} to 100% of users immediately? This action cannot be undone.`,
        `确定将 v${selection.version} 立即向 100% 用户全量发布？此操作不可撤销。`,
      );
    }
    if (action === "PAUSE") {
      return t(
        "Pause App Store phased release? Rollout expansion will halt until resumed (up to 30 days total).",
        "确定暂停 App Store 分阶段放量？恢复前将停止自动扩大覆盖比例（累计最多暂停 30 天）。",
      );
    }
    return t(
      "Resume App Store phased release from its current rollout day?",
      "确定从当前放量进度恢复 App Store 分阶段放量？",
    );
  }

  function confirmButtonLabel(action: PhasedAction) {
    if (busy) return t("Updating…", "更新中…");
    if (action === "COMPLETE") return t("Confirm release to all", "确认立即全量");
    if (action === "PAUSE") return t("Confirm pause", "确认暂停");
    return t("Confirm resume", "确认恢复");
  }

  async function runAction() {
    if (!pendingAction || busy || readOnly) return;
    setBusy(true);
    setErrorMsg("");
    setStatusMsg("");
    try {
      const res = await post<Observation | { ok: true; phased_release: PhasedReleaseInfo }>(
        "/api/releases/phased-release",
        {
          app: selection.app,
          version: selection.version,
          action: pendingAction,
          days: horizon,
        },
      );
      if (res && "days" in res && Array.isArray(res.days)) {
        onReplaceObservation(res);
      } else if (res && "phased_release" in res) {
        onReplaceObservation({ ...data, phased_release: res.phased_release });
        refresh();
      } else {
        refresh();
      }
      setStatusMsg(t("Phased release updated.", "分阶段放量状态已更新。"));
      setPendingAction(null);
    } catch (err) {
      setErrorMsg(errorText(err));
      setPendingAction(null);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section
      className="card"
      aria-label={t("App Store phased release", "App Store 分阶段放量")}
      style={{ padding: "14px 18px", display: "grid", gap: 10 }}
    >
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: "8px 14px" }}>
        <div style={{ display: "flex", alignItems: "center", flexWrap: "wrap", gap: "6px 10px", fontSize: 13 }}>
          <strong style={{ fontWeight: 630 }}>{t("Phased release", "分阶段放量")}</strong>
          <span
            style={{
              display: "inline-flex",
              alignItems: "center",
              padding: "2px 9px",
              borderRadius: 99,
              fontSize: 11.5,
              fontWeight: 650,
              color: badge.color,
              background: badge.bg,
              border: `1px solid ${badge.border}`,
            }}
          >
            {badge.label}
          </span>
          {phased.current_day != null && (
            <span style={{ color: "var(--ink-2)", fontVariantNumeric: "tabular-nums" }}>
              {t(`Day ${phased.current_day}/7`, `第 ${phased.current_day}/7 天`)}
              {dayPct ? ` · ${dayPct}` : ""}
            </span>
          )}
          {phased.current_day == null && phased.state === "COMPLETE" && (
            <span style={{ color: "var(--ink-2)", fontVariantNumeric: "tabular-nums" }}>100%</span>
          )}
          {phased.start_date && (
            <span style={{ color: "var(--ink-3)", fontSize: 12, fontVariantNumeric: "tabular-nums" }}>
              {t("Started", "始于")} {phased.start_date.slice(0, 10)}
            </span>
          )}
          {phased.pause_duration != null && phased.pause_duration > 0 && (
            <span style={{ color: "var(--warning)", fontSize: 12, fontVariantNumeric: "tabular-nums" }}>
              {t(`Paused ${phased.pause_duration}d`, `已累计暂停 ${phased.pause_duration} 天`)}
            </span>
          )}
        </div>

        <div style={{ display: "flex", alignItems: "center", flexWrap: "wrap", gap: 8 }}>
          {canControl && phased.state === "ACTIVE" && (
            <>
              <button
                type="button"
                className="btn"
                disabled={busy}
                onClick={() => { setPendingAction("PAUSE"); setErrorMsg(""); setStatusMsg(""); }}
              >
                {t("Pause rollout", "暂停放量")}
              </button>
              <button
                type="button"
                className="btn"
                disabled={busy}
                onClick={() => { setPendingAction("COMPLETE"); setErrorMsg(""); setStatusMsg(""); }}
              >
                {t("Release to all", "立即全量")}
              </button>
            </>
          )}
          {canControl && phased.state === "PAUSED" && (
            <>
              <button
                type="button"
                className="btn primary"
                disabled={busy}
                onClick={() => { setPendingAction("RESUME"); setErrorMsg(""); setStatusMsg(""); }}
              >
                {t("Resume rollout", "恢复放量")}
              </button>
              <button
                type="button"
                className="btn"
                disabled={busy}
                onClick={() => { setPendingAction("COMPLETE"); setErrorMsg(""); setStatusMsg(""); }}
              >
                {t("Release to all", "立即全量")}
              </button>
            </>
          )}
          {readOnly && (phased.state === "ACTIVE" || phased.state === "PAUSED") && (
            <span style={{ fontSize: 12, color: "var(--ink-3)" }}>
              {t("Read-only in demo", "演示模式只读")}
            </span>
          )}
        </div>
      </div>

      {pendingAction && (
        <div
          className={pendingAction === "COMPLETE" ? "alert critical" : "alert"}
          role="region"
          aria-label={t("Confirm phased release action", "确认分阶段放量操作")}
          style={{ alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: 10 }}
        >
          <span className="txt">{confirmPrompt(pendingAction)}</span>
          <div style={{ display: "inline-flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
            <button
              type="button"
              className={pendingAction === "COMPLETE" ? "btn danger" : "btn primary"}
              disabled={busy}
              onClick={() => void runAction()}
            >
              {confirmButtonLabel(pendingAction)}
            </button>
            <button
              type="button"
              className="btn"
              disabled={busy}
              onClick={() => setPendingAction(null)}
            >
              {t("Cancel", "取消")}
            </button>
          </div>
        </div>
      )}

      {statusMsg && (
        <div className="alert good" role="status">
          <span className="txt">{statusMsg}</span>
        </div>
      )}
      {errorMsg && (
        <div className="alert critical" role="alert">
          <span className="txt">{errorMsg}</span>
        </div>
      )}
    </section>
  );
}

function MatchBadge({ matched, version, prefix = "" }: { matched: boolean; version: string; prefix?: string }) {
  return (
    <span
      style={{
        display: "inline-flex",
        alignItems: "center",
        padding: "1px 8px",
        borderRadius: 99,
        fontSize: 11.5,
        fontWeight: 600,
        color: matched ? "var(--good-text)" : "var(--ink-3)",
        background: matched ? "color-mix(in oklab, var(--good) 14%, transparent)" : "var(--surface-sunk)",
        border: `1px solid ${matched ? "color-mix(in oklab, var(--good) 35%, transparent)" : "var(--rule-strong)"}`,
      }}
    >
      {matched
        ? t(`Matched ${prefix}${version}`, `已匹配 ${prefix}${version}`)
        : t("Top 5 overall fallback", "全应用 Top 5 兜底")}
    </span>
  );
}

function formatVersionRange(first: string | null, last: string | null) {
  if (first && last) return first === last ? first : `${first} – ${last}`;
  return first || last || "—";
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
  const [eventSource, setEventSource] = useState<"ios" | "play" | "all">(selection.source);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => { setDate(data.date); }, [data.date]);
  useEffect(() => { setEventSource(selection.source); }, [selection.source]);

  const currentStoreLabel = selection.source === "ios"
    ? t("Current store (App Store)", "当前商店（App Store）")
    : t("Current store (Google Play)", "当前商店（Google Play）");

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const values = new FormData(form);
    setBusy(true);
    setError("");
    try {
      await post("/api/releases/events", {
        app: selection.app, source: eventSource, date, kind,
        title: values.get("title"), note: values.get("note"),
      });
      form.reset();
      setDate(data.date);
      setKind("campaign");
      setEventSource(selection.source);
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
      <div className="release-field">{t("Scope", "作用范围")}
        <Select aria-label={t("Scope", "作用范围")} value={eventSource}
          onChange={value => setEventSource(value as "ios" | "play" | "all")}
          options={[
            { value: selection.source, label: currentStoreLabel },
            { value: "all", label: t("All platforms (app-wide)", "全平台（应用级）") },
          ]} />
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
    if (event.readonly || event.id == null) return;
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
  const events = [...data.events].sort((a, b) => a.date.localeCompare(b.date) || (a.id ?? -1) - (b.id ?? -1));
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
      {timeline.map(({ date, event }, idx) => {
        const isReadonly = Boolean(event && (event.readonly || event.id == null));
        const isAppEvent = event?.kind === "app_event";
        const itemKey = event
          ? (event.id != null ? `ev-${event.id}` : `ro-${event.date}-${event.kind}-${event.title}-${idx}`)
          : "rollout";
        return (
          <li key={itemKey}>
            <button type="button" className="review-link" onClick={() => focus(date)}>{date}</button>
            <div>
              <strong>{event?.title ?? `${selection.version} · ${dateSource(data)}`}</strong>
              {event && (
                isAppEvent ? (
                  <small style={{ display: "inline-flex", alignItems: "center", gap: 6, flexWrap: "wrap", marginTop: 3 }}>
                    <span
                      style={{
                        display: "inline-flex",
                        alignItems: "center",
                        padding: "1px 7px",
                        borderRadius: 99,
                        fontSize: 11,
                        fontWeight: 620,
                        color: "var(--src-ios)",
                        background: "color-mix(in oklab, var(--src-ios) 11%, transparent)",
                        border: "1px solid color-mix(in oklab, var(--src-ios) 34%, transparent)",
                      }}
                    >
                      {t("App Event", "App 内活动")}
                    </span>
                  </small>
                ) : (
                  <small>
                    {kindName(event.kind)}
                    {event.source === "all" && ` · ${t("All platforms", "全平台")}`}
                  </small>
                )
              )}
              {(event?.note || (!event && data.note)) && <p>{event?.note || data.note}</p>}
            </div>
            {event && !isReadonly && !readOnly && <button type="button" className="btn" disabled={busy}
              onClick={() => void remove(event)}>{t("Remove", "删除")}</button>}
          </li>
        );
      })}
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

  function replaceObservation(next: Observation) {
    setState({
      key: requestKey,
      data: next,
      selection: { app, source: selected.source, version: selected.version },
      horizon,
    });
  }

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
          onReplaceObservation={replaceObservation}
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
  onReplaceObservation,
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
  onReplaceObservation: (next: Observation) => void;
  focus: (evidence: EvidenceTab, day?: string) => void;
  selectTab: (tab: EvidenceTab) => void;
  onOpenEvent: () => void;
}) {
  const [activeSig, setActiveSig] = useState<AppleDiagnosticSignature | null>(null);
  const ios = selection.source === "ios";
  const scope = `${selection.app}/${selection.source}/${selection.version}`;
  useEffect(() => { setActiveSig(null); }, [scope]);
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
    {data.phased_release && (
      <PhasedReleaseStrip
        key={scope}
        data={data}
        phased={data.phased_release}
        selection={selection}
        horizon={horizon}
        readOnly={readOnly}
        onReplaceObservation={onReplaceObservation}
        refresh={refresh}
      />
    )}

    {data.play_rollout && (
      <PlayRolloutStrip
        key={`${scope}/play-rollout`}
        data={data}
        rollout={data.play_rollout}
        selection={selection}
        horizon={horizon}
        readOnly={readOnly}
        onReplaceObservation={onReplaceObservation}
        refresh={refresh}
      />
    )}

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

          {ios && data.diagnostics?.permission_denied && (
            <div className="alert info" style={{ marginTop: 14 }}>
              <span className="txt">
                {t(
                  "Apple Power & Diagnostics data requires an App Store Connect API key with App Manager or Admin role.",
                  "查看 Apple 电源与诊断（Power & Diagnostics）需要 App Manager 或 Admin 角色的 App Store Connect API 密钥。",
                )}
              </span>
            </div>
          )}

          {ios && data.diagnostics && (data.diagnostics.signatures.length > 0 || data.diagnostics.metrics.length > 0) && (
            <div
              style={{
                marginTop: 16,
                padding: "14px 16px",
                borderRadius: 12,
                border: "1px solid var(--rule)",
                background: "var(--surface)",
                display: "grid",
                gap: 14,
              }}
            >
              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: 8 }}>
                <h3 className="release-subhead" style={{ margin: 0 }}>
                  {t("Apple Diagnostics & Performance", "Apple 诊断与性能")}
                </h3>
                {data.diagnostics.signatures.length > 0 && data.diagnostics.metrics.length === 0 && (
                  <MatchBadge matched={data.diagnostics.version_matched} version={selection.version} prefix="v" />
                )}
                {data.diagnostics.metrics.length > 0 && data.diagnostics.signatures.length === 0 && (
                  <MatchBadge matched={data.diagnostics.metrics_version_matched} version={selection.version} prefix="v" />
                )}
              </div>

              {data.diagnostics.signatures.length > 0 && (
                <div>
                  <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap", marginBottom: 4 }}>
                    <span style={{ fontSize: 12.5, fontWeight: 600, color: "var(--ink-2)" }}>
                      {t("Diagnostic signatures", "诊断签名")}
                    </span>
                    {data.diagnostics.metrics.length > 0 && (
                      <MatchBadge matched={data.diagnostics.version_matched} version={selection.version} prefix="v" />
                    )}
                  </div>
                  <div className="scroll-x">
                    <table className="data" style={{ marginTop: 4 }}>
                      <thead>
                        <tr>
                          <th>{t("Type", "类型")}</th>
                          <th style={{ textAlign: "left" }}>{t("Version", "版本")}</th>
                          <th style={{ textAlign: "left" }}>{t("Signature", "签名")}</th>
                          <th>{t("Weight", "权重")}</th>
                          <th>{t("Stack", "堆栈")}</th>
                        </tr>
                      </thead>
                      <tbody>
                        {data.diagnostics.signatures.map((sig, idx) => (
                          <tr key={sig.id ?? `${sig.version ?? ""}-${sig.signature}-${idx}`}>
                            <td>{sig.type || "—"}</td>
                            <td style={{ textAlign: "left" }}>{sig.version || "—"}</td>
                            <td style={{ textAlign: "left", whiteSpace: "normal", overflowWrap: "anywhere", maxWidth: "52ch", fontFamily: "ui-monospace, SFMono-Regular, Menlo, monospace", fontSize: 12 }}>
                              {sig.signature || "—"}
                            </td>
                            <td>{sig.weight != null ? `${round(sig.weight, 1)}%` : "—"}</td>
                            <td style={{ whiteSpace: "nowrap" }}>
                              {sig.id ? (
                                <button
                                  type="button"
                                  className="btn"
                                  style={{ padding: "3px 9px", fontSize: 12 }}
                                  onClick={() => setActiveSig(sig)}
                                >
                                  {t("View stack", "查看堆栈")}
                                </button>
                              ) : "—"}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}

              {data.diagnostics.metrics.length > 0 && (
                <div>
                  <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap", marginBottom: 4 }}>
                    <span style={{ fontSize: 12.5, fontWeight: 600, color: "var(--ink-2)" }}>
                      {t("Performance metrics", "关键性能指标")}
                    </span>
                    {data.diagnostics.signatures.length > 0 && (
                      <MatchBadge matched={data.diagnostics.metrics_version_matched} version={selection.version} prefix="v" />
                    )}
                  </div>
                  <div className="scroll-x">
                    <table className="data" style={{ marginTop: 4 }}>
                      <thead>
                        <tr>
                          <th>{t("Category", "分类")}</th>
                          <th style={{ textAlign: "left" }}>{t("Metric", "指标")}</th>
                          <th>{t("Value", "数值")}</th>
                          <th>{t("Percentile", "分位")}</th>
                        </tr>
                      </thead>
                      <tbody>
                        {data.diagnostics.metrics.map((metric, idx) => (
                          <tr key={`${metric.category}-${metric.metric}-${metric.version ?? ""}-${metric.percentile ?? ""}-${idx}`}>
                            <td>{metric.category || "—"}</td>
                            <td style={{ textAlign: "left" }}>
                              {metric.metric || "—"}
                              {metric.version && (
                                <small style={{ display: "block", color: "var(--ink-3)", fontSize: 11 }}>
                                  v{metric.version}{metric.device ? ` · ${metric.device}` : ""}
                                </small>
                              )}
                            </td>
                            <td>
                              {metric.value != null
                                ? `${fmt(round(metric.value, 2))}${metric.unit ? ` ${metric.unit}` : ""}`
                                : "—"}
                            </td>
                            <td>{metric.percentile || "—"}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}
            </div>
          )}

          {!ios && data.error_issues && data.error_issues.length > 0 && (
            <div
              style={{
                marginTop: 16,
                padding: "14px 16px",
                borderRadius: 12,
                border: "1px solid var(--rule)",
                background: "var(--surface)",
                display: "grid",
                gap: 8,
              }}
            >
              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: 8 }}>
                <h3 className="release-subhead" style={{ margin: 0 }}>
                  {t("Play Error Clusters", "Play 高频错误聚类")}
                </h3>
                <MatchBadge matched={Boolean(data.error_issues_version_matched)} version={selection.version} />
              </div>
              <div className="scroll-x">
                <table className="data" style={{ marginTop: 4 }}>
                  <thead>
                    <tr>
                      <th>{t("Type", "类型")}</th>
                      <th style={{ textAlign: "left" }}>{t("Cause", "原因")}</th>
                      <th style={{ textAlign: "left" }}>{t("Location", "位置")}</th>
                      <th>{t("Users", "受影响用户")}</th>
                      <th>{t("Reports", "报错次数")}</th>
                      <th>{t("Versions", "版本范围")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.error_issues.map(issue => (
                      <tr key={issue.id || `${issue.type}-${issue.location}-${issue.cause}`}>
                        <td>{issue.type || "—"}</td>
                        <td style={{ textAlign: "left", whiteSpace: "normal", overflowWrap: "anywhere", maxWidth: "36ch" }}>
                          {issue.cause || "—"}
                        </td>
                        <td style={{ textAlign: "left", whiteSpace: "normal", overflowWrap: "anywhere", maxWidth: "36ch", fontFamily: "ui-monospace, SFMono-Regular, Menlo, monospace", fontSize: 12 }}>
                          {issue.location || "—"}
                        </td>
                        <td>{fmt(issue.distinct_users)}</td>
                        <td>{fmt(issue.error_reports)}</td>
                        <td style={{ whiteSpace: "nowrap" }}>
                          {formatVersionRange(issue.first_version, issue.last_version)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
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

    <DiagnosticLogsDrawer
      app={selection.app}
      signature={activeSig}
      onClose={() => setActiveSig(null)}
    />
  </>;
}
