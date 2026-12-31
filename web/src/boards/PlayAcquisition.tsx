import { CatalogLink } from "../components/DataCatalog";
import { useState } from "react";
import { AreaChart, BarsH, GranularityChart, regionLabel } from "../components/charts";
import { Card, DataTable, KpiRow, PlatformSubNav } from "../components/ui";
import { fmt, useMetrics } from "../data";
import { isEnglish, locale, t } from "../i18n";
import type { PlayTrafficCountry } from "../types";

type CountrySortKey = "visitors" | "acquisitions" | "conversion";

const territoryNames = new Intl.DisplayNames([locale], { type: "region" });

function formatCountryName(item: PlayTrafficCountry): string {
  const localized = item.name ? regionLabel(item.name) : "";
  const code = (item.code ?? "").toUpperCase();
  if (localized && !/^[A-Z]{2}$/.test(localized) && !(isEnglish && /[\u3400-\u9fff]/.test(localized))) {
    return localized;
  }
  const iso = /^[A-Z]{2}$/.test(code) ? code : /^[A-Z]{2}$/.test(item.name) ? item.name.toUpperCase() : "";
  if (iso) {
    try {
      return territoryNames.of(iso) ?? iso;
    } catch {
      return iso;
    }
  }
  return localized || code || t("Unknown", "未知");
}

