import { t } from "../i18n";
import type { Observation } from "../components/ReleaseObservation";
import type { Feedback, Metrics, Retrospective, Week } from "../types";

// A fixed calendar makes recordings and comparisons reproducible.
const day = (index: number) => new Date(Date.UTC(2026, 4, 1 + index)).toISOString().slice(0, 10);
const total = (values: number[]) => values.reduce((sum, value) => sum + value, 0);
const dates = Array.from({ length: 220 }, (_, i) => day(i));
const curve = (i: number, start: number, gain: number) => {
  const launches = [124, 171, 214].reduce((sum, release) =>
    sum + (i < release ? 0 : 26 * Math.exp(-(i - release) / 5)), 0);
  return Math.round(start + gain * i + 19 * Math.cos(i * 2 * Math.PI / 7) + 10 * Math.sin(i / 5) + launches);
};
const daily = dates.slice(0, 219).flatMap((date, i) => i === 217 ? [] : [{
  date, value: curve(i, 47, .33), updates: Math.round(curve(i, 70, .62) * 1.8),
}]);
const installs = dates.slice(0, 199).map((date, i) => ({
  date, installs: curve(i, 39, .15), uninstalls: Math.round(curve(i, 39, .15) * .18),
  upgrades: Math.round(curve(i, 46, .23) * 1.5), active_devices: curve(i, 1060, 15),
}));
const sessions = dates.slice(0, 217).map((date, i) => ({
  date, sessions: curve(i, 272, 2.9), duration: curve(i, 53840, 340),
  max_unique: curve(i, 121, 1.3),
}));
const downloadsByDate = new Map(daily.map(row => [row.date, row]));
const releaseDates = [214, 171, 124];
const releaseVersions = ["2.4.0", "2.3.0", "2.2.0"];

function observedWeek(values: Map<string, number>, index: number, average = false): Week {
  const current = dates.slice(index - 6, index + 1);
  const previous = dates.slice(index - 13, index - 6);
  const aggregate = (keys: string[]) => {
    if (!keys.every(key => values.has(key))) return null;
    return total(keys.map(key => values.get(key) ?? 0)) / (average ? keys.length : 1);
  };
  const now = aggregate(current), prior = aggregate(previous);
  return {
    change_day: null, start: current[0], end: current.at(-1)!, current: now, previous: prior,
    coverage: current.filter(key => values.has(key)).length, yesterday: values.get(day(218)) ?? null,
    delta: now !== null && prior ? Math.round((now / prior - 1) * 1000) / 10 : null,
  };
}

function syntheticReviews(): Feedback[] {
  return [
    {
      id: "orbit-sync-1", date: day(216), source: "ios", rating: 1, version: "2.4.0", code: null, device: null,
      title: t("Sync hangs after the update", "更新后同步卡住"),
      text: t("My lists stay on “Syncing” when I reopen the app offline and go back online.", "离线打开应用后重新联网，列表一直显示「同步中」。"),
    }, {
      id: "orbit-sync-2", date: day(217), source: "ios", rating: 2, version: null, code: null, device: null,
      title: t("Offline notes stopped syncing", "离线笔记未同步"),
      text: t("The note I wrote on the train is still visible on my phone, but it hasn’t reached my tablet.", "在火车上写的笔记还在手机上，但平板一直收不到。"),
    }, {
      id: "orbit-sync-3", date: day(218), source: "ios", rating: 2, version: "2.4.0", code: null, device: null,
      title: t("Notebook stays on the loading screen", "笔记本一直显示加载中"),
      text: t("One notebook gets stuck after switching between Wi-Fi and mobile data.", "在 Wi-Fi 和蜂窝数据之间切换后，有一本笔记无法打开。"),
    },
  ];
}

type DemoDay = Observation["days"][number];
const metrics = {
  count: "count", updates: "updates", impressions: "denominator", acquisitions: "numerator",
  crashes: "crashes", version_crashes: "version_crashes",
} as const;

