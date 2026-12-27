import { api } from "../api";
import type { BoardApp, Retrospective } from "../types";

export type Release = Pick<Retrospective, "source" | "version" | "date">;
export type Story = "month" | "year" | "release" | "milestone" | "github" | "portfolio";
export type Language = "en" | "zh";
export type Field = keyof typeof titles;
type Day = Record<string, string | number | boolean | null>;
type Source = { app: BoardApp; rows: Map<string, Day> };

export const stories = {
  month: { en: "Monthly recap", zh: "月度回顾" },
  year: { en: "Year in review", zh: "年度回顾" },
  release: { en: "Release recap", zh: "版本复盘" },
  milestone: { en: "Milestone", zh: "里程碑" },
  github: { en: "Open source", zh: "开源回顾" },
  portfolio: { en: "All apps", zh: "全部应用" },
};

const boardTitles = {
  ios_downloads: { en: "iOS first-time downloads", zh: "iOS 首次下载" },
  play_installs: { en: "Play device installs", zh: "Play 设备安装" },
  github_stars: { en: "GitHub stars", zh: "GitHub Star" },
  ios_proceeds_usd: { en: "iOS proceeds · USD", zh: "iOS 收益 · 美元" },
  ios_sessions: { en: "iOS sessions", zh: "iOS 会话" },
  play_active_devices: { en: "Play active devices", zh: "Play 活跃设备" },
};

// Keep the connected dashboard's selection independent of local import fields.
export const fields = Object.keys(boardTitles) as (keyof typeof boardTitles)[];
export const titles = {
  ...boardTitles,
  ios_redownloads: { en: "iOS redownloads", zh: "iOS 重新下载" },
  ios_updates: { en: "iOS updates", zh: "iOS 更新" },
  play_uninstalls: { en: "Play uninstalls", zh: "Play 卸载" },
  play_updates: { en: "Play updates", zh: "Play 更新" },
};

export const today = () => new Date().toISOString().slice(0, 10);
const dayMs = 86_400_000;
export const shift = (date: string, n: number) =>
  new Date(Date.parse(date) + n * dayMs).toISOString().slice(0, 10);

export function period(start: string, end: string) {
  const length = Math.round((Date.parse(end) - Date.parse(start)) / dayMs) + 1;
  return { start, end, length, previous: shift(start, -length) };
}

export type Period = ReturnType<typeof period>;

export async function releases(appKey: string, demo: boolean, signal: AbortSignal): Promise<Release[]> {
  if (demo) return (await import("../demo/sample")).demoReleases(appKey);
  const result = await api<{ retrospective: Release[] }>(
    `/api/boards/releases?${new URLSearchParams({ app: appKey })}`, { signal });
  return result.retrospective;
}

export async function series(apps: BoardApp[], range: Period, demo: boolean, signal: AbortSignal) {
  const sample = demo ? await import("../demo/sample") : null;
  const sources: Source[] = [];
  // Bound concurrent exports on self-hosted instances with many apps.
  for (let index = 0; index < apps.length; index += 4) {
    const group = await Promise.all(apps.slice(index, index + 4).map(async app => {
      signal.throwIfAborted();
      const query = new URLSearchParams({
        app: app.key, start: range.previous, end: range.end, dataset: "daily", format: "json",
      });
      const rows = sample ? await sample.demoDaily(app.key)
        : await api<Day[]>(`/api/data/export?${query}`, { signal });
      return { app, rows: new Map(rows.map(row => [String(row.date), row])) };
    }));
    sources.push(...group);
  }
  return sources;
}

export interface Metric {
  field: Field;
  value: number;
  points: (number | null)[];
  change: number | null;
  covered: number;
  last: string;
  snapshot: boolean;
}

function selectedSources(sources: Source[], field: Field) {
  if (sources.length === 1) return sources;
  // A GitHub repository may be linked to multiple apps. The daily export has
  // only per-app totals, so it cannot give a deduplicated portfolio star count.
  if (field === "github_stars") return [];
  const binding = field.startsWith("ios_") ? "apple_id" : "play_package";
  const unique = new Map<string, Source>();
  for (const source of sources) {
    const id = source.app.app?.[binding];
    if (id && !unique.has(id)) unique.set(id, source);
  }
  return [...unique.values()];
}

