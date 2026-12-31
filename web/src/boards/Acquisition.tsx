import { CatalogLink } from "../components/DataCatalog";
import { Fragment, useContext, useEffect, useState, type ReactNode } from "react";
import { useSearchParams } from "react-router-dom";
import { get, post, put } from "../api";
import { AreaChart, BarsH, Sparkline, regionLabel } from "../components/charts";
import { Coverage, useComparisonPeriod } from "../components/ComparisonPeriod";
import { Select } from "../components/controls";
import { Icon } from "../components/Icon";
import { Skeleton } from "../components/Loading";
import { Card, DataTable, Drawer, InfoTip, KpiRow, PageTabs, PlatformSubNav, SectionHeading } from "../components/ui";
import { fmt, invalidateBoards, RefreshBoardContext, useMetrics } from "../data";
import { demo } from "../demo/mode";
import { displayText, locale, t } from "../i18n";
import type { AsoRanks, DiscoveryCampaign, DownloadKind, Metrics, PreOrderDay, StorefrontExperiments } from "../types";

type AcquisitionTab = "overview" | "aso";

const COMMON_STOREFRONTS = ["cn", "us", "jp", "gb", "tw", "hk", "de", "kr"] as const;
const MAX_ASO_COUNTRIES = 5;
const MAX_ASO_KEYWORDS = 20;
const MAX_ASO_KEYWORD_LEN = 60;

const territoryNames = new Intl.DisplayNames([locale], { type: "region" });
const sourceNames: Record<string, string> = {
  "App Store search": t("App Store search", "App Store 搜索"),
  "App Store browse": t("App Store browse", "App Store 浏览"),
  "Web referrer": t("Web referrer", "网页引荐"),
  "App referrer": t("App referrer", "App 引荐"),
  Unavailable: t("Unavailable", "来源未知"),
};

function regionName(code: string) {
  const upper = code.trim().toUpperCase();
  if (/^[A-Z]{2}$/.test(upper)) return territoryNames.of(upper) ?? upper;
  return code === "??" ? t("Unknown", "未知") : regionLabel(code);
}

function safeExternalUrl(url: string | null | undefined): string | null {
  if (!url) return null;
  const trimmed = url.trim();
  return /^https?:\/\//i.test(trimmed) ? trimmed : null;
}

function formatExperimentState(state: string | null | undefined): {
  label: string;
  color: string;
  bg: string;
} {
  const raw = (state ?? "").trim().toUpperCase();
  if (!raw) {
    return { label: "—", color: "var(--ink-3)", bg: "var(--surface-sunk)" };
  }
  const labels: Record<string, string> = {
    IN_PROGRESS: t("In progress", "进行中"),
    PUBLISHED: t("Published", "已发布"),
    APPROVED: t("Approved", "已通过"),
    COMPLETED: t("Completed", "已完成"),
    STOPPED: t("Stopped", "已停止"),
    PREPARE_FOR_SUBMISSION: t("Preparing", "准备提交"),
    WAITING_FOR_REVIEW: t("Waiting review", "等待审核"),
    IN_REVIEW: t("In review", "审核中"),
    DRAFT: t("Draft", "草稿"),
    PAST: t("Past", "已结束"),
    ARCHIVED: t("Archived", "已归档"),
    REJECTED: t("Rejected", "被拒绝"),
  };
  const label = labels[raw] ?? raw.replace(/_/g, " ").toLowerCase().replace(/^\w/, ch => ch.toUpperCase());
  if (raw === "IN_PROGRESS" || raw === "PUBLISHED" || raw === "APPROVED") {
    return {
      label,
      color: "var(--good-text)",
      bg: "color-mix(in oklab, var(--good) 14%, transparent)",
    };
  }
  if (raw === "WAITING_FOR_REVIEW" || raw === "IN_REVIEW" || raw === "PREPARE_FOR_SUBMISSION" || raw === "DRAFT") {
    return {
      label,
      color: "var(--warning)",
      bg: "color-mix(in oklab, var(--warning) 14%, transparent)",
    };
  }
  if (raw === "REJECTED") {
    return {
      label,
      color: "var(--critical)",
      bg: "color-mix(in oklab, var(--critical) 14%, transparent)",
    };
  }
  return {
    label,
    color: "var(--ink-2)",
    bg: "var(--surface-sunk)",
  };
}

function formatBadgeLabel(badge: string | null | undefined): string {
  if (!badge) return "—";
  return badge
    .trim()
    .replace(/_/g, " ")
    .toLowerCase()
    .replace(/\b\w/g, ch => ch.toUpperCase());
}

function formatDateRange(start: string | null | undefined, end: string | null | undefined): string {
  const s = start ? start.slice(0, 10) : "";
  const e = end ? end.slice(0, 10) : "";
  if (s && e) return `${s} – ${e}`;
  if (s) return `${s} –`;
  if (e) return `– ${e}`;
  return "—";
}

function lookupCountryMap<T>(record: Record<string, T> | undefined, cc: string): T | undefined {
  if (!record || !cc) return undefined;
  return record[cc] ?? record[cc.toLowerCase()] ?? record[cc.toUpperCase()];
}

function RankDelta({ current, previous }: { current: number | null; previous: number | null | undefined }) {
  if (previous === undefined) return <span style={{ color: "var(--ink-3)" }}>—</span>;
  if (current != null && previous == null) {
    return (
      <span
        style={{
          fontSize: 11,
          fontWeight: 600,
          padding: "1px 6px",
          borderRadius: 99,
          color: "var(--good-text)",
          background: "color-mix(in oklab, var(--good) 14%, transparent)",
          whiteSpace: "nowrap",
        }}
      >
        {t("New", "新进榜")}
      </span>
    );
  }
  if (current == null && previous != null) {
    return (
      <span
        style={{
          fontSize: 11,
          fontWeight: 600,
          padding: "1px 6px",
          borderRadius: 99,
          color: "var(--fall)",
          background: "color-mix(in oklab, var(--fall) 12%, transparent)",
          whiteSpace: "nowrap",
        }}
      >
        {t("Out", "跌出")}
      </span>
    );
  }
  if (current == null || previous == null) return <span style={{ color: "var(--ink-3)" }}>—</span>;
  // Lower rank number (#1) is better than higher (#10)
  const diff = previous - current;
  if (diff === 0) return <span style={{ color: "var(--ink-3)" }}>0</span>;
  const improved = diff > 0;
  return (
    <span
      style={{
        fontSize: 11.5,
        fontWeight: 600,
        padding: "1px 6px",
        borderRadius: 99,
        color: improved ? "var(--good-text)" : "var(--fall)",
        background: improved
          ? "color-mix(in oklab, var(--good) 14%, transparent)"
          : "color-mix(in oklab, var(--fall) 12%, transparent)",
        whiteSpace: "nowrap",
      }}
    >
      {improved ? `▲ ${diff}` : `▼ ${Math.abs(diff)}`}
    </span>
  );
}

interface AsoKeywordsConfigResponse {
  app: string;
  countries: string[];
  keywords: string[];
}

