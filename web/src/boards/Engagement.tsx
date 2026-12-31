import { CatalogLink } from "../components/DataCatalog";
import { useEffect, useState } from "react";
import { ApiError, get } from "../api";
import { t } from "../i18n";
import { AreaChart, BarsH, GranularityChart, regionLabel } from "../components/charts";
import { Skeleton } from "../components/Loading";
import { Card, DataTable, Drawer, KpiRow, PlatformSubNav } from "../components/ui";
import { fmt, useMetrics } from "../data";
import type { AppleDiagnosticSignature, DiagnosticLogEntry } from "../types";

interface DiagnosticLogsResponse {
  signature_id: string;
  sample?: boolean;
  logs: DiagnosticLogEntry[];
}

export default function Engagement() {
  const d = useMetrics();
  const appKey = d.app?.key ?? "";
  const q = appKey ? `?app=${encodeURIComponent(appKey)}` : "";
  const [periodTab, setPeriodTab] = useState<"weekly" | "monthly">("weekly");
  const [activeSig, setActiveSig] = useState<AppleDiagnosticSignature | null>(null);
  const [logsLoading, setLogsLoading] = useState(false);
  const [logsError, setLogsError] = useState<{ status?: number; message: string } | null>(null);
  const [logsResult, setLogsResult] = useState<DiagnosticLogsResponse | null>(null);

  useEffect(() => {
    setActiveSig(null);
    setLogsResult(null);
    setLogsError(null);
  }, [appKey]);

  useEffect(() => {
    const sigId = activeSig?.id?.trim();
    if (!sigId) {
      setLogsLoading(false);
      setLogsResult(null);
      setLogsError(null);
      return;
    }
    let cancelled = false;
    setLogsLoading(true);
    setLogsError(null);
    setLogsResult(null);
    get<DiagnosticLogsResponse>(
      `/api/releases/diagnostic-logs?app=${encodeURIComponent(appKey)}&signature_id=${encodeURIComponent(sigId)}`,
    )
      .then(res => {
        if (!cancelled) setLogsResult(res);
      })
      .catch(err => {
        if (cancelled) return;
        setLogsError({
          status: err instanceof ApiError ? err.status : undefined,
          message: err instanceof Error ? err.message : String(err),
        });
      })
      .finally(() => {
        if (!cancelled) setLogsLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [activeSig, appKey]);

  const e = d.engagement ?? {};
  const sessions = d.sessions_daily ?? [];
  const churn = d.install_delete_daily ?? [];
  const retention = d.retention ?? [];
  const crashesDaily = (d.crashes_daily ?? []).slice(-120);
  const crashesByVersion = Object.entries(d.crashes_by_version ?? {})
    .map(([name, value]) => ({ name, value }))
    .sort((a, b) => b.value - a.value);
  const territories = (e.by_territory ?? []).map((row) => ({ ...row, name: regionLabel(row.name) }));

  const wauSeries = e.wau_series?.length ? e.wau_series : (d.sessions_period?.weekly ?? []);
  const mauSeries = e.mau_series?.length ? e.mau_series : (d.sessions_period?.monthly ?? []);
  const hasPeriodActive = wauSeries.length >= 2 || mauSeries.length >= 2;
  const activePeriodMode: "weekly" | "monthly" =
    periodTab === "weekly" && wauSeries.length >= 2
      ? "weekly"
      : mauSeries.length >= 2
        ? "monthly"
        : "weekly";
  const periodSeries = activePeriodMode === "weekly" ? wauSeries : mauSeries;

  const diag = d.apple_diagnostics;
  const diagMetrics = diag?.metrics ?? [];
  const diagSignatures = diag?.signatures ?? [];
  const hasDiagData = diagMetrics.length > 0 || diagSignatures.length > 0;

  const optInNote = (
    <>
      {t(
        "Activity data covers devices that share analytics with Apple. Opt-in behavior may affect the sample.",
        "活跃数据仅覆盖同意向 Apple 分享分析数据的设备，结果可能存在抽样偏差。",
      )}
      {e.optin_rate_pct != null && t(` Opt-in rate · ${e.optin_rate_pct}%.`, ` 同意率 · ${e.optin_rate_pct}%。`)}
    </>
  );

  const hasSessions = sessions.length > 0;
  const hasChurn = churn.length > 0;
  const hasRetention = retention.length > 0;
  const maxRetCohorts = retention.reduce((acc, row) => Math.max(acc, row.cohorts ?? 0), 0);
  const maxRetDevices = retention.reduce((acc, row) => Math.max(acc, row.devices ?? 0), 0);
  const retentionCount = e.retention_cohorts || maxRetCohorts;

  const dauNote = e.dau_optin != null
    ? [
        t("90-day avg · Analytics", "90 天日均 · Analytics 实测"),
        e.optin_rate_pct != null ? t(`Opt-in ${e.optin_rate_pct}%`, `同意率 ${e.optin_rate_pct}%`) : null,
      ].filter(Boolean).join(" · ")
    : t("Waiting for Analytics sessions", "等待 Analytics 会话数据");

  const d7Note = e.retention_d14 != null
    ? [
        e.retention_cohorts ? t(`${e.retention_cohorts} cohorts`, `${e.retention_cohorts} 批 Cohort`) : null,
        `D14: ${e.retention_d14}%`,
      ].filter(Boolean).join(" · ")
    : e.retention_cohorts
      ? t(`${e.retention_cohorts} cohorts`, `${e.retention_cohorts} 批 Cohort 实测`)
      : t("Waiting for cohort data", "等待 Cohort 数据");

  const territoryCard = (span: string) => (
    <Card
      className={span}
      title={t("Active devices by territory (90d)", "活跃设备分布（近 90 天）")}
      source="ios"
      info={t("Daily average opt-in active devices over 90 days from App Sessions.", "近 90 天日均活跃设备（App Sessions 实测），按地区拆分。")}
    >
      <BarsH items={territories} suffix={t(" / day", " /天")} />
      <DataTable
        columns={[t("Territory", "地区"), t("Daily active devices", "日均活跃设备")]}
        rows={territories.map((row) => [row.name, fmt(row.value)])}
      />
    </Card>
  );

  const retentionCard = (span: string) => (
    <Card
      className={span}
      title={t("Cohort retention curve", "实时留存曲线")}
      source="ios"
      hint={retentionCount > 0
        ? t(
            `Computed from ${fmt(retentionCount)} live cohorts (up to ${fmt(maxRetDevices)} day-0 devices).`,
            `基于 ${fmt(retentionCount)} 批实测 Cohort 加权计算（单日最高覆盖 ${fmt(maxRetDevices)} 台 D0 设备）。`,
          )
        : undefined}
      info={t(
        "Weighted retention across mature daily cohorts (D1–D28) from App Sessions.",
        "基于 App Sessions 成熟下载日同期群实算的 D1–D28 加权留存率。",
      )}
    >
      <AreaChart
        points={retention.map((row) => ({
          x: `D${row.day}`,
          y: row.value,
          label: t(`Day ${row.day}`, `第 ${row.day} 天`),
        }))}
        yFmt={(v) => `${v}%`}
        height={210}
        emptyText={t("Waiting for mature cohort data.", "等待足够成熟的 Cohort 留存数据。")}
      />
      <DataTable
        columns={[t("Day", "天"), t("Retention", "留存率"), t("Cohorts", "Cohort 批数"), t("D0 devices", "D0 设备数")]}
        rows={retention.map((row) => [
          `D${row.day}`,
          `${row.value}%`,
          fmt(row.cohorts),
          fmt(row.devices),
        ])}
      />
    </Card>
  );

  return (
    <>
      <PlatformSubNav
        src="ios"
        label="App Store Connect · iOS"
        note={optInNote}
        items={[
          { to: `/engagement${q}`, label: t("Engagement", "活跃留存") },
          { to: `/cohort${q}`, label: t("Cohorts", "留存 Cohort") },
        ]}
      />

      <div className="catalog-actions" style={{ marginBottom: "var(--gap)" }}>
        <CatalogLink app={d.app.key} provider="apple" dataset="apple.extended:apple_performance_overviews">
          {t("App performance overview", "App Store 性能概况")}
        </CatalogLink>
      </div>

      <KpiRow
        dense
        tiles={[
          {
            label: t("DAU", "日活跃设备 DAU"),
            platform: "iOS",
            value: e.dau_optin ?? "—",
            source: e.dau_optin != null ? "api" : "pending",
            note: dauNote,
          },
          {
            label: t("WAU", "周活跃设备 WAU"),
            platform: "iOS",
            value: e.wau_optin ?? "—",
            source: e.wau_optin != null ? "api" : "pending",
            note: e.wau_period
              ? t(`Week of ${e.wau_period}`, `${e.wau_period} 起周`)
              : t("Waiting for weekly sessions report", "等待周粒度会话报表"),
          },
          {
            label: t("MAU", "月活跃设备 MAU"),
            platform: "iOS",
            value: e.mau_optin ?? "—",
            source: e.mau_optin != null ? "api" : "pending",
            note: e.mau_period
              ? t(`Month of ${e.mau_period.slice(0, 7)}`, `${e.mau_period.slice(0, 7)} 自然月`)
              : t("Waiting for monthly sessions report", "等待月粒度会话报表"),
          },
          {
            label: t("Stickiness DAU/MAU", "粘性 DAU/MAU"),
            platform: "iOS",
            value: e.stickiness_pct ?? "—",
            unit: e.stickiness_pct != null ? "%" : undefined,
            source: e.stickiness_pct != null ? "api" : "pending",
            note: e.stickiness_month
              ? t(`Same-month ${e.stickiness_month}`, `同月口径 · ${e.stickiness_month}`)
              : t("Needs full calendar month", "需完整同月数据"),
          },
          {
            label: t("Day 1 retention", "第 1 天留存"),
            platform: "iOS",
            value: e.retention_d1 ?? "—",
            unit: e.retention_d1 != null ? "%" : undefined,
            source: e.retention_d1 != null ? "api" : "pending",
            note: e.retention_cohorts
              ? t(`${e.retention_cohorts} cohorts`, `${e.retention_cohorts} 批 Cohort 实测`)
              : t("Waiting for cohort data", "等待 Cohort 数据"),
          },
          {
            label: t("Day 7 retention", "第 7 天留存"),
            platform: "iOS",
            value: e.retention_d7 ?? "—",
            unit: e.retention_d7 != null ? "%" : undefined,
            source: e.retention_d7 != null ? "api" : "pending",
            note: d7Note,
          },
        ]}
      />

      {(hasSessions || hasChurn) && (
        <div className="w-grid">
          {hasSessions && (
            <Card
              className={hasChurn ? "span-6" : "span-12"}
              title={t("App sessions", "App 会话")}
              source="ios"
              info={t("Session counts from App Store Connect Analytics.", "来自 App Store Connect Analytics 的会话次数。")}
            >
              <GranularityChart
                daily={sessions.map((row) => ({ date: row.date, value: row.sessions }))}
                weekly={d.sessions_weekly ?? []}
                monthly={d.sessions_monthly ?? []}
                height={220}
                unit={t(" (sessions)", "（会话）")}
              />
            </Card>
          )}

          {hasChurn && (
            <Card
              className={hasSessions ? "span-6" : "span-12"}
              title={t("Installs and deletions", "安装与卸载")}
              source="ios"
              info={t("Net change is installs minus deletions.", "净增等于安装次数减去删除次数。")}
            >
              <div className="legend">
                <span className="item">
                  <span className="swatch" style={{ background: "var(--series-1)" }} />
                  {t("Installs", "安装")}
                </span>
                <span className="item">
                  <span className="swatch" style={{ background: "var(--series-2)" }} />
                  {t("Deletions", "删除")}
                </span>
              </div>
              <AreaChart
                label={t("Installs", "安装")}
                points={churn.map((row) => ({ x: row.date.slice(5), y: row.install, label: row.date }))}
                height={200}
                overlay={{
                  label: t("Deletions", "删除"),
                  points: churn.map((row) => ({ x: row.date.slice(5), y: row.delete, label: row.date })),
                }}
              />
              <DataTable
                columns={[t("Date", "日期"), t("Installs", "安装"), t("Deletions", "删除"), t("Net change", "净增")]}
                rows={churn
                  .slice()
                  .reverse()
                  .map((row) => [row.date, fmt(row.install), fmt(row.delete), fmt(row.install - row.delete)])}
              />
            </Card>
          )}
        </div>
      )}

      {hasPeriodActive ? (
        <>
          <div className="w-grid">
            <Card
              className="span-7"
              title={t("Weekly & monthly active devices", "周活与月活设备趋势（WAU / MAU）")}
              source="ios"
              info={t(
                "Unique opt-in devices from Apple's weekly and monthly App Sessions reports.",
                "来自 Apple 周粒度与月粒度 App Sessions 报表的去重活跃设备数（opt-in 口径）。",
              )}
            >
              <div className="seg">
                <button
                  type="button"
                  className={activePeriodMode === "weekly" ? "on" : ""}
                  disabled={wauSeries.length < 2}
                  title={wauSeries.length < 2 ? t("Requires at least two weekly reports.", "至少需要 2 周数据") : ""}
                  onClick={() => setPeriodTab("weekly")}
                >
                  {t("Weekly (WAU)", "按周 (WAU)")}
                </button>
                <button
                  type="button"
                  className={activePeriodMode === "monthly" ? "on" : ""}
                  disabled={mauSeries.length < 2}
                  title={mauSeries.length < 2 ? t("Requires at least two monthly reports.", "至少需要 2 个月数据") : ""}
                  onClick={() => setPeriodTab("monthly")}
                >
                  {t("Monthly (MAU)", "按月 (MAU)")}
                </button>
              </div>
              <AreaChart
                points={periodSeries.map((row) => ({
                  x: activePeriodMode === "weekly" ? row.period_start.slice(5) : row.period_start.slice(0, 7),
                  y: row.unique_devices,
                  label: row.period_start,
                }))}
                height={210}
                zeroBased={false}
              />
              <DataTable
                columns={[t("Period start", "周期起始"), t("Unique devices", "活跃设备"), t("Sessions", "会话次数")]}
                rows={periodSeries
                  .slice()
                  .reverse()
                  .map((row) => [row.period_start, fmt(row.unique_devices), fmt(row.sessions)])}
              />
            </Card>
            {territoryCard("span-5")}
          </div>

          {hasRetention && (
            <div className="w-grid">
              {retentionCard("span-12")}
            </div>
          )}
        </>
      ) : (
        <div className="w-grid">
          {territoryCard(hasRetention ? "span-5" : "span-12")}
          {hasRetention && retentionCard("span-7")}
        </div>
      )}

      <div className="w-grid">
        <Card
          className="span-7"
          title={t("Daily crashes", "每日崩溃趋势")}
          source="ios"
          info={t("Daily opt-in crash counts from App Store Connect Analytics.", "来自 App Store Connect Analytics 的每日崩溃次数（opt-in 口径）。")}
        >
          <AreaChart
            points={crashesDaily.map((row) => ({
              x: row.date.slice(5),
              y: row.crashes,
              label: row.date,
            }))}
            color="var(--series-2)"
            height={210}
            emptyText={t("Waiting for App Crashes daily reports.", "等待 App Crashes 日报数据。")}
          />
          <DataTable
            columns={[t("Date", "日期"), t("Crashes", "崩溃次数")]}
            rows={crashesDaily
              .slice()
              .reverse()
              .map((row) => [row.date, fmt(row.crashes)])}
          />
        </Card>

        <Card
          className="span-5"
          title={t("Crashes by version (90d)", "崩溃次数 — 按版本（近 90 天）")}
          source="ios"
          info={t("Opt-in crash totals over the last 90 days by app version.", "近 90 天各版本累计崩溃次数（opt-in 抽样）。")}
        >
          <BarsH items={crashesByVersion} color="var(--series-2)" suffix={t("", " 次")} />
          <DataTable
            columns={[t("Version", "版本"), t("Crashes (90d)", "近 90 天崩溃")]}
            rows={crashesByVersion.map((row) => [row.name, fmt(row.value)])}
          />
        </Card>
      </div>

      {diag?.permission_denied ? (
        <div className="alert info" style={{ marginBottom: "var(--gap)" }}>
          <span className="ico">ℹ️</span>
          <span className="txt">
            <b>{t("Apple Performance & Diagnostics requires higher API role", "Apple 性能与诊断需要更高权限的 API 密钥")}</b>{" "}
            {t(
              "· Power & Performance metrics and diagnostic signatures require the App Manager or Admin role on your App Store Connect API key.",
              "· 拉取性能/功耗指标与诊断签名需要在 App Store Connect 中为 API 密钥授予「App 管理（App Manager）」或「管理（Admin）」角色。",
            )}
          </span>
        </div>
      ) : hasDiagData ? (
        <div className="w-grid">
          {diagMetrics.length > 0 && (
            <Card
              className={diagSignatures.length > 0 ? "span-6" : "span-12"}
              title={t("Apple performance & power metrics", "Apple 性能与功耗指标")}
              source="ios"
              info={t(
                "Xcode Power and Performance metrics (launch time, hangs, memory, battery, disk writes) from App Store Connect.",
                "来自 App Store Connect 的 Xcode 性能与功耗汇总指标（启动耗时、卡顿、内存、耗电与磁盘写入等）。",
              )}
            >
              <DataTable
                open
                columns={[
                  t("Category", "类别"),
                  t("Metric", "指标"),
                  t("Version", "版本"),
                  t("Value", "数值"),
                  t("Percentile", "分位"),
                ]}
                rows={diagMetrics.map((row) => [
                  row.category,
                  row.metric,
                  row.version ?? "—",
                  row.value != null ? `${fmt(row.value)}${row.unit ? ` ${row.unit}` : ""}` : "—",
                  row.percentile ?? "—",
                ])}
              />
            </Card>
          )}

          {diagSignatures.length > 0 && (
            <Card
              className={diagMetrics.length > 0 ? "span-6" : "span-12"}
              title={t("Diagnostic signatures", "诊断签名")}
              source="ios"
              info={t(
                "Top crash, hang, and disk write diagnostic signatures for recent live App Store versions. Click View stack to inspect on-demand call stack logs.",
                "近期线上版本的主要崩溃、卡顿与磁盘写入诊断签名及权重。点击「查看堆栈」可按需拉取调用栈日志。",
              )}
            >
              <div className="scroll-x">
                <table className="data">
                  <thead>
                    <tr>
                      <th>{t("Type", "类型")}</th>
                      <th>{t("Version", "版本")}</th>
                      <th style={{ textAlign: "left" }}>{t("Signature", "签名")}</th>
                      <th>{t("Weight", "权重")}</th>
                      <th>{t("Stack", "堆栈")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {diagSignatures.map((row, idx) => (
                      <tr key={row.id ?? `${row.type ?? ""}-${row.version ?? ""}-${row.signature}-${idx}`}>
                        <td>{row.type ?? "—"}</td>
                        <td>{row.version ?? "—"}</td>
                        <td
                          style={{
                            textAlign: "left",
                            fontFamily: "ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace",
                            fontSize: 12,
                            overflowWrap: "anywhere",
                          }}
                        >
                          {row.signature}
                        </td>
                        <td>{row.weight != null ? `${row.weight}%` : "—"}</td>
                        <td>
                          {row.id ? (
                            <button
                              type="button"
                              className="btn"
                              style={{ padding: "4px 10px", fontSize: 12, whiteSpace: "nowrap" }}
                              onClick={() => setActiveSig(row)}
                            >
                              {t("View stack", "查看堆栈")}
                            </button>
                          ) : (
                            <span style={{ color: "var(--ink-3)" }}>—</span>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
          )}
        </div>
      ) : (
        <p className="foot-note">
          {t(
            "Apple Performance & Diagnostics: no Xcode power/performance metrics or diagnostic signatures collected yet.",
            "Apple 性能与诊断：暂未采集到 Xcode 性能功耗指标或诊断签名数据。",
          )}
        </p>
      )}

      <Drawer
        open={Boolean(activeSig)}
        title={t("Diagnostic stack trace", "诊断调用堆栈")}
        onClose={() => setActiveSig(null)}
      >
        {activeSig && (
          <div style={{ display: "grid", gap: 16 }}>
            <div
              style={{
                padding: "12px 14px",
                borderRadius: 12,
                background: "var(--surface-sunk)",
                border: "1px solid var(--rule)",
                display: "grid",
                gap: 8,
              }}
            >
              <div style={{ display: "flex", flexWrap: "wrap", gap: 6, alignItems: "center" }}>
                {activeSig.type && <span className="src-chip ios">{activeSig.type}</span>}
                {activeSig.version && (
                  <span className="badge" style={{ padding: "1px 8px" }}>
                    v{activeSig.version}
                  </span>
                )}
                {activeSig.weight != null && (
                  <span className="badge" style={{ padding: "1px 8px" }}>
                    {t("Weight", "权重")} {activeSig.weight}%
                  </span>
                )}
                {logsResult?.sample === true && (
                  <span className="badge waiting" style={{ padding: "1px 8px" }}>
                    <span className="dot" />
                    {t("Sample log", "示例堆栈")}
                  </span>
                )}
              </div>
              <div
                style={{
                  fontFamily: "ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace",
                  fontSize: 12.5,
                  fontWeight: 600,
                  color: "var(--ink)",
                  overflowWrap: "anywhere",
                }}
              >
                {activeSig.signature}
              </div>
            </div>

            {logsLoading && (
              <div style={{ display: "grid", gap: 10 }}>
                <div style={{ display: "flex", gap: 8 }}>
                  <Skeleton width={92} height={22} radius={99} />
                  <Skeleton width={76} height={22} radius={99} />
                  <Skeleton width={88} height={22} radius={99} />
                </div>
                <Skeleton width="100%" height={140} radius={10} />
                <Skeleton width="100%" height={110} radius={10} />
              </div>
            )}

            {logsError && (
              <div className={`alert ${logsError.status === 403 ? "info" : "critical"}`}>
                <span className="ico">{logsError.status === 403 ? "🔒" : "⚠️"}</span>
                <span className="txt">
                  <b>
                    {logsError.status === 403
                      ? t("App Store Connect permission required", "需要 App Store Connect 诊断日志权限")
                      : t("Failed to fetch diagnostic logs", "拉取诊断堆栈失败")}
                  </b>
                  {" · "}
                  {logsError.message}
                </span>
              </div>
            )}

            {!logsLoading && !logsError && logsResult && (
              logsResult.logs.length === 0 ? (
                <p className="empty">
                  {t(
                    "No diagnostic stack logs returned by App Store Connect for this signature.",
                    "App Store Connect 暂未返回该签名的堆栈日志。",
                  )}
                </p>
              ) : (
                <div style={{ display: "grid", gap: 14 }}>
                  {logsResult.logs.map((entry, idx) => (
                    <div
                      key={`${entry.version}-${entry.build}-${entry.device}-${idx}`}
                      style={{
                        border: "1px solid var(--rule)",
                        borderRadius: 12,
                        padding: "12px 14px",
                        display: "grid",
                        gap: 10,
                        background: "var(--surface)",
                      }}
                    >
                      <div style={{ display: "flex", flexWrap: "wrap", gap: 6, alignItems: "center" }}>
                        {(entry.version || entry.build) && (
                          <span className="badge" style={{ padding: "2px 8px" }}>
                            {entry.version || "—"}
                            {entry.build ? ` (${entry.build})` : ""}
                          </span>
                        )}
                        {entry.os_version && (
                          <span className="badge" style={{ padding: "2px 8px" }}>
                            {entry.os_version}
                          </span>
                        )}
                        {entry.device && (
                          <span className="badge" style={{ padding: "2px 8px" }}>
                            {entry.device}
                          </span>
                        )}
                        {entry.termination_reason && (
                          <span
                            style={{
                              fontSize: 11.5,
                              fontWeight: 560,
                              padding: "2px 8px",
                              borderRadius: 6,
                              color: "var(--critical)",
                              background: "color-mix(in oklab, var(--critical) 11%, transparent)",
                              overflowWrap: "anywhere",
                            }}
                          >
                            {entry.termination_reason}
                          </span>
                        )}
                      </div>
                      <pre
                        style={{
                          margin: 0,
                          padding: "10px 12px",
                          borderRadius: 9,
                          background: "var(--surface-sunk)",
                          border: "1px solid var(--rule)",
                          fontFamily: "ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace",
                          fontSize: 12,
                          lineHeight: 1.6,
                          color: "var(--ink)",
                          overflowX: "auto",
                          whiteSpace: "pre",
                        }}
                      >
                        {entry.frames.length > 0
                          ? entry.frames.join("\n")
                          : t("(No stack frames available)", "（无可用堆栈帧）")}
                      </pre>
                    </div>
                  ))}
                </div>
              )
            )}
          </div>
        )}
      </Drawer>
    </>
  );
}
