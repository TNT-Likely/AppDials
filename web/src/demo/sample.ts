import type { Report } from "../reports/ReportsPage";
import { t } from "../i18n";
import { demoInbox } from "./inbox";

type Daily = Record<string, string | number | boolean | null>;
type Release = { source: "ios" | "play"; version: string; date: string };
type Snapshot = {
  boards: Record<string, object> & { releases: { retrospective: Release[] } };
  daily: Daily[];
  observations: Record<string, unknown>;
  reports: Record<string, Report>;
  catalog?: { datasets: unknown[] };
  catalog_records?: Record<string, { columns: string[]; rows: Daily[]; total: number }>;
};
type Index = {
  apps: unknown[];
  portfolio: unknown;
  inbox: Parameters<typeof demoInbox>[0];
  periods: Record<string, unknown[]>;
};

// Vite resolves only the bundled fixtures, even for a hand-edited app query.
const files = import.meta.glob<string>("./*.json", { query: "?url", import: "default", eager: true });
const cache = new Map<string, Promise<unknown>>();
function fixture<T>(name: string): Promise<T> {
  const url = files["./" + name + ".json"];
  if (!url) throw new Error(t("Unknown sample app", "没有这个示例应用"));
  if (!cache.has(url)) {
    cache.set(url, fetch(url, { credentials: "omit" }).then(response => {
      if (!response.ok) throw new Error(t("Sample unavailable", "示例暂不可用"));
      return response.json();
    }).catch(error => {
      cache.delete(url);
      throw error;
    }));
  }
  return cache.get(url) as Promise<T>;
}

export async function demoDaily(appKey: string) {
  return (await fixture<Snapshot>(appKey)).daily;
}

export async function demoReleases(appKey: string) {
  return (await fixture<Snapshot>(appKey)).boards.releases.retrospective;
}

function preview(report: Report, selection: { sections: string[]; include_trends: boolean }) {
  const trendGroup: Record<string, string> = {
    downloads: "ios_downloads", installs: "ios_installs", deletes: "ios_installs",
    ios_active: "ios_activity", sessions: "ios_activity", impressions: "ios_visibility",
    play_installs: "play_installs", play_active: "play_installs",
  };
  const visible = new Set(selection.sections);
  const sections = report.sections.filter(row => visible.has(row.key)).map(row => ({
    ...row, note: row.source === "play" ? row.note : "",
    rows: row.rows.map(value => ({ ...value, note: undefined })),
  }));
  const trends = report.trends.filter(item => selection.include_trends && visible.has(trendGroup[item.key]));
  return { revision: "demo", report: { ...report, sections, trends, insights: [], daily: undefined } };
}

export async function sampleRequest(path: string, init?: RequestInit) {
  const url = new URL(path, location.origin);
  const route = url.pathname.slice("/api/".length);
  const q = url.searchParams;
  const index = await fixture<Index>("index");
  if (route === "inbox") return demoInbox(index.inbox, url, init);
  if (route === "inbox/templates" && (!init?.method || init.method === "GET")) {
    return {
      templates: [
        { id: "thanks", title: t("Thank you", "感谢支持"), body: t("Thanks for the review! We appreciate your support.", "感谢你的评价与支持，我们会继续打磨产品。") },
        { id: "investigating", title: t("Investigating", "正在排查"), body: t("Sorry for the trouble. We are investigating this issue and will ship a fix soon.", "很抱歉带来不便，我们正在定位该问题，将尽快发布修复版本。") },
      ],
    };
  }
  if (route === "releases/diagnostic-logs" && (!init?.method || init.method === "GET")) {
    return {
      signature_id: q.get("signature_id") ?? "sig-demo",
      sample: true,
      logs: [
        {
          version: "2.4.0",
          build: "2401",
          os_version: "iOS 18.2",
          device: "iPhone16,1",
          termination_reason: "Main thread unresponsive > 2000ms",
          frames: [
            "OrbitNotes :: SyncEngine.flushPendingBatch() (+148)",
            "OrbitNotes :: SQLiteStore.commitTransaction() (+64)",
            "libsqlite3.dylib :: sqlite3_step (+412)",
            "UIKitCore :: -[UIApplication _runWithMainScene:] (+96)",
          ],
        },
      ],
    };
  }
  if (route === "releases/events" && (!init?.method || init.method === "GET") && q.has("app")) {
    const data = await fixture<Snapshot & { events?: unknown[] }>(q.get("app")!);
    return data.events ?? [];
  }
  if (route === "aso/keywords" && (!init?.method || init.method === "GET") && q.has("app")) {
    const data = await fixture<Snapshot>(q.get("app")!);
    const aso = (data.boards.acquisition as { aso_ranks?: { countries?: string[]; keywords_config?: string[] } } | undefined)?.aso_ranks;
    return {
      app: q.get("app"),
      countries: aso?.countries ?? ["cn", "us"],
      keywords: aso?.keywords_config ?? [],
    };
  }
  if (route === "boards/apps") return index.apps;
  if (route === "portfolio") return index.portfolio;
  if (route === "reports/periods") return index.periods[q.get("cadence")!];
  const lang = q.get("lang");
  if (route === "reports/shares/preview") {
    const selection = JSON.parse(String(init?.body));
    const data = await fixture<Snapshot>(selection.app);
    return preview(data.reports[`reports/${selection.cadence}/${selection.period}/${lang}`], selection);
  }
  if (route === "reports/shares" && !init?.method) return { links: [], legacy_until: null };
  if (!init?.method && q.has("app")) {
    const data = await fixture<Snapshot>(q.get("app")!);
    if (route === "data/catalog") return data.catalog ?? { datasets: [] };
    if (route === "data/catalog/records") {
      const records = data.catalog_records?.[q.get("dataset") ?? ""] ?? { columns: [], rows: [], total: 0 };
      const offset = Number(q.get("offset") ?? 0);
      const limit = Number(q.get("limit") ?? 25);
      return { ...records, rows: records.rows.slice(offset, offset + limit) };
    }
    if (route.startsWith("boards/")) return { ...data.boards.meta, ...data.boards[route.slice(7)] };
    if (route === "releases/observation") {
      return data.observations[[q.get("source"), q.get("version"), q.get("days")].join("/")];
    }
    const report = data.reports[route + "/" + lang];
    if (report) return report;
  }
  throw new Error(t("Available on your own installation.", "请在自托管实例中使用此功能。"));
}
