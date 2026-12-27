// node --test web/src/importer/parse.test.mjs
import assert from "node:assert/strict";
import test from "node:test";
import { gzipSync } from "node:zlib";
import { createServer } from "vite";

// Load the same TS and language module as the dashboard in a DOM-free test process.
Object.defineProperty(globalThis, "localStorage", { value: { getItem: () => "en" } });
globalThis.document = { documentElement: {} };
const server = await createServer({
  root: import.meta.dirname,
  configFile: false,
  server: { middlewareMode: true, hmr: false, watch: null },
  optimizeDeps: { noDiscovery: true },
  esbuild: { jsx: "automatic" },
});
const { parseFiles, mergeDays } = await server.ssrLoadModule("/parse.ts").finally(() => server.close());

const apple = "Apple Identifier\tTitle\tBegin Date\tEnd Date\tProduct Type Identifier\tUnits\r\n";
const sales = (rows) => new File([gzipSync(apple + rows.join("\r\n"))], "sales.txt.gz");
const play = "Date,Package Name,Daily Device Installs,Daily Device Uninstalls\n";
const installs = (rows) => new File([Buffer.from("\uFEFF" + play + rows.join("\n"), "utf16le")], "overview.csv");

test("aggregate daily Apple categories per app, preserve signed units and skip purchases", async () => {
  const file = sales(["42\t\"A \"\"B\"\"\nC\"\t1/1/2026\t1/1/2026\t1\t20",
    "42\tA\t1/1/2026\t1/1/2026\t1F\t-1",
    "42\tA\t1/1/2026\t1/1/2026\t3F\t3",
    "42\tA\t1/1/2026\t1/1/2026\t7F\t4",
    "43\tB\t1/1/2026\t1/1/2026\t1\t0",
    "44\tC\t1/1/2026\t1/1/2026\tIA1\t100"]);
  const { reports, ignored, duplicates } = await parseFiles([file, file]);
  assert.equal(ignored, 2);
  assert.equal(duplicates, 2);
  assert.equal(reports.length, 2);
  assert.equal(reports[0].name, 'A "B"\nC');
  assert.deepEqual(reports[0].days, [{ date: "2026-01-01", installs: 19, redownloads: 3, upgrades: 4 }]);
  assert.equal(reports[1].days[0].installs, 0);
});

test("a purchase-only day does not block a batch or invent zero downloads", async () => {
  const purchase = sales(["515\tPremium\t1/2/2026\t1/2/2026\tIA1\t2"]);
  const result = await parseFiles([sales(["42\tA\t1/1/2026\t1/1/2026\t1\t7"]), purchase]);
  assert.equal(result.ignored, 1);
  assert.equal(result.reports.length, 1);
  assert.deepEqual(result.reports[0].days.map(day => day.date), ["2026-01-01"]);
  await assert.rejects(parseFiles([purchase]), /No supported/);
});

test("merge UTF-16 Play overviews with gaps, changed counts and absent optional values", async () => {
  const first = '2026-02-01,com.example,"1,234",0';
  const { reports: [saved] } = await parseFiles([installs(["2026-02-03,com.example,1,", first])]);
  const { reports: [incoming] } = await parseFiles([installs([first, "2026-02-03,com.example,1,0", "2026-02-04,com.example,3,"])]);
  const { report, added, replaced, duplicates } = mergeDays(saved, incoming);
  assert.deepEqual([added, replaced, duplicates], [1, 1, 1]);
  assert.deepEqual(report.days.map(row => row.date), ["2026-02-01", "2026-02-03", "2026-02-04"]);
  assert.equal(report.days[0].installs, 1234);
  assert.equal(saved.days[1].uninstalls, undefined);
  assert.equal(report.days[1].uninstalls, 0);
});

test("reject malformed, conflicting, grouped or multi-day reports before saving", async () => {
  const row = "2026-01-03,com.example,3,1";
  await assert.rejects(parseFiles([installs([row]), installs([row + "0"])]), /Conflicting files/);
  await assert.rejects(parseFiles([installs([row, row + "0"])]), /Conflicting rows/);
  await assert.rejects(parseFiles([installs(["2026-02-29,com.example,5,"])]), /Invalid report date/);
  await assert.rejects(parseFiles([installs(["2026-02-28,com.example,,"])]), /unit count/);
  await assert.rejects(parseFiles([new File([play.trim() + ",Country\n" + row + ",GB"], "country.csv")]), /breakdown/);
  await assert.rejects(parseFiles([sales(["42\tA\t1/1/2026\t1/7/2026\t1\t10"])]), /multiple dates/);
  await assert.rejects(parseFiles([new File([gzipSync(Buffer.alloc(16 * 1024 * 1024 + 1))], "large.gz")]), /16 MB/);
});
