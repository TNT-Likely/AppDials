import { Fragment, useState } from "react";
import { AreaChart, BarsH, BenchmarkRow, regionLabel } from "../components/charts";
import { Coverage, useComparisonPeriod } from "../components/ComparisonPeriod";
import { Select } from "../components/controls";
import { Icon } from "../components/Icon";
import { Card, DataTable, InfoTip, KpiRow, PlatformSubNav, SectionHeading } from "../components/ui";
import { fmt, useMetrics } from "../data";
import { displayText, locale, t } from "../i18n";
import type { DownloadKind, Metrics } from "../types";

const territoryNames = new Intl.DisplayNames([locale], { type: "region" });
const sourceNames: Record<string, string> = {
  "App Store search": t("App Store search", "App Store 搜索"),
  "App Store browse": t("App Store browse", "App Store 浏览"),
  "Web referrer": t("Web referrer", "网页引荐"),
  "App referrer": t("App referrer", "App 引荐"),
  Unavailable: t("Unavailable", "来源未知"),
};

function regionName(code: string) {
  if (/^[A-Z]{2}$/.test(code)) return territoryNames.of(code) ?? code;
  return code === "??" ? t("Unknown", "未知") : regionLabel(code);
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
  const q = d.app.key ? `?app=${encodeURIComponent(d.app.key)}` : "";
  const funnel = (d.funnel ?? []).map((row) => ({ ...row, stage: displayText(row.stage) }));
  const stageValue = (stage: string) => d.funnel?.find((row) => row.stage === stage)?.value ?? null;
  const impressions = stageValue("展示次数");
  const pageViews = stageValue("产品页浏览");
  const downloads = stageValue("首次下载");
  const conversion = (d.benchmarks ?? []).find((b) => b.metric === "转化率");
  const webRef = (d.sources ?? []).find((s) => s.name.includes("网页"));
  const main = d.github?.latest?.[d.app?.main_repo ?? ""];
  const disc = (d.discovery_daily ?? []).slice(-120);
  const territories = (d.territories ?? []).map(row => ({ ...row, name: regionLabel(row.name) }));
  const sources = (d.sources ?? []).map(row => ({ ...row, name: displayText(row.name) }));
  const appNames: Record<string, string> = {
    微信: "WeChat", 豆包: "Doubao", 酷安: "Coolapk", "Via 浏览器": "Via Browser",
  };
  const referrers = (d.referrers ?? []).map(row => ({
    ...row, name: t(appNames[row.name] ?? row.name, row.name),
  }));

  const rate = (current?: number | null, previous?: number | null) =>
    current != null && previous ? `${((current / previous) * 100).toFixed(1)}%` : "—";

  const hasWebRef = Boolean(webRef && main?.stars != null);
  const hasBench = Boolean(conversion);
  const hasReferrers = referrers.length > 0;
  const benchCard = conversion && (
    <Card
      title={t("Peer benchmarks", "转化率的同类对比")}
      info={t("Conversion rate against the App Store peer group.", "与 App Store 同类应用的转化率对比。")}
    >
      <div className="bench">
        <BenchmarkRow
          metric={displayText(conversion.metric)}
          value={conversion.value}
          p25={conversion.p25}
          p50={conversion.p50}
          p75={conversion.p75}
          lowerIsBetter={conversion.lower_is_better}
        />
      </div>
    </Card>
  );
  const webRefCard = webRef && main?.stars != null && (
    <Card
      title={t("Web referrals and GitHub", "网页引荐与 GitHub")}
      info={t("Web referrals combine all websites. GitHub traffic is not attributed separately.",
        "网页引荐包含所有站点，无法单独归因到 GitHub。")}
    >
      <DataTable open columns={["GitHub Stars", t("Release downloads", "版本下载"), t("Web referrals/day", "日均网页引荐")]}
        rows={[[fmt(main.stars), fmt(main.release_downloads_total), fmt(webRef.value)]]} />
    </Card>
  );
  const referrersCard = hasReferrers && (
    <Card
      title={t("Referring apps", "引荐来源应用")}
      source="ios"
      info={t("Apple identifies the referring app only for downloads through app links. Search and browse traffic are excluded.",
        "仅 App 引荐下载有来源 App 的标识，商店搜索和浏览流量不在此列。")}
    >
      <BarsH
        items={referrers.slice(0, 10)}
        color="var(--series-2)"
        suffix={t("", " 次")}
      />
      <DataTable
        columns={[t("Referring app", "来源 App"), "Bundle ID", t("Downloads", "带来下载")]}
        rows={referrers.slice(0, 12).map((r) => [r.name, r.bundle, fmt(r.value)])}
      />
    </Card>
  );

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
          { label: t("Conversion rate", "转化率"), value: conversion?.value ?? null, unit: "%",
            note: conversion?.p75 != null ? t(`Peer P75: ${conversion.p75}%`, `同类 P75 为 ${conversion.p75}%`) : undefined },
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
                points={disc.map((x) => ({ x: x.date.slice(5), y: x.impressions, label: x.date }))}
                height={220}
                overlay={{
                  label: t("Product page views", "产品页浏览"),
                  points: disc.map((x) => ({ x: x.date.slice(5), y: x.page_views, label: x.date })),
                }}
              />
              <DataTable
                columns={[t("Date", "日期"), t("Impressions", "展示"), t("Product page views", "产品页浏览"), t("View rate", "展示→浏览")]}
                rows={disc
                  .slice()
                  .reverse()
                  .map((x) => [
                    x.date,
                    fmt(x.impressions),
                    fmt(x.page_views),
                    x.impressions ? `${((x.page_views / x.impressions) * 100).toFixed(1)}%` : "—",
                  ])}
              />
            </Card>
          )}
        </div>
      )}

      <div className="grid2">
        <Card
          title={t("Downloads by region", "下载地区分布")}
          info={t("First-time downloads across all available sales reports.", "销售报告口径，全部已入库的日期累计。")}
        >
          <BarsH items={territories} />
          <DataTable
            columns={[t("Region", "地区"), t("First-time downloads", "首次下载")]}
            rows={territories.map(row => [row.name, fmt(row.value)])}
          />
        </Card>

        <Card
          title={t("Traffic sources", "流量来源")}
          info={t("Average daily unique devices viewing the product page.", "产品页浏览的日均独立设备数。")}
        >
          <BarsH items={sources} suffix={t("/day", " /天")} />
          <DataTable
            columns={[t("Source", "来源"), t("Devices per day", "日均独立设备")]}
            rows={sources.map(row => [row.name, fmt(row.value)])}
          />
        </Card>
      </div>

      {hasReferrers && (hasBench || hasWebRef) ? (
        <div className="grid2">
          <div className="w-stack">
            {benchCard}
            {webRefCard}
          </div>
          {referrersCard}
        </div>
      ) : hasBench && hasWebRef ? (
        <div className="grid2">
          {benchCard}
          {webRefCard}
        </div>
      ) : (
        <>
          {benchCard}
          {referrersCard}
          {webRefCard}
        </>
      )}
    </>
  );
}
