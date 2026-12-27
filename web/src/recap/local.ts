import type { Daily, LocalReport } from "../importer/parse";
import { measure, period, type Field, type Metric, type Period } from "./data";

const columns: Record<LocalReport["platform"], [Field, Exclude<keyof Daily, "date">][]> = {
  ios: [["ios_downloads", "installs"], ["ios_redownloads", "redownloads"], ["ios_updates", "upgrades"]],
  play: [["play_installs", "installs"], ["play_uninstalls", "uninstalls"],
    ["play_updates", "upgrades"], ["play_active_devices", "active"]],
};

export function localPeriods(report: LocalReport): string[] {
  return [...new Set(report.days.map(day => day.date.slice(0, 7)))].sort().reverse();
}

type LocalPeriod = Period & { clipped?: boolean };

function validDate(date: string) {
  return /^\d{4}-\d{2}-\d{2}$/.test(date) && Number.isFinite(Date.parse(date)) &&
    new Date(date).toISOString().slice(0, 10) === date;
}

// Trim empty edges for the card dates, but leave missing days inside the chart.
export function localPeriod(report: LocalReport, start: string, end: string): LocalPeriod | null {
  if (!validDate(start) || !validDate(end) || start > end || period(start, end).length > 366) return null;
  let first = "", last = "";
  for (const { date } of report.days) {
    if (date < start || date > end) continue;
    if (!first || date < first) first = date;
    if (date > last) last = date;
  }
  if (!first) return null;
  const range = period(first, last);
  return first === start && last === end ? range : { ...range, clipped: true };
}

export function localMetrics(report: LocalReport, range: LocalPeriod): Metric[] {
  const rows = new Map(report.days.map(day => [day.date, day]));
  // An excerpt of a year cannot stand in for a full year in a comparison.
  const comparison = range.clipped ? "none" : "complete";
  return columns[report.platform].map(([field, key]) => measure(field, range, date => {
    const value = rows.get(date)?.[key];
    return typeof value === "number" && Number.isFinite(value) ? value : null;
  }, comparison)).filter(metric => metric !== null);
}
