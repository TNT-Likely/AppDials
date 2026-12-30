/** 订阅推送管理：报告订阅、每日简报、通知渠道、告警策略与公网设置（分页签 + 抽屉表单）。 */

import { useEffect, useId, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { del, get, patch, post, put } from "../api";
import { Select, TimeField, useConfirm } from "../components/controls";
import { AdminSkeleton, StaleOverlay } from "../components/Loading";
import { Drawer, InfoTip, PageTabs } from "../components/ui";
import { isEnglish, t } from "../i18n";
import { channelLabel } from "./fields";
import { adminMessage } from "./messages";
import { AdminSection, CredentialFields, fmtTime, run, useMessage } from "./shared";
import DailyBrief from "./DailyBrief";
import type { AppRow, ChannelRow, ChannelType, SubscriptionRow } from "./types";

type SubTab = "subs" | "brief" | "channels" | "alerts";

interface QuietHours {
  enabled: boolean;
  start: string;
  end: string;
  timezone: string;
}

interface AppAlertRule {
  enabled: boolean;
  channel_id: number | null;
  low_rating_max: number;
  instant_low_rating: boolean;
  crash_rate_pct: number | null;
  crash_min_count: number;
  crash_multiplier: number;
  download_drop_pct: number | null;
  growth_min_base: number;
  review_rating_drop: number | null;
  late_report_alert: boolean;
}

interface AlertAck {
  acked_at: string;
  mute_until: string | null;
  note: string;
}

interface ActiveAlertRow {
  app_key: string;
  app_name: string;
  alert_key: string;
  key: string;
  category: string;
  level: string;
  source: string | null;
  href: string;
  text_zh: string;
  text_en: string;
  acked: boolean;
  ack: AlertAck | null;
  effective_channel_id: number | null;
  rule_enabled: boolean;
}

interface AlertRulesPayload {
  quiet_hours: QuietHours;
  default_channel_id: number | null;
  apps: Record<string, AppAlertRule>;
}

interface AlertRulesResponse {
  rules: AlertRulesPayload;
  policy_channel_id: number | null;
  in_quiet_hours: boolean;
  acks: Record<string, AlertAck>;
  active_alerts: ActiveAlertRow[];
  apps: { id: number; key: string; name: string; icon: string | null }[];
  channels: { id: number; name: string; type: string; enabled: boolean }[];
  status: Record<string, unknown>;
}

const DEFAULT_APP_RULE: AppAlertRule = {
  enabled: true,
  channel_id: null,
  low_rating_max: 2,
  instant_low_rating: true,
  crash_rate_pct: null,
  crash_min_count: 3,
  crash_multiplier: 2.0,
  download_drop_pct: null,
  growth_min_base: 10,
  review_rating_drop: null,
  late_report_alert: true,
};

const TIMEZONE_PRESETS = [
  "Asia/Shanghai",
  "UTC",
  "America/Los_Angeles",
  "America/New_York",
  "Europe/London",
  "Europe/Berlin",
  "Asia/Tokyo",
  "Asia/Singapore",
  "Australia/Sydney",
];

const ALERT_CATEGORY_LABEL: Record<string, string> = {
  collection: t("Collection", "采集问题"),
  backup: t("Backups", "备份"),
  crash: t("Crashes", "崩溃异常"),
  review: t("Low ratings", "低分评论"),
  delay: t("Delayed data", "数据延迟"),
  growth: t("Changes", "增长变化"),
};

const TIME_RE = /^(?:[01]\d|2[0-3]):[0-5]\d$/;

function ruleForApp(rules: AlertRulesPayload, appKey: string): AppAlertRule {
  return { ...DEFAULT_APP_RULE, ...(rules.apps[appKey] ?? {}) };
}

function normalizedRulesJson(rules: AlertRulesPayload, appKeys: string[]): string {
  const apps: Record<string, AppAlertRule> = {};
  for (const key of [...new Set([...appKeys, ...Object.keys(rules.apps)])].sort()) {
    apps[key] = ruleForApp(rules, key);
  }
  return JSON.stringify({
    quiet_hours: {
      ...rules.quiet_hours,
      timezone: rules.quiet_hours.timezone.trim(),
    },
    default_channel_id: rules.default_channel_id,
    apps,
  });
}

function parseAckStorageKey(storageKey: string): { app_key: string; alert_key: string } {
  const idx = storageKey.indexOf(":");
  if (idx < 0) return { app_key: "", alert_key: storageKey };
  return {
    app_key: storageKey.slice(0, idx),
    alert_key: storageKey.slice(idx + 1),
  };
}

function findMatchingAckKey(acks: Record<string, AlertAck>, row: ActiveAlertRow): string | null {
  const candidates = [row.alert_key];
  if (row.category === "delay" && row.app_key && row.app_key !== "_global") {
    candidates.push(`delays:${row.app_key}`);
  }
  const owners = row.app_key && row.app_key !== "_global"
    ? [row.app_key, "_global"]
    : ["_global"];
  for (const key of candidates) {
    for (const owner of owners) {
      const storageKey = `${owner}:${key}`;
      if (Object.hasOwn(acks, storageKey)) return storageKey;
    }
  }
  if (row.acked && row.ack) {
    for (const [storageKey, entry] of Object.entries(acks)) {
      if (
        entry.acked_at === row.ack.acked_at &&
        entry.mute_until === row.ack.mute_until &&
        entry.note === row.ack.note
      ) {
        return storageKey;
      }
    }
  }
  return null;
}

function parseOptionalNumber(
  raw: string,
  label: string,
  min: number,
  max: number,
): { ok: true; value: number | null } | { ok: false; error: string } {
  const trimmed = raw.trim();
  if (!trimmed) return { ok: true, value: null };
  const num = Number(trimmed);
  if (!Number.isFinite(num) || num < min || num > max) {
    return {
      ok: false,
      error: t(
        `${label} must be a number between ${min} and ${max}.`,
        `${label}必须是 ${min} 到 ${max} 之间的数值。`,
      ),
    };
  }
  return { ok: true, value: num };
}

function AlertRulesTab({ channels, show }: {
  channels: ChannelRow[];
  show: (kind: "ok" | "err", text: string) => void;
}) {
  const tzListId = useId();
  const [data, setData] = useState<AlertRulesResponse | null>(null);
  const [draft, setDraft] = useState<AlertRulesPayload | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [saving, setSaving] = useState(false);
  const [saveFeedback, setSaveFeedback] = useState<{ kind: "ok" | "err"; text: string } | null>(null);
  const [busyAckKey, setBusyAckKey] = useState<string | null>(null);

  // Per-app rule editor drawer state
  const [editingAppKey, setEditingAppKey] = useState<string | null>(null);
  const [drawerRule, setDrawerRule] = useState<AppAlertRule>(DEFAULT_APP_RULE);
  const [drawerCrashRate, setDrawerCrashRate] = useState("");
  const [drawerDownloadDrop, setDrawerDownloadDrop] = useState("");
  const [drawerRatingDrop, setDrawerRatingDrop] = useState("");
  const [drawerError, setDrawerError] = useState("");

  const latest = useRef(0);
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => { alive.current = false; };
  }, []);

  const fetchRules = async (preserveDraft = false) => {
    const reqId = ++latest.current;
    setLoading(true);
    setLoadError("");
    try {
      const res = await get<AlertRulesResponse>("/api/notify/alert-rules");
      if (!alive.current || reqId !== latest.current) return;
      setData(res);
      setDraft((prev) => (preserveDraft && prev ? prev : res.rules));
    } catch (e) {
      if (!alive.current || reqId !== latest.current) return;
      const msg = adminMessage((e as Error).message);
      setLoadError(msg);
      show("err", msg);
    } finally {
      if (alive.current && reqId === latest.current) setLoading(false);
    }
  };

  useEffect(() => {
    void fetchRules(false);
  }, [channels]);

  if (data === null || draft === null) {
    if (loadError) {
      return (
        <AdminSection title={t("Alert rules", "告警策略")}>
          <p className="hint" role="alert" style={{ color: "var(--critical)" }}>{loadError}</p>
          <div className="admin-actions">
            <button type="button" className="btn" onClick={() => void fetchRules(false)}>
              {t("Retry", "重试")}
            </button>
          </div>
        </AdminSection>
      );
    }
    return <AdminSkeleton rows={4} />;
  }

  const appKeys = data.apps.map((a) => a.key);
  const dirty = normalizedRulesJson(draft, appKeys) !== normalizedRulesJson(data.rules, appKeys);
  const channelById = new Map(data.channels.map((c) => [c.id, c]));
  const appNameByKey = new Map(data.apps.map((a) => [a.key, a.name]));
  const policyChannel = data.policy_channel_id !== null ? channelById.get(data.policy_channel_id) : undefined;

  const channelOptionsFor = (selectedId: number | null, nullLabel: string) => [
    { value: "", label: nullLabel },
    ...data.channels
      .filter((c) => c.enabled || c.id === selectedId)
      .map((c) => ({
        value: c.id,
        label: c.enabled ? c.name : `${c.name} · ${t("Disabled", "已停用")}`,
        disabled: !c.enabled,
      })),
  ];

  const updateQuietHours = (patchQh: Partial<QuietHours>) => {
    setSaveFeedback(null);
    setDraft((prev) => prev && { ...prev, quiet_hours: { ...prev.quiet_hours, ...patchQh } });
  };

  const updateAppRule = (appKey: string, nextRule: AppAlertRule) => {
    setSaveFeedback(null);
    setDraft((prev) => prev && {
      ...prev,
      apps: { ...prev.apps, [appKey]: nextRule },
    });
  };

  const saveRules = async (payload: AlertRulesPayload): Promise<{ ok: true } | { ok: false; error: string }> => {
    const start = payload.quiet_hours.start.trim();
    const end = payload.quiet_hours.end.trim();
    if (!TIME_RE.test(start) || !TIME_RE.test(end)) {
      const msg = t(
        "Quiet hours start and end must use 24-hour HH:MM format.",
        "免打扰开始与结束时间必须使用 24 小时制 HH:MM 格式。",
      );
      setSaveFeedback({ kind: "err", text: msg });
      show("err", msg);
      return { ok: false, error: msg };
    }
    const normalizedPayload: AlertRulesPayload = {
      quiet_hours: {
        ...payload.quiet_hours,
        start,
        end,
        timezone: payload.quiet_hours.timezone.trim(),
      },
      default_channel_id: payload.default_channel_id,
      apps: payload.apps,
    };
    setSaving(true);
    setSaveFeedback(null);
    const reqId = ++latest.current;
    try {
      const updated = await put<AlertRulesResponse>("/api/notify/alert-rules", normalizedPayload);
      if (!alive.current) return { ok: false, error: "" };
      latest.current = Math.max(latest.current, reqId + 1);
      setData(updated);
      setDraft(updated.rules);
      const okMsg = t("Alert rules saved", "告警策略已保存");
      setSaveFeedback({ kind: "ok", text: okMsg });
      show("ok", okMsg);
      return { ok: true };
    } catch (e) {
      if (!alive.current) return { ok: false, error: "" };
      const errMsg = adminMessage((e as Error).message);
      setSaveFeedback({ kind: "err", text: errMsg });
      show("err", errMsg);
      return { ok: false, error: errMsg };
    } finally {
      if (alive.current) setSaving(false);
    }
  };

  const openAppDrawer = (appKey: string) => {
    const rule = ruleForApp(draft, appKey);
    setEditingAppKey(appKey);
    setDrawerRule(rule);
    setDrawerCrashRate(rule.crash_rate_pct === null ? "" : String(rule.crash_rate_pct));
    setDrawerDownloadDrop(rule.download_drop_pct === null ? "" : String(rule.download_drop_pct));
    setDrawerRatingDrop(rule.review_rating_drop === null ? "" : String(rule.review_rating_drop));
    setDrawerError("");
  };

  const closeAppDrawer = () => {
    setEditingAppKey(null);
    setDrawerError("");
  };

  const buildDrawerRule = (): AppAlertRule | null => {
    const crashParsed = parseOptionalNumber(
      drawerCrashRate,
      t("Crash rate threshold", "崩溃率阈值"),
      0,
      100,
    );
    if (!crashParsed.ok) {
      setDrawerError(crashParsed.error);
      return null;
    }
    const dropParsed = parseOptionalNumber(
      drawerDownloadDrop,
      t("Download/install drop threshold", "下载/安装跌幅阈值"),
      1,
      100,
    );
    if (!dropParsed.ok) {
      setDrawerError(dropParsed.error);
      return null;
    }
    const ratingParsed = parseOptionalNumber(
      drawerRatingDrop,
      t("Rating drop threshold", "评分下跌阈值"),
      0.05,
      5,
    );
    if (!ratingParsed.ok) {
      setDrawerError(ratingParsed.error);
      return null;
    }
    setDrawerError("");
    return {
      ...drawerRule,
      crash_rate_pct: crashParsed.value,
      download_drop_pct: dropParsed.value,
      review_rating_drop: ratingParsed.value,
    };
  };

  const applyDrawerRule = async (persistNow: boolean) => {
    if (!editingAppKey) return;
    const parsed = buildDrawerRule();
    if (!parsed) return;
    const nextDraft: AlertRulesPayload = {
      ...draft,
      apps: { ...draft.apps, [editingAppKey]: parsed },
    };
    setDraft(nextDraft);
    setSaveFeedback(null);
    if (persistNow) {
      const res = await saveRules(nextDraft);
      if (res.ok) closeAppDrawer();
      else if (res.error) setDrawerError(res.error);
    } else {
      closeAppDrawer();
    }
  };

  const ackAlert = async (appKey: string, alertKey: string, hours: number | null, busyId: string) => {
    setBusyAckKey(busyId);
    try {
      await post<{ ok: boolean; storage_key: string; ack: AlertAck | null; acks: Record<string, AlertAck> }>(
        "/api/notify/alerts/ack",
        { app_key: appKey, alert_key: alertKey, hours },
      );
      show(
        "ok",
        hours === null
          ? t("Alert acknowledged", "告警已永久确认")
          : hours === 24
            ? t("Alert snoozed for 24 hours", "告警已静默 24 小时")
            : t("Alert snoozed for 7 days", "告警已静默 7 天"),
      );
      await fetchRules(dirty);
    } catch (e) {
      show("err", adminMessage((e as Error).message));
    } finally {
      if (alive.current) setBusyAckKey(null);
    }
  };

  const unackAlert = async (appKey: string, alertKey: string, busyId: string) => {
    setBusyAckKey(busyId);
    try {
      const qs = new URLSearchParams({ app_key: appKey, alert_key: alertKey });
      await del<{ ok: boolean; storage_key: string; acks: Record<string, AlertAck> }>(
        `/api/notify/alerts/ack?${qs.toString()}`,
      );
      show("ok", t("Alert unmuted", "已取消静默"));
      await fetchRules(dirty);
    } catch (e) {
      show("err", adminMessage((e as Error).message));
    } finally {
      if (alive.current) setBusyAckKey(null);
    }
  };

  const matchedStorageKeys = new Set<string>();
  const rowUnackTargets = new Map<string, { app_key: string; alert_key: string }>();
  for (const row of data.active_alerts) {
    const rowId = `${row.app_key}:${row.alert_key}:${row.key}`;
    const matchedKey = findMatchingAckKey(data.acks, row);
    if (matchedKey) {
      matchedStorageKeys.add(matchedKey);
      rowUnackTargets.set(rowId, parseAckStorageKey(matchedKey));
    } else {
      rowUnackTargets.set(rowId, { app_key: row.app_key, alert_key: row.alert_key });
    }
  }
  const extraAcks = Object.entries(data.acks).filter(([storageKey]) => !matchedStorageKeys.has(storageKey));

  const editingApp = editingAppKey ? data.apps.find((a) => a.key === editingAppKey) : undefined;
  const lastMonitorTime = typeof data.status?.time === "string" ? data.status.time : null;
  const activeUnmutedCount = data.active_alerts.filter((a) => !a.acked).length;
  const totalMutedCount = Object.keys(data.acks).length;

  return (
    <>
      <StaleOverlay loading={loading}>
        <div className="admin-toolbar">
          <div className="admin-actions">
            <button
              type="button"
              className="btn primary"
              disabled={saving}
              onClick={() => void saveRules(draft)}
            >
              {saving ? t("Saving…", "保存中…") : t("Save alert rules", "保存告警策略")}
            </button>
            {saveFeedback ? (
              <span
                role={saveFeedback.kind === "err" ? "alert" : "status"}
                style={{
                  fontSize: 13,
                  color: saveFeedback.kind === "err" ? "var(--critical)" : "var(--good-text)",
                }}
              >
                {saveFeedback.text}
              </span>
            ) : dirty ? (
              <span className="admin-toolbar-note">{t("Unsaved changes", "有未保存的更改")}</span>
            ) : null}
          </div>
          <span className="admin-toolbar-note">
            {t(
              `${activeUnmutedCount} active · ${totalMutedCount} muted`,
              `${activeUnmutedCount} 条未静默告警 · ${totalMutedCount} 条已静默`,
            )}
            {lastMonitorTime ? ` · ${t("Last check", "上次检查")} ${fmtTime(lastMonitorTime)}` : ""}
          </span>
        </div>

        <div className="w-grid">
          <div className="span-5">
            <AdminSection
              title={t("Quiet hours & default channel", "免打扰时段与默认渠道")}
              actions={data.in_quiet_hours ? (
                <span className="badge waiting">
                  <span className="dot" />
                  {t("Quiet hours active", "免打扰生效中")}
                </span>
              ) : undefined}
            >
              <p className="hint">
                {t(
                  "Suppress instant alert pushes during quiet hours (overnight windows supported). Apps without a channel override use the default alert channel below.",
                  "在免打扰时段内暂停实时告警推送（支持跨午夜时段）。未配置独立渠道的应用将使用下方的默认告警渠道。",
                )}
              </p>

              <label className="af-inline" style={{ marginBottom: 12 }}>
                <input
                  type="checkbox"
                  checked={draft.quiet_hours.enabled}
                  disabled={saving}
                  onChange={(e) => updateQuietHours({ enabled: e.target.checked })}
                />
                {t("Quiet hours enabled", "启用免打扰时段")}
              </label>

              <div className="brief-fields" style={{ marginTop: 4 }}>
                <div className="admin-field">
                  <span className="af-label">{t("Start", "开始时间")}</span>
                  <TimeField
                    aria-label={t("Quiet hours start", "免打扰开始时间")}
                    value={TIME_RE.test(draft.quiet_hours.start) ? draft.quiet_hours.start : ""}
                    disabled={saving}
                    onChange={(start) => updateQuietHours({ start })}
                  />
                </div>
                <div className="admin-field">
                  <span className="af-label">{t("End", "结束时间")}</span>
                  <TimeField
                    aria-label={t("Quiet hours end", "免打扰结束时间")}
                    value={TIME_RE.test(draft.quiet_hours.end) ? draft.quiet_hours.end : ""}
                    disabled={saving}
                    onChange={(end) => updateQuietHours({ end })}
                  />
                </div>
              </div>

              <label className="admin-field">
                <span className="af-label">{t("Timezone", "时区")}</span>
                <input
                  type="text"
                  list={tzListId}
                  value={draft.quiet_hours.timezone}
                  disabled={saving}
                  placeholder="Asia/Shanghai"
                  onChange={(e) => updateQuietHours({ timezone: e.target.value })}
                />
                <datalist id={tzListId}>
                  {TIMEZONE_PRESETS.map((tz) => (
                    <option key={tz} value={tz} />
                  ))}
                </datalist>
                <span className="af-help">
                  {t(
                    "IANA time zone name, e.g. Asia/Shanghai, UTC, America/Los_Angeles. Leave blank for the server time zone.",
                    "填写 IANA 时区名，如 Asia/Shanghai、UTC、America/Los_Angeles。留空则使用服务默认时区。",
                  )}
                </span>
              </label>

              <div className="admin-field" style={{ marginBottom: 0 }}>
                <span className="af-label">{t("Default alert channel", "默认告警渠道")}</span>
                <Select
                  aria-label={t("Default alert channel", "默认告警渠道")}
                  value={draft.default_channel_id ?? ""}
                  disabled={saving}
                  onChange={(id) => {
                    setSaveFeedback(null);
                    setDraft((prev) => prev && { ...prev, default_channel_id: id ? Number(id) : null });
                  }}
                  options={channelOptionsFor(
                    draft.default_channel_id,
                    policyChannel
                      ? `${t("Follow brief policy", "跟随每日简报渠道")} (${policyChannel.name})`
                      : t("Follow brief policy", "跟随每日简报渠道"),
                  )}
                />
                <span className="af-help">
                  {t(
                    "Used when an app does not specify its own notification channel.",
                    "当应用未指定独立渠道时，告警将推送至此渠道。",
                  )}
                </span>
              </div>
            </AdminSection>
          </div>

          <div className="span-7">
            <AdminSection title={t("Per-app alert rules", "分应用告警规则")}>
              <p className="hint">
                {t(
                  "Override thresholds, low-rating sensitivity, and notification routing per app.",
                  "按应用单独设置告警开关、独立通知渠道、差评星级上限与异常波动阈值。",
                )}
              </p>

              {!data.apps.length ? (
                <p className="empty">
                  {t(
                    "No enabled apps yet. Add an app under Apps first.",
                    "还没有已启用的应用，请先在「应用」页添加。",
                  )}
                </p>
              ) : (
                <div className="scroll-x">
                  <table className="data">
                    <thead>
                      <tr>
                        <th style={{ textAlign: "left" }}>{t("App", "应用")}</th>
                        <th style={{ textAlign: "left" }}>{t("Status", "状态")}</th>
                        <th style={{ textAlign: "left" }}>{t("Channel", "通知渠道")}</th>
                        <th style={{ textAlign: "left" }}>{t("Thresholds", "规则摘要")}</th>
                        <th style={{ textAlign: "right" }}>{t("Action", "操作")}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {data.apps.map((app) => {
                        const rule = ruleForApp(draft, app.key);
                        const ch = rule.channel_id !== null ? channelById.get(rule.channel_id) : undefined;
                        const summaryParts: string[] = [];
                        summaryParts.push(
                          rule.instant_low_rating
                            ? t(`≤${rule.low_rating_max}★ instant`, `≤${rule.low_rating_max}星即时`)
                            : t(`≤${rule.low_rating_max}★ digest`, `≤${rule.low_rating_max}星仅简报`),
                        );
                        if (rule.crash_rate_pct !== null) {
                          summaryParts.push(t(`Crash ≥${rule.crash_rate_pct}%`, `崩溃≥${rule.crash_rate_pct}%`));
                        }
                        if (rule.download_drop_pct !== null) {
                          summaryParts.push(t(`Drop ≥${rule.download_drop_pct}%`, `跌幅≥${rule.download_drop_pct}%`));
                        }
                        if (rule.review_rating_drop !== null) {
                          summaryParts.push(t(`Rating -${rule.review_rating_drop}`, `评分-${rule.review_rating_drop}`));
                        }
                        if (!rule.late_report_alert) {
                          summaryParts.push(t("No delay alert", "关闭延迟提醒"));
                        }

                        return (
                          <tr key={app.key}>
                            <td style={{ textAlign: "left", verticalAlign: "middle" }}>
                              <b>{app.name}</b>
                            </td>
                            <td style={{ textAlign: "left", verticalAlign: "middle", fontFamily: "inherit" }}>
                              <label className="af-inline" style={{ whiteSpace: "nowrap" }}>
                                <input
                                  type="checkbox"
                                  checked={rule.enabled}
                                  disabled={saving}
                                  aria-label={t(`Enable alerts for ${app.name}`, `启用 ${app.name} 告警`)}
                                  onChange={(e) => updateAppRule(app.key, { ...rule, enabled: e.target.checked })}
                                />
                                <span>{rule.enabled ? t("Enabled", "已启用") : t("Paused", "已停用")}</span>
                              </label>
                            </td>
                            <td style={{ textAlign: "left", verticalAlign: "middle", fontFamily: "inherit", color: ch ? "var(--ink)" : "var(--ink-3)" }}>
                              {ch
                                ? (ch.enabled ? ch.name : `${ch.name} (${t("Disabled", "已停用")})`)
                                : t("Default", "跟随默认")}
                            </td>
                            <td style={{ textAlign: "left", verticalAlign: "middle", fontFamily: "inherit", color: "var(--ink-2)" }}>
                              {summaryParts.join(" · ")}
                            </td>
                            <td style={{ textAlign: "right", verticalAlign: "middle", fontFamily: "inherit" }}>
                              <button
                                type="button"
                                className="btn"
                                disabled={saving}
                                onClick={() => openAppDrawer(app.key)}
                              >
                                {t("Edit rule", "配置规则")}
                              </button>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}
            </AdminSection>
          </div>

          <div className="span-12">
            <AdminSection
              title={t("Active alerts & mutes", "当前告警与静默管理")}
              actions={
                <button
                  type="button"
                  className="btn"
                  disabled={loading}
                  onClick={() => void fetchRules(dirty)}
                >
                  {t("Refresh", "刷新")}
                </button>
              }
            >
              <p className="hint">
                {t(
                  "Snooze known alerts for 24 hours or 7 days, or permanently acknowledge them until you unmute.",
                  "对已知异常可按 24 小时、7 天临时静默，或永久确认；静默后随时可取消恢复推送。",
                )}
              </p>

              {data.active_alerts.map((row) => {
                const rowId = `${row.app_key}:${row.alert_key}:${row.key}`;
                const isRowBusy = busyAckKey === rowId;
                const unackTarget = rowUnackTargets.get(rowId) ?? { app_key: row.app_key, alert_key: row.alert_key };
                const appLabel = row.app_key === "_global" || !row.app_name ? t("Global", "全局") : row.app_name;
                const alertText = isEnglish ? row.text_en : row.text_zh;
                const effCh = row.effective_channel_id !== null ? channelById.get(row.effective_channel_id) : undefined;
                const srcChipClass = row.source === "ios" || row.source === "play" || row.source === "github"
                  ? `src-chip ${row.source}`
                  : "src-chip";

                return (
                  <div className="conn-row" key={rowId}>
                    <div className="conn-main">
                      <span className={srcChipClass}>
                        {ALERT_CATEGORY_LABEL[row.category] ?? row.category}
                      </span>
                      <span
                        className={`badge ${row.acked ? "off" : "waiting"}`}
                        style={!row.acked && row.level === "alert"
                          ? { borderColor: "color-mix(in oklab, var(--critical) 40%, transparent)" }
                          : undefined}
                      >
                        <span
                          className="dot"
                          style={!row.acked && row.level === "alert"
                            ? { background: "var(--critical)" }
                            : undefined}
                        />
                        {row.acked
                          ? t("Muted", "已静默")
                          : row.level === "alert"
                            ? t("Alert", "告警")
                            : t("Notice", "提醒")}
                      </span>
                      <b>{appLabel}</b>
                      {row.href ? (
                        <Link
                          to={row.href}
                          style={{
                            color: row.acked ? "var(--ink-3)" : "var(--ink)",
                            textDecorationColor: "var(--rule-strong)",
                            textUnderlineOffset: 3,
                          }}
                        >
                          {alertText}
                        </Link>
                      ) : (
                        <span style={row.acked ? { color: "var(--ink-3)" } : undefined}>{alertText}</span>
                      )}
                      <span className="conn-test">
                        {effCh ? `→ ${effCh.name}` : t("No channel", "未配置渠道")}
                        {!row.rule_enabled && ` · ${t("App alerts paused", "应用告警已停用")}`}
                        {row.acked && (
                          row.ack?.mute_until
                            ? ` · ${t(`Until ${fmtTime(row.ack.mute_until)}`, `静默至 ${fmtTime(row.ack.mute_until)}`)}`
                            : ` · ${t("Acknowledged permanently", "已永久确认")}`
                        )}
                        {row.acked && row.ack?.note ? ` · ${row.ack.note}` : ""}
                      </span>
                    </div>
                    <div className="conn-actions">
                      {row.acked ? (
                        <button
                          type="button"
                          className="btn"
                          disabled={isRowBusy}
                          onClick={() => void unackAlert(unackTarget.app_key, unackTarget.alert_key, rowId)}
                        >
                          {isRowBusy ? t("Updating…", "处理中…") : t("Unmute", "取消静默")}
                        </button>
                      ) : (
                        <>
                          <button
                            type="button"
                            className="btn"
                            disabled={isRowBusy}
                            onClick={() => void ackAlert(row.app_key, row.alert_key, 24, rowId)}
                          >
                            {t("Snooze 24h", "静默 24h")}
                          </button>
                          <button
                            type="button"
                            className="btn"
                            disabled={isRowBusy}
                            onClick={() => void ackAlert(row.app_key, row.alert_key, 168, rowId)}
                          >
                            {t("Snooze 7d", "静默 7 天")}
                          </button>
                          <button
                            type="button"
                            className="btn"
                            disabled={isRowBusy}
                            onClick={() => void ackAlert(row.app_key, row.alert_key, null, rowId)}
                          >
                            {t("Acknowledge", "永久确认")}
                          </button>
                        </>
                      )}
                    </div>
                  </div>
                );
              })}

              {!data.active_alerts.length && (
                <p className="empty">
                  {t("No active alerts right now.", "当前没有触发中的告警。")}
                </p>
              )}

              {extraAcks.length > 0 && (
                <div style={{ marginTop: 16, paddingTop: 14, borderTop: "1px solid var(--rule)" }}>
                  <h4 className="sub" style={{ marginBottom: 6 }}>
                    {t("Other muted alerts (not currently firing)", "其他已静默规则（当前未触发）")}
                  </h4>
                  {extraAcks.map(([storageKey, ack]) => {
                    const parsed = parseAckStorageKey(storageKey);
                    const appLabel = parsed.app_key === "_global" || !parsed.app_key
                      ? t("Global", "全局")
                      : (appNameByKey.get(parsed.app_key) ?? parsed.app_key);
                    const busyId = `extra:${storageKey}`;
                    const isRowBusy = busyAckKey === busyId;

                    return (
                      <div className="conn-row" key={storageKey}>
                        <div className="conn-main">
                          <span className="badge off">
                            <span className="dot" />
                            {t("Muted", "已静默")}
                          </span>
                          <b>{appLabel}</b>
                          <code>{parsed.alert_key}</code>
                          <span className="conn-test">
                            {ack.mute_until
                              ? t(`Until ${fmtTime(ack.mute_until)}`, `静默至 ${fmtTime(ack.mute_until)}`)
                              : t("Acknowledged permanently", "已永久确认")}
                            {ack.acked_at ? ` · ${t("Acked", "确认于")} ${fmtTime(ack.acked_at)}` : ""}
                            {ack.note ? ` · ${ack.note}` : ""}
                          </span>
                        </div>
                        <div className="conn-actions">
                          <button
                            type="button"
                            className="btn"
                            disabled={isRowBusy}
                            onClick={() => void unackAlert(parsed.app_key, parsed.alert_key, busyId)}
                          >
                            {isRowBusy ? t("Updating…", "处理中…") : t("Unmute", "取消静默")}
                          </button>
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </AdminSection>
          </div>
        </div>
      </StaleOverlay>

      <Drawer
        open={editingAppKey !== null && !!editingApp}
        title={editingApp ? `${t("Edit rule", "配置规则")} · ${editingApp.name}` : ""}
        onClose={closeAppDrawer}
      >
        {editingApp && (
          <>
            <label className="af-inline" style={{ marginBottom: 14 }}>
              <input
                type="checkbox"
                checked={drawerRule.enabled}
                disabled={saving}
                onChange={(e) => setDrawerRule((r) => ({ ...r, enabled: e.target.checked }))}
              />
              {t("Enable instant alerts for this app", "启用实时告警")}
            </label>

            <div className="admin-field">
              <span className="af-label">{t("Channel override", "独立通知渠道")}</span>
              <Select
                aria-label={t("Channel override", "独立通知渠道")}
                value={drawerRule.channel_id ?? ""}
                disabled={saving}
                onChange={(id) => setDrawerRule((r) => ({ ...r, channel_id: id ? Number(id) : null }))}
                options={channelOptionsFor(
                  drawerRule.channel_id,
                  t("Use default alert channel", "跟随默认告警渠道"),
                )}
              />
              <span className="af-help">
                {t(
                  "Leave as default to route through the global default alert channel.",
                  "默认跟随全局默认告警渠道，也可单独指定该应用的接收渠道。",
                )}
              </span>
            </div>

            <label className="af-inline" style={{ marginBottom: 10 }}>
              <input
                type="checkbox"
                checked={drawerRule.instant_low_rating}
                disabled={saving}
                onChange={(e) => setDrawerRule((r) => ({ ...r, instant_low_rating: e.target.checked }))}
              />
              {t("Instant low-rating alert", "差评即时推送")}
            </label>

            <div className="admin-field">
              <span className="af-label">{t("Max rating threshold", "差评星级上限")}</span>
              <Select
                aria-label={t("Max rating threshold", "差评星级上限")}
                value={drawerRule.low_rating_max}
                disabled={saving}
                onChange={(v) => setDrawerRule((r) => ({ ...r, low_rating_max: Number(v) }))}
                options={[
                  { value: 1, label: t("1 star only", "仅 1 星") },
                  { value: 2, label: t("2 stars or less (default)", "2 星及以下（默认）") },
                  { value: 3, label: t("3 stars or less", "3 星及以下") },
                  { value: 4, label: t("4 stars or less", "4 星及以下") },
                  { value: 5, label: t("All ratings (≤ 5 stars)", "全部星级（≤ 5 星）") },
                ]}
              />
            </div>

            <label className="admin-field">
              <span className="af-label">{t("Crash rate alert (%)", "崩溃率告警阈值 (%)")}</span>
              <input
                type="text"
                inputMode="decimal"
                value={drawerCrashRate}
                disabled={saving}
                placeholder={t("Off (leave blank, e.g. 1.5)", "留空关闭，例如 1.5")}
                onChange={(e) => { setDrawerError(""); setDrawerCrashRate(e.target.value); }}
              />
              <span className="af-help">
                {t(
                  "0–100%. Alerts when 7-day Play crash rate reaches this threshold. Leave blank to turn off.",
                  "范围 0–100%。近 7 天 Play 崩溃率达到该百分比时触发告警，留空关闭。",
                )}
              </span>
            </label>

            <label className="admin-field">
              <span className="af-label">{t("Download/install drop (%)", "下载/安装跌幅告警 (%)")}</span>
              <input
                type="text"
                inputMode="decimal"
                value={drawerDownloadDrop}
                disabled={saving}
                placeholder={t("Default (±30% change)", "留空使用默认（±30% 波动）")}
                onChange={(e) => { setDrawerError(""); setDrawerDownloadDrop(e.target.value); }}
              />
              <span className="af-help">
                {t(
                  "1–100%. Alerts when 7-day iOS downloads or Play installs drop by at least this percentage.",
                  "范围 1–100%。近 7 天 iOS 下载或 Play 安装环比下跌达到该百分比时告警。",
                )}
              </span>
            </label>

            <label className="admin-field">
              <span className="af-label">{t("Rating drop threshold", "评分下跌告警")}</span>
              <input
                type="text"
                inputMode="decimal"
                value={drawerRatingDrop}
                disabled={saving}
                placeholder={t("Off (leave blank, e.g. 0.3)", "留空关闭，例如 0.3")}
                onChange={(e) => { setDrawerError(""); setDrawerRatingDrop(e.target.value); }}
              />
              <span className="af-help">
                {t(
                  "0.05–5.0 stars. Alerts when 7-day average store rating falls by at least this amount.",
                  "范围 0.05–5.0 星。近 7 天平均评分环比下降达到该幅度时告警，留空关闭。",
                )}
              </span>
            </label>

            <label className="af-inline" style={{ marginTop: 4 }}>
              <input
                type="checkbox"
                checked={drawerRule.late_report_alert}
                disabled={saving}
                onChange={(e) => setDrawerRule((r) => ({ ...r, late_report_alert: e.target.checked }))}
              />
              {t("Late report alert", "数据延迟提醒")}
            </label>

            {drawerError && (
              <p role="alert" style={{ color: "var(--critical)", fontSize: 12.5, marginTop: 12, marginBottom: 0 }}>
                {drawerError}
              </p>
            )}

            <div className="admin-actions drawer-form-actions">
              <button
                type="button"
                className="btn primary"
                disabled={saving}
                onClick={() => void applyDrawerRule(true)}
              >
                {saving ? t("Saving…", "保存中…") : t("Save rule", "保存规则")}
              </button>
              <button
                type="button"
                className="btn"
                disabled={saving}
                onClick={() => void applyDrawerRule(false)}
              >
                {t("Apply to draft", "暂存草稿")}
              </button>
              <button type="button" className="btn" disabled={saving} onClick={closeAppDrawer}>
                {t("Cancel", "取消")}
              </button>
            </div>
          </>
        )}
      </Drawer>
    </>
  );
}

const CADENCE_LABEL: Record<string, string> = {
  weekly: t("Weekly", "周报"),
  monthly: t("Monthly", "月报"),
};

function defaultSchedule(cadence: string) {
  return cadence === "weekly"
    ? t("Default · Mondays at 13:00", "留空用默认（周一 13:00）")
    : t("Default · 2nd of each month, 13:30", "留空用默认（每月 2 日 13:30）");
}

export default function SubscriptionsPage() {
  const confirm = useConfirm();
  const [params, setParams] = useSearchParams();
  const rawSection = params.get("section");
  const activeTab: SubTab =
    rawSection === "brief" || rawSection === "channels" || rawSection === "alerts"
      ? rawSection
      : "subs";

  const [types, setTypes] = useState<ChannelType[]>([]);
  const [channels, setChannels] = useState<ChannelRow[] | null>(null);
  const [subs, setSubs] = useState<SubscriptionRow[] | null>(null);
  const [apps, setApps] = useState<AppRow[]>([]);
  const { show, node: msgNode } = useMessage();

  // 渠道表单（抽屉）
  const [newType, setNewType] = useState("bark");
  const [creating, setCreating] = useState<string | null>(null);   // channel type key
  const [editing, setEditing] = useState<number | null>(null);
  const [form, setForm] = useState<Record<string, string>>({});
  const [name, setName] = useState("");
  const [testing, setTesting] = useState<number | null>(null);

  // 订阅表单（抽屉）
  const [creatingSub, setCreatingSub] = useState(false);
  const [subChannel, setSubChannel] = useState<number | "">("");
  const [subApp, setSubApp] = useState<number | "">("");
  const [subCadence, setSubCadence] = useState("weekly");
  const [subCron, setSubCron] = useState("");
  const [sending, setSending] = useState<number | null>(null);
  const [editingSub, setEditingSub] = useState<number | null>(null);
  const [editCron, setEditCron] = useState("");

  // 公网地址
  const [publicUrl, setPublicUrl] = useState("");

  const setTab = (next: SubTab) => {
    const updated = new URLSearchParams(params);
    if (next === "subs") updated.delete("section");
    else updated.set("section", next);
    setParams(updated, { replace: true });
  };

  const reload = () => Promise.all([
    get<ChannelRow[]>("/api/notify/channels").then(setChannels),
    get<SubscriptionRow[]>("/api/notify/subscriptions").then(setSubs),
  ]);

  useEffect(() => {
    let mounted = true;
    Promise.all([
      get<ChannelType[]>("/api/notify/channel-types"),
      get<AppRow[]>("/api/apps"),
      get<{ public_url: string }>("/api/notify/settings"),
      get<ChannelRow[]>("/api/notify/channels"),
      get<SubscriptionRow[]>("/api/notify/subscriptions"),
    ]).then(([tList, aList, settings, cList, sList]) => {
      if (!mounted) return;
      setTypes(tList);
      setApps(aList);
      setPublicUrl(settings.public_url);
      setChannels(cList);
      setSubs(sList);
    }, (e: Error) => {
      if (!mounted) return;
      show("err", e.message);
      setChannels([]);
      setSubs([]);
    });
    return () => { mounted = false; };
  }, []);

  const channelList = channels ?? [];
  const subList = subs ?? [];
  const loaded = channels !== null && subs !== null;
  const typeOf = (key: string) => types.find((type) => type.key === key);

  const startCreate = () => {
    setCreating(newType);
    setEditing(null);
    setForm({});
    setName(channelLabel(newType, typeOf(newType)?.name ?? newType));
  };

  const startEdit = (ch: ChannelRow) => {
    setEditing(ch.id);
    setCreating(null);
    setForm({ ...ch.config });
    setName(ch.name);
  };

  const closeChannelForm = () => {
    setCreating(null);
    setEditing(null);
  };

  const submitChannel = () => run(show, async () => {
    if (creating) {
      await post("/api/notify/channels", { type: creating, name, config: form });
    } else if (editing !== null) {
      await patch(`/api/notify/channels/${editing}`, { name, config: form });
    }
    closeChannelForm();
    await reload();
  });

  const testChannel = (id: number) => {
    setTesting(id);
    post<{ ok: boolean; message: string }>(`/api/notify/channels/${id}/test`)
      .then((r) => show(r.ok ? "ok" : "err", r.message), (e: Error) => show("err", e.message))
      .finally(() => setTesting(null));
  };

  const removeChannel = async (ch: ChannelRow) => {
    const count = ch.subscription_count;
    const extra = count ? t(
      ` This also deletes ${count} ${count === 1 ? "subscription" : "subscriptions"}.`,
      `其下 ${count} 条订阅会一并删除。`,
    ) : "";
    if (!await confirm({
      title: t(`Delete “${ch.name}”?`, `删除渠道「${ch.name}」？`),
      message: t("Notifications to this channel will stop.", "发往此渠道的通知将停止。") + extra,
      action: t("Delete channel", "删除渠道"),
    })) return;
    run(show, async () => { await del(`/api/notify/channels/${ch.id}`); await reload(); }, t("Deleted", "已删除"));
  };

  const openNewSub = () => {
    setSubCron("");
    setCreatingSub(true);
  };

  const addSub = () => run(show, async () => {
    if (subChannel === "" || subApp === "") throw new Error(t("Choose a channel and an app first.", "先选择渠道和 App"));
    await post("/api/notify/subscriptions", {
      channel_id: subChannel, app_id: subApp, cadence: subCadence,
      cron: subCron.trim() || null,
    });
    setSubCron("");
    setCreatingSub(false);
    await reload();
  }, t("Subscription added", "已订阅"));

  const toggleSub = (s: SubscriptionRow) => run(show, async () => {
    await patch(`/api/notify/subscriptions/${s.id}`, { enabled: !s.enabled });
    await reload();
  }, s.enabled ? t("Disabled", "已停用") : t("Enabled", "已启用"));

  const startEditCron = (s: SubscriptionRow) => {
    setEditingSub(s.id);
    setEditCron(s.cron ?? "");
  };

  const saveCron = (s: SubscriptionRow) => run(show, async () => {
    await patch(`/api/notify/subscriptions/${s.id}`, { cron: editCron });
    setEditingSub(null);
    await reload();
  }, t("Schedule updated", "发送时间已更新"));

  const removeSub = async (s: SubscriptionRow) => {
    const label = `${s.app_name} ${CADENCE_LABEL[s.cadence]} → ${s.channel_name}`;
    if (!await confirm({
      title: t("Delete subscription?", "删除订阅？"),
      message: t(`Stop sending “${label}” and revoke its shared links.`, `停止发送「${label}」，同时撤销此订阅的分享链接。`),
      action: t("Delete subscription", "删除订阅"),
    })) return;
    run(show, async () => { await del(`/api/notify/subscriptions/${s.id}`); await reload(); }, t("Deleted", "已删除"));
  };

  const sendNow = (s: SubscriptionRow) => {
    setSending(s.id);
    post<{ message: string }>(`/api/notify/subscriptions/${s.id}/send`)
      .then((r) => {
        show("ok", r.message);
        // 发送在后台跑（聚合 + 推送是秒级到十秒级），稍后自动刷新一次看结果
        setTimeout(() => { reload(); }, 4000);
      }, (e: Error) => show("err", e.message))
      .finally(() => setSending(null));
  };

  const saveSettings = () => run(show, async () => {
    const r = await put<{ public_url: string }>("/api/notify/settings",
                                                { public_url: publicUrl });
    setPublicUrl(r.public_url);
  });

  const formOpen = creating !== null || editing !== null;
  const formType = creating ?? channelList.find((c) => c.id === editing)?.type;
  const spec = formType ? typeOf(formType) : undefined;
  const enabledChannels = channelList.filter((c) => c.enabled);

  return (
    <>
      {msgNode}
      <div className="admin-tabs-bar">
        <PageTabs
          ariaLabel={t("Subscription sections", "订阅推送分区")}
          value={activeTab}
          onChange={setTab}
          items={[
            { key: "subs", label: t("Report subscriptions", "报告订阅"), badge: subs?.length },
            { key: "brief", label: t("Daily brief", "每日简报") },
            { key: "channels", label: t("Channels & delivery", "通知渠道与公网设置"), badge: channels?.length },
            { key: "alerts", label: t("Alert rules", "告警策略") },
          ]}
        />
      </div>

      {!loaded ? (
        <AdminSkeleton rows={4} />
      ) : activeTab === "subs" ? (
        <AdminSection
          title={t("Report subscriptions", "报告订阅")}
          actions={
            <button className="btn primary" onClick={openNewSub}>
              {t("＋ New subscription", "＋ 新建订阅")}
            </button>
          }
        >
          <p className="hint admin-hint-row">
            <span>
              {t(
                "Send weekly or monthly reports to your notification channels automatically.",
                "按服务时区自动推送周报或月报至通知渠道。",
              )}
            </span>
            <InfoTip
              label={t("Default schedule details", "默认发送节奏说明")}
              text={t(
                "By default, weekly reports go out on Mondays at 13:00 and monthly reports on the second day of the month at 13:30 (server time). Set a public URL under Channels & delivery to include links.",
                "按服务时区，周报默认周一 13:00 发送，月报默认每月 2 日 13:30 发送。在「通知渠道与公网设置」配置公网地址后，消息将包含「查看详情」链接。",
              )}
            />
          </p>

          {subList.map((s) => (
            <div className="conn-row" key={s.id}>
              <div className="conn-main">
                <span className={`src-chip ${s.cadence === "weekly" ? "ios" : "play"}`}>
                  {CADENCE_LABEL[s.cadence] ?? s.cadence}
                </span>
                <b>{s.app_name}</b>
                <span>→ {s.channel_name}</span>
                <span className="conn-test">
                  <code>{s.effective_cron}</code>
                  {!s.enabled && <em> · {t("Disabled", "已停用")}</em>}
                  {s.last_status === "ok" && ` · ✔ ${t("Last sent", "上次发送")} ${fmtTime(s.last_sent_at)}`}
                  {s.last_status === "failed" && <em> · ✘ {adminMessage(s.last_error ?? "")}</em>}
                  {!s.last_status && t(" · Never sent", " · 还没发送过")}
                </span>
              </div>
              <div className="conn-actions">
                <button className="btn" disabled={sending === s.id} onClick={() => sendNow(s)}>
                  {sending === s.id ? t("Sending…", "发送中…") : t("Send now", "立即发送")}
                </button>
                <button className="btn" onClick={() => startEditCron(s)}>{t("Edit schedule", "改时间")}</button>
                <button className="btn" onClick={() => toggleSub(s)}>{s.enabled ? t("Disable", "停用") : t("Enable", "启用")}</button>
                <button className="btn danger" onClick={() => removeSub(s)}>{t("Delete", "删除")}</button>
              </div>
              {editingSub === s.id && (
                <div className="admin-inline-form sub-cron-edit">
                  <input
                    autoFocus
                    value={editCron}
                    onChange={(e) => setEditCron(e.target.value)}
                    placeholder={defaultSchedule(s.cadence)}
                    style={{ width: 260, maxWidth: "100%" }}
                  />
                  <span className="af-help">{t("Cron uses the server time zone (minute, hour, day of month, month, day of week).", "5 段 cron：分 时 日 月 周，按系统时区执行")}</span>
                  <button className="btn primary" onClick={() => saveCron(s)}>{t("Save", "保存")}</button>
                  <button className="btn" onClick={() => setEditingSub(null)}>{t("Cancel", "取消")}</button>
                </div>
              )}
            </div>
          ))}
          {!subList.length && (
            <p className="empty">
              {enabledChannels.length
                ? t("No subscriptions yet. Click “+ New subscription” to create one.", "还没有订阅——点右上角「新建订阅」添加第一条。")
                : t("Add a notification channel first under Channels & delivery, then subscribe to reports.", "请先到「通知渠道与公网设置」添加通知渠道，再创建报告订阅。")}
            </p>
          )}
        </AdminSection>
      ) : activeTab === "brief" ? (
        <DailyBrief channels={channelList} show={show} />
      ) : activeTab === "alerts" ? (
        <AlertRulesTab channels={channelList} show={show} />
      ) : (
        <div className="w-grid">
          <div className="span-8">
            <AdminSection
              title={t("Notification channels", "通知渠道")}
              actions={
                <span className="admin-actions">
                  <Select value={newType} onChange={setNewType} aria-label={t("Channel type", "渠道类型")}
                    options={types.map(type => ({ value: type.key, label: channelLabel(type.key, type.name) }))} />
                  <button className="btn primary" onClick={startCreate}>{t("＋ Add", "＋ 添加")}</button>
                </span>
              }
            >
              <p className="hint">
                {t(
                  "Add a channel and send a test before subscribing to reports. AppDials encrypts and masks saved credentials.",
                  "添加渠道后先点「测试」确认能收到消息，再创建周报或月报订阅。配置加密存储，脱敏显示。",
                )}
              </p>
              {channelList.map((ch) => (
                <div className="conn-row" key={ch.id}>
                  <div className="conn-main">
                    <span className="src-chip">{channelLabel(ch.type, ch.type_name)}</span>
                    <b>{ch.name}</b>
                    <span className="conn-test">
                      {!ch.enabled && <em>{t("Disabled", "已停用")}</em>}
                      {ch.enabled && (ch.subscription_count
                        ? t(
                          `${ch.subscription_count} ${ch.subscription_count === 1 ? "subscription" : "subscriptions"}`,
                          `${ch.subscription_count} 条订阅在用`,
                        )
                        : t("No subscriptions", "还没有订阅"))}
                    </span>
                  </div>
                  <div className="conn-actions">
                    <button className="btn" disabled={testing === ch.id} onClick={() => testChannel(ch.id)}>
                      {testing === ch.id ? t("Sending…", "发送中…") : t("Test", "测试")}
                    </button>
                    <button className="btn" onClick={() => startEdit(ch)}>{t("Edit", "编辑")}</button>
                    <button className="btn danger" onClick={() => removeChannel(ch)}>{t("Delete", "删除")}</button>
                  </div>
                </div>
              ))}
              {!channelList.length && (
                <p className="empty">
                  {t("Choose a channel type above to get started.", "还没有渠道——右上角选类型添加第一个。")}
                </p>
              )}
            </AdminSection>
          </div>

          <div className="span-4">
            <AdminSection title={t("Delivery settings", "发送设置")}>
              <label className="admin-field">
                <span className="af-label">{t("Public URL", "公网地址")}</span>
                <input
                  value={publicUrl}
                  onChange={(e) => setPublicUrl(e.target.value)}
                  placeholder="https://metrics.example.com"
                />
                <span className="af-help">
                  {t(
                    "Enter a URL recipients can open. Weekly links expire after 7 days, monthly links after 30. Revoke links under Reports. Leave blank to omit links.",
                    "填写收件人可以打开的 AppDials 地址。周报链接 7 天到期，月报链接 30 天到期，可在周报月报中撤销。留空则消息不带链接。",
                  )}
                </span>
              </label>
              <div className="admin-actions">
                <button className="btn primary" onClick={saveSettings}>{t("Save", "保存")}</button>
              </div>
            </AdminSection>
          </div>
        </div>
      )}

      <Drawer
        open={creatingSub}
        title={t("New subscription", "新建订阅")}
        onClose={() => setCreatingSub(false)}
      >
        {!enabledChannels.length && (
          <div className="alert" style={{ marginBottom: 14 }}>
            <span className="txt">
              {t("No active notification channels yet. ", "还没有启用的通知渠道。")}
              <button
                type="button"
                className="btn"
                style={{ marginLeft: 8 }}
                onClick={() => { setCreatingSub(false); setTab("channels"); }}
              >
                {t("Add a channel", "前往添加渠道")}
              </button>
            </span>
          </div>
        )}
        <div className="admin-field">
          <span className="af-label">{t("Channel", "通知渠道")}<em>*</em></span>
          <Select
            value={subChannel}
            onChange={id => setSubChannel(id ? Number(id) : "")}
            aria-label={t("Subscription channel", "订阅渠道")}
            options={[
              { value: "", label: t("Select a channel…", "选择渠道…") },
              ...enabledChannels.map(c => ({ value: c.id, label: c.name })),
            ]}
          />
        </div>
        <div className="admin-field">
          <span className="af-label">{t("App", "应用")}<em>*</em></span>
          <Select
            value={subApp}
            onChange={id => setSubApp(id ? Number(id) : "")}
            aria-label={t("Subscription app", "订阅应用")}
            options={[
              { value: "", label: t("Select an app…", "选择应用…") },
              ...apps.map(a => ({ value: a.id, label: a.name })),
            ]}
          />
        </div>
        <div className="admin-field">
          <span className="af-label">{t("Frequency", "频率")}</span>
          <Select
            value={subCadence}
            onChange={setSubCadence}
            aria-label={t("Frequency", "频率")}
            options={Object.entries(CADENCE_LABEL).map(([value, label]) => ({ value, label }))}
          />
        </div>
        <label className="admin-field">
          <span className="af-label">{t("Custom cron (optional)", "自定义 cron（可选）")}</span>
          <input
            value={subCron}
            onChange={(e) => setSubCron(e.target.value)}
            placeholder={defaultSchedule(subCadence)}
          />
          <span className="af-help">
            {t(
              "5-field cron in the server time zone (minute, hour, day of month, month, day of week). Leave blank for the default cadence.",
              "5 段 cron（分 时 日 月 周），按服务时区执行。留空跟随默认节奏。",
            )}
          </span>
        </label>
        <div className="admin-actions drawer-form-actions">
          <button
            className="btn primary"
            disabled={subChannel === "" || subApp === ""}
            onClick={addSub}
          >
            {t("＋ Subscribe", "＋ 订阅")}
          </button>
          <button className="btn" onClick={() => setCreatingSub(false)}>{t("Cancel", "取消")}</button>
        </div>
      </Drawer>

      <Drawer
        open={formOpen && !!spec}
        title={
          spec
            ? creating
              ? `${t("New channel", "添加渠道")} · ${channelLabel(spec.key, spec.name)}`
              : `${t("Edit channel", "编辑渠道")} · ${name}`
            : ""
        }
        onClose={closeChannelForm}
      >
        {spec && (
          <>
            <label className="admin-field">
              <span className="af-label">{t("Name", "名称")}</span>
              <input value={name} onChange={(e) => setName(e.target.value)} />
            </label>
            <CredentialFields
              type={spec.key}
              fields={spec.fields}
              values={form}
              onChange={(k, v) => setForm((old) => ({ ...old, [k]: v }))}
              isEdit={editing !== null}
            />
            <div className="admin-actions drawer-form-actions">
              <button className="btn primary" onClick={submitChannel}>{t("Save", "保存")}</button>
              <button className="btn" onClick={closeChannelForm}>{t("Cancel", "取消")}</button>
            </div>
          </>
        )}
      </Drawer>
    </>
  );
}
