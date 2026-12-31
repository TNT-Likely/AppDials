import { useCallback, useEffect, useState, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { adminMessage } from "../admin/messages";
import { api } from "../api";
import { fmt } from "../data";
import { demo } from "../demo/mode";
import { locale, t, displayText } from "../i18n";
import { DataTable, Card, Drawer } from "./ui";
import { Select } from "./controls";
import { TableSkeleton } from "./Loading";
import AppStoreServerTools from "./AppStoreServerTools";
import { useRefreshRuns } from "./useRefreshRuns";
import "./data-catalog.css";

type Provider = "apple" | "play" | "github";
type Scalar = string | number | boolean | null;

interface Dataset {
  id: string;
  key: string;
  name: string;
  provider: Provider;
  collector: string | null;
  status: string;
  through: string | null;
  last_checked: string | null;
  last_success: string | null;
  record_count: number;
  detail: string | null;
  mode: "api" | "import" | "event";
  can_refresh: boolean;
  import_fields?: string[];
}

interface Page {
  columns: string[];
  rows: Record<string, Scalar>[];
  total: number;
}

const SOURCES = { apple: "App Store", play: "Google Play", github: "GitHub" };
const STATUS: Record<string, string> = {
  ok: t("Available", "有数据"), waiting: t("Awaiting data", "待出报"),
  denied: t("Access required", "缺少权限"), rate_limited: t("Rate limited", "已限流"),
  error: t("Failed", "失败"), failed: t("Failed", "失败"), partial: t("Partial", "部分可用"),
  late: t("Delayed", "迟报"), disabled: t("Disabled", "已停用"), running: t("Refreshing", "采集中"),
  unsupported: t("Unavailable", "当前不可用"),
};
const MODES = { api: "API", import: t("Report import", "报表导入"), event: t("Events", "事件") };
const LABELS: Record<string, string> = {
  apple_subscription_event: t("Subscription events by source", "订阅事件与下载来源"),
  apple_subscription_state: t("Subscription states by source", "订阅状态与下载来源"),
  apple_purchases_detail: t("Purchase attribution", "内购来源明细"),
  apple_retention_messaging: t("Retention messaging", "取消挽回表现"),
  apple_review_submissions: t("App Review submissions", "App 审核提交"),
  apple_win_back_eligibility: t("Win-back eligibility", "回流优惠资格"),
  apple_testflight: t("TestFlight builds", "TestFlight 构建"),
  apple_performance_overviews: t("Performance overview", "性能概览"),
  play_release_lifecycle: t("Play review and release stages", "Play 审核与发布状态"),
  play_voided_purchases: t("Voided purchases", "已撤销交易"),
  play_financial_transactions: t("Financial transaction breakdown", "结算交易明细"),
  play_subscriptions_plans: t("Subscription base plans and offers", "订阅基础方案和优惠"),
  play_historic_buyers: t("Historical buyers", "历史买家报表"),
  github_release_assets: t("Release assets", "发布资产"),
  github_release_windows: t("Release downloads by observation window", "按观察期统计的资产下载"),
  github_actions: t("GitHub Actions runs", "GitHub Actions 执行记录"),
  github_sponsors: "GitHub Sponsors",
  github_packages: "GitHub Packages",
};
const PAGE_SIZE = 25;

function name(dataset: Dataset) {
  return LABELS[dataset.key] ?? displayText(dataset.name);
}

function clock(value: string | null) {
  if (!value) return "—";
  return new Date(value).toLocaleString(locale, { dateStyle: "short", timeStyle: "short" });
}

export function CatalogLink({ app, provider, collector, dataset, children }: {
  app?: string; provider: Provider; collector?: string; dataset?: string; children: ReactNode;
}) {
  if (!app) return null;
  const query = new URLSearchParams({ app, tab: "catalog", platform: provider });
  if (collector) query.set("source", collector);
  if (dataset) query.set("dataset", dataset);
  return <Link className="btn" to={`/health?${query}`}>{children}</Link>;
}

function ImportReport({ app, dataset, changed }: { app: string; dataset: Dataset; changed: () => void }) {
  type ImportResult = { rows: number; total: number; from: string; through: string };
  const [file, setFile] = useState<File>();
  const [preview, setPreview] = useState<ImportResult>();
  const [pending, setPending] = useState(false);
  const [feedback, setFeedback] = useState("");
  const [error, setError] = useState("");

  async function upload(confirm: boolean) {
    if (!file || pending) return;
    setPending(true);
    setError("");
    setFeedback("");
    try {
      const form = new FormData();
      form.set("file", file);
      const query = new URLSearchParams({ app, dataset: dataset.key, preview: String(!confirm) });
      const result = await api<ImportResult>(`/api/data/catalog/import?${query}`, {
        method: "POST", body: form, headers: {},
      });
      if (confirm) {
        setPreview(undefined);
        setFeedback(t(`Imported ${fmt(result.rows)} rows. Archive total: ${fmt(result.total)}.`,
          `已导入 ${fmt(result.rows)} 行，现有归档共 ${fmt(result.total)} 行。`));
        changed();
      } else {
        setPreview(result);
      }
    } catch (err) {
      setError(adminMessage((err as Error).message));
    } finally {
      setPending(false);
    }
  }

  return (
    <section className="catalog-import">
      <label htmlFor={`import-${dataset.key}`}>{t("Choose an aggregate CSV or JSON report", "选择汇总后的 CSV 或 JSON 报表")}</label>
      <p className="hint"><code>{dataset.import_fields?.join(", ")}</code></p>
      <div className="catalog-actions">
        <input type="file" id={`import-${dataset.key}`} accept=".csv,.json" disabled={pending} onChange={event => {
          setFile(event.currentTarget.files?.[0]);
          setError("");
          setFeedback("");
          setPreview(undefined);
        }} />
        <button className="btn" type="button" disabled={!file || pending} onClick={() => void upload(false)}>
          {t("Preview import", "预览导入")}
        </button>
      </div>
      {preview && (
        <div className="catalog-actions">
          <span>{fmt(preview.rows)} {t("rows", "行")} · {preview.from} – {preview.through}</span>
          <button className="btn primary" type="button" disabled={pending} onClick={() => void upload(true)}>
            {t("Import", "确认导入")}
          </button>
        </div>
      )}
      {feedback && <p role="status">{feedback}</p>}
      {error && <p role="alert" className="repair-error">{error}</p>}
    </section>
  );
}

function DatasetDetails({ app, dataset, changed }: { app: string; dataset: Dataset; changed: () => void }) {
  const [page, setPage] = useState<Page>();
  const [offset, setOffset] = useState(0);
  const [revision, setRevision] = useState(0);
  const [error, setError] = useState("");
  const { busy, refresh, tracking, error: refreshError, results } = useRefreshRuns(app, dataset.collector ?? undefined);
  const query = new URLSearchParams({ app, dataset: dataset.id }).toString();
  const reload = useCallback(() => {
    setOffset(0);
    setRevision(value => value + 1);
    changed();
  }, [changed]);

  useEffect(() => {
    if (results.length > 0) reload();
  }, [results, reload]);

  useEffect(() => {
    const controller = new AbortController();
    setPage(undefined);
    setError("");
    api<Page>(`/api/data/catalog/records?${query}&offset=${offset}&limit=${PAGE_SIZE}`,
      { signal: controller.signal }).then(value => {
      if (!controller.signal.aborted) setPage(value);
    }, (err: Error) => {
      if (!controller.signal.aborted) setError(err.message);
    });
    return () => controller.abort();
  }, [query, offset, revision]);

  return (
    <>
      <p>{SOURCES[dataset.provider]} · {MODES[dataset.mode]} · {STATUS[dataset.status] ?? dataset.status}</p>
      <p className="hint">{t("Data through", "数据截至")} {dataset.through ?? "—"} · {t("Collector last succeeded", "采集器最近成功")} {clock(dataset.last_success)}</p>
      {dataset.detail && <p className="hint">{adminMessage(dataset.detail)}</p>}
      <div className="catalog-actions">
        {dataset.can_refresh && !demo && (
          <button className="btn" type="button" disabled={busy} onClick={refresh}>
            {busy ? t("Refreshing…", "刷新中…") : tracking ? t("Check progress", "查看进度") : t("Refresh now", "立即刷新")}
          </button>
        )}
        {dataset.record_count > 0 && !demo && ["csv", "json"].map(format => (
          <a className="btn" key={format} download href={`/api/data/catalog/records?${query}&format=${format}`}>
            {format.toUpperCase()}
          </a>
        ))}
      </div>
      {refreshError && <p role="alert" className="repair-error">{refreshError}</p>}
      {results.length > 0 && <p role="status"><Link to="/admin/runs">
        {t("Refresh finished · Run history", "刷新结束 · 查看执行记录")}
      </Link></p>}
      {dataset.mode === "import" && !demo && <ImportReport app={app} dataset={dataset} changed={reload} />}
      {dataset.key === "apple_server_events" && !demo && <AppStoreServerTools app={app} changed={reload} />}
      {error && <p role="alert" className="repair-error">{error}</p>}
      {!page && !error && <TableSkeleton rows={4} cols={3} />}
      {page && (page.rows.length > 0 ? (
        <>
          <DataTable open columns={page.columns.map(displayText)}
            rows={page.rows.map(row => page.columns.map(column => {
              const value = row[column];
              return value == null ? "—" : typeof value === "number" ? fmt(value) : String(value);
            }))} />
          <div className="catalog-actions">
            <button className="btn" type="button" disabled={offset === 0}
              onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}>{t("Previous", "上一页")}</button>
            <span>{offset + 1}–{offset + page.rows.length} / {page.total}</span>
            <button className="btn" type="button" disabled={offset + page.rows.length >= page.total}
              onClick={() => setOffset(offset + PAGE_SIZE)}>{t("Next", "下一页")}</button>
          </div>
        </>
      ) : <p className="empty">{t("No detail rows available for this data set.", "该数据集暂无可查看的明细。")}</p>)}
    </>
  );
}

