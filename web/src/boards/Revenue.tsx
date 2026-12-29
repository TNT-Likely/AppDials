import { Fragment, useState } from "react";
import { AreaChart } from "../components/charts";
import { Coverage, useComparisonPeriod } from "../components/ComparisonPeriod";
import { Icon } from "../components/Icon";
import { Card, DataTable, InfoTip } from "../components/ui";
import { demo } from "../demo/mode";
import { fmt, useMetrics } from "../data";
import { displayText, locale, t } from "../i18n";
import type { ProductDay, PurchaseAmounts } from "../types";

const currency = new Intl.NumberFormat(locale, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const money = (value: number | null | undefined) => value == null ? "—" : currency.format(value);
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
  const exportApp = demo ? undefined : d.app.key;
  const data = d.purchases;
  const days = data.daily;
  const period = useComparisonPeriod(days);
  const { start, end, current, previous } = period;
  const byDate = new Map(days.map(day => [day.date, day]));
  const rows = days.filter(row => row.date >= start && row.date <= end);
  const prior = days.filter(row => row.date >= previous[0] && row.date < start);
  const products = data.products.filter(row => row.date >= start && row.date <= end);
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

  if (!days.length) return <Card title={t("App Store revenue", "App Store 收入")} source="ios">
    <p className="empty">{t("Waiting for the first App Store Purchases report. Check Apple Analytics under Data health.",
      "等待首份 App Store 购买报表。可在「数据健康」中查看 Apple Analytics 接入状态。")}</p>
  </Card>;

  const hasAllReports = data.methods.length > 0 || (!data.has_product_detail && data.items.length > 0);

  return <>
    <div className="platform-subnav">
      <div className="platform-subnav-left">
        <span className="src-chip ios">App Store Connect · USD</span>
        <InfoTip text={t(
          "Estimates in USD from App Store Purchases, including refunds and adjustments.",
          "来自 App Store 购买报表，金额为美元估算值，已计入退款与调整。",
        )} />
      </div>
    </div>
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
  </>;
}
