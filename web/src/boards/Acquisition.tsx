import { AreaChart, BarsH, BenchmarkRow, regionLabel } from "../components/charts";
import { Card, DataTable, KpiRow, SourceBanner } from "../components/ui";
import { fmt, useMetrics } from "../data";
import { displayText, t } from "../i18n";

export default function Acquisition() {
  const d = useMetrics();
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

  return (
    <>
      <SourceBanner src="ios" label="App Store Connect · iOS" />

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

      {funnel.length > 0 && (
        <Card title={t("Conversion funnel · 90 days", "转化漏斗（近 90 天）")} hint={t("Percentages compare each stage with the one before it.", "相邻阶段的转化率标在括号里。")}>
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
          title={t("Impressions and product page views", "曝光与产品页浏览走势")}
          source="ios"
          hint={t(`App Store analytics · ${fmt(d.discovery_daily.length)} days on file.`,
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

      <div className="grid2">
        <Card title={t("Downloads by region", "下载地区分布")} hint={t("First-time downloads across all available sales reports.", "销售报告口径，全部已入库的日期累计。")}>
          <BarsH items={territories} />
          <DataTable
            columns={[t("Region", "地区"), t("First-time downloads", "首次下载")]}
            rows={territories.map(row => [row.name, fmt(row.value)])}
          />
        </Card>

        <Card title={t("Traffic sources", "流量来源")} hint={t("Average daily unique devices viewing the product page.", "产品页浏览的日均独立设备数。")}>
          <BarsH items={sources} suffix={t("/day", " /天")} />
          <DataTable
            columns={[t("Source", "来源"), t("Devices per day", "日均独立设备")]}
            rows={sources.map(row => [row.name, fmt(row.value)])}
          />
        </Card>
      </div>

      {conversion && (
        <Card title={t("Peer benchmarks", "转化率的同类对比")} hint={t("Conversion rate against the App Store peer group.", "与 App Store 同类应用的转化率对比。")}>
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
      )}

      {referrers.length > 0 && (
        <Card
          title={t("Referring apps", "引荐来源应用")}
          source="ios"
          hint={t("Apple identifies the referring app only for downloads through app links. Search and browse traffic are excluded.",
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
      )}

      {d.purchases?.first_date && (
        <Card
          title={t("App Store purchases", "App Store 购买收入")}
          source="ios"
          hint={t("Developer proceeds from available App Store purchase reports.", "按已有的 App Store 购买报表汇总开发者收益。")}
        >
          <p className="hint">
            {d.purchases.first_date} → {d.purchases.last_date} ·{" "}
            {t("Purchases", "购买笔数")} <b>{fmt(d.purchases.lifetime_purchases)}</b> ·{" "}
            {t("Developer proceeds", "开发者收益")} <b>{d.purchases.lifetime_proceeds_usd.toFixed(2)} USD</b>
          </p>
          {!!d.purchases.items.length && <DataTable
            columns={[t("Product", "商品"), t("Purchases", "购买笔数"), t("Proceeds (USD)", "收益（USD）")]}
            rows={d.purchases.items.map((item) => [item.name, fmt(item.purchases), item.proceeds_usd.toFixed(2)])}
          />}
          {!!d.purchases.methods.length && <DataTable
            columns={[t("Payment method", "支付方式"), t("Purchases", "购买笔数")]}
            rows={d.purchases.methods.map((method) => [method.name, fmt(method.purchases)])}
          />}
        </Card>
      )}

      {webRef && main?.stars != null && (
        <Card title={t("Web referrals and GitHub", "网页引荐与 GitHub")}
          hint={t("Web referrals combine all websites. GitHub traffic is not attributed separately.",
            "网页引荐包含所有站点，无法单独归因到 GitHub。")}>
          <DataTable open columns={["GitHub Stars", t("Release downloads", "版本下载"), t("Web referrals/day", "日均网页引荐")]}
            rows={[[fmt(main.stars), fmt(main.release_downloads_total), fmt(webRef.value)]]} />
        </Card>
      )}
    </>
  );
}
