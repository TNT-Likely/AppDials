/**
 * 周报 / 月报页。同一个组件跑两种模式：
 *   管理模式（登录后）——选择应用、周期并管理分享快照；
 *   分享模式（消息链接带 rt 访问令牌）——免登录只读，且只解锁这一期。
 * 环比沿用后端的指标口径和覆盖检查。
 */

import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { get } from "../api";
import { Select } from "../components/controls";
import { DetailSkeleton, StaleOverlay } from "../components/Loading";
import SharePanel from "./SharePanel";
import { fmt } from "../data";
import { LanguageSwitch, SourceLink, locale, t } from "../i18n";
import { Sparkline } from "../components/charts";
import { ComparisonBars, ComparisonChart, type Sample } from "../components/ComparisonChart";

export interface ShareParams {
  cadence: string;
  period: string;
  app: string;
  rt: string;
}

interface ReportRow {
  label: string;
  value: number | null;
  prev: number | null;
  unit: string;
  delta_pct: number | null;
  delta_abs: number | null;
  note?: string;
  coverage: string;
}

interface ReportSection {
  key: string;
  title: string;
  source: string;
  note: string;
  rows: ReportRow[];
}

interface TrendItem {
  key: string;
  label: string;
  series: { period: string; value: number | null }[];
}

interface Insight {
  level: "warn" | "good" | "info";
  text: string;
}

export interface Report {
  app: string;
  app_name: string;
  cadence: string;
  period: string;
  range: { start: string; end: string };
  prev_period: string;
  generated_at: string;
  sections: ReportSection[];
  trends: TrendItem[];
  daily?: { source: "ios" | "play"; current: Sample[]; previous: Sample[] };
  insights: Insight[];
  share_fields?: { key: string; title: string; selected: boolean; trends: boolean }[];
}

interface PeriodOpt {
  key: string;
  start: string;
  end: string;
}

const INSIGHT_CLASS: Record<string, string> = { warn: "", good: "good", info: "info" };
const reportLang = t("en", "zh");
const cadenceNames = { weekly: t("Weekly", "周报"), monthly: t("Monthly", "月报") };

function DeltaChip({ row }: { row: ReportRow }) {
  const v = row.delta_pct ?? row.delta_abs;
  if (v == null) return <span className="rt-nodelta">—</span>;
  if (v === 0) return <span className="delta">{t("Flat", "持平")}</span>;
  const up = v > 0;
  // 百分比指标的绝对差单位是 pp（百分点）——写成裸数字会和百分比变化混淆
  const suffix = row.unit === "%" ? "pp" : "";
  const text = row.delta_pct != null
    ? `${up ? "↑" : "↓"}${Math.abs(row.delta_pct)}%`
    : `${up ? "+" : ""}${fmt(row.delta_abs)}${suffix}`;
  return <span className={`delta ${up ? "up" : "down"}`}>{text}</span>;
}