/** Store listing visits and acquisitions from the store_performance report. */
export default function PlayAcquisition() {
  const d = useMetrics();
  const q = d.app.key ? `?app=${encodeURIComponent(d.app.key)}` : "";
  const rows = d.play_traffic_daily ?? [];
  const sources = d.play_traffic_by_source ?? [];
  const countriesRaw = d.play_traffic_by_country ?? [];
  const [sortKey, setSortKey] = useState<CountrySortKey>("visitors");
  const [sortDesc, setSortDesc] = useState(true);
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

  const countryTotalVisitors = countriesRaw.reduce((acc, row) => acc + (row.visitors ?? 0), 0);
  const countryTotalAcq = countriesRaw.reduce((acc, row) => acc + (row.acquisitions ?? 0), 0);
  const countryAvgCvr = countryTotalVisitors > 0 ? (countryTotalAcq / countryTotalVisitors) * 100 : null;

  const countries = countriesRaw.map((row) => {
    const rate = row.conversion_pct ?? (row.visitors > 0 ? (row.acquisitions / row.visitors) * 100 : null);
    const notableVolume = row.visitors >= 50 && rate !== null && countryAvgCvr !== null && countryAvgCvr > 0;
    const isLow = notableVolume && rate <= countryAvgCvr * 0.75;
    const isStrong = notableVolume && rate >= countryAvgCvr * 1.2;
    return {
      ...row,
      label: formatCountryName(row),
      rate,
      isLow,
      isStrong,
    };
  });

  const lowConvCount = countries.filter((row) => row.isLow).length;
  const topCountriesByVisitors = [...countries]
    .sort((a, b) => b.visitors - a.visitors || b.acquisitions - a.acquisitions || a.label.localeCompare(b.label))
    .slice(0, 10);

  const sortedCountries = [...countries].sort((a, b) => {
    const dir = sortDesc ? -1 : 1;
    if (sortKey === "conversion") {
      if (a.rate === null && b.rate === null) return b.visitors - a.visitors;
      if (a.rate === null) return 1;
      if (b.rate === null) return -1;
      return (a.rate - b.rate) * dir || b.visitors - a.visitors;
    }
    const diff = sortKey === "acquisitions" ? a.acquisitions - b.acquisitions : a.visitors - b.visitors;
    return diff * dir || b.visitors - a.visitors || a.label.localeCompare(b.label);
  });

  const toggleSort = (key: CountrySortKey) => {
    if (sortKey === key) {
      setSortDesc((prev) => !prev);
    } else {
      setSortKey(key);
      setSortDesc(true);
    }
  };

  const sortArrow = (key: CountrySortKey) => (sortKey === key ? (sortDesc ? " ↓" : " ↑") : "");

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

      <div className="catalog-actions" style={{ marginBottom: "var(--gap)" }}>
        <CatalogLink app={d.app.key} provider="play" dataset="play.gcs_reports:play_store_acquisition_dimensions">
          {t("Acquisition source and region details", "获客来源与地区明细")}
        </CatalogLink>
      </div>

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

      {countries.length > 0 && (
        <Card
          title={t("Conversion by country", "分国家商店页转化率")}
          source="play"
          hint={
            countryAvgCvr !== null ? (
              <>
                {t("Overall average", "整体平均转化率")}: <b>{countryAvgCvr.toFixed(1)}%</b>
                {" · "}
                {t(`${fmt(countries.length)} countries`, `共 ${fmt(countries.length)} 个国家/地区`)}
                {lowConvCount > 0 && (
                  <>
                    {" · "}
                    {t(
                      `${lowConvCount} high-traffic market${lowConvCount > 1 ? "s" : ""} below average`,
                      `${lowConvCount} 个高流量市场低于均值`,
                    )}
                  </>
                )}
              </>
            ) : undefined
          }
          info={t(
            "Highlights high-traffic countries (visitors >= 50) with low store listing conversion so you can prioritize store localization, copy, and screenshots.",
            "识别高访问量（访问 >= 50）但商店页转化率明显偏低的国家/地区，帮助优先安排商店页本地化文案与截图优化。",
          )}
        >
          <div className="w-grid" style={{ marginBottom: 0 }}>
            <div className="span-7">
              <div className="scroll-x">
                <table className="data">
                  <thead>
                    <tr>
                      <th>{t("Country", "国家 / 地区")}</th>
                      <th aria-sort={sortKey === "visitors" ? (sortDesc ? "descending" : "ascending") : "none"}>
                        <button
                          type="button"
                          onClick={() => toggleSort("visitors")}
                          style={{ background: "none", border: 0, padding: 0, color: "inherit", font: "inherit", fontWeight: 600 }}
                        >
                          {t("Visitors", "访问量")}
                          {sortArrow("visitors")}
                        </button>
                      </th>
                      <th aria-sort={sortKey === "acquisitions" ? (sortDesc ? "descending" : "ascending") : "none"}>
                        <button
                          type="button"
                          onClick={() => toggleSort("acquisitions")}
                          style={{ background: "none", border: 0, padding: 0, color: "inherit", font: "inherit", fontWeight: 600 }}
                        >
                          {t("Acquisitions", "转化安装")}
                          {sortArrow("acquisitions")}
                        </button>
                      </th>
                      <th aria-sort={sortKey === "conversion" ? (sortDesc ? "descending" : "ascending") : "none"}>
                        <button
                          type="button"
                          onClick={() => toggleSort("conversion")}
                          style={{ background: "none", border: 0, padding: 0, color: "inherit", font: "inherit", fontWeight: 600 }}
                        >
                          {t("Conversion %", "转化率")}
                          {sortArrow("conversion")}
                        </button>
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {sortedCountries.map((row) => (
                      <tr key={row.code || row.name}>
                        <td>
                          <span>{row.label}</span>
                          {row.isLow && (
                            <span
                              style={{
                                display: "inline-block",
                                marginLeft: 7,
                                fontSize: 10.5,
                                fontWeight: 600,
                                padding: "1px 6px",
                                borderRadius: 5,
                                color: "var(--warning)",
                                border: "1px solid color-mix(in oklab, var(--warning) 40%, transparent)",
                                background: "color-mix(in oklab, var(--warning) 12%, transparent)",
                                verticalAlign: "1px",
                              }}
                            >
                              {t("Low conv.", "低转化")}
                            </span>
                          )}
                          {row.isStrong && (
                            <span
                              style={{
                                display: "inline-block",
                                marginLeft: 7,
                                fontSize: 10.5,
                                fontWeight: 600,
                                padding: "1px 6px",
                                borderRadius: 5,
                                color: "var(--good-text)",
                                border: "1px solid color-mix(in oklab, var(--good) 40%, transparent)",
                                background: "color-mix(in oklab, var(--good) 12%, transparent)",
                                verticalAlign: "1px",
                              }}
                            >
                              {t("Strong", "高转化")}
                            </span>
                          )}
                        </td>
                        <td>{fmt(row.visitors)}</td>
                        <td>{fmt(row.acquisitions)}</td>
                        <td>{row.rate === null ? "—" : `${row.rate.toFixed(1)}%`}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>

            <div className="span-5">
              <h4 className="sub">{t("Top 10 by visitors", "访问量 Top 10")}</h4>
              <BarsH
                items={topCountriesByVisitors.map((row) => ({ name: row.label, value: row.visitors }))}
                color="var(--src-play)"
                suffix={t("", " 次")}
              />
            </div>
          </div>
        </Card>
      )}
    </>
  );
}