function AsoKeywordsDrawer({
  open,
  appKey,
  onClose,
  onSaved,
  onTriggeredRefresh,
}: {
  open: boolean;
  appKey: string;
  onClose: () => void;
  onSaved: () => void;
  onTriggeredRefresh: (message: string) => void;
}) {
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [countries, setCountries] = useState<string[]>(["cn", "us"]);
  const [countryInput, setCountryInput] = useState("");
  const [keywordsText, setKeywordsText] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  useEffect(() => {
    if (!open || !appKey) return;
    let cancelled = false;
    setLoading(true);
    setError("");
    setNotice("");
    get<AsoKeywordsConfigResponse>(`/api/aso/keywords?app=${encodeURIComponent(appKey)}`)
      .then(res => {
        if (cancelled) return;
        const nextCountries = (res.countries ?? []).map(item => item.trim().toLowerCase()).filter(Boolean);
        setCountries(nextCountries.length ? nextCountries : ["cn", "us"]);
        setKeywordsText((res.keywords ?? []).join("\n"));
      })
      .catch(err => {
        if (cancelled) return;
        setError(err instanceof Error ? err.message : String(err));
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [open, appKey]);

  const parsedKeywords = (() => {
    const out: string[] = [];
    const seen = new Set<string>();
    for (const rawLine of keywordsText.split(/\r?\n/)) {
      const kw = rawLine.trim();
      if (!kw) continue;
      const folded = kw.toLowerCase();
      if (!seen.has(folded)) {
        seen.add(folded);
        out.push(kw);
      }
    }
    return out;
  })();

  const toggleCountry = (code: string) => {
    if (demo) return;
    setError("");
    setNotice("");
    const cc = code.trim().toLowerCase();
    if (!/^[a-z]{2}$/.test(cc)) {
      setError(t("Use a 2-letter ISO country code like cn or us.", "请输入 2 位国家/地区代码，例如 cn 或 us。"));
      return;
    }
    if (countries.includes(cc)) {
      if (countries.length <= 1) {
        setError(t("Keep at least 1 storefront country.", "至少保留 1 个国家/地区。"));
        return;
      }
      setCountries(countries.filter(item => item !== cc));
      return;
    }
    if (countries.length >= MAX_ASO_COUNTRIES) {
      setError(t(`At most ${MAX_ASO_COUNTRIES} countries can be tracked.`, `最多配置 ${MAX_ASO_COUNTRIES} 个国家/地区。`));
      return;
    }
    setCountries([...countries, cc]);
  };

  const addCustomCountry = () => {
    if (demo) return;
    const cc = countryInput.trim().toLowerCase();
    if (!cc) return;
    if (!/^[a-z]{2}$/.test(cc)) {
      setError(t("Use a 2-letter ISO country code like cn or us.", "请输入 2 位国家/地区代码，例如 cn 或 us。"));
      return;
    }
    if (!countries.includes(cc)) {
      if (countries.length >= MAX_ASO_COUNTRIES) {
        setError(t(`At most ${MAX_ASO_COUNTRIES} countries can be tracked.`, `最多配置 ${MAX_ASO_COUNTRIES} 个国家/地区。`));
        return;
      }
      setCountries([...countries, cc]);
    }
    setCountryInput("");
    setError("");
  };

  const handleSave = async () => {
    if (demo || !appKey) return;
    setError("");
    setNotice("");
    if (countries.length === 0) {
      setError(t("Select at least 1 country.", "至少选择 1 个国家/地区。"));
      return;
    }
    if (parsedKeywords.length > MAX_ASO_KEYWORDS) {
      setError(t(`At most ${MAX_ASO_KEYWORDS} keywords are allowed.`, `最多配置 ${MAX_ASO_KEYWORDS} 个关键词。`));
      return;
    }
    const tooLong = parsedKeywords.find(kw => kw.length > MAX_ASO_KEYWORD_LEN);
    if (tooLong) {
      setError(t(`Keyword "${tooLong}" exceeds ${MAX_ASO_KEYWORD_LEN} characters.`, `关键词「${tooLong}」超过 ${MAX_ASO_KEYWORD_LEN} 字符限制。`));
      return;
    }
    setSaving(true);
    try {
      const saved = await put<AsoKeywordsConfigResponse>("/api/aso/keywords", {
        app: appKey,
        countries,
        keywords: parsedKeywords,
      });
      setCountries(saved.countries);
      setKeywordsText(saved.keywords.join("\n"));
      setNotice(t("Saved ASO countries and keywords.", "已保存监控国家与关键词配置。"));
      onSaved();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setSaving(false);
    }
  };

  const handleRefreshNow = async () => {
    if (demo || !appKey) return;
    setError("");
    setNotice("");
    setRefreshing(true);
    try {
      const res = await post<{ run_id: number; app: string }>(`/api/aso/refresh?app=${encodeURIComponent(appKey)}`);
      const msg = t(
        `ASO collection started (Run #${res.run_id}). New ranks will appear once collection completes.`,
        `已触发 ASO 采集任务（执行 #${res.run_id}），采集完成后刷新即可查看最新排名。`,
      );
      setNotice(msg);
      onTriggeredRefresh(msg);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setRefreshing(false);
    }
  };

  return (
    <Drawer
      open={open}
      title={t("Manage ASO keywords & storefronts", "配置 ASO 监控关键词与商店地区")}
      onClose={onClose}
    >
      {demo && (
        <div className="alert info" style={{ marginBottom: 14 }}>
          <span className="ico">ℹ️</span>
          <span className="txt">
            <b>{t("Demo mode (read-only)", "示例模式（只读）")}</b>{" "}
            {t(
              "· Configured countries and keywords are shown below for preview. Editing and live ASO refresh are enabled on your self-hosted instance.",
              "· 下方为当前示例应用的监控配置预览；编辑配置与立即采集可在自托管实例中使用。",
            )}
          </span>
        </div>
      )}

      {error && <div className="admin-msg err">{error}</div>}
      {notice && <div className="admin-msg ok">{notice}</div>}

      {loading ? (
        <div style={{ display: "grid", gap: 12 }}>
          <Skeleton width="42%" height={14} />
          <Skeleton width="100%" height={40} />
          <Skeleton width="48%" height={14} />
          <Skeleton width="100%" height={150} />
        </div>
      ) : (
        <div style={{ display: "grid", gap: 16 }}>
          <div className="admin-field" style={{ marginBottom: 0 }}>
            <span className="af-label">
              {t("Storefront countries", "监控国家/地区")} ({countries.length}/{MAX_ASO_COUNTRIES})
            </span>
            <div style={{ display: "flex", flexWrap: "wrap", gap: 6, marginTop: 4 }}>
              {countries.map(cc => (
                <span key={cc} className="badge ok" style={{ gap: 6 }}>
                  <span>{cc.toUpperCase()} · {regionName(cc)}</span>
                  {!demo && countries.length > 1 && (
                    <button
                      type="button"
                      aria-label={t(`Remove ${cc.toUpperCase()}`, `移除 ${cc.toUpperCase()}`)}
                      onClick={() => toggleCountry(cc)}
                      style={{
                        border: 0,
                        background: "transparent",
                        color: "var(--ink-3)",
                        padding: 0,
                        lineHeight: 1,
                        fontSize: 13,
                      }}
                    >
                      ×
                    </button>
                  )}
                </span>
              ))}
            </div>
            {!demo && (
              <>
                <div style={{ display: "flex", flexWrap: "wrap", gap: 6, marginTop: 8 }}>
                  {COMMON_STOREFRONTS.filter(cc => !countries.includes(cc)).map(cc => (
                    <button
                      key={cc}
                      type="button"
                      className="btn"
                      disabled={countries.length >= MAX_ASO_COUNTRIES}
                      onClick={() => toggleCountry(cc)}
                      style={{ padding: "3px 9px", fontSize: 12 }}
                    >
                      + {cc.toUpperCase()}
                    </button>
                  ))}
                </div>
                <div className="admin-inline-form" style={{ marginTop: 8 }}>
                  <input
                    type="text"
                    value={countryInput}
                    maxLength={2}
                    placeholder={t("Other ISO code (e.g. fr, au)", "其他 2 位代码（如 fr、au）")}
                    onChange={ev => setCountryInput(ev.target.value)}
                    onKeyDown={ev => {
                      if (ev.key === "Enter") {
                        ev.preventDefault();
                        addCustomCountry();
                      }
                    }}
                    style={{ minWidth: 160, maxWidth: 220 }}
                  />
                  <button
                    type="button"
                    className="btn"
                    disabled={!countryInput.trim() || countries.length >= MAX_ASO_COUNTRIES}
                    onClick={addCustomCountry}
                  >
                    {t("Add country", "添加地区")}
                  </button>
                </div>
              </>
            )}
            <span className="af-help">
              {t(
                `Track up to ${MAX_ASO_COUNTRIES} App Store storefronts (2-letter ISO codes).`,
                `最多同时监控 ${MAX_ASO_COUNTRIES} 个 App Store 国家/地区（2 位 ISO 代码）。`,
              )}
            </span>
          </div>

          <div className="admin-field" style={{ marginBottom: 0 }}>
            <label className="af-label" htmlFor="aso-keywords-input">
              {t("Tracked keywords", "监控关键词")} ({parsedKeywords.length}/{MAX_ASO_KEYWORDS})
            </label>
            <textarea
              id="aso-keywords-input"
              rows={9}
              readOnly={demo}
              disabled={demo}
              value={keywordsText}
              onChange={ev => {
                setKeywordsText(ev.target.value);
                setError("");
                setNotice("");
              }}
              placeholder={t("One keyword per line, e.g.\nmarkdown notes\nlocal first editor", "每行一个关键词，例如：\n双链笔记\nmarkdown 编辑器")}
              style={{
                padding: "9px 11px",
                borderRadius: 8,
                border: "1px solid var(--rule-strong)",
                background: "var(--surface-sunk)",
                color: "var(--ink)",
                fontSize: 13,
                lineHeight: 1.55,
                resize: "vertical",
                width: "100%",
              }}
            />
            <span className="af-help">
              {t(
                `One keyword per line (up to ${MAX_ASO_KEYWORDS} keywords, max ${MAX_ASO_KEYWORD_LEN} characters each). Ranked via Apple public iTunes Search Top 100.`,
                `每行一个关键词（最多 ${MAX_ASO_KEYWORDS} 个，单个不超过 ${MAX_ASO_KEYWORD_LEN} 字符），通过 Apple 公开 iTunes Search Top 100 采集。`,
              )}
            </span>
          </div>

          <div style={{ display: "flex", gap: 8, flexWrap: "wrap", paddingTop: 4 }}>
            <button
              type="button"
              className="btn primary"
              disabled={demo || saving || refreshing}
              onClick={handleSave}
            >
              {saving ? t("Saving…", "保存中…") : t("Save configuration", "保存配置")}
            </button>
            <button
              type="button"
              className="btn"
              disabled={demo || saving || refreshing}
              onClick={handleRefreshNow}
            >
              {refreshing ? t("Starting…", "正在触发…") : t("Refresh now", "立即采集")}
            </button>
          </div>
        </div>
      )}
    </Drawer>
  );
}

function AsoAndExperimentsTab({
  appKey,
  aso,
  experiments,
  campaigns,
  preorders,
}: {
  appKey: string;
  aso: AsoRanks | undefined;
  experiments: StorefrontExperiments | undefined;
  campaigns: DiscoveryCampaign[];
  preorders: PreOrderDay[];
}) {
  const refreshBoard = useContext(RefreshBoardContext);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [selectedCountry, setSelectedCountry] = useState("");
  const [refreshing, setRefreshing] = useState(false);
  const [refreshMsg, setRefreshMsg] = useState<{ kind: "ok" | "err"; text: string } | null>(null);

  useEffect(() => {
    setRefreshMsg(null);
    setSelectedCountry("");
  }, [appKey]);

  const rawCountries = aso?.countries?.length
    ? aso.countries
    : Object.keys(aso?.charts ?? {}).length
      ? Object.keys(aso?.charts ?? {})
      : Object.keys(aso?.keywords ?? {});
  const countries = Array.from(new Set(rawCountries.map(code => code.trim().toLowerCase()).filter(Boolean)));
  const activeCountry = countries.includes(selectedCountry) ? selectedCountry : (countries[0] ?? "");

  const chartSeries = (lookupCountryMap(aso?.charts, activeCountry) ?? [])
    .slice()
    .sort((a, b) => a.date.localeCompare(b.date));
  const latestChart = chartSeries.at(-1);
  const prevChart = chartSeries.length >= 2 ? chartSeries.at(-2) : undefined;

  const kwMap = lookupCountryMap(aso?.keywords, activeCountry) ?? {};
  const kwNames = Array.from(
    new Set([...(aso?.keywords_config ?? []), ...Object.keys(kwMap)]),
  );
  const keywordRows = kwNames.map(keyword => {
    const pts = (kwMap[keyword] ?? []).slice().sort((a, b) => a.date.localeCompare(b.date));
    const latest = pts.at(-1);
    const prev = pts.length >= 2 ? pts.at(-2) : undefined;
    const latestRank = latest?.rank ?? null;
    const prevRank = prev ? prev.rank : undefined;
    const sparkValues = pts.map(pt => (pt.rank != null ? 101 - pt.rank : null));
    const hasSpark = pts.length >= 2 && sparkValues.some(val => val != null);
    return {
      keyword,
      latestRank,
      latestDate: latest?.date ?? null,
      prevRank,
      trackedDays: pts.length,
      dateRange: pts.length ? `${pts[0].date} – ${pts.at(-1)!.date}` : "",
      sparkValues,
      hasSpark,
    };
  });

  const handleHeaderRefresh = async () => {
    if (demo || !appKey || refreshing) return;
    setRefreshing(true);
    setRefreshMsg(null);
    try {
      const res = await post<{ run_id: number; app: string }>(`/api/aso/refresh?app=${encodeURIComponent(appKey)}`);
      setRefreshMsg({
        kind: "ok",
        text: t(
          `ASO collection started (Run #${res.run_id}). Refresh in a moment to view updated ranks.`,
          `已触发 ASO 采集任务（执行 #${res.run_id}），稍后刷新即可查看最新排名。`,
        ),
      });
    } catch (err) {
      setRefreshMsg({
        kind: "err",
        text: err instanceof Error ? err.message : String(err),
      });
    } finally {
      setRefreshing(false);
    }
  };

  const customPages = experiments?.custom_pages ?? [];
  const ppoExperiments = experiments?.experiments ?? [];
  const appEvents = experiments?.app_events ?? [];
  const sortedPreorders = preorders.slice().sort((a, b) => a.date.localeCompare(b.date));
  const preorderTotals = sortedPreorders.reduce(
    (acc, row) => ({
      ordered: acc.ordered + row.ordered,
      fulfilled: acc.fulfilled + row.fulfilled,
      canceled: acc.canceled + row.canceled,
    }),
    { ordered: 0, fulfilled: 0, canceled: 0 },
  );

  return (
    <>
      <Card
        title={t("ASO keyword & chart rank tracker", "ASO 关键词与榜单排名追踪")}
        source="ios"
        info={t(
          "Tracks Apple Marketing Tools Top 100 Free/Paid charts and iTunes Search keyword rankings per storefront. Lower rank number (#1) is better; ranks beyond #100 appear as Unranked (>100).",
          "按国家/地区追踪 Apple 公开免费/付费总榜 Top 100 与搜索关键词排名。排名数字越小越靠前，超出前 100 显示为「未进榜 (>100)」。",
        )}
        action={
          <>
            <button
              type="button"
              className="btn"
              disabled={!appKey}
              onClick={() => setDrawerOpen(true)}
              style={{ display: "inline-flex", alignItems: "center", gap: 6 }}
            >
              <Icon name="sliders" size={14} />
              <span>{t("Manage keywords", "配置监控关键词")}</span>
            </button>
            <button
              type="button"
              className="btn primary"
              disabled={demo || !appKey || refreshing}
              title={demo ? t("Live collection is disabled in demo mode.", "示例模式下不可触发实时采集") : undefined}
              onClick={handleHeaderRefresh}
            >
              {refreshing ? t("Starting…", "正在采集…") : t("Refresh now", "立即采集")}
            </button>
          </>
        }
      >
        {refreshMsg && (
          <div className={`admin-msg ${refreshMsg.kind}`} style={{ position: "static" }}>
            {refreshMsg.text}
          </div>
        )}

        {countries.length > 0 && (
          <div
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              flexWrap: "wrap",
              gap: "8px 12px",
              marginBottom: 14,
            }}
          >
            <div className="period-picker" role="group" aria-label={t("ASO storefront country", "ASO 国家/地区")} style={{ background: "var(--surface-sunk)" }}>
              {countries.map(cc => (
                <button
                  key={cc}
                  type="button"
                  aria-pressed={cc === activeCountry}
                  onClick={() => setSelectedCountry(cc)}
                >
                  {cc.toUpperCase()} · {regionName(cc)}
                </button>
              ))}
            </div>
            {aso?.updated_at && (
              <span className="foot-note" style={{ margin: 0 }}>
                {t("Updated", "更新于")} {aso.updated_at.slice(0, 10)}
              </span>
            )}
          </div>
        )}

        {activeCountry ? (
          <>
            <div className="grid2" style={{ marginBottom: 14 }}>
              <div className="kpi">
                <span className="plat ios">{activeCountry.toUpperCase()}</span>
                <div className="label">{t("Top Free chart", "免费榜排名")}</div>
                <div className="value" style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                  <span>
                    {latestChart?.free_rank != null
                      ? `#${latestChart.free_rank}`
                      : latestChart
                        ? t("Unranked (>100)", "未进榜 (>100)")
                        : "—"}
                  </span>
                  {latestChart && (
                    <RankDelta current={latestChart.free_rank} previous={prevChart?.free_rank} />
                  )}
                </div>
                <div className="sub">
                  <span>
                    {latestChart
                      ? `${latestChart.date} · ${t("Top 100 Free", "Top 100 免费总榜")}`
                      : t("Waiting for chart snapshot", "等待榜单采集快照")}
                  </span>
                </div>
              </div>

              <div className="kpi">
                <span className="plat ios">{activeCountry.toUpperCase()}</span>
                <div className="label">{t("Top Paid chart", "付费榜排名")}</div>
                <div className="value" style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                  <span>
                    {latestChart?.paid_rank != null
                      ? `#${latestChart.paid_rank}`
                      : latestChart
                        ? t("Unranked (>100)", "未进榜 (>100)")
                        : "—"}
                  </span>
                  {latestChart && (
                    <RankDelta current={latestChart.paid_rank} previous={prevChart?.paid_rank} />
                  )}
                </div>
                <div className="sub">
                  <span>
                    {latestChart
                      ? `${latestChart.date} · ${t("Top 100 Paid", "Top 100 付费总榜")}`
                      : t("Waiting for chart snapshot", "等待榜单采集快照")}
                  </span>
                </div>
              </div>
            </div>

            {keywordRows.length > 0 ? (
              <div className="scroll-x">
                <table className="data">
                  <thead>
                    <tr>
                      <th>{t("Keyword", "关键词")}</th>
                      <th>{t("Latest rank", "最新排名")}</th>
                      <th>{t("Change vs previous", "较上次变化")}</th>
                      <th>{t("Tracked days", "追踪天数")}</th>
                      <th>{t("Rank trend", "排名走势")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {keywordRows.map(row => (
                      <tr key={row.keyword}>
                        <td style={{ fontWeight: 560 }}>{row.keyword}</td>
                        <td title={row.latestDate ?? undefined}>
                          {row.latestRank != null ? (
                            <span style={{ fontWeight: 620 }}>#{row.latestRank}</span>
                          ) : row.trackedDays > 0 ? (
                            <span style={{ color: "var(--ink-3)" }}>{t("Unranked (>100)", "未进榜 (>100)")}</span>
                          ) : (
                            <span style={{ color: "var(--ink-3)" }}>{t("Pending", "待采集")}</span>
                          )}
                        </td>
                        <td>
                          <RankDelta current={row.latestRank} previous={row.prevRank} />
                        </td>
                        <td title={row.dateRange || undefined}>{fmt(row.trackedDays)}</td>
                        <td>
                          {row.hasSpark ? (
                            <span
                              className="trend-cell"
                              title={t("Higher line = better rank (#1 at top)", "折线越高代表排名越靠前（#1 在最上方）")}
                              style={{
                                display: "inline-block",
                                width: 96,
                                padding: 0,
                                border: 0,
                                borderRadius: 0,
                                background: "transparent",
                                verticalAlign: "middle",
                              }}
                            >
                              <Sparkline values={row.sparkValues} color="var(--series-1)" />
                            </span>
                          ) : (
                            <span style={{ color: "var(--ink-3)" }}>—</span>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <p className="empty">
                {t(
                  "No keywords configured yet. Click Manage keywords to add App Store search terms to monitor.",
                  "暂未配置监控关键词。点击右上角「配置监控关键词」添加需要追踪的 App Store 搜索词。",
                )}
              </p>
            )}
          </>
        ) : (
          <p className="empty">
            {t(
              "No ASO rank snapshots collected yet. Configure countries & keywords or trigger an ASO collection.",
              "暂未采集到 ASO 排名快照。可点击右上角配置国家与关键词并触发采集。",
            )}
          </p>
        )}
      </Card>

      <SectionHeading
        src="ios"
        title={t("Storefront experiments & discovery", "商店实验与自定产品页")}
        note={t("Custom Product Pages, PPO A/B tests, In-App Events & campaign discovery", "自定产品页（CPP）、产品页优化（PPO）、App 内活动与广告/活动曝光")}
      />

      {experiments?.permission_denied && (
        <div className="alert info" style={{ marginBottom: "var(--gap)" }}>
          <span className="ico">ℹ️</span>
          <span className="txt">
            <b>{t("Storefront experiments require App Store Connect API access", "商店实验元数据需要更高 ASC API 权限")}</b>{" "}
            {t(
              "· Reading Custom Product Pages (CPP), Product Page Optimization experiments (PPO), and In-App Events requires an App Store Connect API key with the App Manager, Marketing, or Admin role.",
              "· 读取自定产品页（CPP）、产品页优化实验（PPO）与 App 内活动需要在 App Store Connect 中为 API 密钥授予「App 管理（App Manager）」、「营销（Marketing）」或「管理（Admin）」角色。",
            )}
          </span>
        </div>
      )}

      <div className="w-grid">
        <Card
          className="span-6"
          title={t("Custom Product Pages (CPP)", "自定产品页（CPP）")}
          source="ios"
          info={t(
            "Custom App Store product pages configured in App Store Connect for targeted campaigns.",
            "在 App Store Connect 中为定向投放配置的自定产品页列表与直达链接。",
          )}
        >
          {customPages.length > 0 ? (
            <div className="scroll-x">
              <table className="data">
                <thead>
                  <tr>
                    <th>{t("Name", "页面名称")}</th>
                    <th style={{ textAlign: "left" }}>{t("Visibility", "可见性")}</th>
                    <th style={{ textAlign: "left" }}>{t("URL", "页面链接")}</th>
                  </tr>
                </thead>
                <tbody>
                  {customPages.map(page => {
                    const href = safeExternalUrl(page.url);
                    return (
                      <tr key={page.id || page.name}>
                        <td style={{ fontWeight: 560 }}>{displayText(page.name || page.id)}</td>
                        <td style={{ textAlign: "left", fontFamily: "inherit" }}>
                          <span className={`badge ${page.visible ? "ok" : "off"}`}>
                            <span className="dot" />
                            {page.visible ? t("Visible", "已展示") : t("Hidden", "已隐藏")}
                          </span>
                        </td>
                        <td style={{ textAlign: "left", fontFamily: "inherit" }}>
                          {href ? (
                            <a
                              href={href}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="review-link"
                              style={{ display: "inline-flex", alignItems: "center", gap: 4, fontSize: 12.5 }}
                            >
                              <span>{t("Open page", "打开页面")}</span>
                              <Icon name="open" size={12} />
                            </a>
                          ) : (
                            <span style={{ color: "var(--ink-3)" }}>—</span>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          ) : (
            <p className="empty">
              {t("No Custom Product Pages found in App Store Connect.", "暂未检测到已配置的自定产品页（CPP）。")}
            </p>
          )}
        </Card>

        <Card
          className="span-6"
          title={t("Product Page Optimization A/B Tests (PPO)", "产品页优化 A/B 测试（PPO）")}
          source="ios"
          info={t(
            "App Store Product Page Optimization experiments comparing icons, screenshots, and previews.",
            "App Store 产品页优化（PPO）实验列表、流量占比与实验周期。",
          )}
        >
          {ppoExperiments.length > 0 ? (
            <div className="scroll-x">
              <table className="data">
                <thead>
                  <tr>
                    <th>{t("Experiment", "实验名称")}</th>
                    <th style={{ textAlign: "left" }}>{t("State", "状态")}</th>
                    <th>{t("Traffic %", "流量占比")}</th>
                    <th>{t("Date range", "起止时间")}</th>
                  </tr>
                </thead>
                <tbody>
                  {ppoExperiments.map(exp => {
                    const stateStyle = formatExperimentState(exp.state);
                    return (
                      <tr key={exp.id || exp.name}>
                        <td style={{ fontWeight: 560 }}>{displayText(exp.name || exp.id)}</td>
                        <td style={{ textAlign: "left", fontFamily: "inherit" }}>
                          <span
                            style={{
                              fontSize: 11,
                              fontWeight: 600,
                              padding: "2px 8px",
                              borderRadius: 99,
                              color: stateStyle.color,
                              background: stateStyle.bg,
                              whiteSpace: "nowrap",
                            }}
                          >
                            {stateStyle.label}
                          </span>
                        </td>
                        <td>{exp.traffic_proportion != null ? `${exp.traffic_proportion}%` : "—"}</td>
                        <td>{formatDateRange(exp.start_date, exp.end_date)}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          ) : (
            <p className="empty">
              {t("No Product Page Optimization A/B tests found.", "暂未检测到产品页优化（PPO）A/B 实验。")}
            </p>
          )}
        </Card>

        <Card
          className="span-6"
          title={t("In-App Events", "App 内活动")}
          source="ios"
          info={t(
            "Scheduled and live App Store In-App Events from App Store Connect.",
            "来自 App Store Connect 的 App 内活动（In-App Events）排期与状态。",
          )}
        >
          {appEvents.length > 0 ? (
            <div className="scroll-x">
              <table className="data">
                <thead>
                  <tr>
                    <th>{t("Event", "活动名称")}</th>
                    <th style={{ textAlign: "left" }}>{t("Badge", "活动类型")}</th>
                    <th style={{ textAlign: "left" }}>{t("State", "状态")}</th>
                    <th>{t("Schedule", "起止时间")}</th>
                  </tr>
                </thead>
                <tbody>
                  {appEvents.map(ev => {
                    const stateStyle = formatExperimentState(ev.state);
                    return (
                      <tr key={ev.id || ev.reference_name}>
                        <td style={{ fontWeight: 560 }}>{displayText(ev.reference_name || ev.id)}</td>
                        <td style={{ textAlign: "left", fontFamily: "inherit" }}>
                          {ev.badge ? <span className="src-chip ios">{formatBadgeLabel(ev.badge)}</span> : "—"}
                        </td>
                        <td style={{ textAlign: "left", fontFamily: "inherit" }}>
                          <span
                            style={{
                              fontSize: 11,
                              fontWeight: 600,
                              padding: "2px 8px",
                              borderRadius: 99,
                              color: stateStyle.color,
                              background: stateStyle.bg,
                              whiteSpace: "nowrap",
                            }}
                          >
                            {stateStyle.label}
                          </span>
                        </td>
                        <td>{formatDateRange(ev.start_date, ev.end_date)}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          ) : (
            <p className="empty">
              {t("No App Store In-App Events found.", "暂未检测到 App 内活动记录。")}
            </p>
          )}
        </Card>

        <Card
          className="span-6"
          title={t("Campaign & page discovery (90d)", "活动与页面曝光归因（近 90 天）")}
          source="ios"
          info={t(
            "Impressions, product page views, and taps broken down by Custom Product Page, In-App Event, or campaign from App Store Discovery reports.",
            "来自 App Store Discovery 报表的各活动、自定产品页与页面类型曝光、浏览及点击统计。",
          )}
        >
          {campaigns.length > 0 ? (
            <div className="scroll-x">
              <table className="data">
                <thead>
                  <tr>
                    <th>{t("Name", "名称")}</th>
                    <th style={{ textAlign: "left" }}>{t("Page type", "页面类型")}</th>
                    <th>{t("Impressions", "展示")}</th>
                    <th>{t("Page views", "浏览")}</th>
                    <th>{t("Taps", "点击")}</th>
                  </tr>
                </thead>
                <tbody>
                  {campaigns.map((row, idx) => (
                    <tr key={`${row.name}-${row.page_type}-${idx}`}>
                      <td style={{ fontWeight: 560 }}>{displayText(row.name)}</td>
                      <td style={{ textAlign: "left", fontFamily: "inherit" }}>
                        {row.page_type ? <span className="src-chip ios">{displayText(row.page_type)}</span> : "—"}
                      </td>
                      <td>{fmt(row.impressions)}</td>
                      <td>{fmt(row.page_views)}</td>
                      <td>{fmt(row.taps)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <p className="empty">
              {t("No campaign or custom page discovery records in the last 90 days.", "近 90 天暂无活动或自定产品页曝光记录。")}
            </p>
          )}
        </Card>
      </div>

      {sortedPreorders.length > 0 && (
        <Card
          title={t("Pre-order velocity", "预订转化走势")}
          source="ios"
          info={t(
            "Daily App Store pre-orders placed, fulfilled on release, and canceled from App Store Pre-Order reports.",
            "来自 App Store Pre-Order 报表的每日新增预订、发版履约与取消预订人数。",
          )}
        >
          <p className="commerce-coverage" style={{ marginTop: 0 }}>
            <span>
              {t("Ordered", "累计预订")} <b>{fmt(preorderTotals.ordered)}</b>
            </span>
            <span>
              {t("Fulfilled", "已履约")} <b>{fmt(preorderTotals.fulfilled)}</b>
            </span>
            <span>
              {t("Canceled", "已取消")} <b>{fmt(preorderTotals.canceled)}</b>
            </span>
          </p>

          <div className="grid2" style={{ marginBottom: 4 }}>
            <div>
              <div className="legend">
                <span className="item">
                  <span className="swatch" style={{ background: "var(--series-1)" }} />
                  {t("Ordered", "新增预订")}
                </span>
                <span className="item">
                  <span className="swatch" style={{ background: "var(--series-3)" }} />
                  {t("Fulfilled", "发版履约")}
                </span>
              </div>
              <AreaChart
                label={t("Ordered", "新增预订")}
                points={sortedPreorders.map(row => ({
                  x: row.date.slice(5),
                  y: row.ordered,
                  label: row.date,
                }))}
                color="var(--series-1)"
                height={200}
                overlay={{
                  label: t("Fulfilled", "发版履约"),
                  color: "var(--series-3)",
                  points: sortedPreorders.map(row => ({
                    x: row.date.slice(5),
                    y: row.fulfilled,
                    label: row.date,
                  })),
                }}
              />
            </div>

            <div>
              <div className="legend">
                <span className="item">
                  <span className="swatch" style={{ background: "var(--series-2)" }} />
                  {t("Canceled", "取消预订")}
                </span>
              </div>
              <AreaChart
                label={t("Canceled", "取消预订")}
                points={sortedPreorders.map(row => ({
                  x: row.date.slice(5),
                  y: row.canceled,
                  label: row.date,
                }))}
                color="var(--series-2)"
                height={200}
              />
            </div>
          </div>

          <DataTable
            columns={[
              t("Date", "日期"),
              t("Ordered", "新增预订"),
              t("Fulfilled", "发版履约"),
              t("Canceled", "取消预订"),
            ]}
            rows={sortedPreorders
              .slice()
              .reverse()
              .map(row => [row.date, fmt(row.ordered), fmt(row.fulfilled), fmt(row.canceled)])}
          />
        </Card>
      )}

      <AsoKeywordsDrawer
        open={drawerOpen}
        appKey={appKey}
        onClose={() => setDrawerOpen(false)}
        onSaved={() => {
          invalidateBoards();
          refreshBoard();
        }}
        onTriggeredRefresh={msg => setRefreshMsg({ kind: "ok", text: msg })}
      />
    </>
  );
}

function Change({ value }: { value: number | null }) {
  if (value == null) return <>—</>;
  if (!value) return <>0</>;
  return <span className={`change${value < 0 ? " loss" : ""}`}>{value > 0 ? "+" : ""}{fmt(value)}</span>;
}

function AcquisitionChange({ report, days }: Metrics["acquisition"]) {
  const [kind, setKind] = useState<DownloadKind>("first");
  const [dimension, setDimension] = useState<"regions" | "sources">("regions");
  const [expanded, setExpanded] = useState("");
  const { current, previous, controls } = useComparisonPeriod(days);
  const reports = new Map(days.map(day => [day.date, day[kind]?.[dimension] ?? {}]));
  function summarize(dates: string[]) {
    const totals = new Map<string, number>();
    let count = 0;
    let covered = 0;
    for (const day of dates) {
      const entries = reports.get(day);
      if (!entries) continue;
      covered++;
      for (const [key, value] of Object.entries(entries)) {
        count += value;
        totals.set(key, (totals.get(key) ?? 0) + value);
      }
    }
    return { totals, count, covered };
  }
  const now = summarize(current);
  const before = summarize(previous);
  const compare = now.covered === current.length && before.covered === previous.length;
  const keys = new Set([...now.totals.keys(), ...before.totals.keys()]);
  const rows = Array.from(keys, key => {
    const value = now.totals.get(key) ?? 0;
    const prior = before.totals.get(key) ?? 0;
    return { key, value, prior, change: value - prior };
  }).sort((a, b) => compare ? Math.abs(b.change) - Math.abs(a.change) || b.value - a.value : b.value - a.value);
  const peak = Math.max(1, ...rows.map(row => Math.abs(row.change)));
  const breakdownLabel = dimension === "regions" ? t("Region", "地区") : t("Source", "来源");
  const currentLabel = t("Current", "本期");
  const priorLabel = t("Previous", "上期");
  const changeLabel = t("Change", "变化");
  const dayValue = (date: string, key: string) => {
    const entries = reports.get(date);
    return entries ? entries[key] ?? 0 : null;
  };
  return <section className="card commerce-card">
    <div className="commerce-toolbar">
      <h2>
        {t("Acquisition changes", "获客变化")}
        <InfoTip text={t(
          "Compares the selected period against the immediately preceding window of equal length.",
          "按上方所选区间对比紧邻的上一等长周期；下方漏斗与分布卡片按各自口径展示。",
        )} />
      </h2>
      {controls}
    </div>
    <Coverage previous={previous} covered={now.covered} prior={before.covered} />
    <div className="commerce-toolbar">
      {report === "downloads" ? <div className="commerce-filters">
        <Select aria-label={t("Download type", "下载类型")} value={kind}
          onChange={value => { setKind(value as DownloadKind); setExpanded(""); }}
          options={[
            { value: "first", label: t("First-time downloads", "首次下载") },
            { value: "redownloads", label: t("Redownloads", "重新下载") },
            { value: "updates", label: t("Updates", "更新") },
            { value: "other", label: t("Restores & other", "恢复与其他") },
          ]} />
        <div className="period-picker" role="group" aria-label={t("Breakdown", "拆分维度")}>
          {(["regions", "sources"] as const).map(key => (
            <button key={key} aria-pressed={key === dimension}
              onClick={() => { setDimension(key); setExpanded(""); }}>
              {key === "regions" ? t("Region", "地区") : t("Source", "来源")}
            </button>
          ))}
        </div>
      </div> : <span>{t("First-time downloads by region", "按地区查看首次下载")}</span>}
      <small>{report === "downloads" ? t("App Downloads · App Analytics", "App 下载 · App 分析")
        : t("Sales and Trends · Replay Analytics for source detail", "销售与趋势 · 重放分析报告可补充来源")}</small>
    </div>
    <div className="scroll-x commerce-table">
      <table className="data">
        <thead><tr>
          <th>{breakdownLabel}</th><th>{priorLabel}</th><th>{currentLabel}</th><th>{changeLabel}</th>
        </tr></thead>
        <tbody>
          <tr className="commerce-total">
            <td>{t("Total", "合计")}</td>
            <td>{before.covered ? fmt(before.count) : "—"}</td>
            <td>{now.covered ? fmt(now.count) : "—"}</td>
            <td><Change value={compare ? now.count - before.count : null} /></td>
          </tr>
          {rows.map(({ key, value, prior, change }) => (
            <Fragment key={key}>
              <tr>
                <td>
                  <button className="commerce-row" aria-expanded={key === expanded}
                    onClick={() => setExpanded(key === expanded ? "" : key)}>
                    <Icon name="chevron" size={14} />
                    {dimension === "regions" ? regionName(key) : sourceNames[key] ?? displayText(key)}
                  </button>
                </td>
                <td>{before.covered ? fmt(prior) : "—"}</td>
                <td>{now.covered ? fmt(value) : "—"}</td>
                <td>
                  <span className="commerce-value">
                    {compare && <span className="commerce-bar" aria-hidden="true">
                      <i className={change < 0 ? "negative" : ""} style={{ width: `${Math.abs(change) / peak * 100}%` }} />
                    </span>}
                    <Change value={compare ? change : null} />
                  </span>
                </td>
              </tr>
              {key === expanded && (
                <tr><td className="commerce-detail" colSpan={4}>
                  <DataTable open columns={[t("Prior date", "上期日期"), priorLabel, t("Date", "日期"), currentLabel, changeLabel]}
                    rows={current.map((date, index) => {
                      const old = dayValue(previous[index], key);
                      const next = dayValue(date, key);
                      return [previous[index], fmt(old), date, fmt(next), old == null || next == null ? "—" : fmt(next - old)];
                    })} />
                </td></tr>
              )}
            </Fragment>
          ))}
        </tbody>
      </table>
    </div>
  </section>;
}

export default function Acquisition() {
  const d = useMetrics();
  const [params, setParams] = useSearchParams();
  const activeTab: AcquisitionTab = params.get("tab") === "aso" ? "aso" : "overview";
  const setTab = (nextTab: AcquisitionTab) => {
    const next = new URLSearchParams(params);
    if (nextTab === "overview") next.delete("tab");
    else next.set("tab", nextTab);
    setParams(next, { replace: true });
  };

  const appKey = d.app.key ?? "";
  const q = appKey ? `?app=${encodeURIComponent(appKey)}` : "";
  const funnel = (d.funnel ?? []).map((row) => ({ ...row, stage: displayText(row.stage) }));
  const stageValue = (stage: string) => d.funnel?.find((row) => row.stage === stage)?.value ?? null;
  const impressions = stageValue("展示次数");
  const pageViews = stageValue("产品页浏览");
  const downloads = stageValue("首次下载");
  const conversionRate = downloads != null && impressions
    ? Number(((downloads / impressions) * 100).toFixed(1))
    : null;

  const disc = (d.discovery_daily ?? []).slice(-120);
  const territories = (d.territories ?? []).map(row => ({ ...row, name: regionLabel(row.name) }));
  const appNames: Record<string, string> = {
    微信: "WeChat", 豆包: "Doubao", 酷安: "Coolapk", "Via 浏览器": "Via Browser",
  };
  const referrers = (d.referrers ?? []).map(row => ({
    ...row, name: t(appNames[row.name] ?? row.name, row.name),
  }));
  const webPreviewDaily = (d.web_preview_daily ?? []).slice(-120);
  const webPreviewBrowsers = (d.web_preview_dims?.browser ?? []).map(row => ({
    ...row, name: displayText(row.name),
  }));
  const webPreviewDevices = (d.web_preview_dims?.device ?? []).map(row => ({
    ...row, name: displayText(row.name),
  }));
  const hasWebPreview = webPreviewDaily.length > 0 || webPreviewBrowsers.length > 0 || webPreviewDevices.length > 0;
  const installChannels = (d.install_channels ?? []).map(row => ({
    ...row, name: displayText(row.name),
  }));

  const aso = d.aso_ranks;
  const experiments = d.storefront_experiments;
  const campaigns = d.discovery_campaigns ?? [];
  const preorders = d.preorder_daily ?? [];
  const asoBadgeCount =
    (aso?.keywords_config?.length ?? 0) +
    (experiments?.custom_pages?.length ?? 0) +
    (experiments?.experiments?.length ?? 0) +
    (experiments?.app_events?.length ?? 0);

  const rate = (current?: number | null, previous?: number | null) =>
    current != null && previous ? `${((current / previous) * 100).toFixed(1)}%` : "—";

  const breakdownCards: ReactNode[] = [
    <Card
      key="territories"
      title={t("Downloads by region", "下载地区分布")}
      source="ios"
      info={t("First-time downloads across all available sales reports.", "销售报告口径，全部已入库的日期累计。")}
    >
      <BarsH items={territories} />
      <DataTable
        columns={[t("Region", "地区"), t("First-time downloads", "首次下载")]}
        rows={territories.map(row => [row.name, fmt(row.value)])}
      />
    </Card>,
  ];

  if (referrers.length > 0) {
    breakdownCards.push(
      <Card
        key="referrers"
        title={t("Referring apps", "引荐来源应用")}
        source="ios"
        info={t(
          "Apple identifies the referring app only for downloads through app links. Search and browse traffic are excluded.",
          "仅 App 引荐下载有来源 App 的标识，商店搜索和浏览流量不在此列。",
        )}
      >
        <BarsH
          items={referrers.slice(0, 10)}
          color="var(--series-2)"
          suffix={t("", " 次")}
        />
        <DataTable
          columns={[t("Referring app", "来源 App"), "Bundle ID", t("Downloads", "带来下载")]}
          rows={referrers.slice(0, 12).map((row) => [row.name, row.bundle, fmt(row.value)])}
        />
      </Card>,
    );
  }

  if (installChannels.length > 0) {
    breakdownCards.push(
      <Card
        key="channels"
        title={t("Install channels", "安装渠道")}
        source="ios"
        info={t(
          "Installs broken down by distribution channel (App Store, TestFlight, and others) from Platform App Installs.",
          "按分发渠道（App Store、TestFlight 等）拆分的安装量，来自 Platform App Installs 报表。",
        )}
      >
        <BarsH
          items={installChannels}
          color="var(--series-3)"
          suffix={t("", " 次")}
        />
        <DataTable
          columns={[t("Channel", "渠道"), t("Installs", "安装次数")]}
          rows={installChannels.map((row) => [row.name, fmt(row.value)])}
        />
      </Card>,
    );
  }

  return (
    <>
      <PlatformSubNav
        src="ios"
        label="App Store Connect · iOS"
        items={[
          { to: `/trends${q}`, label: t("Trends", "趋势") },
          { to: `/acquisition${q}`, label: t("Acquisition", "获客") },
        ]}
      />

      <div className="catalog-actions" style={{ marginBottom: "var(--gap)" }}>
        <CatalogLink app={d.app.key} provider="apple" dataset="apple.extended:apple_analytics_catalog">
          {t("Analytics report catalog", "Apple Analytics 报表目录")}
        </CatalogLink>
      </div>

      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: 10, marginBottom: "var(--gap)" }}>
        <PageTabs<AcquisitionTab>
          ariaLabel={t("Acquisition views", "获客视图")}
          value={activeTab}
          onChange={setTab}
          items={[
            { key: "overview", label: t("Traffic & sources", "获客与来源") },
            {
              key: "aso",
              label: t("ASO & experiments", "ASO 排名与商店实验"),
              badge: asoBadgeCount > 0 ? asoBadgeCount : undefined,
            },
          ]}
        />
      </div>

      {activeTab === "overview" ? (
        <>
          {d.acquisition?.days.length > 0 && <AcquisitionChange {...d.acquisition} />}

          <SectionHeading
            src="ios"
            title={t("Storefront funnel & discovery", "商店曝光与转化")}
            note={t("Fixed 90-day funnel & local Analytics history", "近 90 天漏斗与本地 Analytics 历史，独立于上方对比区间")}
          />

          <KpiRow
            tiles={[
              { label: t("Impressions", "展示次数"), value: impressions, note: t("App Store · 90 days", "近 90 天 · App Store 曝光") },
              { label: t("Product page views", "产品页浏览"), value: pageViews,
                note: t(`${rate(pageViews, impressions)} of impressions`, `展示的 ${rate(pageViews, impressions)}`) },
              { label: t("First-time downloads", "首次下载"), value: downloads,
                note: t(`${rate(downloads, pageViews)} of page views`, `浏览的 ${rate(downloads, pageViews)}`) },
              { label: t("Conversion rate", "转化率"), value: conversionRate, unit: "%",
                note: t("First downloads / impressions · 90d", "首次下载 ÷ 展示 · 近 90 天实测") },
            ]}
          />

          {(funnel.length > 0 || disc.length > 0) && (
            <div className="w-grid">
              {funnel.length > 0 && (
                <Card
                  className={disc.length > 0 ? "span-5" : "span-12"}
                  title={t("Conversion funnel · 90 days", "转化漏斗（近 90 天）")}
                  info={t("Percentages compare each stage with the one before it.", "相邻阶段的转化率标在括号里。")}
                >
                  <BarsH
                    items={funnel.map((f, i) => ({
                      name: i === 0 ? f.stage : `${f.stage} (${rate(f.value, funnel[i - 1]?.value)})`,
                      value: f.value,
                    }))}
                  />
                  <DataTable
                    columns={[t("Stage", "阶段"), t("Value", "数值"), t("From previous stage", "对上一阶段")]}
                    rows={funnel.map((f, i) => [f.stage, fmt(f.value), rate(f.value, funnel[i - 1]?.value)])}
                  />
                </Card>
              )}

              {disc.length > 0 && (
                <Card
                  className={funnel.length > 0 ? "span-7" : "span-12"}
                  title={t("Impressions and product page views", "曝光与产品页浏览走势")}
                  source="ios"
                  info={t(`App Store analytics · ${fmt(d.discovery_daily.length)} days on file.`,
                    `来自 App Store 分析报告，本地已存 ${fmt(d.discovery_daily.length)} 天。`)}
                >
                  <div className="legend">
                    <span className="item">
                      <span className="swatch" style={{ background: "var(--series-1)" }} />
                      {t("Impressions", "展示次数")}
                    </span>
                    <span className="item">
                      <span className="swatch" style={{ background: "var(--series-2)" }} />
                      {t("Product page views", "产品页浏览")}
                    </span>
                  </div>
                  <AreaChart
                    label={t("Impressions", "展示次数")}
                    points={disc.map((row) => ({ x: row.date.slice(5), y: row.impressions, label: row.date }))}
                    height={220}
                    overlay={{
                      label: t("Product page views", "产品页浏览"),
                      points: disc.map((row) => ({ x: row.date.slice(5), y: row.page_views, label: row.date })),
                    }}
                  />
                  <DataTable
                    columns={[t("Date", "日期"), t("Impressions", "展示"), t("Product page views", "产品页浏览"), t("View rate", "展示→浏览")]}
                    rows={disc
                      .slice()
                      .reverse()
                      .map((row) => [
                        row.date,
                        fmt(row.impressions),
                        fmt(row.page_views),
                        row.impressions ? `${((row.page_views / row.impressions) * 100).toFixed(1)}%` : "—",
                      ])}
                  />
                </Card>
              )}
            </div>
          )}

          {breakdownCards.length === 1 && breakdownCards[0]}
          {breakdownCards.length === 2 && <div className="grid2">{breakdownCards}</div>}
          {breakdownCards.length >= 3 && <div className="grid3">{breakdownCards}</div>}

          {hasWebPreview && (
            <Card
              title={t("Web preview engagement", "网页商店预览互动")}
              source="ios"
              info={t(
                "App Store web preview page views and taps from desktop or in-app mobile browsers (not included in native App Store discovery).",
                "桌面浏览器或微信等内嵌 WebView 访问网页版 App Store 产品页的浏览与点击互动，不含在商店 App 内曝光中。",
              )}
            >
              {webPreviewDaily.length > 0 && (
                <>
                  <div className="legend">
                    <span className="item">
                      <span className="swatch" style={{ background: "var(--series-1)" }} />
                      {t("Page views", "网页浏览")}
                    </span>
                    <span className="item">
                      <span className="swatch" style={{ background: "var(--series-2)" }} />
                      {t("Taps", "点击次数")}
                    </span>
                  </div>
                  <AreaChart
                    label={t("Page views", "网页浏览")}
                    points={webPreviewDaily.map((row) => ({
                      x: row.date.slice(5),
                      y: row.page_views,
                      label: row.date,
                    }))}
                    height={210}
                    overlay={{
                      label: t("Taps", "点击次数"),
                      points: webPreviewDaily.map((row) => ({
                        x: row.date.slice(5),
                        y: row.taps,
                        label: row.date,
                      })),
                    }}
                  />
                  <DataTable
                    columns={[t("Date", "日期"), t("Page views", "网页浏览"), t("Taps", "点击次数"), t("Tap rate", "点击率")]}
                    rows={webPreviewDaily
                      .slice()
                      .reverse()
                      .map((row) => [
                        row.date,
                        fmt(row.page_views),
                        fmt(row.taps),
                        row.page_views ? `${((row.taps / row.page_views) * 100).toFixed(1)}%` : "—",
                      ])}
                  />
                </>
              )}

              {(webPreviewBrowsers.length > 0 || webPreviewDevices.length > 0) && (
                <div
                  className={webPreviewBrowsers.length > 0 && webPreviewDevices.length > 0 ? "grid2" : undefined}
                  style={{ marginTop: webPreviewDaily.length > 0 ? 16 : 0, marginBottom: 0 }}
                >
                  {webPreviewBrowsers.length > 0 && (
                    <div>
                      <h4 className="sub">{t("By browser", "按浏览器")}</h4>
                      <BarsH items={webPreviewBrowsers.slice(0, 10)} suffix={t("", " 次")} />
                    </div>
                  )}
                  {webPreviewDevices.length > 0 && (
                    <div>
                      <h4 className="sub">{t("By device", "按设备")}</h4>
                      <BarsH items={webPreviewDevices.slice(0, 10)} color="var(--series-3)" suffix={t("", " 次")} />
                    </div>
                  )}
                </div>
              )}
            </Card>
          )}
        </>
      ) : (
        <AsoAndExperimentsTab
          appKey={appKey}
          aso={aso}
          experiments={experiments}
          campaigns={campaigns}
          preorders={preorders}
        />
      )}
    </>
  );
}
