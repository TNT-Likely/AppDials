import { AppInsights } from "../insights/Insights";
import { t, displayText } from "../i18n";
import { useContext } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { AppsContext, fmt, useMetrics } from "../data";
import { OverviewPanels } from "../components/OverviewPanels";
import { FeedbackList } from "./Releases";
import { AreaChart } from "../components/charts";
import { Alerts, Card, DataTable, KpiRow, SectionHeading } from "../components/ui";
import type { SourceKey } from "../components/ui";

// 总览按数据源分区，不再把三个来源的 KPI 混在一个网格里
const SECTIONS: { key: string; src: SourceKey; title: string; note: string }[] = [
  { key: "iOS", src: "ios", title: "App Store (iOS)", note: t("App Store Connect API", "App Store Connect 官方 API") },
  { key: "Android", src: "play", title: "Google Play (Android)", note: t("Bulk reports and public store listing", "GCS 批量报告（全量、非抽样）· 商店公开页") },
  { key: "GitHub", src: "github", title: t("GitHub", "GitHub（开源社区 · 安卓直装渠道）"), note: "GitHub API" },
];

const windows = [7, 30, 90];

function useOverviewDays() {
  const [params, setParams] = useSearchParams();
  const days = Number(params.get("days"));
  return {
    days: windows.includes(days) ? days : 30,
    choose: (value: number) => {
      const next = new URLSearchParams(params);
      next.set("days", String(value));
      setParams(next, { replace: true });
    },
  };
}

export function OverviewPeriod() {
  const { days, choose } = useOverviewDays();
  return (
    <div className="period-picker" role="group" aria-label={t("Date range", "选择周期")}>
      {windows.map(value => (
        <button key={value} aria-pressed={value === days} onClick={() => choose(value)}>{value}{t("D", " 天")}</button>
      ))}
    </div>
  );
}

