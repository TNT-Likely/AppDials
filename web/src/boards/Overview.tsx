import { AppInsights } from "../insights/Insights";
import { t, displayText } from "../i18n";
import { useContext } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { AppsContext, fmt, useMetrics } from "../data";
import { OverviewPanels } from "../components/OverviewPanels";
import { MarketingEventsPanel } from "../components/MarketingEventsPanel";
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
  const queryStr = query.toString();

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

  const lowRatingsCard = summary.low.length > 0 ? (
    <Card
      className="overview-low-ratings"
      title={t("Low ratings · last 7 days", "近 7 天低分评论")}
      info={t(
        "1–3 star reviews received over the last 7 days across connected stores. Expand any row to read the review.",
        "近 7 天内各商店收到的 1–3 星低分评论，点击条目可展开全文。",
      )}
      action={
        <Link className="review-link" to={`/inbox?${queryStr}`}>
          {summary.low.length > 4
            ? t(`Inbox (${summary.low.length}) →`, `查看收件箱 (${summary.low.length}) →`)
            : t("Open inbox →", "查看收件箱 →")}
        </Link>
      }
    >
      <FeedbackList items={summary.low.slice(0, 4)} />
    </Card>
  ) : null;

  const dailyDownloadsCard = d.app.apple_id ? (
    <Card
      title={t("Daily downloads · last 90 days", "每日下载（近 90 天）")}
      source="ios"
      info={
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
    </Card>
  ) : null;

  const platformCompareCard = d.app.apple_id && d.app.play_package ? (
    <Card
      title={t("Platform comparison", "双平台现状")}
      info={t("Coverage and counting rules vary by store.", "各自商店的统计范围与缺报情况。")}
    >
      <div className="scroll-x">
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
      </div>
    </Card>
  ) : null;

  return (
    <>
      <Alerts />
      {summary.late.length > 0 && (
        <Link className="alert critical late-notice" to={`/health?${queryStr}`} title={summary.late.map(displayText).join(t(", ", "、"))}>
          <span>{summary.late.length} {t(summary.late.length === 1 ? "delayed data feed" : "delayed data feeds", "项数据更新延迟")}</span>
          <span>{t("View data health →", "查看数据健康 →")}</span>
        </Link>
      )}

      <OverviewPanels
        data={d}
        days={days}
        query={queryStr}
        hasMultipleApps={apps.length > 1}
        insights={<AppInsights data={d} days={days} query={queryStr} compact />}
        lowRatings={lowRatingsCard}
      />

      {d.app?.key && <MarketingEventsPanel appKey={d.app.key} />}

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

        {dailyDownloadsCard && platformCompareCard ? (
          <div className="grid2">
            {dailyDownloadsCard}
            {platformCompareCard}
          </div>
        ) : (
          dailyDownloadsCard
        )}
      </details>
    </>
  );
}
