import { AreaChart, GranularityChart } from "../components/charts";
import { Card, DataTable, KpiRow, PlatformSubNav } from "../components/ui";
import { fmt, useMetrics } from "../data";
import { t } from "../i18n";

/** Store listing visits and acquisitions from the store_performance report. */
export default function PlayAcquisition() {
  const d = useMetrics();
  const q = d.app.key ? `?app=${encodeURIComponent(d.app.key)}` : "";
  const rows = d.play_traffic_daily ?? [];
  const sources = d.play_traffic_by_source ?? [];
  const last30 = rows.slice(-30);
  const prev30 = rows.slice(-60, -30);

  const sum = (arr: typeof rows, k: "visitors" | "acquisitions") =>
    arr.reduce((s, x) => s + (x[k] ?? 0), 0);

  const v30 = sum(last30, "visitors");
  const a30 = sum(last30, "acquisitions");
  const vPrev = sum(prev30, "visitors");
  const aPrev = sum(prev30, "acquisitions");
  const cvr = v30 ? (a30 / v30) * 100 : null;
  const cvrPrev = vPrev ? (aPrev / vPrev) * 100 : null;
  const cvrChange = cvr !== null && cvrPrev !== null ? cvr - cvrPrev : null;
  const changeLabel = cvrChange === null ? null : (cvrChange > 0 ? "+" : "") + cvrChange.toFixed(1);

  const pct = (now: number, prev: number) => (prev ? Number((((now - prev) / prev) * 100).toFixed(1)) : null);

  const otherOnly = sources.length === 1 && sources[0].name === "Other";

  // Weight each day by its visitor count when calculating the rolling conversion rate.
  const window = rows.slice(-180);
  const cvrSeries = window
    .filter((x) => x.conversion_pct !== null)
    .map((x) => ({ x: x.date.slice(5), y: x.conversion_pct ?? 0, label: x.date }));
  const cvrMa7 = window
    .map((x, i) => {
      const seg = window.slice(Math.max(0, i - 6), i + 1);
      const v = sum(seg, "visitors");
      return v ? { x: x.date.slice(5), y: (sum(seg, "acquisitions") / v) * 100, label: x.date } : null;
    })
    .filter((p): p is { x: string; y: number; label: string } => p !== null);

  return (
    <>
      <PlatformSubNav
        src="play"
        label={t("Google Play · Store performance", "Google Play · 获客")}
        note={t(
          `${rows.length} days of listing visits and installs from store_performance. Search impressions alone are excluded.`,
          `来自 store_performance 批量报告，共 ${rows.length} 天商店页访问和安装数据，未进入商店页的搜索曝光不计入。`,
        )}
        items={[
          { to: `/play${q}`, label: t("Overview", "概况") },
          { to: `/play-acquisition${q}`, label: t("Acquisition", "获客") },
        ]}
      />

      <KpiRow
        tiles={[
          {
            label: t("Listing visitors", "商店页访问"),
            platform: "Android",
            value: last30.length ? v30 : null,
            primary: true,
            spark: last30.map((x) => x.visitors),
            delta: pct(v30, vPrev),
            note: t("Last 30 days vs. previous 30 days", "近 30 天 · 对比前 30 天"),
          },
          {
            label: t("Acquisitions", "转化安装"),
            platform: "Android",
            value: last30.length ? a30 : null,
            primary: true,
            spark: last30.map((x) => x.acquisitions),
            delta: pct(a30, aPrev),
            note: t("Listing installs in the last 30 days", "近 30 天 · 访问后完成安装"),
          },
          {
            label: t("Conversion rate", "转化率"),
            platform: "Android",
            value: cvr === null ? null : Number(cvr.toFixed(1)),
            unit: "%",
            note: cvrPrev === null || changeLabel === null
              ? t("Last 30 days", "近 30 天")
              : t(`Previous · ${cvrPrev.toFixed(1)}% (${changeLabel} pp)`, `前 30 天 ${cvrPrev.toFixed(1)}%（${changeLabel} 个百分点）`),
          },
          {
            label: t("Daily visitors", "日均访问"),
            platform: "Android",
            value: last30.length ? Number((v30 / last30.length).toFixed(1)) : null,
            note: t("30-day average", "近 30 天平均"),
          },
        ]}
      />

      <div className="grid2">
        <Card
          title={t("Visits and acquisitions", "漏斗两段")}
          source="play"
          info={t("Compare listing visitors with those who installed the app.", "对比进入商店页的人数和访问后完成安装的人数。")}
        >
          <div className="legend">
            <span className="item">
              <span className="swatch" style={{ background: "var(--src-play)" }} />
              {t("Listing visitors", "商店页访问")}
            </span>
            <span className="item">
              <span className="swatch" style={{ background: "var(--series-2)" }} />
              {t("Acquisitions", "转化安装")}
            </span>
          </div>
          <AreaChart
            points={rows.slice(-120).map((x) => ({ x: x.date.slice(5), y: x.visitors, label: x.date }))}
            overlay={{
              label: t("Acquisitions", "转化安装"),
              color: "var(--series-2)",
              points: rows.slice(-120).map((x) => ({ x: x.date.slice(5), y: x.acquisitions, label: x.date })),
            }}
            color="var(--src-play)"
            height={230}
          />
        </Card>

        <Card
          title={t("Listing traffic", "访问量趋势")}
          source="play"
          info={t("Group listing visits by day, week or month.", "按日、周或月查看商店页访问量。")}
        >
          <GranularityChart
            daily={rows.map((x) => ({ date: x.date, value: x.visitors }))}
            weekly={d.play_traffic_weekly ?? []}
            monthly={d.play_traffic_monthly ?? []}
            color="var(--src-play)"
            height={220}
            unit={t(" (visitors)", "（访问）")}
          />
        </Card>
      </div>

      <div className="w-grid">
        <Card
          className="span-7"
          title={t("Conversion over time", "转化率走势")}
          source="play"
          info={t(
            "The rolling rate divides total installs by total visitors over the last 7 days.",
            "7 日滚动转化率等于近 7 天的安装总数除以访问总数。",
          )}
        >
          <div className="legend">
            <span className="item">
              <span className="swatch" style={{ background: "var(--seq-play-2)" }} />
              {t("Daily", "单日")}
            </span>
            <span className="item">
              <span className="swatch" style={{ background: "var(--series-3)" }} />
              {t("7-day rolling rate", "7 日均线")}
            </span>
          </div>
          <AreaChart
            points={cvrSeries}
            overlay={{ label: t("7-day rolling rate", "7 日均线"), color: "var(--series-3)", points: cvrMa7 }}
            color="var(--seq-play-2)"
            height={220}
            yFmt={(n) => `${n.toFixed(0)}%`}
          />
        </Card>

        <Card
          className="span-5"
          title={t("Traffic sources", "流量来源")}
          source="play"
          info={
            otherOnly
              ? t("This report groups all traffic under Other.", "当前报告中所有流量均归为其他来源。")
              : t("Compare visits, installs and conversion by traffic source.", "按流量来源对比访问量、转化安装和转化率。")
          }
        >
          <DataTable
            open
            columns={[t("Source", "来源"), t("Visitors", "访问"), t("Acquisitions", "转化"), t("Conversion rate", "转化率")]}
            rows={sources.map((s) => [
              s.name === "Other" ? t("Other", "其他") : s.name,
              fmt(s.visitors),
              fmt(s.acquisitions),
              s.conversion_pct === null ? "—" : `${s.conversion_pct}%`,
            ])}
          />
        </Card>
      </div>
    </>
  );
}