export default function Overview() {
  const { days } = useOverviewDays();
  const d = useMetrics();
  const daily = d.daily_downloads ?? [];
  const tiles = d.kpi ?? [];
  const apps = useContext(AppsContext);
  const summary = d.summary;
  const query = new URLSearchParams({ app: d.app.key ?? "" });
  const metrics = [
    [t("iOS downloads", "iOS 下载"), summary.downloads, "/trends"],
    [t("iOS daily active", "iOS 日均活跃"), summary.active, "/engagement"],
    [t("iOS avg. rating", "iOS 日均评分"), summary.ios_rating_week, "/reputation"],
    [t("Play avg. rating", "Play 日均评分"), summary.play_rating_week, "/play-ratings"],
    [t("Play installs", "Play 安装"), summary.installs, "/play-installs"],
    [t("Play daily active", "Play 日均活跃"), summary.play_active, "/play-installs"],
    [t("Play crashes", "Play 崩溃"), summary.crashes, "/play-stability"],
  ] as const;

  // 发版标注：只标落在当前窗口里的；同一天多个版本记录只留一个，免得挤成一片
  const windowed = daily.slice(-90);
  const inWindow = new Set(windowed.map((p) => p.date));
  const seenDates = new Set<string>();
  // 只标 x.y.0 功能版本——90 天里有几十个补丁版，全标会糊成一面墙
  const releaseMarkers = (d.releases ?? [])
    .filter((r) => {
      if (!/\.0$/.test(r.version)) return false;
      if (!inWindow.has(r.date) || seenDates.has(r.date)) return false;
      seenDates.add(r.date);
      return true;
    })
    .map((r) => ({ at: r.date, text: r.version }));

  return (
    <>
      <AppInsights data={d} days={days} query={query.toString()} />
      <OverviewPanels data={d} days={days} query={query.toString()} />
      <Alerts />
      {summary.late.length > 0 && (
        <Link className="alert critical late-notice" to={`/health?${query}`} title={summary.late.map(displayText).join(t(", ", "、"))}>
          <span>{summary.late.length} {t(summary.late.length === 1 ? "delayed data feed" : "delayed data feeds", "项数据更新延迟")}</span>
          <span>{t("View data health →", "查看数据健康 →")}</span>
        </Link>
      )}
      {metrics.some(([, metric]) => metric) && (
        <section className="card">
          <h2>{t("Last 7 days", "最近 7 天")} <Link className="review-link" to={`/reports?${query}`}>{t("Weekly report →", "查看周报 →")}</Link></h2>
          <div className="weekly-metrics">
            {metrics.map(([label, metric, path]) => metric && (
              <Link className="weekly-stat" key={label} to={`${path}?${query}`}>
                <span>{label}</span>
                <strong>{fmt(metric.current)}</strong>
                <span>{metric.start.slice(5)} {t("to", "至")} {metric.end.slice(5)}</span>
                <span>{t("Yesterday", "昨日")} {fmt(metric.yesterday)} · {metric.coverage < 7
                  ? t(`Coverage ${metric.coverage}/7 days`, `已覆盖 ${metric.coverage}/7 天`)
                  : t(`Previous 7 days ${fmt(metric.previous)}`, `前 7 天 ${fmt(metric.previous)}`)}</span>
                {metric.change_day && <span>{t("≥30% change vs. the same day last week ·", "较上周同日变化 ≥30% ·")} {metric.change_day.slice(5)} {t("", "起")}</span>}
                {metric.delta !== null && <b>{t("Change ", "环比")} {metric.delta > 0 ? "+" : ""}{metric.delta}%</b>}
              </Link>
            ))}
          </div>
        </section>
      )}
      {summary.low.length > 0 && <Card title={t("Low ratings · last 7 days", "近 7 天低分评论")}><FeedbackList items={summary.low} /></Card>}
      {apps.length > 1 && (
        <Card title={t("Compare apps", "应用对比")} hint={t("Downloads and installs use the latest seven days available for each app. Dates show the end of each window. Ratings and stars show the latest snapshot.", "下载和安装按各自最近 7 个自然日汇总，日期为窗口末日。评分与 Star 为最新快照。")}>
          <div className="scroll-x">
            <table className="data">
              <thead><tr><th>{t("Apps", "应用")}</th><th>{t("iOS downloads", "iOS 下载")}</th><th>{t("iOS rating", "iOS 评分")}</th><th>{t("Play installs", "Play 安装")}</th><th>{t("Play rating", "Play 评分")}</th><th>Star</th></tr></thead>
              <tbody>{apps.map(a => (
                <tr key={a.key}>
                  <td><Link className="review-link" to={`/overview?app=${encodeURIComponent(a.key)}`}>{a.name}</Link></td>
                  <td>{fmt(a.summary?.downloads?.current)} · {a.summary?.downloads?.end.slice(5) ?? "—"}</td>
                  <td>{fmt(a.summary?.ios_rating)}</td>
                  <td>{fmt(a.summary?.installs?.current)} · {a.summary?.installs?.end.slice(5) ?? "—"}</td>
                  <td>{fmt(a.summary?.play_rating)}</td><td>{fmt(a.summary?.stars)}</td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        </Card>
      )}

      <details className="source-details" open={!d.app.apple_id && !d.app.play_package}>
        <summary>{t("Platform details", "各平台详细指标")}</summary>
        {SECTIONS.map((s) => {
          const sectionTiles = tiles.filter((t) => t.platform === s.key);
          if (!sectionTiles.length) return null;
          return (
            <section className="src-section" key={s.key}>
              <SectionHeading src={s.src} title={s.title} note={s.note} />
              <KpiRow tiles={sectionTiles} dense={s.key !== "iOS"} />
            </section>
          );
        })}

        {d.app.apple_id && <Card
          title={t("Daily downloads · last 90 days", "每日下载（近 90 天）")}
          source="ios"
          hint={
            daily.length
              ? t(`${fmt(daily.length)} days of sales reports stored. Dashed lines mark version creation dates. See Trends for the full breakdown.`, `销售报告逐日精确值，本地已存 ${fmt(daily.length)} 天。虚线是版本创建时间。更细的趋势拆解在「App Store · 趋势」页。`)
              : t("Connect your App Store Connect account to fetch available daily reports.", "配好 App Store Connect API 密钥后，这里会回填过去 365 天的逐日数据。")
          }
        >
          <AreaChart
            points={windowed.map((p) => ({ x: p.date.slice(5), y: p.value, label: p.date }))}
            markers={releaseMarkers}
          />
          <DataTable
            columns={[t("Date", "日期"), t("Downloads", "下载"), t("Updates", "更新")]}
            rows={windowed
              .slice()
              .reverse()
              .map((p) => [p.date, fmt(p.value), fmt(p.updates)])}
          />
        </Card>}

        {d.app.apple_id && d.app.play_package && <Card
          title={t("Platform comparison", "双平台现状")}
          hint={t("Coverage and counting rules vary by store.", "各自商店的统计范围与缺报情况。")}
        >
          <div className="hbars">
            <div className="hbar plat-row plat-head">
              <span>{t("Metric", "指标")}</span>
              <span>iOS</span>
              <span>Android</span>
              <span>{t("Notes", "说明")}</span>
            </div>
            {(d.platform_compare ?? []).map((r) => (
              <div className="hbar plat-row" key={displayText(r.metric)}>
                <span className="hb-name">{displayText(r.metric)}</span>
                <span className="plat-cell">{displayText(r.ios)}</span>
                <span className={`plat-cell ${r.android === "缺数据" ? "muted" : ""}`}>{displayText(r.android)}</span>
                <span className="plat-note">{displayText(r.note)}</span>
              </div>
            ))}
          </div>
        </Card>}
      </details>
    </>
  );
}