function dailyValue(sources: Source[], field: Field, date: string) {
  let total = 0;
  for (const source of sources) {
    const row = source.rows.get(date);
    const value = row?.[field];
    if (typeof value !== "number" || !Number.isFinite(value)) return null;
    if (field === "ios_proceeds_usd" && !row?.ios_purchases_complete) return null;
    total += value;
  }
  return total;
}

export function measure(field: Field, range: Period, read: (date: string) => number | null,
  comparison: "default" | "complete" | "none" = "default"): Metric | null {
  const values = (start: string) => Array.from({ length: range.length },
    (_, i) => read(shift(start, i)));
  const points = values(range.start);
  const observed = points.filter(v => v !== null);
  if (!observed.length) return null;

  const snapshot = field === "github_stars" || field === "play_active_devices";
  const sum = (numbers: number[]) => numbers.reduce((total, value) => total + value, 0);
  const value = snapshot ? observed.at(-1)! : sum(observed);
  const last = shift(range.start, points.lastIndexOf(observed.at(-1)!));
  let prior: number | null = null;
  if (comparison === "default" && snapshot && last === range.end) {
    prior = read(shift(range.start, -1));
  } else if (comparison !== "none" && observed.length === range.length) {
    const previous = values(range.previous);
    if (previous.every(v => v !== null)) prior = snapshot ? previous.at(-1)! : sum(previous);
  }
  const change = prior !== null && prior > 0 ? Math.round((value / prior - 1) * 1000) / 10 : null;
  return { field, value, points, change, covered: observed.length, last, snapshot };
}

export function metrics(sources: Source[], range: Period) {
  return fields.map(field => {
    const selected = selectedSources(sources, field);
    return selected.length ? measure(field, range, date => dailyValue(selected, field, date)) : null;
  }).filter(item => item !== null);
}

// Only count reports within the selected interval. For point-in-time metrics
// the chart and milestone use the observed balance, never a sum of balances.
export function milestone(metric: Metric, range: Period, lang: Language, totals: boolean) {
  let running = 0;
  const points = metric.points.map(value => {
    if (value === null || metric.snapshot) return value;
    running += value;
    return running;
  });
  const en = lang === "en";
  const fallback = metric.snapshot ? (en ? "Reported balances" : "按已报日期展示")
    : (en ? "Cumulative · reported days" : "按已报日期累计");
  if (!totals || metric.value < 1) return { points, note: fallback };
  const scale = 10 ** Math.floor(Math.log10(metric.value));
  const mark = [5, 2, 1].find(step => step * scale <= metric.value)! * scale;
  const index = points.findIndex(value => value !== null && value >= mark);
  if (index < 0) return { points, note: fallback };
  const date = shift(range.start, index);
  const target = mark.toLocaleString(en ? "en-US" : "zh-CN");
  return { points, note: en ? `≥ ${target} on ${date}` : `${date} 已达 ${target}` };
}

export interface Stat {
  label: string;
  amount: string;
  delta: string;
  coverage: string;
}

export interface Card {
  name: string;
  title: string;
  dates: string;
  primary: Stat;
  details: Stat[];
  points: (number | null)[];
  comparison: string;
  attribution: string;
  demo: string;
}

export function formatStat(metric: Metric, length: number, lang: Language, totals: boolean): Stat {
  const money = metric.field === "ios_proceeds_usd";
  const en = lang === "en";
  const amount = metric.value.toLocaleString(en ? "en-US" : "zh-CN", {
    minimumFractionDigits: money ? 2 : 0, maximumFractionDigits: money ? 2 : 0,
  });
  const delta = metric.change === null ? "" : (metric.change > 0 ? "+" : "") + metric.change + "%";
  const days = metric.covered + "/" + length;
  const coverage = metric.snapshot
    ? (en ? "As of " : "截至 ") + metric.last
    : days + (en ? " days" : " 天");
  return { label: titles[metric.field][lang], amount: totals ? amount : "", delta, coverage };
}

export function caption(card: Card) {
  const lines = [card.name, card.title, card.demo].filter(Boolean).join(" · ");
  const values = [card.primary, ...card.details].map(stat =>
    [stat.label, stat.amount, stat.delta, "(" + stat.coverage + ")"].filter(Boolean).join(" "));
  return [lines, card.dates, ...values, card.comparison, card.attribution].filter(Boolean).join("\n");
}