function releaseDays(index: number, size: number): DemoDay[] {
  return Array.from({ length: size }, (_, offset) => {
    const i = index + offset;
    const date = day(i);
    const sales = downloadsByDate.get(date);
    return {
      date, count: sales?.value ?? null, updates: sales?.updates ?? null,
      numerator: sales?.value ?? null, denominator: i < 216 ? curve(i, 580, 3.5) : null,
      crashes: null, version_crashes: i <= 216 ? (i >= 214 ? 2 + 3 * offset : 0) : null,
      share: null, crash_rate: null,
    };
  });
}

function samplePeriod(rows: DemoDay[]) {
  const observed: Record<string, number | null> = {};
  const coverage: Record<string, number> = {};
  const latest: Record<string, string | null> = {};
  for (const [name, field] of Object.entries(metrics)) {
    const available = rows.filter(row => row[field] !== null);
    coverage[name] = available.length;
    observed[name] = available.length ? total(available.map(row => row[field] ?? 0)) : null;
    latest[name] = available.at(-1)?.date ?? null;
  }
  const complete = (key: keyof typeof metrics) => coverage[key] === rows.length ? observed[key] : null;
  const denominator = complete("impressions"), count = complete("count");
  const paired = rows.filter(row => row.denominator !== null && row.numerator !== null);
  coverage.conversion = paired.length;
  latest.conversion = paired.at(-1)?.date ?? null;
  const window: Observation["before"] = {
    count, updates: complete("updates"), impressions: denominator, acquisitions: count,
    conversion: denominator && count !== null ? Math.round(count / denominator * 10000) / 100 : null,
    crashes: complete("crashes"), version_crashes: complete("version_crashes"),
    share: null, crash_rate: null, coverage: coverage.count, observed, latest,
  };
  return { window, coverage };
}

export function createDemoObservation(selected: Retrospective, size: number): Observation {
  const index = releaseVersions.indexOf(selected.version);
  const anchor = releaseDates[index];
  const before = releaseDays(anchor - size, size);
  const after = releaseDays(anchor, size);
  const beforeStats = samplePeriod(before);
  const afterStats = samplePeriod(after);
  const priorAnchor = releaseDates[index + 1];
  const prior = priorAnchor === undefined ? null : samplePeriod(releaseDays(priorAnchor, size));
  const observedReviews = syntheticReviews().filter(review =>
    review.date >= before[0].date && review.date <= after[after.length - 1].date);
  const delta = (start: number | null, end: number | null) => start !== null && end !== null
    ? Math.round((end - start) * 100) / 100 : null;
  return {
    date: day(anchor), date_source: index === 0 ? "manual" : "version_created",
    observed_date: selected.date, timezone: "UTC",
    note: index === 0 ? t("Rollout started with offline sync enabled.", "本次放量启用了离线同步。") : "",
    days: [...before, ...after], before: beforeStats.window, after: afterStats.window,
    previous: prior ? { version: releaseVersions[index + 1], date: day(priorAnchor), after: prior.window } : null,
    coverage: { before: beforeStats.coverage, after: afterStats.coverage, previous: prior?.coverage },
    overlaps: [], weekday_mismatch: priorAnchor !== undefined && (anchor - priorAnchor) % 7 !== 0,
    breakdown: {}, reviews: observedReviews.map(review => ({
      ...review, attribution: review.version === selected.version ? "version" : "concurrent",
    })),
    attribution: {
      traffic: null, conversion: null, unclassified: delta(beforeStats.window.count, afterStats.window.count),
      traffic_delta: delta(beforeStats.window.impressions, afterStats.window.impressions),
      conversion_delta_pp: delta(beforeStats.window.conversion, afterStats.window.conversion),
      territory_unclassified: null, territories: [],
    },
    events: index === 0 && size >= 3 ? [{
      id: 1, date: day(anchor + 1), kind: "campaign",
      title: t("Offline sync announcement", "离线同步宣传"), note: t("Featured in the Orbit Notes newsletter.", "在 Orbit Notes 邮件中推广。"),
    }] : [],
    channels: [], notification: { channel_id: null, checkpoints: [], send_correction: false },
  };
}

