import { useEffect, useState } from "react";
import { api } from "../api";
import { fmt } from "../data";
import { displayText, locale, t } from "../i18n";
import { CatalogLink } from "./DataCatalog";
import { Select } from "./controls";
import { TableSkeleton } from "./Loading";
import { Card, DataTable } from "./ui";

type Report = "events" | "states" | "purchases" | "retention" | "win_back";
type Row = Record<string, string | number | boolean | null>;
type Page = { rows: Row[] };

const PAGE_SIZE = 100;
const PREVIEW_SIZE = 12;
const currency = new Intl.NumberFormat(locale, { style: "currency", currency: "USD" });

function label(value: Row[string] | undefined) {
  return typeof value === "string" && value ? displayText(value) : "—";
}

function amount(value: Row[string] | undefined, money: boolean) {
  const numeric = typeof value === "string" && value.trim() ? Number(value) : value;
  if (typeof numeric !== "number" || !Number.isFinite(numeric)) return "—";
  return money ? currency.format(numeric) : fmt(numeric);
}

const REPORTS: Record<Report, {
  key: string; label: string; columns: string[]; cells: (row: Row) => string[]; info: string;
}> = {
  events: {
    key: "apple_subscription_event",
    label: t("Lifecycle events", "订阅生命周期"),
    columns: [t("Download source", "下载来源"), t("Campaign", "推广活动"), t("Product", "订阅商品"),
      t("Region", "地区"), t("Event", "事件"), t("Events", "次数")],
    cells: row => [label(row.source), label(row.campaign), label(row.subscription), label(row.territory),
      label(row.event_type ?? row.event_group), amount(row.count, false)],
    info: t("Apple reports acquisition sources and subsequent subscription events.",
      "Apple 按应用下载来源提供后续订阅事件。"),
  },
  states: {
    key: "apple_subscription_state",
    label: t("Subscription states", "订阅存量"),
    columns: [t("Download source", "下载来源"), t("Campaign", "推广活动"), t("Product", "订阅商品"),
      t("Region", "地区"), t("Subscription state", "订阅状态"), t("Subscriptions", "订阅数")],
    cells: row => [label(row.source), label(row.campaign), label(row.subscription), label(row.territory),
      label(row.subscription_state), amount(row.count, false)],
    info: t("Counts reflect Apple's snapshot for the report date.",
      "订阅数取自 Apple 在报表日期的存量快照。"),
  },
  purchases: {
    key: "apple_purchases_detail",
    label: t("Purchases by download source", "按下载来源的购买明细"),
    columns: [t("Download source", "下载来源"), t("Campaign", "推广活动"), t("Product", "商品"),
      t("Region", "地区"), t("Net purchases", "净购买笔数"), t("Est. proceeds", "预估收益"),
      t("Paying users in row", "本行付费用户")],
    cells: row => [label(row.source), label(row.campaign), label(row.product), label(row.territory),
      amount(row.purchases, false), amount(row.proceeds_usd, true), amount(row.paying_users_in_row, false)],
    info: t("Proceeds are USD estimates. Paying users are counted within each Apple report row and may appear in multiple rows.",
      "收益为美元估算值。同一付费用户可能出现在多行，人数以 Apple 当行统计为准。"),
  },
  retention: {
    key: "apple_retention_messaging",
    label: t("Retention messages", "取消挽留消息"),
    columns: [t("Message", "消息"), t("Current subscription", "当前订阅"),
      t("Region", "地区"), t("Event", "事件"), t("Events", "次数")],
    cells: row => [label(row.message), label(row.subscription), label(row.territory),
      label(row.event), amount(row.count, false)],
    info: t("Apple reports interactions with configured messages during subscription cancellation.",
      "Apple 提供已配置挽留消息在取消订阅流程中的互动次数。"),
  },
  win_back: {
    key: "apple_win_back_eligibility",
    label: t("Win-back eligibility", "订阅回流资格"),
    columns: [t("Product", "订阅商品"), t("Region", "地区"), t("Months subscribed", "已付费月数"),
      t("Months since churn", "距流失月数"), t("Churned subscriptions", "已流失订阅")],
    cells: row => [label(row.subscription), label(row.territory), amount(row.paid_tenure_months, false),
      amount(row.months_since_churn, false), amount(row.churned_subscriptions, false)],
    info: t("Apple's churned subscription snapshot estimates the audience eligible for win-back offers.",
      "Apple 的流失订阅快照用于估算符合回流优惠资格的人群。"),
  },
};

function ReportTable({ app, report }: { app: string; report: Report }) {
  const spec = REPORTS[report];
  const dataset = (report === "win_back" ? "apple.win_back:" : "apple.extended:") + spec.key;
  const [page, setPage] = useState<Page>();
  const [error, setError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    const query = new URLSearchParams({ app, dataset, limit: String(PAGE_SIZE) });
    api<Page>("/api/data/catalog/records?" + query, { signal: controller.signal }).then(
      result => { if (!controller.signal.aborted) setPage(result); },
      err => { if (!controller.signal.aborted) setError(err.message); },
    );
    return () => controller.abort();
  }, [app, dataset]);

  const newest = page?.rows.find(row => typeof row.date === "string");
  const period = newest?.period ?? "daily";
  const preview = page?.rows.filter(row => row.date === newest?.date
    && (row.period ?? "daily") === period && row.variant === newest?.variant).slice(0, PREVIEW_SIZE) ?? [];
  const grain = period === "weekly" ? t("Week of", "周开始于")
    : period === "monthly" ? t("Month of", "月开始于") : t("Report date", "报表日期");

  return <Card title={spec.label} info={spec.info} source="ios"
    action={<CatalogLink app={app} provider="apple" dataset={dataset}>
      {t("Report details", "报表详情")}
    </CatalogLink>}>
    {!page && !error && <TableSkeleton rows={4} cols={spec.columns.length} />}
    {error && <p className="repair-error" role="alert">{error}</p>}
    {page && (!newest || preview.length === 0) && <p className="empty">
      {t("No report rows available. Check Data health for access and report status.",
        "暂无报表行。可在数据健康查看授权和出报状态。")}
    </p>}
    {newest && preview.length > 0 && <>
      <p className="hint">
        {grain} {String(newest.date)}
        {preview.some(row => row.provisional) && <> · {t("Includes preliminary rows", "含待确认数据")}</>}
        {" · "}{t("Latest report preview", "最新报表节选")}
      </p>
      <DataTable open columns={spec.columns} rows={preview.map(spec.cells)} />
    </>}
  </Card>;
}

export default function AppleChannelCommerce({ app, mode }: { app: string; mode: "purchases" | "subscriptions" }) {
  const [report, setReport] = useState<Exclude<Report, "purchases">>("events");
  const active = mode === "purchases" ? "purchases" : report;
  const subscriptionReports = ["events", "states", "retention", "win_back"] as const;
  return <>
    {mode === "subscriptions" && (
      <div className="commerce-toolbar">
        <h2>{t("Subscription attribution", "渠道归因与订阅挽留")}</h2>
        <Select aria-label={t("Subscription attribution report", "订阅归因报表")} value={report}
          options={subscriptionReports.map(value => ({ value, label: REPORTS[value].label }))}
          onChange={value => setReport(value as typeof report)} />
      </div>
    )}
    <ReportTable key={app + "/" + active} app={app} report={active} />
  </>;
}
