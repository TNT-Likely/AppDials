import { useEffect, useState } from "react";
import { api } from "../api";
import { t } from "../i18n";
import { Card, DataTable, PageTabs } from "./ui";
import { CatalogLink } from "./DataCatalog";
import { TableSkeleton } from "./Loading";

type Provider = "apple" | "play" | "github";
type Entry = { id: string; title: string; columns: [string, string][] };
const PIPELINE: Record<Provider, Entry[]> = {
  apple: [
    { id: "apple.extended:apple_testflight", title: "TestFlight", columns: [
      ["version", t("Version", "版本")], ["build", t("Build", "构建")],
      ["processing_state", t("Processing state", "处理状态")], ["uploaded_at", t("Uploaded", "上传时间")],
    ] },
    { id: "apple.extended:apple_review_submissions", title: t("App Review", "App Store 审核"), columns: [
      ["version", t("Version", "版本")], ["platform", t("Platform", "平台")],
      ["status", t("State", "状态")], ["submitted_at", t("Submitted", "送审时间")],
    ] },
  ],
  play: [
    { id: "play.publisher:play_release_lifecycle", title: t("Track reviews", "Play 轨道审核"), columns: [
      ["release_name", t("Release", "版本")], ["track", t("Track", "轨道")],
      ["version_codes", "Version code"], ["lifecycle_state", t("State", "状态")],
      ["observed_at", t("Observed", "观测时间")],
    ] },
  ],
  github: [
    { id: "github.extended:github_actions", title: "GitHub Actions", columns: [
      ["repository", t("Repository", "仓库")], ["workflow", t("Workflow", "工作流")],
      ["conclusion", t("Conclusion", "结果")], ["commit", "Commit"], ["created_at", t("Started", "开始时间")],
    ] },
    { id: "github.extended:github_deployments", title: t("Deployments", "部署"), columns: [
      ["repository", t("Repository", "仓库")], ["environment", t("Environment", "环境")],
      ["deployment_state", t("State", "状态")], ["commit", "Commit"], ["created_at", t("Created", "创建时间")],
    ] },
  ],
};
type Result = { rows: Record<string, unknown>[]; error?: string };

function Feed({ app, provider }: { app: string; provider: Provider }) {
  const entries = PIPELINE[provider];
  const [results, setResults] = useState<Result[]>();

  useEffect(() => {
    const controller = new AbortController();
    Promise.all(entries.map(entry => api<Result>(`/api/data/catalog/records?${new URLSearchParams({
      app, dataset: entry.id, limit: "6",
    })}`, { signal: controller.signal }).catch((error: Error) => ({ rows: [], error: error.message })))).then(data => {
      if (!controller.signal.aborted) setResults(data);
    });
    return () => controller.abort();
  }, [app, entries]);

  return entries.map((entry, index) => (
    <section key={entry.id} className="catalog-import">
      <div className="catalog-actions">
        <strong>{entry.title}</strong>
        <CatalogLink app={app} provider={provider} dataset={entry.id}>{t("Details", "详情")}</CatalogLink>
      </div>
      {!results ? <TableSkeleton rows={3} cols={entry.columns.length} />
        : results[index].error ? <p className="repair-error" role="alert">{results[index].error}</p>
        : results[index].rows.length === 0 ? <p className="empty">{t("Awaiting source data.", "等待来源数据。")}</p>
        : <DataTable open columns={entry.columns.map(([, label]) => label)}
          rows={results[index].rows.map(row => entry.columns.map(([key]) => {
            const value = String(row[key] ?? "—");
            if (key === "commit") return value.slice(0, 12);
            return value;
          }))} />}
    </section>
  ));
}

export default function ReleasePipeline({ app, providers }: { app: string; providers: Provider[] }) {
  const [expanded, setExpanded] = useState(false);
  const [provider, setProvider] = useState<Provider>(providers[0]);
  if (!providers.length) return null;
  return <Card title={t("Builds and review", "构建与审核")} action={
    <button className="btn" type="button" aria-expanded={expanded} onClick={() => setExpanded(open => !open)}>
      {expanded ? t("Hide pipeline", "收起进度") : t("View pipeline", "查看进度")}
    </button>
  }>
    {expanded && <>
      <PageTabs<Provider> ariaLabel={t("Release source", "发布来源")} value={provider} onChange={setProvider}
        items={providers.map(key => ({ key, label: { apple: "App Store", play: "Google Play", github: "GitHub" }[key] }))} />
      <Feed key={provider} app={app} provider={provider} />
    </>}
  </Card>;
}
