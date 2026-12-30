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
const money = (value: number | null | undefined) => value == null ? "—" : currency.format(value);
const moneyWithCurrency = (value: number | null | undefined, code: string) =>
  value == null ? "—" : `${currency.format(value)}${code ? ` ${code}` : ""}`;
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
  const hasSubsData = subsDaily.length > 0 || subsEvents.length > 0 || subsProducts.length > 0;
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

  // Finance settlements tab data
  const finance = d.apple_finance;
  const financeMonths = [...(finance?.months ?? [])].sort(
    (a, b) => b.month.localeCompare(a.month) || a.currency.localeCompare(b.currency),
  );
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
          "Daily active subscription counts and subscription lifecycle events from App Store Connect Sales & Trends.",
          "来自 App Store Connect 销售与趋势的每日订阅存量与订阅生命周期事件。",
        )
      : t(
          "Official monthly financial settlements by currency from App Store Connect Finance Reports.",
          "来自 App Store Connect 官方月度财务结算报表，严格按原币种展示，不跨币种相加。",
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
        subs?.permission_denied ? (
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

            <div className="w-grid">
              <Card
                className={subsProducts.length > 0 ? "span-7" : "span-12"}
                title={t("Active subscriptions trend", "活跃订阅与试用走势")}
                source="ios"
                info={t("Daily paid subscriptions and free trials from Apple Subscription Summary reports.", "来自 Apple 订阅汇总日报的每日付费订阅与免费试用人数。")}
              >
                {subsDaily.length > 0 && (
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
                )}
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

              {subsProducts.length > 0 && (
                <Card
                  className="span-5"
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
          </>
        )
      )}

      {activeTab === "finance" && (
        finance?.permission_denied ? (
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
        ) : financeMonths.length === 0 ? (
          <Card title={t("Official financial settlements", "官方财务结算")} source="ios">
            <p className="empty">
              {t(
                "No monthly Apple Financial Reports collected yet. Apple publishes settlement statements monthly after each fiscal period closes.",
                "暂无 Apple 月度财务结算报表。Apple 会在每个财月结束后按月发布结算账单。",
              )}
            </p>
          </Card>
        ) : (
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
        )
      )}
    </>
  );
}
