// node --test web/src/recap/local.test.mjs
import assert from "node:assert/strict";
import test from "node:test";
import { fileURLToPath } from "node:url";
import { createServer } from "vite";

Object.defineProperty(globalThis, "localStorage", { value: { getItem: () => "en" } });
globalThis.document = { documentElement: {} };
globalThis.window = { location: { hash: "" } };
const server = await createServer({
  root: fileURLToPath(new URL("../", import.meta.url)),
  configFile: false,
  server: { middlewareMode: true, hmr: false, ws: false, watch: null },
  optimizeDeps: { noDiscovery: true },
  esbuild: { jsx: "automatic" },
});
const [{ parseFiles }, { localMetrics, localPeriod, localPeriods }, { formatStat, metrics, period, shift }] =
  await Promise.all(["/importer/parse.ts", "/recap/local.ts", "/recap/data.ts"]
    .map(path => server.ssrLoadModule(path))).finally(() => server.close());

test("Apple recap uses only the selected app and its actual dates, preserving gaps, zeros and corrections", async () => {
  const file = new File([[
    "Apple Identifier\tTitle\tBegin Date\tProduct Type Identifier\tUnits",
    "41\tA\t12/31/2025\t1\t20", "41\tA\t1/1/2026\t1\t0", "41\tA\t1/3/2026\t1\t-2",
    "41\tA\t1/3/2026\t3F\t3", "41\tA\t1/3/2026\t7F\t6", "41\tA\t1/3/2026\tIA1\t999",
    "42\tB\t1/2/2026\t1\t500",
  ].join("\n")], "sales.tsv");
  const { reports: [app] } = await parseFiles([file, file]);
  assert.deepEqual(localPeriods(app), ["2026-01", "2025-12"]);
  const range = localPeriod(app, "2026-01-01", "2026-12-31");
  assert.deepEqual([range.start, range.end, range.length], ["2026-01-01", "2026-01-03", 3]);
  const result = localMetrics(app, range);
  assert.deepEqual(result.map(m => [m.field, m.value]), [
    ["ios_downloads", -2], ["ios_redownloads", 3], ["ios_updates", 6],
  ]);
  assert.deepEqual(result[0].points, [0, null, -2]);
  assert.equal(formatStat(result[0], 365, "zh", true).coverage, "2/365 天");
  assert.equal(formatStat(result[1], 365, "en", false).amount, "");
});

test("Play recap omits unavailable fields and takes the last observed active device count", async () => {
  const file = new File([[
    "Date,Package Name,Daily Device Installs,Daily Device Uninstalls,Daily Device Upgrades,Active Device Installs",
    "2024-02-28,com.example,3,0,,102", "2024-02-29,com.example,1,,4,100", "2024-03-01,com.example,5,,,",
  ].join("\n")], "installs.csv");
  const { reports: [app] } = await parseFiles([file]);
  const result = localMetrics(app, localPeriod(app, "2024-01-01", "2024-12-31"));
  assert.deepEqual(result.map(m => [m.field, m.value, m.covered]), [
    ["play_installs", 9, 3], ["play_uninstalls", 0, 1], ["play_updates", 4, 1], ["play_active_devices", 100, 2],
  ]);
  assert.equal(formatStat(result.at(-1), 366, "en", true).coverage, "As of 2024-02-29");
  const single = localMetrics(app, localPeriod(app, "2024-03-01", "2024-03-31"));
  assert.deepEqual(single.map(m => [m.field, m.points]), [["play_installs", [5]]]);
  assert.equal(single[0].change, null);
});

test("comparisons need complete, equal windows per field, including the edges of the chosen period", () => {
  const days = [2, 2, 4, 6].map((installs, i) => ({
    date: shift("2025-12-30", i), installs, active: [30, 40, 35, 50][i], upgrades: i < 2 ? 0 : 1,
  }));
  const report = { platform: "play", days };
  const range = localPeriod(report, "2026-01-01", "2026-01-02");
  assert.deepEqual(localMetrics(report, range).map(m => m.change), [150, null, 25]);
  const clipped = localPeriod(report, "2026-01-01", "2026-12-31");
  assert.ok(localMetrics(report, clipped).every(m => m.change === null));
  assert.ok(localMetrics({ ...report, days: days.slice(1) }, range).every(m => m.change === null));
  delete days[2].active;
  assert.deepEqual(localMetrics(report, range).map(m => m.change), [150, null, null]);

  // A full 2023 has one day too few for the 366 days preceding 2024.
  const history = Array.from({ length: 732 }, (_, i) => ({
    date: shift("2022-12-31", i), installs: i < 366 ? 1 : 2,
  }));
  const annual = { platform: "ios", days: history };
  const leapYear = localPeriod(annual, "2024-01-01", "2024-12-31");
  assert.equal(localMetrics(annual, leapYear)[0].change, 100);
  assert.equal(localMetrics({ ...annual, days: history.slice(1) }, leapYear)[0].change, null);
});

test("reject invalid, reversed, empty and oversized ranges, including nonexistent leap days", () => {
  const report = { platform: "ios", days: [{ date: "2026-01-01", installs: 0 }] };
  for (const [start, end] of [["2026-02-29", "2026-03-01"], ["2026-01-01", "2026-02-29"],
    ["2026-01-01", "2025-12-31"], ["2026-02-01", "2026-02-28"], ["2026-01-01", "2027-01-02"],
    ["", "2026-01-01"], ["2026-01-01", "invalid"]]) {
    assert.equal(localPeriod(report, start, end), null);
  }
  assert.equal(localPeriod({ ...report, days: [] }, "2026-01-01", "2026-01-01"), null);
});

test("connected recaps retain their existing field set, purchase checks and snapshot comparisons", () => {
  const rows = new Map([
    ["2026-01-31", { github_stars: 20 }],
    ["2026-02-02", { github_stars: 30, ios_downloads: 3, ios_updates: 17, play_uninstalls: 4,
      ios_proceeds_usd: 9, ios_purchases_complete: false }],
  ]);
  const result = metrics([{ rows }], period("2026-02-01", "2026-02-02"));
  assert.deepEqual(result.map(m => [m.field, m.value, m.change]), [["ios_downloads", 3, null], ["github_stars", 30, 50]]);
});