function SectionCard({ sec }: { sec: ReportSection }) {
  return (
    <section className="card">
      <h2>{sec.title}</h2>
      {sec.note && <p className="hint">{sec.note}</p>}
      {sec.rows.length ? (
        <div className="scroll-x">
          <table className="data report-table">
            <thead>
              <tr>
                <th>{t("Metric", "指标")}</th>
                <th>{t("Current", "本期")}</th>
                <th>{t("Previous", "上期")}</th>
                <th className="bar-cell">{t("Compare", "对比")}</th>
                <th>{t("Change", "环比")}</th>
              </tr>
            </thead>
            <tbody>
              {sec.rows.map((r) => (
                <tr key={r.label}>
                  <td>
                    {r.label}
                    {r.note && <span className="rt-note">{r.note}</span>}
                  </td>
                  <td>
                    {r.value == null ? "—" : `${fmt(r.value)}${r.unit}`}
                    {r.coverage && (
                      <span className="rt-cov" title={t("Some days are missing from this comparison.", "该指标对比区间数据待补齐")}>
                        {r.coverage}
                      </span>
                    )}
                  </td>
                  <td className="rt-prev">{r.prev == null ? "—" : `${fmt(r.prev)}${r.unit}`}</td>
                  <td className="bar-cell">{!r.coverage && <ComparisonBars current={r.value} previous={r.prev} />}</td>
                  <td><DeltaChip row={r} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <p className="empty">{t("No data from this source for this period.", "该数据源暂无本期数据。")}</p>
      )}
    </section>
  );
}

function ReportInsights({ insights, inCard = false }: { insights: Insight[]; inCard?: boolean }) {
  if (!insights.length) return null;
  const list = (
    <div className="alerts report-insights" style={inCard ? { marginBottom: 0 } : undefined}>
      {insights.map((ins, i) => (
        <div key={i} className={`alert ${INSIGHT_CLASS[ins.level] ?? "info"}`}>
          <span className="txt">{ins.text}</span>
        </div>
      ))}
    </div>
  );
  if (!inCard) return list;
  return (
    <section className="card">
      <h2>{t("Key takeaways", "本期要点")}</h2>
      {list}
    </section>
  );
}

function ReportHighlights({ report }: { report: Report }) {
  const series = report.daily;
  if (!series) {
    return <ReportInsights insights={report.insights} />;
  }
  const { current, previous, source } = series;
  const ios = source === "ios";
  const section = report.sections.find(s => s.source === source);
  const coverage = (rows: Sample[]) => `${rows.filter(row => row.value != null).length}/${rows.length} ${t("days", "天")}`;
  const note = [
    ios ? t("Sales reports", "销售报告") : t("Play reports · Equal periods", "Play 批量报告 · 等长窗口"),
    `${t("Current", "本期")} ${coverage(current)}`,
    `${t("Previous", "上期")} ${coverage(previous)}`,
  ].join(" · ");
  const rows = section?.rows.slice(0, 3) ?? [];
  const chart = (
    <ComparisonChart
      title={ios ? t("App Store · First-time downloads", "App Store · 首次下载") : t("Google Play · Installs", "Google Play · 安装")}
      current={current} previous={previous} note={note} />
  );
  return <>
    {!!rows.length && <div className="stat-row">
      {rows.map(row => (
        <section className="card" key={row.label}>
          <span>{ios ? "iOS" : "Play"} {row.label}</span>
          <div><strong>{row.value === null ? "—" : fmt(row.value) + row.unit}</strong>
            {!row.coverage && <DeltaChip row={row} />}
          </div>
          {row.coverage && <small>{row.coverage}</small>}
        </section>
      ))}
    </div>}
    {report.insights.length > 0 ? (
      <div className="w-grid">
        <div className="span-8 w-stack">{chart}</div>
        <div className="span-4 w-stack">
          <ReportInsights insights={report.insights} inCard />
        </div>
      </div>
    ) : chart}
  </>;
}

// A revoked link should not end the administrator's session. Keep the bearer
// token in the hash and request header so access logs do not record it.
async function readShare(path: string, token: string): Promise<Report> {
  const response = await fetch(path, { credentials: "omit", headers: { "X-Report-Token": token } });
  if (response.status === 401 || response.status === 400) {
    throw new Error(t("This link is invalid, revoked or expired. Ask the administrator for a new link.",
      "分享链接无效、已撤销或已过期，请联系管理员获取新链接。"));
  }
  if (!response.ok) throw new Error(t("Could not load this report.", "报告加载失败。"));
  return response.json();
}

function ReportContents({ report, isShare }: { report: Report; isShare: boolean }) {
  const weekly = report.cadence === "weekly";
  const cadenceLabel = weekly ? t("Weekly report", "周报") : t("Monthly report", "月报");
  const trendCount = report.trends[0]?.series.length ?? 0;
  return (
    <>
      <header className="report-head">
        <h2>{report.app_name} · {cadenceLabel} {report.period}</h2>
        <span className="rh-range">{report.range.start} – {report.range.end}</span>
        <span className="rh-meta">{t("Compared with", "对比")} {report.prev_period}</span>
      </header>

      <ReportHighlights report={report} />

      <div className="report-sections" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(min(420px, 100%), 1fr))" }}>
        {report.sections.map((s) => <SectionCard key={s.title} sec={s} />)}
      </div>

      {report.trends.length > 0 && <section className="card">
        <h2>{trendCount
          ? t(`Trends · Last ${trendCount} ${weekly ? "weeks" : "months"}`, `趋势 · 近 ${trendCount} ${weekly ? "周" : "个月"}`)
          : t("Trends", "趋势")}</h2>
        <div className="trend-grid">
          {report.trends.map((trend) => {
            const values = trend.series.map((p) => p.value);
            const hasData = values.some((v) => v !== null);
            return (
              <div className="trend-cell" key={trend.key}>
                <span className="tc-label">{trend.label}</span>
                <span className="tc-value">{fmt(values[values.length - 1])}</span>
                {hasData
                  ? <Sparkline values={values} />
                  : <span className="tc-none">{t("No data", "暂无数据")}</span>}
                <span className="tc-range">
                  {trend.series.length > 0 && <>{trend.series[0].period} → {trend.series[trend.series.length - 1].period}</>}
                </span>
              </div>
            );
          })}
        </div>
      </section>}

      <p className="report-foot">
        {t("Generated", "生成于")} {new Date(report.generated_at).toLocaleString(locale)}
        {isShare && t(" · This link opens only this report.", " · 此链接仅可查看这一期报告")}
      </p>
    </>
  );
}

export default function ReportsPage({ share, selectedApp, revision }: {
  share?: ShareParams; selectedApp?: string; revision?: string | null;
}) {
  const [params, setParams] = useSearchParams();
  const isShare = !!share;

  const [cadence, setCadence] = useState(share?.cadence ?? params.get("cadence") ?? "weekly");
  const [period, setPeriod] = useState<string | null>(share?.period ?? params.get("period") ?? null);
  const appKey = share?.app ?? selectedApp;
  const [periods, setPeriods] = useState<PeriodOpt[]>([]);
  const [loadingPeriods, setLoadingPeriods] = useState(!isShare);
  const [loaded, setLoaded] = useState<{ key: string; report: Report } | null>(null);
  const [failedKey, setFailedKey] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [sharing, setSharing] = useState(false);

  const targetKey = period && appKey ? `${cadence}/${period}/${appKey}/${revision ?? ""}` : null;
  const report = loaded?.report ?? null;
  const isFetching = (!isShare && loadingPeriods) || (!!targetKey && loaded?.key !== targetKey && failedKey !== targetKey);

  // 管理模式：周期列表随 cadence 变化；当前选中不在列表里就跳到最新一期
  useEffect(() => {
    if (isShare) return;
    let current = true;
    setLoadingPeriods(true);
    get<PeriodOpt[]>(`/api/reports/periods?cadence=${encodeURIComponent(cadence)}&lang=${reportLang}`).then((rows) => {
      if (!current) return;
      setPeriods(rows);
      setPeriod((cur) => (cur && rows.some((p) => p.key === cur) ? cur : rows[0]?.key ?? null));
      setLoadingPeriods(false);
    }, (e: Error) => {
      if (current) {
        setError(e.message);
        setLoadingPeriods(false);
      }
    });
    return () => { current = false; };
  }, [isShare, cadence]);

  // 取报告（两种模式共用；分享模式带 rt）；切换周期或频率时保留上一份报告，避免整页闪白
  useEffect(() => {
    let active = true;
    if (!period || !appKey || !targetKey) {
      if (isShare) setError(t("This report link is incomplete.", "分享链接缺少应用或报告周期。"));
      return;
    }
    setError(null);
    setFailedKey(null);
    const query = new URLSearchParams({ app: appKey, lang: reportLang });
    const path = `/api/reports/${encodeURIComponent(cadence)}/${encodeURIComponent(period)}?${query}`;
    const request = share ? readShare(path, share.rt) : get<Report>(`${path}&legacy=false`);
    request.then(
      data => { if (active) setLoaded({ key: targetKey, report: data }); },
      (e: Error) => {
        if (active) {
          setError(e.message);
          setFailedKey(targetKey);
        }
      },
    );
    return () => { active = false; };
  }, [cadence, period, appKey, targetKey, isShare, share, revision]);

  // 管理模式：把当前选择写回 URL，随手复制地址栏也是可分享的深链（不含 rt）
  useEffect(() => {
    if (isShare || !period || !appKey) return;
    const q = new URLSearchParams({ cadence, period, app: appKey });
    if (params.toString() !== q.toString()) setParams(q, { replace: true });
  }, [isShare, cadence, period, appKey, params, setParams]);

  const weekly = cadence === "weekly";
  return (
    <div className="report-page">
      {!isShare && (
        <div className="card report-controls">
          <span className="rc-seg">
            {(["weekly", "monthly"] as const).map((c) => (
              <button
                key={c}
                className={cadence === c ? "active" : ""}
                aria-pressed={cadence === c}
                onClick={() => {
                  if (c !== cadence) {
                    setCadence(c);
                    setPeriods([]);
                    setPeriod(null);
                    setLoadingPeriods(true);
                  }
                }}
              >
                {cadenceNames[c]}
              </button>
            ))}
          </span>
          <Select aria-label={t("Report period", "报告周期")} value={period ?? ""} onChange={setPeriod}
            disabled={loadingPeriods || !periods.length}
            options={periods.map(p => ({
              value: p.key, label: weekly ? `${p.key} · ${p.start.slice(5)} – ${p.end.slice(5)}` : p.key,
            }))} />
          <button className="btn report-share-toggle" onClick={() => setSharing(!sharing)}
            aria-expanded={sharing} disabled={!report}>
            {sharing ? t("Back to report", "返回报告") : t("Share report", "分享报告")}
          </button>
        </div>
      )}

      {error && (
        <div className="alerts">
          <div role="alert" className="alert critical"><span className="txt">{error}</span></div>
        </div>
      )}

      {!error && !report && (isFetching
        ? <DetailSkeleton />
        : <p className="empty">{t("No reports available yet.", "暂无可用报告。")}</p>)}

      {report && (
        <StaleOverlay loading={isFetching}>
          {sharing && !isShare
            ? <SharePanel key={`${report.app}/${report.cadence}/${report.period}`} report={report}
                preview={data => <ReportContents report={data} isShare />} />
            : <ReportContents report={report} isShare={isShare} />}
        </StaleOverlay>
      )}
    </div>
  );
}

/** 分享模式的独立外壳：未登录、URL 带 rt token 时由 Gate 直接渲染。 */
export function PublicReportShell({ share }: { share: ShareParams }) {
  return (
    <div className="wrap">
      <header className="top">
        <h1>AppDials</h1>
        <span style={{ flex: 1 }} />
        <LanguageSwitch />
        <a
          className="theme-toggle"
          href="#/overview"
          onClick={() => setTimeout(() => window.location.reload(), 0)}
        >
          {t("Admin sign in", "管理员登录")}
        </a>
      </header>
      <ReportsPage share={share} />
      <footer className="foot">AppDials v{__APP_VERSION__} · <SourceLink /></footer>
    </div>
  );
}