export default function DataCatalog({ app }: { app: string }) {
  const [params, setParams] = useSearchParams();
  const [entries, setEntries] = useState<Dataset[]>();
  const [error, setError] = useState("");
  const [revision, setRevision] = useState(0);
  const changed = useCallback(() => setRevision(value => value + 1), []);
  const [filter, setFilter] = useState("");
  const platform = params.get("platform") ?? "";
  const collector = params.get("source") ?? "";
  const dataset = entries?.find(entry => entry.id === params.get("dataset"));
  const rows = (entries ?? []).filter(entry => (!platform || entry.provider === platform)
    && (!collector || entry.collector === collector)
    && (!filter || `${entry.name} ${name(entry)} ${entry.key}`.toLowerCase().includes(filter.trim().toLowerCase())));

  function update(values: Record<string, string>) {
    const next = new URLSearchParams(params);
    for (const [key, value] of Object.entries(values)) {
      if (value) next.set(key, value);
      else next.delete(key);
    }
    setParams(next, { replace: true });
  }

  useEffect(() => {
    const controller = new AbortController();
    setError("");
    api<{ datasets: Dataset[] }>(`/api/data/catalog?${new URLSearchParams({ app })}`, {
      signal: controller.signal,
    }).then(result => {
      if (!controller.signal.aborted) setEntries(result.datasets);
    }, (err: Error) => {
      if (!controller.signal.aborted) setError(err.message);
    });
    return () => controller.abort();
  }, [app, revision]);

  return (
    <>
      <Card title={t("Data catalog", "数据目录")} action={
        <div className="catalog-actions">
          <Select aria-label={t("Source platform", "平台")} value={platform}
            options={[{ value: "", label: t("All platforms", "全部平台") },
              ...Object.entries(SOURCES).map(([value, label]) => ({ value, label }))]}
            onChange={value => update({ platform: value, source: "", dataset: "" })} />
          <input className="ui-field" type="search" aria-label={t("Search data sets", "搜索数据集")}
            placeholder={t("Search data sets", "搜索数据集")} value={filter} onChange={e => setFilter(e.target.value)} />
          {collector && <button className="btn" type="button" onClick={() => update({ source: "" })}>
            {t("Clear collector filter", "清除采集器筛选")}
          </button>}
        </div>
      }>
        {error && <p role="alert" className="repair-error">{error}{" "}
          <button type="button" className="btn" onClick={changed}>{t("Retry", "重试")}</button></p>}
        {!entries && !error && <TableSkeleton rows={7} cols={5} />}
        {entries && (rows.length > 0 ? <DataTable open
          columns={[t("Data set", "数据集"), t("Platform", "平台"), t("Status", "状态"),
            t("Data through", "数据截至"), t("Last checked", "最近采集"), t("Last success", "最近成功")]}
          rows={rows.map(entry => [
            <button className="catalog-data-link" type="button" key={entry.id}
              onClick={() => update({ dataset: entry.id })}>{name(entry)}</button>,
            SOURCES[entry.provider], STATUS[entry.status] ?? entry.status,
            entry.through ?? "—", clock(entry.last_checked), clock(entry.last_success),
          ])} /> : <p className="empty">{t("No matching data sets.", "暂无匹配的数据集。")}</p>)}
      </Card>
      {dataset && (
        <Drawer open title={name(dataset)} onClose={() => update({ dataset: "" })}>
          <DatasetDetails key={dataset.id} app={app} dataset={dataset} changed={changed} />
        </Drawer>
      )}
    </>
  );
}
