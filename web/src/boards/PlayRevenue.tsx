import { useEffect, useState } from "react";
import { AreaChart, BarsH, regionLabel } from "../components/charts";
import { CatalogLink } from "../components/DataCatalog";
import { Card, DataTable, InfoTip, KpiRow, PageTabs } from "../components/ui";
import { fmt, useMetrics } from "../data";
import { displayText, isEnglish, locale, t } from "../i18n";
import type { PlayCommerceDay } from "../types";

type PlayRevenueTab = "daily" | "earnings" | "subscriptions";

const ZERO_DECIMAL_CURRENCIES = new Set(["JPY", "KRW", "VND", "IDR", "TWD"]);
const decimalFmt = new Intl.NumberFormat(locale, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const integerFmt = new Intl.NumberFormat(locale, { minimumFractionDigits: 0, maximumFractionDigits: 0 });
const territoryNames = new Intl.DisplayNames([locale], { type: "region" });

function formatCountryLabel(raw: string): string {
  const code = raw.trim().toUpperCase();
  if (/^[A-Z]{2}$/.test(code)) {
    try {
      return territoryNames.of(code) ?? code;
    } catch {
      return code;
    }
  }
  const localized = regionLabel(raw);
  if (isEnglish && /[\u3400-\u9fff]/.test(localized)) return raw;
  return localized || t("Unknown", "未知");
}

function formatAmount(amount: number, currency?: string): string {
  if (currency && ZERO_DECIMAL_CURRENCIES.has(currency.toUpperCase()) && Number.isInteger(amount)) {
    return integerFmt.format(amount);
  }
  return decimalFmt.format(amount);
}

function sortedCurrencyEntries(map: Record<string, number> | null | undefined): [string, number][] {
  return Object.entries(map ?? {})
    .filter(([, amt]) => amt !== null && amt !== undefined)
    .sort(([aCcy, aAmt], [bCcy, bAmt]) => {
      if (aCcy === "USD" && bCcy !== "USD") return -1;
      if (bCcy === "USD" && aCcy !== "USD") return 1;
      return Math.abs(bAmt) - Math.abs(aAmt) || aCcy.localeCompare(bCcy);
    });
}

function formatCurrencySummary(map: Record<string, number> | null | undefined, limit?: number): string {
  const entries = sortedCurrencyEntries(map);
  if (!entries.length) return "—";
  const shown = limit ? entries.slice(0, limit) : entries;
  const text = shown.map(([ccy, amt]) => `${ccy} ${formatAmount(amt, ccy)}`).join(" · ");
  if (limit && entries.length > limit) {
    return `${text} · +${entries.length - limit}`;
  }
  return text;
}

function aggregateCurrencies(
  rows: PlayCommerceDay[],
  field: "sales_by_currency" | "proceeds_by_currency",
): Record<string, number> {
  const cents: Record<string, number> = {};
  for (const row of rows) {
    for (const [ccy, amt] of Object.entries(row[field] ?? {})) {
      if (amt !== null && amt !== undefined) {
        cents[ccy] = (cents[ccy] ?? 0) + Math.round(amt * 100);
      }
    }
  }
  const out: Record<string, number> = {};
  for (const [ccy, totalCents] of Object.entries(cents)) {
    out[ccy] = totalCents / 100;
  }
  return out;
}

export default function PlayRevenue() {
  const d = useMetrics();
  const c = d.play_commerce;
  const daily = c?.daily ?? [];
  const products = c?.products ?? [];
  const buyersDaily = c?.buyers_daily ?? [];
  const earnings = c?.earnings_monthly ?? [];
  const reconciliation = d.play_reconciliation ?? [];
  const subs = c?.subscriptions_daily ?? [];
  const subsByCountry = c?.subscriptions_by_country ?? [];

  const hasAnyData =
    daily.length > 0 ||
    products.length > 0 ||
    buyersDaily.length > 0 ||
    earnings.length > 0 ||
    reconciliation.length > 0 ||
    subs.length > 0 ||
    subsByCountry.length > 0;
  const defaultTab: PlayRevenueTab =
    daily.length > 0 || products.length > 0 || buyersDaily.length > 0
      ? "daily"
      : earnings.length > 0 || reconciliation.length > 0
        ? "earnings"
        : subs.length > 0 || subsByCountry.length > 0
          ? "subscriptions"
          : "daily";
  const [selectedTab, setSelectedTab] = useState<PlayRevenueTab | null>(null);
  const appKey = d.app?.key;
  useEffect(() => {
    setSelectedTab(null);
  }, [appKey]);
  const tab: PlayRevenueTab = selectedTab ?? defaultTab;

  const totalOrders = daily.reduce((sum, row) => sum + (row.orders ?? 0), 0);
  const totalRefunds = daily.reduce((sum, row) => sum + (row.refunds ?? 0), 0);

  const usdProceedsRows = daily.filter((row) => row.proceeds_usd !== null && row.proceeds_usd !== undefined);
  const hasUsdProceeds = usdProceedsRows.length > 0;
  const totalProceedsUsd = hasUsdProceeds
    ? usdProceedsRows.reduce((sum, row) => sum + Math.round((row.proceeds_usd ?? 0) * 100), 0) / 100
    : null;
  const hasUsdSales = daily.some((row) => row.sales_usd !== null && row.sales_usd !== undefined);

  const proceedsByCcy = aggregateCurrencies(daily, "proceeds_by_currency");
  const otherCcyEntries = sortedCurrencyEntries(proceedsByCcy).filter(([ccy]) => ccy !== "USD");
  const otherCcyMap = Object.fromEntries(otherCcyEntries);
  const hasProductsUsd = products.some((item) => item.proceeds_usd !== null && item.proceeds_usd !== undefined);

  const latestSub = subs.at(-1);

  const sortedEarnings = [...earnings].sort(
    (a, b) => b.month.localeCompare(a.month) || a.currency.localeCompare(b.currency),
  );
  const earningsByCcy: Record<string, number> = {};
  for (const row of earnings) {
    earningsByCcy[row.currency] = (earningsByCcy[row.currency] ?? 0) + Math.round(row.amount * 100);
  }
  const earningsTotals = Object.fromEntries(
    Object.entries(earningsByCcy).map(([ccy, totalCents]) => [ccy, totalCents / 100]),
  );

  const proceedsTile = hasUsdProceeds
    ? {
        label: t("USD proceeds", "USD 开发者收益"),
        platform: "Android",
        value: formatAmount(totalProceedsUsd!, "USD"),
        unit: " USD",
        note: otherCcyEntries.length > 0
          ? t(`Plus ${formatCurrencySummary(otherCcyMap, 2)}`, `另含 ${formatCurrencySummary(otherCcyMap, 2)}`)
          : t("Merchant currency USD", "商户结算币种 USD"),
      }
    : Object.keys(proceedsByCcy).length > 0
      ? {
          label: t("Proceeds (by currency)", "分币种收益"),
          platform: "Android",
          value: formatCurrencySummary(proceedsByCcy, 3),
          note: t("Original currency · no FX conversion", "按原始币种分列 · 不做汇率换算"),
        }
      : {
          label: t("USD proceeds", "USD 开发者收益"),
          platform: "Android",
          value: null,
        };

  return (
    <>
      <div className="platform-subnav">
        <div className="platform-subnav-left">
          <span className="src-chip play">Google Play</span>
          <InfoTip
            text={t(
              "Data comes from Google Play Cloud Storage bulk reports: sales/ (orders & SKUs), earnings/ (monthly settlements), and stats/subscriptions/ (active, new, and cancelled subscriptions). Multi-currency amounts are never converted or summed across currencies.",
              "数据来自 Google Play GCS 批量报告：sales/（每日订单与商品明细）、earnings/（月度结算）与 stats/subscriptions/（订阅趋势）。多币种金额严格按原币种展示，不做汇率换算或跨币种求和。",
            )}
          />
          {c?.updated_at && (
            <span className="foot-note" style={{ margin: 0 }}>
              {t("Updated", "更新于")} {c.updated_at.slice(0, 10)}
            </span>
          )}
          <CatalogLink app={d.app.key} provider="play" collector="play.publisher">
            {t("Products and order data", "商品、订单与作废记录")}
          </CatalogLink>
          <CatalogLink app={d.app.key} provider="play" dataset="play.gcs_reports:play_financial_transactions">
            {t("Settlement details", "结算交易明细")}
          </CatalogLink>
        </div>
        {hasAnyData && (
          <PageTabs<PlayRevenueTab>
            ariaLabel={t("Google Play revenue views", "Google Play 收入视图")}
            value={tab}
            onChange={setSelectedTab}
            items={[
              {
                key: "daily",
                label: t("Daily & SKUs", "每日与商品"),
                badge: products.length > 0 ? products.length : undefined,
              },
              {
                key: "earnings",
                label: t("Monthly earnings", "月度结算"),
                badge: earnings.length > 0 ? earnings.length : reconciliation.length > 0 ? reconciliation.length : undefined,
              },
              {
                key: "subscriptions",
                label: t("Subscriptions", "订阅趋势"),
                badge: subs.length > 0 ? subs.length : subsByCountry.length > 0 ? subsByCountry.length : undefined,
              },
            ]}
          />
        )}
      </div>

      {c?.permission_denied && (
        <div className="alerts">
          <div className="alert info">
            <span className="ico">🔒</span>
            <span className="txt">
              <b>{t("Financial report permission required", "缺少 Play 财务报告访问权限")}</b>
              {" · "}
              {t(
                "In Google Play Console, open Users and permissions, select your Service Account, and grant View financial data (under Account permissions or App permissions). Google Cloud Storage ACL propagation can take up to 24 hours.",
                "请在 Google Play Console → 用户和权限 中选中你的服务账号，勾选「查看财务数据（View financial data）」权限。权限生效并同步到 GCS 报告桶最多可能需要 24 小时。",
              )}
            </span>
          </div>
        </div>
      )}

      {!hasAnyData ? (
        !c?.permission_denied && (
          <Card title={t("Google Play revenue", "Google Play 收入分析")} source="play">
            <p className="empty">
              {t(
                "Google Play financial and subscription reports will appear here once sales/, earnings/, or stats/subscriptions/ CSV reports exist in your configured GCS bucket.",
                "当已配置的 GCS 报告桶中存在 sales/、earnings/ 或 stats/subscriptions/ 批量报表后，Play 销售、结算与订阅数据将自动展示于此。",
              )}
            </p>
          </Card>
        )
      ) : (
        <>
          <KpiRow
            dense
            tiles={[
              {
                label: t("Total orders", "累计订单"),
                platform: "Android",
                value: daily.length > 0 ? totalOrders : null,
                note: daily.length > 0
                  ? `${daily[0].date} – ${daily.at(-1)!.date}`
                  : undefined,
              },
              {
                label: t("Total refunds", "累计退款"),
                platform: "Android",
                value: daily.length > 0 ? totalRefunds : null,
                note: daily.length > 0 && totalOrders > 0
                  ? t(`${((totalRefunds / totalOrders) * 100).toFixed(1)}% of orders`, `占订单 ${((totalRefunds / totalOrders) * 100).toFixed(1)}%`)
                  : undefined,
              },
              proceedsTile,
              {
                label: t("Active subscriptions", "最新有效订阅"),
                platform: "Android",
                value: latestSub ? latestSub.active : null,
                note: latestSub
                  ? t(
                      `${latestSub.date} · +${fmt(latestSub.new)} / -${fmt(latestSub.cancelled)}`,
                      `${latestSub.date} · 新增 ${fmt(latestSub.new)} / 取消 ${fmt(latestSub.cancelled)}`,
                    )
                  : undefined,
              },
            ]}
          />

          {tab === "daily" && (
            <>
              {daily.length === 0 && products.length === 0 && buyersDaily.length === 0 ? (
                <Card title={t("Daily sales & SKUs", "每日销售与商品")} source="play">
                  <p className="empty">
                    {t(
                      "No sales/ reports found yet. Check Monthly earnings or Subscriptions tabs if those reports are available.",
                      "暂未入库 sales/ 销售报表。如已同步结算或订阅数据，可切换上方标签页查看。",
                    )}
                  </p>
                </Card>
              ) : (
                <>
                  {daily.length > 0 && (
                    <div className={hasUsdProceeds ? "w-grid" : undefined}>
                      {hasUsdProceeds && (
                        <Card
                          className="span-6"
                          title={t("Daily USD proceeds", "每日 USD 收益趋势")}
                          source="play"
                          info={t(
                            "Plots transactions settled in USD only. Non-USD currencies are never converted or mixed into this chart.",
                            "仅绘制商户结算币种为 USD 的交易；非美元币种不会换算或混入此曲线。",
                          )}
                        >
                          {hasUsdSales && (
                            <div className="legend">
                              <span className="item">
                                <span className="swatch" style={{ background: "var(--src-play)" }} />
                                {t("Proceeds (USD)", "开发者收益（USD）")}
                              </span>
                              <span className="item">
                                <span className="swatch" style={{ background: "var(--series-2)" }} />
                                {t("Sales (USD)", "销售额（USD）")}
                              </span>
                            </div>
                          )}
                          <AreaChart
                            label={t("Proceeds (USD)", "开发者收益（USD）")}
                            points={daily.map((row) => ({
                              x: row.date.slice(5),
                              y: row.proceeds_usd,
                              label: row.date,
                            }))}
                            color="var(--src-play)"
                            height={225}
                            yFmt={(n) => decimalFmt.format(n)}
                            overlay={hasUsdSales
                              ? {
                                  label: t("Sales (USD)", "销售额（USD）"),
                                  color: "var(--series-2)",
                                  points: daily.map((row) => ({
                                    x: row.date.slice(5),
                                    y: row.sales_usd,
                                    label: row.date,
                                  })),
                                }
                              : undefined}
                          />
                          {otherCcyEntries.length > 0 && (
                            <p className="foot-note">
                              {t("Additional non-USD proceeds: ", "另有非美元收益：")}
                              {formatCurrencySummary(otherCcyMap)}
                            </p>
                          )}
                        </Card>
                      )}

                      <Card
                        className={hasUsdProceeds ? "span-6" : undefined}
                        title={t("Daily orders & refunds", "每日订单与退款")}
                        source="play"
                        info={t(
                          "Order and refund counts across all currencies from Google Play sales/ reports.",
                          "来自 Google Play sales/ 报表的全币种每日订单与退款笔数。",
                        )}
                      >
                        <div className="legend">
                          <span className="item">
                            <span className="swatch" style={{ background: hasUsdProceeds ? "var(--series-1)" : "var(--src-play)" }} />
                            {t("Orders", "订单数")}
                          </span>
                          <span className="item">
                            <span className="swatch" style={{ background: "var(--critical)" }} />
                            {t("Refunds", "退款数")}
                          </span>
                        </div>
                        <AreaChart
                          label={t("Orders", "订单数")}
                          points={daily.map((row) => ({
                            x: row.date.slice(5),
                            y: row.orders,
                            label: row.date,
                          }))}
                          color={hasUsdProceeds ? "var(--series-1)" : "var(--src-play)"}
                          height={225}
                          overlay={{
                            label: t("Refunds", "退款数"),
                            color: "var(--critical)",
                            points: daily.map((row) => ({
                              x: row.date.slice(5),
                              y: row.refunds,
                              label: row.date,
                            })),
                          }}
                        />
                        {!hasUsdProceeds && Object.keys(proceedsByCcy).length > 0 && (
                          <p className="foot-note">
                            {t(
                              "No USD settlements recorded; multi-currency proceeds are shown in original currency below: ",
                              "暂无 USD 结算记录；各币种原始收益见下方明细：",
                            )}
                            {formatCurrencySummary(proceedsByCcy)}
                          </p>
                        )}
                      </Card>
                    </div>
                  )}

                  {buyersDaily.length > 0 && (() => {
                    const latestBuyers = buyersDaily.at(-1)!;
                    return (
                      <Card
                        title={t("Historical 7-day buyers (first-time and repeat)", "历史 7 日买家（首购与复购）")}
                        source="play"
                        hint={t(
                          `Latest ${latestBuyers.date}: ${fmt(latestBuyers.buyers)} buyers (${fmt(latestBuyers.first_time)} first-time · ${fmt(latestBuyers.repeat)} repeat).`,
                          `最新 ${latestBuyers.date}：总买家 ${fmt(latestBuyers.buyers)} 人（首购 ${fmt(latestBuyers.first_time)} · 复购 ${fmt(latestBuyers.repeat)}）。`,
                        )}
                        info={t(
                          "Rolling 7-day unique buyers split into first-time and repeat buyers from Google Play buyers_7d reports.",
                          "来自 Google Play buyers_7d 报表的 7 日滚动独立买家趋势，拆分为首购买家与复购买家。",
                        )}
                      >
                        <div className="legend">
                          <span className="item">
                            <span className="swatch" style={{ background: "var(--src-play)" }} />
                            {t("First-time buyers", "首购买家")}
                          </span>
                          <span className="item">
                            <span className="swatch" style={{ background: "var(--series-1)" }} />
                            {t("Repeat buyers", "复购买家")}
                          </span>
                        </div>
                        <AreaChart
                          label={t("First-time buyers", "首购买家")}
                          points={buyersDaily.map((row) => ({
                            x: row.date.slice(5),
                            y: row.first_time,
                            label: row.date,
                          }))}
                          color="var(--src-play)"
                          height={225}
                          overlay={{
                            label: t("Repeat buyers", "复购买家"),
                            color: "var(--series-1)",
                            points: buyersDaily.map((row) => ({
                              x: row.date.slice(5),
                              y: row.repeat,
                              label: row.date,
                            })),
                          }}
                        />
                        <DataTable
                          open={daily.length === 0 && products.length === 0}
                          columns={[
                            t("Date", "日期"),
                            t("Buyers", "总买家"),
                            t("First-time", "首购"),
                            t("Repeat", "复购"),
                          ]}
                          rows={buyersDaily
                            .slice()
                            .reverse()
                            .slice(0, 120)
                            .map((row) => [
                              row.date,
                              fmt(row.buyers),
                              fmt(row.first_time),
                              fmt(row.repeat),
                            ])}
                        />
                        {buyersDaily.length > 120 && (
                          <p className="foot-note">
                            {t(
                              `Showing the latest 120 of ${fmt(buyersDaily.length)} days.`,
                              `仅展示最近 120 天，共 ${fmt(buyersDaily.length)} 天记录。`,
                            )}
                          </p>
                        )}
                      </Card>
                    );
                  })()}

                  {products.length > 0 && (
                    <Card
                      title={t("Products & SKUs", "商品与内购表现")}
                      source="play"
                      info={t(
                        "Aggregated orders, refunds, and proceeds per product ID in each original merchant currency.",
                        "按商品 SKU 聚合的订单数、退款数与分币种开发者收益。",
                      )}
                    >
                      <div className="scroll-x">
                        <table className="data">
                          <thead>
                            <tr>
                              <th>{t("Product", "商品")}</th>
                              <th>{t("Orders", "订单数")}</th>
                              <th>{t("Refunds", "退款数")}</th>
                              {hasProductsUsd && <th>{t("USD proceeds", "USD 收益")}</th>}
                              <th>{t("Proceeds by currency", "分币种收益")}</th>
                            </tr>
                          </thead>
                          <tbody>
                            {products.map((item) => {
                              const ccyEntries = sortedCurrencyEntries(item.proceeds_by_currency);
                              return (
                                <tr key={item.product_id || item.name}>
                                  <td style={{ overflowWrap: "anywhere" }}>
                                    <div style={{ fontWeight: 560, color: "var(--ink)" }}>
                                      {displayText(item.name || item.product_id)}
                                    </div>
                                    {item.product_id && item.product_id !== item.name && (
                                      <div style={{ fontSize: 11.5, color: "var(--ink-3)", fontFamily: "var(--mono)" }}>
                                        {item.product_id}
                                      </div>
                                    )}
                                  </td>
                                  <td>{fmt(item.orders)}</td>
                                  <td>{fmt(item.refunds)}</td>
                                  {hasProductsUsd && (
                                    <td>
                                      {item.proceeds_usd != null ? formatAmount(item.proceeds_usd, "USD") : "—"}
                                    </td>
                                  )}
                                  <td>
                                    {ccyEntries.length > 0 ? (
                                      <span style={{ display: "inline-flex", flexWrap: "wrap", gap: 6, justifyContent: "flex-end" }}>
                                        {ccyEntries.map(([ccy, amt]) => (
                                          <span className="src-chip play" key={ccy}>
                                            {ccy} {formatAmount(amt, ccy)}
                                          </span>
                                        ))}
                                      </span>
                                    ) : (
                                      "—"
                                    )}
                                  </td>
                                </tr>
                              );
                            })}
                          </tbody>
                        </table>
                      </div>
                    </Card>
                  )}

                  {daily.length > 0 && (
                    <Card
                      title={t("Daily ledger", "每日销售明细")}
                      source="play"
                      info={t(
                        "Most recent daily totals from sales/ reports with sales and merchant proceeds listed per currency.",
                        "按日倒序展示最近销售明细，销售额与商户收益按币种分列。",
                      )}
                    >
                      <DataTable
                        open={products.length === 0}
                        columns={[
                          t("Date", "日期"),
                          t("Orders", "订单数"),
                          t("Refunds", "退款数"),
                          t("Sales (by currency)", "销售额（分币种）"),
                          t("Proceeds (by currency)", "收益（分币种）"),
                        ]}
                        rows={daily
                          .slice()
                          .reverse()
                          .slice(0, 120)
                          .map((row) => [
                            row.date,
                            fmt(row.orders),
                            fmt(row.refunds),
                            formatCurrencySummary(row.sales_by_currency),
                            formatCurrencySummary(row.proceeds_by_currency),
                          ])}
                      />
                      {daily.length > 120 && (
                        <p className="foot-note">
                          {t(`Showing the latest 120 of ${fmt(daily.length)} days.`, `仅展示最近 120 天，共 ${fmt(daily.length)} 天记录。`)}
                        </p>
                      )}
                    </Card>
                  )}
                </>
              )}
            </>
          )}

          {tab === "earnings" && (
            <>
              {reconciliation.length > 0 && (
                <Card
                  title={t("Monthly reconciliation", "月度预估 vs 结算对账")}
                  source="play"
                  info={t(
                    "Compares monthly estimated sales and merchant proceeds with official settled earnings by currency. See the official transaction ledger for fees.",
                    "按月份与原币种对比预估销售额、收益及官方结算。平台费用见官方结算交易明细。",
                  )}
                >
                  <div className="scroll-x">
                    <table className="data">
                      <thead>
                        <tr>
                          <th>{t("Month", "月份")}</th>
                          <th>{t("Currency", "币种")}</th>
                          <th>{t("Est. Sales", "估算销售额")}</th>
                          <th>{t("Est. Proceeds", "估算收益")}</th>
                          <th>{t("Refunds", "退款笔数")}</th>
                          <th>{t("Sales to proceeds gap", "销售额与收益差额比例")}</th>
                          <th>{t("Official Settled", "官方结算")}</th>
                          <th>{t("Variance", "差额")}</th>
                        </tr>
                      </thead>
                      <tbody>
                        {reconciliation.map((row) => {
                          const varianceColor =
                            row.variance == null || Math.abs(row.variance) < 0.005
                              ? "var(--ink-3)"
                              : row.variance > 0
                                ? "var(--good-text)"
                                : "var(--warning)";
                          return (
                            <tr key={`${row.month}-${row.currency}`}>
                              <td style={{ whiteSpace: "nowrap" }}>{row.month}</td>
                              <td style={{ whiteSpace: "nowrap" }}>
                                <span className="src-chip play">{row.currency}</span>
                              </td>
                              <td>{row.est_sales != null ? formatAmount(row.est_sales, row.currency) : "—"}</td>
                              <td>{row.est_proceeds != null ? formatAmount(row.est_proceeds, row.currency) : "—"}</td>
                              <td>{row.est_refunds != null ? fmt(row.est_refunds) : "—"}</td>
                              <td>{row.gross_to_proceeds_gap_pct != null ? `${row.gross_to_proceeds_gap_pct.toFixed(1)}%` : "—"}</td>
                              <td>
                                {row.settled_proceeds != null
                                  ? formatAmount(row.settled_proceeds, row.currency)
                                  : "—"}
                              </td>
                              <td style={{ color: varianceColor, fontWeight: row.variance ? 600 : undefined }}>
                                {row.variance != null
                                  ? `${row.variance > 0 ? "+" : ""}${formatAmount(row.variance, row.currency)}`
                                  : "—"}
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                </Card>
              )}

              <Card
                title={t("Monthly earnings", "月度结算")}
                source="play"
                info={t(
                  "Settled payouts from Google Play earnings/ reports, sorted newest month first. Amounts are kept strictly per currency and never summed across different currencies.",
                  "来自 Google Play earnings/ 报告的月度结算金额，按最新月份倒序排列。各币种独立展示，绝不跨币种相加。",
                )}
              >
                {sortedEarnings.length > 0 ? (
                  <>
                    <p className="hint">
                      {t("Cumulative by currency", "按币种累计")} ·{" "}
                      <b>{formatCurrencySummary(earningsTotals)}</b>
                    </p>
                    <DataTable
                      open
                      columns={[t("Month", "月份"), t("Currency", "币种"), t("Amount", "结算金额")]}
                      rows={sortedEarnings.map((row) => [
                        row.month,
                        row.currency,
                        formatAmount(row.amount, row.currency),
                      ])}
                    />
                  </>
                ) : (
                  <p className="empty">
                    {t(
                      "No monthly earnings/ settlement reports recorded yet.",
                      "暂未入库月度 earnings/ 结算报表。",
                    )}
                  </p>
                )}
              </Card>
            </>
          )}

          {tab === "subscriptions" && (
            <>
              {subs.length > 0 || subsByCountry.length > 0 ? (
                <>
                  {subs.length > 0 && (
                    <div className="w-grid">
                      <Card
                        className="span-6"
                        title={t("Active subscriptions", "有效订阅趋势")}
                        source="play"
                        info={t(
                          "Daily count of active paid subscriptions from stats/subscriptions/ overview reports.",
                          "来自 stats/subscriptions/ 概览报表的每日有效订阅数。",
                        )}
                      >
                        <AreaChart
                          points={subs.map((row) => ({
                            x: row.date.slice(5),
                            y: row.active,
                            label: row.date,
                          }))}
                          color="var(--src-play)"
                          height={225}
                          zeroBased={false}
                        />
                      </Card>

                      <Card
                        className="span-6"
                        title={t("New vs. cancelled subscriptions", "新增与取消订阅")}
                        source="play"
                        info={t(
                          "Daily new subscriptions compared against cancellations.",
                          "每日新增订阅与取消订阅对比。",
                        )}
                      >
                        <div className="legend">
                          <span className="item">
                            <span className="swatch" style={{ background: "var(--series-1)" }} />
                            {t("New", "新增")}
                          </span>
                          <span className="item">
                            <span className="swatch" style={{ background: "var(--critical)" }} />
                            {t("Cancelled", "取消")}
                          </span>
                        </div>
                        <AreaChart
                          label={t("New", "新增")}
                          points={subs.map((row) => ({
                            x: row.date.slice(5),
                            y: row.new,
                            label: row.date,
                          }))}
                          color="var(--series-1)"
                          height={225}
                          overlay={{
                            label: t("Cancelled", "取消"),
                            color: "var(--critical)",
                            points: subs.map((row) => ({
                              x: row.date.slice(5),
                              y: row.cancelled,
                              label: row.date,
                            })),
                          }}
                        />
                      </Card>
                    </div>
                  )}

                  {subsByCountry.length > 0 && (
                    <Card
                      title={t("Subscriptions by country", "分国家活跃订阅")}
                      source="play"
                      info={t(
                        "Active subscriptions show the latest snapshot per country; new and cancelled counts are summed over the last 30 days.",
                        "活跃订阅为各国家/地区最新快照存量；新增与取消订阅为近 30 天累计。",
                      )}
                    >
                      <div className="w-grid" style={{ marginBottom: 0 }}>
                        <div className="span-5">
                          <h4 className="sub">{t("Active subscriptions (top 10)", "活跃订阅 Top 10")}</h4>
                          <BarsH
                            items={subsByCountry.slice(0, 10).map((row) => ({
                              name: formatCountryLabel(row.country),
                              value: row.active,
                            }))}
                            color="var(--src-play)"
                          />
                        </div>
                        <div className="span-7">
                          <DataTable
                            open
                            columns={[
                              t("Country", "国家 / 地区"),
                              t("Active", "活跃订阅"),
                              t("New (30d)", "新增（30 日）"),
                              t("Cancelled (30d)", "取消（30 日）"),
                            ]}
                            rows={subsByCountry.map((row) => [
                              formatCountryLabel(row.country),
                              fmt(row.active),
                              fmt(row.new),
                              fmt(row.cancelled),
                            ])}
                          />
                        </div>
                      </div>
                    </Card>
                  )}

                  {subs.length > 0 && (
                    <Card
                      title={t("Daily subscription log", "每日订阅记录")}
                      source="play"
                    >
                      <DataTable
                        open={subs.length <= 31}
                        columns={[
                          t("Date", "日期"),
                          t("Active", "有效订阅"),
                          t("New", "新增"),
                          t("Cancelled", "取消"),
                          t("Net", "净变动"),
                        ]}
                        rows={subs
                          .slice()
                          .reverse()
                          .slice(0, 120)
                          .map((row) => {
                            const net = row.new - row.cancelled;
                            return [
                              row.date,
                              fmt(row.active),
                              fmt(row.new),
                              fmt(row.cancelled),
                              `${net > 0 ? "+" : ""}${fmt(net)}`,
                            ];
                          })}
                      />
                    </Card>
                  )}
                </>
              ) : (
                <Card title={t("Subscriptions", "订阅趋势")} source="play">
                  <p className="empty">
                    {t(
                      "No stats/subscriptions/ reports recorded yet.",
                      "暂未入库 stats/subscriptions/ 订阅报表。",
                    )}
                  </p>
                </Card>
              )}
            </>
          )}
        </>
      )}
    </>
  );
}
