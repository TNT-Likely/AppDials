import { Fragment, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { AreaChart, BarsH } from "../components/charts";
import { Coverage, useComparisonPeriod } from "../components/ComparisonPeriod";
import { Icon } from "../components/Icon";
import { Card, DataTable, InfoTip, KpiRow, PageTabs } from "../components/ui";
import { demo } from "../demo/mode";
import { fmt, useMetrics } from "../data";
import { displayText, locale, t } from "../i18n";
import type { ProductDay, PurchaseAmounts } from "../types";

type RevenueTab = "daily" | "subscriptions" | "finance";

const currency = new Intl.NumberFormat(locale, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const regionNames = new Intl.DisplayNames([locale], { type: "region" });
const money = (value: number | null | undefined) => value == null ? "—" : currency.format(value);
const moneyWithCurrency = (value: number | null | undefined, code: string) =>
  value == null ? "—" : `${currency.format(value)}${code ? ` ${code}` : ""}`;
const formatCountry = (code: string | null | undefined) => {
  if (!code) return "—";
  const upper = code.trim().toUpperCase();
  if (/^[A-Z]{2}$/.test(upper)) {
    const localized = regionNames.of(upper);
    return localized && localized !== upper ? `${localized} (${upper})` : upper;
  }
  return displayText(code);
};
const formatPctCell = (val: number) => (Number.isInteger(val) ? `${val}%` : `${val.toFixed(1)}%`);
const netLabel = t("Net purchases", "净购买笔数");
const salesLabel = t("Sales", "销售额");
const proceedsLabel = t("Developer proceeds", "开发者收益");
const refundsLabel = t("Full refunds", "全额退款笔数");
const adjustmentLabel = t("Refunds & adjustments", "退款与负调整");
const partialLabel = t("Partial refunds", "部分退款金额");

function total(rows: PurchaseAmounts[], field: keyof PurchaseAmounts) {
  if (!rows.length || rows.some(row => row[field] == null)) return null;
  // Round each already-settled amount to cents before adding it.
  return rows.reduce((sum, row) => sum + Math.round(row[field]! * 100), 0) / 100;
}

const columns = [netLabel, salesLabel, proceedsLabel, refundsLabel, adjustmentLabel, partialLabel,
  t("Proceeds adjustments", "收益负调整")];

function amounts(row?: PurchaseAmounts) {
  return [fmt(row?.purchases), money(row?.sales_usd), money(row?.proceeds_usd),
    fmt(row?.refunds), money(row?.adjustment_sales_usd), money(row?.partial_refund_usd),
    money(row?.adjustment_proceeds_usd)];
}

function Products({ records }: { records: ProductDay[] }) {
  const [expanded, setExpanded] = useState("");
  const products = new Map<string, ProductDay[]>();
  for (const row of records) {
    const key = row.product_id ? `id:${row.product_id}` : `name:${row.name}`;
    const group = products.get(key) ?? [];
    group.push(row);
    products.set(key, group);
  }
  const ranked = [...products].map(([key, group]) => ({
    key, group, product: group.at(-1)!, proceeds: total(group, "proceeds_usd"),
  })).sort((a, b) => (b.proceeds ?? -Infinity) - (a.proceeds ?? -Infinity));
  const largest = Math.max(1, ...ranked.map(row => Math.abs(row.proceeds ?? 0)));

  return <div className="scroll-x commerce-table">
    <table className="data">
      <thead><tr>
        <th>{t("Product", "商品")}</th>
        <th>{netLabel}</th><th>{salesLabel}</th><th>{proceedsLabel}</th>
        <th>{refundsLabel}</th><th>{adjustmentLabel}</th>
      </tr></thead>
      <tbody>
        {ranked.map(({ key, group, product, proceeds }) => (
          <Fragment key={key}>
            <tr>
              <td>
                <button className="commerce-row" aria-expanded={expanded === key}
                  onClick={() => setExpanded(expanded === key ? "" : key)}>
                  <Icon name="chevron" size={14} />
                  <span>{displayText(product.name)}{product.product_id && <small>{product.product_id}</small>}</span>
                </button>
              </td>
              <td>{fmt(total(group, "purchases"))}</td>
              <td>{money(total(group, "sales_usd"))}</td>
              <td>
                <span className="commerce-value">
                  <span className="commerce-bar" aria-hidden="true">
                    <i className={(proceeds ?? 0) < 0 ? "negative" : ""}
                      style={{ width: `${Math.abs(proceeds ?? 0) / largest * 100}%` }} />
                  </span>
                  {money(proceeds)}
                </span>
              </td>
              <td>{fmt(total(group, "refunds"))}</td>
              <td>{money(total(group, "adjustment_sales_usd"))}</td>
            </tr>
            {expanded === key && (
              <tr><td className="commerce-detail" colSpan={6}>
                <DataTable open columns={[t("Date", "日期"), ...columns]}
                  rows={group.slice().reverse().map(row => [row.date, ...amounts(row)])} />
              </td></tr>
            )}
          </Fragment>
        ))}
      </tbody>
    </table>
  </div>;
}

export default function Revenue() {
  const d = useMetrics();
  const [params, setParams] = useSearchParams();
  const rawTab = params.get("tab");
  const activeTab: RevenueTab = rawTab === "subscriptions" || rawTab === "finance" ? rawTab : "daily";
  const setTab = (nextTab: RevenueTab) => {
    const next = new URLSearchParams(params);
    if (nextTab === "daily") next.delete("tab");
    else next.set("tab", nextTab);
    setParams(next, { replace: true });
  };

  const exportApp = demo ? undefined : d.app.key;
  const data = d.purchases;
  const days = data?.daily ?? [];
  const period = useComparisonPeriod(days);
  const { start, end, current, previous } = period;
  const byDate = new Map(days.map(day => [day.date, day]));
  const rows = days.filter(row => row.date >= start && row.date <= end);
  const prior = days.filter(row => row.date >= previous[0] && row.date < start);
  const products = (data?.products ?? []).filter(row => row.date >= start && row.date <= end);
  const covered = rows.filter(row => row.complete).length;
  const before = prior.filter(row => row.complete).length;
  const compare = covered === current.length && before === current.length;
  const points = (field: "sales_usd" | "proceeds_usd") => current.map(date => ({
    x: date.slice(5), label: date, y: byDate.get(date)?.[field] ?? null,
  }));

  function download(dataset: "daily" | "products", label: string) {
    if (!exportApp) return null;
    const query = new URLSearchParams({ app: exportApp, start, end, format: "csv", dataset });
    return <a className="review-link" href={`/api/data/export?${query}`} download>{label} ↓</a>;
  }

  function metric(label: string, field: keyof PurchaseAmounts, monetary = true) {
    const value = total(rows, field);
    const previousValue = total(prior, field);
    const format = monetary ? money : fmt;
    return <div className="commerce-metric">
      <span>{label}</span>
      <strong>{format(value)}</strong>
      {compare && previousValue != null && value != null && (
        <small>{t("vs previous", "较上期")} {value > previousValue ? "+" : ""}{format(value - previousValue)}</small>
      )}
    </div>;
  }

  const hasAllReports = Boolean(data && (data.methods.length > 0 || (!data.has_product_detail && data.items.length > 0)));

  // Subscriptions tab data
  const subs = d.apple_subscriptions;
  const subsDaily = (subs?.daily ?? []).slice(-120);
  const latestSub = subsDaily.at(-1);
  const subsEvents = (subs?.events ?? []).slice(-90);
  const subsProducts = subs?.products ?? [];
  const subCohortsData = d.apple_subscriber_cohorts;
  const subCohorts = subCohortsData?.cohorts ?? [];
  const subOfferCodes = subCohortsData?.offer_codes ?? [];
  const maxRetentionMonths = Math.max(0, ...subCohorts.map(row => row.retention.length));
  const retentionOffsets = Array.from({ length: maxRetentionMonths }, (_, idx) => idx);
  const hasSubsData =
    subsDaily.length > 0 ||
    subsEvents.length > 0 ||
    subsProducts.length > 0 ||
    subCohorts.length > 0 ||
    subOfferCodes.length > 0;
  const eventTotals = subsEvents.reduce(
    (acc, row) => ({
      subscribe: acc.subscribe + row.subscribe,
      trial_start: acc.trial_start + row.trial_start,
      trial_convert: acc.trial_convert + row.trial_convert,
      renew: acc.renew + row.renew,
      cancel: acc.cancel + row.cancel,
      refund: acc.refund + row.refund,
    }),
    { subscribe: 0, trial_start: 0, trial_convert: 0, renew: 0, cancel: 0, refund: 0 },
  );
  const eventBars = [
    { name: t("Subscribe", "新订阅"), value: eventTotals.subscribe },
    { name: t("Trial start", "开始试用"), value: eventTotals.trial_start },
    { name: t("Trial convert", "试用转付费"), value: eventTotals.trial_convert },
    { name: t("Renew", "续订"), value: eventTotals.renew },
    { name: t("Cancel", "取消"), value: eventTotals.cancel },
    { name: t("Refund", "退款"), value: eventTotals.refund },
  ].filter(row => row.value > 0);

  // Finance settlements & reconciliation tab data
  const finance = d.apple_finance;
  const financeMonths = [...(finance?.months ?? [])].sort(
    (a, b) => b.month.localeCompare(a.month) || a.currency.localeCompare(b.currency),
  );
  const reconciliation = d.apple_reconciliation ?? [];
  // Group totals strictly by currency — never sum different currencies together.
  const financeByCurrencyMap = new Map<string, { currency: string; months: Set<string>; units: number; proceedsCents: number }>();
  for (const row of financeMonths) {
    const code = row.currency || "—";
    const entry = financeByCurrencyMap.get(code) ?? { currency: code, months: new Set<string>(), units: 0, proceedsCents: 0 };
    entry.months.add(row.month);
    entry.units += row.units;
    entry.proceedsCents += Math.round(row.proceeds * 100);
    financeByCurrencyMap.set(code, entry);
  }
  const financeByCurrency = [...financeByCurrencyMap.values()]
    .map(entry => ({
      currency: entry.currency,
      monthCount: entry.months.size,
      units: entry.units,
      proceeds: entry.proceedsCents / 100,
    }))
    .sort((a, b) => b.proceeds - a.proceeds || a.currency.localeCompare(b.currency));

  const tabInfo = activeTab === "daily"
    ? t(
        "Estimates in USD from App Store Purchases, including refunds and adjustments.",
        "来自 App Store 购买报表，金额为美元估算值，已计入退款与调整。",
      )
    : activeTab === "subscriptions"
      ? t(
          "Daily active subscription counts, lifecycle events, monthly paid cohort retention, and offer code redemptions from App Store Connect Sales & Trends.",
          "来自 App Store Connect 销售与趋势的每日订阅存量、生命周期事件、按月付费续费留存矩阵与优惠码兑换。",
        )
      : t(
          "Official monthly financial settlements by currency and USD estimate-vs-settlement reconciliation from App Store Connect.",
          "来自 App Store Connect 官方月度财务结算报表与月度对账分析，严格按原币种展示，不跨币种相加。",
        );

  return (
    <>
      <div className="platform-subnav">
        <div className="platform-subnav-left">
          <span className="src-chip ios">
            {activeTab === "daily" ? "App Store Connect · USD" : "App Store Connect · iOS"}
          </span>
          <InfoTip text={tabInfo} />
        </div>
        <PageTabs<RevenueTab>
          ariaLabel={t("Revenue views", "收入视图")}
          value={activeTab}
          onChange={setTab}
          items={[
            { key: "daily", label: t("Daily & products", "每日与商品") },
            { key: "subscriptions", label: t("Subscriptions", "订阅与试用") },
            { key: "finance", label: t("Finance settlements", "官方财务结算") },
          ]}
        />
      </div>

      {activeTab === "daily" && (
        !days.length ? (
          <Card title={t("App Store revenue", "App Store 收入")} source="ios">
            <p className="empty">
              {t(
                "Waiting for the first App Store Purchases report. Check Apple Analytics under Data health.",
                "等待首份 App Store 购买报表。可在「数据健康」中查看 Apple Analytics 接入状态。",
              )}
            </p>
          </Card>
        ) : (
          <>
            <section className="card commerce-card">
              <div className="commerce-toolbar">
                <h2>{t("Revenue trends", "收入趋势")} · USD</h2>
                {period.controls}
              </div>
              <Coverage previous={previous} covered={covered} prior={before} final />
              <div className="commerce-metrics">
                {metric(proceedsLabel, "proceeds_usd")}
                {metric(salesLabel, "sales_usd")}
                {metric(netLabel, "purchases", false)}
                {metric(adjustmentLabel, "adjustment_sales_usd")}
              </div>
              <div className="commerce-toolbar">
                <div className="legend">
                  <span className="item"><span className="swatch" style={{ background: "var(--series-1)" }} />{proceedsLabel}</span>
                  <span className="item"><span className="swatch" style={{ background: "var(--series-2)" }} />{salesLabel}</span>
                </div>
                {download("daily", t("Daily CSV", "每日数据 CSV"))}
              </div>
              <AreaChart label={proceedsLabel} points={points("proceeds_usd")} height={225} yFmt={money}
                overlay={{ label: salesLabel, points: points("sales_usd") }}
                emptyText={t("No purchase reports in this period.", "所选区间尚无购买报表。")} />
              <DataTable columns={[t("Date", "日期"), ...columns, t("Status", "状态")]}
                rows={current.slice().reverse().map(date => {
                  const row = byDate.get(date);
                  const status = row?.complete ? t("Final", "已确认") : row ? t("Unconfirmed", "未确认") : t("Missing", "缺报");
                  return [date, ...amounts(row), status];
                })} />
            </section>

            <div className={hasAllReports ? "w-grid" : undefined}>
              <section className={`card commerce-card${hasAllReports ? " span-8" : ""}`}>
                <div className="commerce-toolbar">
                  <h2>{t("Product performance", "商品表现")} · USD</h2>
                  {products.length > 0 && download("products", t("Product CSV", "商品明细 CSV"))}
                </div>
                {data.has_product_detail && rows.length > 0 && <p className="commerce-coverage">
                  <span>{refundsLabel} <b>{fmt(total(rows, "refunds"))}</b></span>
                  <span>{partialLabel} <b>{money(total(rows, "partial_refund_usd"))}</b></span>
                  <span>{t("Proceeds adjustments", "收益负调整")} <b>{money(total(rows, "adjustment_proceeds_usd"))}</b></span>
                </p>}
                {products.length > 0 ? <Products records={products} /> : <p className="empty">
                  {!data.has_product_detail
                    ? t("Replay saved Apple Analytics reports to see products and refunds by date.", "请重放已保存的 Apple Analytics 报表，补齐逐日商品和退款明细。")
                    : t("No product entries in the available reports for this period.", "所选区间的已有报表中没有商品明细。")}
                </p>}
              </section>
              {hasAllReports && <Card
                className="span-4"
                title={t("All available reports", "全部已入库报表")}
                info={`${data.first_date} – ${data.last_date} · ${t("Lifetime payment and product totals", "累计支付方式与商品数据")}`}>
                {!data.has_product_detail && <DataTable open columns={[t("Product", "商品"), netLabel, proceedsLabel + " (USD)"]}
                  rows={data.items.map(item => [displayText(item.name), fmt(item.purchases), money(item.proceeds_usd)])} />}
                <DataTable open columns={[t("Payment method", "支付方式"), netLabel]}
                  rows={data.methods.map(method => [displayText(method.name), fmt(method.purchases)])} />
              </Card>}
            </div>
          </>
        )
      )}

      {activeTab === "subscriptions" && (
        subs?.permission_denied && !hasSubsData ? (
          <div className="alert info">
            <span className="ico">ℹ️</span>
            <span className="txt">
              <b>{t("Subscription reports require Finance or Sales access", "订阅与试用报表需要财务或销售权限")}</b>{" "}
              {t(
                "· Apple Subscription and Subscription Event reports require an App Store Connect API key with the Finance or Sales role and a valid Vendor Number.",
                "· 拉取 Apple 订阅存量与订阅事件报表需要在 App Store Connect 中为 API 密钥授予「财务（Finance）」或「销售（Sales）」角色，并配置正确的 Vendor Number。",
              )}
            </span>
          </div>
        ) : !hasSubsData ? (
          <Card title={t("Subscriptions & trials", "订阅与试用")} source="ios">
            <p className="empty">
              {t(
                "No Apple subscription reports available yet. If this app offers auto-renewable subscriptions, verify the subscriptions collector under Settings.",
                "暂无 Apple 订阅报表数据。如应用包含自动续期订阅，请在管理页检查订阅采集器状态。",
              )}
            </p>
          </Card>
        ) : (
          <>
            {latestSub && (
              <KpiRow
                dense
                tiles={[
                  {
                    label: t("Active paid", "付费活跃订阅"),
                    platform: "iOS",
                    value: latestSub.active_paid,
                    note: latestSub.date,
                  },
                  {
                    label: t("Free trial", "免费试用中"),
                    platform: "iOS",
                    value: latestSub.free_trial,
                    note: latestSub.date,
                  },
                  {
                    label: t("Grace period", "宽限期"),
                    platform: "iOS",
                    value: latestSub.grace_period,
                    note: latestSub.date,
                  },
                  {
                    label: t("Billing retry", "扣款重试"),
                    platform: "iOS",
                    value: latestSub.billing_retry,
                    note: latestSub.date,
                  },
                ]}
              />
            )}

            {(subsDaily.length > 0 || subsProducts.length > 0) && (
              <div className="w-grid">
                {subsDaily.length > 0 && (
                  <Card
                    className={subsProducts.length > 0 ? "span-7" : "span-12"}
                    title={t("Active subscriptions trend", "活跃订阅与试用走势")}
                    source="ios"
                    info={t("Daily paid subscriptions and free trials from Apple Subscription Summary reports.", "来自 Apple 订阅汇总日报的每日付费订阅与免费试用人数。")}
                  >
                    <div className="legend">
                      <span className="item">
                        <span className="swatch" style={{ background: "var(--series-1)" }} />
                        {t("Active paid", "付费活跃")}
                      </span>
                      <span className="item">
                        <span className="swatch" style={{ background: "var(--series-3)" }} />
                        {t("Free trial", "免费试用")}
                      </span>
                    </div>
                    <AreaChart
                      label={t("Active paid", "付费活跃")}
                      points={subsDaily.map(row => ({
                        x: row.date.slice(5),
                        y: row.active_paid,
                        label: row.date,
                      }))}
                      height={220}
                      zeroBased={false}
                      overlay={{
                        label: t("Free trial", "免费试用"),
                        color: "var(--series-3)",
                        points: subsDaily.map(row => ({
                          x: row.date.slice(5),
                          y: row.free_trial,
                          label: row.date,
                        })),
                      }}
                      emptyText={t("No daily subscription snapshots yet.", "暂无每日订阅存量快照。")}
                    />
                    <DataTable
                      columns={[
                        t("Date", "日期"),
                        t("Active paid", "付费活跃"),
                        t("Free trial", "免费试用"),
                        t("Grace period", "宽限期"),
                        t("Billing retry", "扣款重试"),
                      ]}
                      rows={subsDaily
                        .slice()
                        .reverse()
                        .map(row => [
                          row.date,
                          fmt(row.active_paid),
                          fmt(row.free_trial),
                          fmt(row.grace_period),
                          fmt(row.billing_retry),
                        ])}
                    />
                  </Card>
                )}

                {subsProducts.length > 0 && (
                  <Card
                    className={subsDaily.length > 0 ? "span-5" : "span-12"}
                    title={t("Active subscription products", "活跃订阅商品")}
                    source="ios"
                    info={latestSub
                      ? t(`Latest snapshot on ${latestSub.date}.`, `最新快照日期：${latestSub.date}。`)
                      : undefined}
                  >
                    <DataTable
                      open
                      columns={[t("Product", "订阅商品"), t("Active paid", "付费活跃"), t("Free trial", "免费试用")]}
                      rows={subsProducts.map(row => [
                        displayText(row.name),
                        fmt(row.active_paid),
                        fmt(row.free_trial),
                      ])}
                    />
                  </Card>
                )}
              </div>
            )}

            {subsEvents.length > 0 && (
              <Card
                title={t("Subscription events", "近期订阅事件")}
                source="ios"
                hint={t(
                  `Window: ${subsEvents[0].date} – ${subsEvents.at(-1)?.date} (${subsEvents.length} days).`,
                  `统计区间：${subsEvents[0].date} 至 ${subsEvents.at(-1)?.date}（共 ${subsEvents.length} 天）。`,
                )}
                info={t(
                  "Counts of new subscriptions, trials, conversions, renewals, cancellations, and refunds from Apple Subscription Event reports.",
                  "来自 Apple 订阅事件报表的新订阅、试用、转付费、续订、取消与退款次数。",
                )}
              >
                {eventBars.length > 0 && (
                  <BarsH items={eventBars} color="var(--series-1)" suffix={t("", " 次")} />
                )}
                <DataTable
                  open={eventBars.length === 0}
                  columns={[
                    t("Date", "日期"),
                    t("Subscribe", "新订阅"),
                    t("Trial start", "开始试用"),
                    t("Trial convert", "试用转付费"),
                    t("Renew", "续订"),
                    t("Cancel", "取消"),
                    t("Refund", "退款"),
                  ]}
                  rows={subsEvents
                    .slice()
                    .reverse()
                    .map(row => [
                      row.date,
                      fmt(row.subscribe),
                      fmt(row.trial_start),
                      fmt(row.trial_convert),
                      fmt(row.renew),
                      fmt(row.cancel),
                      fmt(row.refund),
                    ])}
                />
              </Card>
            )}

            {subCohorts.length > 0 && (
              <Card
                title={t("Subscription cohort retention matrix", "订阅付费续费留存矩阵")}
                source="ios"
                info={t(
                  "Monthly cohorts grouped by each subscriber's earliest event month from Apple Detailed Subscriber reports. Cells show the share of paid subscribers still paying in month M0, M1, M2, ... Unmatured months show —.",
                  "按订阅者首次事件月份分组（来自 Apple 订阅者明细报表）。单元格展示该月付费订阅者在 M0、M1、M2… 仍保持付费的比例，尚未成熟的月份显示 —。",
                )}
                action={
                  <span
                    className="badge ok"
                    title={t(
                      "Subscriber IDs are SHA-256 hashed in memory during aggregation and never persisted to disk or database.",
                      "Subscriber ID 仅在内存聚合期经 SHA-256 哈希，原始 ID 与哈希值均绝不落盘或入库。",
                    )}
                  >
                    <span className="dot" />
                    {t("Subscriber IDs hashed in-memory; never stored", "Subscriber ID 仅内存哈希，绝不落盘")}
                  </span>
                }
              >
                <p className="commerce-coverage" style={{ marginTop: 0 }}>
                  <span>
                    {t("Total subscribers", "累计订阅者")}{" "}
                    <b>{fmt(subCohortsData?.total_subscribers)}</b>
                  </span>
                  <span>
                    {t("Paid subscribers", "付费订阅者")}{" "}
                    <b>{fmt(subCohortsData?.paid_subscribers)}</b>
                  </span>
                  {subCohortsData && subCohortsData.total_subscribers > 0 && (
                    <span>
                      {t("Paid share", "付费占比")}{" "}
                      <b>{((subCohortsData.paid_subscribers / subCohortsData.total_subscribers) * 100).toFixed(1)}%</b>
                    </span>
                  )}
                  {subCohortsData?.updated_at && (
                    <span>
                      {t("Updated", "更新于")} {subCohortsData.updated_at.slice(0, 10)}
                    </span>
                  )}
                </p>

                <div className="cohort-wrap">
                  <table className="cohort" style={{ width: "100%" }}>
                    <thead>
                      <tr>
                        <th>{t("Cohort month", "入群月份")}</th>
                        <th>{t("Subscribers", "订阅者")}</th>
                        <th>{t("Trial → Paid %", "试用转付费")}</th>
                        {retentionOffsets.map(offset => (
                          <th key={offset}>M{offset}</th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {subCohorts.map(row => (
                        <tr key={row.cohort_month}>
                          <td style={{ fontWeight: 560 }}>{row.cohort_month}</td>
                          <td
                            title={t(
                              `${fmt(row.paid_subscribers)} paid of ${fmt(row.subscribers)} subscribers`,
                              `共 ${fmt(row.subscribers)} 名订阅者，其中付费 ${fmt(row.paid_subscribers)} 名`,
                            )}
                          >
                            {fmt(row.subscribers)}
                          </td>
                          <td
                            title={row.trial_starts > 0
                              ? t(
                                  `${fmt(row.trial_converted)} converted / ${fmt(row.trial_starts)} trials`,
                                  `试用转付费 ${fmt(row.trial_converted)} / ${fmt(row.trial_starts)}`,
                                )
                              : undefined}
                          >
                            {row.conversion_pct != null ? `${row.conversion_pct.toFixed(1)}%` : "—"}
                          </td>
                          {retentionOffsets.map(offset => {
                            const pctVal = row.retention[offset];
                            if (pctVal === undefined || pctVal === null) {
                              return (
                                <td key={offset} style={{ color: "var(--ink-3)" }}>
                                  —
                                </td>
                              );
                            }
                            const tint = Math.round((Math.min(Math.max(pctVal, 0), 100) / 100) * 52);
                            return (
                              <td
                                key={offset}
                                className="cell"
                                style={{
                                  background: `color-mix(in oklab, var(--series-1) ${tint}%, transparent)`,
                                }}
                                title={`${row.cohort_month} · M${offset}: ${pctVal.toFixed(1)}% (${fmt(row.paid_subscribers)} ${t("paid", "付费")})`}
                              >
                                {formatPctCell(pctVal)}
                              </td>
                            );
                          })}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </Card>
            )}

            {subOfferCodes.length > 0 && (
              <Card
                title={t("Offer code redemptions", "优惠码兑换")}
                source="ios"
                info={t(
                  "Cumulative subscription offer code redemptions and top country per offer from Apple Subscription Offer Code Redemption reports.",
                  "来自 Apple 订阅优惠码兑换报表的各优惠码累计兑换次数与主要兑换国家/地区。",
                )}
              >
                <div className="scroll-x">
                  <table className="data">
                    <thead>
                      <tr>
                        <th>{t("Code", "优惠码")}</th>
                        <th style={{ textAlign: "left" }}>{t("Offer name", "活动名称")}</th>
                        <th style={{ textAlign: "left" }}>{t("Subscription", "订阅商品")}</th>
                        <th>{t("Redemptions", "兑换次数")}</th>
                        <th style={{ textAlign: "left" }}>{t("Top country", "主要地区")}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {subOfferCodes.map((row, idx) => (
                        <tr key={`${row.code}-${row.offer_name}-${row.subscription}-${idx}`}>
                          <td style={{ fontFamily: "ui-monospace, SFMono-Regular, Menlo, monospace", fontWeight: 560 }}>
                            {row.code || "—"}
                          </td>
                          <td style={{ textAlign: "left", fontFamily: "inherit" }}>
                            {row.offer_name ? displayText(row.offer_name) : "—"}
                          </td>
                          <td style={{ textAlign: "left", fontFamily: "inherit" }}>
                            {row.subscription ? displayText(row.subscription) : "—"}
                          </td>
                          <td>{fmt(row.redemptions)}</td>
                          <td style={{ textAlign: "left", fontFamily: "inherit" }}>
                            {formatCountry(row.top_country)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </Card>
            )}
          </>
        )
      )}

      {activeTab === "finance" && (
        finance?.permission_denied && reconciliation.length === 0 ? (
          <div className="alert info">
            <span className="ico">ℹ️</span>
            <span className="txt">
              <b>{t("Finance reports require the Finance role", "官方财务结算需要财务角色权限")}</b>{" "}
              {t(
                "· Monthly Apple Financial Reports require an App Store Connect API key with the Finance role and a valid Vendor Number.",
                "· 拉取 Apple 月度财务结算报表需要在 App Store Connect 中为 API 密钥授予「财务（Finance）」角色，并配置正确的 Vendor Number。",
              )}
            </span>
          </div>
        ) : financeMonths.length === 0 && reconciliation.length === 0 ? (
          <Card title={t("Official financial settlements", "官方财务结算")} source="ios">
            <p className="empty">
              {t(
                "No monthly Apple Financial Reports collected yet. Apple publishes settlement statements monthly after each fiscal period closes.",
                "暂无 Apple 月度财务结算报表。Apple 会在每个财月结束后按月发布结算账单。",
              )}
            </p>
          </Card>
        ) : (
          <>
            {finance?.permission_denied && (
              <div className="alert info" style={{ marginBottom: "var(--gap)" }}>
                <span className="ico">ℹ️</span>
                <span className="txt">
                  <b>{t("Finance reports require the Finance role", "官方财务结算需要财务角色权限")}</b>{" "}
                  {t(
                    "· Monthly Apple Financial Reports require an App Store Connect API key with the Finance role and a valid Vendor Number. USD daily purchase estimates remain visible in the reconciliation table below.",
                    "· 拉取 Apple 月度财务结算报表需要「财务（Finance）」角色与有效的 Vendor Number；下方对账表仍展示基于购买报表的美元预估与隐含抽成。",
                  )}
                </span>
              </div>
            )}

            {financeMonths.length > 0 && (
              <div className="w-grid">
                <Card
                  className="span-8"
                  title={t("Monthly settlements", "月度结算明细")}
                  source="ios"
                  info={t(
                    "Official monthly settlement rows grouped by fiscal month and settlement currency. Amounts are never combined across currencies.",
                    "按结算月份与原币种列出的官方财务结算记录，不同币种绝不混加。",
                  )}
                >
                  <DataTable
                    open
                    columns={[t("Month", "月份"), t("Currency", "币种"), t("Units", "销量"), t("Proceeds", "结算收益")]}
                    rows={financeMonths.map(row => [
                      row.month,
                      row.currency || "—",
                      fmt(row.units),
                      moneyWithCurrency(row.proceeds, row.currency),
                    ])}
                  />
                </Card>

                <Card
                  className="span-4"
                  title={t("Totals by currency", "分币种累计")}
                  source="ios"
                  info={t(
                    "Cumulative settled units and proceeds computed separately for each currency.",
                    "按各结算币种分别汇总的累计销量与收益。",
                  )}
                >
                  <DataTable
                    open
                    columns={[t("Currency", "币种"), t("Months", "月数"), t("Units", "累计销量"), t("Proceeds", "累计收益")]}
                    rows={financeByCurrency.map(row => [
                      row.currency,
                      fmt(row.monthCount),
                      fmt(row.units),
                      moneyWithCurrency(row.proceeds, row.currency),
                    ])}
                  />
                </Card>
              </div>
            )}

            {reconciliation.length > 0 && (
              <Card
                title={t("Monthly reconciliation & implied fee", "月度预估 vs 结算对账与抽成")}
                source="ios"
                info={t(
                  "USD daily estimates from App Store Purchases are matched strictly against USD official financial settlements. Non-USD currencies display official settlement totals independently without fake FX conversion.",
                  "美元（USD）每日预估数据严格仅与官方 USD 财务结算核对；非美元币种独立展示官方结算总额，绝不做虚假汇率换算。",
                )}
              >
                <div className="scroll-x">
                  <table className="data">
                    <thead>
                      <tr>
                        <th>{t("Month", "月份")}</th>
                        <th>{t("Currency", "币种")}</th>
                        <th>{t("Est. sales", "预估销售额")}</th>
                        <th>{t("Est. proceeds", "预估收益")}</th>
                        <th>{t("Refunds", "退款笔数")}</th>
                        <th>{t("Implied fee %", "隐含抽成")}</th>
                        <th>{t("Official settled", "官方结算")}</th>
                        <th>{t("Variance", "对账差额")}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {reconciliation.map(row => {
                        const fee = row.implied_fee_pct;
                        const feeTier = fee == null || fee < 0
                          ? null
                          : fee <= 20
                            ? {
                                label: t("~15% Small Business", "~15% 中小优惠"),
                                color: "var(--good-text)",
                                bg: "color-mix(in oklab, var(--good) 14%, transparent)",
                              }
                            : fee >= 25
                              ? {
                                  label: t("~30% Standard", "~30% 标准抽成"),
                                  color: "var(--warning)",
                                  bg: "color-mix(in oklab, var(--warning) 14%, transparent)",
                                }
                              : {
                                  label: t("Blended", "混合费率"),
                                  color: "var(--ink-2)",
                                  bg: "var(--surface-sunk)",
                                };
                        const variance = row.variance;
                        const varianceColor = variance == null
                          ? "var(--ink-3)"
                          : variance > 0
                            ? "var(--good-text)"
                            : variance < 0
                              ? "var(--fall)"
                              : "var(--ink-2)";
                        const varianceBg = variance == null || variance === 0
                          ? "transparent"
                          : variance > 0
                            ? "color-mix(in oklab, var(--good) 12%, transparent)"
                            : "color-mix(in oklab, var(--fall) 12%, transparent)";
                        return (
                          <tr key={`${row.month}-${row.currency}`}>
                            <td style={{ fontWeight: 560 }}>{row.month}</td>
                            <td>
                              <span className="src-chip ios">{row.currency}</span>
                            </td>
                            <td>{money(row.est_sales)}</td>
                            <td
                              title={row.complete_days
                                ? t(`${row.complete_days} confirmed days`, `含 ${row.complete_days} 天已确认日报`)
                                : undefined}
                            >
                              {money(row.est_proceeds)}
                            </td>
                            <td>{fmt(row.est_refunds)}</td>
                            <td>
                              {fee != null ? (
                                <span style={{ display: "inline-flex", alignItems: "center", justifyContent: "flex-end", gap: 6, flexWrap: "wrap" }}>
                                  <span>{fee.toFixed(1)}%</span>
                                  {feeTier && (
                                    <span
                                      style={{
                                        fontSize: 10.5,
                                        fontWeight: 600,
                                        padding: "1px 6px",
                                        borderRadius: 99,
                                        color: feeTier.color,
                                        background: feeTier.bg,
                                        whiteSpace: "nowrap",
                                      }}
                                    >
                                      {feeTier.label}
                                    </span>
                                  )}
                                </span>
                              ) : "—"}
                            </td>
                            <td
                              title={row.settled_units != null
                                ? t(`${fmt(row.settled_units)} settled units`, `官方结算销量 ${fmt(row.settled_units)}`)
                                : undefined}
                            >
                              {moneyWithCurrency(row.settled_proceeds, row.currency)}
                            </td>
                            <td>
                              {variance != null ? (
                                <span
                                  style={{
                                    display: "inline-block",
                                    padding: "1px 6px",
                                    borderRadius: 6,
                                    fontWeight: 600,
                                    color: varianceColor,
                                    background: varianceBg,
                                  }}
                                >
                                  {variance > 0 ? "+" : ""}{money(variance)}
                                </span>
                              ) : "—"}
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              </Card>
            )}
          </>
        )
      )}
    </>
  );
}