export function createDemoData(): Metrics {
  const appKey = "orbit-notes-demo";
  const repo = "orbit-example/orbit-notes";
  const reviews = syntheticReviews();
  const retrospectives: Retrospective[] = releaseDates.map((index, i) => {
    const days = releaseDays(index - 7, 14);
    return {
      source: "ios", version: releaseVersions[i], date: day(i === 0 ? index - 1 : index), state: "READY_FOR_DISTRIBUTION", overlaps: [],
      days, before: samplePeriod(days.slice(0, 7)).window, after: samplePeriod(days.slice(7)).window, breakdown: {},
      reviews: i === 0 ? reviews : [],
    };
  });
  const lastI = daily.at(-1)!.date, lastP = installs.at(-1)!.date;
  const data: Partial<Metrics> = {
    app: { name: "Orbit Notes", key: appKey, apple_id: "10001", play_package: "example.orbit.notes",
      main_repo: repo, current_version: "2.4.0", data_through: lastI,
      github_through: day(219), data_through_oldest: lastP },
    generated_at: `${day(219)}T12:00:00Z`,
    daily_downloads: daily,
    sessions_daily: sessions,
    play_installs_daily: installs,
    kpi: [
      { label: "累计首次下载", value: total(daily.map(row => row.value)), platform: "iOS", primary: true },
      { label: "安装量", value: "10K+", platform: "Android", primary: true },
      { label: "Release 下载", value: 2467, platform: "GitHub" },
    ],
    download_dimensions: {
      source: [
        { name: "App Store search", value: 13075 }, { name: "App Store browse", value: 6140 },
        { name: "App referrer", value: 3578 }, { name: "Web referrer", value: 1669 },
      ],
    },
    releases: retrospectives.map(({ date, state, version }) => ({ date, state, version })).reverse(),
    retrospective: retrospectives,
    recent_releases: retrospectives.map(({ date, source, version, before, after }) => ({ date, source, version, before, after })),
    source_status: {
      "App Store": { state: "ok", detail: t("Sales reports received", "已收到销售报告") },
      "Google Play": { state: "waiting", detail: t("The current install report has not arrived.", "最新安装报表仍未到达。") },
      GitHub: { state: "ok", detail: t("Daily snapshots available", "已有每日仓库快照") },
    },
    freshness: [
      { platform: "iOS", metric: t("Daily downloads", "每日下载"), latest: lastI, lag_days: 1, expected: 2, late: false, source: "App Store", realtime: false },
      { platform: "Android", metric: t("Installs / active devices", "安装与活跃设备"), latest: lastP, lag_days: 21, expected: 16, late: true, source: "Google Play", realtime: false },
      { platform: "GitHub", metric: t("Repository snapshot", "仓库快照"), latest: day(219), lag_days: 0, expected: 0, late: false, source: "GitHub", realtime: true },
    ],
    summary: {
      downloads: observedWeek(new Map(daily.map(row => [row.date, row.value])), 218),
      active: observedWeek(new Map(sessions.map(row => [row.date, row.max_unique])), 216, true),
      installs: observedWeek(new Map(installs.map(row => [row.date, row.installs])), 198),
      play_active: null, crashes: null, ios_rating_week: null, play_rating_week: null,
      ios_rating: 4.61, play_rating: 4.74, stars: 378,
      late: [t("Google Play installs", "Google Play 安装")], low: reviews,
    },
    reviews: { total: reviews.length, by_rating: { "1": 1, "2": 2 }, pending: [], pending_count: 0, ignored: 0, source: "demo" },
    coverage: { daily_days_with_data: daily.length, daily_days_recorded: 219,
      daily_earliest: daily[0].date, daily_latest: lastI, daily_missing_still_recoverable: [day(217)] },
    github: {
      latest: { [repo]: { stars: 378, forks: 23, open_issues: 12, watchers: 18,
        pushed_at: day(213), license: "AGPL-3.0", release_downloads_total: 2467, release_count: 3,
        release_downloads_by_tag: { "v2.4.0": 339, "v2.3.0": 893, "v2.2.0": 1235 } } },
      stars_history: dates.slice(-55).map((date, i) => ({ date, value: Math.round(251 + i * 2.35) })),
    },
  };

  // Demo routes read a subset of the same data as dashboard slices.
  return data as Metrics;
}
